"""Holy Touch scheduling and Bible provider integration.

This module deliberately contains no GTK objects. The scheduler owns a worker
thread and sends plain notification payloads to a callback supplied by the
application.
"""

from __future__ import annotations

import logging
import random
import re
import sqlite3
import sys
import threading
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from kairos_bar.core.resources import find_resource

LOGGER = logging.getLogger(__name__)
# These passages are complete units stored in the bundled Almeida (1911) text.
CONTEXTUAL_PASSAGES = (
    ("PSA", 23, 1, 6),
    ("PSA", 121, 1, 8),
    ("MAT", 6, 25, 34),
    ("JHN", 15, 9, 17),
    ("ROM", 12, 9, 21),
    ("PHP", 4, 4, 9),
    ("1PE", 5, 6, 11),
    ("JAS", 1, 2, 8),
)
TRANSLATION_NAME = "Almeida (1911)"
DATABASE_RELATIVE_PATH = Path("data") / "holy_touch" / "almeida_1911.sqlite"


class HolyTouchError(RuntimeError):
    """Base class for Holy Touch source and schedule errors."""


class BibleSourceUnavailable(HolyTouchError):
    """Raised when the bundled, verified local Bible database is unavailable."""


def valid_time(value: object) -> bool:
    if not re.fullmatch(r"\d{2}:\d{2}", str(value)):
        return False
    try:
        datetime.strptime(str(value), "%H:%M")
        return True
    except (TypeError, ValueError):
        return False


def normalized_slots(value: object, defaults: list[dict], maximum: int) -> list[dict]:
    """Return bounded, de-duplicated local-time schedule entries."""
    source = value if isinstance(value, list) else defaults
    result: list[dict] = []
    seen: set[str] = set()
    for item in source:
        if not isinstance(item, dict):
            continue
        when = str(item.get("time", ""))
        if not valid_time(when) or when in seen or len(result) >= maximum:
            continue
        result.append({"time": when, "enabled": bool(item.get("enabled", True))})
        seen.add(when)
    return result


def bible_database_path() -> Path:
    """Locate the bundled database in a source checkout or Python installation."""
    try:
        resource = find_resource(*DATABASE_RELATIVE_PATH.parts)
    except FileNotFoundError:
        return Path(sys.prefix) / "share" / "kairos-bar" / DATABASE_RELATIVE_PATH
    return resource


class LocalBibleProvider:
    """Read the bundled public-domain Almeida (1911) text without network access."""

    def __init__(self, database_path: Path | None = None) -> None:
        self.database_path = Path(database_path) if database_path else bible_database_path()
        self._lock = threading.RLock()
        self._ready: bool | None = None

    def _connect(self) -> sqlite3.Connection:
        if not self.database_path.is_file():
            raise BibleSourceUnavailable(
                f"Base de dados Almeida (1911) não encontrada: {self.database_path}"
            )
        connection = sqlite3.connect(
            self.database_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        return connection

    @property
    def ready(self) -> bool:
        with self._lock:
            if self._ready is None:
                try:
                    with closing(self._connect()) as connection:
                        metadata = dict(connection.execute(
                            "SELECT key, value FROM metadata WHERE key IN "
                            "('translation', 'count_books', 'count_chapters', 'count_verses')"
                        ).fetchall())
                    self._ready = (
                        metadata.get("translation") == TRANSLATION_NAME
                        and metadata.get("count_books") == "66"
                        and metadata.get("count_chapters") == "1189"
                        and metadata.get("count_verses") == "31104"
                    )
                except (OSError, sqlite3.Error, BibleSourceUnavailable):
                    self._ready = False
            return self._ready

    def _query_passage(self, book: str, chapter: int, first: int, last: int) -> tuple[str, list[sqlite3.Row]]:
        with closing(self._connect()) as connection:
            book_row = connection.execute(
                "SELECT book_id, name FROM books WHERE usfm = ?", (book,)
            ).fetchone()
            if book_row is None:
                raise HolyTouchError(f"Livro bíblico não encontrado: {book}")
            verses = connection.execute(
                "SELECT verse, text FROM verses WHERE book_id = ? AND chapter = ? "
                "AND verse BETWEEN ? AND ? ORDER BY verse",
                (book_row["book_id"], chapter, first, last),
            ).fetchall()
        if (
            len(verses) != last - first + 1
            or not verses
            or verses[0]["verse"] != first
            or verses[-1]["verse"] != last
        ):
            raise HolyTouchError(f"Passagem não encontrada: {book} {chapter}:{first}-{last}")
        return book_row["name"], verses

    def fetch_random_passage(self) -> dict:
        if not self.ready:
            raise BibleSourceUnavailable("A base de dados local Almeida (1911) não está íntegra ou disponível.")
        book, chapter, first, last = random.choice(CONTEXTUAL_PASSAGES)
        book_name, verses = self._query_passage(book, chapter, first, last)
        reference = f"{book_name} {chapter}:{first}–{last}"
        text = " ".join(f"{row['verse']} {row['text']}" for row in verses)
        now = datetime.now().astimezone()
        return {
            "id": f"alm1911:{book}.{chapter}.{first}-{last}:{now.date()}",
            "translation": TRANSLATION_NAME,
            "translation_name": TRANSLATION_NAME,
            "reference": reference,
            "text": text,
            "source": "Project Gutenberg eBook #62383 · edição Lisboa 1911",
            "source_url": "https://www.gutenberg.org/ebooks/62383",
            "book_id": book,
            "chapter": chapter,
            "created_at": now.isoformat(timespec="seconds"),
        }

    def fetch_chapter(self, book: str, chapter: int) -> dict:
        """Return a complete locally stored chapter for the context reader."""
        with closing(self._connect()) as connection:
            book_row = connection.execute(
                "SELECT book_id, usfm, name FROM books WHERE usfm = ? OR book_id = ?",
                (book, book),
            ).fetchone()
            if book_row is None:
                raise HolyTouchError(f"Livro bíblico não encontrado: {book}")
            verses = connection.execute(
                "SELECT verse, text FROM verses WHERE book_id = ? AND chapter = ? ORDER BY verse",
                (book_row["book_id"], int(chapter)),
            ).fetchall()
        if not verses:
            raise HolyTouchError(f"Capítulo não encontrado: {book_row['name']} {chapter}")
        return {
            "book_id": book_row["usfm"],
            "book_name": book_row["name"],
            "chapter": int(chapter),
            "verses": [(row["verse"], row["text"]) for row in verses],
            "translation": TRANSLATION_NAME,
        }

    def list_books(self) -> list[dict]:
        """Return all locally stored Bible books in canonical order with chapter counts."""
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT b.book_id, b.usfm, b.name, b.book_order, MAX(v.chapter) AS chapters "
                "FROM books b JOIN verses v ON v.book_id = b.book_id "
                "GROUP BY b.book_id ORDER BY b.book_order"
            ).fetchall()
        return [
            {
                "book_id": row["book_id"],
                "usfm": row["usfm"],
                "name": row["name"],
                "book_order": int(row["book_order"]),
                "chapters": int(row["chapters"]),
            }
            for row in rows
        ]


