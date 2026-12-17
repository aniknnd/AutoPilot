/** WebSocket event protocol — mirrors backend/app/events.py (spec §15). */
export interface ServerEvent {
  id: string;
  type: string;
  timestamp: string;
  conversation_id: string | null;
  payload: Record<string, unknown>;
}

export interface ClientEvent {
  type: string;
  conversation_id?: string | null;
  payload?: Record<string, unknown>;
}

export interface HelloPayload {
  version: string;
  active_provider: string;
  model: string;
  ollama: { reachable: boolean; detail: string; models: string[] };
}
