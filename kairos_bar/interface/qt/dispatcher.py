"""Queued Qt adapter for Kai's interface-independent worker runtime."""

from __future__ import annotations

import itertools
import threading
from typing import Callable

from PySide6.QtCore import QObject, Qt, Signal, Slot


class QtOwnerThreadDispatcher(QObject):
    """Marshal worker callbacks to the QObject's Qt thread via queued signals."""

    dispatch_requested = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._owner_thread_id = threading.get_ident()
        self._lock = threading.Lock()
        self._next_handle = itertools.count(1)
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._closed = False
        self.dispatch_requested.connect(
            self._dispatch_on_owner_thread,
            Qt.ConnectionType.QueuedConnection,
        )

    def post(self, callback: Callable[[], None]) -> object:
        """Queue a callback, never invoking it inline on the worker thread."""
        with self._lock:
            handle = next(self._next_handle)
            if not self._closed:
                self._callbacks[handle] = callback
        self.dispatch_requested.emit(handle)
        return handle

    def cancel(self, handle: object) -> None:
        with self._lock:
            self._callbacks.pop(int(handle), None)

    def close(self) -> None:
        """Drop pending callbacks; already queued Qt signals then become no-ops."""
        with self._lock:
            self._closed = True
            self._callbacks.clear()

    @Slot(object)
    def _dispatch_on_owner_thread(self, raw_handle: object) -> None:
        handle = int(raw_handle)
        with self._lock:
            callback = None if self._closed else self._callbacks.pop(handle, None)
        if callback is not None:
            callback()

    @property
    def pending_count(self) -> int:
        with self._lock:
            return len(self._callbacks)

    @property
    def owner_thread_id(self) -> int:
        return self._owner_thread_id
