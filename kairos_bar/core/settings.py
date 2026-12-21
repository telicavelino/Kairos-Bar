"""Small JSON-backed settings store for the Kairos Bar shell."""

from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
import threading
import time
from copy import deepcopy
from pathlib import Path
from typing import Any

from kairos_bar.core.xdg_paths import settings_file

LOGGER = logging.getLogger(__name__)
DEFAULTS: dict[str, Any] = {
    "position": "bottom",
    "bar_width_percent": 100,
    "bar_height": 56,
    "kai_width": 64,
    "kai_height": 42,
    "kai_eye_size": 16,
    "kai_eye_spacing": 10,
    "kai_speech_enabled": True,
    "kairos_mode": "practical",
    "kai_reaction_frequency": "balanced",
    "kai_message_frequency": "balanced",
    "kai_work_mode": "balanced",
    "kai_animation_intensity": 100,
    "kai_system_reactions_enabled": True,
    "kai_battery_reactions_enabled": True,
    "kai_weather_reactions_enabled": True,
    "kai_cursor_play_enabled": True,
    "kai_safe_browsing_enabled": False,
    "kai_safe_browsing_action": "tab",
    "kai_seen_apps": [],
    "kai_last_boot_id": "",
    "welcome_completed": False,
    "kai_output_dir": "",
    "icon_size": 20,
    "media_control_size": 14,
    "media_cover_size": 20,
    "media_title_size": 12,
    "media_artist_size": 10,
    "media_control_spacing": 2,
    "show_clock": True,
    "visible_modules": [
        "launcher",
        "clipboard",
        "media",
        "color_picker",
        "timer",
        "reminders",
        "tools",
        "kairos_flow",
        "holy_touch",
        "bible",
        "notes",
    ],
    "background_color": "#000000",
    "background_color_customized": False,
    "blur_my_shell_enabled": True,
    "blur_style": "blur",
    "blur_radius": 30,
    "blur_brightness": 85,
    "blur_my_shell_opacity": 86,
    # 0 keeps every surface exactly as the theme paints it; 100 makes the window
    # background fully opaque (see interface/bar/window_opacity.py).
    "window_background_opacity": 0,
    "selected_color": "#FFFFFF",
    "color_history": [],
    "favorite_colors": [],
    "clipboard_history": [],
    "clipboard_panel_width": 440,
    "clipboard_max_entries": 100,
    "clipboard_monitoring_paused": False,
    "clipboard_capture_images": True,
    "clipboard_capture_files": True,
    "timer_state": {},
    "productivity_items": [],
    "notified_reminders": [],
    "flow_profiles": [],
    "flow_custom_modules": [],
    "active_flow_profile": "",
    "kai_sleep_start": "22:00",
    "kai_sleep_end": "06:00",
    "flow_context_suggestions": False,
    "flow_last_suggested": "",
    "holy_touch_enabled": False,
    "holy_touch_verses_enabled": True,
    "holy_touch_daily_walk_enabled": True,
    "holy_touch_verse_slots": [
        {"time": "06:00", "enabled": True},
        {"time": "12:00", "enabled": True},
        {"time": "18:00", "enabled": True},
        {"time": "00:00", "enabled": True},
    ],
    "holy_touch_walk_slots": [
        {"time": "09:00", "enabled": True},
        {"time": "15:00", "enabled": True},
        {"time": "21:00", "enabled": True},
    ],
    "holy_touch_activity": {},
    "holy_touch_verse_history": [],
    "holy_touch_verse_favorites": [],
    "holy_touch_fired": [],
    "holy_touch_pending_verse_notifications": [],
    "holy_touch_snoozes": [],
    "bible_last_book": "GEN",
    "bible_last_chapter": 1,
}


