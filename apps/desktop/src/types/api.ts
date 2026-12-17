export interface Health { status: string; app: string; version: string; uptime_s: number }

export interface SystemInfo {
  os: string; os_release: string; machine: string; python: string;
  cpu_count: number; cpu_percent: number;
  ram_total_gb: number; ram_used_gb: number; disk_free_gb: number;
  gpu: string; session_type: string; desktop: string;
  data_dir: string; models_dir: string;
}

export interface Conversation {
  id: string; title: string; provider: string; model: string;
  created_at: string | null; updated_at: string | null;
}

export interface ChatMessage {
  id: string; role: "user" | "assistant" | "system" | "tool";
  content: string; created_at: string | null;
}

export type VoiceStateName =
  | "IDLE" | "LISTENING" | "PROCESSING_AUDIO" | "THINKING"
  | "EXECUTING" | "SPEAKING" | "ERROR";

/* ---- Phase 2: model manager ---- */
export interface ModelEntry {
  id: string;
  name?: string;
  kind?: string;
  language?: string | string[];
  languages?: string[];
  size_mb?: number;
  license?: string;
  required?: boolean;
  state?: "installed" | "missing" | "partial" | "downloading" | "failed" | string;
  downloaded_bytes?: number;
  total_bytes?: number;
  error?: string | null;
  description?: string;
}

export interface ModelsResponse {
  models: ModelEntry[];
  disk_free_gb: number;
  models_dir: string;
}

/* ---- Phase 3: providers ---- */
export interface ProviderEntry {
  id: string;
  label: string;
  phase: number;
  capabilities?: { streaming?: boolean; vision?: boolean | string; tool_calling?: boolean | string };
  configured?: boolean;
  has_api_key?: boolean;
  base_url?: string;
  model?: string;
  active?: boolean;
}

export interface ProviderTestResult { ok: boolean; detail: string; base_url?: string }

/* ---- Phase 4: voice ---- */
export interface TranscribeResult {
  text: string;
  language: string | null;
  engine: string;
  duration_s?: number;
  vad?: { engine?: string; speech_segments?: [number, number][] };
}

/* ---- Phase 5/6: screen + computer ---- */
export interface CaptureResult {
  name: string; path?: string; backend: string;
  width?: number; height?: number; url?: string;
}

export interface ScreenAskResult { answer: string; via?: string }

export interface ComputerStatus {
  emergency_stopped?: boolean;
  session_medium_granted?: boolean;
  pending?: { id: string; level?: string; description?: string; detail?: string }[];
}

export interface ActionResult {
  status: "done" | "pending" | "error" | string;
  approval_id?: string;
  result?: unknown;
  error?: string;
}

/* ---- Phase 7: tools / agent / MCP ---- */
export interface McpServer {
  id: string; name: string; command: string;
  args?: string[]; env?: Record<string, string>;
  enabled?: boolean; level?: string;
}

export interface AgentRun {
  id: string;
  status: string;
  task?: string;
  events?: { type: string; payload: Record<string, unknown>; ts?: string }[];
  result?: string | null;
  error?: string | null;
}
