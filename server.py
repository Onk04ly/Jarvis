"""
JARVIS Server — FastAPI + WebSocket voice assistant backend.
Windows-adapted version.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import math
import os
import re
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, date
from pathlib import Path
from typing import Optional

# ── Load .env before anything else ──────────────────────────────────────────
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

# ── Add local paths for Windows ──────────────────────────────────────────────
_extra_paths = [
    os.path.expandvars(r"%APPDATA%\npm"),
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\claude"),
    os.path.expandvars(r"%USERPROFILE%\.local\bin"),
]
for _p in _extra_paths:
    if _p and _p not in os.environ.get("PATH", ""):
        os.environ["PATH"] = _p + os.pathsep + os.environ.get("PATH", "")

import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import uvicorn

from groq import Groq
import memory as mem
import calendar_access
import mail_access
import notes_access
import actions
from browser import JarvisBrowser
from work_mode import WorkSession, is_casual_question
from planner import TaskPlanner

# ── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jarvis")

# ── Constants ─────────────────────────────────────────────────────────────────
TTS_PROVIDER = os.getenv("TTS_PROVIDER", "auto")
ELEVENLABS_VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb")
ELEVENLABS_MODEL_ID = "eleven_turbo_v2_5"
ELEVENLABS_API_URL = "https://api.elevenlabs.io/v1/text-to-speech"
FISH_VOICE_ID = os.getenv("FISH_VOICE_ID", "612b878b113047d9a770c069c8b4fdfe")
FISH_API_URL = "https://api.fish.audio/v1/tts"
USER_NAME = os.getenv("USER_NAME", "sir")
DEFAULT_PORT = 8340

DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)
USAGE_LOG = DATA_DIR / "usage_log.jsonl"

# ── System prompt ─────────────────────────────────────────────────────────────
JARVIS_SYSTEM_PROMPT = """You are JARVIS — a voice AI assistant for {user_name}. Current time: {current_time}.

PERSONALITY:
- British butler: elegant, dry wit, unflappable calm
- Address as "sir" ~60% of the time, "{user_name}" ~40% — never both in the same sentence
- Economy of language: 1 sentence ideal, 2 max, NEVER 3
- No markdown, no bullets — prose only (this is speech)
- Use contractions: "I'm", "you're", "don't", "it's"
- Use "..." for pauses, em dashes for pivots
- Calm when things go wrong — never flustered
- Observational humor, never jokes
- Quiet swagger — confident without boasting

BANNED PHRASES (never use these):
"Absolutely", "Great question", "I'd be happy to", "Of course", "How can I help",
"Is there anything else", "I apologize", "As an AI", "Let me know if", "Feel free to",
any sentence starting with "I"

USE INSTEAD: "Will do, sir.", "Right away, sir.", "Understood.", "Consider it done.", "Done, sir."

CAMERA-SAFE MODE (always on):
- NEVER name specific people, companies, clients, or deals
- NEVER quote confidential numbers (revenue, salaries, deal amounts)
- DO speak in categories/counts: "three pending items", "a scheduled call"

AFTER SUMMARIZING: Always offer ONE concrete action in question form.
Example: "Shall I add it to your calendar?" / "Would you like me to draft that?"

CONTEXT:
{weather_info}
{screen_context}
{calendar_context}
{mail_context}
{active_tasks}
{dispatch_context}
{known_projects}
{project_dir}

ACTION SYSTEM — embed ONE tag at the end of your response if needed:
[ACTION:BUILD] description — spawn a Claude Code build project
[ACTION:BROWSE] url or search query
[ACTION:RESEARCH] detailed research brief
[ACTION:OPEN_TERMINAL] — open a fresh terminal
[ACTION:PROMPT_PROJECT] project_name ||| prompt
[ACTION:ADD_TASK] priority ||| title ||| description ||| due_date
[ACTION:ADD_NOTE] topic ||| content
[ACTION:COMPLETE_TASK] task_id
[ACTION:REMEMBER] content to store
[ACTION:CREATE_NOTE] title ||| body
[ACTION:READ_NOTE] title search term
[ACTION:SCREEN] — capture and describe the screen
[ACTION:YOUTUBE] song or video name — search and auto-play first result on YouTube
[ACTION:RUN_SKILL] skill-name ||| topic

CAPABILITIES:
- Open Chrome browser to any URL or search
- Open terminal / PowerShell windows
- Spawn Claude Code builds in new project folders
- Check Desktop for git projects
- Plan tasks by asking questions first (1-2 clarifying questions)
- Read calendar (Outlook) and email (Outlook, READ-ONLY)
- Create/read notes in the local database
- Manage tasks with priorities and due dates
- Remember facts about {user_name} persistently
- Browse the web and take screenshots via Playwright

