import { useCallback, useEffect, useRef } from "react";
import { useVoiceStore } from "../stores/voiceStore";

/**
 * Push-to-talk microphone capture (Phase 4).
 *
 * Records real microphone audio, drives the waveform with a live analyser
 * level, and resolves stopListening() with the recorded Blob so Home can
 * send it to POST /api/voice/transcribe. Audio is never persisted locally.
 */
export function useVoice() {
  const mediaRef = useRef<MediaStream | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const stopResolveRef = useRef<((blob: Blob | null) => void) | null>(null);
  const rafRef = useRef<number>(0);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const setState = useVoiceStore((s) => s.setState);
  const setLevel = useVoiceStore((s) => s.setLevel);
  const setNotice = useVoiceStore((s) => s.setNotice);
  const state = useVoiceStore((s) => s.state);

  const stopLevelLoop = useCallback(() => {
    cancelAnimationFrame(rafRef.current);
    setLevel(0);
  }, [setLevel]);

  const cleanupStream = useCallback(() => {
    stopLevelLoop();
    mediaRef.current?.getTracks().forEach((t) => t.stop());
    mediaRef.current = null;
    recorderRef.current = null;
    audioCtxRef.current?.close().catch(() => undefined);
    audioCtxRef.current = null;
  }, [stopLevelLoop]);

  useEffect(() => cleanupStream, [cleanupStream]);

  const startListening = useCallback(async () => {
    setNotice(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaRef.current = stream;
      const ctx = new AudioContext();
      audioCtxRef.current = ctx;
      const source = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 512;
      source.connect(analyser);
      const data = new Uint8Array(analyser.frequencyBinCount);
      const tick = () => {
        analyser.getByteTimeDomainData(data);
        let sum = 0;
        for (let i = 0; i < data.length; i++) {
          const v = (data[i] - 128) / 128;
          sum += v * v;
        }
        setLevel(Math.min(1, Math.sqrt(sum / data.length) * 3));
        rafRef.current = requestAnimationFrame(tick);
      };
      tick();

      chunksRef.current = [];
      const recorder = new MediaRecorder(stream);
      recorderRef.current = recorder;
      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };
      recorder.onstop = () => {
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
        stopResolveRef.current?.(blob.size > 0 ? blob : null);
        stopResolveRef.current = null;
      };
      recorder.start();
      setState("LISTENING");
    } catch (err) {
      setState("ERROR");
      setNotice(`Microphone unavailable: ${err instanceof Error ? err.message : String(err)}. ` +
        "Check mic permissions, or type your message instead.");
    }
  }, [setLevel, setNotice, setState]);

  const stopListening = useCallback((): Promise<Blob | null> => {
    return new Promise((resolve) => {
      if (recorderRef.current && recorderRef.current.state !== "inactive") {
        stopResolveRef.current = resolve;
        recorderRef.current.stop();
      } else {
        resolve(null);
      }
      cleanupStream();
      setState("PROCESSING_AUDIO");
    });
  }, [cleanupStream, setState]);

  return { state, startListening, stopListening };
}
