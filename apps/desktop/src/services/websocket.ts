import type { ClientEvent, ServerEvent } from "../types/events";

/** Minimal reconnecting WebSocket client for the backend event protocol. */
export class EventSocket {
  private ws: WebSocket | null = null;
  private closedByUser = false;
  private retry = 0;

  constructor(
    private url: string,
    private onEvent: (e: ServerEvent) => void,
    private onStatus: (connected: boolean) => void,
  ) {}

  connect(): void {
    this.closedByUser = false;
    const ws = new WebSocket(this.url);
    this.ws = ws;
    ws.onopen = () => { this.retry = 0; this.onStatus(true); };
    ws.onmessage = (msg) => {
      try { this.onEvent(JSON.parse(msg.data) as ServerEvent); }
      catch { /* ignore malformed frames */ }
    };
    ws.onclose = () => {
      this.onStatus(false);
      if (!this.closedByUser) {
        this.retry = Math.min(this.retry + 1, 6);
        setTimeout(() => this.connect(), 1000 * this.retry);
      }
    };
    ws.onerror = () => ws.close();
  }

  send(event: ClientEvent): void {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ payload: {}, ...event }));
    }
  }

  close(): void {
    this.closedByUser = true;
    this.ws?.close();
    this.ws = null;
  }
}
