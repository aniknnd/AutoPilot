import { useCallback, useEffect, useRef, useState } from "react";
import { Camera, Eye, OctagonX, ShieldCheck, ShieldAlert } from "lucide-react";
import { api } from "../services/api";
import type { CaptureResult, ComputerStatus } from "../types/api";

const LEVEL_BADGE: Record<string, string> = {
  LOW: "bg-emerald-400/15 text-emerald-300",
  MEDIUM: "bg-amber-400/15 text-amber-200",
  HIGH: "bg-rose-400/20 text-rose-200",
};

export function Computer() {
  const [status, setStatus] = useState<ComputerStatus | null>(null);
  const [capture, setCapture] = useState<CaptureResult | null>(null);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<string | null>(null);
  const [windows, setWindows] = useState<unknown>(null);
  const [elements, setElements] = useState<unknown>(null);
  const [elemQuery, setElemQuery] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const pollRef = useRef<number | undefined>(undefined);

  const refreshStatus = useCallback(async () => {
    try { setStatus(await api.computerStatus()); }
    catch { /* backend offline */ }
  }, []);

  useEffect(() => {
    void refreshStatus();
    api.computerWindows().then(setWindows).catch(() => setError("Backend unreachable — start the backend, then reload this page."));
    const t = window.setInterval(() => void refreshStatus(), 3000);
    return () => window.clearInterval(t);
  }, [refreshStatus]);

  const doCapture = async () => {
    setBusy(true); setError(null); setAnswer(null);
    try {
      const c = await api.screenCapture();
      setCapture(c);
    } catch (e) {
      setError(`Capture failed: ${e instanceof Error ? e.message : String(e)}. On Wayland this opens a system consent dialog — approve it to share the screen.`);
    } finally { setBusy(false); }
  };

  const ask = async () => {
    if (!question.trim()) return;
    setBusy(true); setError(null); setAnswer(null);
    try {
      const r = await api.screenAsk(question.trim());
      setAnswer(r.answer);
    } catch (e) {
      setError(`Screen question failed: ${e instanceof Error ? e.message : String(e)}`);
    } finally { setBusy(false); }
  };

  const searchElements = async () => {
    setError(null);
    try { setElements(await api.computerElements(elemQuery)); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };

  // Poll a pending approval, then report its outcome.
  const waitApproval = async (approvalId: string) => {
    window.clearInterval(pollRef.current);
    pollRef.current = window.setInterval(async () => {
      try {
        const r = await api.computerApprovalPoll(approvalId);
        if (r.status === "done" || r.status === "error") {
          window.clearInterval(pollRef.current);
          setError(r.status === "error" ? `Action failed: ${r.error ?? ""}` : `Action completed: ${JSON.stringify(r.result ?? "").slice(0, 300)}`);
          void refreshStatus();
        }
      } catch { /* keep polling */ }
    }, 1200);
  };

  const runAction = async (action: string, params: Record<string, unknown>) => {
    setError(null);
    try {
      const r = await api.computerAction(action, params);
      if (r.status === "pending" && r.approval_id) {
        setError(`Waiting for approval (${r.approval_id}) — approve it below or in Tools → agent log. It will also appear in the approval card.`);
        void waitApproval(r.approval_id);
      } else {
        setError(`Done: ${JSON.stringify(r.result ?? "").slice(0, 300)}`);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const pending = status?.pending ?? [];
  const stopped = !!status?.emergency_stopped;

  return (
    <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold">Computer</h2>
          <p className="bhai-muted mt-1 max-w-2xl text-sm">
            Screen understanding via XDG portals (you approve every capture) and semantic
            control via AT-SPI. Coordinate clicking and typing require an Xorg/X11 session.
            High-risk actions always ask first.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className={`rounded-full px-3 py-1.5 text-xs font-semibold ${stopped ? "bg-rose-400/20 text-rose-200" : "bg-emerald-400/15 text-emerald-300"}`}>
            {stopped ? "EMERGENCY STOPPED" : "control armed"}
          </span>
          <button
            onClick={async () => { await api.emergencyStop(!stopped).catch(() => undefined); void refreshStatus(); }}
            className="flex items-center gap-1.5 rounded-full bg-rose-500 px-4 py-2 text-xs font-bold text-white hover:bg-rose-400"
          >
            <OctagonX size={14} /> {stopped ? "Reset stop" : "EMERGENCY STOP"}
          </button>
        </div>
      </div>

      {error && <p className="rounded-xl border border-teal-300/30 bg-white/5 px-4 py-3 text-sm">{error}</p>}

      {pending.length > 0 && (
        <section className="space-y-2 rounded-3xl border border-amber-400/40 bg-amber-400/10 p-4">
          <p className="flex items-center gap-2 font-semibold text-amber-100"><ShieldAlert size={16} /> Approval required</p>
          {pending.map((p) => (
            <div key={p.id} className="flex flex-wrap items-center justify-between gap-2 rounded-2xl bg-black/30 px-4 py-3 text-sm">
              <span>
                <span className={`mr-2 rounded-full px-2 py-0.5 text-xs font-bold ${LEVEL_BADGE[p.level ?? "MEDIUM"] ?? ""}`}>{p.level ?? "MEDIUM"}</span>
                {p.description ?? p.id}
              </span>
              <span className="flex gap-2">
                <button onClick={async () => { await api.computerApprove(p.id, true).catch(() => undefined); void refreshStatus(); }}
                  className="rounded-lg bg-teal-300 px-3 py-1.5 text-xs font-bold text-slate-950">Approve</button>
                <button onClick={async () => { await api.computerApprove(p.id, false).catch(() => undefined); void refreshStatus(); }}
                  className="rounded-lg bg-rose-400/20 px-3 py-1.5 text-xs font-bold text-rose-200">Deny</button>
              </span>
            </div>
          ))}
        </section>
      )}

      <div className="grid gap-4 xl:grid-cols-2">
        <section className="bhai-panel rounded-3xl p-5">
          <h3 className="flex items-center gap-2 font-semibold"><Eye size={16} /> Screen understanding</h3>
          <p className="bhai-muted mt-1 text-xs">Capture is authorized by you in the system dialog each time on Wayland. A vision-capable model (checked before sending) answers questions; otherwise OCR text is used.</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button onClick={() => void doCapture()} disabled={busy}
              className="flex items-center gap-1.5 rounded-xl bg-teal-300 px-3 py-2 text-sm font-semibold text-slate-950 disabled:opacity-50">
              <Camera size={15} /> Capture screen
            </button>
          </div>
          {capture && (
            <div className="mt-3 space-y-2">
              <img src={capture.url ?? api.screenFileUrl(capture.name)} alt="Captured screen" className="max-h-64 w-full rounded-2xl border border-white/10 object-contain" />
              <p className="bhai-muted text-xs">{capture.backend} · {capture.width}×{capture.height} · {capture.name}</p>
            </div>
          )}
          <form onSubmit={(e) => { e.preventDefault(); void ask(); }} className="mt-3 flex gap-2">
            <input value={question} onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ask about the screen — “What app is open? What does the error say?”"
              className="min-w-0 flex-1 rounded-xl bg-slate-800 px-3 py-2.5 text-sm outline-none" />
            <button type="submit" disabled={busy || !question.trim()}
              className="rounded-xl bg-white/10 px-4 py-2 text-sm font-medium disabled:opacity-50">Ask</button>
          </form>
          {answer && <p className="mt-3 whitespace-pre-wrap rounded-2xl bg-white/5 p-3 text-sm">{answer}</p>}
        </section>

        <section className="bhai-panel rounded-3xl p-5">
          <h3 className="flex items-center gap-2 font-semibold"><ShieldCheck size={16} /> Permissions & windows</h3>
          <p className="bhai-muted mt-1 text-xs">
            LOW = read/inspect (allowed). MEDIUM = open apps, type, navigate
            {status?.session_medium_granted ? " — session-granted now." : " — asks each time unless granted below."}{" "}
            HIGH = shell, delete, install — always asks.
          </p>
          <label className="mt-3 flex items-center gap-2 text-sm">
            <input type="checkbox" checked={!!status?.session_medium_granted}
              onChange={async (e) => { await api.sessionGrant(e.target.checked).catch(() => undefined); void refreshStatus(); }} />
            Grant MEDIUM actions for this session
          </label>

          <h4 className="mt-4 text-sm font-semibold">Windows / apps (live)</h4>
          <pre className="bhai-muted mt-1 max-h-44 overflow-auto rounded-2xl bg-black/30 p-3 text-[11px] leading-relaxed">
            {windows ? JSON.stringify(windows, null, 1).slice(0, 4000) : "loading…"}
          </pre>

          <h4 className="mt-4 text-sm font-semibold">Find UI elements (AT-SPI)</h4>
          <div className="mt-1 flex gap-2">
            <input value={elemQuery} onChange={(e) => setElemQuery(e.target.value)}
              placeholder="e.g. Save, Search, user name…"
              className="min-w-0 flex-1 rounded-xl bg-slate-800 px-3 py-2 text-sm outline-none" />
            <button onClick={() => void searchElements()} className="rounded-xl bg-white/10 px-3 py-2 text-sm">Find</button>
          </div>
          <pre className="bhai-muted mt-2 max-h-44 overflow-auto rounded-2xl bg-black/30 p-3 text-[11px] leading-relaxed">
            {elements ? JSON.stringify(elements, null, 1).slice(0, 4000) : "No search yet."}
          </pre>
          <div className="mt-3 flex flex-wrap gap-2">
            <button onClick={() => void runAction("open_app", { name: elemQuery || "Files" })}
              className="rounded-xl bg-white/10 px-3 py-2 text-xs">Open app by name ⭡</button>
            <button onClick={() => void runAction("click_element", { name: elemQuery })}
              disabled={!elemQuery.trim()} className="rounded-xl bg-white/10 px-3 py-2 text-xs disabled:opacity-40">Click element</button>
            <button onClick={() => void runAction("type_into", { name: elemQuery, text: "hello" })}
              disabled={!elemQuery.trim()} className="rounded-xl bg-white/10 px-3 py-2 text-xs disabled:opacity-40">Type “hello” into it</button>
          </div>
          <p className="bhai-muted mt-2 text-xs">Semantic actions are preferred; coordinates are a last resort (XWayland only).</p>
        </section>
      </div>
    </div>
  );
}
