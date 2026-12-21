"""Small JSON-backed settings store for the Kairos Bar shell."""

from __future__ import annotations

import json
import logging
import threading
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
    "active_flow_profile": "",
    "flow_custom_modules": [],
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
    "safe_browsing_enabled": False,
    "safe_browsing_action": "tab",
}


class Settings:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or settings_file()
        self.values = deepcopy(DEFAULTS)
        self._lock = threading.RLock()
        self.load()

    def load(self) -> None:
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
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
                    for module in ("color_picker", "timer", "reminders"):
                        if module not in modules:
                            modules.append(module)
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
                self.values.update(stored)
                if needs_save:
                    self.save()
        except FileNotFoundError:
            return
        except (OSError, json.JSONDecodeError) as error:
            LOGGER.warning("Could not read settings at %s: %s", self.path, error)

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self.values.get(key, default)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self.values[key] = value
            self.save()

    def save(self) -> None:
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temporary = self.path.with_suffix(".tmp")
                temporary.write_text(
                    json.dumps(self.values, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                temporary.replace(self.path)
            except OSError as error:
                LOGGER.error("Could not save settings at %s: %s", self.path, error)
