"use client";

import { useCallback, useEffect, useRef } from "react";
import { appendTranscript, createVoiceSession, executeVoiceTool } from "./api";
import { RealtimeVoiceClient } from "./realtime";
import { useAgentStore } from "./store";
import type { StepRecord } from "./types";

const TOOL_LABELS: Record<string, string> = {
  verify_customer_identity: "Verifying account identity",
  get_account_entitlements: "Checking subscription tier and contract",
  search_support_knowledge_base: "Searching the knowledge base",
  issue_refund: "Issuing refund",
  update_account_field: "Updating account",
  create_escalation_ticket: "Creating escalation ticket",
};

/**
 * Binds the realtime WebRTC client to the shared store, and routes every
 * function call the voice model makes through the backend tool registry so
 * voice and chat execute identical, policy-enforced actions.
 */
export function useVoiceAgent() {
  const clientRef = useRef<RealtimeVoiceClient | null>(null);
  const patchVoice = useAgentStore((s) => s.patchVoice);
  const pushVoiceMessage = useAgentStore((s) => s.pushVoiceMessage);
  const pushStep = useAgentStore((s) => s.pushStep);
  const noteInterruption = useAgentStore((s) => s.noteInterruption);
  const handleEvent = useAgentStore((s) => s.handleEvent);

  const runFunctionCall = useCallback(
    async (call: { callId: string; name: string; args: Record<string, unknown> }) => {
      const sessionId = useAgentStore.getState().sessionId;
      if (!sessionId) return;

      const label = TOOL_LABELS[call.name] ?? call.name;
      const stepId = `voice:${call.callId || Date.now()}`;
      const base: Omit<StepRecord, "status"> = {
        step_id: stepId,
        label,
        detail: describeArgs(call.name, call.args),
        kind: call.name === "search_support_knowledge_base" ? "retrieval" : "tool",
        at: Date.now(),
        turn_id: "voice",
      };
      pushStep({ ...base, status: "started" });

      try {
        const response = await executeVoiceTool({
          session_id: sessionId,
          call_id: call.callId,
          name: call.name,
          arguments: call.args,
        });

        pushStep({
          ...base,
          status: response.result.ok ? "completed" : "failed",
          duration_ms: response.result.latency_ms,
          detail: response.result.ok
            ? describeResult(call.name, response.result.data ?? {})
            : (response.result.error?.message ?? "failed"),
        });

        if (response.confidence) {
          handleEvent({
            type: "guardrail",
            turn_id: "voice",
            at: Date.now(),
            name: "retrieval_confidence",
            passed:
              (response.confidence as { verdict?: string }).verdict !== "out_of_scope",
            confidence: response.confidence as never,
            reason: "voice retrieval",
          });
          handleEvent({
            type: "retrieval",
            turn_id: "voice",
            at: Date.now(),
            query: String(call.args.query ?? ""),
            chunks: response.chunks as never,
            confidence: response.confidence as never,
          });
        }

        if (response.session.identity_verified) {
          useAgentStore.setState({
            identity: {
              verified: true,
              name: response.session.customer_name,
              tier: response.session.tier,
              contract_status: response.session.contract_status,
            },
          });
        }

        clientRef.current?.sendFunctionOutput(
          call.callId,
          response.result.ok ? response.result.data : { error: response.result.error },
        );
      } catch (error) {
        pushStep({
          ...base,
          status: "failed",
          detail: error instanceof Error ? error.message : "tool call failed",
        });
        clientRef.current?.sendFunctionOutput(call.callId, {
          error: "The tool could not be reached. Tell the customer and offer to escalate.",
        });
      }
    },
    [handleEvent, pushStep],
  );

  const connect = useCallback(async () => {
    if (clientRef.current) return;
    patchVoice({ connection: "connecting", error: null });

    try {
      const session = await createVoiceSession(useAgentStore.getState().sessionId);
      useAgentStore.setState({ sessionId: session.session_id });

      const client = new RealtimeVoiceClient();
      clientRef.current = client;

      await client.connect({
        clientSecret: session.client_secret,
        model: session.model,
        callbacks: {
          onConnectionChange: (state) =>
            patchVoice({
              connection:
                state === "live"
                  ? "live"
                  : state === "connecting"
                    ? "connecting"
                    : state === "error"
                      ? "error"
                      : "closed",
            }),
          onListeningChange: (listening) => patchVoice({ listening }),
          onSpeakingChange: (speaking) => patchVoice({ speaking }),
          onInterruption: () => noteInterruption(),
          onUserTranscript: (text, final) => {
            if (final) {
              patchVoice({ partialUser: "" });
              if (text.trim()) {
                pushVoiceMessage("user", text.trim());
                void appendTranscript(
                  useAgentStore.getState().sessionId ?? "",
                  "user",
                  text.trim(),
                ).catch(() => undefined);
              }
            } else {
              patchVoice({ partialUser: text });
            }
          },
          onAssistantTranscript: (text, final) => {
            if (final) {
              patchVoice({ partialAssistant: "" });
              if (text.trim()) {
                pushVoiceMessage("assistant", text.trim());
                void appendTranscript(
                  useAgentStore.getState().sessionId ?? "",
                  "assistant",
                  text.trim(),
                ).catch(() => undefined);
              }
            } else {
              patchVoice({ partialAssistant: text });
            }
          },
          onFunctionCall: (call) => void runFunctionCall(call),
          onError: (message) => patchVoice({ error: message }),
        },
      });
    } catch (error) {
      clientRef.current?.disconnect();
      clientRef.current = null;
      patchVoice({
        connection: "error",
        error:
          error instanceof Error
            ? error.message
            : "Could not start voice mode. Check microphone permission and the API key.",
      });
    }
  }, [noteInterruption, patchVoice, pushVoiceMessage, runFunctionCall]);

  const disconnect = useCallback(() => {
    clientRef.current?.disconnect();
    clientRef.current = null;
    patchVoice({
      connection: "idle",
      listening: false,
      speaking: false,
      partialUser: "",
      partialAssistant: "",
    });
  }, [patchVoice]);

  const setMuted = useCallback(
    (muted: boolean) => {
      clientRef.current?.setMuted(muted);
      patchVoice({ muted });
    },
    [patchVoice],
  );

  const interrupt = useCallback(() => {
    clientRef.current?.cancelResponse();
    noteInterruption();
  }, [noteInterruption]);

  useEffect(() => () => clientRef.current?.disconnect(), []);

  return {
    connect,
    disconnect,
    setMuted,
    interrupt,
    getMicAnalyser: () => clientRef.current?.micAnalyserNode ?? null,
    getRemoteAnalyser: () => clientRef.current?.remoteAnalyserNode ?? null,
  };
}

function describeArgs(name: string, args: Record<string, unknown>): string | null {
  if (name === "search_support_knowledge_base") return `“${String(args.query ?? "")}”`;
  if (name === "verify_customer_identity") return String(args.identifier ?? "");
  if (name === "issue_refund") return `$${String(args.amount_usd ?? "")}`;
  if (name === "update_account_field") return `${args.field} → ${args.value}`;
  return null;
}

function describeResult(name: string, data: Record<string, unknown>): string | null {
  if (name === "verify_customer_identity")
    return data.verified ? `${data.name} · ${data.tier}` : "no match";
  if (name === "get_account_entitlements") return String(data.tier ?? "");
  if (name === "search_support_knowledge_base") {
    const confidence = data.confidence as { verdict?: string; top_score?: number } | undefined;
    return `${(data.passages as unknown[] | undefined)?.length ?? 0} passages · ${confidence?.verdict ?? ""}`;
  }
  if (name === "issue_refund")
    return data.approved ? `approved ${data.refund_id}` : `denied · ${data.denial_code}`;
  if (name === "create_escalation_ticket") return String(data.ticket_id ?? "");
  return null;
}
