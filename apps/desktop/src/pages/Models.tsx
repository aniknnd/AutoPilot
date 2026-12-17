import { useCallback, useEffect, useRef, useState } from "react";
import { Download, HardDrive, Trash2, XCircle } from "lucide-react";
import { api } from "../services/api";
import type { ModelEntry } from "../types/api";

const STATE_STYLES: Record<string, string> = {
  installed: "bg-emerald-400/15 text-emerald-300",
  downloading: "bg-teal-300/15 text-teal-200",
  missing: "bg-white/10 text-slate-300",
  partial: "bg-amber-400/15 text-amber-200",
  failed: "bg-rose-400/15 text-rose-200",
};

function fmtBytes(n?: number): string {
  if (!n) return "0 MB";
  if (n >= 1e9) return `${(n / 1e9).toFixed(2)} GB`;
  return `${(n / 1e6).toFixed(0)} MB`;
}

function langLabel(m: ModelEntry): string {
  const l = m.languages ?? m.language;
  if (Array.isArray(l)) return l.join(", ");
  return l ?? "—";
}

export function Models() {
  const [models, setModels] = useState<ModelEntry[]>([]);
  const [diskFree, setDiskFree] = useState<number | null>(null);
  const [modelsDir, setModelsDir] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const timer = useRef<number | undefined>(undefined);

  const load = useCallback(async () => {
    try {
      const r = await api.models();
      setModels(r.models ?? []);
      setDiskFree(r.disk_free_gb ?? null);
      setModelsDir(r.models_dir ?? "");
      setError(null);
    } catch (e) {
      setError(`Backend unreachable: ${e instanceof Error ? e.message : String(e)}`);
    }
  }, []);

  useEffect(() => {
    void load();
    timer.current = window.setInterval(() => { void load(); }, 2500);
    return () => window.clearInterval(timer.current);
  }, [load]);

  const act = async (id: string, fn: () => Promise<unknown>) => {
    setBusy(id);
    setError(null);
    try { await fn(); } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
      void load();
    }
  };

  return (
    <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold">Models</h2>
          <p className="bhai-muted mt-1 max-w-2xl text-sm">
            Local speech models download once, verify by checksum, and are never
            re-downloaded. Required models power Bangla + English voice; optional
            models (Qwen3-TTS English, IndicF5) install on demand.
          </p>
        </div>
        <div className="bhai-panel rounded-2xl px-4 py-3 text-xs">
          <p className="flex items-center gap-2"><HardDrive size={14} /> Storage</p>
          <p className="bhai-muted mt-1">{diskFree !== null ? `${diskFree.toFixed(1)} GB free` : "…"}</p>
          <p className="bhai-muted max-w-72 truncate font-mono" title={modelsDir}>{modelsDir}</p>
        </div>
      </div>

      {error && <p className="rounded-xl border border-rose-400/40 bg-rose-400/10 px-4 py-3 text-sm text-rose-200">{error}</p>}

      <div className="grid gap-3 lg:grid-cols-2">
        {models.map((m) => {
          const pct = m.total_bytes && m.downloaded_bytes !== undefined && m.total_bytes > 0
            ? Math.min(100, Math.round((m.downloaded_bytes / m.total_bytes) * 100))
            : null;
          const state = m.state ?? "missing";
          return (
            <article key={m.id} className="bhai-panel rounded-3xl p-5">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <h3 className="truncate font-semibold">{m.name ?? m.id}</h3>
                  <p className="bhai-muted mt-0.5 text-xs">
                    {m.kind ?? "model"} · {langLabel(m)}
                    {m.required ? " · required" : " · optional"}
                    {m.size_mb ? ` · ~${m.size_mb} MB` : ""}
                    {m.license ? ` · ${m.license}` : ""}
                  </p>
                </div>
                <span className={`shrink-0 rounded-full px-2.5 py-1 text-xs font-semibold ${STATE_STYLES[state] ?? STATE_STYLES.missing}`}>
                  {state}
                </span>
              </div>

              {m.description && <p className="bhai-muted mt-2 text-xs">{m.description}</p>}

              {(state === "downloading" || state === "partial") && (
                <div className="mt-3">
                  <div className="h-2 overflow-hidden rounded-full bg-white/10">
                    <div className="h-full bg-gradient-to-r from-teal-300 to-indigo-400 transition-all" style={{ width: `${pct ?? 5}%` }} />
                  </div>
                  <p className="bhai-muted mt-1 text-xs">
                    {fmtBytes(m.downloaded_bytes)} / {fmtBytes(m.total_bytes)}{pct !== null ? ` · ${pct}%` : ""}
                    {m.error ? ` · ${m.error}` : ""}
                  </p>
                </div>
              )}
              {state === "failed" && m.error && (
                <p className="mt-2 text-xs text-rose-300">{m.error}</p>
              )}

              <div className="mt-4 flex gap-2">
                {state !== "installed" && state !== "downloading" && (
                  <button
                    onClick={() => void act(m.id, () => api.modelDownload(m.id))}
                    disabled={busy === m.id}
                    className="flex items-center gap-1.5 rounded-xl bg-teal-300 px-3 py-1.5 text-xs font-semibold text-slate-950 disabled:opacity-50"
                  >
                    <Download size={14} /> {state === "partial" ? "Resume" : "Download"}
                  </button>
                )}
                {state === "downloading" && (
                  <button
                    onClick={() => void act(m.id, () => api.modelCancel(m.id))}
                    className="flex items-center gap-1.5 rounded-xl bg-rose-400/20 px-3 py-1.5 text-xs font-semibold text-rose-200"
                  >
                    <XCircle size={14} /> Cancel
                  </button>
                )}
                {state === "installed" && (
                  <button
                    onClick={() => void act(m.id, () => api.modelDelete(m.id))}
                    className="flex items-center gap-1.5 rounded-xl bg-white/10 px-3 py-1.5 text-xs text-slate-200"
                  >
                    <Trash2 size={14} /> Remove
                  </button>
                )}
              </div>
            </article>
          );
        })}
      </div>
      {models.length === 0 && !error && <p className="bhai-muted text-sm">Loading model catalog…</p>}
    </div>
  );
}
