"use client";

/**
 * WebRTC client for the OpenAI Realtime API.
 *
 * The browser negotiates directly with the realtime endpoint using a short-lived
 * ephemeral secret minted by our backend, so audio never makes an extra hop
 * through our server. Function calls emitted by the realtime model are handed
 * back to the app, which executes them against the backend's tool registry and
 * returns the output over the same data channel.
 *
 * Interruption handling: the session is created with server VAD and
 * `interrupt_response: true`, so the moment the customer speaks the server stops
 * generating. Locally we also mute the remote audio element immediately on
 * `input_audio_buffer.speech_started`, because the already-buffered audio would
 * otherwise keep playing for a few hundred milliseconds after barge-in.
 */

const REALTIME_URL = "https://api.openai.com/v1/realtime";

export interface RealtimeCallbacks {
  onConnectionChange: (state: "connecting" | "live" | "closed" | "error") => void;
  onUserTranscript: (text: string, final: boolean) => void;
  onAssistantTranscript: (text: string, final: boolean) => void;
  onSpeakingChange: (speaking: boolean) => void;
  onListeningChange: (listening: boolean) => void;
  onInterruption: () => void;
  onFunctionCall: (call: { callId: string; name: string; args: Record<string, unknown> }) => void;
  onError: (message: string) => void;
}

export interface RealtimeConnectOptions {
  clientSecret: string;
  model: string;
  callbacks: RealtimeCallbacks;
}

export class RealtimeVoiceClient {
  private pc: RTCPeerConnection | null = null;
  private dc: RTCDataChannel | null = null;
  private micStream: MediaStream | null = null;
  private audioEl: HTMLAudioElement | null = null;
  private audioCtx: AudioContext | null = null;
  private micAnalyser: AnalyserNode | null = null;
  private remoteAnalyser: AnalyserNode | null = null;
  private cb: RealtimeCallbacks | null = null;
  private assistantBuffer = "";
  private assistantSpeaking = false;

  get micAnalyserNode(): AnalyserNode | null {
    return this.micAnalyser;
  }

  get remoteAnalyserNode(): AnalyserNode | null {
    return this.remoteAnalyser;
  }

  async connect({ clientSecret, model, callbacks }: RealtimeConnectOptions): Promise<void> {
    this.cb = callbacks;
    callbacks.onConnectionChange("connecting");

    const pc = new RTCPeerConnection({
      iceServers: [{ urls: "stun:stun.l.google.com:19302" }],
    });
    this.pc = pc;

    // Remote audio sink.
    const audioEl = document.createElement("audio");
    audioEl.autoplay = true;
    audioEl.style.display = "none";
    document.body.appendChild(audioEl);
    this.audioEl = audioEl;

    const audioCtx = new (window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext)();
    this.audioCtx = audioCtx;

    pc.ontrack = (event) => {
      const [stream] = event.streams;
      if (!stream) return;
      audioEl.srcObject = stream;
      try {
        const source = audioCtx.createMediaStreamSource(stream);
        const analyser = audioCtx.createAnalyser();
        analyser.fftSize = 1024;
        analyser.smoothingTimeConstant = 0.75;
        source.connect(analyser);
        this.remoteAnalyser = analyser;
      } catch {
        /* analyser is cosmetic; never break playback for it */
      }
    };

    pc.onconnectionstatechange = () => {
      if (!this.pc) return;
      const state = this.pc.connectionState;
      if (state === "connected") callbacks.onConnectionChange("live");
      if (state === "failed") callbacks.onConnectionChange("error");
      if (state === "closed" || state === "disconnected")
        callbacks.onConnectionChange("closed");
    };

    // Microphone.
    const micStream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    this.micStream = micStream;
    for (const track of micStream.getAudioTracks()) pc.addTrack(track, micStream);
    try {
      const micSource = audioCtx.createMediaStreamSource(micStream);
      const micAnalyser = audioCtx.createAnalyser();
      micAnalyser.fftSize = 1024;
      micAnalyser.smoothingTimeConstant = 0.7;
      micSource.connect(micAnalyser);
      this.micAnalyser = micAnalyser;
    } catch {
      /* ignore */
    }

    // Event channel.
    const dc = pc.createDataChannel("oai-events");
    this.dc = dc;
    dc.onmessage = (event) => this.handleServerEvent(event.data as string);
    dc.onerror = () => callbacks.onError("Realtime data channel error");

    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);

    const response = await fetch(`${REALTIME_URL}?model=${encodeURIComponent(model)}`, {
      method: "POST",
      body: offer.sdp,
      headers: {
        Authorization: `Bearer ${clientSecret}`,
        "Content-Type": "application/sdp",
        "OpenAI-Beta": "realtime=v1",
      },
    });

    if (!response.ok) {
      const detail = await response.text();
      callbacks.onConnectionChange("error");
      throw new Error(`Realtime handshake failed (${response.status}): ${detail.slice(0, 200)}`);
    }

