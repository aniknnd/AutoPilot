import { useCallback, useEffect, useRef, useState } from "react";
import { CheckCircle2, Download, Mic, SkipForward, Volume2, XCircle } from "lucide-react";
import { api } from "../../services/api";
import { useAppStore } from "../../stores/appStore";
import { useVoice } from "../../hooks/useVoice";
import type { ModelEntry, ProviderEntry } from "../../types/api";

const STEPS = ["Welcome", "Voice models", "AI provider", "Microphone", "Speaker", "Done"] as const;

function fmtBytes(n?: number): string {
  if (!n) return "0 MB";
  if (n >= 1e9) return `${(n / 1e9).toFixed(2)} GB`;
  return `${(n / 1e6).toFixed(0)} MB`;
}

export function SetupWizard() {
  const setSetupDone = useAppStore((s) => s.setSetupDone);
  const [step, setStep] = useState(0);
  const [lang, setLang] = useState<"auto" | "bn" | "en">("auto");
  const [models, setModels] = useState<ModelEntry[]>([]);
  const [diskFree, setDiskFree] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [providers, setProviders] = useState<ProviderEntry[]>([]);
  const [providerId, setProviderId] = useState("ollama");
  const [baseUrl, setBaseUrl] = useState("http://localhost:11434");
  const [apiKey, setApiKey] = useState("");
  const [model, setModel] = useState("");
  const [discovered, setDiscovered] = useState<string[]>([]);
  const [testMsg, setTestMsg] = useState<string | null>(null);
  const [micOk, setMicOk] = useState<boolean | null>(null);
  const [spkOk, setSpkOk] = useState<boolean | null>(null);
  const { state: voiceState, startListening, stopListening } = useVoice();
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const startedRef = useRef(false);

  const required = models.filter((m) => m.required);
  const allRequiredInstalled = required.length > 0 && required.every((m) => m.state === "installed");

  const loadModels = useCallback(async () => {
    try {
      const r = await api.models();
      setModels(r.models ?? []);
      setDiskFree(r.disk_free_gb ?? null);
      setError(null);
      return r.models ?? [];
    } catch (e) {
      setError(`Backend unreachable: ${e instanceof Error ? e.message : String(e)}. Start the backend, or skip setup and configure later.`);
      return [] as ModelEntry[];
    }
  }, []);

  // Step 1 (models): poll + auto-start missing required downloads once.
  useEffect(() => {
    if (step !== 1) return;
    let alive = true;
    const tick = async () => {
      const list = await loadModels();
      if (!alive) return;
      if (!startedRef.current) {
        startedRef.current = true;
        for (const m of list.filter((x) => x.required && x.state === "missing")) {
          void api.modelDownload(m.id).catch(() => undefined);
        }
      }
    };
    void tick();
    const t = window.setInterval(() => { if (alive) void loadModels(); }, 2500);
    return () => { alive = false; window.clearInterval(t); };
  }, [step, loadModels]);

  // Step 2 (provider): load catalog.
  useEffect(() => {
    if (step !== 2) return;
    api.providers().then((list) => {
      setProviders(list);
      const ollama = list.find((p) => p.id === "ollama");
      if (ollama) {
        if (ollama.base_url) setBaseUrl(ollama.base_url);
        if (ollama.model) setModel(ollama.model);
      }
    }).catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [step]);

  const finish = async () => {
    await api.putSettings({ preferred_language: lang, setup_complete: true }).catch(() => undefined);
    setSetupDone(true);
  };

  const saveProvider = async (): Promise<boolean> => {
    setTestMsg(null); setError(null);
    try {
      await api.providerConfig(providerId, {
        base_url: baseUrl, model,
        ...(apiKey ? { api_key: apiKey } : {}),
      });
      await api.putSettings({ active_provider: providerId });
      return true;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return false;
    }
  };

  const testProvider = async () => {
    setTestMsg(null);
    if (!(await saveProvider())) return;
    try {
      const r = await api.providerTest(providerId, baseUrl || undefined);
      setTestMsg(r.ok ? `Connected — ${r.detail}` : `Not reachable — ${r.detail}`);
    } catch (e) {
      setTestMsg(e instanceof Error ? e.message : String(e));
    }
  };

  const refreshModels = async () => {
    try {
      const r = await api.providerModels(providerId);
      setDiscovered(r.models ?? []);
      if (!model && r.models?.[0]) setModel(r.models[0]);
      setTestMsg(r.models?.length ? `${r.models.length} model(s) found.` : "No models returned by this endpoint.");
    } catch (e) {
      setTestMsg(e instanceof Error ? e.message : String(e));
    }
  };

  const testMic = async () => {
    if (voiceState === "LISTENING") {
      const blob = await stopListening();
      setMicOk(!!blob && blob.size > 1000);
      if (!blob || blob.size <= 1000) setTestMsg("Recording captured almost nothing — check the microphone and try again.");
      else setTestMsg("Microphone works. (In chat, BhaiAI transcribes this locally.)");
    } else {
      setTestMsg(null);
      await startListening();
      setTestMsg("Listening… press the mic button again to stop.");
    }
  };

  const testSpeaker = async () => {
    setSpkOk(null); setTestMsg(null);
    try {
      const blob = await api.synthesize(
        lang === "en"
          ? "Hello! This is your BhaiAI voice test."
          : "Hello! BhaiAI voice test. হ্যালো! ভাইএআই ভয়েস টেস্ট।",
        lang === "bn" ? "bn" : undefined,
      );
      const url = URL.createObjectURL(blob);
      const audio = audioRef.current ?? new Audio();
      audioRef.current = audio;
      audio.src = url;
      audio.onended = () => { setSpkOk(true); setTestMsg("Did you hear that? Your speaker + TTS voice work."); };
      audio.onerror = () => { setSpkOk(false); setTestMsg("Playback failed (no audio device / autoplay blocked). You can still read replies as text."); };
      await audio.play();
    } catch (e) {
      setSpkOk(false);
      setTestMsg(`TTS test failed: ${e instanceof Error ? e.message : String(e)}. Continue anyway — install voice models from the Models page.`);
    }
  };

  const shell = (children: React.ReactNode, footer: React.ReactNode) => (
    <div className="flex h-full items-center justify-center overflow-y-auto p-6">
      <div className="bhai-panel w-full max-w-2xl rounded-3xl p-8">
        <p className="text-center text-3xl font-black tracking-wide">WELCOME TO BHAIAI</p>
        <p className="bhai-muted mt-1 text-center text-sm">Your personal AI desktop assistant.</p>
        <div className="mt-5 flex flex-wrap justify-center gap-1.5">
          {STEPS.map((s, i) => (
            <span key={s} className={`rounded-full px-2.5 py-1 text-[11px] font-semibold ${i === step ? "bg-teal-300 text-slate-950" : i < step ? "bg-teal-300/20 text-teal-200" : "bg-white/10 text-slate-400"}`}>
              {i + 1}. {s}
            </span>
          ))}
        </div>
        {error && <p className="mt-4 rounded-xl bg-rose-400/10 px-4 py-3 text-sm text-rose-200">{error}</p>}
        <div className="mt-6">{children}</div>
        <div className="mt-8 flex flex-wrap items-center justify-between gap-2">{footer}</div>
      </div>
    </div>
  );

  const nav = (next: number, back = true) => (
    <>
      <div className="flex gap-2">
        {back && step > 0 && (
          <button onClick={() => setStep(step - 1)} className="rounded-xl bg-white/10 px-4 py-2 text-sm">Back</button>
        )}
        <button onClick={() => void finish()} className="flex items-center gap-1 rounded-xl bg-white/5 px-3 py-2 text-xs text-slate-300 hover:bg-white/10">
          <SkipForward size={13} /> Skip setup
        </button>
      </div>
      <button onClick={() => setStep(next)} className="rounded-xl bg-teal-300 px-5 py-2.5 text-sm font-bold text-slate-950">
        Continue
      </button>
    </>
  );

  if (step === 0) {
    return shell(
      <div>
        <h2 className="font-semibold">Step 1 — Choose your voice language</h2>
        <div className="mt-3 grid gap-2 sm:grid-cols-3">
          {([
            ["auto", "Bangla + English", "Auto-detects either — recommended"],
            ["bn", "বাংলা", "Bangla first"],
            ["en", "English", "English first"],
          ] as const).map(([v, label, hint]) => (
            <button key={v} onClick={() => setLang(v)}
              className={`rounded-2xl p-4 text-left ${lang === v ? "bg-teal-300/20 ring-1 ring-teal-300" : "bg-white/5 hover:bg-white/10"}`}>
              <p className="font-bold">{label}</p>
              <p className="bhai-muted mt-1 text-xs">{hint}</p>
            </button>
          ))}
        </div>
        <p className="bhai-muted mt-3 text-xs">You can change this anytime in Settings. Your spoken/written language is always preserved — never auto-translated before the AI.</p>
      </div>,
      nav(1, false),
    );
  }

  if (step === 1) {
    return shell(
      <div>
        <h2 className="font-semibold">Step 2 — Download required speech models</h2>
        <p className="bhai-muted mt-1 text-xs">
          Downloads once into <span className="font-mono">~/.local/share/bhai-ai/models/</span>, checksum-verified, resumable.
          {diskFree !== null ? ` ${diskFree.toFixed(1)} GB free.` : ""}
        </p>
        <div className="mt-3 max-h-72 space-y-2 overflow-auto pr-1">
          {required.map((m) => {
            const pct = m.total_bytes && m.downloaded_bytes !== undefined && m.total_bytes > 0
              ? Math.round((m.downloaded_bytes / m.total_bytes) * 100) : null;
            return (
              <div key={m.id} className="rounded-2xl bg-white/5 p-3 text-sm">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium">{m.name ?? m.id} <span className="bhai-muted text-xs">({m.kind ?? ""}{m.size_mb ? ` · ~${m.size_mb} MB` : ""})</span></span>
                  <span className="text-xs">{m.state === "installed" ? "✅ installed" : m.state}</span>
                </div>
                {(m.state === "downloading" || m.state === "partial") && (
                  <>
                    <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-white/10">
                      <div className="h-full bg-teal-300" style={{ width: `${pct ?? 5}%` }} />
                    </div>
                    <p className="bhai-muted mt-1 text-xs">{fmtBytes(m.downloaded_bytes)} / {fmtBytes(m.total_bytes)}{pct !== null ? ` · ${pct}%` : ""}</p>
                  </>
                )}
                <div className="mt-2 flex gap-2">
                  {m.state !== "installed" && m.state !== "downloading" && (
                    <button onClick={() => void api.modelDownload(m.id).then(() => void loadModels())}
                      className="flex items-center gap-1 rounded-lg bg-teal-300 px-2.5 py-1 text-xs font-semibold text-slate-950">
                      <Download size={12} /> {m.state === "partial" ? "Resume" : "Download"}
                    </button>
                  )}
                  {m.state === "downloading" && (
                    <button onClick={() => void api.modelCancel(m.id).then(() => void loadModels())}
                      className="flex items-center gap-1 rounded-lg bg-rose-400/20 px-2.5 py-1 text-xs text-rose-200">
                      <XCircle size={12} /> Cancel
                    </button>
                  )}
                </div>
              </div>
            );
          })}
          {required.length === 0 && !error && <p className="bhai-muted text-sm">Loading catalog…</p>}
          {allRequiredInstalled && <p className="flex items-center gap-2 text-sm text-emerald-300"><CheckCircle2 size={15} /> All required voice models installed.</p>}
        </div>
        <p className="bhai-muted mt-2 text-xs">Optional models (Qwen3-TTS English, IndicF5 Bangla) can be installed later from the Models page.</p>
      </div>,
      nav(2),
    );
  }

  if (step === 2) {
    return shell(
      <div>
        <h2 className="font-semibold">Step 3 — Choose your AI provider</h2>
        <div className="mt-3 space-y-2">
          <label className="block text-sm"><span className="bhai-muted">Provider</span>
            <select value={providerId} onChange={(e) => { setProviderId(e.target.value); setDiscovered([]); setModel(""); setTestMsg(null); }}
              className="mt-1 w-full rounded-xl bg-slate-800 px-3 py-2.5 outline-none">
              {providers.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
              {providers.length === 0 && <option value="ollama">Ollama (local)</option>}
            </select>
          </label>
          <label className="block text-sm"><span className="bhai-muted">Server URL</span>
            <input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)}
              className="mt-1 w-full rounded-xl bg-slate-800 px-3 py-2.5 outline-none"
              placeholder={providerId === "ollama" ? "http://localhost:11434" : "provider default"} />
          </label>
          {providerId !== "ollama" && (
            <label className="block text-sm"><span className="bhai-muted">API key (stored in system keyring)</span>
              <input type="password" value={apiKey} onChange={(e) => setApiKey(e.target.value)}
                className="mt-1 w-full rounded-xl bg-slate-800 px-3 py-2.5 outline-none" placeholder="sk-…" autoComplete="off" />
            </label>
          )}
          <label className="block text-sm"><span className="bhai-muted">Model</span>
            {discovered.length > 0 ? (
              <select value={model} onChange={(e) => setModel(e.target.value)}
                className="mt-1 w-full rounded-xl bg-slate-800 px-3 py-2.5 outline-none">
                {discovered.map((m) => <option key={m} value={m}>{m}</option>)}
              </select>
            ) : (
              <input value={model} onChange={(e) => setModel(e.target.value)}
                className="mt-1 w-full rounded-xl bg-slate-800 px-3 py-2.5 outline-none" placeholder="Refresh to discover models" />
            )}
          </label>
          <div className="flex gap-2">
            <button onClick={() => void refreshModels()} className="rounded-xl bg-white/10 px-4 py-2 text-sm">Refresh models</button>
            <button onClick={() => void testProvider()} className="rounded-xl bg-white/10 px-4 py-2 text-sm">Test connection</button>
          </div>
          {testMsg && <p className="text-sm text-teal-100">{testMsg}</p>}
          <p className="bhai-muted text-xs">For Ollama: start it with <span className="font-mono">ollama serve</span> if the test fails. Nothing is assumed installed — models are discovered live.</p>
        </div>
      </div>,
      <>
        <div className="flex gap-2">
          <button onClick={() => setStep(1)} className="rounded-xl bg-white/10 px-4 py-2 text-sm">Back</button>
          <button onClick={() => void finish()} className="flex items-center gap-1 rounded-xl bg-white/5 px-3 py-2 text-xs text-slate-300 hover:bg-white/10">
            <SkipForward size={13} /> Skip setup
          </button>
        </div>
        <button onClick={() => { void saveProvider(); setStep(3); }}
          className="rounded-xl bg-teal-300 px-5 py-2.5 text-sm font-bold text-slate-950">Continue</button>
      </>,
    );
  }

  if (step === 3) {
    return shell(
      <div className="text-center">
        <h2 className="font-semibold">Step 4 — Test your microphone</h2>
        <p className="bhai-muted mt-1 text-sm">Press the mic, say a few words in Bangla or English, press again.</p>
        <button onClick={() => void testMic()}
          className={`mx-auto mt-5 flex h-20 w-20 items-center justify-center rounded-full text-slate-950 ${voiceState === "LISTENING" ? "bg-rose-400" : "bg-gradient-to-br from-teal-300 to-indigo-400"}`}
          aria-label="Test microphone">
          <Mic size={32} />
        </button>
        <p className="mt-3 text-sm">{voiceState === "LISTENING" ? "Listening…" : micOk ? "✅ Microphone works" : micOk === false ? "❌ No audio captured" : ""}</p>
        {testMsg && <p className="bhai-muted mt-2 text-sm">{testMsg}</p>}
      </div>,
      nav(4),
    );
  }

  if (step === 4) {
    return shell(
      <div className="text-center">
        <h2 className="font-semibold">Step 5 — Test your speaker</h2>
        <p className="bhai-muted mt-1 text-sm">BhaiAI will speak a short test sentence using your chosen voice language.</p>
        <button onClick={() => void testSpeaker()}
          className="mx-auto mt-5 flex h-20 w-20 items-center justify-center rounded-full bg-gradient-to-br from-teal-300 to-indigo-400 text-slate-950"
          aria-label="Test speaker">
          <Volume2 size={32} />
        </button>
        <p className="mt-3 text-sm">{spkOk ? "✅ Speaker works" : spkOk === false ? "Playback had a problem — text replies still work" : ""}</p>
        {testMsg && <p className="bhai-muted mt-2 text-sm">{testMsg}</p>}
      </div>,
      nav(5),
    );
  }

  return shell(
    <div className="text-center">
      <h2 className="font-semibold">Step 7 — You're ready</h2>
      <p className="bhai-muted mt-2 text-sm">
        Press the mic and speak, or type below. Change provider, voice, models and permissions
        anytime in Settings / Models / Computer. High-risk computer actions will always ask you first.
      </p>
    </div>,
    <>
      <button onClick={() => setStep(4)} className="rounded-xl bg-white/10 px-4 py-2 text-sm">Back</button>
      <button onClick={() => void finish()} className="rounded-xl bg-teal-300 px-6 py-2.5 text-sm font-bold text-slate-950">
        Finish setup — open BhaiAI
      </button>
    </>,
  );
}
