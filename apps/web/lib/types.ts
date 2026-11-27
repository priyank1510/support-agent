/**
 * Wire types mirroring `services/agent/app/schemas.py`.
 * Keep the two in sync — the SSE payloads are parsed structurally, not validated.
 */

export type Role = "user" | "assistant" | "system" | "tool";
export type Channel = "chat" | "voice";
export type StepStatus = "started" | "completed" | "failed" | "skipped";
export type SpanKind = "llm" | "tool" | "retrieval" | "guardrail" | "node";

export interface Message {
  id: string;
  role: Role;
  content: string;
  channel: Channel;
  created_at: number;
}

export interface ToolCall {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
}

export interface ToolResult {
  tool_call_id: string;
  name: string;
  ok: boolean;
  data?: Record<string, unknown> | null;
  error?: { code: string; message: string; retryable: boolean } | null;
  latency_ms: number;
}

export interface RetrievedChunk {
  id: string;
  doc_id: string;
  title: string;
  section: string | null;
  text: string;
  score: number;
  tier_scope: string[];
  source: string | null;
}

export interface ConfidenceReport {
  top_score: number;
  mean_score: number;
  supporting_chunks: number;
  floor: number;
  answer_threshold: number;
  verdict: "grounded" | "weak" | "out_of_scope";
  grounding_score?: number | null;
  grounding_reason?: string | null;
}

export interface Usage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cost_usd: number;
}

export interface TraceSpan {
  id: string;
  name: string;
  kind: SpanKind;
  started_at: number;
  ended_at?: number | null;
  duration_ms?: number | null;
  status: "ok" | "error";
  model?: string | null;
  usage?: Usage | null;
  prompt_preview?: string | null;
  output_preview?: string | null;
  attributes: Record<string, unknown>;
}

export interface TurnMetrics {
  turn_id: string;
  channel: Channel;
  started_at: number;
  ended_at?: number | null;
  total_ms?: number | null;
  time_to_first_token_ms?: number | null;
  llm_ms: number;
  tool_ms: number;
  retrieval_ms: number;
  tool_calls: number;
  usage: Usage;
}

export interface StepRecord {
  step_id: string;
  label: string;
  status: StepStatus;
  detail?: string | null;
  kind: SpanKind;
  duration_ms?: number | null;
  at: number;
  turn_id: string;
}

/* ---------------------------------------------------------------- events */

interface EventBase {
  turn_id: string;
  at: number;
}

export type AgentEvent =
  | (EventBase & { type: "session"; session_id: string; channel: Channel })
  | (EventBase & {
      type: "step";
      step_id: string;
      label: string;
      status: StepStatus;
      detail?: string | null;
      kind: SpanKind;
      duration_ms?: number | null;
    })
  | (EventBase & { type: "token"; delta: string })
  | (EventBase & { type: "tool_call"; call: ToolCall })
  | (EventBase & { type: "tool_result"; result: ToolResult })
  | (EventBase & {
      type: "retrieval";
      query: string;
      chunks: RetrievedChunk[];
      confidence: ConfidenceReport;
    })
  | (EventBase & {
      type: "guardrail";
      name: string;
      passed: boolean;
      confidence?: ConfidenceReport | null;
      reason?: string | null;
    })
  | (EventBase & {
      type: "escalation";
      ticket_id: string;
      reason: string;
      summary: string;
      priority: string;
    })
  | (EventBase & { type: "trace"; span: TraceSpan })
  | (EventBase & { type: "metrics"; metrics: TurnMetrics })
  | (EventBase & {
      type: "error";
      code: string;
      message: string;
      retryable: boolean;
      fatal: boolean;
      detail?: string | null;
    })
  | (EventBase & {
      type: "done";
      message: Message;
      metrics: TurnMetrics;
      escalated: boolean;
    });

/* ------------------------------------------------------------- UI models */

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  channel: Channel;
  at: number;
  pending?: boolean;
  escalated?: boolean;
  withheld?: boolean;
  error?: { code: string; message: string; retryable: boolean } | null;
}

export interface Escalation {
  ticket_id: string;
  reason: string;
  summary: string;
  priority: string;
  at: number;
}

export interface RetrievalRecord {
  turn_id: string;
  query: string;
  chunks: RetrievedChunk[];
  confidence: ConfidenceReport;
  at: number;
}

export interface GuardrailRecord {
  name: string;
  passed: boolean;
  reason?: string | null;
  confidence?: ConfidenceReport | null;
  at: number;
  turn_id: string;
}

export interface DemoCustomer {
  customer_id: string;
  name: string;
  email: string;
  company: string;
  tier: string;
  contract_status: string;
  plan: string;
}

export interface HealthReport {
  status: string;
  environment: string;
  model: string;
  realtime_model: string;
  llm_provider: string;
  llm_configured: boolean;
  voice_enabled: boolean;
  embedding_provider: string;
  vector_backend: string;
  indexed_chunks: number;
  active_sessions: number;
  guardrails: {
    confidence_floor: number;
    answer_threshold: number;
    grounding_verifier: boolean;
    grounding_min_score: number;
  };
}

export type ConnectionState =
  | "idle"
  | "connecting"
  | "live"
  | "reconnecting"
  | "error"
  | "closed";
