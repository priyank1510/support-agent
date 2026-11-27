"use client";

import { create } from "zustand";
import type {
  AgentEvent,
  ChatMessage,
  ConnectionState,
  Escalation,
  GuardrailRecord,
  HealthReport,
  RetrievalRecord,
  StepRecord,
  TraceSpan,
  TurnMetrics,
  Usage,
} from "./types";

const EMPTY_USAGE: Usage = {
  prompt_tokens: 0,
  completion_tokens: 0,
  total_tokens: 0,
  cost_usd: 0,
};

export interface VoiceState {
  connection: ConnectionState;
  muted: boolean;
  listening: boolean;
  speaking: boolean;
  interruptions: number;
  partialUser: string;
  partialAssistant: string;
  error: string | null;
}

const INITIAL_VOICE: VoiceState = {
  connection: "idle",
  muted: false,
  listening: false,
  speaking: false,
  interruptions: 0,
  partialUser: "",
  partialAssistant: "",
  error: null,
};

export interface AgentStore {
  sessionId: string | null;
  messages: ChatMessage[];
  steps: StepRecord[];
  activeTurnId: string | null;
  streaming: boolean;
  traces: TraceSpan[];
  turnMetrics: TurnMetrics[];
  retrievals: RetrievalRecord[];
  guardrails: GuardrailRecord[];
  escalations: Escalation[];
  totals: Usage;
  lastError: { code: string; message: string; retryable: boolean } | null;
  lastUserMessage: string | null;
  health: HealthReport | null;
  drawerOpen: boolean;
  voice: VoiceState;
  identity: {
    verified: boolean;
    name: string | null;
    tier: string | null;
    contract_status: string | null;
  };

  // actions
  setHealth: (health: HealthReport | null) => void;
  toggleDrawer: (open?: boolean) => void;
  beginTurn: (text: string, channel: "chat" | "voice") => void;
  handleEvent: (event: AgentEvent) => void;
  failTurn: (error: { code: string; message: string; retryable: boolean }) => void;
  reset: () => void;
  clearError: () => void;

  // voice
  patchVoice: (patch: Partial<VoiceState>) => void;
  noteInterruption: () => void;
  pushVoiceMessage: (role: "user" | "assistant", content: string) => void;
  pushStep: (step: StepRecord) => void;
}

function mergeUsage(a: Usage, b: Usage): Usage {
  return {
    prompt_tokens: a.prompt_tokens + b.prompt_tokens,
    completion_tokens: a.completion_tokens + b.completion_tokens,
    total_tokens: a.total_tokens + b.total_tokens,
    cost_usd: Number((a.cost_usd + b.cost_usd).toFixed(6)),
  };
}

