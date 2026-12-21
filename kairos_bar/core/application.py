"""GTK application lifecycle and shared styling."""

import logging
import os
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gio, Gdk, GLib, Gtk

from kairos_bar.core.settings import Settings
from kairos_bar.core.browser_content import BrowserContentMonitor
from kairos_bar.core.kai_personality import KaiPersonality
from kairos_bar.core.resources import find_resource, icon_theme_path
from kairos_bar.interface.bar.window import KairosBarWindow

LOGGER = logging.getLogger(__name__)


class KairosApplication(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(application_id="app.kairos.bar.synapse")
        self.settings = Settings()
        self.kai_personality = KaiPersonality(self.settings)
        self._window = None
        self._holy_touch_scheduler = None
        self._session_lock_monitor = None
        self.platform_capabilities = None
        self._notification_probe_cancellables: dict[str, Gio.Cancellable] = {}
        self._last_notification_service_warning = ""
        self._notification_send_warning_logged = False
        self._shutdown_started = False
        self._reminder_poll_source_id = 0
        self._flow_context_poll_source_id = 0
        self._holy_touch_dispatch_sources: set[int] = set()
        self._mpris_listener_id = 0
        self._browser_content_monitor = BrowserContentMonitor()
        self._browser_content_source_id = 0
        self._last_weather_signature = ""
        self._last_personality_msg_at = 0.0
        self._handled_safe_browsing_events: list[str] = []
        self._system_context_monitor = None
        self._inappropriate_sources = {"music": False, "browser": False}
        switch_action = Gio.SimpleAction.new(
            "switch-flow-profile", GLib.VariantType.new("s")
        )
        switch_action.connect("activate", self._on_switch_flow_profile)
        self.add_action(switch_action)
        for name, callback in (
            ("holy-touch-complete", self._on_holy_touch_complete),
            ("holy-touch-not-yet", self._on_holy_touch_not_yet),
            ("holy-touch-snooze", self._on_holy_touch_snooze),
            ("holy-touch-open-context", self._on_holy_touch_open_context),
            ("holy-touch-favorite", self._on_holy_touch_favorite),
        ):
            action = Gio.SimpleAction.new(name, GLib.VariantType.new("s"))
            action.connect("activate", callback)
            self.add_action(action)

    def do_activate(self) -> None:
        if self._window is not None:
            self._window.present()
            return
        display = Gdk.Display.get_default()
        if display is not None:
            local_icons = icon_theme_path()
            if local_icons is not None:
                Gtk.IconTheme.get_for_display(display).add_search_path(str(local_icons))

            css_path = find_resource("interface", "styles", "bar.css")
            provider = Gtk.CssProvider()
            provider.load_from_path(str(css_path))
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
        window = KairosBarWindow(self, self.settings)
        self._window = window
        window.kai.set_personality_event_handler(self._on_kai_personality_event)
        window.kai.apply_personality_settings(self.settings)
        manager = window.window_manager
        if manager.supports_x11():
            window.realize()
            positioned = window.apply_dimensions()
            if not positioned:
                LOGGER.error(
                    "Could not configure the X11 dock; refusing to show a normal window"
                )
                self._window = None
                window.destroy()
                self.quit()
                return
        elif manager.supports_wayland_layer_shell():
            window.apply_dimensions()
            positioned = manager.configure_layer_shell(
                self.settings.get("position", "bottom"),
                width_percent=self.settings.get("bar_width_percent", 100),
                height=self.settings.get("bar_height", 56),
            )
            if not positioned:
                LOGGER.error(
                    "Could not configure the Wayland layer dock; refusing to show a normal window"
                )
                self._window = None
                window.destroy()
                self.quit()
                return
        else:
            LOGGER.error(
                "No supported dock protocol is available: GDK backend=%s, "
                "XDG_SESSION_TYPE=%s. Kairos Bar will not open as a normal window.",
                manager.backend_name(),
                os.environ.get("XDG_SESSION_TYPE", "unknown"),
            )
            self._window = None
            window.destroy()
            self.quit()
            return
        window.present()
        if window.media_player is not None:
            self._mpris_listener_id = window.media_player.add_listener(
                self._on_mpris_snapshot
            )
        self._browser_content_source_id = GLib.timeout_add_seconds(
            1, self._poll_browser_content
        )
        return_message = self.kai_personality.on_application_started()
        if return_message is not None:
            self._queue_kai_message(return_message)
        from kairos_bar.core.platform_capabilities import PlatformCapabilities

        PlatformCapabilities.detect_async(
            self._on_platform_capabilities_detected,
            display=display,
        )
        from kairos_bar.core.session_lock import SessionLockMonitor

        self._session_lock_monitor = SessionLockMonitor(
            self._on_session_lock_changed
        )
        self._session_lock_monitor.start()
        from kairos_bar.core.kairos_flow import check_context_suggestion

        self._poll_due_reminders()
        self._reminder_poll_source_id = GLib.timeout_add_seconds(
            15, self._poll_due_reminders
        )
        check_context_suggestion(self.settings, self)
        self._flow_context_poll_source_id = GLib.timeout_add_seconds(
            15, check_context_suggestion, self.settings, self
        )
        from kairos_bar.core.holy_touch import HolyTouchScheduler

        self._holy_touch_scheduler = HolyTouchScheduler(
            self.settings, self._queue_holy_touch_notification
        )
        self._holy_touch_scheduler.start()

        from kairos_bar.core.system_context import KaiSystemContextMonitor

        self._system_context_monitor = KaiSystemContextMonitor(
            self.settings,
            on_boot_welcome=lambda: window.kai.react_system_event("boot_welcome"),
            on_low_battery=lambda: window.kai.react_system_event("low_battery"),
            on_power_restored=lambda: window.kai.react_system_event("power_restored"),
            on_power_connected=lambda: window.kai.react_system_event("power_connected"),
            on_power_disconnected=lambda: window.kai.react_system_event("power_disconnected"),
            on_network_lost=lambda: window.kai.react_system_event("network_lost"),
            on_network_restored=lambda: window.kai.react_system_event("network_restored"),
            on_new_app=lambda app_name: window.kai.react_system_event("new_app", app_name),
            on_rare_reaction=lambda: window.kai.react_system_event("rare"),
        )
        self._system_context_monitor.start()

        if not self.settings.get("welcome_completed", False):
            from kairos_bar.interface.welcome_window import show_welcome_window

            GLib.idle_add(lambda: (show_welcome_window(self, self.settings), False)[1])

    def _on_platform_capabilities_detected(self, capabilities) -> None:
        if self._shutdown_started:
            return
        self.platform_capabilities = capabilities
        LOGGER.info(
            "Desktop capabilities: GDK=%s X11/EWMH=%s Layer Shell library=%s "
            "protocol=%s session-bus=%s notifications=%s portal=%s/%s PickColor=%s MPRIS=%d",
            capabilities.gdk_backend,
            capabilities.x11_ewmh_available,
            capabilities.layer_shell_library_available,
            capabilities.layer_shell_protocol_supported,
            capabilities.session_bus_available,
            capabilities.notification_service_available,
            capabilities.portal_service_available,
            capabilities.portal_screenshot_interface_available,
            capabilities.portal_pick_color_supported,
            len(capabilities.mpris_services),
        )

    def send_notification(self, notification_id: str, notification: Gio.Notification) -> bool:
        """Send an optional desktop notification without letting it break GTK."""
        try:
            Gio.Application.send_notification(self, notification_id, notification)
        except (GLib.Error, RuntimeError, OSError) as error:
            if not self._notification_send_warning_logged:
                LOGGER.warning("Desktop notifications are unavailable: %s", error)
                self._notification_send_warning_logged = True
            return False
        self._notification_send_warning_logged = False
        return True

    def withdraw_notification(self, notification_id: str) -> None:
        try:
            Gio.Application.withdraw_notification(self, notification_id)
        except (GLib.Error, RuntimeError, OSError) as error:
            LOGGER.debug("Could not withdraw desktop notification %s: %s", notification_id, error)

    def _queue_holy_touch_notification(self, event: dict) -> None:
        """Marshal notifications and settings updates onto GTK's main loop."""
        if self._shutdown_started:
            return
        source_holder = {"id": 0}

        def dispatch() -> bool:
            source_id = source_holder["id"]
            if source_id:
                self._holy_touch_dispatch_sources.discard(source_id)
            if not self._shutdown_started:
                self._send_holy_touch_notification(event)
            return GLib.SOURCE_REMOVE

        source_id = GLib.idle_add(dispatch)
        source_holder["id"] = source_id
        self._holy_touch_dispatch_sources.add(source_id)

    @staticmethod
    def _is_evening_verse(event: dict) -> bool:
        return (
            event.get("kind") == "verse"
            and str(event.get("key", "")).startswith("verse:")
            and str(event.get("key", "")).endswith(":18:00")
        )

    def _store_pending_evening_verse(self, event: dict) -> None:
        key = str(event.get("key", ""))
        if not key:
            return
        values = self.settings.get("holy_touch_pending_verse_notifications", [])
        pending = [item for item in values if isinstance(item, dict)] if isinstance(values, list) else []
        if not any(str(item.get("key", "")) == key for item in pending):
            pending.append(event)
        self.settings.set("holy_touch_pending_verse_notifications", pending[-31:])

    def _remove_pending_evening_verse(self, key: str) -> None:
        values = self.settings.get("holy_touch_pending_verse_notifications", [])
        pending = [
            item for item in values
            if isinstance(item, dict) and str(item.get("key", "")) != key
        ] if isinstance(values, list) else []
        if pending != values:
            self.settings.set("holy_touch_pending_verse_notifications", pending)

    def _on_session_lock_changed(self, locked: bool | None) -> None:
        """Drain queued 18:00 verses only after the lock state is known unlocked."""
        if not self._shutdown_started and locked is False:
            self._flush_pending_evening_verses()

    def _probe_notification_service(self, event: dict, *, from_pending: bool) -> None:
        """Check for the freedesktop notification server asynchronously."""
        key = str(event.get("key", ""))
        monitor = self._session_lock_monitor
        connection = getattr(monitor, "connection", None) if monitor is not None else None
        if connection is None:
            self._store_pending_evening_verse(event)
            if key != self._last_notification_service_warning:
                LOGGER.warning(
                    "The session bus is unavailable; the 18:00 verse remains pending"
                )
                self._last_notification_service_warning = key
            return
        if key in self._notification_probe_cancellables:
            return
        cancellable = Gio.Cancellable()
        self._notification_probe_cancellables[key] = cancellable
        try:
            connection.call(
                "org.freedesktop.DBus",
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus",
                "NameHasOwner",
                GLib.Variant("(s)", ("org.freedesktop.Notifications",)),
                GLib.VariantType.new("(b)"),
                Gio.DBusCallFlags.NONE,
                1_500,
                cancellable,
                self._on_notification_service_probe,
                (event, from_pending, key),
            )
        except (GLib.Error, RuntimeError) as error:
            self._notification_probe_cancellables.pop(key, None)
            self._store_pending_evening_verse(event)
            if key != self._last_notification_service_warning:
                LOGGER.warning("Notification service probe failed: %s", error)
                self._last_notification_service_warning = key

    def _on_notification_service_probe(self, connection, result, user_data) -> None:
        event, from_pending, key = user_data
        self._notification_probe_cancellables.pop(key, None)
        if self._shutdown_started:
            return
        try:
            response = connection.call_finish(result)
            values = response.unpack()
            available = bool(values and values[0])
        except (GLib.Error, AttributeError, TypeError, ValueError) as error:
            available = False
            if key != self._last_notification_service_warning:
                LOGGER.warning("Notification service is unavailable: %s", error)
                self._last_notification_service_warning = key
        if available:
            self._last_notification_service_warning = ""
            self._send_holy_touch_notification(
                event, from_pending=from_pending, service_checked=True
            )
        else:
            self._store_pending_evening_verse(event)
            if key != self._last_notification_service_warning:
                LOGGER.warning(
                    "No org.freedesktop.Notifications owner is available; "
                    "the 18:00 verse remains pending"
                )
                self._last_notification_service_warning = key

    def _flush_pending_evening_verses(self) -> None:
        if self._shutdown_started:
            return
        pending = self.settings.get("holy_touch_pending_verse_notifications", [])
        if not isinstance(pending, list) or not pending:
            return
        if not self.settings.get("holy_touch_enabled", False) or not self.settings.get("holy_touch_verses_enabled", True):
            self.settings.set("holy_touch_pending_verse_notifications", [])
            return
        monitor = self._session_lock_monitor
        if (
            monitor is None
            or not monitor.ready
            or monitor.locked is not False
        ):
            return
        for event in tuple(item for item in pending if isinstance(item, dict)):
            self._send_holy_touch_notification(event, from_pending=True)

    def _send_holy_touch_notification(
        self,
        event: dict,
        *,
        from_pending: bool = False,
        service_checked: bool = False,
    ) -> bool:
        kind = event.get("kind")
        key = str(event.get("key", ""))
        if not self.settings.get("holy_touch_enabled", False):
            if self._is_evening_verse(event):
                self._remove_pending_evening_verse(key)
            return GLib.SOURCE_REMOVE
        if kind == "verse" and not self.settings.get("holy_touch_verses_enabled", True):
            if self._is_evening_verse(event):
                self._remove_pending_evening_verse(key)
            return GLib.SOURCE_REMOVE
        if kind == "walk" and not self.settings.get("holy_touch_daily_walk_enabled", True):
            return GLib.SOURCE_REMOVE
        evening_verse = self._is_evening_verse(event)
        monitor = self._session_lock_monitor
        if evening_verse:
            if monitor is None or not monitor.ready or monitor.locked is not False:
                self._store_pending_evening_verse(event)
                return GLib.SOURCE_REMOVE
        if evening_verse and not service_checked:
            self._probe_notification_service(event, from_pending=from_pending)
            return GLib.SOURCE_REMOVE
        if kind == "verse":
            verse = event.get("verse", {})
            notification = Gio.Notification.new("Holy Touch · Versículo do dia")
            body = f"{verse.get('reference', '')}\n{verse.get('text', '')}"
            body += "\n\nAlmeida (1911) · João Ferreira d’Almeida"
            notification.set_body(body)
            notification.add_button_with_target(
                "Guardar favorito", "app.holy-touch-favorite", GLib.Variant("s", str(verse.get("id", "")))
            )
            notification.add_button_with_target(
                "Origem da edição", "app.holy-touch-open-context", GLib.Variant("s", str(verse.get("source_url", "https://www.gutenberg.org/ebooks/62383")))
            )
            notification_id = "holy-touch-verse-" + key.replace(":", "-")
            from kairos_bar.core.kai_messages import (
                KaiMessage,
                KaiMessageAction,
                KaiMessageCategory,
            )

            kai_message = KaiMessage(
                id=f"holy-touch-verse:{key}",
                category=KaiMessageCategory.BIBLE_VERSE,
                title="Versículo do dia",
                body=f"{verse.get('reference', '')}\n\n{verse.get('text', '')}",
                duration_ms=22_000,
                actions=(
                    KaiMessageAction("application", "Guardar", "holy-touch-favorite", str(verse.get("id", ""))),
                    KaiMessageAction("open_module", "Abrir Bíblia", "bible"),
                ),
                source="holy_touch",
            )
        elif kind == "walk":
            notification = Gio.Notification.new("Holy Touch · Daily Walk")
            notification.set_body(
                "Já leste a Bíblia e meditaste na Palavra hoje?\n"
                "No painel Holy Touch, regista leitura e meditação separadamente."
            )
            notification.add_button_with_target(
                "Concluir", "app.holy-touch-complete", GLib.Variant("s", key)
            )
            notification.add_button_with_target(
                "Adiar 10 min", "app.holy-touch-snooze", GLib.Variant("s", key)
            )
            notification.add_button_with_target(
                "Ainda não", "app.holy-touch-not-yet", GLib.Variant("s", key)
            )
            notification_id = "holy-touch-walk-" + key.replace(":", "-")
            from kairos_bar.core.kai_messages import (
                KaiMessage,
                KaiMessageAction,
                KaiMessageCategory,
            )
            snooze_due_at = str(event.get("snooze_due_at", ""))
            message_id = (
                f"holy-touch-walk:{key}:snooze:{snooze_due_at}"
                if snooze_due_at
                else f"holy-touch-walk:{key}:scheduled"
            )

            kai_message = KaiMessage(
                id=message_id,
                category=KaiMessageCategory.QUESTION,
                title="Holy Touch",
                body=(
                    "Já leste a Bíblia e meditaste na Palavra hoje?\n"
                    "Regista leitura e meditação separadamente no painel Holy Touch."
                ),
                interactive=True,
                actions=(
                    KaiMessageAction("application", "Sim", "holy-touch-complete", key),
                    KaiMessageAction("application", "Ainda não", "holy-touch-not-yet", key),
                    KaiMessageAction("application", "Adiar 10 min", "holy-touch-snooze", key),
                ),
                source="holy_touch",
            )
        else:
            return GLib.SOURCE_REMOVE
        try:
            if self.send_notification(notification_id, notification) is False:
                raise RuntimeError("notification service rejected the notification")
        except Exception as error:
            LOGGER.warning("Could not send a Holy Touch notification: %s", error)
            if evening_verse:
                self._store_pending_evening_verse(event)
            return GLib.SOURCE_REMOVE
        if evening_verse:
            self._remove_pending_evening_verse(key)
        self._queue_kai_message(kai_message)
        return GLib.SOURCE_REMOVE

    def _poll_due_reminders(self) -> bool:
        from kairos_bar.interface.phase4 import notify_due_reminders

        self.kai_personality.record_app_presence()
        notify_due_reminders(self.settings, self, on_due=self._on_personal_reminder_due)
        self._flush_pending_evening_verses()
        if self._window is not None:
            self._window.kai.set_bible_absence_state(
                self.kai_personality.bible_absence_days()
            )
        message = self.kai_personality.check_daily_absence()
        if message is not None:
            self._queue_kai_message(message)
        elif self._window is not None:
            self._maybe_queue_spontaneous_speech()
        return GLib.SOURCE_CONTINUE

    def _on_kai_personality_event(self, event: str, payload: dict):
        response = self.kai_personality.handle_event(event, payload)
        if response.notification is not None:
            notification_id, title, body = response.notification
            notification = Gio.Notification.new(title)
            notification.set_body(body)
            self.send_notification(notification_id, notification)
        return response

    def _on_mpris_snapshot(self, snapshot: dict) -> None:
        if self._window is not None:
            confirmed_explicit_music = (
                snapshot.get("available") is True
                and snapshot.get("is_music_source") is True
                and snapshot.get("status") == "Playing"
                and snapshot.get("explicit") is True
            )
            self._inappropriate_sources["music"] = confirmed_explicit_music
            self._sync_inappropriate_content_state()
        message = self.kai_personality.on_media_snapshot(snapshot)
        if message is not None:
            if self._window is not None and message.source == "music_mpris":
                self._window.kai.trigger_watch()
            self._queue_kai_message(message)

    def _poll_browser_content(self) -> bool:
        if self._shutdown_started:
            self._browser_content_source_id = 0
            return GLib.SOURCE_REMOVE
        snapshot = self._browser_content_monitor.snapshot()
        self._inappropriate_sources["browser"] = snapshot["active"]
        self._sync_inappropriate_content_state()
        weather_cond = str(snapshot.get("weather_condition", ""))
        weather_ts = str(snapshot.get("weather_timestamp", ""))
        sig = f"{weather_cond}:{weather_ts}" if weather_cond else ""
        if sig and sig != self._last_weather_signature and self._window is not None:
            self._last_weather_signature = sig
            self._window.kai.react_weather(weather_cond)

        event_id = str(snapshot.get("event_id", ""))
        if (
            self.settings.get("kai_safe_browsing_enabled", False)
            and snapshot.get("confidence") == "high"
            and event_id
            and event_id not in self._handled_safe_browsing_events
            and self._window is not None
        ):
            action = str(self.settings.get("kai_safe_browsing_action", "tab"))
            if action not in {"tab", "window"}:
                action = "tab"

            def _do_close() -> None:
                self._browser_content_monitor.send_safe_browsing_close(
                    action=action,
                    tab_id=snapshot.get("tab_id"),
                    window_id=snapshot.get("window_id"),
                    event_id=event_id,
                    state_path=snapshot.get("state_path"),
                )

            def _do_speak() -> None:
                from kairos_bar.core.kai_messages import KaiMessage, KaiMessageCategory

                self._queue_kai_message(KaiMessage(
                    id=f"safe-browsing:{event_id}",
                    category=KaiMessageCategory.PERSONALITY,
                    title="Kai",
                    body="Sinceramente...",
                    priority=60,
                    duration_ms=4_500,
                    source="safe_browsing",
                ))

            started = self._window.kai.run_safe_browsing_intervention(
                window_bounds=snapshot.get("window_bounds"),
                on_close_target=_do_close,
                on_speak=_do_speak,
            )
            if started:
                self._handled_safe_browsing_events.append(event_id)
                if len(self._handled_safe_browsing_events) > 64:
                    self._handled_safe_browsing_events = self._handled_safe_browsing_events[-64:]
        return GLib.SOURCE_CONTINUE

    def _sync_inappropriate_content_state(self) -> None:
        if self._window is not None:
            self._window.kai.set_inappropriate_content_active(
                any(self._inappropriate_sources.values())
            )

    def on_bible_opened(self) -> None:
        """Record a Bible opening; opening alone is not a reading stimulus."""
        if not self.settings.get("holy_touch_enabled", False):
            return
        absence_days = self.kai_personality.bible_open_absence_days()
        self.kai_personality.on_bible_opened()
        if self._window is not None:
            self._window.kai.on_bible_opened(startle=absence_days >= 1)

    def on_bible_read(self) -> None:
        """Handle a completed three-minute reader interval, not a module opening."""
        if not self.settings.get("holy_touch_enabled", False):
            return
        message = self.kai_personality.on_bible_read()
        if self._window is not None:
            self._window.kai.on_bible_read_interval(180)
            self._window.kai.set_bible_absence_state(0)
            self._window.dismiss_kai_messages({"holy_book_absence"})
            self._window.kai.note_activity()
        if message is not None:
            self._queue_kai_message(message)

    def _maybe_queue_spontaneous_speech(self) -> None:
        window = self._window
        if window is None or not window._kai_message_ui_available():
            return
        queue = getattr(window, "_kai_message_queue", None)
        if queue is None or queue.current is not None or queue.pending_count:
            return
        kai = getattr(window, "kai", None)
        if kai is None:
            return
        if kai.movement.owner in {"drag", "receive", "processing", "manual_drag"}:
            return
        if kai.animator.has_utility_priority_at_least(50):
            return
        if kai._drop_pending:
            return
        idle_seconds = max(0.0, time.monotonic() - kai._last_activity_at)
        history = self.kai_personality.memory.snapshot().get("music_history", {})
        status = str(history.get("last_status", "Stopped")) if isinstance(history, dict) else "Stopped"
        message = self.kai_personality.check_spontaneous(
            idle_seconds=idle_seconds,
            music_status=status,
        )
        if message is not None:
            self._queue_kai_message(message)

    def _on_personal_reminder_due(self, event: dict) -> None:
        from kairos_bar.core.kai_messages import (
            KaiMessage,
            KaiMessageAction,
            KaiMessageCategory,
        )

        self._queue_kai_message(KaiMessage(
            id=f"personal-reminder:{event['id']}",
            category=KaiMessageCategory.REMINDER,
            title="Lembrete",
            body=str(event.get("text", "")),
            actions=(KaiMessageAction("open_module", "Ver lembretes", "reminders"),),
            source="productivity_reminders",
        ))

    def _queue_kai_message(self, message) -> None:
        """Deliver messages while respecting the optional Kai speech mute and frequency."""
        speech_sources = {
            "spontaneous", "music_mpris", "kai_return", "petting",
            "holy_book_absence", "holy_book_reading", "holy_book_return",
            "manual_drag", "safe_browsing",
        }
        source = getattr(message, "source", "")
        msg_freq = str(self.settings.get("kai_message_frequency", "balanced"))
        if source in speech_sources:
            if not self.settings.get("kai_speech_enabled", True) or msg_freq == "off":
                return
            now = time.monotonic()
            min_gap = {"low": 120.0, "balanced": 15.0, "high": 4.0}.get(msg_freq, 15.0)
            if source == "spontaneous" and (now - self._last_personality_msg_at) < min_gap:
                return
            self._last_personality_msg_at = now
        GLib.idle_add(self._present_kai_message, message)

    def _present_kai_message(self, message) -> bool:
        if self._window is not None:
            self._window.present_kai_message(message)
        return GLib.SOURCE_REMOVE

    def _on_holy_touch_complete(self, _action, target) -> None:
        from kairos_bar.core.holy_touch import record_walk_action

        key = target.unpack()
        record_walk_action(self.settings, key, "complete")
        self.withdraw_notification("holy-touch-walk-" + key.replace(":", "-"))

    def _on_holy_touch_not_yet(self, _action, target) -> None:
        from kairos_bar.core.holy_touch import record_walk_action

        key = target.unpack()
        record_walk_action(self.settings, key, "not_yet")
        self.withdraw_notification("holy-touch-walk-" + key.replace(":", "-"))

    def _on_holy_touch_snooze(self, _action, target) -> None:
        from kairos_bar.core.holy_touch import snooze_walk

        key = target.unpack()
        snooze_walk(self.settings, key)
        self.withdraw_notification("holy-touch-walk-" + key.replace(":", "-"))

    def _on_holy_touch_open_context(self, _action, target) -> None:
        uri = target.unpack()
        if not uri.startswith(("https://", "http://")):
            return
        try:
            Gio.AppInfo.launch_default_for_uri(uri, None)
        except GLib.Error as error:
            LOGGER.warning("Could not open the Bible passage context: %s", error)

    def _on_holy_touch_favorite(self, _action, target) -> None:
        from kairos_bar.core.holy_touch import toggle_favorite

        verse_id = target.unpack()
        history = self.settings.get("holy_touch_verse_history", [])
        verse = next((item for item in reversed(history) if isinstance(item, dict) and item.get("id") == verse_id), None)
        if verse:
            toggle_favorite(self.settings, verse)

    def do_shutdown(self) -> None:
        self._shutdown_started = True
        if self.kai_personality.memory.snapshot().get("app_last_seen_at", 0):
            self.kai_personality.record_app_presence(force=True)
        lock_monitor = self._session_lock_monitor
        self._session_lock_monitor = None
        if lock_monitor is not None:
            try:
                lock_monitor.stop()
            except Exception:
                LOGGER.exception("Could not stop the session lock monitor cleanly")

        scheduler = self._holy_touch_scheduler
        self._holy_touch_scheduler = None
        if scheduler is not None:
            try:
                scheduler.stop()
            except Exception:
                LOGGER.exception("Could not stop the Holy Touch scheduler cleanly")

        sys_ctx = getattr(self, "_system_context_monitor", None)
        self._system_context_monitor = None
        if sys_ctx is not None:
            try:
                sys_ctx.shutdown()
            except Exception:
                LOGGER.exception("Could not stop system context monitor cleanly")

        # Stop the worker first so no more idle notifications can be queued
        # after this source cleanup finishes.
        for source_id in (
            self._reminder_poll_source_id,
            self._flow_context_poll_source_id,
            self._browser_content_source_id,
            *tuple(self._holy_touch_dispatch_sources),
        ):
            if source_id:
                try:
                    GLib.source_remove(source_id)
                except GLib.Error:
                    LOGGER.debug("A GTK idle/timeout source was already removed")
        self._reminder_poll_source_id = 0
        self._flow_context_poll_source_id = 0
        self._browser_content_source_id = 0
        self._holy_touch_dispatch_sources.clear()
        for cancellable in self._notification_probe_cancellables.values():
            cancellable.cancel()
        self._notification_probe_cancellables.clear()

        window = self._window
        self._window = None
        if window is not None:
            media_player = getattr(window, "media_player", None)
            if media_player is not None and self._mpris_listener_id:
                media_player.remove_listener(self._mpris_listener_id)
                self._mpris_listener_id = 0
            try:
                # Gtk.Application.quit() does not guarantee a window's
                # close-request path runs. Close explicitly so Kai's worker,
                # GLib timers and popovers are stopped before the main loop.
                window.shutdown()
            except Exception:
                LOGGER.exception("Could not shut down the Kairos Bar window cleanly")
            try:
                window.close()
            except Exception:
                LOGGER.exception("Could not close the Kairos Bar window cleanly")
        # Explicit GI vfunc dispatch is required here; zero-argument super()
        # resolves the signal wrapper rather than chaining the GTK vfunc.
        Gtk.Application.do_shutdown(self)

    def _on_switch_flow_profile(self, _action, target) -> None:
        if self._window is not None:
            self._window._switch_to_suggested_profile(target.unpack())


def main() -> int:
    if not Gtk.init_check() or Gdk.Display.get_default() is None:
        LOGGER.error("Kairos Bar needs an active graphical session (X11 or Wayland).")
        return 1
    return KairosApplication().run()