    await pc.setRemoteDescription({ type: "answer", sdp: await response.text() });
    if (audioCtx.state === "suspended") await audioCtx.resume();
  }

  private handleServerEvent(raw: string): void {
    const cb = this.cb;
    if (!cb) return;
    let event: Record<string, unknown>;
    try {
      event = JSON.parse(raw) as Record<string, unknown>;
    } catch {
      return;
    }
    const type = String(event.type ?? "");

    switch (type) {
      case "input_audio_buffer.speech_started":
        cb.onListeningChange(true);
        if (this.assistantSpeaking) {
          // Barge-in: cut local playback instantly, the server stops generating.
          this.stopPlaybackNow();
          this.assistantSpeaking = false;
          cb.onSpeakingChange(false);
          cb.onInterruption();
        }
        break;

      case "input_audio_buffer.speech_stopped":
        cb.onListeningChange(false);
        break;

      case "conversation.item.input_audio_transcription.delta":
        cb.onUserTranscript(String(event.delta ?? ""), false);
        break;

      case "conversation.item.input_audio_transcription.completed":
        cb.onUserTranscript(String(event.transcript ?? ""), true);
        break;

      case "response.audio_transcript.delta":
        if (!this.assistantSpeaking) {
          this.assistantSpeaking = true;
          cb.onSpeakingChange(true);
        }
        this.assistantBuffer += String(event.delta ?? "");
        cb.onAssistantTranscript(this.assistantBuffer, false);
        break;

      case "response.audio_transcript.done":
        cb.onAssistantTranscript(String(event.transcript ?? this.assistantBuffer), true);
        this.assistantBuffer = "";
        break;

      case "response.audio.done":
      case "response.done":
        if (this.assistantSpeaking) {
          this.assistantSpeaking = false;
          cb.onSpeakingChange(false);
        }
        this.restorePlayback();
        break;

      case "response.function_call_arguments.done": {
        let args: Record<string, unknown> = {};
        try {
          args = JSON.parse(String(event.arguments ?? "{}")) as Record<string, unknown>;
        } catch {
          args = {};
        }
        cb.onFunctionCall({
          callId: String(event.call_id ?? ""),
          name: String(event.name ?? ""),
          args,
        });
        break;
      }

      case "error": {
        const err = event.error as { message?: string } | undefined;
        cb.onError(err?.message ?? "Realtime API error");
        break;
      }

      default:
        break;
    }
  }

  private stopPlaybackNow(): void {
    if (!this.audioEl) return;
    this.audioEl.muted = true;
    this.audioEl.currentTime = this.audioEl.duration || this.audioEl.currentTime;
  }

  private restorePlayback(): void {
    if (this.audioEl) this.audioEl.muted = false;
  }

  /** Return a tool result to the model and ask it to continue speaking. */
  sendFunctionOutput(callId: string, output: unknown): void {
    this.send({
      type: "conversation.item.create",
      item: {
        type: "function_call_output",
        call_id: callId,
        output: typeof output === "string" ? output : JSON.stringify(output),
      },
    });
    this.send({ type: "response.create" });
  }

  /** Inject text into the conversation (used when chat and voice share memory). */
  sendUserText(text: string): void {
    this.send({
      type: "conversation.item.create",
      item: {
        type: "message",
        role: "user",
        content: [{ type: "input_text", text }],
      },
    });
    this.send({ type: "response.create" });
  }

  /** Manual barge-in from the UI's stop button. */
  cancelResponse(): void {
    this.stopPlaybackNow();
    this.send({ type: "response.cancel" });
    this.assistantSpeaking = false;
    this.cb?.onSpeakingChange(false);
    setTimeout(() => this.restorePlayback(), 120);
  }

  setMuted(muted: boolean): void {
    for (const track of this.micStream?.getAudioTracks() ?? []) {
      track.enabled = !muted;
    }
  }

  private send(payload: unknown): void {
    if (this.dc?.readyState === "open") {
      this.dc.send(JSON.stringify(payload));
    }
  }

  disconnect(): void {
    try {
      this.dc?.close();
    } catch {
      /* noop */
    }
    for (const track of this.micStream?.getTracks() ?? []) track.stop();
    try {
      this.pc?.close();
    } catch {
      /* noop */
    }
    if (this.audioEl) {
      this.audioEl.srcObject = null;
      this.audioEl.remove();
    }
    void this.audioCtx?.close().catch(() => undefined);

    this.pc = null;
    this.dc = null;
    this.micStream = null;
    this.audioEl = null;
    this.audioCtx = null;
    this.micAnalyser = null;
    this.remoteAnalyser = null;
    this.assistantBuffer = "";
    this.assistantSpeaking = false;
    this.cb?.onConnectionChange("closed");
  }
}
