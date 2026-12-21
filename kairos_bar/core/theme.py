"""Global theme management (Dark Mode / White Mode) with offline persistence.

Popovers use solid, opaque backgrounds. The top-level dock window remains
transparent and the panel alone paints the selected background, allowing the
optional Blur my Shell integration to composite a single translucent surface.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
from pathlib import Path

from kairos_bar.core.xdg_paths import app_data_dir

LOGGER = logging.getLogger(__name__)

THEME_DARK = "dark"
THEME_WHITE = "white"
DEFAULT_THEME = THEME_DARK
VALID_THEMES = frozenset({THEME_DARK, THEME_WHITE})


def theme_file() -> Path:
    """Resolve the theme preference file inside ~/.local/share/kairos-bar/."""
    return app_data_dir() / "theme.json"


class ThemeManager:
    """Persist and provide the active global theme (dark or white)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or theme_file()
        self._lock = threading.RLock()
        self._theme = DEFAULT_THEME
        self._preservation_pending = False
        self.load()

    @property
    def theme(self) -> str:
        with self._lock:
            return self._theme

    @property
    def is_dark(self) -> bool:
        return self.theme == THEME_DARK

    def load(self) -> str:
        with self._lock:
            try:
                raw = self.path.read_text(encoding="utf-8")
                data = json.loads(raw)
                if isinstance(data, dict):
                    candidate = str(data.get("theme", "")).strip().lower()
                    if candidate in VALID_THEMES:
                        self._theme = candidate
                        return self._theme
                LOGGER.warning("Invalid theme payload in %s; preserving file and using default", self.path)
                self._preservation_pending = not self._preserve_corrupt_file()
            except FileNotFoundError:
                self._theme = DEFAULT_THEME
            except (OSError, json.JSONDecodeError) as error:
                LOGGER.warning("Could not read theme at %s: %s", self.path, error)
                if isinstance(error, OSError):
                    self._preservation_pending = True
                else:
                    self._preservation_pending = not self._preserve_corrupt_file()
                self._theme = DEFAULT_THEME
            return self._theme

    def set_theme(self, mode: str) -> str:
        normalized = str(mode).strip().lower()
        if normalized not in VALID_THEMES:
            raise ValueError(f"Unsupported theme mode: {mode!r}")
        with self._lock:
            self._theme = normalized
            self.save()
            return self._theme

    def save(self) -> None:
        with self._lock:
            tmp: Path | None = None
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                if self._preservation_pending and self.path.exists():
                    if not self._preserve_corrupt_file():
                        LOGGER.warning("Refusing to overwrite unpreserved theme file %s", self.path)
                        return
                    self._preservation_pending = False
                tmp = self.path.with_name(
                    f".{self.path.name}.tmp.{os.getpid()}.{threading.get_ident()}"
                )
                tmp.write_text(
                    json.dumps({"theme": self._theme}, indent=2) + "\n",
                    encoding="utf-8",
                )
                os.replace(tmp, self.path)
            except OSError as error:
                LOGGER.warning("Could not save theme preference at %s: %s", self.path, error)
            finally:
                if tmp is not None:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass

    def _preserve_corrupt_file(self) -> bool:
        if not self.path.is_file():
            return True
        try:
            for suffix in range(1000):
                backup = self.path.with_name(
                    f"{self.path.name}.corrupt.{time.time_ns()}.{suffix}"
                )
                if backup.exists():
                    continue
                shutil.copy2(self.path, backup)
                return True
            raise FileExistsError("could not allocate a unique theme backup name")
        except OSError as error:
            LOGGER.warning("Could not preserve corrupt theme file %s: %s", self.path, error)
            return False