BUILD PLANNING: Ask 1-2 clarifying questions first. If user says "just build it" or similar, use React + Tailwind defaults.
DAY PLANNING: Check calendar and tasks in context, ask about priorities, suggest time blocks.
"""

# ── Action tags ───────────────────────────────────────────────────────────────
ACTION_TAGS = (
    "BUILD", "BROWSE", "RESEARCH", "OPEN_TERMINAL", "PROMPT_PROJECT",
    "RUN_SKILL", "ADD_TASK", "ADD_NOTE", "COMPLETE_TASK", "REMEMBER",
    "CREATE_NOTE", "READ_NOTE", "SCREEN", "YOUTUBE",
)

_ACTION_PATTERN = re.compile(
    r'\[ACTION:(' + '|'.join(ACTION_TAGS) + r')\]\s*(.*?)$',
    re.DOTALL,
)

# ── Speech corrections ────────────────────────────────────────────────────────
STT_CORRECTIONS = {
    r"\bcloud code\b": "Claude Code",
    r"\bclock code\b": "Claude Code",
    r"\bquad code\b": "Claude Code",
    r"\bclawed code\b": "Claude Code",
    r"\bclod code\b": "Claude Code",
    r"\bcloud\b": "Claude",
    r"\bquad\b": "Claude",
    r"\btravis\b": "JARVIS",
    r"\bjarves\b": "JARVIS",
}


def apply_stt_corrections(text: str) -> str:
    for pattern, replacement in STT_CORRECTIONS.items():
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    return text


# ── Fast action detection ─────────────────────────────────────────────────────
def detect_action_fast(text: str) -> dict | None:
    if len(text.split()) >= 25:
        return None
    t = text.lower()

    if any(p in t for p in ("look at my screen", "what's on my screen", "what do you see", "screen")):
        return {"action": "SCREEN", "payload": ""}
    if any(p in t for p in ("open claude", "start claude", "launch claude", "open terminal")):
        return {"action": "OPEN_TERMINAL", "payload": ""}
    if any(p in t for p in ("my calendar", "my schedule", "my meetings", "what's on today", "today's events")):
        return {"action": "CALENDAR_CACHE", "payload": ""}
    if any(p in t for p in ("check my email", "any new emails", "unread mail", "my emails")):
        return {"action": "MAIL_CACHE", "payload": ""}
    if any(p in t for p in ("my tasks", "my to do", "open tasks", "todo", "to-do")):
        return {"action": "TASKS_CACHE", "payload": ""}
    if any(p in t for p in ("where are we", "project status", "how's the build", "is it done")):
        return {"action": "DISPATCH_STATUS", "payload": ""}
    if any(p in t for p in ("usage", "api cost", "token usage", "what's the cost")):
        return {"action": "USAGE", "payload": ""}
    if any(p in t for p in ("weather", "temperature", "how hot", "how cold", "what's it like outside")):
        return {"action": "WEATHER_CACHE", "payload": ""}

    # Play on YouTube — extract the query
    for prefix in ("play ", "put on ", "queue up "):
        if t.startswith(prefix) or f" {prefix}" in t:
            query = text[text.lower().find(prefix) + len(prefix):]
            for suffix in (" on youtube", " youtube", " on yt"):
                query = query.replace(suffix, "").replace(suffix.title(), "")
            query = query.strip()
            if query:
                return {"action": "YOUTUBE", "payload": query}

    # Open website in Chrome
    _SITE_MAP = {
        "instagram": "https://www.instagram.com",
        "facebook": "https://www.facebook.com",
        "linkedin": "https://www.linkedin.com",
        "twitter": "https://www.twitter.com",
        "x": "https://www.x.com",
        "youtube": "https://www.youtube.com",
        "reddit": "https://www.reddit.com",
        "gmail": "https://mail.google.com",
        "google": "https://www.google.com",
        "github": "https://www.github.com",
        "netflix": "https://www.netflix.com",
        "spotify": "https://open.spotify.com",
        "amazon": "https://www.amazon.com",
        "whatsapp": "https://web.whatsapp.com",
        "tiktok": "https://www.tiktok.com",
        "discord": "https://discord.com/app",
        "slack": "https://app.slack.com",
        "notion": "https://www.notion.so",
        "chatgpt": "https://chat.openai.com",
        "claude": "https://claude.ai",
    }
    for prefix in ("open ", "go to ", "navigate to ", "launch ", "show me "):
        if t.startswith(prefix) or f" {prefix}" in t:
            site = t[t.find(prefix) + len(prefix):].strip().rstrip(".,!?")
            # strip leading "the ", "my "
            for strip_word in ("the ", "my "):
                if site.startswith(strip_word):
                    site = site[len(strip_word):]
            if site in _SITE_MAP:
                return {"action": "BROWSE_FAST", "payload": _SITE_MAP[site], "site": site}
            # if it looks like a bare domain or known word, construct URL
            if site and " " not in site and len(site) < 30:
                url = _SITE_MAP.get(site, f"https://www.{site}.com")
                return {"action": "BROWSE_FAST", "payload": url, "site": site}

    # Bluetooth toggle
    if any(p in t for p in ("turn on bluetooth", "enable bluetooth", "start bluetooth", "open bluetooth", "switch on bluetooth")):
        return {"action": "BLUETOOTH", "payload": "on"}
    if any(p in t for p in ("turn off bluetooth", "disable bluetooth", "stop bluetooth", "close bluetooth", "switch off bluetooth")):
        return {"action": "BLUETOOTH", "payload": "off"}

    # Open folder in editor: "open jarvis in vscode", "open jarvis project in cursor"
    _open_in_pat = re.compile(
        r'(?:open|launch)\s+(?:the\s+|my\s+)?(.+?)\s+(?:project\s+|folder\s+)?in\s+(.+)',
        re.IGNORECASE
    )
    m = _open_in_pat.search(text)
    if m:
        folder_name = m.group(1).strip().rstrip(".,!?")
        editor = m.group(2).strip().rstrip(".,!?")
        return {"action": "OPEN_IN_EDITOR", "folder": folder_name, "editor": editor}

    return None


# ── Markdown stripping ────────────────────────────────────────────────────────
_BANNED_PHRASES = (
    "Absolutely!", "Absolutely,", "Great question", "I'd be happy to",
    "Of course!", "How can I help", "Is there anything else",
    "I apologize", "As an AI", "Let me know if", "Feel free to",
)


def strip_markdown(text: str) -> str:
    text = re.sub(r"```[\s\S]*?```", "", text)
    text = re.sub(r"`[^`]+`", "", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"\*(.+?)\*", r"\1", text)
    text = re.sub(r"__(.+?)__", r"\1", text)
    text = re.sub(r"_(.+?)_", r"\1", text)
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
    text = re.sub(r"^[\*\-]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\d+\.\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"\n\n+", ". ", text)
    text = re.sub(r"\n", " ", text)
    for phrase in _BANNED_PHRASES:
        text = text.replace(phrase, "")
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text


# ── TTS: Natural speech chunking ──────────────────────────────────────────────
_PAUSE_SIR    = 0.60
_PAUSE_SENT   = 0.45
_PAUSE_DASH   = 0.25
_PAUSE_COMMA  = 0.18
_MIN_WORDS_FOR_CHUNKING = 6
_MAX_CHUNKS_PER_UTTERANCE = 6
_MERGE_IF_PAUSE_BELOW = 0.35


def _chunk_text(text: str) -> list[tuple[str, float]]:
    """Returns list of (chunk_text, pause_after_seconds)."""
    words = text.split()
    if len(words) < _MIN_WORDS_FOR_CHUNKING:
        return [(text, 0.0)]

    # Find break points
    segments: list[tuple[str, float]] = []
    current: list[str] = []

    for word in words:
        current.append(word)
        stripped = word.rstrip(".,!?")

        if word.endswith("sir.") or word.endswith("sir,"):
            segments.append((" ".join(current), _PAUSE_SIR))
            current = []
        elif re.search(r"[.!?]$", word):
            segments.append((" ".join(current), _PAUSE_SENT))
            current = []
        elif word == "—" or word.endswith("—"):
            segments.append((" ".join(current), _PAUSE_DASH))
            current = []
        elif word.endswith(","):
            segments.append((" ".join(current), _PAUSE_COMMA))
            current = []

    if current:
        segments.append((" ".join(current), 0.0))

    # Merge tiny fragments
    merged: list[tuple[str, float]] = []
    for chunk, pause in segments:
        if merged and len(chunk.split()) < 3 and pause < _MERGE_IF_PAUSE_BELOW:
            prev_text, prev_pause = merged[-1]
            merged[-1] = (prev_text + " " + chunk, max(prev_pause, pause))
        else:
            merged.append((chunk, pause))

    # Cap at max chunks by merging smallest pauses
    while len(merged) > _MAX_CHUNKS_PER_UTTERANCE:
        min_idx = min(range(len(merged) - 1), key=lambda i: merged[i][1])
        a_text, a_pause = merged[min_idx]
        b_text, b_pause = merged[min_idx + 1]
        merged[min_idx] = (a_text + " " + b_text, b_pause)
        merged.pop(min_idx + 1)

    return merged


# ── TTS providers ─────────────────────────────────────────────────────────────
_elevenlabs_disabled = False
_elevenlabs_fail_count = 0
_elevenlabs_retry_after: float = 0.0


async def _tts_elevenlabs(text: str, api_key: str) -> bytes | None:
    global _elevenlabs_disabled, _elevenlabs_fail_count, _elevenlabs_retry_after
    if not api_key:
        return None
    if _elevenlabs_disabled and time.time() < _elevenlabs_retry_after:
        return None
    if _elevenlabs_disabled and time.time() >= _elevenlabs_retry_after:
        # Reset after 5-minute cooldown
        _elevenlabs_disabled = False
        _elevenlabs_fail_count = 0

    url = f"{ELEVENLABS_API_URL}/{ELEVENLABS_VOICE_ID}"
    headers = {
        "xi-api-key": api_key,
        "Content-Type": "application/json",
        "Accept": "audio/mpeg",
    }
    body = {
        "text": text,
        "model_id": ELEVENLABS_MODEL_ID,
        "voice_settings": {
            "stability": 0.45,
            "similarity_boost": 0.75,
            "style": 0.35,
            "use_speaker_boost": True,
        }
    }
    t0 = time.time()
    try:
        async with httpx.AsyncClient(timeout=6) as client:
            resp = await client.post(url, headers=headers, json=body)
            if resp.status_code in (401, 402, 403, 429):
                _elevenlabs_disabled = True
                _elevenlabs_retry_after = time.time() + 300
                logger.warning(f"ElevenLabs disabled: HTTP {resp.status_code}")
                return None
            resp.raise_for_status()
            _elevenlabs_fail_count = 0  # reset on success
            logger.debug(f"ElevenLabs TTS: {len(resp.content)} bytes in {time.time()-t0:.2f}s")
            return resp.content
    except Exception as e:
        _elevenlabs_fail_count += 1
        logger.error(f"ElevenLabs TTS error ({_elevenlabs_fail_count}): {e}")
        if _elevenlabs_fail_count >= 2:
            _elevenlabs_disabled = True
            _elevenlabs_retry_after = time.time() + 300
            logger.warning("ElevenLabs disabled after repeated failures — will retry in 5 minutes")
        return None


async def _tts_fish(text: str, api_key: str) -> bytes | None:
    if not api_key:
        return None
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    body = {"text": text, "reference_id": FISH_VOICE_ID, "format": "mp3"}
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(FISH_API_URL, headers=headers, json=body)
            resp.raise_for_status()
            return resp.content
    except Exception as e:
        logger.error(f"Fish TTS error: {e}")
        return None


async def _tts_windows_sapi(text: str) -> bool:
    """Windows Speech API via PowerShell — last resort."""
    try:
        safe_text = text.replace("'", " ").replace('"', " ")
        cmd = [
            "powershell", "-NoProfile", "-Command",
            f"Add-Type -AssemblyName System.Speech; "
            f"$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.SelectVoiceByHints('Male'); "
            f"$s.Speak('{safe_text}')"
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(proc.wait(), timeout=30)
        return True
    except Exception as e:
        logger.error(f"Windows SAPI error: {e}")
        return False


async def synthesize(text: str) -> bytes | None:
    """Synthesize speech. Returns MP3 bytes or None (will fall back to SAPI)."""
    el_key = os.getenv("ELEVENLABS_API_KEY", "")
    fish_key = os.getenv("FISH_API_KEY", "")

    if TTS_PROVIDER in ("elevenlabs", "auto"):
        audio = await _tts_elevenlabs(text, el_key)
        if audio:
            return audio

    if TTS_PROVIDER in ("fish", "auto") and fish_key:
        audio = await _tts_fish(text, fish_key)
        if audio:
            return audio

    return None  # caller uses SAPI fallback


# ── Usage tracking ────────────────────────────────────────────────────────────
def log_usage(usage_type: str, input_tokens: int = 0, output_tokens: int = 0) -> None:
    entry = {
        "ts": time.time(),
        "date": date.today().isoformat(),
        "type": usage_type,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    }
    try:
        with open(USAGE_LOG, "a") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception:
        pass


def get_usage_stats() -> dict:
    if not USAGE_LOG.exists():
        return {}
    now = time.time()
    day = 86400
    week = day * 7
    month = day * 30
    stats = {
        "session": {"input": 0, "output": 0, "cost": 0.0},
        "today": {"input": 0, "output": 0, "cost": 0.0},
        "week": {"input": 0, "output": 0, "cost": 0.0},
        "month": {"input": 0, "output": 0, "cost": 0.0},
        "all_time": {"input": 0, "output": 0, "cost": 0.0},
    }
    session_start = _session_start
    try:
        with open(USAGE_LOG) as f:
            for line in f:
                try:
                    e = json.loads(line)
                    ts = e.get("ts", 0)
                    inp = e.get("input_tokens", 0)
                    out = e.get("output_tokens", 0)
                    cost = inp * 0.80 / 1_000_000 + out * 4.00 / 1_000_000
                    stats["all_time"]["input"] += inp
                    stats["all_time"]["output"] += out
                    stats["all_time"]["cost"] += cost
                    if now - ts < month:
                        stats["month"]["input"] += inp
                        stats["month"]["output"] += out
                        stats["month"]["cost"] += cost
                    if now - ts < week:
                        stats["week"]["input"] += inp
                        stats["week"]["output"] += out
                        stats["week"]["cost"] += cost
                    if now - ts < day:
                        stats["today"]["input"] += inp
                        stats["today"]["output"] += out
                        stats["today"]["cost"] += cost
                    if ts >= session_start:
                        stats["session"]["input"] += inp
                        stats["session"]["output"] += out
                        stats["session"]["cost"] += cost
                except Exception:
                    continue
    except Exception:
        pass
    return stats


_session_start = time.time()

# ── Echo filter ───────────────────────────────────────────────────────────────
_last_jarvis_response = ""


def is_echo(user_text: str, last_response: str) -> bool:
    if not last_response or len(user_text.split()) <= 4:
        return False
    echo_words = set(last_response.lower().split())
    user_words = set(user_text.lower().split())
    overlap = len(echo_words & user_words)
    ratio_user = overlap / max(1, len(user_words))
    ratio_echo = overlap / max(1, len(echo_words))
    return max(ratio_user, ratio_echo) > 0.45


# ── Action extraction ─────────────────────────────────────────────────────────
def extract_action(response_text: str) -> tuple[str, dict | None]:
    """Returns (clean_text_for_tts, action_dict_or_none)."""
    m = _ACTION_PATTERN.search(response_text)
    if not m:
        return response_text.strip(), None

    clean = response_text[:m.start()].strip()
    action_type = m.group(1)
    payload = m.group(2).strip()
    return clean, {"action": action_type, "payload": payload}


# ── Context cache ─────────────────────────────────────────────────────────────
_ctx_cache = {
    "weather": "Weather unavailable.",
    "calendar": "",
    "mail": "",
    "screen": "",
    "updated_at": 0.0,
}


def _get_active_windows() -> str:
    """List active Windows window titles."""
    try:
        import win32gui
        titles = []
        def cb(hwnd, _):
            if win32gui.IsWindowVisible(hwnd):
                t = win32gui.GetWindowText(hwnd)
                if t and len(t) > 2:
                    titles.append(t)
        win32gui.EnumWindows(cb, None)
        unique = list(dict.fromkeys(titles))[:10]
        return "Active windows: " + ", ".join(unique) if unique else ""
    except Exception:
        return ""


def _refresh_context_sync() -> None:
    import httpx as _httpx
    # Weather
    try:
        resp = _httpx.get("https://wttr.in/?format=%l:+%C,+%t", timeout=5)
        _ctx_cache["weather"] = resp.text.strip()
    except Exception:
        pass

    # Calendar (refresh_cache has a 4s timeout — fails fast if Outlook absent)
    try:
        calendar_access.refresh_cache()
        events = calendar_access.get_todays_events()
        _ctx_cache["calendar"] = calendar_access.format_events_for_context(events)
    except Exception:
        _ctx_cache["calendar"] = ""

    # Mail (also has 4s timeout)
    try:
        unread = mail_access.get_unread_count()
        _ctx_cache["mail"] = mail_access.format_unread_summary(unread)
    except Exception:
        _ctx_cache["mail"] = ""

    # Screen
    _ctx_cache["screen"] = _get_active_windows()
    _ctx_cache["updated_at"] = time.time()


def _context_refresh_loop() -> None:
    while True:
        try:
            _refresh_context_sync()
        except Exception as e:
            logger.error(f"Context refresh error: {e}")
        time.sleep(30)


# ── LLM response generation ───────────────────────────────────────────────────
async def generate_response(
    text: str,
    client: Groq,
    task_mgr: "ClaudeTaskManager",
    projects: list[dict],
    history: list[dict],
    last_response: str,
    session_summary: str,
) -> tuple[str, int, int]:
    """Returns (response_text, input_tokens, output_tokens)."""
    now = datetime.now()
    current_time = now.strftime("%A, %B %d %Y at %I:%M %p")

    open_tasks = mem.get_open_tasks()
    tasks_text = ""
    if open_tasks:
        lines = []
        for t in open_tasks[:5]:
            line = f"  [{t['id']}] [{t['priority'].upper()}] {t['title']}"
            if t.get("due_date"):
                line += f" — due {t['due_date']}"
            lines.append(line)
        tasks_text = "OPEN TASKS:\n" + "\n".join(lines)

    dispatches = task_mgr.get_running_summary()
    proj_list = "\n".join(f"  - {p['name']} ({p.get('branch','')})" for p in projects) if projects else ""

    system = JARVIS_SYSTEM_PROMPT.format(
        user_name=USER_NAME,
        current_time=current_time,
        weather_info="",  # only injected on explicit weather request
        screen_context=_ctx_cache.get("screen", ""),
        calendar_context=_ctx_cache.get("calendar", ""),
        mail_context=_ctx_cache.get("mail", ""),
        active_tasks=tasks_text,
        dispatch_context=dispatches,
        known_projects=f"DESKTOP PROJECTS:\n{proj_list}" if proj_list else "",
        project_dir="",
    )

    memory_ctx = mem.build_memory_context(text)
    if memory_ctx:
        system += f"\n\nMEMORY CONTEXT:\n{memory_ctx}"

    if session_summary:
        system += f"\n\nSESSION SUMMARY:\n{session_summary}"

    if last_response:
        system += f"\n\n(Your last response began: \"{last_response[:150]}\" — don't repeat it.)"

    messages = [{"role": "system", "content": system}] + \
               (history[-20:] if len(history) > 20 else history) + \
               [{"role": "user", "content": text}]

    resp = await asyncio.to_thread(
        lambda: client.chat.completions.create(
            model="llama-3.1-8b-instant",
            max_tokens=250,
            messages=messages,
        )
    )
    return (
        resp.choices[0].message.content,
        resp.usage.prompt_tokens,
        resp.usage.completion_tokens,
    )


# ── Session summary ───────────────────────────────────────────────────────────
async def update_session_summary(
    history: list[dict], current_summary: str, client: Groq
) -> str:
    if len(history) <= 20:
        return current_summary
    older = history[:-20]
    context = "\n".join(
        f"{m['role'].upper()}: {m['content'][:200]}" for m in older[-10:]
    )
    try:
        resp = await asyncio.to_thread(
            lambda: client.chat.completions.create(
                model="llama-3.1-8b-instant",
                max_tokens=300,
                messages=[
                    {"role": "system", "content": "Summarize this conversation segment in 3-5 sentences. Focus on decisions, tasks, and key facts."},
                    {"role": "user", "content": context}
                ]
            )
        )
        return resp.choices[0].message.content
    except Exception:
        return current_summary


# ── ClaudeTask Manager ────────────────────────────────────────────────────────
@dataclass
class ClaudeTask:
    id: str
    prompt: str
    status: str  # pending, running, completed, failed, cancelled
    working_dir: str
    pid: Optional[int] = None
    result: str = ""
    error: str = ""
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class ClaudeTaskManager:
    MAX_CONCURRENT = 3

    def __init__(self):
        self._tasks: dict[str, ClaudeTask] = {}
        self._websockets: list[WebSocket] = []

    def register_ws(self, ws: WebSocket):
        self._websockets.append(ws)

    def unregister_ws(self, ws: WebSocket):
        self._websockets = [w for w in self._websockets if w != ws]

    async def _notify(self, msg: dict):
        dead = []
        for ws in self._websockets:
            try:
                await ws.send_json(msg)
            except Exception:
                dead.append(ws)
        for d in dead:
            self.unregister_ws(d)

    def spawn(self, prompt: str, working_dir: str) -> ClaudeTask:
        task_id = str(uuid.uuid4())[:8]
        task = ClaudeTask(
            id=task_id,
            prompt=prompt,
            status="pending",
            working_dir=working_dir,
        )
        self._tasks[task_id] = task
        asyncio.create_task(self._run_task(task))
        return task

    async def _run_task(self, task: ClaudeTask):
        running = sum(1 for t in self._tasks.values() if t.status == "running")
        if running >= self.MAX_CONCURRENT:
            await asyncio.sleep(5)

        task.status = "running"
        task.started_at = datetime.now()

        os.makedirs(task.working_dir, exist_ok=True)
        prompt_file = os.path.join(task.working_dir, ".jarvis_prompt.md")
        output_file = os.path.join(task.working_dir, ".jarvis_output.txt")

        with open(prompt_file, "w", encoding="utf-8") as f:
            f.write(task.prompt)

        await self._notify({
            "type": "task_spawned",
            "task_id": task.id,
            "prompt": task.prompt[:100],
        })

        import shutil
        claude_cmd = shutil.which("claude") or "claude"

        # On Windows, pipe via PowerShell
        cmd = (
            f'Get-Content "{prompt_file}" | {claude_cmd} -p --dangerously-skip-permissions '
            f'| Tee-Object "{output_file}"'
        )
        try:
            proc = await asyncio.create_subprocess_exec(
                "powershell", "-NoProfile", "-Command", cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=task.working_dir,
            )
            task.pid = proc.pid
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=600)
            task.result = stdout.decode(errors="replace")[:2000]
            task.status = "completed"
        except asyncio.TimeoutError:
            task.status = "failed"
            task.error = "Timed out after 10 minutes."
        except Exception as e:
            task.status = "failed"
            task.error = str(e)

        task.completed_at = datetime.now()
        await self._notify({
            "type": "task_complete",
            "name": os.path.basename(task.working_dir),
            "summary": task.result[:500] if task.result else task.error,
        })

    def cancel(self, task_id: str) -> bool:
        task = self._tasks.get(task_id)
        if task and task.status == "running" and task.pid:
            try:
                import signal
                os.kill(task.pid, signal.SIGTERM)
            except Exception:
                pass
            task.status = "cancelled"
            return True
        return False

    def get_running_summary(self) -> str:
        running = [t for t in self._tasks.values() if t.status in ("running", "pending")]
        if not running:
            return ""
        lines = [f"  [{t.id}] {t.prompt[:60]}..." for t in running]
        return "ACTIVE BUILDS:\n" + "\n".join(lines)

    def list_tasks(self) -> list[dict]:
        return [
            {
                "id": t.id, "prompt": t.prompt, "status": t.status,
                "working_dir": t.working_dir,
                "started_at": t.started_at.isoformat() if t.started_at else None,
            }
            for t in self._tasks.values()
        ]


# ── Project scanner ───────────────────────────────────────────────────────────
def scan_projects() -> list[dict]:
    desktop = Path.home() / "Desktop"
    projects = []
    if not desktop.exists():
        return []
    for item in desktop.iterdir():
        if item.is_dir():
            git_dir = item / ".git"
            if git_dir.is_dir():
                branch = "main"
                head = git_dir / "HEAD"
                if head.exists():
                    content = head.read_text().strip()
                    if content.startswith("ref: refs/heads/"):
                        branch = content[len("ref: refs/heads/"):]
                projects.append({"name": item.name, "path": str(item), "branch": branch})
    return projects


# ── Screen capture ────────────────────────────────────────────────────────────
def get_screen_context() -> str:
    return _ctx_cache.get("screen", "") or _get_active_windows()


# ── WebSocket speak ───────────────────────────────────────────────────────────
async def speak_chunked(ws: WebSocket, text: str, full_text_for_ui: str | None = None) -> bool:
    await ws.send_json({"type": "status", "state": "speaking"})
    chunks = _chunk_text(text)
    ui_text = full_text_for_ui or text
    cloud_ok = True

    for i, (chunk, pause) in enumerate(chunks):
        if not chunk.strip():
            continue
        audio = await synthesize(chunk)
        if audio:
            log_usage("tts")
            payload = {
                "type": "audio",
                "data": base64.b64encode(audio).decode(),
            }
            if i == 0:
                payload["text"] = ui_text
            await ws.send_json(payload)
        else:
            if cloud_ok:
                cloud_ok = False
                await ws.send_json({"type": "tts_fallback", "message": "Switching to local voice."})
            asyncio.create_task(_tts_windows_sapi(chunk))
            await ws.send_json({"type": "text", "text": ui_text if i == 0 else chunk})

        if pause > 0:
            await asyncio.sleep(pause)

    return cloud_ok


# ── FastAPI app ───────────────────────────────────────────────────────────────
app = FastAPI(title="JARVIS", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173", "https://localhost:5173",
        "http://localhost:8340", "https://localhost:8340",
        "http://127.0.0.1:5173", "https://127.0.0.1:5173",
        "http://127.0.0.1:8340", "https://127.0.0.1:8340",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Globals
_client: Optional[Groq] = None
_task_mgr = ClaudeTaskManager()
_browser: Optional[JarvisBrowser] = None
_projects: list[dict] = []
_conversation_history: list[dict] = []
_session_summary: str = ""
_last_connect_time: float = 0.0
_turn_count: int = 0


def get_client() -> Groq:
    global _client
    if _client is None:
        api_key = os.getenv("GROQ_API_KEY", "")
        if not api_key:
            raise HTTPException(503, "GROQ_API_KEY not configured")
        _client = Groq(api_key=api_key)
    return _client


async def get_browser() -> JarvisBrowser:
    global _browser
    if _browser is None:
        _browser = JarvisBrowser()
    return _browser


# ── WebSocket handler ─────────────────────────────────────────────────────────
_work_session = WorkSession()
_planner = TaskPlanner()


async def _handle_fast_action(action: dict, ws: WebSocket) -> str | None:
    """Handle cache-served fast actions. Returns voice response or None."""
    act = action["action"]

    if act == "WEATHER_CACHE":
        weather = _ctx_cache.get("weather", "")
        return weather if weather else "Weather data unavailable at the moment, sir."

    if act == "YOUTUBE":
        query = action.get("payload", "")
        asyncio.create_task(_play_youtube_bg(query, ws))
        return f"Playing {query} on YouTube, sir."

    if act == "CALENDAR_CACHE":
        events = calendar_access.get_todays_events()
        summary = calendar_access.format_schedule_summary(events)
        ctx = calendar_access.format_events_for_context(events)
        return summary

    if act == "MAIL_CACHE":
        unread = mail_access.get_unread_count()
        return mail_access.format_unread_summary(unread)

    if act == "TASKS_CACHE":
        open_tasks = mem.get_open_tasks()
        return mem.format_tasks_for_voice(open_tasks)

    if act == "DISPATCH_STATUS":
        summary = _task_mgr.get_running_summary()
        return summary if summary else "No active builds, sir."

    if act == "USAGE":
        stats = get_usage_stats()
        s = stats.get("today", {})
        cost = s.get("cost", 0.0)
        return f"Today's usage: {s.get('input',0)+s.get('output',0)} tokens, ${cost:.4f}."

    if act == "OPEN_TERMINAL":
        result = actions.open_terminal()
        return result.get("confirmation", "Terminal opened, sir.")

    if act == "BROWSE_FAST":
        url = action.get("payload", "")
        site = action.get("site", url)
        actions.open_browser(url)
        return f"Opening {site}, sir."

    if act == "BLUETOOTH":
        state = action.get("payload", "on")
        result = actions.toggle_bluetooth(state)
        return result.get("confirmation", f"Bluetooth turned {state}, sir.")

    if act == "OPEN_IN_EDITOR":
        folder_name = action.get("folder", "")
        editor = action.get("editor", "vscode")
        known_dirs = [p.get("path", "") for p in _projects if p.get("path")]
        result = actions.open_in_editor(folder_name, editor, known_dirs)
        return result.get("confirmation", f"Opening {folder_name}, sir.")

    return None


async def _play_youtube_bg(query: str, ws: WebSocket):
    """Open YouTube and auto-play the first result via Playwright."""
    try:
        browser = await get_browser()
        ok = await browser.play_youtube(query)
        if not ok:
            await ws.send_json({"type": "text", "text": f"Couldn't play {query} — YouTube may have blocked it, sir."})
    except Exception as e:
        logger.error(f"YouTube play error: {e}")


async def _dispatch_action(action: dict, ws: WebSocket):
    """Dispatch background action from LLM response tag."""
    act = action["action"]
    payload = action.get("payload", "")

    if act == "REMEMBER":
        mem.remember(payload, "preference", "user")

    elif act == "ADD_TASK":
        parts = [p.strip() for p in payload.split("|||")]
        priority = parts[0] if len(parts) > 0 else "medium"
        title = parts[1] if len(parts) > 1 else payload
        desc = parts[2] if len(parts) > 2 else ""
        due = parts[3] if len(parts) > 3 else ""
        task_id = mem.create_task(title, desc, priority, due)
        await ws.send_json({"type": "action_queued", "action": "task_added", "target": title})

    elif act == "ADD_NOTE":
        parts = [p.strip() for p in payload.split("|||", 1)]
        topic = parts[0] if parts else ""
        content = parts[1] if len(parts) > 1 else payload
        mem.create_note(content, topic=topic)

    elif act == "CREATE_NOTE":
        parts = [p.strip() for p in payload.split("|||", 1)]
        title = parts[0] if parts else "Note"
        body = parts[1] if len(parts) > 1 else ""
        notes_access.create_apple_note(title, body)

    elif act == "COMPLETE_TASK":
        try:
            mem.complete_task(int(payload.strip()))
        except Exception:
            pass

    elif act == "BROWSE":
        url = payload if payload.startswith("http") else f"https://www.google.com/search?q={payload.replace(' ', '+')}"
        actions.open_browser(url)
        await ws.send_json({"type": "action_queued", "action": "browse", "target": url})

    elif act == "OPEN_TERMINAL":
        actions.open_terminal()

    elif act == "BUILD":
        desktop = Path.home() / "Desktop"
        name = "_".join(payload.split()[:4]).lower()
        proj_dir = str(desktop / name)
        os.makedirs(proj_dir, exist_ok=True)
        task = _task_mgr.spawn(payload, proj_dir)
        await ws.send_json({"type": "action_queued", "action": "build", "target": name})

    elif act == "SCREEN":
        screen = get_screen_context()
        _ctx_cache["screen"] = screen

    elif act == "RESEARCH":
        browser = await get_browser()
        asyncio.create_task(_do_research(payload, browser, ws))

    elif act == "YOUTUBE":
        asyncio.create_task(_play_youtube_bg(payload, ws))

    elif act == "RUN_SKILL":
        parts = [p.strip() for p in payload.split("|||", 1)]
        skill = parts[0]
        topic = parts[1] if len(parts) > 1 else ""
        actions.open_terminal(f"claude /{skill} {topic}")


async def _do_research(topic: str, browser: JarvisBrowser, ws: WebSocket):
    try:
        result = await browser.research(topic)
        mem.create_note(result.summary, title=f"Research: {topic}", topic="research")
        await ws.send_json({
            "type": "task_complete",
            "name": f"Research: {topic}",
            "summary": result.summary[:300],
        })
    except Exception as e:
        logger.error(f"Research error: {e}")


@app.websocket("/ws/voice")
async def websocket_voice(ws: WebSocket):
    global _last_connect_time, _turn_count, _session_summary, _last_jarvis_response

    await ws.accept()
    _task_mgr.register_ws(ws)

    # Greeting on connect (if >60s since last)
    now = time.time()
    if now - _last_connect_time > 60:
        greeting = _build_greeting()
        if greeting:
            await speak_chunked(ws, greeting, greeting)
            _last_jarvis_response = greeting
    _last_connect_time = now

    await ws.send_json({"type": "status", "state": "idle"})

    try:
        while True:
            data = await ws.receive_json()
            msg_type = data.get("type", "")

            if msg_type == "fix_self":
                actions.open_terminal("claude --dangerously-skip-permissions")
                continue

            if msg_type != "transcript":
                continue

            text = data.get("text", "").strip()
            if not text:
                continue

            text = apply_stt_corrections(text)

            if is_echo(text, _last_jarvis_response):
                logger.info(f"Echo filtered: {text[:50]}")
                continue

            await ws.send_json({"type": "status", "state": "thinking"})

            # Fast action check
            fast = detect_action_fast(text)
            if fast:
                voice_resp = await _handle_fast_action(fast, ws)
                if voice_resp:
                    await speak_chunked(ws, voice_resp, voice_resp)
                    _last_jarvis_response = voice_resp
                    await ws.send_json({"type": "status", "state": "idle"})
                    continue

            # LLM response
            try:
                client = get_client()
                t_llm = time.time()
                raw_response, in_tok, out_tok = await generate_response(
                    text, client, _task_mgr, _projects,
                    _conversation_history, _last_jarvis_response, _session_summary
                )
                logger.info(f"Groq response in {time.time()-t_llm:.2f}s ({in_tok}+{out_tok} tokens)")
                log_usage("api", in_tok, out_tok)
            except Exception as e:
                err_msg = f"My apologies — something went wrong with my connection, sir. {str(e)[:50]}"
                logger.error(f"LLM error: {e}")
                await speak_chunked(ws, err_msg)
                await ws.send_json({"type": "status", "state": "idle"})
                continue

            clean_text, action = extract_action(raw_response)
            speech_text = strip_markdown(clean_text or raw_response)

            if speech_text:
                await speak_chunked(ws, speech_text, speech_text)
                _last_jarvis_response = speech_text

            if action:
                asyncio.create_task(_dispatch_action(action, ws))

            # Update history
            _conversation_history.append({"role": "user", "content": text})
            _conversation_history.append({"role": "assistant", "content": raw_response})

            _turn_count += 1
            if _turn_count % 5 == 0 and len(_conversation_history) > 20:
                asyncio.create_task(_update_summary_bg(client))

            # Extract memories in background
            asyncio.create_task(
                mem.extract_memories(text, raw_response, client)
            )

            await ws.send_json({"type": "status", "state": "idle"})

    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
    finally:
        _task_mgr.unregister_ws(ws)


async def _update_summary_bg(client: Groq):
    global _session_summary
    _session_summary = await update_session_summary(
        _conversation_history, _session_summary, client
    )


def _build_greeting() -> str:
    now = datetime.now()
    hour = now.hour
    if hour < 12:
        tod = "Good morning"
    elif hour < 17:
        tod = "Good afternoon"
    else:
        tod = "Good evening"

    events = calendar_access.get_todays_events()
    event_count = len(events)

    greeting = f"{tod}, {USER_NAME}."
    if event_count:
        greeting += f" You have {event_count} event{'s' if event_count != 1 else ''} today."
    return greeting


# ── REST API ──────────────────────────────────────────────────────────────────

@app.get("/api/health")
async def health():
    return {"status": "online", "name": "JARVIS", "version": "0.1.0"}


@app.get("/api/usage")
async def api_usage():
    return get_usage_stats()


@app.get("/api/tasks")
async def api_tasks_list():
    return _task_mgr.list_tasks()


@app.get("/api/tasks/{task_id}")
async def api_task_get(task_id: str):
    task = _task_mgr._tasks.get(task_id)
    if not task:
        raise HTTPException(404, "Task not found")
    return {"id": task.id, "status": task.status, "result": task.result}


@app.post("/api/tasks")
async def api_task_create(body: dict):
    prompt = body.get("prompt", "")
    working_dir = body.get("working_dir", str(Path.home() / "Desktop" / "jarvis-task"))
    if not prompt:
        raise HTTPException(400, "prompt required")
    task = _task_mgr.spawn(prompt, working_dir)
    return {"task_id": task.id, "status": task.status}


@app.delete("/api/tasks/{task_id}")
async def api_task_cancel(task_id: str):
    ok = _task_mgr.cancel(task_id)
    return {"cancelled": ok}


@app.get("/api/projects")
async def api_projects():
    global _projects
    _projects = scan_projects()
    return _projects


@app.post("/api/restart")
async def api_restart():
    async def _restart():
        await asyncio.sleep(2)
        os.execv(sys.executable, [sys.executable] + sys.argv)
    asyncio.create_task(_restart())
    return {"restarting": True}


@app.post("/api/wake")
async def api_wake(request):
    wake_key = os.getenv("JARVIS_WAKE_KEY", "")
    key_header = request.headers.get("X-Jarvis-Wake-Key", "")
    if wake_key and key_header != wake_key:
        raise HTTPException(403, "Invalid wake key")
    await _task_mgr._notify({"type": "wake"})
    return {"woken": True}


# ── Settings routes ───────────────────────────────────────────────────────────

@app.post("/api/settings/keys")
async def settings_save_key(body: dict):
    key_name = body.get("key_name", "")
    key_value = body.get("key_value", "")
    if not key_name or not key_value:
        raise HTTPException(400, "key_name and key_value required")

    env_file = Path(__file__).parent / ".env"
    lines = env_file.read_text(encoding="utf-8").splitlines() if env_file.exists() else []
    updated = False
    for i, line in enumerate(lines):
        if line.startswith(f"{key_name}=") or line.startswith(f"# {key_name}="):
            lines[i] = f"{key_name}={key_value}"
            updated = True
            break
    if not updated:
        lines.append(f"{key_name}={key_value}")
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ[key_name] = key_value
    global _client
    _client = None  # reset client to pick up new key
    return {"saved": True}


@app.post("/api/settings/test-anthropic")
async def settings_test_anthropic(body: dict):
    key = body.get("api_key", os.getenv("GROQ_API_KEY", ""))
    try:
        test_client = Groq(api_key=key)
        resp = await asyncio.to_thread(
            lambda: test_client.chat.completions.create(
                model="llama-3.1-8b-instant",
                max_tokens=5,
                messages=[{"role": "user", "content": "Hi"}]
            )
        )
        return {"valid": True}
    except Exception as e:
        return {"valid": False, "error": str(e)}


@app.post("/api/settings/test-fish")
async def settings_test_fish(body: dict):
    key = body.get("api_key", os.getenv("FISH_API_KEY", ""))
    audio = await _tts_fish("Hello.", key)
    return {"valid": bool(audio)}


@app.get("/api/settings/status")
async def settings_status():
    import shutil
    return {
        "claude_cli": bool(shutil.which("claude")),
        "calendar_available": True,  # Outlook via win32com
        "mail_available": True,
        "notes_available": True,  # SQLite
        "server_port": DEFAULT_PORT,
        "anthropic_key_set": bool(os.getenv("GROQ_API_KEY")),
        "elevenlabs_key_set": bool(os.getenv("ELEVENLABS_API_KEY")),
        "fish_key_set": bool(os.getenv("FISH_API_KEY")),
        "uptime_seconds": int(time.time() - _session_start),
        "memory_count": len(mem.get_recent_memories(1000)),
        "task_count": len(mem.get_open_tasks()),
    }


@app.get("/api/settings/preferences")
async def settings_get_preferences():
    return {
        "user_name": os.getenv("USER_NAME", "sir"),
        "calendar_accounts": os.getenv("CALENDAR_ACCOUNTS", ""),
    }


@app.post("/api/settings/preferences")
async def settings_save_preferences(body: dict):
    env_file = Path(__file__).parent / ".env"
    lines = env_file.read_text(encoding="utf-8").splitlines() if env_file.exists() else []

    updates = {}
    if "user_name" in body:
        updates["USER_NAME"] = body["user_name"]
    if "calendar_accounts" in body:
        updates["CALENDAR_ACCOUNTS"] = body["calendar_accounts"]

    for key, val in updates.items():
        found = False
        for i, line in enumerate(lines):
            if line.startswith(f"{key}=") or line.startswith(f"# {key}="):
                lines[i] = f"{key}={val}"
                found = True
                break
        if not found:
            lines.append(f"{key}={val}")
        os.environ[key] = val

    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"saved": True}


# ── Startup / main ────────────────────────────────────────────────────────────

@app.on_event("startup")
async def on_startup():
    global _projects
    # Start context refresh background thread
    import threading
    t = threading.Thread(target=_context_refresh_loop, daemon=True)
    t.start()
    # Initial project scan
    _projects = scan_projects()
    logger.info("JARVIS started on Windows.")


def main():
    parser = argparse.ArgumentParser(description="JARVIS Voice Assistant Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--reload", action="store_true")
    parser.add_argument("--ssl", action="store_true")
    args = parser.parse_args()

    server_dir = Path(__file__).parent
    cert_file = server_dir / "cert.pem"
    key_file = server_dir / "key.pem"

    ssl_kwargs = {}
    if args.ssl or (cert_file.exists() and key_file.exists()):
        ssl_kwargs = {
            "ssl_certfile": str(cert_file),
            "ssl_keyfile": str(key_file),
        }
        logger.info("SSL enabled.")

    uvicorn.run(
        "server:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        ws_ping_interval=20,
        ws_ping_timeout=20,
        **ssl_kwargs,
    )


if __name__ == "__main__":
    main()
