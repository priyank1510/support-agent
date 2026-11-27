import type { AgentEvent, DemoCustomer, HealthReport } from "./types";

/**
 * In dev the Next rewrite proxies to FastAPI, so the default base is "" and the
 * browser stays same-origin. In production set NEXT_PUBLIC_AGENT_API_URL to the
 * deployed backend origin.
 */
/**
 * Normalise the configured origin.
 *
 * Values typed into (or piped at) a deployment dashboard routinely arrive with
 * surrounding whitespace, a trailing slash, or a UTF-8 BOM — the last of which
 * produces a request to `/%EF%BB%BFhttps:/...` that 404s with no obvious cause.
 */
function normaliseBase(raw: string | undefined): string {
  return (raw ?? "")
    .replace(/^﻿/, "")
    .trim()
    .replace(/\/+$/, "");
}

export const API_BASE = normaliseBase(process.env.NEXT_PUBLIC_AGENT_API_URL);

export function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly code: string = "internal",
    readonly status: number = 0,
    readonly retryable: boolean = false,
    readonly retryAfter?: number,
  ) {
    super(message);
  }
}

async function toApiError(response: Response): Promise<ApiError> {
  let code = "internal";
  let message = `Request failed (${response.status})`;
  let retryable = response.status >= 500 || response.status === 429;
  let retryAfter: number | undefined;
  try {
    const body = (await response.json()) as Record<string, unknown>;
    code = String(body.code ?? code);
    message = String(body.message ?? message);
    retryable = Boolean(body.retryable ?? retryable);
    if (typeof body.retry_after === "number") retryAfter = body.retry_after;
  } catch {
    /* non-JSON error body */
  }
  return new ApiError(message, code, response.status, retryable, retryAfter);
}

export async function getJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(apiUrl(path), {
    ...init,
    headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!response.ok) throw await toApiError(response);
  return (await response.json()) as T;
}

export const fetchHealth = () => getJson<HealthReport>("/health");

export const fetchDemoCustomers = () =>
  getJson<{ customers: DemoCustomer[] }>("/api/demo/customers");

export interface VoiceSession {
  session_id: string;
  client_secret: string;
  expires_at: number;
  model: string;
  voice: string;
  instructions: string;
  tools: unknown[];
}

export const createVoiceSession = (sessionId: string | null) =>
  getJson<VoiceSession>("/api/voice/session", {
    method: "POST",
    body: JSON.stringify({ session_id: sessionId }),
  });

export interface VoiceToolResponse {
  result: {
    tool_call_id: string;
    name: string;
    ok: boolean;
    data?: Record<string, unknown> | null;
    error?: { code: string; message: string } | null;
    latency_ms: number;
  };
  confidence: Record<string, unknown> | null;
  chunks: unknown[];
  session: {
    identity_verified: boolean;
    customer_name: string | null;
    tier: string | null;
    contract_status: string | null;
    escalation_ticket_ids: string[];
  };
}

export const executeVoiceTool = (payload: {
  session_id: string;
  call_id: string;
  name: string;
  arguments: Record<string, unknown>;
}) =>
  getJson<VoiceToolResponse>("/api/voice/tool", {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const appendTranscript = (
  sessionId: string,
  role: "user" | "assistant",
  content: string,
) =>
  getJson<{ ok: boolean }>(
    `/api/voice/transcript?session_id=${encodeURIComponent(sessionId)}`,
    { method: "POST", body: JSON.stringify({ role, content, channel: "voice" }) },
  );

/* ------------------------------------------------------------------ SSE */

export interface StreamChatOptions {
  sessionId: string | null;
  message: string;
  simulate?: string | null;
  signal?: AbortSignal;
  onEvent: (event: AgentEvent) => void;
}

/**
 * POST + streamed response body. `EventSource` only does GET, and the request
 * carries a body, so the SSE frame format is parsed by hand here.
 */
export async function streamChat({
  sessionId,
  message,
  simulate,
  signal,
  onEvent,
}: StreamChatOptions): Promise<void> {
  const response = await fetch(apiUrl("/api/chat/stream"), {
    method: "POST",
    headers: { "content-type": "application/json", accept: "text/event-stream" },
    body: JSON.stringify({
      session_id: sessionId,
      message,
      simulate: simulate ?? null,
    }),
    signal,
  });

  if (!response.ok) throw await toApiError(response);
  if (!response.body) throw new ApiError("Streaming is not supported here", "internal");

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let boundary = buffer.indexOf("\n\n");
    while (boundary !== -1) {
      const frame = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      boundary = buffer.indexOf("\n\n");

      const dataLines = frame
        .split("\n")
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).trim());
      if (dataLines.length === 0) continue; // heartbeat comment

      try {
        onEvent(JSON.parse(dataLines.join("\n")) as AgentEvent);
      } catch {
        /* ignore malformed frame rather than killing the stream */
      }
    }
  }
}
