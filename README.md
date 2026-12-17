# BhaiAI Desktop

A local-first AI desktop voice agent for Linux — built from scratch.
Speak or type in **Bangla or English**, chat with a local Ollama model or a
cloud provider, and (in later phases) let the agent understand your screen
and operate your computer through approved tools.

> **Status: Phase 1 — Desktop foundation.** Tauri 2 shell + React frontend +
> FastAPI backend + WebSocket + SQLite, verified end-to-end (see below).
> Speech, screen capture, computer control and MCP are later phases and are
> labelled honestly in the UI — nothing is faked.

## Architecture

```
apps/desktop/          Tauri 2 + React 19 + TypeScript + Vite + Tailwind v4 + Zustand
  src/
    pages/             Home, Conversations, Computer, Models, Tools, Settings
    components/        common (Sidebar), voice (Waveform), chat (ChatThread)
    hooks/             useWebSocket, useVoice (push-to-talk mic capture)
    services/          api.ts (REST), websocket.ts (reconnecting client)
    stores/            appStore, voiceStore  (strict-TS Zustand)
    types/             events.ts, api.ts
  src-tauri/           Rust shell; spawns + stops the Python backend on exit

backend/               Python 3.12 + FastAPI + SQLAlchemy (SQLite) + WebSocket
  app/
    main.py            app factory, CORS, lifespan
    api/               health, system, settings, providers, conversations, chat (WS)
    providers/         base LLMProvider interface + Ollama adapter + registry
    database/          models + async repository (settings/conversations/messages)
    events.py          WS envelope: {id, type, timestamp, conversation_id, payload}
    agent/ voice/ vision/ computer/ tools/ security/ models/   ← later phases
```

Data lives outside the repo: `~/.local/share/bhai-ai/` (`bhai.db`, `models/`).

## Prerequisites

| Tool | Why | Check |
|---|---|---|
| Node ≥ 18 + npm | frontend/Tauri CLI | `node -v` |
| Python ≥ 3.11 + [uv](https://docs.astral.sh/uv/) | backend | `uv --version` |
| Rust stable (rustup) | Tauri shell | `cargo --version` |
| Ollama (optional, recommended) | local LLM | `ollama --version` |
| Tauri system libs | `scripts/install-tauri-deps.sh` | Ubuntu/Debian |

## Quick start (browser mode — no Rust needed)

```bash
# 1) Backend
cd backend
uv venv --python 3.12 .venv
uv pip install -e ".[dev]"
uv run uvicorn app.main:app --host 127.0.0.1 --port 8765

# 2) Frontend (separate terminal)
cd apps/desktop
npm install
npm run dev        # http://127.0.0.1:1420
```

Then open `http://127.0.0.1:1420`, type a message (Bangla or English), and
watch the reply stream in from Ollama. If Ollama is not running you will see
a clear "not reachable" hint — start it with `ollama serve` or pick a URL in
**Settings → Ollama**. No model is assumed; models are discovered live.

Microphone (push-to-talk) works in Phase 1 as a real capture + waveform
meter. Transcription is Phase 4 — the UI says so instead of pretending.

## Desktop app (Tauri)

```bash
./scripts/install-tauri-deps.sh        # one-time, needs sudo
cd apps/desktop
npm install
npm run tauri dev                      # spawns backend/.venv uvicorn automatically
npm run tauri build                    # release binary/installers
```

The shell looks for the backend at `$BHAI_BACKEND_BIN` or
`<workspace>/backend/.venv/bin/uvicorn`, and kills it on window close.
If it cannot find it, the UI opens anyway and shows the manual start command.

## Backend API (Phase 1)

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | liveness + version + uptime |
| `GET /api/system` | OS/CPU/RAM/disk/GPU/session diagnostics |
| `GET/PUT /api/settings` | non-secret settings (API keys are rejected — Phase 3 keyring) |
| `GET /api/providers` | registered providers |
| `GET /api/providers/ollama/models` | live model discovery from Ollama |
| `POST /api/providers/ollama/test` | connection test |
| `GET /api/conversations`, `GET /{id}/messages`, `DELETE /{id}` | history (SQLite) |
| `WS /api/ws` | `system.hello`, `chat.token/completed/error/interrupted`, `ping→pong` |

## Tests

```bash
cd backend && .venv/bin/python -m pytest tests -q   # 5 passed
cd apps/desktop && npm run build                    # strict TS + Vite production build
```

## Engineering rules in force

Local-first · no hardcoded keys/URLs/models · provider-independent chat ·
secrets never in SQLite/frontend · no silent destructive actions ·
no feature claimed until tested · original code only.

## Roadmap

1. **Phase 1 (done)** — Tauri + React + FastAPI + WebSocket + initial UI
2. Phase 2 — Model manager (first-launch wizard, verified downloads)
3. Phase 3 — Cloud providers (OpenAI/Gemini/Anthropic/Groq/custom) + keyring
4. Phase 4 — Voice: VAD, Bangla/English STT + TTS, playback, barge-in
5. Phase 5 — Screen understanding (XDG portals/PipeWire), OCR, vision
6. Phase 6 — Computer control (AT-SPI/D-Bus), permission levels, emergency stop
7. Phase 7 — Agent orchestrator + MCP tools
8. Phase 8 — Packaging (DEB/AppImage), diagnostics, perf pass
