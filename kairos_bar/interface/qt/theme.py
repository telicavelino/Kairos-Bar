"""Qt visual system aligned with the primary GTK Kairos Bar interface."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
import sys


@dataclass(frozen=True, slots=True)
class KairosPalette:
    panel: str
    popover: str
    surface: str
    surface_alt: str
    text: str
    muted: str
    accent: str
    accent_text: str
    selected: str
    divider: str
    danger_bg: str
    danger_fg: str
    border: str = "#2F342F"
    paper: str = "#181A18"
    paper_rule: str = "#383D38"


DARK = KairosPalette(
    panel="#000000", popover="#1C1E1C", surface="#252825",
    surface_alt="#2E322E", text="#F2F4EF", muted="#A3A79F",
    accent="#1ED760", accent_text="#000000", selected="#183823",
    divider="#3B403B", danger_bg="#3A1F20", danger_fg="#FF6B6B",
    border="#313531", paper="#181A18", paper_rule="#383D38",
)
WHITE = KairosPalette(
    panel="#F5F6F4", popover="#F5F6F4", surface="#FFFFFF",
    surface_alt="#EAECE9", text="#161916", muted="#5A605A",
    accent="#169C46", accent_text="#FFFFFF", selected="#E1F4E7",
    divider="#D6DBD6", danger_bg="#FADBD8", danger_fg="#B42318",
    border="#D6DBD6", paper="#FFFFFF", paper_rule="#D6DBD6",
)


def palette_for(mode: str) -> KairosPalette:
    return WHITE if str(mode).strip().lower() == "white" else DARK


def resolve_theme_mode(parent=None) -> str:
    """Resolve the active theme mode from parent settings or the app reloader."""
    if parent is not None and hasattr(parent, "settings"):
        value = parent.settings.value("appearance/theme", None)
        if value is not None:
            return str(value)
    try:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        reloader = getattr(app, "_kairos_stylesheet_reloader", None) if app is not None else None
        if reloader is not None and hasattr(reloader, "_mode"):
            return str(reloader._mode)
    except ImportError:
        pass
    return "dark"


def _ensure_theme_icon_urls(p: KairosPalette, mode_key: str) -> dict[str, str]:
    """Write small SVG indicator assets for QSS controls and return POSIX URLs."""
    try:
        from kairos_bar.core.xdg_paths import app_cache_path

        icon_dir = app_cache_path("qt-theme-icons")
        icon_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return {}

    specs = {
        "check": (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" '
            f'viewBox="0 0 24 24" fill="none" stroke="{p.accent_text}" '
            f'stroke-width="3" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="M20 6 9 17l-5-5"/></svg>'
        ),
        "chevron_down": (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" '
            f'viewBox="0 0 24 24" fill="none" stroke="{p.muted}" '
            f'stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="m6 9 6 6 6-6"/></svg>'
        ),
        "chevron_up": (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" '
            f'viewBox="0 0 24 24" fill="none" stroke="{p.muted}" '
            f'stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="m18 15-6-6-6 6"/></svg>'
        ),
    }
    urls: dict[str, str] = {}
    for name, svg in specs.items():
        target = icon_dir / f"{mode_key}-{name}.svg"
        try:
            if not target.is_file() or target.read_text(encoding="utf-8") != svg:
                target.write_text(svg, encoding="utf-8")
            urls[name] = target.resolve().as_posix()
        except OSError:
            continue
    return urls


def build_stylesheet(mode: str = "dark") -> str:
    """Return the same restrained surfaces and interaction colors as Linux."""
    normalized_mode = "white" if str(mode).strip().lower() == "white" else "dark"
    p = palette_for(normalized_mode)
    icons = _ensure_theme_icon_urls(p, normalized_mode)
    check_rule = f"image: url({icons['check']});" if "check" in icons else ""
    chevron_down_rule = f"image: url({icons['chevron_down']}); width: 12px; height: 12px;" if "chevron_down" in icons else ""
    spin_up_rule = f"image: url({icons['chevron_up']}); width: 10px; height: 10px;" if "chevron_up" in icons else ""
    spin_down_rule = f"image: url({icons['chevron_down']}); width: 10px; height: 10px;" if "chevron_down" in icons else ""
    return f"""
    QWidget {{ color: {p.text}; font-family: 'Inter', 'Segoe UI', sans-serif; font-size: 12px; outline: none; }}
    QMainWindow {{ background: transparent; color: {p.text}; }}
    QDialog {{ background: {p.popover}; color: {p.text}; border: 0; }}
    QLabel {{ color: {p.text}; background: transparent; }}
    QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget,
    QTabWidget, QStackedWidget {{ background: {p.popover}; border: 0; }}
    QTextEdit, QPlainTextEdit, QListWidget {{ background: {p.surface_alt}; color: {p.text}; border: 0; border-radius: 8px; padding: 6px; }}
    QListWidget::item {{ padding: 6px 8px; border-radius: 6px; margin: 1px 0; }}
    QListWidget::item:hover {{ background: {p.surface}; }}
    QListWidget::item:selected {{ background: {p.selected}; color: {p.text}; }}
    QTabWidget::pane {{ background: {p.popover}; border: 0; top: -1px; }}
    QTabBar {{ background: transparent; }}
    QTabBar::tab {{ background: transparent; color: {p.muted}; border: 0; padding: 7px 10px; margin: 0 2px; }}
    QTabBar::tab:selected {{ color: {p.accent_text}; background: {p.accent}; border-radius: 6px; font-weight: 650; }}
    QTabBar::tab:hover:!selected {{ color: {p.accent}; background: {p.surface}; border-radius: 6px; }}
    QPushButton {{ color: {p.text}; background: {p.surface}; border: 0; border-radius: 8px; padding: 6px 11px; font-weight: 500; }}
    QPushButton:hover:!disabled {{ color: {p.text}; background: {p.selected}; }}
    QPushButton:pressed {{ color: {p.accent_text}; background: {p.accent}; }}
    QPushButton:disabled {{ color: {p.muted}; background: {p.surface_alt}; }}
    QPushButton[variant="primary"], QPushButton#primaryAction, QPushButton#convertAction {{
        color: {p.accent_text}; background: {p.accent}; border: 0; border-radius: 8px; padding: 7px 14px; font-weight: 650;
    }}
    QPushButton[variant="primary"]:hover:!disabled, QPushButton#primaryAction:hover:!disabled, QPushButton#convertAction:hover:!disabled {{
        background: {p.accent}; color: {p.accent_text};
    }}
    QPushButton[variant="primary"]:disabled, QPushButton#primaryAction:disabled, QPushButton#convertAction:disabled {{
        color: {p.muted}; background: {p.surface_alt};
    }}
    QPushButton[variant="ghost"] {{
        color: {p.muted}; background: transparent; border: 0; border-radius: 8px; padding: 5px 9px;
    }}
    QPushButton[variant="ghost"]:hover:!disabled {{
        color: {p.text}; background: {p.surface};
    }}
    QPushButton[variant="danger"] {{
        color: {p.danger_fg}; background: {p.danger_bg}; border: 0; border-radius: 8px; padding: 6px 11px; font-weight: 600;
    }}
    QPushButton[variant="pill"] {{
        color: {p.text}; background: {p.surface}; border: 1px solid {p.divider}; border-radius: 13px; padding: 4px 10px; font-size: 11px;
    }}
    QPushButton[variant="pill"]:hover:!disabled {{
        background: {p.selected};
    }}
    QPushButton[variant="pill"]:checked {{
        color: {p.accent_text}; background: {p.accent}; font-weight: 650;
    }}
    QLineEdit, QComboBox, QSpinBox, QDateTimeEdit, QTimeEdit {{
        background: {p.surface_alt}; color: {p.text}; border: 1px solid transparent; border-radius: 7px; padding: 5px 8px;
        selection-background-color: {p.accent}; selection-color: {p.accent_text};
    }}
    QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QListWidget:focus,
    QComboBox:focus, QSpinBox:focus, QDateTimeEdit:focus, QTimeEdit:focus {{
        outline: none; border: 1px solid {p.accent};
    }}
    QComboBox, QDateTimeEdit {{ padding-right: 24px; }}
    QComboBox::drop-down, QDateTimeEdit::drop-down {{
        subcontrol-origin: padding; subcontrol-position: top right; width: 22px; border: 0; background: transparent;
    }}
    QComboBox::down-arrow, QDateTimeEdit::down-arrow {{ {chevron_down_rule} }}
    QComboBox QAbstractItemView {{
        background: {p.popover}; color: {p.text}; border: 1px solid {p.divider}; border-radius: 8px; padding: 4px;
        selection-background-color: {p.selected}; selection-color: {p.text}; outline: none;
    }}
    QSpinBox {{ padding-right: 22px; }}
    QSpinBox::up-button {{
        subcontrol-origin: border; subcontrol-position: top right; width: 20px; border: 0; background: transparent; border-top-right-radius: 7px;
    }}
    QSpinBox::down-button {{
        subcontrol-origin: border; subcontrol-position: bottom right; width: 20px; border: 0; background: transparent; border-bottom-right-radius: 7px;
    }}
    QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: {p.surface}; }}
    QSpinBox::up-arrow {{ {spin_up_rule} }}
    QSpinBox::down-arrow {{ {spin_down_rule} }}
    QCheckBox {{ spacing: 8px; color: {p.text}; }}
    QCheckBox::indicator {{
        width: 16px; height: 16px; border: 1px solid {p.divider}; border-radius: 5px; background: {p.surface_alt};
    }}
    QCheckBox::indicator:hover {{ border-color: {p.accent}; }}
    QCheckBox::indicator:checked {{ background: {p.accent}; border-color: {p.accent}; {check_rule} }}
    QCheckBox::indicator:disabled {{ background: {p.surface}; border-color: {p.divider}; }}
    QCheckBox::indicator:checked:disabled {{ background: {p.accent}; border-color: {p.accent}; {check_rule} }}
    QSlider::groove:horizontal {{ height: 4px; background: {p.surface_alt}; border-radius: 2px; }}
    QSlider::sub-page:horizontal {{ background: {p.accent}; border-radius: 2px; }}
    QSlider::handle:horizontal {{ width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; background: #FFFFFF; border: 1px solid {p.divider}; }}
    QProgressBar {{ background: {p.surface_alt}; color: {p.text}; border: 0; border-radius: 4px; min-height: 6px; max-height: 6px; text-align: center; }}
    QProgressBar::chunk {{ background: {p.accent}; border-radius: 4px; }}
    QScrollBar:vertical {{ width: 5px; background: transparent; margin: 4px 1px; }}
    QScrollBar::handle:vertical {{ min-height: 24px; background: {p.divider}; border-radius: 2px; }}
    QScrollBar::handle:vertical:hover {{ background: {p.muted}; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    QToolTip {{ background: {p.surface}; color: {p.text}; border: 1px solid {p.border}; border-radius: 6px; padding: 4px 7px; }}
    QMenu {{ background: {p.popover}; color: {p.text}; border: 1px solid {p.border}; border-radius: 8px; padding: 4px; }}
    QMenu::item {{ padding: 6px 18px; border-radius: 5px; }}
    QMenu::item:selected {{ color: {p.accent_text}; background: {p.accent}; }}
    QGroupBox {{ background: {p.surface}; border: 1px solid {p.divider}; border-radius: 10px; margin-top: 12px; padding: 14px 12px 12px 12px; }}
    QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; left: 10px; padding: 0 6px; color: {p.muted}; font-size: 11px; font-weight: 600; background: {p.popover}; }}
    """


def custom_stylesheet_path() -> Path:
    """Return the editable QSS file in the source tree or beside the frozen app."""
    bundled = Path(__file__).resolve().parent / "styles" / "main.qss"
    if not getattr(sys, "frozen", False):
        return bundled

    editable = Path(sys.executable).resolve().parent / "styles" / "main.qss"
    if not editable.exists():
        editable.parent.mkdir(parents=True, exist_ok=True)
        if bundled.is_file():
            shutil.copy2(bundled, editable)
        else:
            editable.touch()
    return editable


def load_custom_stylesheet(path: Path | None = None) -> str:
    """Read the optional user stylesheet; an empty file is a valid override layer."""
    stylesheet = path or custom_stylesheet_path()
    try:
        return stylesheet.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return ""
    except OSError:
        return ""


class StyleSheetHotReloader:
    """Watch the editable QSS file and apply changes without restarting the app."""

    def __init__(self, application, mode: str = "dark") -> None:
        from PySide6.QtCore import QFileSystemWatcher, QTimer

        self._application = application
        self._mode = mode
        self._path = custom_stylesheet_path()
        self._watcher = QFileSystemWatcher(application)
        self._debounce = QTimer(application)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(180)
        self._debounce.timeout.connect(self.reload)

        self._watcher.fileChanged.connect(self._schedule_reload)
        self._watcher.directoryChanged.connect(self._schedule_reload)
        self._watch_directory()
        self._watch_file()
        self.reload()

    def _watch_directory(self) -> None:
        directory = str(self._path.parent)
        if self._path.parent.is_dir() and directory not in self._watcher.directories():
            self._watcher.addPath(directory)

    def _watch_file(self) -> None:
        filename = str(self._path)
        if self._path.is_file() and filename not in self._watcher.files():
            self._watcher.addPath(filename)

    def _schedule_reload(self, _changed_path: str = "") -> None:
        self._debounce.start()

    def reload(self) -> None:
        self._watch_directory()
        self._watch_file()
        custom = load_custom_stylesheet(self._path)
        self._application.setStyleSheet(build_stylesheet(self._mode) + "\n" + custom)

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        self.reload()


def apply_app_theme(application, mode: str = "dark") -> None:
    """Apply the built-in theme and enable live reload for the editable QSS layer."""
    reloader = getattr(application, "_kairos_stylesheet_reloader", None)
    if reloader is None:
        reloader = StyleSheetHotReloader(application, mode)
        application._kairos_stylesheet_reloader = reloader
    else:
        reloader.set_mode(mode)
