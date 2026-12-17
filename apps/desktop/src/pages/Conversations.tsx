import { useEffect, useState } from "react";
import { Trash2 } from "lucide-react";
import { api } from "../services/api";
import { useAppStore } from "../stores/appStore";
import type { ChatMessage, Conversation } from "../types/api";

export function Conversations() {
  const [items, setItems] = useState<Conversation[]>([]);
  const [selected, setSelected] = useState<Conversation | null>(null);
  const [msgs, setMsgs] = useState<ChatMessage[]>([]);
  const [error, setError] = useState<string | null>(null);
  const setPage = useAppStore((s) => s.setPage);
  const setConversationId = useAppStore((s) => s.setConversationId);
  const setMessages = useAppStore((s) => s.setMessages);

  const load = () =>
    api.conversations().then(setItems).catch((e) =>
      setError(`Backend unreachable: ${e instanceof Error ? e.message : String(e)}`));

  useEffect(() => { void load(); }, []);

  const open = async (c: Conversation) => {
    setSelected(c);
    setMsgs(await api.messages(c.id).catch(() => []));
  };

  const remove = async (id: string) => {
    await api.deleteConversation(id).catch(() => undefined);
    if (selected?.id === id) { setSelected(null); setMsgs([]); }
    void load();
  };

  const continueInHome = () => {
    if (!selected) return;
    setConversationId(selected.id);
    setMessages(msgs.map((m) => ({
      id: m.id, role: m.role === "assistant" ? "assistant" : m.role === "user" ? "user" : "system",
      content: m.content,
    })));
    setPage("home");
  };

  return (
    <div className="flex min-h-0 flex-1 gap-4 p-6">
      <section className="bhai-panel w-80 shrink-0 overflow-y-auto rounded-3xl p-4">
        <h2 className="mb-3 text-sm font-bold">Conversations</h2>
        {error && <p className="text-sm text-rose-300">{error}</p>}
        {items.length === 0 && !error && <p className="bhai-muted text-sm">No conversations yet. Send a message on Home.</p>}
        <ul className="space-y-1">
          {items.map((c) => (
            <li key={c.id} className="group flex items-center gap-1">
              <button onClick={() => void open(c)}
                className={`min-w-0 flex-1 truncate rounded-xl px-3 py-2 text-left text-sm ${selected?.id === c.id ? "bg-teal-300/15 text-teal-100" : "hover:bg-white/5"}`}>
                {c.title}
                <span className="bhai-muted block text-xs">{c.model || c.provider}</span>
              </button>
              <button onClick={() => void remove(c.id)} className="hidden rounded-lg p-1.5 text-rose-300 group-hover:block" aria-label="Delete conversation">
                <Trash2 size={15} />
              </button>
            </li>
          ))}
        </ul>
      </section>

      <section className="bhai-panel min-w-0 flex-1 overflow-y-auto rounded-3xl p-5">
        {!selected && <p className="bhai-muted text-sm">Select a conversation to read it here.</p>}
        {selected && (
          <>
            <div className="mb-4 flex items-center justify-between">
              <h3 className="truncate font-bold">{selected.title}</h3>
              <button onClick={continueInHome} className="rounded-lg bg-teal-300 px-3 py-1.5 text-xs font-semibold text-slate-950">
                Continue on Home
              </button>
            </div>
            <div className="space-y-3">
              {msgs.map((m) => (
                <div key={m.id} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
                  <div className={`max-w-[78%] whitespace-pre-wrap rounded-2xl px-4 py-2.5 text-sm ${
                    m.role === "user" ? "bg-teal-300 text-slate-950" : "bhai-panel"
                  }`}>{m.content}</div>
                </div>
              ))}
            </div>
          </>
        )}
      </section>
    </div>
  );
}
