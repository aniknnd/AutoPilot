import type {
  ActionResult, AgentRun, CaptureResult, ChatMessage, ComputerStatus, Conversation,
  Health, McpServer, ModelsResponse, ProviderEntry, ProviderTestResult,
  ScreenAskResult, SystemInfo, TranscribeResult,
} from "../types/api";

const BASE = import.meta.env.VITE_BACKEND_URL ?? "http://127.0.0.1:8765";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" }, ...init,
  });
  if (!r.ok) throw new Error(`${path} -> ${r.status} ${await r.text()}`);
  return r.json() as Promise<T>;
}

export const api = {
  base: BASE,
  health: () => req<Health>("/api/health"),
  system: () => req<SystemInfo>("/api/system"),

  /* settings (non-secret) */
  getSettings: () => req<Record<string, unknown>>("/api/settings"),
  putSettings: (values: Record<string, unknown>) =>
    req<Record<string, unknown>>("/api/settings", {
      method: "PUT", body: JSON.stringify({ values }),
    }),

  /* conversations */
  conversations: () => req<Conversation[]>("/api/conversations"),
  messages: (id: string) => req<ChatMessage[]>(`/api/conversations/${id}/messages`),
  deleteConversation: (id: string) =>
    req<{ deleted: string }>(`/api/conversations/${id}`, { method: "DELETE" }),

  /* Phase 3 providers */
  providers: () => req<ProviderEntry[]>("/api/providers"),
  providerConfig: (id: string, body: { base_url?: string; model?: string; api_key?: string }) =>
    req<ProviderEntry>(`/api/providers/${id}/config`, {
      method: "PUT", body: JSON.stringify(body),
    }),
  deleteProviderConfig: (id: string) =>
    req<unknown>(`/api/providers/${id}/config`, { method: "DELETE" }),
  providerTest: (id: string, base_url?: string) =>
    req<ProviderTestResult>(`/api/providers/${id}/test`, {
      method: "POST", body: JSON.stringify({ base_url: base_url ?? "" }),
    }),
  providerModels: (id: string) =>
    req<{ models: string[] }>(`/api/providers/${id}/models`),
  /* legacy ollama helpers (kept for compatibility) */
  ollamaModels: () => req<{ models: string[] }>("/api/providers/ollama/models"),
  ollamaTest: (base_url: string) => api.providerTest("ollama", base_url),

  /* Phase 2 models */
  models: () => req<ModelsResponse>("/api/models"),
  modelDownload: (id: string) =>
    req<unknown>(`/api/models/${encodeURIComponent(id)}/download`, { method: "POST" }),
  modelCancel: (id: string) =>
    req<unknown>(`/api/models/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  modelDelete: (id: string) =>
    req<unknown>(`/api/models/${encodeURIComponent(id)}`, { method: "DELETE" }),
  modelDownloads: () => req<Record<string, unknown>>("/api/models/downloads"),

  /* Phase 4 voice */
  transcribe: async (blob: Blob, language?: string): Promise<TranscribeResult> => {
    const form = new FormData();
    form.append("audio", blob, "utterance.webm");
    if (language) form.append("language", language);
    const r = await fetch(`${BASE}/api/voice/transcribe`, { method: "POST", body: form });
    if (!r.ok) throw new Error(`transcribe -> ${r.status} ${await r.text()}`);
    return r.json() as Promise<TranscribeResult>;
  },
  synthesizeUrl: (text: string, language?: string, voice?: string) => {
    const qs = new URLSearchParams({ text });
    if (language) qs.set("language", language);
    if (voice) qs.set("voice", voice);
    return `${BASE}/api/voice/synthesize?${qs.toString()}`;
  },
  synthesize: async (text: string, language?: string, voice?: string): Promise<Blob> => {
    const r = await fetch(`${BASE}/api/voice/synthesize`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, language, voice }),
    });
    if (!r.ok) throw new Error(`synthesize -> ${r.status} ${await r.text()}`);
    return r.blob();
  },
  voiceStatus: () => req<Record<string, unknown>>("/api/voice/status"),

  /* Phase 5 screen */
  screenStatus: () => req<Record<string, unknown>>("/api/screen/status"),
  screenCapture: () => req<CaptureResult>("/api/screen/capture", { method: "POST", body: "{}" }),
  screenFileUrl: (name: string) => `${BASE}/api/screen/file/${encodeURIComponent(name)}`,
  screenAsk: (question: string, provider?: string, model?: string) =>
    req<ScreenAskResult>("/api/screen/ask", {
      method: "POST", body: JSON.stringify({ question, provider, model }),
    }),

  /* Phase 6 computer */
  computerStatus: () => req<ComputerStatus>("/api/computer/status"),
  computerWindows: () => req<unknown>("/api/computer/windows"),
  computerElements: (q = "", role = "") =>
    req<unknown>(`/api/computer/elements?q=${encodeURIComponent(q)}&role=${encodeURIComponent(role)}`),
  computerAction: (action: string, params: Record<string, unknown>) =>
    req<ActionResult>("/api/computer/action", {
      method: "POST", body: JSON.stringify({ action, params }),
    }),
  computerApprovalPoll: (id: string) =>
    req<ActionResult>(`/api/computer/approvals/${id}`),
  computerApprove: (id: string, allow: boolean) =>
    req<unknown>(`/api/computer/approvals/${id}/${allow ? "approve" : "deny"}`, { method: "POST", body: "{}" }),
  emergencyStop: (stop: boolean) =>
    req<unknown>("/api/computer/emergency-stop", {
      method: "POST", body: JSON.stringify({ stopped: stop }),
    }),
  sessionGrant: (medium: boolean) =>
    req<unknown>("/api/computer/session-grant", {
      method: "POST", body: JSON.stringify({ medium }),
    }),

  /* Phase 7 tools / MCP / agent */
  toolsCatalog: () => req<unknown>("/api/tools"),
  mcpServers: () => req<unknown>("/api/tools/mcp/servers"),
  mcpSaveServers: (servers: McpServer[]) =>
    req<unknown>("/api/tools/mcp/servers", {
      method: "PUT", body: JSON.stringify({ servers }),
    }),
  mcpTest: (id: string) =>
    req<unknown>(`/api/tools/mcp/${encodeURIComponent(id)}/test`, { method: "POST", body: "{}" }),
  agentRun: (task: string, model?: string, conversation_id?: string) =>
    req<{ run_id: string }>("/api/agent/run", {
      method: "POST", body: JSON.stringify({ task, model, conversation_id }),
    }),
  agentGetRun: (id: string) => req<AgentRun>(`/api/agent/runs/${id}`),
  agentListRuns: () => req<AgentRun[]>("/api/agent/runs"),
  agentStop: (id: string) =>
    req<unknown>(`/api/agent/runs/${id}/stop`, { method: "POST", body: "{}" }),

  wsUrl: () => `${BASE.replace(/^http/, "ws")}/api/ws`,
};