export const useAgentStore = create<AgentStore>((set, get) => ({
  sessionId: null,
  messages: [],
  steps: [],
  activeTurnId: null,
  streaming: false,
  traces: [],
  turnMetrics: [],
  retrievals: [],
  guardrails: [],
  escalations: [],
  totals: EMPTY_USAGE,
  lastError: null,
  lastUserMessage: null,
  health: null,
  drawerOpen: false,
  voice: INITIAL_VOICE,
  identity: { verified: false, name: null, tier: null, contract_status: null },

  setHealth: (health) => set({ health }),
  toggleDrawer: (open) =>
    set((s) => ({ drawerOpen: open === undefined ? !s.drawerOpen : open })),
  clearError: () => set({ lastError: null }),

  beginTurn: (text, channel) =>
    set((s) => ({
      streaming: true,
      lastError: null,
      lastUserMessage: text,
      steps: [],
      messages: [
        ...s.messages,
        {
          id: `local_${Date.now()}`,
          role: "user",
          content: text,
          channel,
          at: Date.now(),
        },
        {
          id: `pending_${Date.now()}`,
          role: "assistant",
          content: "",
          channel,
          at: Date.now(),
          pending: true,
        },
      ],
    })),

  failTurn: (error) =>
    set((s) => {
      const messages = [...s.messages];
      const last = messages[messages.length - 1];
      if (last && last.pending) {
        messages[messages.length - 1] = {
          ...last,
          pending: false,
          content: last.content || error.message,
          error,
        };
      }
      return { streaming: false, lastError: error, messages };
    }),

  pushStep: (step) => set((s) => ({ steps: upsertStep(s.steps, step) })),

  pushVoiceMessage: (role, content) =>
    set((s) => ({
      messages: [
        ...s.messages,
        {
          id: `voice_${role}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
          role,
          content,
          channel: "voice",
          at: Date.now(),
        },
      ],
    })),

  patchVoice: (patch) => set((s) => ({ voice: { ...s.voice, ...patch } })),
  noteInterruption: () =>
    set((s) => ({
      voice: { ...s.voice, interruptions: s.voice.interruptions + 1, speaking: false },
    })),

  reset: () =>
    set({
      sessionId: null,
      messages: [],
      steps: [],
      activeTurnId: null,
      streaming: false,
      traces: [],
      turnMetrics: [],
      retrievals: [],
      guardrails: [],
      escalations: [],
      totals: EMPTY_USAGE,
      lastError: null,
      lastUserMessage: null,
      voice: INITIAL_VOICE,
      identity: { verified: false, name: null, tier: null, contract_status: null },
    }),

  handleEvent: (event) => {
    const state = get();
    switch (event.type) {
      case "session":
        set({ sessionId: event.session_id, activeTurnId: event.turn_id });
        break;

      case "step":
        set((s) => ({
          steps: upsertStep(s.steps, {
            step_id: event.step_id,
            label: event.label,
            status: event.status,
            detail: event.detail ?? null,
            kind: event.kind,
            duration_ms: event.duration_ms ?? null,
            at: event.at,
            turn_id: event.turn_id,
          }),
        }));
        break;

      case "token":
        set((s) => {
          const messages = [...s.messages];
          const idx = messages.length - 1;
          const last = messages[idx];
          if (last && last.role === "assistant") {
            messages[idx] = { ...last, content: last.content + event.delta };
          }
          return { messages };
        });
        break;

      case "tool_result": {
        // Keep the identity chip in the header live as tools resolve.
        const data = event.result.data as Record<string, unknown> | undefined;
        if (event.result.name === "verify_customer_identity" && data?.verified) {
          set({
            identity: {
              verified: true,
              name: String(data.name ?? ""),
              tier: String(data.tier ?? ""),
              contract_status: String(data.contract_status ?? ""),
            },
          });
        }
        break;
      }

      case "retrieval":
        set((s) => ({
          retrievals: [
            {
              turn_id: event.turn_id,
              query: event.query,
              chunks: event.chunks,
              confidence: event.confidence,
              at: event.at,
            },
            ...s.retrievals,
          ].slice(0, 25),
        }));
        break;

      case "guardrail":
        set((s) => ({
          guardrails: [
            {
              name: event.name,
              passed: event.passed,
              reason: event.reason ?? null,
              confidence: event.confidence ?? null,
              at: event.at,
              turn_id: event.turn_id,
            },
            ...s.guardrails,
          ].slice(0, 40),
        }));
        break;

      case "escalation":
        set((s) => ({
          escalations: [
            {
              ticket_id: event.ticket_id,
              reason: event.reason,
              summary: event.summary,
              priority: event.priority,
              at: event.at,
            },
            ...s.escalations,
          ],
          // Anything streamed before the guardrail tripped is discarded.
          messages: s.messages.map((m, i) =>
            i === s.messages.length - 1 && m.pending
              ? { ...m, content: "", withheld: m.content.length > 0 }
              : m,
          ),
        }));
        break;

      case "trace":
        set((s) => ({ traces: [event.span, ...s.traces].slice(0, 120) }));
        break;

      case "metrics":
        set((s) => ({
          turnMetrics: [event.metrics, ...s.turnMetrics].slice(0, 40),
          totals: mergeUsage(s.totals, event.metrics.usage),
        }));
        break;

      case "error":
        set({
          lastError: {
            code: event.code,
            message: event.message,
            retryable: event.retryable,
          },
        });
        break;

      case "done":
        set((s) => {
          const messages = [...s.messages];
          const idx = messages.length - 1;
          const last = messages[idx];
          if (last && last.pending) {
            messages[idx] = {
              ...last,
              id: event.message.id,
              content: event.message.content,
              pending: false,
              escalated: event.escalated,
              withheld: last.withheld,
            };
          }
          return { messages, streaming: false, activeTurnId: null };
        });
        break;

      default:
        break;
    }
    void state;
  },
}));

function upsertStep(steps: StepRecord[], step: StepRecord): StepRecord[] {
  const idx = steps.findIndex((s) => s.step_id === step.step_id);
  if (idx === -1) return [...steps, step];
  const next = [...steps];
  next[idx] = { ...next[idx], ...step };
  return next;
}