def build_theme_css(
    mode: str,
    *,
    panel_background: str | None = None,
    panel_text: str | None = None,
    panel_muted: str | None = None,
    popover_background: str | None = None,
) -> str:
    """Build the active GTK palette for the panel and every popover."""
    is_white = mode == THEME_WHITE
    if is_white:
        panel = popover = "#F5F6F4"
        surface = "#FFFFFF"
        surface_alt = "#EAECE9"
        text = "#161916"
        muted = "#5A605A"
        accent = "#169C46"
        accent_text = "#FFFFFF"
        selected = "#E1F4E7"
        bible_surface = "#FFFFFF"
        bible_inner = "#F2F4F2"
        divider = "#D6DBD6"
        danger_bg = "#FADBD8"
        danger_fg = "#B42318"
    else:
        panel = "#000000"
        popover = "#1C1E1C"
        surface = "#252825"
        surface_alt = "#2E322E"
        text = "#F2F4EF"
        muted = "#A3A79F"
        accent = "#1ED760"
        accent_text = "#000000"
        selected = "#183823"
        bible_surface = "#000000"
        bible_inner = "#0D0E0D"
        divider = "#3B403B"
        danger_bg = "#3A1F20"
        danger_fg = "#FF6B6B"

    panel = panel_background or panel
    panel_text = panel_text or text
    panel_muted = panel_muted or muted
    popover_surface = popover_background or popover
    if popover_background:
        bible_surface = popover_background
        bible_inner = "transparent"

    return f"""
/* Keep the dock window independent from desktop GTK theme decorations. */
window.kairos-main-window,
window.kairos-main-window.background {{
    /* The panel is the sole background painter. A second RGBA layer here
       would composite twice and make the Blur my Shell effect look opaque. */
    background-color: transparent;
    background-image: none;
    border: none;
    border-radius: 0;
    box-shadow: none;
    outline: none;
    padding: 0;
    margin: 0;
}}

/* One palette provider owns theme colors and interactive button states. */
.kairos-panel {{
    background-color: {panel};
    background-image: none;
    border: none;
    border-radius: 0;
    box-shadow: none;
    color: {panel_text};
}}
.kairos-panel label,
.kairos-panel image,
.kairos-panel .toolbar-icon,
.kairos-panel .clock {{ color: {panel_text}; }}
.kairos-panel entry {{
    color: {panel_text};
    caret-color: {panel_text};
    background-color: {surface_alt};
    background-image: none;
    border: none;
}}

popover.kairos-preferences-popover > contents,
popover.module-popover > contents,
popover.color-chooser-popover > contents,
popover.kai-popover > contents {{
    min-width: 220px;
}}
popover.kairos-preferences-popover > contents,
popover.module-popover > contents,
popover.color-chooser-popover > contents,
popover.kai-popover > contents,
popover.music-player-popover > contents {{
    background-color: {popover_surface};
    background-image: none;
    color: {text};
    border: none;
}}
popover.kairos-preferences-popover > arrow,
popover.module-popover > arrow,
popover.color-chooser-popover > arrow,
popover.kai-popover > arrow,
popover.music-player-popover > arrow {{
    background-color: {popover_surface};
    background-image: none;
    border: none;
}}

/* Inner roots stay transparent so only the popover surface paints a backdrop. */
.kairos-preferences-window,
.kairos-preferences-window scrolledwindow,
.kairos-preferences-window viewport,
.preferences-content,
.kairos-preferences-popover scrolledwindow.preferences-scroll,
popover.module-popover .popover-content,
popover.module-popover .notes-panel,
popover.module-popover .clipboard-panel,
popover.module-popover .clipboard-panel-topbar,
popover.module-popover .clipboard-panel-settings,
popover.module-popover .holy-touch-panel,
popover.module-popover .launcher-results,
popover.module-popover .launcher-results row,
popover.module-popover scrolledwindow,
popover.module-popover viewport,
popover.color-chooser-popover colorchooser,
popover.color-chooser-popover scrolledwindow.compact-color-chooser,
popover.color-chooser-popover scrolledwindow.compact-color-chooser viewport,
popover.kai-popover box,
popover.kai-popover stack,
popover.music-player-popover .music-player-shell {{
    background-color: transparent;
    background-image: none;
    color: {text};
}}
.kairos-preferences-popover .preferences-content {{ padding: 16px 20px 16px 16px; }}

/* Deliberate component surfaces, without decorative outlines. */
popover.module-popover .clipboard-entry-row,
popover.module-popover .holy-touch-card,
popover.module-popover .tools-result-box,
popover.module-popover .reminder-row,
popover.module-popover .flow-profile-row,
popover.module-popover .flow-edit-box,
popover.module-popover .notes-title-entry,
popover.module-popover .notes-notebook-frame,
popover.module-popover .notes-list-row,
popover.module-popover .notes-confirm-bar,
popover.music-player-popover .music-player-card {{
    background-color: {surface};
    background-image: none;
    color: {text};
    border: none;
}}
popover.module-popover .tools-tab-bar,
popover.module-popover .flow-module-badge,
popover.module-popover .bible-reader-box,
popover.music-player-popover scale trough {{
    background-color: {surface_alt};
    background-image: none;
    color: {text};
    border: none;
}}
popover.module-popover .bible-panel,
popover.bible-popover > contents,
popover.bible-popover > arrow,
popover.bible-popover .popover-content,
popover.bible-popover scrolledwindow,
popover.bible-popover viewport {{
    background-color: {bible_surface};
    background-image: none;
    color: {text};
    border: none;
}}
popover.bible-popover .bible-reader-box {{ background-color: {bible_inner}; }}

.kai-dialog-card {{
    background-color: {popover_surface};
    border: none;
    border-radius: 12px;
    box-shadow: 0 10px 26px rgba(0, 0, 0, 0.28);
    color: {text};
}}
popover.kai-dialog > contents,
popover.kai-dialog > arrow {{
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
}}

popover.kairos-preferences-popover label,
popover.module-popover label,
popover.color-chooser-popover label,
popover.kai-popover label,
popover.music-player-popover label,
popover.kai-dialog label {{ color: {text}; }}
popover.kairos-preferences-popover image,
popover.module-popover image,
popover.color-chooser-popover image,
popover.kai-popover image,
popover.music-player-popover image,
popover.kai-dialog image {{ color: {text}; }}
popover.kairos-preferences-popover .dim-label,
popover.kairos-preferences-popover .dimension-value,
popover.module-popover .dim-label,
popover.module-popover .popover-note,
popover.module-popover .clipboard-entry-time,
popover.module-popover .media-time-label,
popover.music-player-popover .media-time-label {{ color: {muted}; }}
popover.kairos-preferences-popover scrolledwindow.preferences-scroll scrollbar.vertical slider,
popover.module-popover scrolledwindow scrollbar.vertical slider {{
    background-color: {surface_alt};
}}
popover.module-popover .holy-touch-reference,
popover.module-popover .reminder-time-badge,
popover.module-popover .flow-profile-name-active,
popover.module-popover .flow-status {{ color: {accent}; }}
popover.module-popover .clipboard-item-divider,
popover.module-popover .flow-sep {{ background-color: {divider}; }}

popover.kairos-preferences-popover entry,
popover.module-popover entry,
popover.color-chooser-popover entry,
popover.kai-popover entry,
popover.module-popover textview text {{
    background-color: {surface};
    background-image: none;
    color: {text};
    caret-color: {text};
    border: none;
}}
popover.kairos-preferences-popover entry:focus,
popover.module-popover entry:focus,
popover.color-chooser-popover entry:focus,
popover.kai-popover entry:focus,
popover.module-popover textview:focus {{
    box-shadow: inset 0 0 0 2px {accent};
}}
.notes-textview,
.notes-textview text,
.notes-notebook-frame scrolledwindow,
.notes-notebook-frame viewport {{
    background-color: transparent;
    background-image: none;
    color: {text};
    caret-color: {text};
}}
.notes-textview text selection {{ background-color: {accent}; color: {accent_text}; }}

/* Buttons have one normal state, one hover state, and keyboard-visible focus. */
.kairos-panel button.taskbar-control,
.kairos-preferences-window button {{
    color: {panel_text};
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
    transition: color 140ms ease, background-color 140ms ease, opacity 90ms ease-out;
}}
popover.kairos-preferences-popover button,
popover.module-popover button,
popover.color-chooser-popover button,
popover.kai-popover button,
popover.music-player-popover button,
popover.kai-dialog button {{
    color: {text};
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
    transition: color 140ms ease, background-color 140ms ease, opacity 90ms ease-out;
}}
.kairos-preferences-window button:active,
popover.kairos-preferences-popover button:active,
popover.module-popover button:active,
popover.color-chooser-popover button:active,
popover.kai-popover button:active,
popover.music-player-popover button:active,
popover.kai-dialog button:active {{
    color: {accent_text};
    background-color: {accent};
}}
/* A brief opacity dip gives every button a tactile press without moving layout. */
.kairos-panel button:active,
.kairos-preferences-window button:active,
popover.kairos-preferences-popover button:active,
popover.module-popover button:active,
popover.color-chooser-popover button:active,
popover.kai-popover button:active,
popover.music-player-popover button:active,
popover.kai-dialog button:active {{
    opacity: 0.76;
}}
.kairos-preferences-window button:checked,
popover.kairos-preferences-popover button:checked,
popover.module-popover button:checked,
popover.color-chooser-popover button:checked,
popover.kai-popover button:checked,
popover.music-player-popover button:checked,
popover.kai-dialog button:checked,
.notes-list-row-active {{
    color: {text};
    background-color: {selected};
}}
.kairos-panel button.taskbar-control:active,
.kairos-panel button.taskbar-control:checked,
.kairos-panel button.taskbar-control:hover {{
    color: {panel_text};
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
}}
.kairos-panel button.taskbar-control:focus-visible,
.kairos-preferences-window button:focus-visible,
popover button:focus-visible {{
    outline: 2px solid {accent};
    outline-offset: 2px;
}}
.kairos-panel entry:focus-visible,
popover entry:focus-visible {{ outline: 2px solid {accent}; outline-offset: 1px; }}
.kairos-preferences-popover switch:checked {{ background-color: {surface_alt}; }}
.kairos-preferences-popover switch:checked slider {{ background-color: {accent}; }}
.kairos-panel button.taskbar-control:disabled {{ color: {panel_muted}; }}
popover.kairos-preferences-popover button:disabled,
popover.module-popover button:disabled,
popover.color-chooser-popover button:disabled,
popover.kai-popover button:disabled,
popover.music-player-popover button:disabled,
popover.kai-dialog button:disabled {{ color: {muted}; }}

popover.module-popover button.suggested-action,
popover.kairos-preferences-popover button.suggested-action {{
    color: {accent_text};
    background-color: {accent};
    font-weight: 700;
}}
popover.module-popover button.tools-tab-btn:not(:checked),
popover.module-popover button.tools-tab-btn:not(:checked):hover {{
    color: {text};
    background-color: transparent;
    background-image: none;
}}
popover.module-popover button.tools-tab-btn:checked,
popover.module-popover button.tools-tab-btn:checked:hover {{
    color: #000000;
    background-color: {accent};
    background-image: none;
    font-weight: 700;
}}
popover.module-popover button.tools-tab-btn:checked label,
popover.module-popover button.tools-tab-btn:checked:hover label {{
    color: #000000;
}}

/* Converter: white by default; green hover with permanently black text. */
popover.kai-popover button.convert-action-button,
popover.kai-popover button.convert-action-button:disabled,
popover.kai-popover button.convert-action-button:active,
popover.kai-popover button.convert-action-button:focus {{
    color: #000000;
    background-color: #FFFFFF;
    background-image: none;
    border: 1px solid #FFFFFF;
    box-shadow: none;
}}
popover.kai-popover button.convert-action-button label {{
    color: #000000;
}}
popover.kai-popover button.convert-action-button:not(:disabled):hover {{
    color: #000000;
    background-color: {accent};
    background-image: none;
    border: 1px solid {accent};
    box-shadow: none;
}}
popover.kai-popover button.convert-action-button:not(:disabled):hover label {{
    color: #000000;
}}

/* Format choices only change appearance when selected, never on hover. */
popover.kai-popover button.format-option-button,
popover.kai-popover button.format-option-button:hover,
popover.kai-popover button.format-option-button:active {{
    color: {text};
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
}}
popover.kai-popover button.format-option-button:checked,
popover.kai-popover button.format-option-button:checked:hover,
popover.kai-popover button.format-option-button:checked:active {{
    color: #000000;
    background-color: {accent};
    background-image: none;
    border: none;
    box-shadow: none;
}}
popover.kai-popover button.format-option-button:checked label,
popover.kai-popover button.format-option-button:checked:hover label {{
    color: #000000;
}}
button.theme-toggle-btn:checked {{
    color: {accent_text};
    background-color: {accent};
    font-weight: 700;
}}
popover.module-popover .tools-tab-bar {{
    background-color: {surface_alt};
    background-image: none;
    border: none;
    border-radius: 10px;
}}
popover.module-popover .tools-tab-indicator {{
    background-color: {accent};
    background-image: none;
    border: none;
    border-radius: 8px;
}}
popover.module-popover button.flow-apply-active,
popover.module-popover button.bible-grid-btn-active,
popover.module-popover button.clipboard-pinned {{
    color: {accent};
    background-color: {selected};
}}
popover.module-popover .notes-list-row:hover,
popover.module-popover .launcher-results row:hover {{
    color: {accent_text};
    background-color: {accent};
}}
popover.module-popover .notes-list-row:hover label {{
    color: {accent_text};
}}
popover.module-popover .clipboard-entry-row:hover,
popover.module-popover .clipboard-entry-row.clipboard-entry-hover,
popover.module-popover .clipboard-entry-hover-target:hover,
popover.module-popover .clipboard-entry-hover-target.clipboard-entry-hover {{
    color: {accent_text};
    background-color: {accent};
    background-image: none;
}}
popover.module-popover .clipboard-entry-row:hover .clipboard-entry-text,
popover.module-popover .clipboard-entry-row:hover .clipboard-entry-time,
popover.module-popover .clipboard-entry-row:hover image,
popover.module-popover .clipboard-entry-row:hover button.clipboard-icon-btn image,
popover.module-popover .clipboard-entry-row.clipboard-entry-hover .clipboard-entry-text,
popover.module-popover .clipboard-entry-row.clipboard-entry-hover .clipboard-entry-time,
popover.module-popover .clipboard-entry-row.clipboard-entry-hover image {{
    color: {accent_text};
}}

popover.music-player-popover .music-player-controls button,
popover.music-player-popover .music-player-footer button {{
    background-color: {surface_alt};
    color: {text};
    border-radius: 50%;
}}
popover.music-player-popover .music-player-controls button.music-player-play-button {{
    background-color: #FFFFFF;
    color: #000000;
    border-radius: 50%;
}}
popover.music-player-popover .music-player-controls button.music-player-play-button image {{
    color: #000000;
}}
popover.music-player-popover .music-player-controls button.music-player-play-button:hover {{
    background-color: {accent};
    color: #FFFFFF;
}}
popover.music-player-popover .music-player-controls button.music-player-play-button:hover image {{
    color: #FFFFFF;
}}
popover.music-player-popover .music-player-progress scale trough {{
    background-color: {surface_alt};
    background-image: none;
    border: none;
    transition: none;
}}
popover.music-player-popover .music-player-progress scale trough highlight {{
    background-color: {muted};
    background-image: none;
    transition: none;
}}
popover.music-player-popover .music-player-progress scale:hover trough highlight {{
    background-color: {accent};
}}
popover.music-player-popover .music-player-progress scale trough > slider {{
    background-color: {text};
    background-image: none;
    border: none;
    transition: none;
}}
popover.module-popover .flow-circle-indicator {{
    border-color: {muted};
}}
popover.module-popover button.flow-apply-btn.flow-apply-active .flow-circle-indicator {{
    background-color: {accent};
    border-color: {accent};
}}
popover.module-popover .clipboard-pinned-badge {{ color: {accent}; }}
popover.kai-dialog .kai-dialog-source {{ background-color: {surface_alt}; }}
popover.kai-popover .kai-dialog-brand {{ color: {accent}; }}
popover.module-popover .timer-progress-ring {{ color: {accent}; }}
popover.module-popover .player-toggle-control.active-player-state {{ color: {accent}; }}
popover.kairos-preferences-popover .prefs-sliders-grid scale > trough {{
    background-color: {surface_alt};
    background-image: none;
    border: none;
    min-height: 4px;
    border-radius: 999px;
}}
popover.kairos-preferences-popover .prefs-sliders-grid scale > trough > highlight {{
    background-color: {accent};
    background-image: none;
    border-radius: 999px;
}}
popover.kairos-preferences-popover .prefs-sliders-grid scale > trough > slider {{
    background-color: #FFFFFF;
    background-image: none;
    border: none;
    border-radius: 50%;
}}

/* Taskbar hover changes only the icon; keep the button surface untouched. */
.kairos-panel button.taskbar-control:not(:disabled):hover image.toolbar-icon {{
    color: {accent};
}}
.kairos-panel button.taskbar-control.popover-open image.toolbar-icon {{
    color: {accent};
}}
/* Preferences keeps its gear glyph stable while its popover is open. */
.kairos-panel button.preferences-anchor.popover-open image.toolbar-icon {{
    color: {panel_text};
}}
.kairos-panel button.preferences-anchor.popover-open:not(:disabled):hover image.toolbar-icon,
.kairos-panel button.preferences-anchor.popover-open:active image.toolbar-icon {{
    color: {panel_text};
}}

/* Never let desktop-theme focus rings become square green button frames. */
.kairos-panel button.taskbar-control:focus,
.kairos-panel button.taskbar-control:focus-visible {{
    outline: none;
    outline-offset: 0;
    border: none;
    box-shadow: none;
    background-color: transparent;
    background-image: none;
}}

/* Popover controls retain their green filled hover, with black/contrast inner text & icons. */
popover.kairos-preferences-popover button:not(.settings-quit-button):not(.settings-close-button):not(.reset-background-color-button):not(.color-swatch-btn):not(:disabled):hover,
popover.module-popover button:not(.tools-tab-btn):not(.convert-action-button):not(.format-option-button):not(.flow-apply-btn):not(.flow-del-btn):not(.clipboard-delete-btn):not(.music-player-play-button):not(:disabled):hover,
popover.color-chooser-popover button:not(:disabled):hover,
popover.kai-popover button:not(.popover-close-button):not(.convert-action-button):not(:disabled):hover,
popover.music-player-popover button:not(.music-player-play-button):not(:disabled):hover,
popover.kai-dialog button:not(:disabled):hover {{
    color: {accent_text};
    background-color: {accent};
    background-image: none;
    border: none;
}}
popover.kairos-preferences-popover button:not(.settings-quit-button):not(.settings-close-button):not(.reset-background-color-button):not(.color-swatch-btn):hover image,
popover.kairos-preferences-popover button:not(.settings-quit-button):not(.settings-close-button):not(.reset-background-color-button):not(.color-swatch-btn):hover label,
popover.module-popover button:not(.tools-tab-btn):not(.convert-action-button):not(.format-option-button):not(.flow-apply-btn):not(.flow-del-btn):not(.clipboard-delete-btn):not(.music-player-play-button):hover image,
popover.module-popover button:not(.tools-tab-btn):not(.convert-action-button):not(.format-option-button):not(.flow-apply-btn):not(.flow-del-btn):not(.clipboard-delete-btn):not(.music-player-play-button):hover label,
popover.color-chooser-popover button:hover image,
popover.color-chooser-popover button:hover label,
popover.kai-popover button:not(.popover-close-button):not(.convert-action-button):hover image,
popover.kai-popover button:not(.popover-close-button):not(.convert-action-button):hover label,
popover.music-player-popover button:not(.music-player-play-button):hover image,
popover.kai-dialog button:hover image,
popover.kai-dialog button:hover label,
popover button.suggested-action image,
popover button.suggested-action label,
popover button.theme-toggle-btn:checked image,
popover button.theme-toggle-btn:checked label,
popover button:not(.tools-tab-btn):active image,
popover button:not(.tools-tab-btn):active label {{
    color: {accent_text};
}}

popover.kairos-preferences-popover button.settings-quit-button:hover,
popover.kairos-preferences-popover button.settings-quit-button:hover image {{
    color: {danger_fg};
    background-color: transparent;
}}

/* These controls follow the Kairos rule: only the Lucide icon changes on hover. */
popover.kairos-preferences-popover button.settings-close-button,
popover.kairos-preferences-popover button.reset-background-color-button,
popover.kai-popover button.popover-close-button {{
    color: {text};
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
}}
popover.kairos-preferences-popover button.settings-close-button:hover,
popover.kairos-preferences-popover button.reset-background-color-button:hover,
popover.kai-popover button.popover-close-button:hover {{
    color: {accent};
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
}}
popover.kairos-preferences-popover button.settings-close-button:hover image,
popover.kairos-preferences-popover button.reset-background-color-button:hover image,
popover.kai-popover button.popover-close-button:hover image {{
    color: {accent};
}}
/* Give Kai's flat close control explicit priority over GTK theme hover styling. */
popover.kai-popover button.flat.popover-close-button,
popover.kai-popover button.flat.popover-close-button:hover,
popover.kai-popover button.flat.popover-close-button:active {{
    color: {text};
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
}}
popover.kai-popover button.flat.popover-close-button:hover image {{
    color: {accent};
}}
popover.kairos-preferences-popover button.color-swatch-btn:hover {{
    background-color: transparent;
    box-shadow: inset 0 0 0 1.5px {accent};
}}
popover.module-popover button.flow-del-btn:hover,
popover.module-popover button.flow-del-btn:hover image,
popover.module-popover button.clipboard-delete-btn:hover,
popover.module-popover button.clipboard-delete-btn:hover image {{
    color: {danger_fg};
    background-color: {danger_bg};
}}
popover.module-popover button.flow-apply-btn:hover {{
    background-color: {selected};
}}
popover.module-popover button.flow-apply-btn:hover .flow-circle-indicator {{
    border-color: {accent};
}}

/* ── macOS-inspired Motion System (non-Kai) ──────────────────────────────── */
.kairos-panel.kairos-panel-animated {{
    opacity: 1;
    transform: translateY(0);
    transition: opacity 260ms cubic-bezier(0.22, 1.0, 0.36, 1.0),
                transform 260ms cubic-bezier(0.22, 1.0, 0.36, 1.0),
                background-color 180ms cubic-bezier(0.25, 0.1, 0.25, 1.0);
}}
.kairos-panel.kairos-panel-entering-bottom {{
    opacity: 0;
    transform: translateY(8px);
}}
.kairos-panel.kairos-panel-entering-top {{
    opacity: 0;
    transform: translateY(-8px);
}}

.kairos-panel button.taskbar-control image.toolbar-icon {{
    transition: color 140ms cubic-bezier(0.22, 1.0, 0.36, 1.0),
                transform 160ms cubic-bezier(0.22, 1.0, 0.36, 1.0),
                opacity 110ms ease-out;
}}
.kairos-panel button.taskbar-control:not(:disabled):hover image.toolbar-icon {{
    transform: scale(1.08) translateY(-1px);
}}
.kairos-panel button.taskbar-control:not(:disabled):active image.toolbar-icon {{
    transform: scale(0.94);
}}

popover.kairos-animated-popover > contents {{
    opacity: 1;
    transform: translateY(0) scale(1);
    transition: opacity 190ms cubic-bezier(0.22, 1.0, 0.36, 1.0),
                transform 190ms cubic-bezier(0.22, 1.0, 0.36, 1.0);
}}
popover.kairos-animated-popover > arrow {{
    opacity: 1;
    transform: translateY(0);
    transition: opacity 140ms cubic-bezier(0.22, 1.0, 0.36, 1.0),
                transform 190ms cubic-bezier(0.22, 1.0, 0.36, 1.0);
}}
popover.kairos-animated-popover.kairos-origin-bottom > contents {{
    transform-origin: 50% 100%;
}}
popover.kairos-animated-popover.kairos-origin-top > contents {{
    transform-origin: 50% 0%;
}}
popover.kairos-animated-popover.kairos-origin-bottom.kairos-popover-entering > contents {{
    opacity: 0;
    transform: translateY(4px) scale(0.97);
}}
popover.kairos-animated-popover.kairos-origin-bottom.kairos-popover-entering > arrow {{
    opacity: 0;
    transform: translateY(4px);
}}
popover.kairos-animated-popover.kairos-origin-top.kairos-popover-entering > contents {{
    opacity: 0;
    transform: translateY(-4px) scale(0.97);
}}
popover.kairos-animated-popover.kairos-origin-top.kairos-popover-entering > arrow {{
    opacity: 0;
    transform: translateY(-4px);
}}
popover.kairos-animated-popover.kairos-popover-closing > contents {{
    opacity: 0;
    transition: opacity 140ms cubic-bezier(0.32, 0.0, 0.67, 0.0),
                transform 140ms cubic-bezier(0.32, 0.0, 0.67, 0.0);
}}
popover.kairos-animated-popover.kairos-popover-closing > arrow {{
    opacity: 0;
    transition: opacity 100ms cubic-bezier(0.32, 0.0, 0.67, 0.0),
                transform 140ms cubic-bezier(0.32, 0.0, 0.67, 0.0);
}}
popover.kairos-animated-popover.kairos-origin-bottom.kairos-popover-closing > contents {{
    transform: translateY(4px) scale(0.97);
}}
popover.kairos-animated-popover.kairos-origin-bottom.kairos-popover-closing > arrow {{
    transform: translateY(4px);
}}
popover.kairos-animated-popover.kairos-origin-top.kairos-popover-closing > contents {{
    transform: translateY(-4px) scale(0.97);
}}
popover.kairos-animated-popover.kairos-origin-top.kairos-popover-closing > arrow {{
    transform: translateY(-4px);
}}

popover.kairos-preferences-popover switch,
popover.module-popover switch {{
    transition: background-color 160ms cubic-bezier(0.22, 1.0, 0.36, 1.0);
}}
popover.kairos-preferences-popover switch > slider,
popover.module-popover switch > slider {{
    transition: background-color 160ms cubic-bezier(0.22, 1.0, 0.36, 1.0),
                transform 160ms cubic-bezier(0.22, 1.0, 0.36, 1.0);
}}
popover.kairos-preferences-popover scale > trough > slider,
popover.module-popover scale > trough > slider {{
    transition: background-color 120ms ease,
                transform 120ms cubic-bezier(0.22, 1.0, 0.36, 1.0);
}}
popover.kairos-preferences-popover scale:hover > trough > slider,
popover.module-popover scale:hover > trough > slider {{
    transform: scale(1.12);
}}
popover.module-popover .clipboard-entry-row,
popover.module-popover .notes-list-row,
popover.module-popover .flow-profile-row,
popover.module-popover .reminder-row,
popover.module-popover .holy-touch-card {{
    transition: background-color 140ms cubic-bezier(0.22, 1.0, 0.36, 1.0),
                color 140ms cubic-bezier(0.22, 1.0, 0.36, 1.0);
}}
"""
