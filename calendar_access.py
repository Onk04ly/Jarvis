"""
JARVIS Calendar Access — Windows version using Outlook COM (win32com).
Falls back gracefully if Outlook is not installed or COM times out.
"""
import os
import time
import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from datetime import datetime, date, timedelta

try:
    import win32com.client
    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False

_cache: list[dict] = []
_cache_time: float = 0.0
_lock = threading.Lock()
_outlook_available: bool | None = None  # None=untested, True=ok, False=failed
_retry_after: float = 0.0
_COM_TIMEOUT = 4  # seconds before giving up on Outlook

CALENDAR_ACCOUNTS = [
    a.strip() for a in os.getenv("CALENDAR_ACCOUNTS", "").split(",") if a.strip()
]


def _get_outlook_events_today() -> list[dict]:
    """Fetch today's Outlook calendar events with a hard timeout."""
    global _outlook_available, _retry_after

    if not HAS_WIN32:
        return []
    if _outlook_available is False and time.time() < _retry_after:
        return []

    def _fetch():
        outlook = win32com.client.Dispatch("Outlook.Application")
        namespace = outlook.GetNamespace("MAPI")
        calendar = namespace.GetDefaultFolder(9)
        items = calendar.Items
        items.IncludeRecurrences = True
        items.Sort("[Start]")
        today = date.today()
        start_str = today.strftime("%m/%d/%Y 12:00 AM")
        end_str = (today + timedelta(days=1)).strftime("%m/%d/%Y 12:00 AM")
        items = items.Restrict(
            f"[Start] >= '{start_str}' AND [Start] < '{end_str}'"
        )
        events = []
        for item in items:
            try:
                start_dt = item.Start
                if hasattr(start_dt, "year"):
                    py_start = datetime(
                        start_dt.year, start_dt.month, start_dt.day,
                        start_dt.hour, start_dt.minute, start_dt.second
                    )
                else:
                    py_start = datetime.now()
                events.append({
                    "calendar": "Outlook",
                    "title": str(item.Subject or ""),
                    "start": py_start.strftime("%H:%M"),
                    "start_dt": py_start,
                    "all_day": bool(getattr(item, "AllDayEvent", False)),
                })
            except Exception:
                continue
        events.sort(key=lambda e: (not e["all_day"], e["start_dt"]))
        return events

    try:
        with ThreadPoolExecutor(max_workers=1) as ex:
            future = ex.submit(_fetch)
            result = future.result(timeout=_COM_TIMEOUT)
        _outlook_available = True
        return result
    except (FuturesTimeout, Exception):
        _outlook_available = False
        _retry_after = time.time() + 300  # don't retry for 5 minutes
        return []


def refresh_cache() -> None:
    global _cache, _cache_time
    events = _get_outlook_events_today()
    with _lock:
        _cache = events
        _cache_time = time.time()


def get_todays_events() -> list[dict]:
    """Return cached events immediately — never blocks the caller."""
    with _lock:
        return list(_cache)


def get_upcoming_events(hours: int = 4) -> list[dict]:
    events = get_todays_events()
    now = datetime.now()
    cutoff = now + timedelta(hours=hours)
    return [
        e for e in events
        if not e["all_day"] and now <= e["start_dt"] <= cutoff
    ]


def format_events_for_context(events: list[dict]) -> str:
    if not events:
        return ""
    lines = []
    for e in events:
        if e["all_day"]:
            lines.append(f"  [All Day] {e['title']}")
        else:
            lines.append(f"  {e['start']} — {e['title']}")
    return "TODAY'S CALENDAR:\n" + "\n".join(lines)


def format_schedule_summary(events: list[dict]) -> str:
    if not events:
        return "Your schedule is clear today, sir."
    count = len(events)
    return f"You have {count} event{'s' if count != 1 else ''} today, sir."