class Settings:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or settings_file()
        self.values = deepcopy(DEFAULTS)
        self._lock = threading.RLock()
        self._dirty = False
        self._recovery_backup_ok = True
        self.load()

    def load(self) -> None:
        try:
            if self.path.parent.is_symlink():
                raise OSError("Settings directory cannot be a symlink")
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.chmod(self.path.parent, 0o700)
            if self.path.exists() and not self.path.is_symlink():
                os.chmod(self.path, 0o600)
            stored = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(stored, dict):
                raise ValueError("Settings root must be a JSON object")
            if isinstance(stored, dict):
                needs_save = False
                # Retain deprecated settings as inert values. This lets newer
                # versions ignore old options without erasing a user's data.
                if not stored.get("holy_touch_local_bible_migrated", False):
                    # The application now reads Almeida (1911) locally, but
                    # historical verses and favorites can contain user data
                    # from older sources. Keep every record; the UI can choose
                    # which translations it displays without deleting them.
                    stored["holy_touch_local_bible_migrated"] = True
                    needs_save = True
                modules = stored.get("visible_modules")
                if isinstance(modules, list):
                    while "calendar" in modules:
                        modules.remove("calendar")
                    for module in ("color_picker", "timer", "reminders", "bible", "notes"):
                        if module not in modules:
                            modules.append(module)
                            needs_save = True
                    if "kairos_flow" not in modules:
                        modules.append("kairos_flow")
                    if not stored.get("holy_touch_visibility_migrated", False):
                        if "holy_touch" not in modules:
                            modules.append("holy_touch")
                        stored["holy_touch_visibility_migrated"] = True
                    if not stored.get("notes_visibility_migrated", False):
                        if "notes" not in modules:
                            modules.append("notes")
                        stored["notes_visibility_migrated"] = True
                        needs_save = True
                validated = {}
                for key, value in stored.items():
                    if key in DEFAULTS and not self._valid_value(key, value):
                        LOGGER.warning("Ignoring invalid setting %s", key)
                        continue
                    validated[key] = value
                self.values.update(validated)
                if needs_save:
                    self.save()
        except FileNotFoundError:
            return
        except (OSError, ValueError) as error:
            LOGGER.warning("Could not read settings at %s: %s", self.path, error)
            self._recovery_backup_ok = self._preserve_corrupt_file()

    @staticmethod
    def _valid_value(key: str, value: Any) -> bool:
        default = DEFAULTS.get(key)
        if key == "timer_state":
            if not isinstance(value, dict):
                return False
            numeric = {"remaining", "initial_seconds", "deadline", "focus_seconds", "break_seconds", "cycles"}
            strings = {"mode", "segment", "status"}
            if not all(
                (name not in value) or
                (isinstance(item, (int, float)) and not isinstance(item, bool) and 0 <= item < 10**12 if name in numeric else
                 isinstance(item, str) if name in strings else True)
                for name, item in value.items()
            ):
                return False
            return (
                value.get("mode", "timer") in {"timer", "pomodoro"}
                and value.get("segment", "timer") in {"timer", "focus", "break"}
                and value.get("status", "idle") in {"idle", "running", "paused", "finished"}
            )
        if key == "kairos_mode":
            return value in {"performance", "practical"}
        if key == "blur_style":
            return value in {"blur", "liquid_glass"}
        if key == "blur_radius":
            return isinstance(value, int) and not isinstance(value, bool) and 4 <= value <= 80
        if key == "blur_brightness":
            return isinstance(value, int) and not isinstance(value, bool) and 20 <= value <= 100
        if key == "blur_my_shell_opacity":
            return isinstance(value, int) and not isinstance(value, bool) and 10 <= value <= 100
        if key == "window_background_opacity":
            return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 100
        if key == "kai_reaction_frequency":
            return value in {"low", "balanced", "high"}
        if key == "kai_message_frequency":
            return value in {"off", "low", "balanced", "high"}
        if key == "kai_work_mode":
            return value in {"discreet", "balanced", "interactive"}
        if key == "kai_safe_browsing_action":
            return value in {"tab", "window"}
        if key == "kai_animation_intensity":
            return isinstance(value, int) and not isinstance(value, bool) and 25 <= value <= 150
        if isinstance(default, bool):
            return isinstance(value, bool)
        if isinstance(default, int):
            return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 1000000
        if isinstance(default, str):
            return isinstance(value, str) and len(value) <= 16384
        if isinstance(default, list):
            if not isinstance(value, list) or len(value) > 10000:
                return False
            if key in {"clipboard_history", "productivity_items", "flow_profiles", "flow_custom_modules", "holy_touch_verse_favorites", "holy_touch_pending_verse_notifications", "holy_touch_snoozes", "holy_touch_verse_slots", "holy_touch_walk_slots"}:
                return all(isinstance(item, dict) for item in value)
            # Some legacy Bible/activity ledgers intentionally preserve
            # unparsed records; do not discard user data during migration.
            return True
        if isinstance(default, dict):
            return isinstance(value, dict)
        return True

    def _preserve_corrupt_file(self) -> bool:
        try:
            if self.path.parent.is_symlink():
                return False
            if not self.path.exists():
                return True
            if not self.path.is_file() or self.path.is_symlink():
                return False
            backup = self.path.with_name(f"{self.path.name}.corrupt-{int(time.time())}")
            suffix = 0
            while backup.exists():
                suffix += 1
                backup = self.path.with_name(f"{self.path.name}.corrupt-{int(time.time())}-{suffix}")
            shutil.copy2(self.path, backup)
            os.chmod(backup, 0o600)
            return True
        except OSError as error:
            LOGGER.error("Could not preserve corrupt settings at %s: %s", self.path, error)
            return False

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self.values.get(key, default)

    def set(self, key: str, value: Any, *, persist: bool = True) -> None:
        """Store a value; ``persist=False`` only updates memory.

        ``save()`` is an atomic write with two fsyncs (~6 ms), which is far too
        slow to run on every tick of a dragged slider. Callers that update
        continuously pass ``persist=False`` and call ``flush()`` once the value
        settles (and on shutdown).
        """
        with self._lock:
            if key in DEFAULTS and not self._valid_value(key, value):
                LOGGER.warning("Refusing invalid setting value for %s", key)
                return
            self.values[key] = value
            if persist:
                self.save()
            else:
                self._dirty = True

    def flush(self) -> None:
        """Write pending deferred changes, if any."""
        with self._lock:
            if self._dirty:
                self.save()

    def save(self) -> None:
        with self._lock:
            self._dirty = False
            try:
                if not self._recovery_backup_ok:
                    LOGGER.error("Refusing to overwrite settings because the corrupt original was not preserved")
                    return
                self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                if self.path.parent.is_symlink():
                    raise OSError("Settings directory cannot be a symlink")
                os.chmod(self.path.parent, 0o700)
                payload = (json.dumps(self.values, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
                fd, temporary_name = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=self.path.parent)
                try:
                    os.fchmod(fd, 0o600)
                    with os.fdopen(fd, "wb") as stream:
                        stream.write(payload)
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.replace(temporary_name, self.path)
                    dir_fd = os.open(self.path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                    try:
                        os.fsync(dir_fd)
                    finally:
                        os.close(dir_fd)
                except Exception:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    try:
                        os.unlink(temporary_name)
                    except OSError:
                        pass
                    raise
            except OSError as error:
                self._dirty = True
                LOGGER.error("Could not save settings at %s: %s", self.path, error)
