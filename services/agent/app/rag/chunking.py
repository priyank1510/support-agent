"""Structure-aware chunking for the support knowledge base.

Why not a fixed character window?
---------------------------------
Support policies are short, highly structured documents where the *heading path*
carries most of the disambiguating signal ("Refunds > Enterprise > Exceptions").
A naive 1000-char window splits a refund limit away from the tier it applies to,
and that is exactly the failure mode that produces a confident wrong answer.

The strategy here is:
 1. Parse YAML-ish front matter for document metadata (tier scope, doc id, owner).
 2. Split on markdown headings into *sections*; a section is the atomic unit.
 3. If a section fits the target budget, emit it whole.
 4. Otherwise pack its paragraphs/list-items greedily into windows of
    ~`target_tokens`, with `overlap_tokens` of trailing context carried forward
    so a limit never gets separated from the sentence that qualifies it.
 5. Prefix every chunk with `# Doc title > heading path` so the embedding — and
    the LLM reading the chunk — always sees the scope it applies to.

Token counts are approximated at 4 characters/token. A real tokenizer would be
more exact, but the cost is an extra dependency and the chunker only needs the
budget to be *consistent*, not exact.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CHARS_PER_TOKEN = 4

_FRONT_MATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


def approx_tokens(text: str) -> int:
    return max(1, len(text) // CHARS_PER_TOKEN)


@dataclass
class Chunk:
    id: str
    doc_id: str
    title: str
    section: str
    text: str
    tier_scope: list[str] = field(default_factory=list)
    source: str = ""
    ordinal: int = 0
    token_estimate: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "doc_id": self.doc_id,
            "title": self.title,
            "section": self.section,
            "text": self.text,
            "tier_scope": self.tier_scope,
            "source": self.source,
            "ordinal": self.ordinal,
            "token_estimate": self.token_estimate,
            "metadata": self.metadata,
        }


@dataclass
class ParsedDoc:
    doc_id: str
    title: str
    body: str
    tier_scope: list[str]
    source: str
    metadata: dict[str, Any]


def parse_front_matter(raw: str, fallback_id: str, source: str) -> ParsedDoc:
    meta: dict[str, Any] = {}
    body = raw
    match = _FRONT_MATTER.match(raw)
    if match:
        body = raw[match.end() :]
        for line in match.group(1).splitlines():
            if ":" not in line:
                continue
            key, _, value = line.partition(":")
            key = key.strip()
            value = value.strip()
            if value.startswith("[") and value.endswith("]"):
                meta[key] = [v.strip().strip("'\"") for v in value[1:-1].split(",") if v.strip()]
            else:
                meta[key] = value.strip("'\"")

    title = str(meta.get("title") or "").strip()
    if not title:
        for line in body.splitlines():
            h = _HEADING.match(line.strip())
            if h and len(h.group(1)) == 1:
                title = h.group(2).strip()
                break
    title = title or fallback_id.replace("-", " ").title()

    tier_scope = meta.get("tiers") or meta.get("tier_scope") or ["all"]
    if isinstance(tier_scope, str):
        tier_scope = [t.strip() for t in tier_scope.split(",") if t.strip()]

    return ParsedDoc(
        doc_id=str(meta.get("id") or fallback_id),
        title=title,
        body=body,
        tier_scope=[str(t).lower() for t in tier_scope],
        source=source,
        metadata=meta,
    )


@dataclass
class _Section:
    heading_path: list[str]
    lines: list[str]

    @property
    def heading(self) -> str:
        return " > ".join(self.heading_path) if self.heading_path else "Overview"

    @property
    def body(self) -> str:
        return "\n".join(self.lines).strip()


def split_sections(body: str) -> list[_Section]:
    sections: list[_Section] = []
    stack: list[tuple[int, str]] = []
    current = _Section(heading_path=[], lines=[])

    for line in body.splitlines():
        h = _HEADING.match(line)
        if h:
            if current.body:
                sections.append(current)
            level = len(h.group(1))
            text = h.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, text))
            current = _Section(heading_path=[t for _, t in stack], lines=[])
        else:
            current.lines.append(line)

    if current.body:
        sections.append(current)
    return sections


def _split_blocks(body: str) -> list[str]:
    """Split a section into paragraph / list-item blocks that must not be cut."""
    blocks: list[str] = []
    buf: list[str] = []
    for line in body.splitlines():
        stripped = line.strip()
        is_item = bool(re.match(r"^([-*+]|\d+[.)]|\|)", stripped))
        if not stripped:
            if buf:
                blocks.append("\n".join(buf).strip())
                buf = []
            continue
        if is_item and buf and not re.match(r"^([-*+]|\d+[.)]|\|)", buf[-1].strip()):
            blocks.append("\n".join(buf).strip())
            buf = []
        buf.append(line)
    if buf:
        blocks.append("\n".join(buf).strip())
    return [b for b in blocks if b]


def _tail_overlap(text: str, overlap_tokens: int) -> str:
    budget = overlap_tokens * CHARS_PER_TOKEN
    if len(text) <= budget:
        return text
    tail = text[-budget:]
    # start the overlap at a sentence/line boundary where possible
    for sep in ("\n", ". "):
        idx = tail.find(sep)
        if 0 <= idx < budget // 2:
            return tail[idx + len(sep) :]
    return tail


def chunk_document(
    doc: ParsedDoc,
    *,
    target_tokens: int = 220,
    overlap_tokens: int = 40,
) -> list[Chunk]:
    chunks: list[Chunk] = []
    ordinal = 0

    for section in split_sections(doc.body):
        # The H1 usually repeats the document title; don't say it twice.
        path = section.heading_path
        if path and path[0].strip().lower() == doc.title.strip().lower():
            path = path[1:]
        section_label = " > ".join(path) if path else "Overview"
        prefix = f"# {doc.title} > {section_label}\n"
        blocks = _split_blocks(section.body)
        if not blocks:
            continue

        budget = max(60, target_tokens - approx_tokens(prefix))
        window: list[str] = []
        carried = ""

        def flush() -> None:
            nonlocal window, ordinal, carried
            if not window:
                return
            body_text = "\n\n".join(window).strip()
            if carried:
                body_text = f"{carried}\n\n{body_text}".strip()
            text = prefix + body_text
            chunks.append(
                Chunk(
                    id=_chunk_id(doc.doc_id, ordinal, text),
                    doc_id=doc.doc_id,
                    title=doc.title,
                    section=section_label,
                    text=text,
                    tier_scope=doc.tier_scope,
                    source=doc.source,
                    ordinal=ordinal,
                    token_estimate=approx_tokens(text),
                    metadata={k: v for k, v in doc.metadata.items() if k != "title"},
                )
            )
            ordinal += 1
            carried = _tail_overlap(body_text, overlap_tokens)
            window = []

        for block in blocks:
            block_tokens = approx_tokens(block)
            current_tokens = approx_tokens("\n\n".join(window)) if window else 0
            if window and current_tokens + block_tokens > budget:
                flush()
            if block_tokens > budget * 2:
                # Pathologically long block: hard-split on sentence boundaries.
                for piece in _hard_split(block, budget):
                    window = [piece]
                    flush()
                continue
            window.append(block)
        flush()

    return chunks


def _hard_split(block: str, budget_tokens: int) -> list[str]:
    budget = budget_tokens * CHARS_PER_TOKEN
    sentences = re.split(r"(?<=[.!?])\s+", block)
    out: list[str] = []
    buf = ""
    for sentence in sentences:
        if buf and len(buf) + len(sentence) > budget:
            out.append(buf.strip())
            buf = ""
        buf += sentence + " "
    if buf.strip():
        out.append(buf.strip())
    return out or [block[:budget]]


def _chunk_id(doc_id: str, ordinal: int, text: str) -> str:
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    return f"{doc_id}::{ordinal:03d}::{digest}"


def load_corpus(
    directory: Path,
    *,
    target_tokens: int = 220,
    overlap_tokens: int = 40,
) -> list[Chunk]:
    """Chunk every markdown file under `directory` (recursively)."""
    chunks: list[Chunk] = []
    for path in sorted(directory.rglob("*.md")):
        raw = path.read_text(encoding="utf-8")
        doc = parse_front_matter(raw, path.stem, str(path.relative_to(directory)))
        chunks.extend(
            chunk_document(doc, target_tokens=target_tokens, overlap_tokens=overlap_tokens)
        )
    return chunks
