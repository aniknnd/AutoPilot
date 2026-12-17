import { useEffect, useRef } from "react";
import { useVoiceStore } from "../../stores/voiceStore";

/**
 * Canvas waveform. Bars react to the real microphone level while LISTENING;
 * in other states they breathe gently so the interface still feels alive
 * without faking microphone input.
 */
export function Waveform() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const state = useVoiceStore((s) => s.state);
  const levelRef = useRef(0);
  const stateRef = useRef(state);
  stateRef.current = state;

  useEffect(() => {
    useVoiceStore.subscribe((s) => { levelRef.current = s.level; });
  }, []);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    let raf = 0;
    let t = 0;

    const draw = () => {
      t += 0.04;
      const { width: w, height: h } = canvas;
      ctx.clearRect(0, 0, w, h);
      const bars = 56;
      const gap = w / bars;
      const listening = stateRef.current === "LISTENING";
      const thinking = stateRef.current === "THINKING" || stateRef.current === "PROCESSING_AUDIO";
      for (let i = 0; i < bars; i++) {
        const centre = 1 - Math.abs(i - bars / 2) / (bars / 2);
        const wave = Math.abs(Math.sin(t * 2 + i * 0.45));
        const amp = listening
          ? 0.15 + levelRef.current * 2.2 * wave * centre + 0.08 * wave
          : thinking
            ? 0.1 + 0.18 * wave * centre
            : 0.06 + 0.05 * Math.sin(t + i * 0.3) * centre;
        const bh = Math.max(4, Math.min(h * 0.92, amp * h * 0.5));
        const grad = ctx.createLinearGradient(0, (h - bh) / 2, 0, (h + bh) / 2);
        grad.addColorStop(0, "#5eead4");
        grad.addColorStop(1, "#818cf8");
        ctx.fillStyle = grad;
        const x = i * gap + gap * 0.28;
        const bw = gap * 0.44;
        const y = (h - bh) / 2;
        ctx.beginPath();
        ctx.roundRect(x, y, bw, bh, bw / 2);
        ctx.fill();
      }
      raf = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(raf);
  }, []);

  return <canvas ref={canvasRef} width={560} height={96} className="h-24 w-full max-w-xl" aria-hidden />;
}
