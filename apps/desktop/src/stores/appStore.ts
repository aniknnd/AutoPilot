import { create } from "zustand";
import type { HelloPayload } from "../types/events";
import type { Conversation } from "../types/api";

export interface UiMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  streaming?: boolean;
}

export type Page = "home" | "conversations" | "computer" | "models" | "tools" | "settings";

interface AppState {
  page: Page;
  setPage: (p: Page) => void;
  backendConnected: boolean;
  setBackendConnected: (v: boolean) => void;
  hello: HelloPayload | null;
  setHello: (h: HelloPayload) => void;
  providerStatus: string;
  setProviderStatus: (s: string) => void;
  conversationId: string | null;
  setConversationId: (id: string | null) => void;
  messages: UiMessage[];
  setMessages: (m: UiMessage[]) => void;
  pushMessage: (m: UiMessage) => void;
  appendToken: (token: string) => void;
  finishStreaming: (content: string) => void;
  recent: Conversation[];
  setRecent: (c: Conversation[]) => void;
  theme: "dark" | "light";
  toggleTheme: () => void;
  ttsEnabled: boolean;
  setTtsEnabled: (v: boolean) => void;
  setupDone: boolean;
  setSetupDone: (v: boolean) => void;
}

export const useAppStore = create<AppState>((set) => ({
  page: "home",
  setPage: (page) => set({ page }),
  backendConnected: false,
  setBackendConnected: (backendConnected) => set({ backendConnected }),
  hello: null,
  setHello: (hello) => set({ hello }),
  providerStatus: "unknown",
  setProviderStatus: (providerStatus) => set({ providerStatus }),
  conversationId: null,
  setConversationId: (conversationId) => set({ conversationId }),
  messages: [],
  setMessages: (messages) => set({ messages }),
  pushMessage: (m) => set((s) => ({ messages: [...s.messages, m] })),
  appendToken: (token) =>
    set((s) => {
      const msgs = [...s.messages];
      const last = msgs[msgs.length - 1];
      if (last?.role === "assistant" && last.streaming) {
        msgs[msgs.length - 1] = { ...last, content: last.content + token };
      } else {
        msgs.push({ id: `stream-${Date.now()}`, role: "assistant", content: token, streaming: true });
      }
      return { messages: msgs };
    }),
  finishStreaming: (content) =>
    set((s) => ({
      messages: s.messages.map((m) =>
        m.streaming ? { ...m, content: content || m.content, streaming: false } : m),
    })),
  recent: [],
  setRecent: (recent) => set({ recent }),
  theme: (localStorage.getItem("bhai-theme") as "dark" | "light") || "dark",
  toggleTheme: () =>
    set((s) => {
      const theme = s.theme === "dark" ? "light" : "dark";
      localStorage.setItem("bhai-theme", theme);
      document.documentElement.classList.toggle("dark", theme === "dark");
      return { theme };
    }),
  ttsEnabled: localStorage.getItem("bhai-tts") !== "off",
  setTtsEnabled: (ttsEnabled) => {
    localStorage.setItem("bhai-tts", ttsEnabled ? "on" : "off");
    set({ ttsEnabled });
  },
  setupDone: localStorage.getItem("bhai-setup-done") === "1",
  setSetupDone: (setupDone) => {
    if (setupDone) localStorage.setItem("bhai-setup-done", "1");
    set({ setupDone });
  },
}));
