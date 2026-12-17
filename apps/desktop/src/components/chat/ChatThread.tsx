import { useEffect, useRef } from "react";
import { Volume2 } from "lucide-react";
import { useAppStore } from "../../stores/appStore";

const STATE_HINT: Record<string, string> = {
  IDLE: "Ready",
  LISTENING: "Listening…",
  PROCESSING_AUDIO: "Processing audio…",
  THINKING: "Thinking…",
  EXECUTING: "Executing…",
  SPEAKING: "Speaking…",
  ERROR: "Something needs attention",
};

export function ChatThread({ onSpeak }: { onSpeak?: (text: string) => void }) {
  const messages = useAppStore((s) => s.messages);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  if (messages.length === 0) {
    return (
      <div className="bhai-muted py-10 text-center text-sm">
        <p className="text-base text-slate-300">আসসালামু আলাইকুম / Hello — I'm BhaiAI.</p>
        <p className="mt-1">Type or speak a task in Bangla or English. BhaiAI will use the desktop agent to carry it out.</p>
      </div>
    );
  }

  return (
    <div className="space-y-3 overflow-y-auto pr-1" style={{ maxHeight: 380 }}>
      {messages.map((m) => (
        <div key={m.id} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
          <div
            className={`max-w-[78%] whitespace-pre-wrap rounded-2xl px-4 py-3 text-sm leading-relaxed ${
              m.role === "user"
                ? "bg-teal-300 text-slate-950"
                : m.role === "system"
                  ? "bg-rose-400/15 text-rose-200"
                  : "bhai-panel text-slate-100"
            }`}
          >
            {m.content}
            {m.streaming && <span className="ml-1 inline-block h-3 w-1.5 animate-pulse bg-teal-300 align-middle" />}
            {m.role === "assistant" && !m.streaming && onSpeak && m.content.trim() && (
              <button
                onClick={() => onSpeak(m.content)}
                className="ml-2 inline-flex items-center gap-1 rounded-md bg-white/10 px-1.5 py-0.5 text-[11px] text-teal-200 hover:bg-white/20"
                aria-label="Listen to this reply"
              >
                <Volume2 size={12} /> Listen
              </button>
            )}
          </div>
        </div>
      ))}
      <div ref={bottomRef} />
    </div>
  );
}

export function voiceHint(state: string): string {
  return STATE_HINT[state] ?? state;
}
