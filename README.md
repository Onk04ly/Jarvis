# JARVIS — Voice AI Assistant

> A voice-first AI assistant for Windows with a British butler personality

---

## What is JARVIS?

JARVIS listens to your voice, thinks with Claude AI, and responds in a British butler voice through ElevenLabs TTS. A particle orb visualizer reacts to audio in real time. It runs entirely on your local machine — no cloud dashboard, no subscriptions beyond API keys.

**You speak → JARVIS acts.** Open Chrome tabs, play YouTube, toggle Bluetooth, open projects in VS Code or Antigravity, manage tasks, browse the web — all hands-free.

---

## Demo

```
You:    "Open YouTube"
JARVIS: "Opening YouTube, sir."   →  Chrome opens youtube.com

You:    "Play lo-fi hip hop on YouTube"
JARVIS: "Playing lo-fi hip hop, sir."  →  YouTube video opens in Chrome

You:    "Open Jarvis in Antigravity"
JARVIS: "Opening Jarvis in Antigravity, sir."  →  Project opens in IDE

You:    "Turn on Bluetooth"
JARVIS: "Bluetooth turned on, sir."  →  Bluetooth enabled via PowerShell

You:    "What are my tasks?"
JARVIS: "You have three open tasks, sir. Two are high priority..."
```

---

## Architecture

```
Microphone → Web Speech API → WebSocket → FastAPI (Python) → Claude Haiku → ElevenLabs TTS → WebSocket → Browser Speaker
                                                  ↓
                                   Windows Bridge (PowerShell, subprocess, win32gui)
                                                  ↓
                                   Claude Code Tasks (background builds, research)
```

| Layer | Technology |
|-------|-----------|
| Backend | FastAPI + Python |
| Frontend | Vite + TypeScript + Three.js |
| Communication | WebSocket (JSON + base64 audio) |
| AI | Claude Haiku (low-latency, 250 token responses) |
| TTS | ElevenLabs → Fish Audio → pyttsx3 (fallback chain) |
| Browser automation | Playwright (Chromium) |
| Storage | SQLite with FTS5 full-text search |

---

## Features

### Voice Commands
| Say | What happens |
|-----|-------------|
| "Open YouTube / Facebook / LinkedIn / Reddit..." | Opens site in Chrome |
| "Play [song] on YouTube" | Finds and plays video in Chrome |
| "Open [project] in VS Code / Antigravity / Cursor" | Opens folder in editor |
| "Turn on / off Bluetooth" | Toggles Bluetooth via PowerShell |
| "My tasks" | Reads your task list aloud |
| "Remember that I prefer dark mode" | Stores fact in persistent memory |
| "Research [topic]" | Web search + page visits + summary |
| "Build [project description]" | Spawns Claude Code in a new terminal |
| "Open terminal" | Opens Windows Terminal |
| "What's the weather?" | Reads current weather |
| "What's my usage?" | Reports API token costs |

### System
- **Persistent memory** — remembers facts across sessions via SQLite
- **Task manager** — create, track, and complete tasks by voice
- **Project scanner** — auto-detects git repos on your Desktop
- **Background builds** — spawns Claude Code for long-running tasks
- **Three-tier context** — immediate history + session summary + long-term memory
- **Echo filter** — discards JARVIS's own voice from mic input
- **Usage tracking** — logs token costs to `data/usage_log.jsonl`

### Particle Orb
Audio-reactive Three.js visualization with 2000 particles. States:
- **Idle** — slow drift, faint glow
- **Listening** — tighter sphere, brighter
- **Thinking** — fast turbulence, electron arcs
- **Speaking** — pulses to audio bass/mid frequencies

---

## Prerequisites

