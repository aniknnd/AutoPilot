import {
  Computer, Cpu, Home, MessagesSquare, Moon, Settings as SettingsIcon,
  Sun, Wrench,
} from "lucide-react";
import { useAppStore, type Page } from "../../stores/appStore";

const ITEMS: { id: Page; label: string; icon: typeof Home }[] = [
  { id: "home", label: "Home", icon: Home },
  { id: "conversations", label: "Conversations", icon: MessagesSquare },
  { id: "computer", label: "Computer", icon: Computer },
  { id: "models", label: "Models", icon: Cpu },
  { id: "tools", label: "Tools / MCP", icon: Wrench },
  { id: "settings", label: "Settings", icon: SettingsIcon },
];

export function Sidebar() {
  const page = useAppStore((s) => s.page);
  const setPage = useAppStore((s) => s.setPage);
  const backendConnected = useAppStore((s) => s.backendConnected);
  const providerStatus = useAppStore((s) => s.providerStatus);
  const theme = useAppStore((s) => s.theme);
  const toggleTheme = useAppStore((s) => s.toggleTheme);

  return (
    <aside className="bhai-panel flex w-60 shrink-0 flex-col border-y-0 border-l-0">
      <div className="flex items-center gap-3 px-5 py-5">
        <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-gradient-to-br from-teal-300 to-indigo-400 text-slate-950 text-lg font-black">
          ভ
        </div>
        <div>
          <p className="text-base font-bold leading-tight">BhaiAI</p>
          <p className="bhai-muted text-xs leading-tight">Desktop · local-first AI</p>
        </div>
      </div>

      <nav className="flex-1 space-y-1 px-3">
        {ITEMS.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            onClick={() => setPage(id)}
            className={`flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition ${
              page === id
                ? "bg-teal-300/15 text-teal-200"
                : "text-slate-300 hover:bg-white/5"
            }`}
          >
            <Icon size={18} /> {label}
          </button>
        ))}
      </nav>

      <div className="space-y-3 px-5 py-4 text-xs">
        <div className="space-y-1.5">
          <p className="flex items-center gap-2">
            <span className={`h-2 w-2 rounded-full ${backendConnected ? "bg-emerald-400" : "bg-rose-400"}`} />
            Backend {backendConnected ? "connected" : "offline"}
          </p>
          <p className="flex items-center gap-2">
            <span className={`h-2 w-2 rounded-full ${providerStatus === "connected" ? "bg-emerald-400" : "bg-amber-400"}`} />
            Ollama {providerStatus}
          </p>
        </div>
        <button
          onClick={toggleTheme}
          className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-slate-300 hover:bg-white/5"
        >
          {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
          {theme === "dark" ? "Light theme" : "Dark theme"}
        </button>
      </div>
    </aside>
  );
}
