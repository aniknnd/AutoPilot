import { useCallback, useEffect, useRef, useState } from "react";
import { Mic, Pause, Play, SendHorizonal, Square, Volume2, VolumeX, History } from "lucide-react";
import { Waveform } from "../components/voice/Waveform";
import { ChatThread, voiceHint } from "../components/chat/ChatThread";
import { useAppStore } from "../stores/appStore";
import { useVoiceStore } from "../stores/voiceStore";
import { useVoice } from "../hooks/useVoice";
import { api } from "../services/api";
import type { AgentRun, ComputerStatus } from "../types/api";

export function Home() {
  const [draft, setDraft] = useState("");
  const [model, setModel] = useState("");
  const [sttLang, setSttLang] = useState("auto");
  const [controlApprovals, setControlApprovals] = useState<NonNullable<ComputerStatus["pending"]>>([]);
  const [controlRunning, setControlRunning] = useState(false);
  const activeRunRef = useRef<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const spokenRef = useRef<Set<string>>(new Set());
  const objectUrlRef = useRef<string | null>(null);

  const hello = useAppStore((s) => s.hello);
  const backendConnected = useAppStore((s) => s.backendConnected);
  const conversationId = useAppStore((s) => s.conversationId);
  const pushMessage = useAppStore((s) => s.pushMessage);
  const setRecent = useAppStore((s) => s.setRecent);
  const recent = useAppStore((s) => s.recent);
  const setConversationId = useAppStore((s) => s.setConversationId);
  const setMessages = useAppStore((s) => s.setMessages);
  const messages = useAppStore((s) => s.messages);
  const ttsEnabled = useAppStore((s) => s.ttsEnabled);
  const setTtsEnabled = useAppStore((s) => s.setTtsEnabled);
  const voiceState = useVoiceStore((s) => s.state);
  const setVoiceState = useVoiceStore((s) => s.setState);
  const notice = useVoiceStore((s) => s.notice);
  const setNotice = useVoiceStore((s) => s.setNotice);
  const { startListening, stopListening } = useVoice();

  const runComputerTask = useCallback(async (task: string) => {
    pushMessage({ id: `u-${Date.now()}`, role: "user", content: task });
    setControlRunning(true);
    setVoiceState("EXECUTING");
    setNotice("Computer control is running. Review and approve actions below when prompted.");
    setControlApprovals([]);
    try {
      const { run_id } = await api.agentRun(task, model || undefined, conversationId || undefined);
      activeRunRef.current = run_id;
      let run: AgentRun;
      while (true) {
        run = await api.agentGetRun(run_id);
        try {
          const status = await api.computerStatus();
          setControlApprovals(status.pending ?? []);
        } catch {
          setNotice("Could not check pending approvals; the agent is still running.");
        }
        if (run.status !== "running") break;
        await new Promise((resolve) => window.setTimeout(resolve, 1200));
      }

      setControlApprovals([]);
      if (run.status === "done") {
        pushMessage({
          id: `agent-${Date.now()}`, role: "assistant",
          content: run.result || "Computer task completed.",
        });
        setNotice(null);
        setVoiceState("IDLE");
      } else {
        const detail = run.error || `Computer task ${run.status}.`;
        pushMessage({ id: `agent-${Date.now()}`, role: "system", content: detail });
        setNotice(detail);
        setVoiceState("ERROR");
      }
    } catch (e) {
      const detail = `Computer task failed: ${e instanceof Error ? e.message : String(e)}`;
      setNotice(detail);
      setVoiceState("ERROR");
    } finally {
      activeRunRef.current = null;
      setControlApprovals([]);
      setControlRunning(false);
    }
  }, [conversationId, model, pushMessage, setNotice, setVoiceState]);

  const resolveControlApproval = async (id: string, allow: boolean) => {
    try {
      await api.computerApprove(id, allow);
    } catch (e) {
      setNotice(`Could not ${allow ? "approve" : "deny"} action: ${e instanceof Error ? e.message : String(e)}`);
    }
  };

  useEffect(() => {
    api.conversations().then(setRecent).catch(() => undefined);
  }, [setRecent]);

  useEffect(() => {
    if (!model && hello?.model) setModel(hello.model);
    else if (!model && hello?.ollama.models[0]) setModel(hello.ollama.models[0]);
  }, [hello, model]);

  const speak = useCallback(async (text: string) => {
    const clean = text.trim();
    if (!clean) return;
    try {
      setVoiceState("SPEAKING");
      const blob = await api.synthesize(clean.slice(0, 1200));
      if (objectUrlRef.current) URL.revokeObjectURL(objectUrlRef.current);
      const url = URL.createObjectURL(blob);
      objectUrlRef.current = url;
      const audio = audioRef.current ?? new Audio();
      audioRef.current = audio;
      audio.src = url;
      audio.onended = () => {
        if (useVoiceStore.getState().state === "SPEAKING") setVoiceState("IDLE");
      };
      audio.onerror = () => {
        setVoiceState("ERROR");
        setNotice("Audio playback failed in this environment (autoplay policy or missing output device?). Replies are still shown as text.");
      };
      await audio.play();
    } catch (e) {
      setVoiceState("ERROR");
      setNotice(`Text-to-speech failed: ${e instanceof Error ? e.message : String(e)}. Install the required voice models from the Models page.`);
    }
  }, [setNotice, setVoiceState]);

  // Auto-speak each freshly completed assistant reply (when TTS enabled).
  useEffect(() => {
    if (!ttsEnabled) return;
    const last = messages[messages.length - 1];
    if (last?.role === "assistant" && !last.streaming && last.content.trim()
        && !spokenRef.current.has(last.id)) {
      spokenRef.current.add(last.id);
      void speak(last.content);
    }
  }, [messages, ttsEnabled, speak]);

  const stopSpeaking = useCallback(() => {
    audioRef.current?.pause();
    if (audioRef.current) audioRef.current.currentTime = 0;
    setVoiceState("IDLE");
  }, [setVoiceState]);

  const busy = controlRunning || voiceState === "THINKING" || voiceState === "PROCESSING_AUDIO";
  const listening = voiceState === "LISTENING";
  const speaking = voiceState === "SPEAKING";

  const submitTask = (content: string) => {
    if (!backendConnected) {
      setNotice("Backend is offline. Start it with: cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8765");
      return;
    }
    void runComputerTask(content);
  };

  const submit = (e?: React.FormEvent) => {
    e?.preventDefault();
    const content = draft.trim();
    if (!content || busy) return;
    setDraft("");
    setNotice(null);
    stopSpeaking();
    submitTask(content);
  };

  const toggleMic = async () => {
    if (listening) {
      const blob = await stopListening();
      if (!blob) {
        setVoiceState("ERROR");
        setNotice("Recording was empty — VAD found no speech. Try again, closer to the mic.");
        return;
      }
      setVoiceState("PROCESSING_AUDIO");
      try {
        const r = await api.transcribe(blob, sttLang === "auto" ? undefined : sttLang);
        setVoiceState("IDLE");
        if (!r.text.trim()) {
          setNotice(`No speech recognized (${r.engine}). Try speaking louder/longer, or pick Bangla/English explicitly below the mic.`);
          return;
        }
        stopSpeaking();
        void runComputerTask(r.text.trim());
      } catch (err) {
        setVoiceState("ERROR");
        setNotice(`Transcription failed: ${err instanceof Error ? err.message : String(err)}. Are the STT models installed (Models page)?`);
      }
    } else {
      stopSpeaking();
      await startListening();
    }
  };

  const interrupt = () => {
    if (controlRunning) {
      const runId = activeRunRef.current;
      if (runId) void api.agentStop(runId).catch((e) =>
        setNotice(`Could not stop computer task: ${e instanceof Error ? e.message : String(e)}`));
      else void api.emergencyStop(true).catch((e) =>
        setNotice(`Could not stop computer task: ${e instanceof Error ? e.message : String(e)}`));
      setNotice("Stopping computer control…");
      return;
    }
    stopSpeaking();
    setVoiceState("IDLE");
    setNotice("Interrupted.");
  };

  const openRecent = async (id: string) => {
    try {
      const msgs = await api.messages(id);
      setConversationId(id);
      spokenRef.current.clear();
      setMessages(msgs.map((m) => ({
        id: m.id,
        role: m.role === "assistant" ? "assistant" : m.role === "user" ? "user" : "system",
        content: m.content,
      })));
    } catch (err) {
      setNotice(`Could not load conversation: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const newChat = () => {
    stopSpeaking();
    setConversationId(null);
    setMessages([]);
    spokenRef.current.clear();
  };

  const models = hello?.ollama.models ?? [];
  const audioPaused = speaking && audioRef.current?.paused;

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-6">
      <div className="flex flex-wrap items-center gap-3 text-xs">
        <span className="bhai-panel rounded-full px-3 py-1.5">
          <span className={`mr-2 inline-block h-2 w-2 rounded-full align-middle ${backendConnected && hello?.ollama.reachable ? "bg-emerald-400" : "bg-amber-400"}`} />
          {hello ? `${hello.active_provider} · ${model || "no model selected"}` : "connecting to backend…"}
        </span>
        <span className="bhai-panel rounded-full px-3 py-1.5 font-semibold tracking-wide">{voiceHint(voiceState)}</span>
        <button onClick={newChat} className="bhai-panel rounded-full px-3 py-1.5 hover:bg-white/5">+ New chat</button>
        <button
          onClick={() => setTtsEnabled(!ttsEnabled)}
          className={`flex items-center gap-1.5 rounded-full px-3 py-1.5 ${ttsEnabled ? "bg-teal-300/15 text-teal-200" : "bhai-panel"}`}
          title="Speak replies aloud"
        >
          {ttsEnabled ? <Volume2 size={13} /> : <VolumeX size={13} />} Voice replies {ttsEnabled ? "on" : "off"}
        </button>
        {models.length > 1 && (
          <label className="bhai-muted flex items-center gap-2">
            Model
            <select value={model} onChange={(e) => setModel(e.target.value)}
              className="rounded-lg bg-slate-800 px-2 py-1.5 text-slate-100">
              {models.map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
          </label>
        )}
      </div>

      {!backendConnected && (
        <div className="rounded-xl border border-amber-400/40 bg-amber-400/10 px-4 py-3 text-sm text-amber-200">
          Backend offline. Run{" "}
          <code className="rounded bg-black/40 px-1.5 py-0.5">cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8765</code>{" "}
          (or launch the Tauri app, which starts it for you).
        </div>
      )}

      {hello && !hello.ollama.reachable && hello.active_provider === "ollama" && (
        <div className="rounded-xl border border-rose-400/40 bg-rose-400/10 px-4 py-3 text-sm text-rose-200">
          Ollama not reachable: {hello.ollama.detail}
        </div>
      )}

      {notice && (
        <div className="rounded-xl border border-teal-300/40 bg-teal-300/10 px-4 py-3 text-sm text-teal-100">
          {notice}
          <button className="ml-3 underline" onClick={() => setNotice(null)}>dismiss</button>
        </div>
      )}
      <p className="bhai-muted text-xs">
        Voice commands go directly to the desktop agent. Computer actions require approval.
        Whole-desktop cursor control requires an Xorg/X11 session; Wayland blocks global input injection here.
      </p>
      {controlApprovals.length > 0 && (
        <section className="space-y-2 rounded-2xl border border-amber-400/40 bg-amber-400/10 p-4">
          <p className="text-sm font-semibold text-amber-100">The desktop agent needs your approval</p>
          {controlApprovals.map((approval) => (
            <div key={approval.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <span>{approval.description ?? approval.id} · {approval.detail ?? ""}</span>
              <span className="flex gap-2">
                <button onClick={() => void resolveControlApproval(approval.id, true)}
                  className="rounded-lg bg-teal-300 px-3 py-1 text-xs font-bold text-slate-950">Approve</button>
                <button onClick={() => void resolveControlApproval(approval.id, false)}
                  className="rounded-lg bg-rose-400/20 px-3 py-1 text-xs font-bold text-rose-200">Deny</button>
              </span>
            </div>
          ))}
        </section>
      )}

      <section className="bhai-panel relative flex flex-col items-center gap-4 rounded-3xl px-6 py-8">
        {listening && <div className="bhai-ring pointer-events-none absolute h-40 w-40 rounded-full border-2 border-teal-300/50" />}
        <Waveform />
        <div className="flex items-center gap-3">
          <button
            onClick={() => void toggleMic()}
            disabled={controlRunning}
            className={`flex h-16 w-16 items-center justify-center rounded-full text-slate-950 shadow-lg transition disabled:opacity-50 ${
              listening ? "bg-rose-400" : "bg-gradient-to-br from-teal-300 to-indigo-400"
            }`}
            aria-label={listening ? "Stop recording and transcribe" : "Push-to-talk: start recording"}
            title={listening ? "Stop — transcribe (Bangla/English)" : "Push-to-talk"}
          >
            {listening ? <Square size={24} /> : <Mic size={26} />}
          </button>
          {(busy || speaking) && (
            <>
              {speaking && audioRef.current && (
                <button
                  onClick={() => { if (audioRef.current?.paused) void audioRef.current.play(); else audioRef.current?.pause(); }}
                  className="flex h-12 w-12 items-center justify-center rounded-full bg-white/10 text-slate-100"
                  aria-label={audioPaused ? "Resume speech" : "Pause speech"}
                  title={audioPaused ? "Resume" : "Pause"}
                >
                  {audioPaused ? <Play size={20} /> : <Pause size={20} />}
                </button>
              )}
              <button
                onClick={interrupt}
                className="flex h-12 w-12 items-center justify-center rounded-full bg-rose-400/20 text-rose-300"
                aria-label="Interrupt assistant"
                title="Interrupt (barge-in)"
              >
                <Square size={20} />
              </button>
            </>
          )}
        </div>
        <div className="flex flex-wrap items-center justify-center gap-2 text-xs">
          <span className="bhai-muted">I will speak:</span>
          {["auto", "bn", "en"].map((l) => (
            <button key={l} onClick={() => setSttLang(l)}
              className={`rounded-full px-2.5 py-1 ${sttLang === l ? "bg-teal-300 text-slate-950 font-semibold" : "bg-white/10"}`}>
              {l === "auto" ? "Auto (বাংলা/English)" : l === "bn" ? "বাংলা" : "English"}
            </button>
          ))}
        </div>
        <p className="bhai-muted text-center text-xs">
          Press the mic, speak a command in Bangla or English, then press again.
          Speech is transcribed locally and sent straight to the desktop agent.
        </p>
      </section>

      <section className="bhai-panel min-h-[220px] rounded-3xl px-5 py-4">
        <ChatThread onSpeak={(t) => void speak(t)} />
      </section>

      <form onSubmit={submit} className="bhai-panel flex items-center gap-2 rounded-2xl p-2">
        <input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Tell BhaiAI what to do… (আপনি বাংলাতেও বলতে পারেন)"
          className="min-w-0 flex-1 bg-transparent px-3 py-2 text-sm outline-none placeholder:text-slate-500"
          disabled={busy}
        />
        <button type="submit" disabled={!draft.trim() || busy}
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-teal-300 text-slate-950 disabled:opacity-40"
          aria-label="Send message">
          <SendHorizonal size={18} />
        </button>
      </form>

      {recent.length > 0 && (
        <section>
          <p className="bhai-muted mb-2 flex items-center gap-2 text-xs font-semibold uppercase tracking-wider">
            <History size={14} /> Recent conversations
          </p>
          <div className="flex flex-wrap gap-2">
            {recent.slice(0, 6).map((c) => (
              <button key={c.id} onClick={() => void openRecent(c.id)}
                className="bhai-panel max-w-64 truncate rounded-full px-3 py-1.5 text-xs hover:bg-white/5" title={c.title}>
                {c.title}
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