class HolyTouchScheduler:
    """Local-time reminder scheduler, independent from popover visibility."""

    def __init__(
        self,
        settings,
        notify: Callable[[dict], None],
        *,
        provider: LocalBibleProvider | None = None,
        interval: float = 15.0,
    ) -> None:
        self.settings = settings
        self.notify = notify
        self.provider = provider or LocalBibleProvider()
        self.interval = max(1.0, float(interval))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_source_error = ""

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="kairos-holy-touch", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=max(0.0, timeout))

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.dispatch_due()
            except Exception:
                LOGGER.exception("Holy Touch scheduler tick failed")
            self._stop.wait(self.interval)

    def _fired(self) -> set[str]:
        values = self.settings.get("holy_touch_fired", [])
        return set(values if isinstance(values, list) else [])

    def _mark_fired(self, key: str) -> None:
        values = list(self._fired())
        values.append(key)
        # Keep a bounded ledger; keys include the local calendar date.
        self.settings.set("holy_touch_fired", values[-180:])

    def _store_pending_evening_verse(self, event: dict) -> None:
        """Persist the 18:00 payload before its callback is handed to GTK."""
        key = str(event.get("key", ""))
        if not key:
            return
        values = self.settings.get("holy_touch_pending_verse_notifications", [])
        pending = [
            item for item in values if isinstance(item, dict)
        ] if isinstance(values, list) else []
        if not any(str(item.get("key", "")) == key for item in pending):
            pending.append(event)
        self.settings.set("holy_touch_pending_verse_notifications", pending[-31:])

    def dispatch_due(self, now: datetime | None = None) -> list[dict]:
        """Process due notifications once. ``now`` is injectable for tests."""
        now = (now or datetime.now().astimezone()).astimezone()
        if not self.settings.get("holy_touch_enabled", False):
            return []
        fired = self._fired()
        events: list[dict] = []
        date_key = now.date().isoformat()
        grace = timedelta(minutes=20)

        if self.settings.get("holy_touch_verses_enabled", True):
            slots = normalized_slots(
                self.settings.get("holy_touch_verse_slots", []),
                [{"time": value, "enabled": True} for value in ("06:00", "12:00", "18:00", "00:00")],
                8,
            )
            for slot in slots:
                if not slot["enabled"]:
                    continue
                due = datetime.combine(now.date(), datetime.strptime(slot["time"], "%H:%M").time(), tzinfo=now.tzinfo)
                key = f"verse:{date_key}:{slot['time']}"
                # The 18:00 verse is recoverable for the rest of its local day.
                # The application defers it while the session is locked and
                # delivers it after unlock; the fired ledger keeps it once/day.
                evening_catch_up = slot["time"] == "18:00" and due <= now
                within_window = due <= now <= due + grace
                if key in fired or not (within_window or evening_catch_up):
                    continue
                if not self.provider.ready:
                    continue
                try:
                    verse = self.provider.fetch_random_passage()
                except HolyTouchError as error:
                    if str(error) != self._last_source_error:
                        LOGGER.warning("Holy Touch Daily Verses unavailable: %s", error)
                        self._last_source_error = str(error)
                    continue
                history = self.settings.get("holy_touch_verse_history", [])
                history = list(history) if isinstance(history, list) else []
                history.append(verse)
                self.settings.set("holy_touch_verse_history", history[-200:])
                event = {"kind": "verse", "key": key, "verse": verse}
                if evening_catch_up:
                    # Store first so an app shutdown between scheduler dispatch
                    # and GLib.idle_add cannot lose today's 18:00 reminder.
                    self._store_pending_evening_verse(event)
                self._mark_fired(key)
                fired.add(key)
                events.append(event)

        if self.settings.get("holy_touch_daily_walk_enabled", True):
            slots = normalized_slots(
                self.settings.get("holy_touch_walk_slots", []),
                [{"time": value, "enabled": True} for value in ("09:00", "15:00", "21:00")],
                3,
            )
            for slot in slots:
                if not slot["enabled"]:
                    continue
                due = datetime.combine(now.date(), datetime.strptime(slot["time"], "%H:%M").time(), tzinfo=now.tzinfo)
                key = f"walk:{date_key}:{slot['time']}"
                if key in fired or not (due <= now <= due + grace):
                    continue
                self._mark_fired(key)
                fired.add(key)
                events.append({"kind": "walk", "key": key})

        snoozes = self.settings.get("holy_touch_snoozes", [])
        if isinstance(snoozes, list):
            remaining = []
            for snooze in snoozes:
                if not isinstance(snooze, dict):
                    continue
                try:
                    due_at = datetime.fromisoformat(str(snooze.get("due_at", ""))).astimezone()
                except (ValueError, TypeError):
                    continue
                if due_at <= now:
                    events.append({
                        "kind": str(snooze.get("kind", "walk")),
                        "key": str(snooze.get("key", "")),
                        "snoozed": True,
                        "snooze_due_at": due_at.isoformat(timespec="seconds"),
                    })
                else:
                    remaining.append(snooze)
            if len(remaining) != len(snoozes):
                self.settings.set("holy_touch_snoozes", remaining)

        for event in events:
            self.notify(event)
        return events


