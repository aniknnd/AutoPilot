import { useEffect } from "react";
import { Sidebar } from "./components/common/Sidebar";
import { Home } from "./pages/Home";
import { Conversations } from "./pages/Conversations";
import { Computer } from "./pages/Computer";
import { Models } from "./pages/Models";
import { Tools } from "./pages/Tools";
import { Settings } from "./pages/Settings";
import { useAppStore } from "./stores/appStore";
import { useWebSocket } from "./hooks/useWebSocket";
import { SetupWizard } from "./components/models/SetupWizard";
import { api } from "./services/api";

export default function App() {
  const page = useAppStore((s) => s.page);
  const theme = useAppStore((s) => s.theme);
  const setupDone = useAppStore((s) => s.setupDone);
  const setSetupDone = useAppStore((s) => s.setSetupDone);
  const setPage = useAppStore((s) => s.setPage);
  useWebSocket();

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
  }, [theme]);

  // Honor a completed backend setup (setup_complete) on other installs of the UI.
  useEffect(() => {
    if (setupDone) return;
    api.getSettings()
      .then((cfg) => { if (cfg.setup_complete === true) setSetupDone(true); })
      .catch(() => undefined);
  }, [setupDone, setSetupDone]);

  // Global emergency shortcut while the app is focused: Ctrl+Shift+. stops speech
  // and triggers the backend emergency stop. (In-app scope; Tauri global plugin
  // registration is added in the shell when the plugin is enabled.)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey && e.shiftKey && e.key === ".") {
        e.preventDefault();
        void api.emergencyStop(true).catch(() => undefined);
        setPage("computer");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setPage]);

  if (!setupDone) {
    return (
      <div className="h-full">
        <SetupWizard />
      </div>
    );
  }

  return (
    <div className="flex h-full">
      <Sidebar />
      <main className="flex min-w-0 flex-1 flex-col">
        {page === "home" && <Home />}
        {page === "conversations" && <Conversations />}
        {page === "computer" && <Computer />}
        {page === "models" && <Models />}
        {page === "tools" && <Tools />}
        {page === "settings" && <Settings />}
      </main>
    </div>
  );
}
