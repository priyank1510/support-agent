# Northwind Cloud — Customer Support AI Agent

**Live demo → https://northwind-support-agent.vercel.app**
([API health](https://support-agent-api-vert.vercel.app/health))

A fullstack support agent that handles customer inquiries over **streaming chat** and
**live voice**, chains multi-step tool calls against mock account systems, refuses to
answer what it cannot ground in policy, and shows you exactly what it did while it did it.

> The deployment runs on Google's **free** Gemini tier, so chat, retrieval, the tool
> chain and the guardrails are all live. **Voice is disabled there** — it needs an
> OpenAI Realtime key, which Gemini has no compatible endpoint for. `/health` reports
> `voice_enabled: false` and the UI says so rather than offering a button that fails.
> Set `REALTIME_API_KEY` to turn it on.

```
apps/web          Next.js 15 · React 19 · TypeScript · Tailwind
services/agent    FastAPI · Python 3.11 · custom agent state machine · vector retrieval
```

---

## 1. What it does

| Capability | Where it lives |
| --- | --- |
| Streaming chat over SSE with a live step rail | `routers/chat.py` · `components/StepRail.tsx` |
| Live voice over WebRTC with barge-in | `routers/voice.py` · `lib/realtime.ts` |
| Multi-step autonomous tool loop | `agent/orchestrator.py` |
| Tier-gated retrieval + confidence guardrails | `rag/retriever.py` |
| Deterministic policy enforcement (refund limits) | `tools/builtin.py` · `tools/crm.py` |
| Traces, latency, tokens, cost | `components/ObservabilityDrawer.tsx` |
| Shared memory across chat ⇄ voice | `session/store.py` |
| Rate limiting, timeouts, fault injection | `middleware.py` · `tools/base.py` |

---

## 2. Quick start

```bash
git clone <this repo> && cd support-agent
cp .env.example .env          # add a model key — see below
```

### Choosing a model provider

The transport is one hand-rolled OpenAI-shaped client, so any compatible
endpoint works. `LLM_PROVIDER` picks sane defaults and flags the quirks.

| `LLM_PROVIDER` | Chat / embeddings | Cost |
| --- | --- | --- |
| `openai` | `gpt-4o-mini` · `text-embedding-3-small` (1536-d) | paid |
| `gemini` | `gemini-2.0-flash` · `text-embedding-004` (768-d) | **free tier** |
| `compatible` | whatever you point it at (Groq, Together, vLLM, Ollama) | varies |

For a zero-cost run, get a key at [aistudio.google.com/apikey](https://aistudio.google.com/apikey)
(no card) and set:

```bash
LLM_PROVIDER=gemini
OPENAI_API_KEY=<your AI Studio key>
```

Two provider differences are handled in code rather than left to blow up at
runtime: Gemini's compatibility layer rejects `stream_options.include_usage`
(so token counts are approximated) and has no native JSON mode (so the
grounding verifier's output is unfenced and parsed leniently).

**Voice is OpenAI Realtime only.** Gemini Live is a different WebSocket
protocol and porting it is a real piece of work, not a config change. With
`LLM_PROVIDER=gemini`, set `REALTIME_API_KEY` to an OpenAI key to enable voice,
or leave it blank — `/health` reports `voice_enabled: false` and the UI explains
why instead of offering a button that fails.

**Switching providers changes the similarity scale.** The thresholds below are
calibrated for `text-embedding-3-small`. After a switch, probe `/api/kb/search`
with a known in-scope and out-of-scope query and move `CONFIDENCE_FLOOR` /
`CONFIDENCE_ANSWER_THRESHOLD` to sit between them. The index rebuilds itself
automatically when the embedding dimensionality changes.

**Backend**

```bash
cd services/agent
python -m venv .venv && . .venv/Scripts/activate   # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

The knowledge base is chunked and embedded on boot; `/health` reports the chunk count.

**Frontend**

```bash
cd apps/web
npm install
npm run dev                   # http://localhost:3000
```

In dev, `next.config.mjs` proxies `/api` and `/health` to `AGENT_API_PROXY_TARGET`, so the
browser stays same-origin and the streaming POST needs no CORS preflight.

**Or, everything at once**

```bash
docker compose up --build
```

**Tests**

```bash
cd services/agent && python -m pytest -q     # 41 tests
cd apps/web && npm run typecheck && npm run build
```

Without an API key the service still boots and the suite still passes: it falls back to a
hashed offline embedder and the agent degrades into escalation instead of generating. That
is a dev affordance, not a demo mode — `/health` tells you which embedder is live.

---

## 3. Architecture

```
                        ┌──────────────────── apps/web ────────────────────┐
                        │  ChatPanel        VoicePanel      Observability  │
                        │     │                 │                 ▲        │
                        └─────┼─────────────────┼─────────────────┼────────┘
            POST /api/chat/stream (SSE)   WebRTC audio       events feed
                              │                 │                 │
                              ▼                 │                 │
┌───────────────── services/agent ──────────────┼─────────────────┼────────┐
│  Orchestrator (state machine)                 │                 │        │
│    reason → act → verify → finalize           │                 │        │
│       │       │       │                       │                 │        │
│       │       │       └── guardrails ─────────┼─────────────────┘        │
│       │       └── ToolRegistry ───────────┐   │                          │
│       └── LLMClient (retry/timeout/cost)  │   │  POST /api/voice/tool     │
│                                           ▼   │  (same registry,          │
│   Retriever ── VectorStore (local│qdrant) │   │   same session)           │
│       │                                   │   │                          │
│   Embedder ────────────────────┐          │   │  POST /api/voice/session  │
│                                │          │   │  (ephemeral secret)       │
│   SessionStore ◄───────────────┴──────────┴───┘                          │
└───────────────────────────────────────────────────────────────────────────┘
                              │                           │
                       OpenAI Chat/Embeddings      OpenAI Realtime  ◄── browser
```

### The agent loop

An explicit state machine (`agent/orchestrator.py`) rather than LangGraph or Mastra. The
interesting part of this problem is the *edges* — what happens when retrieval is thin, a
tool denies an action, or the model times out mid-stream — and I wanted those legible in
one file instead of distributed across a framework's callbacks.

```
reason ──tool_calls──► act ──► reason ──► verify ──► finalize
   │                    │                   │
   │                    └─2 failures────────┤
   └──────────────────────out_of_scope──────┴──► escalate ──► finalize
```

| Node | Responsibility |
| --- | --- |
| `reason` | One streamed model call with all six tool schemas attached |
| `act` | Execute requested tools: per-tool timeout, fault injection, policy enforcement |
| `verify` | Grounding verifier against the retrieved passages |
| `escalate` | Deterministic — opens a structured ticket, writes the reply from a template |
| `finalize` | Commits the assistant message to session memory, emits metrics |

Every transition emits a `step` event. That is literally what the UI's status rail renders,
so the indicators cannot drift from what the agent actually did.

`escalate` is deliberately template-driven, not model-driven: when the model has already
failed or produced something ungrounded, asking it to write the apology is asking the
broken component to describe its own breakage. Ticket ids are never invented — if the
ticketing tool itself fails, the agent says so and gives an email address.

### The tool chain

Six tools, chainable; a resolved refund turn uses four of them:

```
verify_customer_identity → get_account_entitlements → search_support_knowledge_base → issue_refund
                                                                                   ↘ create_escalation_ticket
```

1. **`verify_customer_identity`** — email/account id → customer, tier, contract status.
   Gates everything else: tools declare `requires_identity`, and the registry refuses
   them with a message that tells the model what to ask for.
2. **`get_account_entitlements`** — plan, seats, contract status, recent charges, and the
   *computed* auto-approve ceiling and remaining refund quota.
3. **`search_support_knowledge_base`** — tier-filtered semantic retrieval (below).
4. **`issue_refund`** — policy limits enforced in Python, not prompt text.
5. **`update_account_field`** — per-tier allowlist of self-serve fields.
6. **`create_escalation_ticket`** — structured handoff with account, tier, severity,
   the customer's exact ask and what the agent already tried.

**Business rules live in code, not in the prompt.** The model picks the tool; it does not
get to decide whether a $900 refund on a Starter plan is allowed. `issue_refund` returns
`approved: false` with a `denial_code`, and the prompt tells the model not to argue with a
denial or retry with a smaller number — escalate instead. The only way to get a refund
above the tier ceiling is a human, and that is enforced by a comparison, not by persuasion.

The one documented override is a duplicate charge, which the policy says is always refunded
in full — so `issue_refund` bypasses the tier limit when `charge_id` is flagged as a
duplicate, and the result says `duplicate_charge_override: true` so it is auditable.

---

## 4. RAG: chunking, retrieval, and the guardrails

### Chunking choices

`rag/chunking.py`. The corpus is seven markdown policy documents with YAML front matter.

**Structure-aware, not fixed-window.** Support policies are short, highly structured
documents where the *heading path* carries most of the disambiguating signal:
"Refunds › Enterprise › Exceptions". A naive 1000-character window splits a refund limit
away from the tier it applies to — and that is exactly the failure mode that produces a
confidently wrong answer.

The pipeline:

1. Parse front matter → `doc_id`, `title`, **`tiers`** (the gating metadata), owner, version.
2. Split on markdown headings into **sections**; a section is the atomic unit.
3. A section that fits the budget is emitted whole.
4. A larger section is packed greedily from paragraph/list-item **blocks** — blocks are
   never cut mid-way, so a table row or a numbered step stays intact.
5. ~40 tokens of trailing text is carried into the next chunk, so a limit is never
   separated from the sentence that qualifies it.
6. Every chunk is prefixed `# Doc title > Heading path`, so the embedding *and* the model
   reading the chunk always see the scope the passage applies to.

Budget is ~220 tokens, approximated at 4 chars/token. Current corpus: **41 chunks across 7
documents**, mean ~117 tokens. Chunks come out smaller than the budget because sections are
kept atomic — I'd rather have a precise small chunk than pad it with a neighbouring section
that changes the tier scope.

A real tokenizer would be more exact than 4 chars/token, but the chunker only needs the
budget to be *consistent*, not exact, and it saves a dependency.

**Tier scope is the security boundary.** `enterprise-playbook.md` is tagged
`tiers: [enterprise]`, so a Starter customer's retrieval cannot surface enterprise-only
credit ceilings — the filter is applied in the vector store query, not in the prompt.
Before identity is verified, retrieval runs at the `free` tier, which only matches
documents scoped `all`. There are tests for each of these.

### Confidence guardrails

Two independent checks, covering the two distinct hallucination modes.

**1. Similarity gate** — cheap, deterministic, pre-generation. The top cosine score must
clear `CONFIDENCE_FLOOR` and at least `MIN_SUPPORTING_CHUNKS` must clear it too.

| Verdict | Condition | Behaviour |
| --- | --- | --- |
| `grounded` | top ≥ `CONFIDENCE_ANSWER_THRESHOLD` (0.38) | Answer, stream tokens immediately |
| `weak` | floor ≤ top < threshold | Answer, but **buffer** until the verifier clears it |
| `out_of_scope` | top < `CONFIDENCE_FLOOR` (0.28) | Do not generate; two such hits force escalation |

This catches "do you sell pet insurance?" without spending a generation call.

**2. Grounding verifier** — secondary LLM pass, post-generation. A small model gets the
retrieved passages, the tool results, and the draft, and returns
`{score, reason, unsupported[]}`. Below `GROUNDING_MIN_SCORE` (0.6) the draft is discarded
and the turn escalates. This catches the subtler mode: relevant passages retrieved, but the
answer over-reaches from them.

The verifier **fails open** with a logged reason. A broken verifier must not take support
offline; the similarity gate is still in front of it.

**Streaming vs. safety.** Tokens stream immediately when retrieval was `grounded` — lowest
time-to-first-token. After a *weak* retrieval the reply is buffered until the verifier
clears it, so a shaky answer is never shown and then yanked back. If a draft is blocked
anyway, the UI says so explicitly rather than silently swapping the text.

**Threshold calibration.** The defaults are tuned for `text-embedding-3-small`. The offline
hashed fallback embedder lives on a different similarity scale, so `Retriever.thresholds`
rescales them in dev. The fallback is lexical and genuinely weak — it exists so the stack
runs and the tests pass without a key, not so the guardrail works well without one.

---

## 5. Voice mode

The browser negotiates **WebRTC directly** with the OpenAI Realtime API using a short-lived
ephemeral secret minted by `/api/voice/session`. Routing audio through our backend would
add a hop and buy nothing.

What the backend still owns:

- **Credentials** — the browser never sees the API key.
- **Behaviour** — the voice system prompt and the tool schemas are the *same objects* the
  chat orchestrator uses, with only the delivery guidance swapped (write for the ear, two
  or three sentences, read ticket ids digit by digit).
- **Tool execution** — realtime function calls are posted to `/api/voice/tool` and run
  through the same registry, against the same session, with the same policy enforcement.
  A refund issued by voice is identical to one issued by chat.
- **Memory** — transcripts are posted back to the session, so switching channels mid-
  conversation keeps full context. Messages from the other channel are tagged `[chat]` /
  `[voice]` in the prompt, so the model knows the customer switched.

**Interruption handling** is two-sided. Server VAD with `interrupt_response: true` stops
generation the instant the customer speaks; locally we also mute the remote audio element
on `input_audio_buffer.speech_started`, because already-buffered audio would otherwise keep
playing for a few hundred milliseconds after barge-in. There is also a manual Interrupt
button that takes the same path (`response.cancel`). The UI counts interruptions.

Waveforms are `AnalyserNode` RMS over both the microphone and the agent's output stream,
drawn to canvas per animation frame — one component, two bands, so you can see who holds
the floor.

---

## 6. Resilience

| Failure | Behaviour |
| --- | --- |
| LLM timeout / 5xx | Retried with jittered backoff **before** first token; after first token the error surfaces rather than duplicating output |
| LLM rate limit (429) | `Retry-After` honoured, then surfaced as a retryable error with a Retry button |
| Tool failure | Result fed back to the model so it can adapt; **2 failures** in a turn force escalation |
| Tool hang | 12s hard timeout per tool |
| Retrieval backend down | `RetrievalFailed` → escalation, never a silent empty answer |
| Ticketing system down | Honest message with a fallback email — no invented ticket id |
| Model returns nothing | Escalation, not an empty bubble |
| Step budget exhausted | Escalation (`MAX_AGENT_STEPS` bounds model calls per turn) |
| Client disconnects mid-stream | Pending bubble is settled with a retryable error |
| Session expired | Stale client id starts a fresh conversation instead of 404-ing the UI |

**Fault injection** is built in for the demo: the chat composer has *Tool failure*,
*LLM timeout* and *Rate limit* switches that apply to the next message, and
`SIMULATE_TOOL_FAILURE_RATE` is a chaos-mode env var. The escalation path is never
fault-injected — the safety net doesn't get to fail on purpose.

**Rate limiting** is a per-client sliding window (30/min) plus a 5-second burst window,
keyed on `X-Forwarded-For`. In-process on purpose: a single instance is the deployment
target and Redis would buy nothing here. It is behind one class, so swapping in a shared
backend is contained.

---

## 7. Observability

The collapsible drawer shows, live:

- **Traces** — every model call, tool call and guardrail check as an expandable span with
  prompt preview, output preview, model, tokens, cost and attributes.
- **Retrieval** — each query with its passages, individual scores, the floor/threshold
  meter and the verdict.
- **Guardrails** — pass/block per check with the verifier's reason.
- **Metrics** — per-turn total, time-to-first-token, and an LLM/retrieval/tool breakdown bar.
- **Tickets** — structured escalations as they are opened.
- **Header** — turns, last-turn latency, average TTFT, cumulative estimated cost.

Cost is computed from a static price table (`llm/pricing.py`) at the call site and labelled
as an estimate, because it is one.

---

## 8. Deployment

Both halves are deployed to Vercel as separate projects.

**Frontend** (`apps/web`) — set `NEXT_PUBLIC_AGENT_API_URL` to the API origin.
`Permissions-Policy: microphone=(self)` is set so voice works when enabled.

**Backend** (`services/agent`) — `api/index.py` re-exports the ASGI app; Vercel's FastAPI
detection routes everything to it. Serverless filesystems are read-only, so the vector
index is **pre-built** and shipped in the bundle:

```bash
cd services/agent && python scripts/build_index.py   # writes data/kb-index.json
```

Rerun that whenever the corpus or the embedding model changes — the service detects a
dimension mismatch at boot and would otherwise try to reindex onto a read-only disk.

**Render is still the better target** (`render.yaml`, Docker, `/health` check): a
long-lived container keeps the index warm, has no 60s function ceiling, and streams SSE
without a platform in the middle. Vercel was chosen here because it deploys from the CLI
without a dashboard login. The app code is identical either way.

Voice requires HTTPS — `getUserMedia` and WebRTC are blocked on plain HTTP outside
`localhost`.

---

## 9. Trade-offs, honestly

**Custom state machine over LangGraph/Mastra.** A framework would have given me
checkpointing and a graph visualiser for free. I chose explicitness: the failure edges are
the substance of this problem, and I'd rather show you 400 readable lines than a graph
definition whose recovery semantics you have to take on faith. At a larger tool count I'd
reconsider — the hand-rolled loop would start to need the framework's persistence layer.

**Hand-rolled OpenAI client over the SDK.** One retry/timeout/error-mapping path, token
accounting at the call site, and a provider swap means editing one file. Cost: I maintain
the streaming parser, including tool-call delta assembly. This paid off when adding Gemini
support — it was a provider-defaults table plus two quirk flags, not a rewrite.

**File-backed vector store as default, Qdrant as the real option.** Brute-force cosine over
41 vectors is microseconds, and zero infrastructure keeps the demo one command. Both
implement the same `VectorStore` protocol, so promoting a deployment is an env-var change.
This does not scale past a few thousand chunks, which is the point of the protocol.

**In-process session store.** Correct for a single instance, wrong for horizontal scale —
the interface is deliberately four methods so Redis is a contained change. Same reasoning
for the rate limiter.

**No tokenizer dependency.** 4 chars/token is good enough for a *consistent* chunk budget
and keeps the dependency list to seven packages.

**Retrieval is single-shot per query, no reranker.** With 41 chunks and heading-prefixed
embeddings, a cross-encoder reranker would be hard to justify. At corpus scale I'd add one
before loosening the confidence floor.

**Shared memory is a window, not a summary.** The last 40 messages, plus identity and
actions carried structurally. Beyond that a running summary would be needed; truncating
mid-conversation is the lesser evil versus an unbounded prompt.

**What I'd do next, in order:** persist sessions to Redis; replace the static price table
with the provider's usage API; add a reranker and expand the corpus; emit OpenTelemetry
spans instead of a bespoke trace format; and put a small eval harness over the guardrail
thresholds so tuning them is measured rather than vibes.

---

## 10. Demo paths

Seeded accounts (`/api/demo/customers`):

| Email | Tier | Contract | Good for |
| --- | --- | --- | --- |
| `dana@brightloom.io` | pro | active | Duplicate-charge refund — the full happy chain |
| `marcus@fernwork.co` | starter | past_due | Refund denial, sync troubleshooting |
| `priya@axiomhealth.com` | enterprise | renewal_pending | Commercial topic → must escalate |
| `sam@tinyfox.dev` | free | trial | No refund eligibility at all |

1. **Happy chain** — *"I'm dana@brightloom.io, I was charged twice for $158 on 4 Nov."*
   Verify → entitlements → KB → refund approved under the duplicate-charge override.
2. **Policy denial** — *"This is marcus@fernwork.co, I want a $900 refund."*
   Denied on tier limit *and* `past_due` status → structured escalation ticket.
3. **Out-of-scope** — *"Should I expense this as capex or opex?"*
   Similarity gate blocks it before generation; Sev-3 ticket.
4. **Enterprise commercial** — *"priya@axiomhealth.com, what discount on renewal?"*
   Tier-restricted passages retrieved, agent declines to quote, routes to the named CSM.
5. **Resilience** — toggle *Tool failure* or *LLM timeout*, send anything, watch the step
   rail fail and the conversation recover instead of dying.
6. **Voice + interruption** — switch to Voice, start the same refund, talk over the agent
   mid-sentence, then switch back to Chat and ask *"what did you just do for me?"*

See [`DEMO.md`](DEMO.md) for the walkthrough script.
