"use client";

import { useCallback, useRef } from "react";
import { ApiError, streamChat } from "./api";
import { useAgentStore } from "./store";

export interface SendOptions {
  simulate?: string | null;
}

export function useChatAgent() {
  const abortRef = useRef<AbortController | null>(null);
  const beginTurn = useAgentStore((s) => s.beginTurn);
  const handleEvent = useAgentStore((s) => s.handleEvent);
  const failTurn = useAgentStore((s) => s.failTurn);

  const send = useCallback(
    async (text: string, options: SendOptions = {}) => {
      const trimmed = text.trim();
      if (!trimmed) return;

      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      beginTurn(trimmed, "chat");
      try {
        await streamChat({
          sessionId: useAgentStore.getState().sessionId,
          message: trimmed,
          simulate: options.simulate ?? null,
          signal: controller.signal,
          onEvent: handleEvent,
        });
        // The server always ends with `done`; if the socket closed first the
        // bubble is still pending, so settle it rather than spinning forever.
        const state = useAgentStore.getState();
        if (state.streaming) {
          failTurn({
            code: "stream_closed",
            message: "The connection dropped before the answer finished.",
            retryable: true,
          });
        }
      } catch (error) {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError) {
          failTurn({
            code: error.code,
            message: error.message,
            retryable: error.retryable,
          });
        } else {
          failTurn({
            code: "network",
            message:
              error instanceof Error
                ? `Could not reach the agent service: ${error.message}`
                : "Could not reach the agent service.",
            retryable: true,
          });
        }
      }
    },
    [beginTurn, handleEvent, failTurn],
  );

  const cancel = useCallback(() => {
    abortRef.current?.abort();
    failTurn({ code: "cancelled", message: "Stopped.", retryable: true });
  }, [failTurn]);

  const retryLast = useCallback(
    async (options: SendOptions = {}) => {
      const { lastUserMessage, messages } = useAgentStore.getState();
      if (!lastUserMessage) return;
      // Drop the failed exchange before replaying it.
      useAgentStore.setState({ messages: messages.slice(0, -2) });
      await send(lastUserMessage, options);
    },
    [send],
  );

  return { send, cancel, retryLast };
}
