import { useEffect, useState } from "react";
import { EventSocket } from "../services/websocket";
import { api } from "../services/api";
import { useAppStore } from "../stores/appStore";
import { useVoiceStore } from "../stores/voiceStore";
import type { HelloPayload } from "../types/events";

/** Owns the single backend WebSocket for the app lifetime. */
export function useWebSocket(): EventSocket | null {
  const [socket, setSocket] = useState<EventSocket | null>(null);
  const setBackendConnected = useAppStore((s) => s.setBackendConnected);
  const setHello = useAppStore((s) => s.setHello);
  const setProviderStatus = useAppStore((s) => s.setProviderStatus);
  const setConversationId = useAppStore((s) => s.setConversationId);
  const appendToken = useAppStore((s) => s.appendToken);
  const finishStreaming = useAppStore((s) => s.finishStreaming);
  const pushMessage = useAppStore((s) => s.pushMessage);
  const setRecent = useAppStore((s) => s.setRecent);
  const voiceSet = useVoiceStore((s) => s.setState);
  const voiceNotice = useVoiceStore((s) => s.setNotice);

  useEffect(() => {
    const socket = new EventSocket(
      api.wsUrl(),
      (event) => {
        switch (event.type) {
          case "system.hello":
            setHello(event.payload as unknown as HelloPayload);
            break;
          case "provider.connected":
            setProviderStatus("connected");
            break;
          case "provider.disconnected":
            setProviderStatus("disconnected");
            break;
          case "chat.started":
            if (event.conversation_id) setConversationId(event.conversation_id);
            break;
          case "chat.token":
            appendToken(String(event.payload.token ?? ""));
            break;
          case "chat.completed":
            finishStreaming(String(event.payload.content ?? ""));
            voiceSet("IDLE");
            api.conversations().then(setRecent).catch(() => undefined);
            break;
          case "chat.interrupted":
            finishStreaming(String(event.payload.partial ?? ""));
            voiceSet("IDLE");
            voiceNotice("Generation interrupted.");
            break;
          case "chat.error":
            finishStreaming("");
            voiceSet("ERROR");
            pushMessage({
              id: `err-${Date.now()}`, role: "system",
              content: `Error: ${String(event.payload.detail ?? "unknown")}`,
            });
            break;
          default:
            break;
        }
      },
      (connected) => setBackendConnected(connected),
    );
    setSocket(socket);
    socket.connect();
    return () => socket.close();
  }, [appendToken, finishStreaming, pushMessage, setBackendConnected, setConversationId,
      setHello, setProviderStatus, setRecent, voiceNotice, voiceSet]);

  return socket;
}

export function sendChat(socket: EventSocket | null, content: string,
                         conversationId: string | null, model?: string): void {
  socket?.send({
    type: "chat.message",
    conversation_id: conversationId,
    payload: { content, ...(model ? { model } : {}) },
  });
}

export function interruptChat(socket: EventSocket | null): void {
  socket?.send({ type: "chat.interrupt", payload: {} });
}
