"""
JARVIS Notes Access — Windows version uses SQLite notes only (no Apple Notes).
"""
import memory as mem


def get_recent_notes(count: int = 10) -> list[dict]:
    db = mem._db()
    rows = db.execute(
        "SELECT id, title, topic, created_at FROM notes ORDER BY updated_at DESC LIMIT ?",
        (count,)
    ).fetchall()
    return [dict(r) for r in rows]


def read_note(title_match: str) -> dict:
    db = mem._db()
    pattern = f"%{title_match}%"
    row = db.execute(
        "SELECT * FROM notes WHERE title LIKE ? OR content LIKE ? ORDER BY updated_at DESC LIMIT 1",
        (pattern, pattern)
    ).fetchone()
    if row:
        r = dict(row)
        r["body"] = r["content"][:3000]
        return r
    return {}


def search_notes_local(query: str, count: int = 5) -> list[dict]:
    return mem.search_notes(query, limit=count)


def create_local_note(title: str, body: str, topic: str = "") -> bool:
    try:
        mem.create_note(body, title=title, topic=topic)
        return True
    except Exception:
        return False


def get_note_folders() -> list[str]:
    db = mem._db()
    rows = db.execute(
        "SELECT DISTINCT topic FROM notes WHERE topic != '' ORDER BY topic"
    ).fetchall()
    return [r["topic"] for r in rows]


# Aliases for server.py compatibility
def search_notes_apple(query: str, count: int = 5) -> list[dict]:
    return search_notes_local(query, count)


def create_apple_note(title: str, body: str, folder: str = "Notes") -> bool:
    return create_local_note(title, body, topic=folder)
