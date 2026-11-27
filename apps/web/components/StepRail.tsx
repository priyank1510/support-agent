"use client";

import clsx from "clsx";
import {
  AlertTriangle,
  BookOpen,
  Brain,
  Check,
  Loader2,
  ShieldCheck,
  Wrench,
} from "lucide-react";
import type { StepRecord } from "@/lib/types";
import { formatMs } from "./ui";

const ICONS = {
  llm: Brain,
  tool: Wrench,
  retrieval: BookOpen,
  guardrail: ShieldCheck,
  node: Wrench,
} as const;

/**
 * The live status rail: one row per orchestrator step, updated in place as
 * `step` events arrive ("Searching the knowledge base…" -> "6 passages · 0.52").
 */
export function StepRail({ steps, dense = false }: { steps: StepRecord[]; dense?: boolean }) {
  if (steps.length === 0) return null;

  return (
    <ol className={clsx("space-y-1", dense ? "text-[11px]" : "text-xs")}>
      {steps.map((step) => {
        const Icon = ICONS[step.kind] ?? Wrench;
        const running = step.status === "started";
        const failed = step.status === "failed";
        return (
          <li
            key={step.step_id}
            className={clsx(
              "flex animate-slideUp items-start gap-2 rounded-lg border px-2.5 py-1.5",
              failed
                ? "border-bad/30 bg-bad/5"
                : running
                  ? "border-accent/30 bg-accent/5"
                  : "border-ink-700/60 bg-ink-850/50",
            )}
          >
            <span className="mt-[2px] shrink-0">
              {running ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-accent" />
              ) : failed ? (
                <AlertTriangle className="h-3.5 w-3.5 text-bad" />
              ) : (
                <Check className="h-3.5 w-3.5 text-good" />
              )}
            </span>
            <span className="min-w-0 flex-1">
              <span className="flex items-center gap-1.5">
                <Icon className="h-3 w-3 shrink-0 text-ink-400" />
                <span
                  className={clsx(
                    "truncate font-medium",
                    failed ? "text-bad" : running ? "text-white" : "text-ink-200",
                  )}
                >
                  {step.label}
                  {running ? "…" : ""}
                </span>
              </span>
              {step.detail ? (
                <span className="mt-0.5 block truncate font-mono text-[10px] text-ink-400">
                  {step.detail}
                </span>
              ) : null}
            </span>
            {step.duration_ms != null ? (
              <span className="shrink-0 font-mono text-[10px] text-ink-500">
                {formatMs(step.duration_ms)}
              </span>
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}
