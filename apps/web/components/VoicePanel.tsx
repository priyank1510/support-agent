"use client";

import clsx from "clsx";
import {
  Hand,
  Mic,
  MicOff,
  PhoneOff,
  Radio,
  Volume2,
  Zap,
} from "lucide-react";
import { useEffect, useRef } from "react";
import { useAgentStore } from "@/lib/store";
import { useVoiceAgent } from "@/lib/useVoiceAgent";
import { StepRail } from "./StepRail";
import { Waveform } from "./Waveform";
import { Chip } from "./ui";

export function VoicePanel() {
  const voice = useAgentStore((s) => s.voice);
  const health = useAgentStore((s) => s.health);
  const messages = useAgentStore((s) => s.messages);
  const steps = useAgentStore((s) => s.steps);
  const { connect, disconnect, setMuted, interrupt, getMicAnalyser, getRemoteAnalyser } =
    useVoiceAgent();

  const scrollRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    scrollRef.current?.scrollTo({
      top: scrollRef.current.scrollHeight,
      behavior: "smooth",
    });
  }, [messages, voice.partialUser, voice.partialAssistant]);

  const live = voice.connection === "live";
  const connecting = voice.connection === "connecting";
  // The server tells us whether realtime credentials exist, so the UI offers a
  // clear explanation instead of a button that always fails.
  const voiceUnavailable = health !== null && !health.voice_enabled && !live;

  return (
    <div className="flex h-full flex-col">
      {/* ---- live state header ---- */}
      <div className="border-b border-ink-700/70 px-5 py-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span
              className={clsx(
                "relative flex h-2.5 w-2.5 items-center justify-center rounded-full",
                live ? "bg-good" : connecting ? "bg-warn" : "bg-ink-500",
              )}
            >
              {live ? (
                <span className="absolute h-2.5 w-2.5 animate-pulseRing rounded-full bg-good" />
              ) : null}
            </span>
            <span className="text-sm font-medium text-white">
              {live
                ? voice.speaking
                  ? "Agent speaking"
                  : voice.listening
                    ? "Listening"
                    : "Live — go ahead"
                : connecting
                  ? "Connecting…"
                  : voice.connection === "error"
                    ? "Voice unavailable"
                    : "Voice off"}
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            {voice.interruptions > 0 ? (
              <Chip tone="accent">
                <Zap className="h-3 w-3" /> {voice.interruptions} interruption
                {voice.interruptions === 1 ? "" : "s"}
              </Chip>
            ) : null}
            <Chip tone={live ? "good" : "neutral"}>
              <Radio className="h-3 w-3" /> WebRTC
            </Chip>
          </div>
        </div>

        {/* ---- waveforms ---- */}
        <div className="mt-4 grid grid-cols-2 gap-3">
          <div className="rounded-xl border border-ink-700/70 bg-ink-850/50 px-3 py-2">
            <div className="label flex items-center gap-1">
              <Mic className="h-3 w-3" /> you
            </div>
            <Waveform
              getAnalyser={getMicAnalyser}
              color="#5b8cff"
              active={live && !voice.muted}
            />
          </div>
          <div className="rounded-xl border border-ink-700/70 bg-ink-850/50 px-3 py-2">
            <div className="label flex items-center gap-1">
              <Volume2 className="h-3 w-3" /> agent
            </div>
            <Waveform getAnalyser={getRemoteAnalyser} color="#3ecf8e" active={live} />
          </div>
        </div>

        {voice.error ? (
          <div className="mt-3 rounded-lg border border-bad/30 bg-bad/10 px-3 py-2 text-[11px] text-bad">
            {voice.error}
          </div>
        ) : null}
      </div>

      {/* ---- transcript ---- */}
      <div ref={scrollRef} className="flex-1 space-y-3 overflow-y-auto px-5 py-4">
        {messages.length === 0 && !live ? (
          <div className="mx-auto max-w-md py-10 text-center text-sm text-ink-400">
            Start voice mode and say something like{" "}
            <span className="text-ink-200">
              “Hi, this is Dana from Brightloom, I think I was charged twice.”
            </span>
            <div className="mt-3 text-xs text-ink-500">
              Interrupt the agent at any point — it stops mid-sentence and listens.
            </div>
          </div>
        ) : null}

        {messages.map((m) => (
          <div
            key={m.id}
            className={clsx("flex", m.role === "user" ? "justify-end" : "justify-start")}
          >
            <div
              className={clsx(
                "max-w-[85%] rounded-2xl px-3.5 py-2 text-sm",
                m.role === "user"
                  ? "rounded-br-md bg-accent/90 text-white"
                  : "rounded-bl-md border border-ink-700/70 bg-ink-850/80 text-ink-200",
              )}
            >
              {m.content}
            </div>
          </div>
        ))}

        {voice.partialUser ? (
          <div className="flex justify-end">
            <div className="max-w-[85%] rounded-2xl rounded-br-md border border-accent/40 bg-accent/10 px-3.5 py-2 text-sm text-ink-200">
              {voice.partialUser}
            </div>
          </div>
        ) : null}
        {voice.partialAssistant ? (
          <div className="flex justify-start">
            <div className="caret max-w-[85%] rounded-2xl rounded-bl-md border border-ink-700/70 bg-ink-850/60 px-3.5 py-2 text-sm text-ink-300">
              {voice.partialAssistant}
            </div>
          </div>
        ) : null}

        {steps.length > 0 ? (
          <div className="max-w-[85%]">
            <StepRail steps={steps} dense />
          </div>
        ) : null}
      </div>

      {/* ---- controls ---- */}
      <div className="flex flex-col items-center justify-center gap-2 border-t border-ink-700/70 bg-ink-900/60 px-5 py-4">
        {voiceUnavailable ? (
          <div className="text-center">
            <button type="button" disabled className="btn-primary">
              <Mic className="h-4 w-4" /> Start voice
            </button>
            <p className="mt-2 max-w-sm text-[11px] text-ink-400">
              Voice needs an OpenAI Realtime key on the server. Chat, retrieval and
              the tool chain work without it.
            </p>
          </div>
        ) : !live && !connecting ? (
          <button type="button" onClick={() => void connect()} className="btn-primary">
            <Mic className="h-4 w-4" /> Start voice
          </button>
        ) : (
          <>
            <button
              type="button"
              onClick={() => setMuted(!voice.muted)}
              className={clsx("btn-ghost", voice.muted && "border-warn/50 text-warn")}
              disabled={!live}
            >
              {voice.muted ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
              {voice.muted ? "Unmute" : "Mute"}
            </button>
            <button
              type="button"
              onClick={interrupt}
              className="btn-ghost"
              disabled={!voice.speaking}
              title="Cut the agent off (same path as speaking over it)"
            >
              <Hand className="h-4 w-4" /> Interrupt
            </button>
            <button
              type="button"
              onClick={disconnect}
              className="btn bg-bad/15 text-bad hover:bg-bad/25"
            >
              <PhoneOff className="h-4 w-4" /> End
            </button>
          </>
        )}
      </div>
    </div>
  );
}
