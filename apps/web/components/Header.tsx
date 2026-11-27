"use client";

import clsx from "clsx";
import { MessageSquare, Mic, RefreshCw, ShieldCheck, UserCheck } from "lucide-react";
import { useAgentStore } from "@/lib/store";
import { Chip, Dot } from "./ui";

export function Header({
  mode,
  onModeChange,
}: {
  mode: "chat" | "voice";
  onModeChange: (mode: "chat" | "voice") => void;
}) {
  const health = useAgentStore((s) => s.health);
  const identity = useAgentStore((s) => s.identity);
  const sessionId = useAgentStore((s) => s.sessionId);
  const reset = useAgentStore((s) => s.reset);

  const statusTone =
    health?.status === "ok" ? "good" : health?.status ? "warn" : "idle";

  return (
    <header className="flex flex-wrap items-center justify-between gap-3 border-b border-ink-700/70 bg-ink-900/60 px-5 py-3 backdrop-blur">
      <div className="flex items-center gap-3">
        <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-accent/15 text-accent">
          <ShieldCheck className="h-4 w-4" />
        </div>
        <div>
          <div className="text-sm font-semibold text-white">Northwind Support Agent</div>
          <div className="flex items-center gap-1.5 text-[11px] text-ink-400">
            <Dot tone={statusTone as "good" | "warn" | "idle"} />
            {health
              ? `${health.status} · ${health.llm_configured ? health.model : "no model key"} · ${health.indexed_chunks} chunks`
              : "checking service…"}
          </div>
        </div>
      </div>

      <div className="flex items-center gap-2">
        {identity.verified ? (
          <Chip tone="good">
            <UserCheck className="h-3 w-3" />
            {identity.name} · {identity.tier} · {identity.contract_status}
          </Chip>
        ) : (
          <Chip>unverified caller</Chip>
        )}

        <div className="flex rounded-xl border border-ink-700 bg-ink-850 p-0.5">
          {(["chat", "voice"] as const).map((m) => (
            <button
              key={m}
              type="button"
              onClick={() => onModeChange(m)}
              className={clsx(
                "flex items-center gap-1.5 rounded-[10px] px-3 py-1.5 text-xs font-medium transition",
                mode === m
                  ? "bg-accent text-white"
                  : "text-ink-400 hover:text-ink-200",
              )}
            >
              {m === "chat" ? (
                <MessageSquare className="h-3.5 w-3.5" />
              ) : (
                <Mic className="h-3.5 w-3.5" />
              )}
              {m === "chat" ? "Chat" : "Voice"}
            </button>
          ))}
        </div>

        <button
          type="button"
          onClick={reset}
          title={sessionId ? `Session ${sessionId}` : "New session"}
          className="btn-ghost !px-2.5"
        >
          <RefreshCw className="h-3.5 w-3.5" />
        </button>
      </div>
    </header>
  );
}
