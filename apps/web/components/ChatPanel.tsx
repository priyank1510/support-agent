"use client";

import clsx from "clsx";
import { ArrowUp, Bug, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useAgentStore } from "@/lib/store";
import { useChatAgent } from "@/lib/useChatAgent";
import { MessageBubble } from "./MessageBubble";
import { StepRail } from "./StepRail";

const SUGGESTIONS = [
  {
    label: "Duplicate charge refund",
    text: "Hi, I'm dana@brightloom.io. I was charged twice for seat overage on 4 November — $158 each. Can you refund one of them?",
  },
  {
    label: "Refund over the limit",
    text: "This is marcus@fernwork.co. I want a $900 refund for the last three months, we barely used it.",
  },
  {
    label: "Sync troubleshooting",
    text: "I'm marcus@fernwork.co and my connector has been stuck on Queued for an hour. What do I do?",
  },
  {
    label: "Out-of-scope question",
    text: "I'm dana@brightloom.io — can you tell me whether I should expense this subscription as capex or opex for tax purposes?",
  },
  {
    label: "Enterprise renewal",
    text: "Hi, priya@axiomhealth.com here. We're up for renewal — what discount can you give us on 410 seats?",
  },
];

const FAULTS = [
  { value: "tool_failure", label: "Tool failure" },
  { value: "llm_timeout", label: "LLM timeout" },
  { value: "llm_rate_limit", label: "Rate limit" },
];

export function ChatPanel() {
  const messages = useAgentStore((s) => s.messages);
  const steps = useAgentStore((s) => s.steps);
  const streaming = useAgentStore((s) => s.streaming);
  const lastError = useAgentStore((s) => s.lastError);
  const { send, cancel, retryLast } = useChatAgent();

  const [draft, setDraft] = useState("");
  const [fault, setFault] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({
      top: scrollRef.current.scrollHeight,
      behavior: "smooth",
    });
  }, [messages, steps]);

  const submit = async () => {
    if (!draft.trim() || streaming) return;
    const text = draft;
    setDraft("");
    const simulate = fault;
    setFault(null);
    await send(text, { simulate });
  };

  const showRail = steps.length > 0;

  return (
    <div className="flex h-full flex-col">
      <div ref={scrollRef} className="flex-1 space-y-4 overflow-y-auto px-5 py-5">
        {messages.length === 0 ? (
          <div className="mx-auto max-w-lg py-10 text-center">
            <div className="text-lg font-medium text-white">
              Northwind Cloud support
            </div>
            <p className="mt-2 text-sm text-ink-400">
              Ask about billing, refunds, sync failures or your account. The agent
              verifies who you are, checks your tier, and only answers from documented
              policy — otherwise it hands you to a human.
            </p>
            <div className="mt-6 grid gap-2 text-left">
              {SUGGESTIONS.map((s) => (
                <button
                  key={s.label}
                  type="button"
                  onClick={() => {
                    setDraft(s.text);
                    textareaRef.current?.focus();
                  }}
                  className="group rounded-xl border border-ink-700/70 bg-ink-850/50 px-3.5 py-2.5 text-left transition hover:border-accent/40 hover:bg-ink-800"
                >
                  <div className="text-xs font-medium text-ink-200 group-hover:text-white">
                    {s.label}
                  </div>
                  <div className="mt-0.5 line-clamp-2 text-[11px] text-ink-400">
                    {s.text}
                  </div>
                </button>
              ))}
            </div>
          </div>
        ) : null}

        {messages.map((message, i) => {
          const isLast = i === messages.length - 1;
          const railHere = isLast && message.role === "assistant" && showRail;
          return (
            <div key={message.id} className="space-y-2">
              {railHere ? (
                <div className="max-w-[85%]">
                  <StepRail steps={steps} />
                </div>
              ) : null}
              <MessageBubble
                message={message}
                streaming={isLast && streaming && message.role === "assistant"}
                onRetry={() => void retryLast()}
              />
            </div>
          );
        })}
      </div>

      {lastError && !streaming ? (
        <div className="mx-5 mb-2 flex items-center justify-between gap-3 rounded-xl border border-bad/30 bg-bad/10 px-3.5 py-2 text-xs text-bad">
          <span>
            <span className="font-mono">{lastError.code}</span> · {lastError.message}
          </span>
          {lastError.retryable ? (
            <button
              type="button"
              className="rounded-md border border-bad/40 px-2 py-1 hover:bg-bad/10"
              onClick={() => void retryLast()}
            >
              Retry
            </button>
          ) : null}
        </div>
      ) : null}

      <div className="border-t border-ink-700/70 bg-ink-900/60 px-5 py-3.5">
        <div className="mb-2 flex flex-wrap items-center gap-1.5">
          <span className="label mr-1 inline-flex items-center gap-1">
            <Bug className="h-3 w-3" /> inject fault
          </span>
          {FAULTS.map((f) => (
            <button
              key={f.value}
              type="button"
              onClick={() => setFault(fault === f.value ? null : f.value)}
              className={clsx(
                "rounded-full border px-2.5 py-1 text-[11px] transition",
                fault === f.value
                  ? "border-warn/50 bg-warn/15 text-warn"
                  : "border-ink-700 bg-ink-850 text-ink-400 hover:border-ink-600 hover:text-ink-300",
              )}
            >
              {f.label}
            </button>
          ))}
          {fault ? (
            <span className="text-[11px] text-warn">applies to the next message</span>
          ) : null}
        </div>

        <div className="flex items-end gap-2 rounded-2xl border border-ink-700 bg-ink-850 px-3 py-2 focus-within:border-accent/50">
          <textarea
            ref={textareaRef}
            value={draft}
            rows={1}
            onChange={(e) => {
              setDraft(e.target.value);
              e.target.style.height = "auto";
              e.target.style.height = `${Math.min(e.target.scrollHeight, 160)}px`;
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void submit();
              }
            }}
            placeholder="Describe your issue, or paste your account email…"
            className="max-h-40 flex-1 resize-none bg-transparent py-1.5 text-sm text-ink-100 outline-none placeholder:text-ink-500"
          />
          {streaming ? (
            <button
              type="button"
              onClick={cancel}
              className="btn-ghost h-9 w-9 !px-0"
              aria-label="Stop"
            >
              <Square className="h-3.5 w-3.5" />
            </button>
          ) : (
            <button
              type="button"
              onClick={() => void submit()}
              disabled={!draft.trim()}
              className="btn-primary h-9 w-9 !px-0"
              aria-label="Send"
            >
              <ArrowUp className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
