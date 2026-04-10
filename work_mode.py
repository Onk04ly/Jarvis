"""
JARVIS Work Mode — Persistent Claude Code sessions via `claude -p`.
"""
from __future__ import annotations
import asyncio
import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

SESSION_FILE = Path(__file__).parent / "data" / "active_session.json"

CASUAL_PATTERNS = (
    "hello", "hi", "hey", "good morning", "good evening", "good afternoon",
    "what time", "what's the time", "what's the weather", "how are you",
    "thanks", "thank you", "ok", "okay", "got it", "sounds good", "perfect",
    "yes", "no", "sure", "cool", "great", "nice",
)


def is_casual_question(text: str) -> bool:
    t = text.lower().strip()
    if len(t.split()) <= 4:
        return True
    return any(p in t for p in CASUAL_PATTERNS)


def _find_claude() -> str:
    # Check common Windows Claude Code install locations
    candidates = [
        shutil.which("claude"),
        os.path.expandvars(r"%APPDATA%\npm\claude.cmd"),
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\claude\claude.exe"),
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return "claude"  # fallback: rely on PATH


@dataclass
class WorkSession:
    working_dir: str = ""
    project_name: str = ""
    message_count: int = 0
    started_at: float = field(default_factory=time.time)

    def _save(self):
        SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(SESSION_FILE, "w") as f:
            json.dump({
                "working_dir": self.working_dir,
                "project_name": self.project_name,
                "message_count": self.message_count,
                "started_at": self.started_at,
            }, f)

    def restore(self) -> bool:
        if not SESSION_FILE.exists():
            return False
        try:
            data = json.loads(SESSION_FILE.read_text())
            self.working_dir = data.get("working_dir", "")
            self.project_name = data.get("project_name", "")
            self.message_count = data.get("message_count", 0)
            self.started_at = data.get("started_at", time.time())
            return bool(self.working_dir)
        except Exception:
            return False

    def start(self, working_dir: str, project_name: str):
        self.working_dir = working_dir
        self.project_name = project_name
        self.message_count = 0
        self.started_at = time.time()
        self._save()

    async def send(self, user_text: str) -> str:
        claude_path = _find_claude()
        cmd = [claude_path, "-p", "--output-format", "text", "--dangerously-skip-permissions"]
        if self.message_count > 0:
            cmd.append("--continue")

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.working_dir,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(input=user_text.encode()),
                timeout=300
            )
            self.message_count += 1
            self._save()
            return stdout.decode(errors="replace").strip()
        except asyncio.TimeoutError:
            return "Timed out waiting for Claude Code, sir."
        except Exception as e:
            return f"Error running Claude Code: {e}"

    def stop(self):
        if SESSION_FILE.exists():
            SESSION_FILE.unlink()
        self.working_dir = ""
        self.project_name = ""
        self.message_count = 0
