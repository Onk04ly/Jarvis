"""
JARVIS Memory Module — SQLite-backed memory, tasks, and notes with FTS5 search.
"""
import sqlite3
import time
import json
import re
import os
import asyncio
from pathlib import Path

DB_PATH = Path(__file__).parent / "data" / "jarvis.db"


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


_conn: sqlite3.Connection | None = None


def _db() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = _get_conn()
    return _conn


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = _db()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type TEXT NOT NULL,
            content TEXT NOT NULL,
            source TEXT DEFAULT '',
            importance INTEGER DEFAULT 5,
            created_at REAL NOT NULL,
            last_accessed REAL,
            access_count INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            priority TEXT DEFAULT 'medium',
            status TEXT DEFAULT 'open',
            due_date TEXT,
            due_time TEXT,
            project TEXT DEFAULT '',
            tags TEXT DEFAULT '[]',
            notes TEXT DEFAULT '',
            created_at REAL NOT NULL,
            completed_at REAL
        );

        CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT DEFAULT '',
            content TEXT NOT NULL,
            topic TEXT DEFAULT '',
            tags TEXT DEFAULT '[]',
            created_at REAL NOT NULL,
            updated_at REAL
        );

        CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts
            USING fts5(content, type, source, content='memories', content_rowid='id');

        CREATE VIRTUAL TABLE IF NOT EXISTS task_fts
            USING fts5(title, description, project, notes, content='tasks', content_rowid='id');

        CREATE VIRTUAL TABLE IF NOT EXISTS note_fts
            USING fts5(title, content, topic, content='notes', content_rowid='id');
    """)
    db.commit()


# ---------------------------------------------------------------------------
# Memory
# ---------------------------------------------------------------------------

def remember(content: str, mem_type: str = "fact", source: str = "", importance: int = 5) -> int:
    db = _db()
    now = time.time()
    cur = db.execute(
        "INSERT INTO memories (type, content, source, importance, created_at) VALUES (?,?,?,?,?)",
        (mem_type, content, source, importance, now)
    )
    row_id = cur.lastrowid
    db.execute(
        "INSERT INTO memory_fts(rowid, content, type, source) VALUES (?,?,?,?)",
        (row_id, content, mem_type, source)
    )
    db.commit()
    return row_id


def _sanitize_fts_query(query: str) -> str:
    query = query.replace("'", "").replace('"', "")
    for op in ("AND", "OR", "NOT", "NEAR"):
        query = re.sub(rf"\b{op}\b", "", query, flags=re.IGNORECASE)
    words = [w for w in query.split() if len(w) > 2][:5]
    return " OR ".join(words) if words else "memory"


def recall(query: str, limit: int = 5) -> list[dict]:
    db = _db()
    fts_query = _sanitize_fts_query(query)
    try:
        rows = db.execute(
            """
            SELECT m.* FROM memories m
            JOIN memory_fts fts ON fts.rowid = m.id
            WHERE memory_fts MATCH ?
            ORDER BY m.importance DESC, m.created_at DESC
            LIMIT ?
            """,
            (fts_query, limit)
        ).fetchall()
    except Exception:
        rows = []

    now = time.time()
    result = []
    for row in rows:
        db.execute(
            "UPDATE memories SET last_accessed=?, access_count=access_count+1 WHERE id=?",
            (now, row["id"])
        )
        result.append(dict(row))
    db.commit()
    return result


def get_recent_memories(limit: int = 10) -> list[dict]:
    return [dict(r) for r in _db().execute(
        "SELECT * FROM memories ORDER BY created_at DESC LIMIT ?", (limit,)
    ).fetchall()]


def get_important_memories(limit: int = 10) -> list[dict]:
    return [dict(r) for r in _db().execute(
        "SELECT * FROM memories ORDER BY importance DESC, created_at DESC LIMIT ?", (limit,)
    ).fetchall()]


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------

def create_task(title: str, description: str = "", priority: str = "medium",
                due_date: str = "", due_time: str = "", project: str = "",
                tags: list | None = None) -> int:
    db = _db()
    now = time.time()
    tags_json = json.dumps(tags or [])
    cur = db.execute(
        """INSERT INTO tasks (title, description, priority, due_date, due_time,
           project, tags, created_at) VALUES (?,?,?,?,?,?,?,?)""",
        (title, description, priority, due_date, due_time, project, tags_json, now)
    )
    row_id = cur.lastrowid
    db.execute(
        "INSERT INTO task_fts(rowid, title, description, project, notes) VALUES (?,?,?,?,?)",
        (row_id, title, description, project, "")
    )
    db.commit()
    return row_id


def get_open_tasks(project: str | None = None) -> list[dict]:
    db = _db()
    priority_order = "CASE priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END"
    if project:
        rows = db.execute(
            f"SELECT * FROM tasks WHERE status='open' AND project=? ORDER BY {priority_order}, due_date",
            (project,)
        ).fetchall()
    else:
        rows = db.execute(
            f"SELECT * FROM tasks WHERE status='open' ORDER BY {priority_order}, due_date"
        ).fetchall()
    return [dict(r) for r in rows]


def get_tasks_for_date(date_str: str) -> list[dict]:
    return [dict(r) for r in _db().execute(
        "SELECT * FROM tasks WHERE due_date=? AND status='open'", (date_str,)
    ).fetchall()]


def complete_task(task_id: int) -> None:
    db = _db()
    db.execute(
        "UPDATE tasks SET status='done', completed_at=? WHERE id=?",
        (time.time(), task_id)
    )
    db.commit()


def search_tasks(query: str, limit: int = 5) -> list[dict]:
    db = _db()
    fts_query = _sanitize_fts_query(query)
    try:
        rows = db.execute(
            """SELECT t.* FROM tasks t
               JOIN task_fts ON task_fts.rowid = t.id
               WHERE task_fts MATCH ? AND t.status='open'
               LIMIT ?""",
            (fts_query, limit)
        ).fetchall()
    except Exception:
        rows = []
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Notes
# ---------------------------------------------------------------------------

def create_note(content: str, title: str = "", topic: str = "",
                tags: list | None = None) -> int:
    db = _db()
    now = time.time()
    tags_json = json.dumps(tags or [])
    cur = db.execute(
        "INSERT INTO notes (title, content, topic, tags, created_at, updated_at) VALUES (?,?,?,?,?,?)",
        (title, content, topic, tags_json, now, now)
    )
    row_id = cur.lastrowid
    db.execute(
        "INSERT INTO note_fts(rowid, title, content, topic) VALUES (?,?,?,?)",
        (row_id, title, content, topic)
    )
    db.commit()
    return row_id


def search_notes(query: str, limit: int = 5) -> list[dict]:
    db = _db()
    fts_query = _sanitize_fts_query(query)
    try:
        rows = db.execute(
            """SELECT n.* FROM notes n
               JOIN note_fts ON note_fts.rowid = n.id
               WHERE note_fts MATCH ?
               ORDER BY n.updated_at DESC
               LIMIT ?""",
            (fts_query, limit)
        ).fetchall()
    except Exception:
        rows = []
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Context builders
# ---------------------------------------------------------------------------

def build_memory_context(user_message: str) -> str:
    parts = []

    open_tasks = get_open_tasks()[:5]
    if open_tasks:
        task_lines = []
        for t in open_tasks:
            line = f"  [{t['priority'].upper()}] {t['title']}"
            if t.get("due_date"):
                line += f" (due {t['due_date']})"
            task_lines.append(line)
        parts.append("ACTIVE TASKS:\n" + "\n".join(task_lines))

    memories = recall(user_message, limit=3)
    important = get_important_memories(limit=3)

    seen_ids = set()
    combined = []
    for m in memories + important:
        if m["id"] not in seen_ids:
            seen_ids.add(m["id"])
            combined.append(m)

    if combined:
        mem_lines = [f"  [{m['type']}] {m['content']}" for m in combined]
        parts.append("MEMORY:\n" + "\n".join(mem_lines))

    return "\n\n".join(parts)


def format_tasks_for_voice(tasks: list[dict]) -> str:
    open_tasks = [t for t in tasks if t["status"] == "open"]
    if not open_tasks:
        return "No tasks on the list, sir."
    if len(open_tasks) == 1:
        return f"One task: {open_tasks[0]['title']}."
    high = [t for t in open_tasks if t["priority"] == "high"]
    top3 = [t["title"] for t in open_tasks[:3]]
    result = f"You have {len(open_tasks)} open tasks."
    if high:
        result += f" {len(high)} high-priority."
    result += " " + ", ".join(top3) + "."
    return result


def format_plan_for_voice(tasks: list[dict], events: list[dict]) -> str:
    parts = []
    if events:
        parts.append(f"{len(events)} calendar event{'s' if len(events) != 1 else ''} today")
    open_tasks = [t for t in tasks if t["status"] == "open"]
    if open_tasks:
        parts.append(f"{len(open_tasks)} open task{'s' if len(open_tasks) != 1 else ''}")
    if not parts:
        return "Schedule is clear and task list is empty, sir."
    return "You have " + " and ".join(parts) + ", sir."


async def extract_memories(user_text: str, jarvis_response: str, groq_client) -> list[str]:
    if len(user_text) < 15:
        return []
    try:
        resp = await asyncio.to_thread(
            lambda: groq_client.chat.completions.create(
                model="llama-3.1-8b-instant",
                max_tokens=200,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "Extract CONCRETE facts from this conversation snippet. "
                            "Only extract: preferences, decisions, names, dates, plans, goals, facts the user stated. "
                            "Return a JSON array of {type, content, importance} objects. "
                            "Types: fact, preference, project, person, decision. "
                            "Importance 1-10. Return [] if nothing worth storing."
                        )
                    },
                    {
                        "role": "user",
                        "content": f"User: {user_text}\nJARVIS: {jarvis_response}"
                    }
                ]
            )
        )
        text = resp.choices[0].message.content.strip()
        start = text.find("[")
        end = text.rfind("]") + 1
        if start >= 0 and end > start:
            items = json.loads(text[start:end])
            stored = []
            for item in items:
                if isinstance(item, dict) and "content" in item:
                    remember(
                        item["content"],
                        item.get("type", "fact"),
                        "conversation",
                        int(item.get("importance", 5))
                    )
                    stored.append(item["content"])
            return stored
    except Exception:
        pass
    return []


init_db()
