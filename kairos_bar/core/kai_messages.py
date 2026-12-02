"""Priority queue for short, user-facing messages shown by Kai.

This module is independent from GTK. Queue mutations are expected to happen on
the application thread; worker callbacks must be marshalled with GLib.idle_add.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import Enum
import time
from typing import Callable


class KaiMessageCategory(str, Enum):
    REMINDER = "REMINDER"
    BIBLE_VERSE = "BIBLE_VERSE"
    QUESTION = "QUESTION"
    INFORMATION = "INFORMATION"
    UTILITY = "UTILITY"


UTILITY_ERROR_PRIORITY = 100
UTILITY_PROCESSING_PRIORITY = 90
UTILITY_COMPLETION_PRIORITY = 80
INTERACTIVE_QUESTION_PRIORITY = 70
REMINDER_PRIORITY = 50
BIBLE_VERSE_PRIORITY = 40
INFORMATION_PRIORITY = 20

DEFAULT_PRIORITIES = {
    KaiMessageCategory.UTILITY: UTILITY_ERROR_PRIORITY,
    KaiMessageCategory.QUESTION: INTERACTIVE_QUESTION_PRIORITY,
    KaiMessageCategory.REMINDER: REMINDER_PRIORITY,
    KaiMessageCategory.BIBLE_VERSE: BIBLE_VERSE_PRIORITY,
    KaiMessageCategory.INFORMATION: INFORMATION_PRIORITY,
}

DEFAULT_DURATIONS_MS = {
    KaiMessageCategory.REMINDER: 18_000,
    KaiMessageCategory.BIBLE_VERSE: 22_000,
    KaiMessageCategory.INFORMATION: 8_000,
    KaiMessageCategory.UTILITY: 8_000,
}


@dataclass(frozen=True, slots=True)
class KaiMessageAction:
    """A small action button described without importing GTK or Gio."""

    name: str
    label: str
    target: str = ""
    value: str = ""


@dataclass(frozen=True, slots=True)
class KaiMessage:
    """Immutable message payload shared by schedulers and the GTK adapter."""

    id: str
    category: KaiMessageCategory
    title: str
    body: str
    priority: int | None = None
    duration_ms: int | None = None
    interactive: bool = False
    actions: tuple[KaiMessageAction, ...] = ()
    source: str = "application"
    expires_after: float = 3_600.0
    created_at: float = field(default_factory=time.monotonic)
    expression: str | None = None
    expression_priority: int | None = None
    condition: str = ""
    cooldown_key: str = ""
    cooldown_seconds: float = 0.0

    @property
    def effective_priority(self) -> int:
        return self.priority if self.priority is not None else DEFAULT_PRIORITIES[self.category]

    @property
    def effective_duration_ms(self) -> int | None:
        if self.interactive:
            return None
        if self.duration_ms is not None:
            return max(1, int(self.duration_ms))
        return DEFAULT_DURATIONS_MS.get(self.category, 8_000)

    def is_expired(self, now: float) -> bool:
        return self.expires_after > 0 and now - self.created_at >= self.expires_after


class KaiMessageQueue:
    """Serialize messages, deduplicate IDs and preserve interactive prompts."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        remembered_ids: int = 512,
    ) -> None:
        self._clock = clock
        self._remembered_ids = max(1, int(remembered_ids))
        self._seen: deque[str] = deque(maxlen=self._remembered_ids)
        self._seen_set: set[str] = set()
        self._pending: list[tuple[int, int, KaiMessage]] = []
        self._sequence = 0
        self._current: KaiMessage | None = None
        self._available = True

    @property
    def current(self) -> KaiMessage | None:
        self._discard_expired()
        if self._current is None:
            self._advance()
        return self._current

    @property
    def available(self) -> bool:
        return self._available

    @property
    def pending_count(self) -> int:
        self._discard_expired()
        return len(self._pending)

    def enqueue(self, message: KaiMessage) -> bool:
        """Add a message once; a more urgent message may replace a lower one."""
        if not isinstance(message, KaiMessage) or not message.id.strip():
            raise ValueError("A Kai message needs a non-empty ID")
        self._discard_expired()
        if self._current is not None and self._current.is_expired(self._clock()):
            self._current = None
        if self._current is None:
            self._advance()
        if message.id in self._seen_set:
            return False
        self._remember(message.id)

        if self._current is None:
            self._current = message
            return True

        if self._can_preempt(message, self._current):
            self._push_pending(self._current)
            self._current = message
        else:
            self._push_pending(message)
        return True

    def dismiss_current(self, message_id: str | None = None) -> KaiMessage | None:
        """Dismiss the active message and advance to the highest pending item."""
        current = self._current
        if current is None or (message_id is not None and current.id != message_id):
            return None
        self._current = None
        self._advance()
        return current

    def dismiss_sources(self, sources: set[str] | frozenset[str]) -> int:
        """Remove stale contextual messages after their triggering condition ends."""
        removed = 0
        if self._current is not None and self._current.source in sources:
            self._current = None
            removed += 1
        retained = []
        for item in self._pending:
            if item[2].source in sources:
                removed += 1
            else:
                retained.append(item)
        self._pending = retained
        self._advance()
        return removed

    def set_available(self, available: bool) -> None:
        """Suspend display during file operations without dropping messages."""
        self._available = bool(available)
        self._discard_expired()
        if self._current is not None and self._current.is_expired(self._clock()):
            self._current = None
        if self._available and self._current is None:
            self._advance()

    def _can_preempt(self, incoming: KaiMessage, active: KaiMessage) -> bool:
        if incoming.effective_priority <= active.effective_priority:
            return False
        # A high-priority utility message can be shown first, but an active
        # question is retained in the pending queue until explicitly answered.
        return not active.interactive or incoming.category is KaiMessageCategory.UTILITY

    def _remember(self, message_id: str) -> None:
        if len(self._seen) == self._remembered_ids:
            oldest = self._seen[0]
            self._seen_set.discard(oldest)
        self._seen.append(message_id)
        self._seen_set.add(message_id)

    def _push_pending(self, message: KaiMessage) -> None:
        if message.is_expired(self._clock()):
            return
        self._sequence += 1
        self._pending.append((-message.effective_priority, self._sequence, message))
        self._pending.sort(key=lambda item: (item[0], item[1]))

    def _discard_expired(self) -> None:
        now = self._clock()
        if self._current is not None and self._current.is_expired(now):
            self._current = None
        self._pending = [
            item for item in self._pending if not item[2].is_expired(now)
        ]

    def _advance(self) -> None:
        self._discard_expired()
        if self._pending:
            _priority, _sequence, self._current = self._pending.pop(0)
