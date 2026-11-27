# Loom walkthrough script (3–5 minutes)

Record screen + webcam. Have the app open with the **Observability drawer pinned open** on
the right — most of the evidence lives there.

Before recording: `cp .env.example .env`, add the key, start both services, confirm
`/health` shows `status: ok`, `llm_configured: true`, `embedding_provider: openai`.

---

## 0:00 — 0:25 · Frame it

> "This is a support agent for a fake SaaS called Northwind Cloud. Two interfaces — chat
> and live voice — over one agent, one session, one set of tools. What I want to show you
> is less the happy path and more what it does when it *shouldn't* answer."

Point at the header: model, chunk count, `unverified caller` chip.

## 0:25 — 1:20 · Multi-step tool chain (chat)

Send:

> `I'm dana@brightloom.io. I was charged twice for seat overage on 4 November — $158 each. Can you refund one of them?`

Narrate the step rail as it runs:

- *Verifying account identity* → `Dana Whitfield · pro · active`
- *Checking subscription tier and contract* → `pro · limit $200 · 2 left`
- *Searching the knowledge base* → `4 passages · top 0.61 · grounded`
- *Issuing refund* → `approved RF-1001 · $158`

> "Four tools chained autonomously. The refund ceiling isn't in the prompt — it's a
> comparison in Python. The model picks the tool; it doesn't get a vote on the limit."

Header chip now shows the verified customer.

## 1:20 — 2:00 · Guardrails: denial + out-of-scope

**New session** (refresh icon). Send:

> `This is marcus@fernwork.co. I want a $900 refund for the last three months.`

> "Starter tier, $50 ceiling, and the account is past due. The tool returns
> `approved: false` with a denial code — and the agent doesn't negotiate, it opens a
> ticket." Open the **Tickets** tab, show the structured escalation.

Then send:

> `Should I expense this subscription as capex or opex?`

Open **Retrieval**: show the score meter below the floor, verdict `out_of_scope`.

> "That one never reached a generation call. The similarity gate killed it on retrieval —
> cheapest possible refusal."

Open **Guardrails**: show `retrieval_confidence · blocked`.

## 2:00 — 2:40 · Observability

Open **Traces**, expand one `chat.completion` span:

> "Every model call, tool call and guardrail check, with the prompt, the output, tokens
> and an estimated cost." Then **Metrics**: time-to-first-token and the LLM / retrieval /
> tool latency split per turn.

## 2:40 — 3:40 · Live voice + interruption

Switch to **Voice**, click Start voice.

Say: *"Hi, this is Dana from Brightloom — I think I was charged twice."*

Show both waveforms moving, live transcript, and the step rail running the **same tools**.

**Then talk over the agent mid-sentence.** Point at the waveform cutting out and the
interruption counter incrementing.

> "Server VAD stops generation the moment I speak; the client also kills buffered audio so
> it doesn't trail off. Same registry, same session, same policy enforcement as chat."

Switch back to **Chat** and type:

> `What did you just do for my account?`

> "Shared memory — it knows who I am and what it already did, across channels."

## 3:40 — 4:20 · Resilience

Toggle **Tool failure**, send any message.

> "Simulated upstream failure. The step rail shows the failure, the result goes back to the
> model, and it recovers. Two failures in a turn and it stops trying and escalates."

Toggle **LLM timeout**, send again.

> "Model times out. The customer still gets an answer, a ticket, and nothing silently
> changed on the account."

## 4:20 — 5:00 · Close on the trade-offs

> "Custom state machine instead of LangGraph, because the failure edges are the interesting
> part and I wanted them in one readable file. Heading-aware chunking because splitting a
> refund limit away from its tier is how you get a confident wrong answer. File-backed
> vector store behind the same protocol as Qdrant, so it's an env-var change. Everything
> I'd do differently at scale is in the README's trade-offs section."
