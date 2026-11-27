"use client";

import clsx from "clsx";
import { AlertTriangle, Mic, RotateCcw, ShieldAlert, Ticket } from "lucide-react";
import type { ChatMessage } from "@/lib/types";

/** Minimal inline formatting — enough for **bold**, `code` and line breaks. */
function renderInline(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\n/g, "<br />");
}

export function MessageBubble({
  message,
  streaming,
  onRetry,
}: {
  message: ChatMessage;
  streaming?: boolean;
  onRetry?: () => void;
}) {
  const isUser = message.role === "user";

  return (
    <div className={clsx("flex w-full", isUser ? "justify-end" : "justify-start")}>
      <div className={clsx("max-w-[85%] space-y-1.5", isUser && "items-end")}>
        {message.channel === "voice" ? (
          <div
            className={clsx(
              "flex items-center gap-1 text-[10px] uppercase tracking-wider text-ink-500",
              isUser && "justify-end",
            )}
          >
            <Mic className="h-3 w-3" /> voice
          </div>
        ) : null}

        <div
          className={clsx(
            "markdownish animate-slideUp rounded-2xl px-4 py-2.5 text-sm leading-relaxed",
            isUser
              ? "rounded-br-md bg-accent text-white"
              : "rounded-bl-md border border-ink-700/70 bg-ink-850/80 text-ink-200",
            message.error && "border-bad/40 bg-bad/5",
          )}
        >
          {message.withheld ? (
            <div className="mb-2 flex items-start gap-2 rounded-lg border border-warn/30 bg-warn/10 px-2.5 py-1.5 text-[11px] text-warn">
              <ShieldAlert className="mt-px h-3.5 w-3.5 shrink-0" />
              <span>
                A draft answer was blocked by the grounding check and never shown.
              </span>
            </div>
          ) : null}

          {message.content ? (
            <span
              className={clsx(streaming && "caret")}
              dangerouslySetInnerHTML={{ __html: renderInline(message.content) }}
            />
          ) : streaming ? (
            <span className="flex gap-1 py-1">
              {[0, 1, 2].map((i) => (
                <span
                  key={i}
                  className="h-1.5 w-1.5 animate-bounce rounded-full bg-ink-400"
                  style={{ animationDelay: `${i * 120}ms` }}
                />
              ))}
            </span>
          ) : null}
        </div>

        {message.escalated ? (
          <div className="flex items-center gap-1.5 text-[11px] text-warn">
            <Ticket className="h-3 w-3" /> Handed to a human specialist
          </div>
        ) : null}

        {message.error ? (
          <div className="flex items-center gap-2 text-[11px] text-bad">
            <AlertTriangle className="h-3 w-3" />
            <span className="font-mono">{message.error.code}</span>
            {message.error.retryable && onRetry ? (
              <button
                type="button"
                onClick={onRetry}
                className="inline-flex items-center gap-1 rounded-md border border-bad/40 px-1.5 py-0.5 text-bad hover:bg-bad/10"
              >
                <RotateCcw className="h-3 w-3" /> Retry
              </button>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
