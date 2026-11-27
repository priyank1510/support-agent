"use client";

import { useEffect, useRef } from "react";

/**
 * Canvas waveform driven by a live `AnalyserNode`.
 *
 * Two bands are drawn from one component: the customer's microphone and the
 * agent's output. The analyser is read every animation frame; when there is no
 * analyser yet (before connect) it draws a flat idle line so the control never
 * looks broken.
 */
export function Waveform({
  getAnalyser,
  color,
  active,
  height = 56,
  bars = 48,
}: {
  getAnalyser: () => AnalyserNode | null;
  color: string;
  active: boolean;
  height?: number;
  bars?: number;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const frameRef = useRef<number | null>(null);
  const levelsRef = useRef<number[]>(new Array(bars).fill(0));

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let buffer: Uint8Array | null = null;

    const draw = () => {
      frameRef.current = requestAnimationFrame(draw);
      const dpr = window.devicePixelRatio || 1;
      const width = canvas.clientWidth;
      if (canvas.width !== width * dpr || canvas.height !== height * dpr) {
        canvas.width = width * dpr;
        canvas.height = height * dpr;
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, height);

      const analyser = getAnalyser();
      let level = 0;
      if (analyser && active) {
        if (!buffer || buffer.length !== analyser.frequencyBinCount) {
          buffer = new Uint8Array(analyser.frequencyBinCount);
        }
        analyser.getByteTimeDomainData(buffer);
        let sum = 0;
        for (let i = 0; i < buffer.length; i += 1) {
          const v = (buffer[i]! - 128) / 128;
          sum += v * v;
        }
        level = Math.min(1, Math.sqrt(sum / buffer.length) * 3.2);
      }

      const levels = levelsRef.current;
      levels.shift();
      levels.push(level);

      const gap = 2;
      const barWidth = Math.max(2, (width - gap * (bars - 1)) / bars);
      ctx.fillStyle = color;

      for (let i = 0; i < bars; i += 1) {
        const value = levels[i] ?? 0;
        const h = Math.max(2, value * (height - 6));
        const x = i * (barWidth + gap);
        const y = (height - h) / 2;
        ctx.globalAlpha = value < 0.02 ? 0.18 : 0.35 + value * 0.65;
        const r = Math.min(barWidth / 2, 2);
        ctx.beginPath();
        ctx.roundRect(x, y, barWidth, h, r);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
    };

    draw();
    return () => {
      if (frameRef.current !== null) cancelAnimationFrame(frameRef.current);
    };
  }, [active, bars, color, getAnalyser, height]);

  return <canvas ref={canvasRef} style={{ width: "100%", height }} aria-hidden />;
}
