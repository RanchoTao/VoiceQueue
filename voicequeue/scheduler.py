"""Turn approved drafts into timed posts, and send them when their time comes."""
from __future__ import annotations

import random
import threading
from datetime import datetime, timedelta, timezone
from typing import Callable

from . import writer, xapi
from .config import Secrets, Settings
from .store import Store


def _tz(settings: Settings) -> timezone:
    return timezone(timedelta(hours=settings.timezone_offset_hours))


def _parse(iso: str) -> datetime:
    return datetime.fromisoformat(iso)


def next_slot(store: Store, settings: Settings, now: datetime | None = None) -> datetime:
    """Earliest moment inside a posting window that respects the gap and the daily cap."""
    tz = _tz(settings)
    now = (now or datetime.now(timezone.utc)).astimezone(tz)
    taken = sorted(_parse(t).astimezone(tz) for t in store.taken_slots((now - timedelta(days=1)).isoformat()))
    gap = timedelta(minutes=settings.min_gap_minutes)
    windows = settings.windows or [["00:00", "23:59"]]
    for day in range(0, 30):
        date = (now + timedelta(days=day)).date()
        per_day = sum(1 for t in taken if t.date() == date)
        if per_day >= settings.daily_cap:
            continue
        for start, end in windows:
            sh, sm = map(int, start.split(":"))
            eh, em = map(int, end.split(":"))
            t = datetime(date.year, date.month, date.day, sh, sm, tzinfo=tz)
            stop = datetime(date.year, date.month, date.day, eh, em, tzinfo=tz)
            t = max(t, now + timedelta(minutes=2))
            while t <= stop:
                clash = next((x for x in taken if abs(x - t) < gap), None)
                if clash is None:
                    # a few minutes of jitter so posts don't land on round numbers
                    jitter = timedelta(minutes=random.randint(0, 7))
                    return min(t + jitter, stop).astimezone(timezone.utc)
                t = clash + gap
    raise RuntimeError("未来 30 天都排满了，调大每日上限或发帖时段")


def approve(store: Store, settings: Settings, pid: str) -> dict:
    post = store.get(pid)
    store.add_sample(post["text"], "approved")          # approved drafts teach the voice
    if post["kind"] in ("reply", "quote"):
        return store.update(pid, status="approved", due_at="")   # sent by hand
    slot = next_slot(store, settings)
    return store.update(pid, status="approved", due_at=slot.isoformat(timespec="seconds"))


def send_due(store: Store, settings: Settings, secrets: Secrets,
             now: datetime | None = None, poster: Callable[[str, Secrets], str] = xapi.post) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    tz = _tz(settings)
    day_start = now.astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    done = []
    for p in store.posts("approved"):
        if p["kind"] in ("reply", "quote") or not p["due_at"] or _parse(p["due_at"]) > now:
            continue
        if store.sent_since(day_start.astimezone(timezone.utc).isoformat()) >= settings.daily_cap:
            break
        stamp = now.isoformat(timespec="seconds")
        if not secrets.has_x:
            done.append(store.update(p["id"], status="sent", sent_at=stamp, remote_id="demo"))
            continue
        try:
            rid = poster(p["text"], secrets)
            done.append(store.update(p["id"], status="sent", sent_at=stamp, remote_id=rid, error=""))
        except xapi.Rejected as exc:
            done.append(store.update(p["id"], status="failed", error=str(exc)))
        except xapi.Unknown as exc:
            # Never retry blindly: a duplicate post is worse than a missing one.
            done.append(store.update(p["id"], status="unknown", sent_at=stamp, error=str(exc)))
    return done


def auto_approve(store: Store, settings: Settings, now: datetime | None = None) -> list[dict]:
    if settings.auto_approve_hours <= 0:
        return []
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=settings.auto_approve_hours)
    out = []
    for p in store.posts("review"):
        if p["kind"] in ("short", "long") and _parse(p["created_at"]) <= cutoff:
            out.append(approve(store, settings, p["id"]))
    return out


def top_up(store: Store, settings: Settings, secrets: Secrets) -> int:
    """Keep `auto_floor` drafts waiting so the author always has something to review."""
    waiting = len(store.posts("review"))
    need = settings.auto_floor - waiting
    if need <= 0:
        return 0
    last = store.kv_get("last_top_up")
    if last and datetime.now(timezone.utc) - _parse(last) < timedelta(minutes=50):
        return 0
    store.kv_set("last_top_up", datetime.now(timezone.utc).isoformat())
    kinds = ["short"] * need
    if settings.premium and need >= 3:
        kinds[-1] = "long"
    return len(writer.write(store, settings, secrets, kinds[:6])["made"])


class Worker(threading.Thread):
    """Background loop: top up drafts, auto-approve if enabled, send what is due."""

    def __init__(self, store: Store, get_settings: Callable[[], Settings], secrets: Secrets,
                 interval: float = 30) -> None:
        super().__init__(daemon=True)
        self.store, self.get_settings, self.secrets, self.interval = store, get_settings, secrets, interval
        self.stop = threading.Event()
        self.last_error = ""

    def run(self) -> None:
        while not self.stop.wait(self.interval):
            try:
                s = self.get_settings()
                auto_approve(self.store, s)
                send_due(self.store, s, self.secrets)
                top_up(self.store, s, self.secrets)
                self.last_error = ""
            except Exception as exc:  # keep the loop alive; show the error in the UI
                self.last_error = str(exc)[:300]
