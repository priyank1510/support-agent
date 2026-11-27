"use client";

import clsx from "clsx";
import type { ReactNode } from "react";

export function Chip({
  children,
  tone = "neutral",
  className,
}: {
  children: ReactNode;
  tone?: "neutral" | "good" | "warn" | "bad" | "accent";
  className?: string;
}) {
  return (
    <span
      className={clsx(
        "chip",
        tone === "good" && "border-good/30 bg-good/10 text-good",
        tone === "warn" && "border-warn/30 bg-warn/10 text-warn",
        tone === "bad" && "border-bad/30 bg-bad/10 text-bad",
        tone === "accent" && "border-accent/30 bg-accent/10 text-accent",
        className,
      )}
    >
      {children}
    </span>
  );
}

export function Dot({ tone }: { tone: "good" | "warn" | "bad" | "idle" }) {
  return (
    <span
      className={clsx(
        "inline-block h-1.5 w-1.5 rounded-full",
        tone === "good" && "bg-good",
        tone === "warn" && "bg-warn",
        tone === "bad" && "bg-bad",
        tone === "idle" && "bg-ink-500",
      )}
    />
  );
}

export function Stat({
  label,
  value,
  hint,
}: {
  label: string;
  value: ReactNode;
  hint?: string;
}) {
  return (
    <div className="rounded-xl border border-ink-700/70 bg-ink-850/60 px-3 py-2">
      <div className="label">{label}</div>
      <div className="mt-0.5 font-mono text-sm text-white">{value}</div>
      {hint ? <div className="mt-0.5 text-[10px] text-ink-400">{hint}</div> : null}
    </div>
  );
}

export function Meter({ value, min, max }: { value: number; min: number; max: number }) {
  const span = Math.max(max - min, 0.0001);
  const pct = Math.max(0, Math.min(100, ((value - min) / span) * 100));
  const tone = value < min ? "bg-bad" : value < max ? "bg-warn" : "bg-good";
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-ink-800">
      <div
        className={clsx("h-full rounded-full transition-all", tone)}
        style={{ width: `${Math.max(pct, 4)}%` }}
      />
    </div>
  );
}

export function EmptyState({ title, body }: { title: string; body: string }) {
  return (
    <div className="rounded-xl border border-dashed border-ink-700 px-4 py-6 text-center">
      <div className="text-sm font-medium text-ink-300">{title}</div>
      <div className="mt-1 text-xs text-ink-400">{body}</div>
    </div>
  );
}

export function formatCost(usd: number): string {
  if (usd === 0) return "$0.000000";
  if (usd < 0.01) return `$${usd.toFixed(6)}`;
  return `$${usd.toFixed(4)}`;
}

export function formatMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${Math.round(ms)}ms`;
  return `${(ms / 1000).toFixed(2)}s`;
}
