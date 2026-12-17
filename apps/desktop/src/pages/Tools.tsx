import { useCallback, useEffect, useRef, useState } from "react";
import { Bot, Plus, Trash2, Wrench, PlugZap } from "lucide-react";
import { api } from "../services/api";
import type { AgentRun, McpServer } from "../types/api";

interface AnyRecord { [k: string]: unknown }

function asArray(v: unknown): AnyRecord[] {
  if (Array.isArray(v)) return v as AnyRecord[];
  if (v && typeof v === "object") {
    const o = v as AnyRecord;
    for (const k of ["tools", "servers", "items", "catalog"]) {
      if (Array.isArray(o[k])) return o[k] as AnyRecord[];
    }
  }
  return [];
}

export function Tools() {
  const [catalog, setCatalog] = useState<AnyRecord[]>([]);
  const [servers, setServers] = useState<McpServer[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [task, setTask] = useState("");
  const [run, setRun] = useState<AgentRun | null>(null);
  const [running, setRunning] = useState(false);
  const pollRef = useRef<number | undefined>(undefined);

  const load = useCallback(async () => {
    setError(null);
    try {
      setCatalog(asArray(await api.toolsCatalog()));
    } catch (e) {
      setError(`Tools catalog unavailable: ${e instanceof Error ? e.message : String(e)}`);
    }
    try {
      setServers(asArray(await api.mcpServers()) as unknown as McpServer[]);
    } catch { /* MCP optional */ }
  }, []);

  useEffect(() => {
    void load();
    api.agentListRuns().then((runs) => {
      const last = (runs as unknown as AgentRun[])[0];
      if (last) setRun(last);
    }).catch(() => undefined);
    return () => window.clearInterval(pollRef.current);
  }, [load]);

  const patchServer = (idx: number, p: Partial<McpServer>) =>
    setServers((s) => s.map((x, i) => (i === idx ? { ...x, ...p } : x)));

  const saveServers = async () => {
    setError(null); setNotice(null);
    try {
      await api.mcpSaveServers(servers);
      setNotice("MCP servers saved.");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const testServer = async (srv: McpServer) => {
    setError(null); setNotice(null);
    try {
      await api.mcpSaveServers(servers);
      const r = await api.mcpTest(srv.id) as AnyRecord;
      setNotice(`Test ${srv.name}: ${JSON.stringify(r).slice(0, 400)}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const pollRun = (id: string) => {
    window.clearInterval(pollRef.current);
    pollRef.current = window.setInterval(async () => {
      try {
        const r = await api.agentGetRun(id);
        setRun(r);
        if (r.status !== "running") {
          window.clearInterval(pollRef.current);
          setRunning(false);
        }
      } catch { /* keep polling */ }
    }, 1500);
  };

  const startAgent = async () => {
    if (!task.trim()) return;
    setError(null); setNotice(null); setRunning(true);
    try {
      const r = await api.agentRun(task.trim());
      setRun({ id: r.run_id, status: "running", task: task.trim(), events: [] });
      pollRun(r.run_id);
    } catch (e) {
      setRunning(false);
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const approveFromRun = async (approvalId: string, allow: boolean) => {
    // Agent approvals share the computer approval endpoints.
    await api.computerApprove(approvalId, allow).catch(() => undefined);
    if (run) pollRun(run.id);
  };

  const events = run?.events ?? [];
  const approvalEvents = events.filter((e) => e.type.includes("approval"));

  return (
    <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-6">
      <div>
        <h2 className="text-xl font-bold">Tools / MCP</h2>
        <p className="bhai-muted mt-1 max-w-2xl text-sm">
          Built-in tools (filesystem, terminal, browser, screen, semantic UI) plus your MCP
          servers. The agent plans, asks permission for MEDIUM/HIGH actions, executes, and
          verifies results. Model-generated shell/code never runs unapproved.
        </p>
      </div>

      {error && <p className="rounded-xl border border-rose-400/40 bg-rose-400/10 px-4 py-3 text-sm text-rose-200">{error}</p>}
      {notice && <p className="rounded-xl border border-teal-300/30 bg-white/5 px-4 py-3 text-sm">{notice}</p>}

      <section className="bhai-panel rounded-3xl p-5">
        <h3 className="flex items-center gap-2 font-semibold"><Bot size={16} /> Agent task</h3>
        <p className="bhai-muted mt-1 text-xs">Examples: “Open the Files app and list my home folder”, “What windows are open? Click the Settings window”, “Create a file notes.txt on the Desktop saying hello”.</p>
        <div className="mt-3 flex gap-2">
          <input value={task} onChange={(e) => setTask(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") void startAgent(); }}
            placeholder="Tell BhaiAI what to do on this computer…"
            className="min-w-0 flex-1 rounded-xl bg-slate-800 px-3 py-2.5 text-sm outline-none" />
          <button onClick={() => void startAgent()} disabled={running || !task.trim()}
            className="rounded-xl bg-teal-300 px-4 py-2.5 text-sm font-semibold text-slate-950 disabled:opacity-50">
            {running ? "Running…" : "Run"}
          </button>
          {running && run && (
            <button onClick={async () => { await api.agentStop(run.id).catch(() => undefined); }}
              className="rounded-xl bg-rose-400/20 px-4 py-2.5 text-sm font-semibold text-rose-200">Stop</button>
          )}
        </div>

        {approvalEvents.length > 0 && (
          <div className="mt-3 space-y-2 rounded-2xl border border-amber-400/40 bg-amber-400/10 p-3">
            {approvalEvents.map((e, i) => {
              const aid = String(e.payload.approval_id ?? e.payload.id ?? "");
              return (
                <div key={i} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                  <span>Approval: {String(e.payload.description ?? e.type)}</span>
                  {aid && (
                    <span className="flex gap-2">
                      <button onClick={() => void approveFromRun(aid, true)} className="rounded-lg bg-teal-300 px-3 py-1 text-xs font-bold text-slate-950">Approve</button>
                      <button onClick={() => void approveFromRun(aid, false)} className="rounded-lg bg-rose-400/20 px-3 py-1 text-xs font-bold text-rose-200">Deny</button>
                    </span>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {run && (
          <div className="mt-3">
            <p className="text-sm">
              <span className="bhai-muted">Run</span> {run.id} · <b>{run.status}</b>
              {run.result ? <span> — {run.result}</span> : null}
              {run.error ? <span className="text-rose-300"> — {run.error}</span> : null}
            </p>
            <div className="mt-2 max-h-72 space-y-1 overflow-auto rounded-2xl bg-black/30 p-3 text-xs">
              {events.length === 0 && <p className="bhai-muted">No events yet…</p>}
              {events.map((e, i) => (
                <p key={i}><span className="text-teal-300">{e.type}</span>{" "}
                  <span className="bhai-muted">{JSON.stringify(e.payload).slice(0, 320)}</span></p>
              ))}
            </div>
          </div>
        )}
      </section>

      <section className="bhai-panel rounded-3xl p-5">
        <h3 className="flex items-center gap-2 font-semibold"><Wrench size={16} /> Built-in tools</h3>
        <ul className="mt-3 grid gap-2 md:grid-cols-2">
          {catalog.map((t, i) => (
            <li key={String(t.name ?? i)} className="rounded-2xl bg-white/5 px-3 py-2 text-sm">
              <span className="font-medium">{String(t.name ?? "tool")}</span>
              <span className="bhai-muted block text-xs">{String(t.description ?? "")}</span>
              {t.level ? <span className="mt-1 inline-block rounded-full bg-white/10 px-2 py-0.5 text-[11px]">{String(t.level)}</span> : null}
            </li>
          ))}
          {catalog.length === 0 && <li className="bhai-muted text-sm">Loading catalog…</li>}
        </ul>
      </section>

      <section className="bhai-panel rounded-3xl p-5">
        <div className="flex items-center justify-between">
          <h3 className="flex items-center gap-2 font-semibold"><PlugZap size={16} /> MCP servers (stdio)</h3>
          <button onClick={() => setServers((s) => [...s, { id: `srv-${Date.now()}`, name: "New server", command: "", args: [], env: {}, enabled: true }])}
            className="flex items-center gap-1 rounded-lg bg-white/10 px-3 py-1.5 text-xs"><Plus size={13} /> Add</button>
        </div>
        <p className="bhai-muted mt-1 text-xs">Command + args are executed directly (no shell). Example: <span className="font-mono">npx -y @modelcontextprotocol/server-filesystem /home/you</span></p>
        <div className="mt-3 space-y-3">
          {servers.map((srv, i) => (
            <div key={srv.id} className="space-y-2 rounded-2xl bg-white/5 p-3">
              <div className="flex gap-2">
                <input value={srv.name} onChange={(e) => patchServer(i, { name: e.target.value })}
                  className="rounded-lg bg-slate-800 px-2 py-1.5 text-sm" placeholder="Name" />
                <input value={srv.command} onChange={(e) => patchServer(i, { command: e.target.value })}
                  className="min-w-0 flex-1 rounded-lg bg-slate-800 px-2 py-1.5 font-mono text-sm" placeholder="command (e.g. npx)" />
                <button onClick={() => setServers((s) => s.filter((_, j) => j !== i))}
                  className="rounded-lg bg-rose-400/15 px-2 text-rose-200" aria-label="Remove server"><Trash2 size={14} /></button>
              </div>
              <div className="flex gap-2">
                <input value={(srv.args ?? []).join(" ")} onChange={(e) => patchServer(i, { args: e.target.value.trim() ? e.target.value.split(/\s+/) : [] })}
                  className="min-w-0 flex-1 rounded-lg bg-slate-800 px-2 py-1.5 font-mono text-xs" placeholder="args, space separated" />
                <button onClick={() => void testServer(srv)} className="rounded-lg bg-teal-300/20 px-3 py-1.5 text-xs font-semibold text-teal-100">Test</button>
              </div>
            </div>
          ))}
          {servers.length === 0 && <p className="bhai-muted text-sm">No MCP servers configured yet.</p>}
        </div>
        <button onClick={() => void saveServers()} className="mt-3 rounded-xl bg-teal-300 px-4 py-2 text-sm font-semibold text-slate-950">Save servers</button>
      </section>
    </div>
  );
}
