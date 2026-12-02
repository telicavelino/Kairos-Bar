"""Native session lock state monitor using desktop ScreenSaver D-Bus APIs.

The monitor observes only lock state. It does not infer locking from inactivity,
display power, or global input events. D-Bus callbacks run on the GLib context
that owns the connection, which is the GTK main context in the application.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Callable

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib


LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Endpoint:
    service: str
    path: str
    interface: str


_ENDPOINTS = (
    _Endpoint(
        "org.gnome.ScreenSaver",
        "/org/gnome/ScreenSaver",
        "org.gnome.ScreenSaver",
    ),
    _Endpoint(
        "org.freedesktop.ScreenSaver",
        "/org/freedesktop/ScreenSaver",
        "org.freedesktop.ScreenSaver",
    ),
)


class SessionLockMonitor:
    """Watch native lock/unlock signals and read initial lock state once."""

    def __init__(
        self,
        on_change: Callable[[bool | None], None],
        *,
        connection=None,
        endpoints: tuple[_Endpoint, ...] = _ENDPOINTS,
        call_timeout_ms: int = 1_000,
    ) -> None:
        self._on_change = on_change
        self._connection = connection
        self._connection_injected = connection is not None
        self._endpoints = endpoints
        self._call_timeout_ms = max(100, int(call_timeout_ms))
        self._subscriptions: list[int] = []
        self._locked: bool | None = None
        self._ready = False
        self._started = False
        self._has_published = False
        self._signal_version = 0
        self._generation = 0
        self._retry_source_id = 0
        self._connection_warning_logged = False
        self._service_warning_logged = False
        self._active_endpoint: _Endpoint | None = None

    @property
    def locked(self) -> bool | None:
        return self._locked

    @property
    def ready(self) -> bool:
        return self._ready

    @property
    def active_endpoint(self) -> str | None:
        return self._active_endpoint.service if self._active_endpoint else None

    @property
    def connection(self):
        """Session bus connection shared with other nonblocking app services."""
        return self._connection

    def start(self) -> bool:
        if self._started:
            return self._connection is not None
        self._started = True
        self._generation += 1
        return self._connect_and_subscribe()

    def _connect_and_subscribe(self) -> bool:
        try:
            if self._connection is None:
                self._connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            for endpoint in self._endpoints:
                subscription = self._connection.signal_subscribe(
                    endpoint.service,
                    endpoint.interface,
                    "ActiveChanged",
                    endpoint.path,
                    None,
                    Gio.DBusSignalFlags.NONE,
                    self._on_active_changed,
                    endpoint,
                )
                self._subscriptions.append(subscription)
        except (GLib.Error, RuntimeError, OSError) as error:
            if not self._connection_warning_logged:
                LOGGER.warning("Could not monitor the desktop session lock state: %s", error)
                self._connection_warning_logged = True
            self._unsubscribe_signals()
            self._connection = None
            self._ready = True
            self._publish(None)
            self._schedule_retry()
            return False

        self._connection_warning_logged = False
        self._query_endpoint(0, self._signal_version, self._generation)
        return True

    def _schedule_retry(self) -> None:
        if self._connection_injected or self._retry_source_id or not self._started:
            return
        self._retry_source_id = GLib.timeout_add_seconds(15, self._retry_connection)

    def _retry_connection(self) -> bool:
        self._retry_source_id = 0
        if not self._started:
            return GLib.SOURCE_REMOVE
        if self._connection is not None and not self._connection.is_closed():
            # The session bus may be ready before the desktop lock service.
            # Re-query without adding duplicate signal subscriptions.
            self._generation += 1
            self._query_endpoint(0, self._signal_version, self._generation)
            return GLib.SOURCE_REMOVE
        self._unsubscribe_signals()
        self._connection = None
        self._generation += 1
        if self._connect_and_subscribe():
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_REMOVE

    def _query_endpoint(
        self, index: int, version_at_start: int, generation: int
    ) -> None:
        if generation != self._generation or not self._started:
            return
        if index >= len(self._endpoints):
            self._ready = True
            if not self._has_published or self._locked is not None:
                if not self._service_warning_logged:
                    LOGGER.warning(
                        "No supported ScreenSaver D-Bus lock-state service is available"
                    )
                    self._service_warning_logged = True
                self._publish(None)
            self._schedule_retry()
            return
        endpoint = self._endpoints[index]
        try:
            self._connection.call(
                endpoint.service,
                endpoint.path,
                endpoint.interface,
                "GetActive",
                None,
                GLib.VariantType.new("(b)"),
                Gio.DBusCallFlags.NONE,
                self._call_timeout_ms,
                None,
                self._on_get_active,
                (index, version_at_start, generation),
            )
        except (GLib.Error, RuntimeError) as error:
            LOGGER.debug("ScreenSaver lock-state query failed for %s: %s", endpoint.service, error)
            self._query_endpoint(index + 1, version_at_start, generation)

    def _on_get_active(self, connection, result, user_data) -> None:
        index, version_at_start, generation = user_data
        if generation != self._generation or not self._started:
            return
        endpoint = self._endpoints[index]
        try:
            response = connection.call_finish(result)
            values = response.unpack()
            if not values or not isinstance(values[0], bool):
                raise ValueError("GetActive did not return a boolean state")
        except (GLib.Error, ValueError, TypeError, AttributeError) as error:
            LOGGER.debug("ScreenSaver lock-state query failed for %s: %s", endpoint.service, error)
            self._query_endpoint(index + 1, version_at_start, generation)
            return

        self._active_endpoint = endpoint
        self._ready = True
        self._service_warning_logged = False
        # A lock/unlock signal received during the asynchronous query is newer
        # than its initial-state snapshot and must not be overwritten.
        if self._signal_version == version_at_start:
            self._publish(bool(values[0]))

    def _on_active_changed(
        self, _connection, _sender, _path, _interface, _signal, parameters, _endpoint
    ) -> None:
        if not self._started:
            return
        try:
            values = parameters.unpack()
            if not values:
                return
            locked = values[0]
            if not isinstance(locked, bool):
                return
        except (AttributeError, TypeError, ValueError):
            LOGGER.warning("Ignoring malformed ScreenSaver ActiveChanged signal")
            return
        self._signal_version += 1
        self._ready = True
        self._publish(locked)

    def _publish(self, locked: bool | None) -> None:
        changed = not self._has_published or self._locked != locked
        self._locked = locked
        self._has_published = True
        if changed:
            self._on_change(locked)

    def _unsubscribe_signals(self) -> None:
        connection = self._connection
        if connection is None:
            self._subscriptions.clear()
            return
        for subscription in self._subscriptions:
            try:
                connection.signal_unsubscribe(subscription)
            except (GLib.Error, RuntimeError):
                LOGGER.debug("Could not unsubscribe a ScreenSaver signal", exc_info=True)
        self._subscriptions.clear()

    def stop(self) -> None:
        self._generation += 1
        if self._retry_source_id:
            try:
                GLib.source_remove(self._retry_source_id)
            except GLib.Error:
                LOGGER.debug("Session lock retry source was already removed")
            self._retry_source_id = 0
        self._unsubscribe_signals()
        self._connection = None
        self._started = False
