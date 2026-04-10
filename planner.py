"""
JARVIS Task Planner — Interactive planning with smart questions.
"""
from __future__ import annotations
import asyncio
from dataclasses import dataclass, field
from typing import Optional

BYPASS_PHRASES = (
    "just do it", "figure it out", "just go", "skip planning",
    "don't ask", "stop asking", "wing it", "surprise me", "do your thing",
)

TASK_TYPES = ("build", "fix", "research", "refactor")

QUESTION_MAPS = {
    "build": [
        ("project", "What should we name this project?", "jarvis-app"),
        ("tech_stack", "What tech stack? (React + Tailwind is the default)", "React + Tailwind"),
        ("details", "Any specific features or requirements?", "standard setup"),
    ],
    "fix": [
        ("project", "Which project are we fixing?", "current project"),
        ("error", "What's the error or symptom?", "unknown error"),
        ("expected", "What should it do instead?", "work correctly"),
    ],
    "research": [
        ("depth", "Quick overview or deep dive?", "quick overview"),
        ("sources", "Any specific sources to check?", "top results"),
        ("output_format", "Output as summary, bullet points, or report?", "summary"),
    ],
    "refactor": [
        ("project", "Which project?", "current project"),
        ("target_file", "Which file or module to refactor?", "main file"),
        ("goal", "Goal of the refactor?", "readability"),
    ],
}


@dataclass
class TaskPlanner:
    task_type: str = ""
    original_request: str = ""
    answers: dict = field(default_factory=dict)
    _question_index: int = 0
    _questions: list = field(default_factory=list)
    _state: str = "idle"  # idle, questioning, confirming

    def _is_bypass(self, text: str) -> bool:
        t = text.lower()
        return any(p in t for p in BYPASS_PHRASES)

    async def _classify(self, text: str, groq_client) -> str:
        try:
            resp = await asyncio.to_thread(
                lambda: groq_client.chat.completions.create(
                    model="llama-3.1-8b-instant",
                    max_tokens=10,
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "Classify this task request into one of: build, fix, research, refactor. "
                                "Reply with just the single word."
                            )
                        },
                        {"role": "user", "content": text}
                    ]
                )
            )
            word = resp.choices[0].message.content.strip().lower()
            return word if word in TASK_TYPES else "build"
        except Exception:
            t = text.lower()
            if any(k in t for k in ("fix", "bug", "error", "broken", "debug")):
                return "fix"
            if any(k in t for k in ("research", "find out", "look up", "investigate")):
                return "research"
            if any(k in t for k in ("refactor", "clean up", "reorganize", "restructure")):
                return "refactor"
            return "build"

    async def start_planning(self, text: str, groq_client) -> str:
        self.original_request = text
        if self._is_bypass(text):
            self._state = "idle"
            return "__BYPASS__"

        self.task_type = await self._classify(text, groq_client)
        self._questions = QUESTION_MAPS.get(self.task_type, QUESTION_MAPS["build"])
        self._question_index = 0
        self.answers = {}
        self._state = "questioning"

        key, question, default = self._questions[0]
        return f"{question} (default: {default})"

    def process_answer(self, answer: str) -> Optional[str]:
        if self._state != "questioning":
            return None

        key, _, default = self._questions[self._question_index]
        self.answers[key] = answer.strip() if answer.strip() else default
        self._question_index += 1

        if self._question_index >= len(self._questions):
            self._state = "confirming"
            return self._build_confirmation()

        _, question, default = self._questions[self._question_index]
        return f"{question} (default: {default})"

    def _build_confirmation(self) -> str:
        lines = [f"Here's the plan for {self.task_type}:"]
        for key, val in self.answers.items():
            lines.append(f"  {key}: {val}")
        lines.append("Shall I proceed?")
        return "\n".join(lines)

    def handle_confirmation(self, text: str) -> str:
        t = text.lower().strip()
        if any(w in t for w in ("yes", "yeah", "yep", "go", "proceed", "do it", "ok", "sure")):
            self._state = "idle"
            return self.build_prompt()
        if any(w in t for w in ("no", "cancel", "stop", "abort")):
            self._state = "idle"
            return "__CANCELLED__"
        # Treat as modification
        self._state = "questioning"
        self._question_index = 0
        return self._questions[0][1]

    def build_prompt(self) -> str:
        parts = [f"Task type: {self.task_type}", f"Original request: {self.original_request}"]
        for key, val in self.answers.items():
            parts.append(f"{key}: {val}")
        if self.task_type == "build":
            parts.append("Tech stack: " + self.answers.get("tech_stack", "React + Tailwind"))
        return "\n".join(parts)

    @property
    def is_active(self) -> bool:
        return self._state in ("questioning", "confirming")

    @property
    def state(self) -> str:
        return self._state
