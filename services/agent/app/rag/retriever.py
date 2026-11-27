"""Retrieval + the confidence guardrail that sits in front of generation.

Two independent checks must pass before the agent is allowed to answer from the
knowledge base:

1. **Similarity gate** (cheap, deterministic). The top cosine score must clear
   `confidence_floor` and at least `min_supporting_chunks` must clear it too.
   Anything below is classified `out_of_scope` and routed to escalation without
   a model call — the fastest possible refusal for "do you sell car insurance?".

2. **Grounding verifier** (secondary LLM pass, optional). After the draft answer
   exists, a small model is asked whether every claim is supported by the
   retrieved context, returning a 0-1 score plus a reason. Below
   `grounding_min_score` the turn is escalated rather than shipped.

The two together cover the two distinct hallucination modes: retrieving nothing
relevant, and retrieving something relevant but over-reaching from it.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass

from ..config import Settings
from ..errors import RetrievalFailed
from ..llm.client import LLMClient
from ..schemas import ConfidenceReport, RetrievedChunk, Usage
from .embeddings import Embedder
from .store.base import VectorStore

GROUNDING_PROMPT = """You are a strict grounding verifier for a customer support agent.

You receive CONTEXT passages from the company's policy knowledge base and a DRAFT
answer. Decide whether every factual claim in the DRAFT is supported by CONTEXT.

Rules:
- Numbers, limits, time windows and eligibility rules must appear in CONTEXT.
- Generic courtesy, clarifying questions and restating the user's words are fine.
- Statements about the customer's own account that came from tool results are fine
  and are listed under TOOL FACTS.
- If the DRAFT says it cannot help or is escalating, that is supported by definition.

Return ONLY JSON: {"score": <0.0-1.0>, "reason": "<one sentence>", "unsupported": ["..."]}
"""


def _strip_code_fence(text: str) -> str:
    """Unwrap ```json … ``` fencing.

    Providers without a native JSON mode (Gemini's compatibility layer) return
    fenced markdown even when the prompt asks for raw JSON.
    """
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    body = stripped.split("\n", 1)[-1]
    if body.rstrip().endswith("```"):
        body = body.rstrip()[:-3]
    return body.strip()


@dataclass
class RetrievalOutcome:
    query: str
    chunks: list[RetrievedChunk]
    confidence: ConfidenceReport
    usage: Usage
    latency_ms: int


class Retriever:
    def __init__(
        self,
        settings: Settings,
        store: VectorStore,
        embedder: Embedder,
        llm: LLMClient,
    ) -> None:
        self.settings = settings
        self.store = store
        self.embedder = embedder
        self.llm = llm

    async def retrieve(
        self,
        query: str,
        *,
        tier: str | None = None,
        top_k: int | None = None,
    ) -> RetrievalOutcome:
        started = time.perf_counter()
        top_k = top_k or self.settings.retrieval_top_k
        try:
            vector, usage = await self.embedder.embed_one(query)
            await self.store.ensure_ready(len(vector))
            hits = await self.store.search(vector, top_k=top_k, tier=tier)
        except RetrievalFailed:
            raise
        except Exception as exc:  # noqa: BLE001 - normalise any backend failure
            raise RetrievalFailed(f"vector search failed: {exc}") from exc

        chunks = [
            RetrievedChunk(
                id=hit.id,
                doc_id=str(hit.payload.get("doc_id", "unknown")),
                title=str(hit.payload.get("title", "Untitled")),
                section=hit.payload.get("section"),
                text=str(hit.payload.get("text", "")),
                score=round(hit.score, 4),
                tier_scope=list(hit.payload.get("tier_scope") or []),
                source=hit.payload.get("source"),
            )
            for hit in hits
        ]
        confidence = self.score(chunks)
        return RetrievalOutcome(
            query=query,
            chunks=chunks,
            confidence=confidence,
            usage=usage,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    # -- guardrail 1: similarity ------------------------------------------
    @property
    def thresholds(self) -> tuple[float, float]:
        """Effective (floor, answer) thresholds for the active embedding provider.

        The configured values are calibrated against `text-embedding-3-small`.
        The offline hashed fallback is lexical and lives on a completely
        different similarity scale, so the gate is rescaled there rather than
        silently rejecting every query in dev.

        Real embedding providers (OpenAI, Gemini) are *not* rescaled — they are
        dense semantic embeddings on a comparable scale — but the exact numbers
        do shift between models. After switching providers, probe
        `/api/kb/search` with a known in-scope and out-of-scope query and adjust
        CONFIDENCE_FLOOR / CONFIDENCE_ANSWER_THRESHOLD to sit between them.
        """
        floor = self.settings.confidence_floor
        answer = self.settings.confidence_answer_threshold
        if self.embedder.provider == "hashed-fallback":
            return round(floor * 0.43, 4), round(answer * 0.45, 4)
        return floor, answer

    def score(self, chunks: list[RetrievedChunk]) -> ConfidenceReport:
        floor, answer = self.thresholds
        if not chunks:
            return ConfidenceReport(
                top_score=0.0,
                mean_score=0.0,
                supporting_chunks=0,
                floor=floor,
                answer_threshold=answer,
                verdict="out_of_scope",
            )
        scores = [c.score for c in chunks]
        supporting = sum(1 for s in scores if s >= floor)
        top = max(scores)
        mean = sum(scores) / len(scores)

        if top < floor or supporting < self.settings.min_supporting_chunks:
            verdict = "out_of_scope"
        elif top < answer:
            verdict = "weak"
        else:
            verdict = "grounded"

        return ConfidenceReport(
            top_score=round(top, 4),
            mean_score=round(mean, 4),
            supporting_chunks=supporting,
            floor=floor,
            answer_threshold=answer,
            verdict=verdict,
        )

    # -- guardrail 2: grounding verifier -----------------------------------
    async def verify_grounding(
        self,
        *,
        draft: str,
        chunks: list[RetrievedChunk],
        tool_facts: str = "",
    ) -> tuple[float, str, Usage]:
        if not self.settings.enable_grounding_verifier or not self.settings.llm_enabled:
            return 1.0, "verifier disabled", Usage()
        if not draft.strip():
            return 0.0, "empty draft", Usage()

        context = "\n\n---\n\n".join(
            f"[{c.title} > {c.section}] (score {c.score})\n{c.text}" for c in chunks
        ) or "(no passages retrieved)"

        try:
            result = await self.llm.complete(
                model=self.settings.resolved_verifier_model,
                temperature=0.0,
                max_tokens=300,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": GROUNDING_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            f"CONTEXT:\n{context}\n\n"
                            f"TOOL FACTS:\n{tool_facts or '(none)'}\n\n"
                            f"DRAFT:\n{draft}"
                        ),
                    },
                ],
            )
        except Exception as exc:  # noqa: BLE001
            # Fail *open* with a note: a broken verifier must not block support.
            return 1.0, f"verifier unavailable ({type(exc).__name__})", Usage()

        try:
            parsed = json.loads(_strip_code_fence(result.content or "{}"))
            score = float(parsed.get("score", 1.0))
            reason = str(parsed.get("reason", ""))[:300]
            unsupported = parsed.get("unsupported") or []
            if unsupported:
                reason = f"{reason} Unsupported: {'; '.join(map(str, unsupported))[:200]}"
        except (json.JSONDecodeError, TypeError, ValueError):
            return 1.0, "verifier returned unparseable JSON", result.usage
        return max(0.0, min(1.0, score)), reason, result.usage
