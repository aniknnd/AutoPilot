import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, KeyRound, RefreshCw, Save, Trash2 } from "lucide-react";
import { api } from "../services/api";
import type { ProviderEntry } from "../types/api";

export function Settings() {
  const [providers, setProviders] = useState<ProviderEntry[]>([]);
  const [activeId, setActiveId] = useState("ollama");
  const [forms, setForms] = useState<Record<string, { base_url: string; model: string; api_key: string }>>({});
  const [modelLists, setModelLists] = useState<Record<string, string[]>>({});
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [preferredLang, setPreferredLang] = useState("auto");

  const load = useCallback(async () => {
    setError(null);
    try {
      const list = await api.providers();
      setProviders(list);
      const next: typeof forms = {};
      for (const p of list) {
        next[p.id] = {
          base_url: p.base_url ?? "",
          model: p.model ?? "",
          api_key: "",
        };
      }
      setForms((prev) => ({ ...next, ...Object.fromEntries(
        Object.entries(prev).map(([k, v]) => [k, { ...next[k], api_key: v.api_key }])) }));
      const cfg = await api.getSettings().catch(() => ({} as Record<string, unknown>));
      if (typeof cfg.active_provider === "string") setActiveId(cfg.active_provider);
      if (typeof cfg.preferred_language === "string") setPreferredLang(cfg.preferred_language);
    } catch (e) {
      setError(`Could not load providers: ${e instanceof Error ? e.message : String(e)}`);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const form = (id: string) => forms[id] ?? { base_url: "", model: "", api_key: "" };
  const patch = (id: string, p: Partial<{ base_url: string; model: string; api_key: string }>) =>
    setForms((s) => ({ ...s, [id]: { ...form(id), ...p } }));

  const refreshModels = async (id: string) => {
    setBusy(`models-${id}`); setError(null); setStatus(null);
    try {
      const r = await api.providerModels(id);
      setModelLists((s) => ({ ...s, [id]: r.models ?? [] }));
      if (!form(id).model && r.models?.[0]) patch(id, { model: r.models[0] });
      setStatus(`${id}: ${(r.models ?? []).length} model(s) discovered.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally { setBusy(null); }
  };

  const test = async (id: string) => {
    setBusy(`test-${id}`); setError(null); setStatus(null);
    try {
      // Save pending edits first so the test uses them (incl. typed key).
      const f = form(id);
      await api.providerConfig(id, { base_url: f.base_url, model: f.model, ...(f.api_key ? { api_key: f.api_key } : {}) });
      const r = await api.providerTest(id, f.base_url || undefined);
      setStatus(r.ok ? `Connected — ${r.detail}` : `Not reachable — ${r.detail}`);
      patch(id, { api_key: "" });
      void load();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally { setBusy(null); }
  };

  const save = async (id: string) => {
    setBusy(`save-${id}`); setError(null); setStatus(null);
    try {
      const f = form(id);
      await api.providerConfig(id, { base_url: f.base_url, model: f.model, ...(f.api_key ? { api_key: f.api_key } : {}) });
      patch(id, { api_key: "" });
      setStatus(`${id} saved.`);
      void load();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally { setBusy(null); }
  };

  const remove = async (id: string) => {
    setBusy(`del-${id}`); setError(null);
    try {
      await api.deleteProviderConfig(id);
      setStatus(`${id} configuration removed.`);
      void load();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally { setBusy(null); }
  };

  const activate = async (id: string) => {
    setError(null);
    try {
      await api.putSettings({ active_provider: id });
      setActiveId(id);
      setStatus(`${id} is now the active provider for new chats. Existing conversations remain accessible.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const saveLang = async (v: string) => {
    setPreferredLang(v);
    await api.putSettings({ preferred_language: v }).catch(() => undefined);
  };

  return (
    <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-6">
      <div>
        <h2 className="text-xl font-bold">Settings</h2>
        <p className="bhai-muted mt-1 max-w-2xl text-sm">
          Exactly one active AI provider at a time. API keys are stored in the Linux
          Secret Service/keyring — never in the database, never shown back here.
        </p>
      </div>

      {status && <p className="rounded-xl bg-teal-300/10 px-4 py-3 text-sm text-teal-100">{status}</p>}
      {error && <p className="rounded-xl bg-rose-400/10 px-4 py-3 text-sm text-rose-200">{error}</p>}

      <section className="bhai-panel max-w-3xl space-y-3 rounded-3xl p-5">
        <h3 className="font-semibold">Language</h3>
        <label className="block text-sm">
          <span className="bhai-muted">Preferred response language</span>
          <select value={preferredLang} onChange={(e) => void saveLang(e.target.value)}
            className="mt-1 w-full rounded-xl bg-slate-800 px-3 py-2.5 outline-none">
            <option value="auto">Auto — reply in the user's language</option>
            <option value="bn">Bangla first</option>
            <option value="en">English first</option>
          </select>
        </label>
        <p className="bhai-muted text-xs">
          Your words are always sent to the model in their original language/script — never pre-translated.
        </p>
      </section>

      {providers.map((p) => {
        const f = form(p.id);
        const discovered = modelLists[p.id] ?? [];
        const isActive = activeId === p.id;
        const needsKey = p.id !== "ollama" && p.id !== "custom";
        return (
          <section key={p.id} className={`bhai-panel max-w-3xl space-y-4 rounded-3xl p-5 ${isActive ? "ring-1 ring-teal-300/60" : ""}`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-semibold">
                {p.label}
                {isActive && <span className="ml-2 rounded-full bg-teal-300 px-2 py-0.5 text-xs font-bold text-slate-950">ACTIVE</span>}
              </h3>
              <div className="flex items-center gap-2 text-xs">
                {p.has_api_key && <span className="rounded-full bg-emerald-400/15 px-2 py-1 text-emerald-300"><KeyRound size={12} className="mr-1 inline" />key saved</span>}
                {!isActive && (
                  <button onClick={() => void activate(p.id)} className="rounded-full bg-white/10 px-3 py-1 hover:bg-white/15">
                    Make active
                  </button>
                )}
              </div>
            </div>

            <label className="block text-sm">
              <span className="bhai-muted">Server URL</span>
              <input
                value={f.base_url}
                onChange={(e) => patch(p.id, { base_url: e.target.value })}
                className="mt-1 w-full rounded-xl bg-slate-800 px-3 py-2.5 outline-none"
                placeholder={p.id === "ollama" ? "http://localhost:11434" : p.id === "custom" ? "https://your-endpoint/v1" : "provider default"}
              />
            </label>

            <label className="block text-sm">
              <span className="bhai-muted">Model</span>
              {discovered.length > 0 ? (
                <select value={f.model} onChange={(e) => patch(p.id, { model: e.target.value })}
                  className="mt-1 w-full rounded-xl bg-slate-800 px-3 py-2.5 outline-none">
                  {discovered.map((m) => <option key={m} value={m}>{m}</option>)}
                </select>
              ) : (
                <input value={f.model} onChange={(e) => patch(p.id, { model: e.target.value })}
                  className="mt-1 w-full rounded-xl bg-slate-800 px-3 py-2.5 outline-none"
                  placeholder="Refresh models to discover, or type a model id" />
              )}
            </label>

            {(needsKey || p.id === "custom") && (
              <label className="block text-sm">
                <span className="bhai-muted">
                  API key {p.has_api_key ? "(saved — leave blank to keep, type to replace)" : ""}
                </span>
                <input
                  type="password"
                  value={f.api_key}
                  onChange={(e) => patch(p.id, { api_key: e.target.value })}
                  className="mt-1 w-full rounded-xl bg-slate-800 px-3 py-2.5 outline-none"
                  placeholder={p.id === "custom" ? "optional — some endpoints need none" : "sk-…"}
                  autoComplete="off"
                />
              </label>
            )}

            <div className="flex flex-wrap gap-2">
              <button onClick={() => void test(p.id)} disabled={busy === `test-${p.id}`}
                className="rounded-xl bg-white/10 px-4 py-2 text-sm font-medium hover:bg-white/15 disabled:opacity-50">
                <CheckCircle2 size={15} className="mr-1.5 inline" /> Test connection
              </button>
              <button onClick={() => void refreshModels(p.id)} disabled={busy === `models-${p.id}`}
                className="rounded-xl bg-white/10 px-4 py-2 text-sm font-medium hover:bg-white/15 disabled:opacity-50">
                <RefreshCw size={15} className="mr-1.5 inline" /> Refresh models
              </button>
              <button onClick={() => void save(p.id)} disabled={busy === `save-${p.id}`}
                className="rounded-xl bg-teal-300 px-4 py-2 text-sm font-semibold text-slate-950 disabled:opacity-50">
                <Save size={15} className="mr-1.5 inline" /> Save
              </button>
              {(p.configured || p.has_api_key) && (
                <button onClick={() => void remove(p.id)} disabled={busy === `del-${p.id}`}
                  className="rounded-xl bg-rose-400/15 px-4 py-2 text-sm text-rose-200 disabled:opacity-50">
                  <Trash2 size={15} className="mr-1.5 inline" /> Remove config
                </button>
              )}
            </div>
            <p className="bhai-muted text-xs">
              {p.id === "ollama"
                ? "Local or remote Ollama server. Models are discovered live — nothing is assumed installed."
                : "Streaming, tool-calling and vision are enabled per provider/model capability, never assumed."}
            </p>
          </section>
        );
      })}
      {providers.length === 0 && !error && <p className="bhai-muted text-sm">Loading providers… (is the backend running?)</p>}
    </div>
  );
}
