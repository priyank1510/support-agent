"use client";

import clsx from "clsx";
import {
  Activity,
  BookOpen,
  ChevronRight,
  Coins,
  ShieldCheck,
  Ticket,
  Timer,
  X,
} from "lucide-react";
import { useState } from "react";
import { useAgentStore } from "@/lib/store";
import type { TraceSpan } from "@/lib/types";
import { Chip, EmptyState, Meter, Stat, formatCost, formatMs } from "./ui";

type Tab = "traces" | "retrieval" | "guardrails" | "metrics" | "escalations";

const TABS: { id: Tab; label: string; icon: typeof Activity }[] = [
  { id: "traces", label: "Traces", icon: Activity },
  { id: "retrieval", label: "Retrieval", icon: BookOpen },
  { id: "guardrails", label: "Guardrails", icon: ShieldCheck },
  { id: "metrics", label: "Metrics", icon: Timer },
  { id: "escalations", label: "Tickets", icon: Ticket },
];

export function ObservabilityDrawer() {
  const open = useAgentStore((s) => s.drawerOpen);
  const toggle = useAgentStore((s) => s.toggleDrawer);
  const [tab, setTab] = useState<Tab>("traces");

  const traces = useAgentStore((s) => s.traces);
  const retrievals = useAgentStore((s) => s.retrievals);
  const guardrails = useAgentStore((s) => s.guardrails);
  const metrics = useAgentStore((s) => s.turnMetrics);
  const escalations = useAgentStore((s) => s.escalations);
  const totals = useAgentStore((s) => s.totals);
  const health = useAgentStore((s) => s.health);

  const lastTurn = metrics[0];
  const avgTtft =
    metrics.filter((m) => m.time_to_first_token_ms).length > 0
      ? metrics
          .filter((m) => m.time_to_first_token_ms)
          .reduce((a, m) => a + (m.time_to_first_token_ms ?? 0), 0) /
        metrics.filter((m) => m.time_to_first_token_ms).length
      : null;

  return (
    <>
      {!open ? (
        <button
          type="button"
          onClick={() => toggle(true)}
          className="fixed right-0 top-1/2 z-30 flex -translate-y-1/2 items-center gap-2 rounded-l-xl border border-r-0 border-ink-700 bg-ink-850/90 px-2.5 py-4 text-xs text-ink-300 backdrop-blur hover:text-white"
        >
          <Activity className="h-4 w-4" />
          <span className="[writing-mode:vertical-rl]">Observability</span>
        </button>
      ) : null}

      <aside
        className={clsx(
          "fixed right-0 top-0 z-40 flex h-full w-full max-w-[520px] flex-col border-l border-ink-700 bg-ink-900/95 backdrop-blur-md transition-transform duration-300",
          open ? "translate-x-0" : "translate-x-full",
        )}
      >
        <header className="flex items-center justify-between border-b border-ink-700/70 px-4 py-3">
          <div>
            <div className="text-sm font-semibold text-white">Observability</div>
            <div className="text-[11px] text-ink-400">
              {health
                ? `${health.model} · ${health.vector_backend} · ${health.indexed_chunks} chunks · ${health.embedding_provider}`
                : "connecting…"}
            </div>
          </div>
          <button
            type="button"
            onClick={() => toggle(false)}
            className="rounded-lg p-1.5 text-ink-400 hover:bg-ink-800 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </header>

        <div className="grid grid-cols-4 gap-2 border-b border-ink-700/70 px-4 py-3">
          <Stat label="Turns" value={metrics.length} />
          <Stat
            label="Last turn"
            value={formatMs(lastTurn?.total_ms ?? null)}
            hint={lastTurn ? `${lastTurn.tool_calls} tools` : undefined}
          />
          <Stat label="Avg TTFT" value={formatMs(avgTtft)} />
          <Stat
            label="Est. cost"
            value={formatCost(totals.cost_usd)}
            hint={`${totals.total_tokens.toLocaleString()} tok`}
          />
        </div>

        <nav className="flex gap-1 border-b border-ink-700/70 px-3 py-2">
          {TABS.map((t) => {
            const Icon = t.icon;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id)}
                className={clsx(
                  "flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[11px] font-medium transition",
                  tab === t.id
                    ? "bg-accent/15 text-accent"
                    : "text-ink-400 hover:bg-ink-800 hover:text-ink-200",
                )}
              >
                <Icon className="h-3.5 w-3.5" />
                {t.label}
              </button>
            );
          })}
        </nav>

        <div className="flex-1 space-y-2 overflow-y-auto px-4 py-4">
          {tab === "traces" ? <TraceList spans={traces} /> : null}

          {tab === "retrieval" ? (
            retrievals.length === 0 ? (
              <EmptyState
                title="No retrievals yet"
                body="Ask a policy question — every passage, score and threshold lands here."
              />
            ) : (
              retrievals.map((r, i) => (
                <div key={`${r.turn_id}-${i}`} className="panel p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-xs text-ink-200">“{r.query}”</span>
                    <Chip
                      tone={
                        r.confidence.verdict === "grounded"
                          ? "good"
                          : r.confidence.verdict === "weak"
                            ? "warn"
                            : "bad"
                      }
                    >
                      {r.confidence.verdict}
                    </Chip>
                  </div>
                  <div className="mt-2">
                    <Meter
                      value={r.confidence.top_score}
                      min={r.confidence.floor}
                      max={r.confidence.answer_threshold}
                    />
                    <div className="mt-1 flex justify-between font-mono text-[10px] text-ink-500">
                      <span>floor {r.confidence.floor}</span>
                      <span className="text-ink-200">top {r.confidence.top_score}</span>
                      <span>answer ≥ {r.confidence.answer_threshold}</span>
                    </div>
                  </div>
                  <ul className="mt-2 space-y-1">
                    {r.chunks.slice(0, 5).map((c) => (
                      <li
                        key={c.id}
                        className="flex items-start gap-2 rounded-lg bg-ink-850/60 px-2 py-1.5"
                      >
                        <span
                          className={clsx(
                            "mt-0.5 shrink-0 font-mono text-[10px]",
                            c.score >= r.confidence.answer_threshold
                              ? "text-good"
                              : c.score >= r.confidence.floor
                                ? "text-warn"
                                : "text-ink-500",
                          )}
                        >
                          {c.score.toFixed(3)}
                        </span>
                        <span className="min-w-0">
                          <span className="block truncate text-[11px] text-ink-200">
                            {c.title}
                            {c.section ? ` › ${c.section}` : ""}
                          </span>
                          <span className="mt-0.5 block text-[10px] text-ink-500">
                            {c.tier_scope.join(", ")}
                          </span>
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))
            )
          ) : null}

          {tab === "guardrails" ? (
            guardrails.length === 0 ? (
              <EmptyState
                title="No guardrail checks yet"
                body="Similarity gate and grounding verifier results appear here as they run."
              />
            ) : (
              guardrails.map((g, i) => (
                <div
                  key={`${g.turn_id}-${i}`}
                  className={clsx(
                    "panel p-3",
                    g.passed ? "border-good/25" : "border-bad/30 bg-bad/5",
                  )}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-[11px] text-ink-200">{g.name}</span>
                    <Chip tone={g.passed ? "good" : "bad"}>
                      {g.passed ? "passed" : "blocked"}
                    </Chip>
                  </div>
                  {g.reason ? (
                    <p className="mt-1.5 text-[11px] leading-relaxed text-ink-400">
                      {g.reason}
                    </p>
                  ) : null}
                  {g.confidence?.grounding_score != null ? (
                    <div className="mt-1 font-mono text-[10px] text-ink-500">
                      grounding {g.confidence.grounding_score.toFixed(2)}
                    </div>
                  ) : null}
                </div>
              ))
            )
          ) : null}

          {tab === "metrics" ? (
            metrics.length === 0 ? (
              <EmptyState title="No turns yet" body="Send a message to collect metrics." />
            ) : (
              metrics.map((m) => (
                <div key={m.turn_id} className="panel p-3">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-[11px] text-ink-300">
                      {m.turn_id.slice(-6)} · {m.channel}
                    </span>
                    <Chip tone="accent">
                      <Coins className="h-3 w-3" />
                      {formatCost(m.usage.cost_usd)}
                    </Chip>
                  </div>
                  <div className="mt-2 grid grid-cols-4 gap-2 font-mono text-[10px]">
                    <LabeledValue label="total" value={formatMs(m.total_ms)} />
                    <LabeledValue label="ttft" value={formatMs(m.time_to_first_token_ms)} />
                    <LabeledValue label="llm" value={formatMs(m.llm_ms)} />
                    <LabeledValue label="tools" value={formatMs(m.tool_ms)} />
                  </div>
                  <div className="mt-2 flex h-1.5 overflow-hidden rounded-full bg-ink-800">
                    <Segment value={m.llm_ms} total={m.total_ms ?? 1} className="bg-accent" />
                    <Segment
                      value={m.retrieval_ms}
                      total={m.total_ms ?? 1}
                      className="bg-good"
                    />
                    <Segment value={m.tool_ms} total={m.total_ms ?? 1} className="bg-warn" />
                  </div>
                  <div className="mt-1.5 font-mono text-[10px] text-ink-500">
                    {m.usage.prompt_tokens} in · {m.usage.completion_tokens} out ·{" "}
                    {m.tool_calls} tool calls
                  </div>
                </div>
              ))
            )
          ) : null}

          {tab === "escalations" ? (
            escalations.length === 0 ? (
              <EmptyState
                title="No escalations"
                body="When the agent can't ground an answer it opens a structured ticket here."
              />
            ) : (
              escalations.map((e) => (
                <div key={e.ticket_id} className="panel border-warn/30 p-3">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-xs text-warn">{e.ticket_id}</span>
                    <Chip tone="warn">{e.priority}</Chip>
                  </div>
                  <div className="mt-1 text-[11px] font-medium text-ink-200">
                    {e.reason}
                  </div>
                  <p className="mt-1 text-[11px] leading-relaxed text-ink-400">
                    {e.summary}
                  </p>
                </div>
              ))
            )
          ) : null}
        </div>
      </aside>
    </>
  );
}

function LabeledValue({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="label">{label}</div>
      <div className="text-ink-200">{value}</div>
    </div>
  );
}

function Segment({
  value,
  total,
  className,
}: {
  value: number;
  total: number;
  className: string;
}) {
  const pct = total > 0 ? Math.min(100, (value / total) * 100) : 0;
  return <div className={className} style={{ width: `${pct}%` }} />;
}

function TraceList({ spans }: { spans: TraceSpan[] }) {
  const [openId, setOpenId] = useState<string | null>(null);
  if (spans.length === 0) {
    return (
      <EmptyState
        title="No spans yet"
        body="Each model call, tool call and guardrail check is recorded with its prompt, output, tokens and cost."
      />
    );
  }
  return (
    <>
      {spans.map((span) => {
        const open = openId === span.id;
        return (
          <div
            key={span.id}
            className={clsx("panel", span.status === "error" && "border-bad/30")}
          >
            <button
              type="button"
              onClick={() => setOpenId(open ? null : span.id)}
              className="flex w-full items-center gap-2 px-3 py-2.5 text-left"
            >
              <ChevronRight
                className={clsx(
                  "h-3.5 w-3.5 shrink-0 text-ink-500 transition",
                  open && "rotate-90",
                )}
              />
              <span className="flex-1 truncate font-mono text-[11px] text-ink-200">
                {span.name}
              </span>
              {span.usage?.total_tokens ? (
                <span className="font-mono text-[10px] text-ink-500">
                  {span.usage.total_tokens}tok
                </span>
              ) : null}
              <span className="font-mono text-[10px] text-ink-400">
                {formatMs(span.duration_ms)}
              </span>
            </button>
            {open ? (
              <div className="space-y-2 border-t border-ink-700/60 px-3 py-2.5">
                <KeyRow label="kind" value={span.kind} />
                {span.model ? <KeyRow label="model" value={span.model} /> : null}
                {span.usage ? (
                  <KeyRow
                    label="usage"
                    value={`${span.usage.prompt_tokens} in / ${span.usage.completion_tokens} out · ${formatCost(span.usage.cost_usd)}`}
                  />
                ) : null}
                {span.prompt_preview ? (
                  <Preview label="prompt" text={span.prompt_preview} />
                ) : null}
                {span.output_preview ? (
                  <Preview label="output" text={span.output_preview} />
                ) : null}
                {Object.keys(span.attributes ?? {}).length > 0 ? (
                  <Preview
                    label="attributes"
                    text={JSON.stringify(span.attributes, null, 2)}
                  />
                ) : null}
              </div>
            ) : null}
          </div>
        );
      })}
    </>
  );
}

function KeyRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-2 text-[11px]">
      <span className="label w-16 shrink-0">{label}</span>
      <span className="font-mono text-ink-300">{value}</span>
    </div>
  );
}

function Preview({ label, text }: { label: string; text: string }) {
  return (
    <div>
      <div className="label mb-1">{label}</div>
      <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded-lg bg-ink-950/70 p-2.5 font-mono text-[10px] leading-relaxed text-ink-300">
        {text}
      </pre>
    </div>
  );
}