def record_walk_action(settings, key: str, action: str, now: datetime | None = None) -> None:
    """Persist Concluir/Ainda não separately from reading and meditation."""
    if action not in {"complete", "not_yet"}:
        raise ValueError("Ação de lembrete inválida")
    day = (now or datetime.now().astimezone()).astimezone().date().isoformat()
    activity = settings.get("holy_touch_activity", {})
    activity = dict(activity) if isinstance(activity, dict) else {}
    stored_entry = activity.get(day, {})
    entry = dict(stored_entry) if isinstance(stored_entry, dict) else {}
    stored_responses = entry.get("reminders", {})
    responses = dict(stored_responses) if isinstance(stored_responses, dict) else {}
    responses[key] = action
    entry["reminders"] = responses
    entry.setdefault("reading", False)
    entry.setdefault("meditation", False)
    activity[day] = entry
    settings.set("holy_touch_activity", activity)


def set_daily_activity(settings, activity_name: str, completed: bool, day: str | None = None) -> None:
    if activity_name not in {"reading", "meditation"}:
        raise ValueError("Atividade desconhecida")
    date_key = day or datetime.now().astimezone().date().isoformat()
    activity = settings.get("holy_touch_activity", {})
    activity = dict(activity) if isinstance(activity, dict) else {}
    stored_entry = activity.get(date_key, {})
    entry = dict(stored_entry) if isinstance(stored_entry, dict) else {}
    entry.setdefault("reminders", {})
    entry[activity_name] = bool(completed)
    activity[date_key] = entry
    settings.set("holy_touch_activity", activity)


def snooze_walk(settings, key: str, minutes: int = 10, now: datetime | None = None) -> None:
    if not key.startswith("walk:"):
        raise ValueError("Só os lembretes Daily Walk podem ser adiados")
    now = (now or datetime.now().astimezone()).astimezone()
    snoozes = settings.get("holy_touch_snoozes", [])
    snoozes = list(snoozes) if isinstance(snoozes, list) else []
    # Repeated clicks update the same pending snooze instead of duplicating it.
    snoozes = [entry for entry in snoozes if not isinstance(entry, dict) or entry.get("key") != key]
    snoozes.append({
        "kind": "walk",
        "key": key,
        "due_at": (now + timedelta(minutes=max(1, minutes))).isoformat(timespec="seconds"),
    })
    settings.set("holy_touch_snoozes", snoozes)


def toggle_favorite(settings, verse: dict) -> bool:
    favorites = settings.get("holy_touch_verse_favorites", [])
    favorites = list(favorites) if isinstance(favorites, list) else []
    verse_id = verse.get("id")
    existing = next((item for item in favorites if isinstance(item, dict) and item.get("id") == verse_id), None)
    if existing:
        favorites = [item for item in favorites if not isinstance(item, dict) or item.get("id") != verse_id]
        settings.set("holy_touch_verse_favorites", favorites)
        return False
    favorites.append(dict(verse))
    settings.set("holy_touch_verse_favorites", favorites[-200:])
    return True
