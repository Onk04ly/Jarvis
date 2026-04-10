"""
JARVIS Mail Access — Windows version using Outlook COM (win32com).
Falls back gracefully if Outlook is not installed or COM times out.
"""
import time
import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from datetime import datetime

try:
    import win32com.client
    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False

_lock = threading.Lock()
_outlook_available: bool | None = None
_retry_after: float = 0.0
_COM_TIMEOUT = 4


def _get_outlook_namespace():
    global _outlook_available, _retry_after
    if not HAS_WIN32:
        return None
    if _outlook_available is False and time.time() < _retry_after:
        return None

    def _connect():
        outlook = win32com.client.Dispatch("Outlook.Application")
        return outlook.GetNamespace("MAPI")

    try:
        with ThreadPoolExecutor(max_workers=1) as ex:
            future = ex.submit(_connect)
            ns = future.result(timeout=_COM_TIMEOUT)
        _outlook_available = True
        return ns
    except (FuturesTimeout, Exception):
        _outlook_available = False
        _retry_after = time.time() + 300
        return None


def _short_sender(sender: str) -> str:
    if "<" in sender:
        name = sender.split("<")[0].strip().strip('"')
        return name if name else sender.split("<")[1].rstrip(">")
    return sender.split("@")[0] if "@" in sender else sender


def get_unread_count() -> dict:
    ns = _get_outlook_namespace()
    if not ns:
        return {"total": 0, "accounts": {}}
    try:
        inbox = ns.GetDefaultFolder(6)
        unread = inbox.UnReadItemCount
        return {"total": unread, "accounts": {"Inbox": unread}}
    except Exception:
        return {"total": 0, "accounts": {}}


def get_recent_messages(count: int = 10) -> list[dict]:
    ns = _get_outlook_namespace()
    if not ns:
        return []
    try:
        inbox = ns.GetDefaultFolder(6)
        items = inbox.Items
        items.Sort("[ReceivedTime]", True)
        messages = []
        i = 0
        for item in items:
            if i >= count:
                break
            try:
                body = str(getattr(item, "Body", "") or "")[:150]
                received = getattr(item, "ReceivedTime", None)
                date_str = ""
                if received and hasattr(received, "year"):
                    date_str = datetime(
                        received.year, received.month, received.day,
                        received.hour, received.minute
                    ).strftime("%Y-%m-%d %H:%M")
                messages.append({
                    "sender": _short_sender(str(getattr(item, "SenderName", "") or "")),
                    "subject": str(getattr(item, "Subject", "") or ""),
                    "date": date_str,
                    "read": not bool(getattr(item, "UnRead", False)),
                    "preview": body,
                })
                i += 1
            except Exception:
                continue
        return messages
    except Exception:
        return []


def get_unread_messages(count: int = 10) -> list[dict]:
    return [m for m in get_recent_messages(count * 2) if not m["read"]][:count]


def search_mail(query: str, count: int = 10) -> list[dict]:
    ns = _get_outlook_namespace()
    if not ns:
        return []
    try:
        inbox = ns.GetDefaultFolder(6)
        items = inbox.Items
        q = query.replace("'", "\\'")
        filtered = items.Restrict(
            f"@SQL=\"urn:schemas:httpmail:subject\" LIKE '%{q}%' OR "
            f"\"urn:schemas:httpmail:fromname\" LIKE '%{q}%'"
        )
        messages = []
        for item in filtered:
            if len(messages) >= count:
                break
            try:
                messages.append({
                    "sender": _short_sender(str(getattr(item, "SenderName", "") or "")),
                    "subject": str(getattr(item, "Subject", "") or ""),
                    "date": "",
                    "read": not bool(getattr(item, "UnRead", False)),
                    "preview": str(getattr(item, "Body", "") or "")[:150],
                })
            except Exception:
                continue
        return messages
    except Exception:
        return []


def read_message(subject_match: str) -> dict:
    ns = _get_outlook_namespace()
    if not ns:
        return {}
    try:
        inbox = ns.GetDefaultFolder(6)
        items = inbox.Items
        q = subject_match.replace("'", "\\'")
        filtered = items.Restrict(
            f"@SQL=\"urn:schemas:httpmail:subject\" LIKE '%{q}%'"
        )
        for item in filtered:
            try:
                return {
                    "sender": _short_sender(str(getattr(item, "SenderName", "") or "")),
                    "subject": str(getattr(item, "Subject", "") or ""),
                    "date": "",
                    "content": str(getattr(item, "Body", "") or "")[:3000],
                }
            except Exception:
                continue
    except Exception:
        pass
    return {}


def format_unread_summary(unread: dict) -> str:
    total = unread.get("total", 0)
    if not total:
        return "Inbox is clear, sir."
    accounts = unread.get("accounts", {})
    if accounts:
        parts = [f"{name} {cnt}" for name, cnt in accounts.items()]
        return f"You have {total} unread message{'s' if total != 1 else ''}: {', '.join(parts)}, sir."
    return f"You have {total} unread message{'s' if total != 1 else ''}, sir."


def format_messages_for_voice(messages: list[dict]) -> str:
    if not messages:
        return "No messages, sir."
    if len(messages) == 1:
        m = messages[0]
        return f"One message from {m['sender']}: {m['subject']}."
    lines = [f"{m['sender']}: {m['subject']}" for m in messages[:3]]
    return f"{len(messages)} messages. " + " | ".join(lines) + "."
