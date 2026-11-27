"use client";

import { useEffect, useState } from "react";
import { ChatPanel } from "@/components/ChatPanel";
import { Header } from "@/components/Header";
import { ObservabilityDrawer } from "@/components/ObservabilityDrawer";
import { VoicePanel } from "@/components/VoicePanel";
import { fetchHealth } from "@/lib/api";
import { useAgentStore } from "@/lib/store";

export default function Page() {
  const [mode, setMode] = useState<"chat" | "voice">("chat");
  const setHealth = useAgentStore((s) => s.setHealth);

  useEffect(() => {
    let cancelled = false;
    const poll = async () => {
      try {
        const health = await fetchHealth();
        if (!cancelled) setHealth(health);
      } catch {
        if (!cancelled) setHealth(null);
      }
    };
    void poll();
    const timer = setInterval(() => void poll(), 20000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [setHealth]);

  return (
    <main className="mx-auto flex h-screen max-w-5xl flex-col px-4 py-4">
      <div className="panel flex min-h-0 flex-1 flex-col overflow-hidden">
        <Header mode={mode} onModeChange={setMode} />
        <div className="min-h-0 flex-1">
          {mode === "chat" ? <ChatPanel /> : <VoicePanel />}
        </div>
      </div>
      <ObservabilityDrawer />
    </main>
  );
}