- Windows 10 or 11
- Python 3.11+
- Node.js 18+
- Google Chrome (required for Web Speech API)
- [Anthropic API key](https://console.anthropic.com) — for Claude Haiku
- [ElevenLabs API key](https://elevenlabs.io) — for British "George" voice
- Fish Audio API key *(optional fallback TTS)*
- Claude Code CLI — `npm install -g @anthropic-ai/claude-code`

---

## Installation

### 1. Clone the repo

```bash
git clone https://github.com/yourusername/jarvis.git
cd jarvis
```

### 2. Create Python virtual environment

```bash
python -m venv .venv
.venv\Scripts\activate
```

### 3. Install Python dependencies

```bash
pip install -r requirements.txt
playwright install chromium
```

### 4. Install frontend dependencies

```bash
cd frontend
npm install
cd ..
```

### 5. Configure API keys

```bash
copy .env.example .env
```

Open `.env` and fill in:

```env
ANTHROPIC_API_KEY=your-key-here
ELEVENLABS_API_KEY=your-key-here
USER_NAME=Tony          # optional — JARVIS will use this name
```

### 6. Generate SSL certificates

```bash
openssl req -x509 -newkey rsa:2048 -keyout key.pem -out cert.pem -days 365 -nodes -subj "/CN=localhost"
```

> OpenSSL comes with Git for Windows. If not installed: `winget install ShiningLight.OpenSSL`

---

## Running JARVIS

### Option A — One command (recommended)

Double-click `start.bat` or run:

```bash
start.bat
```

This opens the backend, frontend, and Chrome automatically.

### Option B — Manual (two terminals)

**Terminal 1 — Backend:**
```bash
.venv\Scripts\activate
python server.py
```

**Terminal 2 — Frontend:**
```bash
cd frontend
npm run dev
```

Then open Chrome at `http://localhost:5173`.

**Click the page once** to unlock audio (Chrome requires a user gesture), then start speaking.

---

## Project Structure

```
jarvis/
├── server.py              # Main FastAPI server (~2300 lines)
├── actions.py             # Windows system actions (Chrome, terminal, Bluetooth, editors)
├── browser.py             # Playwright web browsing + YouTube
├── memory.py              # SQLite memory, tasks, notes
├── calendar_access.py     # Calendar stub (Windows — returns empty)
├── mail_access.py         # Mail stub (Windows — returns empty)
├── notes_access.py        # Local notes via SQLite
├── work_mode.py           # Persistent Claude Code sessions
├── planner.py             # Interactive task planning
├── wake_listener.py       # Optional clap-to-wake listener
├── requirements.txt
├── start.bat              # Launch script
├── setup.bat              # One-time setup script
├── .env.example
├── data/
│   ├── jarvis.db          # SQLite database
│   ├── usage_log.jsonl    # Token usage log
│   └── ambient/           # Optional nature sounds
└── frontend/
    └── src/
        ├── main.ts        # State machine + WebSocket
        ├── orb.ts         # Three.js particle orb
        ├── voice.ts       # Web Speech API + AudioPlayer
        ├── ws.ts          # WebSocket client
        └── settings.ts    # Settings panel
```

---

## Configuration

All config lives in `.env`. Key options:

| Variable | Default | Description |
|----------|---------|-------------|
| `ANTHROPIC_API_KEY` | required | Claude Haiku for AI responses |
| `ELEVENLABS_API_KEY` | required | Primary TTS voice |
| `ELEVENLABS_VOICE_ID` | `JBFqnCBsd6RMkjVDRZzb` | George (British) voice |
| `FISH_API_KEY` | optional | Fallback TTS |
| `USER_NAME` | `sir` | Name JARVIS calls you |

---

## Troubleshooting

**JARVIS says things but mic doesn't pick up my voice**
→ Check Windows microphone levels: `Win + R` → `mmsys.cpl` → Recording → device Properties → Levels. Increase microphone gain.

**"Microphone access denied"**
→ Chrome settings → Privacy → Microphone → allow `localhost`.

**TTS not working**
→ Check ElevenLabs API key in `.env`. JARVIS falls back to Fish Audio, then Windows SAPI voice automatically.

**YouTube opens wrong thing**
→ Playwright may time out finding the video. JARVIS falls back to opening the YouTube search page directly.

**Bluetooth toggle doesn't work**
→ Some systems require a restart of the Bluetooth service. Try: `Win + I` → Bluetooth & devices → toggle manually once, then JARVIS commands should work.

**`code` or `antigravity` command not found when opening editor**
→ Make sure the editor's CLI is in your PATH. For VS Code: Command Palette → "Shell Command: Install 'code' command in PATH".

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/health` | Server status |
| GET | `/api/usage` | Token usage + cost stats |
| GET | `/api/tasks` | List all tasks |
| POST | `/api/tasks` | Spawn Claude Code task |
| GET | `/api/projects` | Scan Desktop for git repos |
| POST | `/api/restart` | Restart server |
| GET | `/api/settings/status` | System status |
| POST | `/api/settings/keys` | Save API key |
| POST | `/api/settings/preferences` | Save preferences |

---

## Built With

- [FastAPI](https://fastapi.tiangolo.com) — Python web framework
- [Anthropic Claude](https://anthropic.com) — AI responses (Haiku model)
- [ElevenLabs](https://elevenlabs.io) — British voice TTS
- [Playwright](https://playwright.dev/python) — Browser automation
- [Three.js](https://threejs.org) — Particle orb visualization
- [Vite](https://vitejs.dev) — Frontend build tool
- [SQLite FTS5](https://www.sqlite.org/fts5.html) — Full-text memory search

---

## License

MIT — do whatever you want with it.

---


