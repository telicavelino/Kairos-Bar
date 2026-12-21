"""Main adaptive bar window and its small, anchored popovers."""

from datetime import datetime
import logging
import re
import time
from urllib.parse import quote_plus

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk

from kairos_bar.core.settings import Settings
from kairos_bar.core.blur_my_shell import BlurMyShellIntegration
from kairos_bar.core.kai_messages import KaiMessage, KaiMessageQueue
from kairos_bar.core.clipboard import ClipboardHistory
from kairos_bar.core.mpris import MprisPlayer
from kairos_bar.core.motion import (
    animate_panel_entrance,
    attach_popover_motion,
    configure_revealer,
    install_popover_switch_passthrough,
    is_popover_open,
    popdown_popover,
    popup_popover,
    track_popover_autohide_close,
)
from kairos_bar.core.notes import NotesStore
from kairos_bar.core.screen_color_picker import ScreenColorPicker
from kairos_bar.core.timer import TimerService
from kairos_bar.core.theme import (
    THEME_DARK,
    THEME_WHITE,
    ThemeManager,
    build_theme_css,
)
from kairos_bar.core.window_manager import (
    BAR_HEIGHT,
    MAX_BAR_HEIGHT,
    MAX_BAR_WIDTH_PERCENT,
    MIN_BAR_HEIGHT,
    MIN_BAR_WIDTH_PERCENT,
    WindowManager,
)
from kairos_bar.interface.bar.kai import KaiConfig, KaiWidget
from kairos_bar.interface.bar.kai_dialog import KaiDialog
from kairos_bar.interface.bar.kai_chat_window import KaiChatWindow, chat_surface_background
from kairos_bar.interface.bar.kai_popover import KaiPopover
from kairos_bar.interface.bar.window_opacity import (
    Surface,
    build_window_opacity_css,
    clamp_percent,
    selectors_painted_with,
)
from kairos_bar.interface.popover_state import track_popover_anchor_state

# Sliders apply instantly but only touch the disk once the value has settled:
# Settings.save() is an atomic write with two fsyncs (~6 ms) and a dragged slider
# fires dozens of value-changed events per second.
SETTINGS_FLUSH_DELAY_MS = 300

MODULES = {
    "launcher": ("search-symbolic", "Pesquisa rápida"),
    "clipboard": ("clipboard-symbolic", "Clipboard"),
    "media": ("music-symbolic", "Media Player"),
    "color_picker": ("kairos-pipette-symbolic", "Color Picker"),
    "timer": ("kairos-timer-symbolic", "Timer"),
    "reminders": ("bell-symbolic", "Reminders"),
    "tools": ("wrench-symbolic", "Ferramentas"),
    "kairos_flow": ("flower-symbolic", "Kairos Flow"),
    "holy_touch": ("holy-touch-symbolic", "Holy Touch"),
    "bible": ("bible-symbolic", "Bíblia"),
    "notes": ("notebook-pen-symbolic", "Notas"),
}
LOGGER = logging.getLogger(__name__)
POSITIONS = ("top", "bottom")
POSITION_LABELS = ("Topo", "Base")
DEFAULT_BACKGROUND_COLOR = "#000000"
MIN_ICON_SIZE = 12
MAX_ICON_SIZE = 64
ICON_VERTICAL_INSETS = 8


def normalize_rgba_color(value: str) -> str | None:
    """Normalize #RRGGBB, #RRGGBBAA, or CSS rgb()/rgba() color input."""
    candidate = value.strip()
    if re.fullmatch(r"#?[0-9a-fA-F]{6}", candidate):
        candidate = candidate.removeprefix("#")
        return f"#{candidate.upper()}"
    if re.fullmatch(r"#?[0-9a-fA-F]{8}", candidate):
        candidate = candidate.removeprefix("#")
        red, green, blue, alpha = (
            int(candidate[index : index + 2], 16) for index in (0, 2, 4, 6)
        )
        return _rgba_string(red, green, blue, alpha / 255)

    match = re.fullmatch(
        r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})"
        r"(?:\s*,\s*(0(?:\.\d+)?|1(?:\.0+)?))?\s*\)",
        candidate,
        re.IGNORECASE,
    )
    if match:
        red, green, blue = (int(match.group(index)) for index in (1, 2, 3))
        alpha = float(match.group(4)) if match.group(4) is not None else 1.0
        if max(red, green, blue) <= 255:
            return _rgba_string(red, green, blue, alpha)
    return None


def _rgba_string(red: int, green: int, blue: int, alpha: float) -> str:
    if alpha >= 1:
        return f"#{red:02X}{green:02X}{blue:02X}"
    return f"rgba({red}, {green}, {blue}, {alpha:.3f})"


def _color_foreground(color: Gdk.RGBA) -> tuple[str, str]:
    luminance = (
        0.2126 * color.red + 0.7152 * color.green + 0.0722 * color.blue
    ) * color.alpha
    if luminance > 0.5:
        return "#202520", "#646a65"
    return "#F2F4EF", "#A3A79F"


def _enable_entry_focus(entry: Gtk.Entry, *, select_all: bool = False) -> None:
    """Activate the dock on pointer input, then focus/select after GTK handles it."""
    def focus_entry() -> None:
        root = entry.get_root()
        if isinstance(root, Gtk.Window):
            root.present()
            root.set_focus(entry)
        entry.grab_focus()

    def select_after_event() -> bool:
        focus_entry()
        if select_all and entry.has_focus():
            entry.select_region(0, -1)
        return GLib.SOURCE_REMOVE

    focus = Gtk.EventControllerFocus()
    focus.connect(
        "enter",
        lambda *_args: GLib.idle_add(select_after_event)
        if select_all
        else focus_entry(),
    )
    entry.add_controller(focus)

    click = Gtk.GestureClick()
    click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

    def on_pressed(_gesture, _presses, _x, _y) -> None:
        focus_entry()

    def on_released(_gesture, _presses, _x, _y) -> None:
        if select_all:
            GLib.idle_add(select_after_event)

    click.connect("pressed", on_pressed)
    click.connect("released", on_released)
    entry.add_controller(click)


class KairosBarWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application, settings: Settings) -> None:
        super().__init__(application=app, title="")
        self.settings = settings
        self.theme_manager = ThemeManager()
        self.notes_store = NotesStore()
        self._active_notes_controller = None
        self.timer_service = TimerService(settings, app)
        self.clipboard_history = ClipboardHistory(settings)
        self.media_player = None
        try:
            self.media_player = MprisPlayer()
        except GLib.Error:
            pass
        self.add_css_class("kairos-main-window")
        # The Tahoe GTK theme styles every window with padding and rounded
        # corners. Keep those rules off the dock without changing popovers.
        self._window_isolation_css = Gtk.CssProvider()
        self._window_isolation_css.load_from_data(
            b"""
            window.kairos-main-window,
            window.kairos-main-window.background {
                background-color: transparent;
                background-image: none;
                padding: 0;
                margin: 0;
                border: none;
                border-radius: 0;
                box-shadow: none;
                outline: none;
            }
            .kairos-main-window .kairos-panel {
                border: none;
                border-radius: 0;
                box-shadow: none;
            }
            """
        )
        Gtk.StyleContext.add_provider_for_display(
            self.get_display(),
            self._window_isolation_css,
            Gtk.STYLE_PROVIDER_PRIORITY_USER + 1,
        )
        self.window_manager = WindowManager(self)
        self._toolbar_icons: list[Gtk.Image] = []
        self._media_control_icons: list[Gtk.Image] = []
        self._search_revealer: Gtk.Revealer | None = None
        self._dimension_value_labels: dict[str, Gtk.Label] = {}
        self._dimension_scales: dict[str, Gtk.Scale] = {}
        self._movement_geometry_source = 0
        self._movement_geometry_retries = 0
        self._movement_surface = None
        self._movement_geometry_signature = None
        self._movement_geometry_candidate = None
        self._movement_geometry_stable_count = 0
        self._clock_source_id = 0
        self._fullscreen_poll_last_at = 0.0
        self._media_poll_source_id = 0
        self._work_area_poll_source_id = 0
        self._shutdown = False
        # Initialize before importing extension preferences; startup sync may schedule a flush.
        self._settings_flush_source = 0
        self._blur_my_shell = BlurMyShellIntegration()
        self._blur_my_shell_active = self._blur_my_shell.is_active()
        # On first launch with the extension already active, import its last
        # popover choices. If it starts later, the live app preferences win.
        self._blur_sync_initialized = not self._blur_my_shell_active
        self._blur_bar_enabled_in_ext = True
        self._blur_popovers_enabled_in_ext = True
        self._refresh_blur_extension_status()
        self._blur_signal_sub_id = self._blur_my_shell.subscribe_config_changed(
            self._on_blur_extension_config_changed
        )
        self._blur_my_shell_poll_source_id = 0
        self._media_text_css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            self.get_display(),
            self._media_text_css,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 2,
        )
        self._theme_css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            self.get_display(),
            self._theme_css,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 3,
        )
        # Tiny provider holding only the window-background opacity override, so a
        # live slider never rebuilds or reloads the whole theme.
        self._opacity_css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            self.get_display(),
            self._opacity_css,
            Gtk.STYLE_PROVIDER_PRIORITY_USER + 2,
        )
        self._opacity_surfaces: tuple[Surface, ...] = ()
        self.set_resizable(False)
        self.set_decorated(False)
        self.set_deletable(False)
        # Keep window contents at full opacity; the panel color is configured in CSS.
        self.set_opacity(1.0)

        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        root.add_css_class("kairos-panel")
        root.set_hexpand(True)
        root.set_margin_top(0)
        root.set_margin_bottom(0)
        root.set_margin_start(0)
        root.set_margin_end(0)

        visible_modules = set(self.settings.get("visible_modules", []))
        self._module_widgets: dict[str, Gtk.Widget] = {}
        for module, (icon, tooltip) in MODULES.items():
            if module == "launcher":
                widget = self._build_search_toolbar()
            elif module == "media":
                widget = self._build_media_toolbar(icon)
            elif module == "color_picker":
                widget = self._build_color_picker_toolbar(tooltip)
            else:
                widget = self._icon_button(icon, tooltip)
                widget.connect(
                    "clicked", self._show_module_popup, module, tooltip
                )
            widget.set_visible(module in visible_modules)
            self._module_widgets[module] = widget
            root.append(widget)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        root.append(spacer)

        self.clock = Gtk.Label()
        self.clock.add_css_class("clock")
        self.clock.set_visible(bool(self.settings.get("show_clock", True)))
        root.append(self.clock)

        settings_button = self._icon_button("cog-symbolic", "Configurações")
        settings_button.add_css_class("preferences-anchor")
        settings_button.connect("clicked", self._toggle_preferences_window)
        root.append(settings_button)

        self._preferences_window = self._build_preferences_window(settings_button)
        self._settings_button = settings_button

        self._panel_root = root
        initial_height = self._read_bounded_setting(
            "bar_height", MIN_BAR_HEIGHT, MAX_BAR_HEIGHT, 2
        )
        self.kai = KaiWidget(
            config=self._read_kai_config(), bar_height=initial_height
        )
        self.kai_widget = self.kai
        self._restore_active_flow_kai_behavior()

        # Criar o popover e ligá-lo ao KaiWidget
        bar_position = str(self.settings.get("position", "bottom"))
        self._kai_popover = KaiPopover(kai_widget=self.kai, bar_position=bar_position)
        self.kai.popover = self._kai_popover
        self._kai_message_queue = KaiMessageQueue()
        self._kai_dialog = KaiDialog(
            self.kai,
            self._kai_message_queue,
            bar_position=bar_position,
            is_available=self._kai_message_ui_available,
            on_action=self._on_kai_message_action,
        )
        track_popover_autohide_close(self._kai_popover)
        track_popover_autohide_close(self._kai_dialog)
        self.kai.set_message_handler(self.present_kai_message)
        self._kai_chat_window: KaiChatWindow | None = None
        self.kai.set_chat_handler(self._open_kai_chat)
        self.kai.set_autonomous_movement_guard(
            self._kai_autonomous_movement_available
        )

        overlay = Gtk.Overlay()
        overlay.set_child(root)
        overlay.add_overlay(self.kai)
        overlay.set_measure_overlay(self.kai, False)
        # Capture clicks at the overlay level: the bar surface can otherwise
        # win GTK hit-testing over Kai's transparent drawing area.
        kai_click = Gtk.GestureClick()
        kai_click.set_button(Gdk.BUTTON_PRIMARY)
        kai_click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        kai_click.connect("pressed", self._on_overlay_kai_click_pressed)
        kai_click.connect("released", self._on_overlay_kai_click_released)
        overlay.add_controller(kai_click)
        self._overlay = overlay
        self.set_child(overlay)
        install_popover_switch_passthrough(self)
        self.connect(
            "map",
            lambda _w: animate_panel_entrance(
                root, str(self.settings.get("position", "bottom"))
            ),
        )
        self.kai.attach_drop_targets(overlay)
        self._connect_movement_geometry_signals(root)
        root.connect("notify::scale-factor", self._on_movement_geometry_changed)
        self.connect("notify::scale-factor", self._on_movement_geometry_changed)
        self.connect("realize", self._on_window_realized_for_movement)
        self.connect("map", self._on_window_mapped_for_movement)
        self.get_display().get_monitors().connect(
            "items-changed", self._on_monitors_changed
        )

        self.connect("close-request", self._on_window_close_request)
        # Apply the saved theme and its panel color through one palette provider.
        self._apply_theme(self.theme_manager.theme, persist=False)
        self._blur_my_shell_poll_source_id = GLib.timeout_add_seconds(4, self._poll_blur_my_shell)
        self._update_clock()
        self.apply_dimensions()
        # EWMH work-area hints can settle after the panel is first mapped.
        if self.window_manager.supports_x11():
            self._work_area_poll_source_id = GLib.timeout_add_seconds(
                3, self._poll_work_area_position
            )
        self._clock_source_id = GLib.timeout_add_seconds(1, self._update_clock)
        if self.media_player is not None:
            self._media_poll_source_id = GLib.timeout_add_seconds(
                1, self._poll_media_position
            )

    def _refresh_blur_extension_status(self) -> bool:
        """Read per-target enabled flags from the extension without overwriting them."""
        if not self._blur_my_shell_active:
            return False
        status = self._blur_my_shell.get_status()
        if not status:
            return False
        bar_enabled = bool(status.get("bar", {}).get("enabled", True))
        popovers_enabled = bool(status.get("popovers", {}).get("enabled", True))
        changed = (
            bar_enabled != self._blur_bar_enabled_in_ext
            or popovers_enabled != self._blur_popovers_enabled_in_ext
        )
        self._blur_bar_enabled_in_ext = bar_enabled
        self._blur_popovers_enabled_in_ext = popovers_enabled
        if not self._blur_sync_initialized:
            popover_config = status.get("popovers", {})
            if isinstance(popover_config, dict) and popover_config.get("tintConfigured"):
                self._sync_popover_preferences_from_extension(status)
            self._blur_sync_initialized = True
        return changed

    def _on_blur_extension_config_changed(self, status: dict) -> None:
        if self._shutdown:
            return
        bar_enabled = bool(status.get("bar", {}).get("enabled", True))
        popovers_enabled = bool(status.get("popovers", {}).get("enabled", True))
        self._blur_my_shell_active = True
        self._blur_bar_enabled_in_ext = bar_enabled
        self._blur_popovers_enabled_in_ext = popovers_enabled
        self._sync_popover_preferences_from_extension(status)
        self._sync_blur_my_shell_controls()
        self._apply_theme(self.theme_manager.theme, persist=False)

    def _poll_blur_my_shell(self) -> bool:
        if self._shutdown:
            self._blur_my_shell_poll_source_id = 0
            return GLib.SOURCE_REMOVE
        active = self._blur_my_shell.is_active()
        status_changed = active != self._blur_my_shell_active
        self._blur_my_shell_active = active
        if active and self._refresh_blur_extension_status():
            status_changed = True
        if status_changed:
            self._sync_blur_my_shell_controls()
            self._apply_theme(self.theme_manager.theme, persist=False)
        return GLib.SOURCE_CONTINUE

    def _poll_work_area_position(self) -> bool:
        if self._shutdown or not self.get_realized():
            self._work_area_poll_source_id = 0
            return GLib.SOURCE_REMOVE
        if self.window_manager.supports_x11():
            self.window_manager.configure_dock(
                str(self.settings.get("position", "bottom")),
                width_percent=self._read_bounded_setting(
                    "bar_width_percent",
                    MIN_BAR_WIDTH_PERCENT,
                    MAX_BAR_WIDTH_PERCENT,
                    5,
                ),
                height=self._read_bounded_setting(
                    "bar_height", MIN_BAR_HEIGHT, MAX_BAR_HEIGHT, 2
                ),
                minimum_width=self._minimum_content_width(),
            )
        return GLib.SOURCE_CONTINUE

    def _on_window_mapped_for_movement(self, _window) -> None:
        self._connect_surface_layout_signal()
        self._schedule_movement_geometry()

    def _on_window_realized_for_movement(self, _window) -> None:
        self._connect_surface_layout_signal()
        self._schedule_movement_geometry()

    def _connect_surface_layout_signal(self) -> None:
        surface = self.get_surface()
        if surface is None or surface is self._movement_surface:
            return
        self._movement_surface = surface
        surface.connect("layout", self._on_surface_layout_changed)

    def _on_surface_layout_changed(self, *_args) -> None:
        self._schedule_movement_geometry()

    def _on_monitors_changed(self, *_args) -> None:
        self.apply_dimensions()

    def _connect_movement_geometry_signals(self, widget: Gtk.Widget) -> None:
        """Schedule geometry refreshes for all layout-affecting bar widgets."""
        for signal in (
            "notify::visible",
            "notify::width-request",
            "notify::height-request",
            "notify::scale-factor",
        ):
            widget.connect(signal, self._on_movement_geometry_changed)
        if isinstance(widget, Gtk.Label):
            widget.connect("notify::label", self._on_movement_geometry_changed)
        elif isinstance(widget, Gtk.Entry):
            widget.connect("notify::text", self._on_movement_geometry_changed)
        elif isinstance(widget, Gtk.Revealer):
            widget.connect("notify::reveal-child", self._on_movement_revealer_changed)
            widget.connect("notify::child-revealed", self._on_movement_revealer_changed)

        child = widget.get_first_child()
        while child is not None:
            self._connect_movement_geometry_signals(child)
            child = child.get_next_sibling()

    def _on_movement_geometry_changed(self, *_args) -> None:
        self._schedule_movement_geometry()

    def _schedule_movement_geometry(self) -> None:
        # Coalesce the burst of GTK size changes during realization. Computing
        # only after layout settles avoids an initial false obstacle map and
        # prevents Kai from drifting between transient bar geometries.
        if self._movement_geometry_source:
            return
        self._movement_geometry_retries = 0
        self._movement_geometry_source = GLib.timeout_add(
            60,
            self._refresh_kai_movement_geometry
        )

    def _on_movement_revealer_changed(self, *_args) -> None:
        # Revealer emits child-revealed while animating. Sample after GTK's next
        # layout frame so Kai's collision map follows expanding media/search UI.
        if self._movement_geometry_source:
            return
        self._movement_geometry_source = GLib.timeout_add(
            16, self._refresh_kai_movement_geometry
        )

    def _refresh_kai_movement_geometry(self) -> bool:
        self._movement_geometry_source = 0
        root = getattr(self, "_panel_root", None)
        kai = getattr(self, "kai", None)
        overlay = getattr(self, "_overlay", None)
        if root is None or kai is None or overlay is None:
            return GLib.SOURCE_REMOVE
        if overlay.get_width() <= 0:
            if self.get_mapped() and self._movement_geometry_retries < 10:
                self._movement_geometry_retries += 1
                self._movement_geometry_source = GLib.timeout_add(
                    32, self._refresh_kai_movement_geometry
                )
            return GLib.SOURCE_REMOVE
        self._movement_geometry_retries = 0

        obstacles: list[tuple[float, float]] = []
        candidates = [
            *self._module_widgets.values(),
            self.clock,
            self._settings_button,
        ]
        visible_candidates = [widget for widget in candidates if widget.get_visible()]
        if any(widget.get_width() <= 0 for widget in visible_candidates):
            if self.get_mapped() and self._movement_geometry_retries < 30:
                self._movement_geometry_retries += 1
                self._movement_geometry_source = GLib.timeout_add(
                    32, self._refresh_kai_movement_geometry
                )
            return GLib.SOURCE_REMOVE

        for widget in candidates:
            if not widget.get_visible() or widget.get_width() <= 0:
                continue
            success, bounds = widget.compute_bounds(overlay)
            if success:
                obstacles.append(
                    (float(bounds.origin.x), float(bounds.size.width))
                )

        kai_width = kai.get_width() or kai.get_content_width()
        signature = (
            overlay.get_width(),
            overlay.get_height(),
            float(kai_width),
            tuple((round(x, 2), round(width, 2)) for x, width in obstacles),
        )
        if self._movement_geometry_signature is None:
            if signature != self._movement_geometry_candidate:
                self._movement_geometry_candidate = signature
                self._movement_geometry_stable_count = 0
                self._movement_geometry_source = GLib.timeout_add(
                    70, self._refresh_kai_movement_geometry
                )
                return GLib.SOURCE_REMOVE
            self._movement_geometry_stable_count += 1
            if self._movement_geometry_stable_count < 2:
                self._movement_geometry_source = GLib.timeout_add(
                    70, self._refresh_kai_movement_geometry
                )
                return GLib.SOURCE_REMOVE
        if signature == self._movement_geometry_signature:
            return GLib.SOURCE_REMOVE
        self._movement_geometry_signature = signature
        kai.configure_movement(overlay.get_width(), kai_width, obstacles)
        return GLib.SOURCE_REMOVE

    def _read_kai_config(self) -> KaiConfig:
        return KaiConfig(
            width=self._read_bounded_setting("kai_width", 24, 180, 1),
            height=self._read_bounded_setting("kai_height", 18, 96, 1),
            eye_size=self._read_bounded_setting("kai_eye_size", 6, 36, 1),
            eye_spacing=self._read_bounded_setting("kai_eye_spacing", 2, 48, 1),
        )

    def _on_window_close_request(self, _window: Gtk.Window) -> bool:
        self.shutdown()
        application = self.get_application()
        if application is not None and getattr(application, "_window", None) is self:
            application._window = None
        return False

    def _on_overlay_kai_click_pressed(self, gesture, n_press, x, y) -> None:
        """Forward press reactions only when the pointer is inside Kai's bounds."""
        allocation = self.kai.get_allocation()
        if not (
            allocation.x <= x < allocation.x + allocation.width
            and allocation.y <= y < allocation.y + allocation.height
        ):
            return
        self.kai._on_click_pressed(
            gesture, n_press, x - allocation.x, y - allocation.y
        )

    def _on_overlay_kai_click_released(self, gesture, n_press, x, y) -> None:
        """Forward only releases inside Kai's allocated overlay bounds."""
        allocation = self.kai.get_allocation()
        inside = (
            allocation.x <= x < allocation.x + allocation.width
            and allocation.y <= y < allocation.y + allocation.height
        )
        if not inside:
            return
        if n_press >= 2 and getattr(self, "_kai_chat_window", None) is not None:
            if self._kai_chat_window.get_visible():
                self._kai_chat_window.popdown()
        self.kai._on_click_released(
            gesture,
            n_press,
            x - allocation.x,
            y - allocation.y,
        )

    def _open_kai_chat(self) -> None:
        """Open the local Synapse chat anchored to Kai."""
        try:
            if self._kai_chat_window is None:
                bar_position = str(self.settings.get("position", "bottom"))
                self._kai_chat_window = KaiChatWindow(self, self.kai, bar_position)
            self._kai_chat_window.present()
        except Exception:
            LOGGER.exception("Não foi possível abrir o chat do Kai")

    def shutdown(self) -> None:
        """Release window-owned timers, workers and anchored popovers once."""
        if self._shutdown:
            return
        self._shutdown = True
        if self._settings_flush_source:
            GLib.source_remove(self._settings_flush_source)
            self._settings_flush_source = 0
        self.settings.flush()
        if self._movement_geometry_source:
            GLib.source_remove(self._movement_geometry_source)
            self._movement_geometry_source = 0
        for name in (
            "_clock_source_id",
            "_media_poll_source_id",
            "_work_area_poll_source_id",
            "_blur_my_shell_poll_source_id",
        ):
            source_id = getattr(self, name, 0)
            if source_id:
                GLib.source_remove(source_id)
                setattr(self, name, 0)
        if getattr(self, "_blur_signal_sub_id", 0):
            self._blur_my_shell.unsubscribe_config_changed(self._blur_signal_sub_id)
            self._blur_signal_sub_id = 0

        if getattr(self, "_active_notes_controller", None) is not None:
            self._active_notes_controller.flush_save()
            self._active_notes_controller = None
        if hasattr(self, "_kai_popover") and self._kai_popover is not None:
            self._kai_popover.shutdown()
        if hasattr(self, "_kai_dialog"):
            self._kai_dialog.shutdown()
        if getattr(self, "_kai_chat_window", None) is not None:
            self._kai_chat_window.shutdown()
            self._kai_chat_window = None
        if hasattr(self, "kai"):
            self.kai.shutdown()
        if hasattr(self, "timer_service"):
            self.timer_service.shutdown()
        if self.media_player is not None:
            self.media_player.close()
        screen_capture = getattr(self, "_screen_color_capture", None)
        if screen_capture is not None:
            screen_capture.close()
            self._screen_color_capture = None

        popovers = [
            getattr(self, "_kai_popover", None),
            getattr(self, "_preferences_window", None),
            getattr(self, "_color_popover", None),
        ]
        for widget in getattr(self, "_module_widgets", {}).values():
            popovers.extend((
                getattr(widget, "_kairos_module_popover", None),
                getattr(widget, "_kairos_media_popover", None),
            ))
        for popover in popovers:
            if popover is None:
                continue
            cleanup = getattr(popover, "_kairos_persistent_cleanup", None)
            if cleanup is not None:
                cleanup()
                popover._kairos_persistent_cleanup = None
            if popover.get_visible():
                popover.popdown()
            if popover.get_parent() is not None:
                popover.unparent()

    def _icon_button(self, icon_name: str, label: str) -> Gtk.Button:
        button = Gtk.Button()
        # Toolbar clicks must not leave GTK keyboard-focus decoration behind.
        button.set_focus_on_click(False)
        image = Gtk.Image.new_from_icon_name(icon_name)
        image.set_valign(Gtk.Align.CENTER)
        image.add_css_class("module-icon")
        image.add_css_class("toolbar-icon")
        image.set_can_target(False)
        self._toolbar_icons.append(image)
        button.set_child(image)
        button.set_tooltip_text(label)
        button.add_css_class("module-button")
        button.add_css_class("taskbar-control")
        button.update_property([Gtk.AccessibleProperty.LABEL], [label])
        return button

    def _build_color_picker_toolbar(self, tooltip: str) -> Gtk.Box:
        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)

        self._color_chip_button = Gtk.Button()
        self._color_chip_button.set_valign(Gtk.Align.CENTER)
        self._color_chip_button.add_css_class("module-button")
        self._color_chip_button.add_css_class("taskbar-control")
        self._color_chip_button.add_css_class("color-swatch-viewer")
        self._color_chip_button.set_tooltip_text("Abrir o seletor de cor")
        self._color_chip_button.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Abrir o seletor de cor"]
        )
        swatch = Gtk.DrawingArea()
        swatch.set_draw_func(
            lambda _area, context, width, height: self._draw_selected_color_swatch(
                context, width, height
            )
        )
        self._color_chip_button.set_child(swatch)
        self._color_chip_button.connect(
            "clicked", self._show_module_popup, "color_picker", tooltip
        )
        controls.append(self._color_chip_button)
        self._color_chip_swatch = swatch

        self._toolbar_hex_entry = Gtk.Entry()
        self._toolbar_hex_entry.set_valign(Gtk.Align.CENTER)
        self._toolbar_hex_entry.set_editable(True)
        self._toolbar_hex_entry.set_focusable(True)
        self._toolbar_hex_entry.set_focus_on_click(True)
        # Keep the full editable #RRGGBB value visible without reserving a
        # large chunk of the toolbar.
        self._toolbar_hex_entry.set_width_chars(7)
        self._toolbar_hex_entry.set_max_width_chars(7)
        self._toolbar_hex_entry.set_max_length(7)
        self._toolbar_hex_entry.set_size_request(-1, 14)
        self._toolbar_hex_entry.set_alignment(0.5)
        self._toolbar_hex_entry.set_text(
            self._display_hex(
                str(self.settings.get("selected_color", "#FFFFFF"))
            )
        )
        self._toolbar_hex_entry.set_placeholder_text("#RRGGBB")
        self._toolbar_hex_entry.set_tooltip_text(
            "Código hexadecimal da cor do visualizador"
        )
        self._toolbar_hex_entry.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Código hexadecimal do visualizador"]
        )
        self._toolbar_hex_entry.add_css_class("toolbar-hex-entry")
        self._toolbar_hex_handler = self._toolbar_hex_entry.connect(
            "changed", self._on_toolbar_hex_changed
        )
        _enable_entry_focus(self._toolbar_hex_entry, select_all=True)
        controls.append(self._toolbar_hex_entry)

        self._screen_picker_button = Gtk.Button()
        self._screen_picker_button.add_css_class("module-button")
        self._screen_picker_button.add_css_class("taskbar-control")
        self._screen_picker_button.set_tooltip_text(
            "Capturar a cor de um pixel no ecrã"
        )
        self._screen_picker_button.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Capturar cor do ecrã"]
        )
        pipette = Gtk.Image.new_from_icon_name("kairos-pipette-symbolic")
        pipette.add_css_class("module-icon")
        pipette.add_css_class("toolbar-icon")
        pipette.set_can_target(False)
        self._toolbar_icons.append(pipette)
        self._screen_picker_button.set_child(pipette)
        self._screen_picker_button.connect(
            "clicked", self._capture_screen_color
        )
        controls.append(self._screen_picker_button)
        return controls

    def _draw_selected_color_swatch(self, context, width: int, height: int) -> None:
        self._draw_color_swatch(
            context,
            width,
            height,
            str(self.settings.get("selected_color", "#FFFFFF")),
        )

    @staticmethod
    def _draw_color_swatch(context, width: int, height: int, color: str) -> None:
        rgba = Gdk.RGBA()
        if not rgba.parse(color):
            rgba.parse("#FFFFFF")
        context.set_source_rgba(rgba.red, rgba.green, rgba.blue, rgba.alpha)
        context.rectangle(1, 1, max(width - 2, 1), max(height - 2, 1))
        context.fill()
        context.set_source_rgba(0.65, 0.67, 0.65, 0.85)
        context.rectangle(0.5, 0.5, max(width - 1, 1), max(height - 1, 1))
        context.stroke()

    def _on_picker_color_selected(self, color: str) -> None:
        normalized = normalize_rgba_color(color)
        if normalized is None:
            return
        if normalized != self.settings.get("selected_color", "#FFFFFF"):
            self.settings.set("selected_color", normalized)
        display_hex = self._display_hex(normalized)
        if self._toolbar_hex_entry.get_text() != display_hex:
            self._toolbar_hex_entry.handler_block(self._toolbar_hex_handler)
            self._toolbar_hex_entry.set_text(display_hex)
            self._toolbar_hex_entry.handler_unblock(self._toolbar_hex_handler)
        self._toolbar_hex_entry.remove_css_class("invalid-color")
        self._color_chip_swatch.queue_draw()

    @staticmethod
    def _display_hex(color: str) -> str:
        rgba = Gdk.RGBA()
        if not rgba.parse(color):
            rgba.parse(DEFAULT_BACKGROUND_COLOR)
        red, green, blue = (
            round(channel * 255) for channel in (rgba.red, rgba.green, rgba.blue)
        )
        return f"#{red:02X}{green:02X}{blue:02X}"

    def _on_toolbar_hex_changed(self, entry: Gtk.Entry) -> None:
        text = entry.get_text().strip()
        digits = text[1:] if text.startswith("#") else text
        if not text:
            entry.remove_css_class("invalid-color")
            return
        if len(digits) < 6 and all(
            char in "0123456789abcdefABCDEF" for char in digits
        ):
            entry.remove_css_class("invalid-color")
            return
        if len(digits) != 6 or not all(
            char in "0123456789abcdefABCDEF" for char in digits
        ):
            entry.add_css_class("invalid-color")
            return
        entry.remove_css_class("invalid-color")
        self._on_picker_color_selected(f"#{digits.upper()}")

    def _capture_screen_color(self, _button: Gtk.Button) -> None:
        self._screen_picker_button.set_sensitive(False)

        def color_picked(color: str) -> None:
            self._on_picker_color_selected(color)
            self._screen_picker_button.set_sensitive(True)
            self._screen_color_capture = None

        def failed(message: str, cancelled: bool) -> None:
            self._screen_picker_button.set_sensitive(True)
            self._screen_color_capture = None
            if cancelled:
                return
            notification = Gio.Notification.new("Não foi possível capturar a cor")
            notification.set_body(message)
            application = self.get_application()
            if application is not None:
                application.send_notification("kairos-color-picker", notification)

        self._screen_color_capture = ScreenColorPicker(color_picked, failed)
        self._screen_color_capture.start()

    def _build_search_toolbar(self) -> Gtk.Widget:
        group = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        group.add_css_class("search-toolbar")
        button = self._icon_button("search-symbolic", "Pesquisa rápida")
        revealer = Gtk.Revealer()
        revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_RIGHT)
        configure_revealer(revealer)
        entry = Gtk.Entry()
        entry.set_valign(Gtk.Align.CENTER)
        entry.set_editable(True)
        entry.set_focusable(True)
        entry.set_focus_on_click(True)
        entry.set_placeholder_text("Pesquisar")
        # Avoid the entry stretching across the remaining toolbar space.
        entry.set_width_chars(10)
        entry.set_max_width_chars(12)
        entry.add_css_class("inline-search-entry")
        _enable_entry_focus(entry)
        self._search_entry = entry
        entry.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Pesquisa rápida"]
        )

        def search_web(search_entry: Gtk.Entry) -> None:
            query = search_entry.get_text().strip()
            if not query:
                return
            uri = f"https://www.google.com/search?q={quote_plus(query)}"
            try:
                Gio.AppInfo.launch_default_for_uri(uri, None)
            except GLib.Error as error:
                LOGGER.warning("Não foi possível abrir a pesquisa no navegador: %s", error)
                return
            revealer.set_reveal_child(False)
            self._schedule_movement_geometry()
            button.grab_focus()

        entry.connect("activate", search_web)
        revealer.set_child(entry)
        self._search_revealer = revealer

        def focus_search_when_revealed(widget, _property) -> None:
            if widget.get_reveal_child() and widget.get_child_revealed():
                entry.grab_focus()

        revealer.connect("notify::child-revealed", focus_search_when_revealed)

        def toggle_search(_button: Gtk.Button) -> None:
            opening = not revealer.get_reveal_child()
            revealer.set_reveal_child(opening)
            self._schedule_movement_geometry()
            if opening and revealer.get_child_revealed():
                entry.grab_focus()

        button.connect("clicked", toggle_search)
        key_controller = Gtk.EventControllerKey()

        def close_search(_controller, keyval, _keycode, _state) -> bool:
            if keyval == Gdk.KEY_Escape and revealer.get_reveal_child():
                revealer.set_reveal_child(False)
                self._schedule_movement_geometry()
                button.grab_focus()
                return True
            return False

        key_controller.connect("key-pressed", close_search)
        entry.add_controller(key_controller)
        group.append(button)
        group.append(revealer)
        return group

    def _build_media_toolbar(self, icon_name: str) -> Gtk.Widget:
        from kairos_bar.interface.phase3 import create_square_artwork, load_artwork

        group = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        group.add_css_class("media-toolbar")

        anchor = Gtk.Button()
        anchor.set_has_frame(False)
        anchor.set_halign(Gtk.Align.CENTER)
        anchor.set_valign(Gtk.Align.CENTER)
        anchor.set_tooltip_text("Música")
        anchor.add_css_class("module-button")
        anchor.add_css_class("taskbar-control")
        anchor.add_css_class("media-anchor-button")
        anchor.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Estado da música"]
        )
        anchor.connect("clicked", self._show_media_popover)
        self._media_anchor_button = anchor
        anchor_contents = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=0
        )
        anchor_contents.set_halign(Gtk.Align.CENTER)
        anchor_contents.set_valign(Gtk.Align.CENTER)

        idle_icon = Gtk.Image.new_from_icon_name(icon_name)
        idle_icon.set_valign(Gtk.Align.CENTER)
        idle_icon.add_css_class("module-icon")
        idle_icon.add_css_class("toolbar-icon")
        idle_icon.set_can_target(False)
        self._toolbar_icons.append(idle_icon)
        self._media_idle_icon = idle_icon
        anchor_contents.append(idle_icon)

        player_revealer = Gtk.Revealer()
        player_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_RIGHT)
        configure_revealer(player_revealer)
        media_controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        media_controls.add_css_class("active-media-toolbar")
        self._media_controls_box = media_controls

        cover_box, cover_sizer, cover = create_square_artwork(
            20, icon_name, "toolbar-cover-art"
        )
        cover.add_css_class("module-icon")
        cover_box.set_visible(False)
        self._media_cover_box = cover_box
        self._media_cover_sizer = cover_sizer
        self._media_cover = cover
        anchor_contents.append(cover_box)
        metadata = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        metadata.set_valign(Gtk.Align.CENTER)
        metadata.add_css_class("media-track-metadata")
        title = Gtk.Label(label="Media Player")
        title.set_xalign(0)
        title.set_max_width_chars(20)
        title.add_css_class("media-track-title")
        artist = Gtk.Label(label="")
        artist.set_xalign(0)
        artist.set_max_width_chars(20)
        artist.add_css_class("media-track-artist")
        metadata.append(title)
        metadata.append(artist)
        metadata_revealer = Gtk.Revealer()
        metadata_revealer.set_transition_type(
            Gtk.RevealerTransitionType.SLIDE_RIGHT
        )
        configure_revealer(metadata_revealer)
        metadata_revealer.set_child(metadata)
        metadata_revealer.set_reveal_child(False)
        anchor.set_child(anchor_contents)
        group.append(anchor)
        group.append(metadata_revealer)

        control_buttons: dict[str, Gtk.Button] = {}
        play_pause_image: Gtk.Image | None = None
        for icon_name, label, method in (
            ("skip-back-symbolic", "Anterior", "Previous"),
            ("play-symbolic", "Reproduzir", "PlayPause"),
            ("skip-forward-symbolic", "Seguinte", "Next"),
        ):
            control = Gtk.Button()
            image = Gtk.Image.new_from_icon_name(icon_name)
            image.add_css_class("module-icon")
            image.add_css_class("toolbar-icon")
            image.set_can_target(False)
            self._media_control_icons.append(image)
            control.set_child(image)
            control.update_property([Gtk.AccessibleProperty.LABEL], [label])
            control.set_tooltip_text(label)
            control.add_css_class("media-control-button")
            control.add_css_class("taskbar-control")
            control.set_sensitive(self.media_player is not None)
            if self.media_player is not None:
                control.connect(
                    "clicked",
                    lambda _button, action=method: self.media_player.control(action),
                )
            media_controls.append(control)
            control_buttons[method] = control
            if method == "PlayPause":
                play_pause_image = image

        player_revealer.set_child(media_controls)
        player_revealer.set_reveal_child(False)
        group.append(player_revealer)

        state = {
            "has_active_track": False,
            "pending_metadata": None,
            "metadata_swap_timeout": 0,
        }

        def apply_pending_metadata() -> bool:
            state["metadata_swap_timeout"] = 0
            pending = state["pending_metadata"]
            if pending is None or not state["has_active_track"]:
                return GLib.SOURCE_REMOVE
            title.set_text(pending[0])
            artist.set_text(pending[1])
            state["pending_metadata"] = None
            metadata_revealer.set_reveal_child(True)
            return GLib.SOURCE_REMOVE

        def schedule_metadata_swap() -> None:
            if state["metadata_swap_timeout"]:
                return
            state["metadata_swap_timeout"] = GLib.timeout_add(
                metadata_revealer.get_transition_duration(),
                apply_pending_metadata,
            )

        def update(snapshot: dict) -> None:
            available = bool(snapshot.get("available"))
            active_track = bool(
                available
                and snapshot.get("status") in ("Playing", "Paused")
                and (snapshot.get("title") or snapshot.get("art_url"))
            )
            next_title = self._short_media_text(
                snapshot.get("title") or "Media Player", 20
            )
            next_artist = self._short_media_text(snapshot.get("artist", ""), 20)
            for control in control_buttons.values():
                control.set_sensitive(available)
            is_playing = snapshot.get("status") == "Playing"
            if play_pause_image is not None:
                play_pause_image.set_from_icon_name(
                    "pause-symbolic" if is_playing else "play-symbolic"
                )
            load_artwork(
                cover,
                snapshot.get("art_url", "") if active_track else "",
                icon_name,
            )
            if active_track and not state["has_active_track"]:
                state["has_active_track"] = True
                title.set_text(next_title)
                artist.set_text(next_artist)
                idle_icon.set_visible(False)
                cover_box.set_visible(True)
                metadata_revealer.set_reveal_child(True)
                player_revealer.set_reveal_child(active_track)
            elif active_track:
                if (title.get_text(), artist.get_text()) != (
                    next_title,
                    next_artist,
                ):
                    state["pending_metadata"] = (next_title, next_artist)
                    if metadata_revealer.get_reveal_child():
                        metadata_revealer.set_reveal_child(False)
                        schedule_metadata_swap()
                    elif not metadata_revealer.get_child_revealed():
                        if state["metadata_swap_timeout"]:
                            return
                        apply_pending_metadata()
                    else:
                        schedule_metadata_swap()
            elif state["has_active_track"]:
                state["has_active_track"] = False
                state["pending_metadata"] = None
                if state["metadata_swap_timeout"]:
                    GLib.source_remove(state["metadata_swap_timeout"])
                    state["metadata_swap_timeout"] = 0
                idle_icon.set_visible(True)
                cover_box.set_visible(False)
                metadata_revealer.set_reveal_child(False)
                player_revealer.set_reveal_child(False)

        if self.media_player is not None:
            self.media_player.add_listener(update)
        else:
            load_artwork(cover, "", icon_name)
        return group

    @staticmethod
    def _short_media_text(text: str, maximum: int) -> str:
        text = str(text)
        return text if len(text) <= maximum else text[: maximum - 1] + "…"

    def _poll_media_position(self) -> bool:
        if self.media_player is not None:
            self.media_player.refresh_position()
        return GLib.SOURCE_CONTINUE

    def _build_preferences_window(self, anchor: Gtk.Button) -> Gtk.Popover:
        preferences = Gtk.Popover()
        preferences.add_css_class("kairos-preferences-window")
        preferences.add_css_class("kairos-preferences-popover")
        preferences.set_autohide(True)
        bar_position = str(self.settings.get("position", "bottom"))
        preferences.set_position(
            Gtk.PositionType.BOTTOM if bar_position == "top" else Gtk.PositionType.TOP
        )
        preferences.set_halign(Gtk.Align.END)
        preferences.set_parent(anchor)
        track_popover_anchor_state(anchor, preferences)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, keyval, _kc, _st: (
                (popdown_popover(preferences), True)[1] if keyval == Gdk.KEY_Escape else False
            ),
        )
        preferences.add_controller(key_ctrl)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content.add_css_class("preferences-content")
        self._preferences_content = content

        # ── Section: Geral ───────────────────────────────────────────────────
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.add_css_class("preferences-header")
        heading = Gtk.Label(label="Preferências")
        heading.add_css_class("popover-heading")
        heading.set_xalign(0)
        heading.set_hexpand(True)
        heading.set_valign(Gtk.Align.CENTER)
        header.append(heading)

        close_button = Gtk.Button()
        close_button.add_css_class("settings-close-button")
        close_button.set_focus_on_click(False)
        close_button.set_halign(Gtk.Align.END)
        close_button.set_valign(Gtk.Align.CENTER)
        close_button.set_tooltip_text("Fechar preferências")
        close_button.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Fechar preferências"]
        )
        close_icon = Gtk.Image.new_from_icon_name("kairos-x-symbolic")
        close_icon.set_pixel_size(16)
        close_icon.add_css_class("settings-close-icon")
        close_button.set_child(close_icon)
        close_button.connect("clicked", self._close_preferences_popover)
        header.append(close_button)

        quit_button = Gtk.Button()
        quit_button.add_css_class("settings-quit-button")
        quit_button.set_focus_on_click(False)
        quit_button.set_halign(Gtk.Align.END)
        quit_button.set_valign(Gtk.Align.CENTER)
        quit_button.set_tooltip_text("Fechar Kairos Bar")
        quit_button.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Fechar Kairos Bar"]
        )
        quit_icon = Gtk.Image.new_from_icon_name("kairos-power-symbolic")
        quit_icon.set_pixel_size(16)
        quit_icon.add_css_class("settings-quit-icon")
        quit_button.set_child(quit_icon)
        quit_button.connect("clicked", self._close_application)
        header.append(quit_button)
        content.append(header)

        general_grid = Gtk.Grid()
        general_grid.set_row_spacing(8)
        general_grid.set_column_spacing(12)
        general_grid.set_hexpand(True)

        # Posição (segmented toggle buttons — focus-safe, no nested DropDown popover)
        position_label = Gtk.Label(label="Posição")
        position_label.set_xalign(0)
        position_label.set_hexpand(True)
        position_label.set_max_width_chars(18)
        position_label.set_ellipsize(3)
        position_label.add_css_class("setting-label")

        position_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        position_row.add_css_class("linked")
        position_row.set_halign(Gtk.Align.END)
        self._position_buttons: dict[str, Gtk.ToggleButton] = {}
        selected_position = self.settings.get("position", "bottom")
        if selected_position not in POSITIONS:
            selected_position = "bottom"
        first_pos_btn: Gtk.ToggleButton | None = None
        for pos_value, pos_label in zip(POSITIONS, POSITION_LABELS):
            pos_btn = Gtk.ToggleButton(label=pos_label)
            pos_btn.add_css_class("theme-toggle-btn")
            pos_btn.set_focus_on_click(False)
            pos_btn.set_tooltip_text("Posição da barra no monitor")
            if first_pos_btn is None:
                first_pos_btn = pos_btn
            else:
                pos_btn.set_group(first_pos_btn)
            pos_btn.set_active(selected_position == pos_value)
            pos_btn.connect("toggled", self._on_position_toggled, pos_value)
            position_row.append(pos_btn)
            self._position_buttons[pos_value] = pos_btn

        general_grid.attach(position_label, 0, 0, 1, 1)
        general_grid.attach(position_row, 1, 0, 1, 1)

        # Relógio
        clock_label = Gtk.Label(label="Relógio")
        clock_label.set_xalign(0)
        clock_label.set_hexpand(True)
        clock_label.set_max_width_chars(18)
        clock_label.set_ellipsize(3)
        clock_label.add_css_class("setting-label")
        clock_switch = Gtk.Switch()
        clock_switch.set_active(self.clock.get_visible())
        clock_switch.set_valign(Gtk.Align.CENTER)
        clock_switch.set_halign(Gtk.Align.END)
        clock_switch.set_focus_on_click(False)
        clock_switch.set_tooltip_text("Mostrar ou ocultar o relógio")
        clock_switch.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Mostrar relógio"]
        )
        clock_switch.connect("notify::active", self._on_clock_changed)
        general_grid.attach(clock_label, 0, 1, 1, 1)
        general_grid.attach(clock_switch, 1, 1, 1, 1)

        # Tema global (Dark Mode / White Mode)
        theme_label = Gtk.Label(label="Tema")
        theme_label.set_xalign(0)
        theme_label.set_max_width_chars(18)
        theme_label.set_ellipsize(3)
        theme_label.add_css_class("setting-label")

        theme_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        theme_row.add_css_class("linked")
        theme_row.set_halign(Gtk.Align.END)

        self._theme_buttons: dict[str, Gtk.ToggleButton] = {}
        first_theme_btn: Gtk.ToggleButton | None = None
        current_theme = self.theme_manager.theme
        for mode, icon_name, label_text in (
            (THEME_DARK, "moon-symbolic", "Dark"),
            (THEME_WHITE, "sun-symbolic", "White"),
        ):
            btn = Gtk.ToggleButton()
            btn.add_css_class("theme-toggle-btn")
            btn.set_focus_on_click(False)
            btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
            btn_icon = Gtk.Image.new_from_icon_name(icon_name)
            btn_icon.set_pixel_size(14)
            btn_lbl = Gtk.Label(label=label_text)
            btn_box.append(btn_icon)
            btn_box.append(btn_lbl)
            btn.set_child(btn_box)
            if first_theme_btn is None:
                first_theme_btn = btn
            else:
                btn.set_group(first_theme_btn)
            btn.set_active(current_theme == mode)
            btn.connect("toggled", self._on_theme_toggled, mode)
            theme_row.append(btn)
            self._theme_buttons[mode] = btn

        general_grid.attach(theme_label, 0, 2, 1, 1)
        general_grid.attach(theme_row, 1, 2, 1, 1)

        # Cor de fundo personalizada da barra
        bg_label = Gtk.Label(label="Cor de fundo")
        bg_label.set_xalign(0)
        bg_label.set_max_width_chars(18)
        bg_label.set_ellipsize(3)
        bg_label.add_css_class("setting-label")

        current_color = normalize_rgba_color(
            str(self.settings.get("background_color", DEFAULT_BACKGROUND_COLOR))
        ) or DEFAULT_BACKGROUND_COLOR
        initial_rgba = Gdk.RGBA()
        initial_rgba.parse(current_color)

        bg_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bg_row.add_css_class("color-picker-row")
        bg_row.set_halign(Gtk.Align.END)

        self._background_color_button = Gtk.Button()
        self._background_color_button.add_css_class("color-swatch-btn")
        self._background_color_button.set_focus_on_click(False)
        self._background_color_button.set_tooltip_text("Escolher cor de fundo")
        self._background_color_button.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Selecionar cor do fundo"]
        )
        self._background_color_preview = Gtk.DrawingArea()
        self._background_color_preview.set_content_width(18)
        self._background_color_preview.set_content_height(18)
        self._background_color_preview.set_draw_func(self._draw_color_preview)
        self._background_color_button.set_child(self._background_color_preview)
        self._background_color_button.set_size_request(28, 28)
        self._background_color_button.connect("clicked", self._toggle_color_popover)

        self._color_popover = Gtk.Popover()
        self._color_popover.add_css_class("color-chooser-popover")
        self._color_popover.set_autohide(True)
        self._color_popover.set_parent(self._background_color_button)
        attach_popover_motion(self._color_popover)
        color_key_ctrl = Gtk.EventControllerKey()
        color_key_ctrl.connect(
            "key-pressed",
            lambda _c, keyval, _kc, _st: (
                (popdown_popover(self._color_popover), True)[1]
                if keyval == Gdk.KEY_Escape
                else False
            ),
        )
        self._color_popover.add_controller(color_key_ctrl)

        self._color_chooser = Gtk.ColorChooserWidget()
        self._color_chooser.set_use_alpha(True)
        self._color_chooser.set_rgba(initial_rgba)
        self._color_chooser_handler = self._color_chooser.connect(
            "notify::rgba", self._on_background_color_picked
        )
        chooser_scroll = Gtk.ScrolledWindow()
        chooser_scroll.add_css_class("compact-color-chooser")
        chooser_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        chooser_scroll.set_propagate_natural_width(False)
        chooser_scroll.set_propagate_natural_height(False)
        chooser_scroll.set_min_content_width(226)
        chooser_scroll.set_max_content_width(226)
        chooser_scroll.set_min_content_height(180)
        chooser_scroll.set_max_content_height(180)
        chooser_scroll.set_child(self._color_chooser)
        self._color_popover.set_child(chooser_scroll)

        self._background_hex_entry = Gtk.Entry()
        self._background_hex_entry.set_editable(True)
        self._background_hex_entry.set_focusable(True)
        self._background_hex_entry.set_focus_on_click(True)
        self._background_hex_entry.set_text(self._display_hex(current_color))
        self._background_hex_entry.set_placeholder_text("#RRGGBB")
        self._background_hex_entry.set_max_length(7)
        self._background_hex_entry.set_width_chars(8)
        self._background_hex_entry.set_alignment(0.5)
        self._background_hex_entry.add_css_class("preferences-color-hex")
        self._background_hex_entry.set_tooltip_text("Código HEX da cor de fundo")
        self._background_hex_entry.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Código HEX da cor de fundo"]
        )
        _enable_entry_focus(self._background_hex_entry, select_all=True)
        self._background_hex_handler = self._background_hex_entry.connect(
            "changed", self._on_background_hex_changed
        )

        reset_bg_button = Gtk.Button()
        reset_bg_button.add_css_class("reset-background-color-button")
        reset_bg_button.set_focus_on_click(False)
        reset_bg_button.set_tooltip_text("Repor cor padrão do tema")
        reset_bg_icon = Gtk.Image.new_from_icon_name("kairos-rotate-ccw-symbolic")
        reset_bg_icon.add_css_class("reset-background-color-icon")
        reset_bg_icon.set_pixel_size(14)
        reset_bg_button.set_child(reset_bg_icon)
        reset_bg_button.connect("clicked", self._on_reset_background_color)

        bg_row.append(self._background_color_button)
        bg_row.append(self._background_hex_entry)
        bg_row.append(reset_bg_button)

        general_grid.attach(bg_label, 0, 3, 1, 1)
        general_grid.attach(bg_row, 1, 3, 1, 1)

        # Controlo do desfoque real aplicado pela extensão Kairos Blur.
        blur_label_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        blur_label = Gtk.Label(label="Desfoque do fundo")
        blur_label.set_xalign(0)
        blur_label.set_max_width_chars(18)
        blur_label.set_ellipsize(3)
        blur_label.add_css_class("setting-label")
        self._blur_hint_label = Gtk.Label()
        self._blur_hint_label.set_xalign(0)
        self._blur_hint_label.add_css_class("popover-note")
        blur_label_box.append(blur_label)
        blur_label_box.append(self._blur_hint_label)
        self._blur_my_shell_switch = Gtk.Switch()
        self._blur_my_shell_switch.set_active(
            bool(self.settings.get("blur_my_shell_enabled", True))
        )
        self._blur_my_shell_switch.set_valign(Gtk.Align.CENTER)
        self._blur_my_shell_switch.set_halign(Gtk.Align.END)
        self._blur_my_shell_switch.set_focus_on_click(False)
        self._blur_my_shell_switch.set_tooltip_text(
            "Ativar ou desativar o desfoque do fundo da barra e dos popovers"
        )
        self._blur_my_shell_switch.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Ativar desfoque do fundo"]
        )
        self._blur_my_shell_switch.connect(
            "notify::active", self._on_blur_my_shell_toggled
        )
        general_grid.attach(blur_label_box, 0, 4, 1, 1)
        general_grid.attach(self._blur_my_shell_switch, 1, 4, 1, 1)

        # Falas do Kai (personality dialogue; timers/reminders remain independent).
        speech_label = Gtk.Label(label="Falas do Kai")
        speech_label.set_xalign(0)
        speech_label.set_hexpand(True)
        speech_label.set_max_width_chars(18)
        speech_label.set_ellipsize(3)
        speech_label.add_css_class("setting-label")
        speech_switch = Gtk.Switch()
        speech_switch.set_active(bool(self.settings.get("kai_speech_enabled", True)))
        speech_switch.set_valign(Gtk.Align.CENTER)
        speech_switch.set_halign(Gtk.Align.END)
        speech_switch.set_focus_on_click(False)
        speech_switch.set_tooltip_text("Ativar ou silenciar as falas do Kai")
        speech_switch.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Ativar falas do Kai"]
        )
        speech_switch.connect("notify::active", self._on_kai_speech_changed)
        general_grid.attach(speech_label, 0, 5, 1, 1)
        general_grid.attach(speech_switch, 1, 5, 1, 1)

        content.append(general_grid)

        # ── Section: Personalização ──────────────────────────────────────────
        custom_heading = Gtk.Label(label="Personalização")
        custom_heading.set_xalign(0)
        custom_heading.add_css_class("popover-heading")
        content.append(custom_heading)

        # 2-column grid for sliders
        sliders_grid = Gtk.Grid()
        sliders_grid.set_row_spacing(10)
        sliders_grid.set_column_spacing(16)
        sliders_grid.set_column_homogeneous(True)
        # Reserve a clear gutter on the right so pointer-wheel scrolling does
        # not land on a scale and accidentally change its value.
        sliders_grid.set_margin_end(30)
        sliders_grid.add_css_class("prefs-sliders-grid")

        def _add_slider_to_grid(grid, key, title, minimum, maximum, step, callback, col, row):
            cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            cell.set_hexpand(True)
            header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            lbl = Gtk.Label(label=title)
            lbl.set_xalign(0)
            lbl.set_hexpand(True)
            lbl.set_ellipsize(3)  # Pango.EllipsizeMode.END
            lbl.add_css_class("setting-label")
            val_lbl = Gtk.Label()
            val_lbl.set_xalign(1)
            val_lbl.set_ellipsize(3)
            val_lbl.add_css_class("dimension-value")
            header.append(lbl)
            header.append(val_lbl)
            value = self._read_bounded_setting(key, minimum, maximum, step)
            scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, minimum, maximum, step)
            scale.set_draw_value(False)
            scale.set_hexpand(True)
            scale.set_value(value)
            scale.update_property([Gtk.AccessibleProperty.LABEL], [title])
            scale.connect("value-changed", callback)
            cell.append(header)
            cell.append(scale)
            grid.attach(cell, col, row, 1, 1)
            self._dimension_value_labels[key] = val_lbl
            self._dimension_scales[key] = scale
            self._update_dimension_value_labels()
            return scale

        self._bar_height_scale = _add_slider_to_grid(
            sliders_grid, "bar_height", "Altura da barra",
            MIN_BAR_HEIGHT, MAX_BAR_HEIGHT, 2, self._on_bar_height_changed, 0, 0,
        )
        self._icon_size_scale = _add_slider_to_grid(
            sliders_grid, "icon_size", "Ícones",
            MIN_ICON_SIZE, MAX_ICON_SIZE, 1, self._on_icon_size_changed, 1, 0,
        )
        self._media_control_size_scale = _add_slider_to_grid(
            sliders_grid, "media_control_size", "Controlos de media",
            MIN_ICON_SIZE, 36, 1, self._on_media_control_size_changed, 0, 1,
        )
        self._media_cover_size_scale = _add_slider_to_grid(
            sliders_grid, "media_cover_size", "Cover art",
            MIN_ICON_SIZE, MAX_ICON_SIZE, 1, self._on_media_cover_size_changed, 1, 1,
        )
        self._media_title_size_scale = _add_slider_to_grid(
            sliders_grid, "media_title_size", "Título da música",
            8, 20, 1, self._on_media_title_size_changed, 0, 2,
        )
        self._media_artist_size_scale = _add_slider_to_grid(
            sliders_grid, "media_artist_size", "Artista",
            7, 18, 1, self._on_media_artist_size_changed, 1, 2,
        )
        self._media_control_spacing_scale = _add_slider_to_grid(
            sliders_grid, "media_control_spacing", "Espaçamento de controlos",
            0, 12, 1, self._on_media_control_spacing_changed, 0, 3,
        )
        self._clipboard_width_scale = _add_slider_to_grid(
            sliders_grid, "clipboard_panel_width", "Largura do clipboard",
            300, 960, 20, self._on_clipboard_panel_width_changed, 1, 3,
        )
        self._kai_anim_intensity_scale = _add_slider_to_grid(
            sliders_grid, "kai_animation_intensity", "Intensidade do Kai",
            25, 150, 5, self._on_kai_animation_intensity_changed, 0, 4,
        )
        self._window_opacity_scale = _add_slider_to_grid(
            sliders_grid, "window_background_opacity", "Opacidade do fundo",
            0, 100, 1, self._on_window_opacity_changed, 1, 4,
        )
        content.append(sliders_grid)

        # ── Section: Personalidade do Kai ────────────────────────────────────
        kai_heading = Gtk.Label(label="Personalidade do Kai")
        kai_heading.set_xalign(0)
        kai_heading.add_css_class("popover-heading")
        content.append(kai_heading)

        kai_grid = Gtk.Grid()
        kai_grid.set_row_spacing(10)
        kai_grid.set_column_spacing(12)
        kai_grid.set_hexpand(True)
        kai_grid.add_css_class("prefs-general-grid")

        def _add_choice_row(row_idx: int, key: str, title: str, options: tuple[tuple[str, str], ...]) -> None:
            lbl = Gtk.Label(label=title)
            lbl.set_xalign(0)
            lbl.set_hexpand(True)
            lbl.set_max_width_chars(18)
            lbl.set_wrap(True)
            lbl.set_ellipsize(0)
            lbl.add_css_class("setting-label")
            row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
            row_box.add_css_class("theme-toggle-row")
            row_box.set_halign(Gtk.Align.END)
            current_val = str(self.settings.get(key, options[0][0]))
            first_btn = None
            for opt_key, opt_label in options:
                btn = Gtk.ToggleButton(label=opt_label)
                btn.add_css_class("theme-toggle-btn")
                btn.set_focus_on_click(False)
                if first_btn is None:
                    first_btn = btn
                else:
                    btn.set_group(first_btn)
                btn.set_active(current_val == opt_key)
                btn.connect("toggled", self._on_kai_choice_toggled, key, opt_key)
                row_box.append(btn)
            kai_grid.attach(lbl, 0, row_idx, 1, 1)
            kai_grid.attach(row_box, 1, row_idx, 1, 1)

        _add_choice_row(
            0,
            "kai_reaction_frequency",
            "Frequência de reações",
            (("low", "Baixa"), ("balanced", "Equilibrada"), ("high", "Alta")),
        )
        _add_choice_row(
            1,
            "kai_message_frequency",
            "Frequência de mensagens",
            (("off", "Desligada"), ("low", "Baixa"), ("balanced", "Normal"), ("high", "Alta")),
        )
        _add_choice_row(
            2,
            "kai_work_mode",
            "Modo de trabalho",
            (("discreet", "Discreto"), ("balanced", "Equilibrado"), ("interactive", "Interativo")),
        )

        def _add_kai_switch(row_idx: int, key: str, title: str) -> None:
            lbl = Gtk.Label(label=title)
            lbl.set_xalign(0)
            lbl.set_hexpand(True)
            lbl.set_max_width_chars(18)
            lbl.set_wrap(True)
            lbl.set_ellipsize(0)
            lbl.add_css_class("setting-label")
            sw = Gtk.Switch()
            sw.set_active(bool(self.settings.get(key, True)))
            sw.set_valign(Gtk.Align.CENTER)
            sw.set_halign(Gtk.Align.END)
            sw.set_focus_on_click(False)
            sw.connect("notify::active", self._on_kai_switch_toggled, key)
            kai_grid.attach(lbl, 0, row_idx, 1, 1)
            kai_grid.attach(sw, 1, row_idx, 1, 1)

        _add_kai_switch(3, "kai_system_reactions_enabled", "Reações ao sistema")
        _add_kai_switch(4, "kai_battery_reactions_enabled", "Reações de bateria")
        _add_kai_switch(5, "kai_weather_reactions_enabled", "Reações meteorológicas")
        _add_kai_switch(6, "kai_cursor_play_enabled", "Brincadeiras com o cursor")
        _add_kai_switch(7, "kai_safe_browsing_enabled", "Kai Safe Browsing")
        _add_choice_row(
            8,
            "kai_safe_browsing_action",
            "Ação Safe Browsing",
            (("tab", "Separador"), ("window", "Janela")),
        )

        welcome_btn = Gtk.Button(label="Rever Boas-vindas")
        welcome_btn.set_focus_on_click(False)
        welcome_btn.set_halign(Gtk.Align.START)
        welcome_btn.add_css_class("suggested-action")
        welcome_btn.connect("clicked", lambda _b: self._open_welcome_window(force=True))
        kai_grid.attach(welcome_btn, 0, 9, 2, 1)

        content.append(kai_grid)

        self._sync_blur_my_shell_controls()

        note = Gtk.Label(
            label="Em Wayland o compositor controla a posição da barra."
        )
        note.set_wrap(True)
        note.set_xalign(0)
        note.add_css_class("popover-note")
        content.append(note)

        scrolled = Gtk.ScrolledWindow()
        scrolled.add_css_class("preferences-scroll")
        # ALWAYS (not AUTOMATIC): the scrollbar is not an overlay and its width
        # depends on the GTK theme (14px on Wayland, 20px on X11 here). With
        # AUTOMATIC, GTK measures the minimum width *without* the bar and only
        # adds it later, so the viewport ends up narrower than the content's
        # minimum width by exactly the scrollbar width. That consumed the
        # content's right padding and clipped the right-most controls (switch
        # knobs, the last toggle of each group). The content is always taller
        # than the visible area, so the bar is visible anyway.
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.ALWAYS)
        scrolled.set_overlay_scrolling(False)
        # Keep the preferences surface stable regardless of the natural width
        # of labels, toggle groups, or the active GTK theme.
        scrolled.set_propagate_natural_width(False)
        scrolled.set_min_content_width(416)
        scrolled.set_max_content_width(416)
        scrolled.set_propagate_natural_height(True)
        monitors = self.get_display().get_monitors()
        if monitors.get_n_items():
            monitor = monitors.get_item(0)
            available_height = max(
                260,
                monitor.get_geometry().height
                - int(self.settings.get("bar_height", BAR_HEIGHT))
                - 96,
            )
            scrolled.set_max_content_height(min(480, available_height))
        scrolled.set_child(content)
        preferences.set_child(scrolled)
        return preferences

    def _append_dimension_slider(
        self,
        parent: Gtk.Box,
        key: str,
        title: str,
        minimum: int,
        maximum: int,
        step: int,
        callback,
    ) -> Gtk.Scale:
        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        label = Gtk.Label(label=title)
        label.set_xalign(0)
        label.set_hexpand(True)
        label.add_css_class("setting-label")
        value_label = Gtk.Label()
        value_label.add_css_class("dimension-value")
        header.append(label)
        header.append(value_label)

        value = self._read_bounded_setting(key, minimum, maximum, step)
        scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, minimum, maximum, step
        )
        scale.set_draw_value(False)
        scale.set_hexpand(True)
        scale.set_margin_end(56)
        scale.set_value(value)
        scale.update_property([Gtk.AccessibleProperty.LABEL], [title])
        scale.connect("value-changed", callback)
        row.append(header)
        row.append(scale)
        parent.append(row)
        self._dimension_value_labels[key] = value_label
        self._dimension_scales[key] = scale
        self._update_dimension_value_labels()
        return scale

    def _read_bounded_setting(
        self, key: str, minimum: int, maximum: int, step: int
    ) -> int:
        try:
            requested = int(self.settings.get(key, minimum))
        except (TypeError, ValueError):
            requested = minimum
        requested = min(maximum, max(minimum, requested))
        value = minimum + round((requested - minimum) / step) * step
        value = min(maximum, max(minimum, value))
        if self.settings.get(key) != value:
            self.settings.set(key, value)
        return value

    def _toggle_color_popover(self, _button: Gtk.Button) -> None:
        if is_popover_open(self._color_popover):
            popdown_popover(self._color_popover)
        else:
            popup_popover(self._color_popover)

    def _draw_color_preview(self, _area, context, width: int, height: int) -> None:
        tile = 8
        for y in range(0, height, tile):
            for x in range(0, width, tile):
                shade = 0.68 if (x // tile + y // tile) % 2 else 0.88
                context.set_source_rgb(shade, shade, shade)
                context.rectangle(x, y, tile, tile)
                context.fill()
        rgba = Gdk.RGBA()
        effective = str(self.settings.get("background_color", DEFAULT_BACKGROUND_COLOR))
        if not self.settings.get("background_color_customized", False):
            effective = "#F5F6F4" if self.theme_manager.theme == THEME_WHITE else DEFAULT_BACKGROUND_COLOR
        rgba.parse(effective)
        context.set_source_rgba(rgba.red, rgba.green, rgba.blue, rgba.alpha)
        context.rectangle(0, 0, width, height)
        context.fill()
        context.set_source_rgb(0.56, 0.59, 0.57)
        context.rectangle(0.5, 0.5, width - 1, height - 1)
        context.stroke()

    def _update_dimension_value_labels(self) -> None:
        height = int(self.settings.get("bar_height", BAR_HEIGHT))
        icon_size = int(self.settings.get("icon_size", 20))
        maximum_icon_size = max(MIN_ICON_SIZE, height - ICON_VERTICAL_INSETS)
        effective_icon_size = min(icon_size, maximum_icon_size)

        height_label = self._dimension_value_labels.get("bar_height")
        if height_label is not None:
            height_label.set_text(f"{height} px")

        opacity_label = self._dimension_value_labels.get("window_background_opacity")
        if opacity_label is not None:
            opacity = clamp_percent(self.settings.get("window_background_opacity", 0))
            opacity_label.set_text("Padrão" if opacity == 0 else f"{opacity}%")

        icon_label = self._dimension_value_labels.get("icon_size")
        if icon_label is not None:
            suffix = (
                f" · máx. {effective_icon_size} px pela altura"
                if effective_icon_size < icon_size
                else ""
            )
            icon_label.set_text(f"{icon_size} px{suffix}")

        media_label = self._dimension_value_labels.get("media_control_size")
        if media_label is not None:
            media_size = int(self.settings.get("media_control_size", 14))
            effective_media_size = min(media_size, maximum_icon_size)
            suffix = (
                f" · máx. {effective_media_size} px pela altura"
                if effective_media_size < media_size
                else ""
            )
            media_label.set_text(f"{media_size} px{suffix}")

        cover_label = self._dimension_value_labels.get("media_cover_size")
        if cover_label is not None:
            cover_size = int(self.settings.get("media_cover_size", 20))
            effective_cover_size = min(cover_size, maximum_icon_size)
            suffix = (
                f" · máx. {effective_cover_size} px pela altura"
                if effective_cover_size < cover_size
                else ""
            )
            cover_label.set_text(f"{cover_size} px{suffix}")

        title_size = self._read_bounded_setting("media_title_size", 8, 20, 1)
        artist_size = self._read_bounded_setting("media_artist_size", 7, 18, 1)
        effective_title, effective_artist = self._effective_media_text_sizes(
            title_size, artist_size, height
        )
        title_label = self._dimension_value_labels.get("media_title_size")
        if title_label is not None:
            suffix = f" · atual {effective_title} px" if effective_title < title_size else ""
            title_label.set_text(f"{title_size} px{suffix}")
        artist_label = self._dimension_value_labels.get("media_artist_size")
        if artist_label is not None:
            suffix = f" · atual {effective_artist} px" if effective_artist < artist_size else ""
            artist_label.set_text(f"{artist_size} px{suffix}")
        spacing_label = self._dimension_value_labels.get("media_control_spacing")
        if spacing_label is not None:
            spacing = self._read_bounded_setting("media_control_spacing", 0, 12, 1)
            spacing_label.set_text(f"{spacing} px")

        clipboard_width_label = self._dimension_value_labels.get("clipboard_panel_width")
        if clipboard_width_label is not None:
            width = self._read_bounded_setting("clipboard_panel_width", 300, 960, 20)
            clipboard_width_label.set_text(f"{width} px")
        kai_anim_label = self._dimension_value_labels.get("kai_animation_intensity")
        if kai_anim_label is not None:
            intensity = self._read_bounded_setting("kai_animation_intensity", 25, 150, 5)
            kai_anim_label.set_text(f"{intensity}%")

    def _minimum_content_width(self) -> int:
        child = getattr(self, "_panel_root", None) or self.get_child()
        if child is None:
            return 1
        minimum_width, _natural_width, _minimum_baseline, _natural_baseline = (
            child.measure(Gtk.Orientation.HORIZONTAL, -1)
        )
        return max(minimum_width, 1)

    def apply_dimensions(self) -> bool:
        height = self._read_bounded_setting(
            "bar_height", MIN_BAR_HEIGHT, MAX_BAR_HEIGHT, 2
        )
        icon_size = self._read_bounded_setting(
            "icon_size", MIN_ICON_SIZE, MAX_ICON_SIZE, 1
        )
        width_percent = self._read_bounded_setting(
            "bar_width_percent",
            MIN_BAR_WIDTH_PERCENT,
            MAX_BAR_WIDTH_PERCENT,
            5,
        )
        effective_icon_size = min(icon_size, max(MIN_ICON_SIZE, height - ICON_VERTICAL_INSETS))
        root = getattr(self, "_panel_root", None) or self.get_child()
        if isinstance(root, Gtk.Box):
            root.set_spacing(max(2, min(8, height // 8)))
            if height <= 36:
                root.add_css_class("compact-bar")
            else:
                root.remove_css_class("compact-bar")
        if hasattr(self, "kai"):
            self.kai.apply_config(self._read_kai_config(), bar_height=height)
        if hasattr(self, "_search_entry"):
            search_height = min(30, max(22, round(height * 0.32)))
            self._search_entry.set_size_request(-1, search_height)
        title_size = self._read_bounded_setting("media_title_size", 8, 20, 1)
        artist_size = self._read_bounded_setting("media_artist_size", 7, 18, 1)
        effective_title_size, effective_artist_size = self._effective_media_text_sizes(
            title_size, artist_size, height
        )
        self._media_text_css.load_from_data(
            (
                ".kairos-panel .media-track-title "
                f"{{ font-size: {effective_title_size}px; }} "
                ".kairos-panel .media-track-artist "
                f"{{ font-size: {effective_artist_size}px; }}"
            ).encode("utf-8")
        )
        if hasattr(self, "_media_controls_box"):
            self._media_controls_box.set_spacing(
                self._read_bounded_setting("media_control_spacing", 0, 12, 1)
            )
        for icon in self._toolbar_icons:
            icon.set_pixel_size(effective_icon_size)
            icon.set_size_request(effective_icon_size, effective_icon_size)
        media_control_size = self._read_bounded_setting(
            "media_control_size", MIN_ICON_SIZE, 36, 1
        )
        effective_media_control_size = min(
            media_control_size, max(MIN_ICON_SIZE, height - ICON_VERTICAL_INSETS)
        )
        for icon in self._media_control_icons:
            icon.set_pixel_size(effective_media_control_size)
            icon.set_size_request(
                effective_media_control_size, effective_media_control_size
            )
        media_cover_size = self._read_bounded_setting(
            "media_cover_size", MIN_ICON_SIZE, MAX_ICON_SIZE, 1
        )
        effective_media_cover_size = min(
            media_cover_size, max(MIN_ICON_SIZE, height - ICON_VERTICAL_INSETS)
        )
        media_idle_size = min(effective_icon_size, effective_media_cover_size)
        if hasattr(self, "_media_idle_icon"):
            self._media_idle_icon.set_pixel_size(media_idle_size)
            self._media_idle_icon.set_size_request(media_idle_size, media_idle_size)
        if hasattr(self, "_media_cover_sizer"):
            self._media_cover_sizer.set_size_request(
                effective_media_cover_size, effective_media_cover_size
            )
        if hasattr(self, "_media_cover_box"):
            self._media_cover_box.set_size_request(
                effective_media_cover_size, effective_media_cover_size
            )
        if hasattr(self, "_media_anchor_button"):
            self._media_anchor_button.set_size_request(
                effective_media_cover_size,
                effective_media_cover_size,
            )
        if hasattr(self, "_color_chip_button"):
            chip_size = min(18, max(14, height - ICON_VERTICAL_INSETS))
            self._color_chip_button.set_size_request(chip_size, chip_size)
            swatch_size = max(12, chip_size - 4)
            self._color_chip_swatch.set_content_width(swatch_size)
            self._color_chip_swatch.set_content_height(swatch_size)

        if root is not None:
            minimum_height, _natural_height, _min_baseline, _natural_baseline = (
                root.measure(Gtk.Orientation.VERTICAL, -1)
            )
            if minimum_height > height:
                LOGGER.warning(
                    "Configured bar height %d px is below the GTK content minimum %d px",
                    height,
                    minimum_height,
                )

        screen = self.window_manager.screen_size()
        if screen is not None:
            requested_width = round(screen[0] * width_percent / 100)
            width = min(
                screen[0],
                max(requested_width, self._minimum_content_width()),
            )
        else:
            width = -1

        self.set_size_request(width, height)
        self._schedule_movement_geometry()
        self._update_dimension_value_labels()

        if (
            self.window_manager.supports_x11()
            and self.get_surface() is not None
        ):
            return self.window_manager.configure_dock(
                self.settings.get("position", "bottom"),
                width_percent=width_percent,
                height=height,
                minimum_width=self._minimum_content_width(),
            )
        if self.window_manager.layer_shell_configured:
            return self.window_manager.configure_layer_shell(
                self.settings.get("position", "bottom"),
                width_percent=width_percent,
                height=height,
            )
        self.queue_resize()
        return False

    @staticmethod
    def _effective_media_text_sizes(
        title_size: int, artist_size: int, bar_height: int
    ) -> tuple[int, int]:
        available_height = max(16, bar_height - ICON_VERTICAL_INSETS)
        requested_height = title_size + artist_size
        scale = min(1.0, available_height / max(requested_height, 1))
        return max(8, round(title_size * scale)), max(7, round(artist_size * scale))

    @staticmethod
    def _window_surfaces(
        theme_css: str,
        panel_color: str,
        panel_rgba: Gdk.RGBA,
        popover_color: str | None,
        popover_rgba: Gdk.RGBA | None,
        *,
        include_panel: bool = True,
    ) -> tuple[Surface, ...]:
        """Window-background surfaces the theme paints, with their current alpha.

        Selectors come from the generated CSS itself (every rule painting that
        color), so a popover class added to the theme follows the slider.
        """
        surfaces: list[Surface] = []
        # Only the panel itself: other rules may reuse the same literal color.
        panel_selectors = [
            selector for selector in selectors_painted_with(theme_css, panel_color)
            if selector == ".kairos-panel"
        ]
        if include_panel and panel_selectors:
            surfaces.append(Surface(
                tuple(panel_selectors),
                panel_rgba.red, panel_rgba.green, panel_rgba.blue, panel_rgba.alpha,
            ))
        if popover_color and popover_rgba is not None:
            selectors = selectors_painted_with(theme_css, popover_color)
            if selectors:
                surfaces.append(Surface(
                    tuple(selectors),
                    popover_rgba.red, popover_rgba.green, popover_rgba.blue, popover_rgba.alpha,
                ))
        return tuple(surfaces)

    def _apply_window_opacity(self) -> None:
        """Lift the alpha of the window backgrounds only (never of the controls)."""
        surfaces = list(self._opacity_surfaces)
        chat_selectors, chat_color = chat_surface_background()
        chat_rgba = Gdk.RGBA()
        if chat_selectors and chat_rgba.parse(chat_color):
            surfaces.append(Surface(
                tuple(chat_selectors),
                chat_rgba.red, chat_rgba.green, chat_rgba.blue, chat_rgba.alpha,
            ))
        percent = clamp_percent(self.settings.get("window_background_opacity", 0))
        self._opacity_css.load_from_data(
            build_window_opacity_css(percent, surfaces).encode("utf-8")
        )

    def _on_window_opacity_changed(self, scale: Gtk.Scale) -> None:
        value = clamp_percent(scale.get_value())
        if self.settings.get("window_background_opacity", 0) == value:
            return
        self._set_setting_live("window_background_opacity", value)
        self._update_dimension_value_labels()
        self._apply_window_opacity()
        self._sync_popover_preferences_to_extension()

    def _set_setting_live(self, key: str, value: object) -> None:
        """Update a setting in memory now and persist it once it settles."""
        self.settings.set(key, value, persist=False)
        if self._settings_flush_source:
            GLib.source_remove(self._settings_flush_source)
        self._settings_flush_source = GLib.timeout_add(
            SETTINGS_FLUSH_DELAY_MS, self._flush_settings
        )

    def _flush_settings(self) -> bool:
        self._settings_flush_source = 0
        self.settings.flush()
        return GLib.SOURCE_REMOVE

    def _on_bar_height_changed(self, scale: Gtk.Scale) -> None:
        self._set_setting_live("bar_height", round(scale.get_value()))
        self.apply_dimensions()

    def _on_icon_size_changed(self, scale: Gtk.Scale) -> None:
        self._set_setting_live("icon_size", round(scale.get_value()))
        self.apply_dimensions()

    def _on_media_control_size_changed(self, scale: Gtk.Scale) -> None:
        self._set_setting_live("media_control_size", round(scale.get_value()))
        self.apply_dimensions()

    def _on_media_cover_size_changed(self, scale: Gtk.Scale) -> None:
        self._set_setting_live("media_cover_size", round(scale.get_value()))
        self.apply_dimensions()

    def _on_media_title_size_changed(self, scale: Gtk.Scale) -> None:
        self._set_setting_live("media_title_size", round(scale.get_value()))
        self.apply_dimensions()

    def _on_media_artist_size_changed(self, scale: Gtk.Scale) -> None:
        self._set_setting_live("media_artist_size", round(scale.get_value()))
        self.apply_dimensions()

    def _on_media_control_spacing_changed(self, scale: Gtk.Scale) -> None:
        self._set_setting_live("media_control_spacing", round(scale.get_value()))
        self.apply_dimensions()

    def _on_clipboard_panel_width_changed(self, scale: Gtk.Scale) -> None:
        self._set_setting_live("clipboard_panel_width", round(scale.get_value()))
        self._update_dimension_value_labels()

    def _toggle_preferences_window(self, _button: Gtk.Button) -> None:
        """Toggle preferences from its stable toolbar anchor."""
        preferences = self._preferences_window
        anchor = self._settings_button
        if is_popover_open(preferences):
            popdown_popover(preferences)
            return

        # A Gtk.Popover must remain parented to a widget in the mapped window.
        # Repair the anchor if another lifecycle operation detached it.
        if preferences.get_parent() != anchor:
            parent = preferences.get_parent()
            if parent is not None:
                preferences.unparent()
            preferences.set_parent(anchor)

        if anchor.get_root() != self:
            LOGGER.warning("Cannot open preferences: toolbar anchor is not rooted")
            return

        self.present()
        popup_popover(preferences)
        if not preferences.get_visible():
            LOGGER.warning("GTK did not present the preferences popover")

    def _close_preferences_popover(self, _button: Gtk.Button) -> None:
        """Close the preferences popover without exiting Kairos Bar."""
        preferences = getattr(self, "_preferences_window", None)
        if preferences is not None:
            popdown_popover(preferences)

    def _close_application(self, _button: Gtk.Button) -> None:
        application = self.get_application()
        if application is not None:
            application.quit()

    def _show_media_popover(self, button: Gtk.Button) -> None:
        current = getattr(button, "_kairos_media_popover", None)
        if is_popover_open(current):
            popdown_popover(current)
            return
        if current is not None and current.get_visible():
            popup_popover(current)
            return
        from kairos_bar.interface.media_popover import create_media_popover

        create_media_popover(
            button,
            self.media_player,
            bar_position=str(self.settings.get("position", "bottom")),
        )

    def _show_module_popup(
        self, button: Gtk.Button, module: str, title: str
    ) -> None:
        from kairos_bar.interface.phase3 import make_module_popover

        current = getattr(button, "_kairos_module_popover", None)
        if is_popover_open(current):
            popdown_popover(current)
            return
        make_module_popover(
            button,
            module,
            title,
            self.settings,
            self.timer_service,
            self.clipboard_history,
            self.media_player,
            bar_height=int(self.settings.get("bar_height", BAR_HEIGHT)),
            on_color_selected=self._on_picker_color_selected,
            on_profile_selected=self._apply_flow_profile,
            on_bible_read=getattr(self.get_application(), "on_bible_read", None),
            notes_store=self.notes_store,
            theme_mode=self.theme_manager.theme,
            on_notes_controller=self._set_active_notes_controller,
        )
        if module == "bible":
            application = self.get_application()
            if application is not None and hasattr(application, "on_bible_opened"):
                application.on_bible_opened()

    def _restore_active_flow_kai_behavior(self) -> None:
        from kairos_bar.core.kairos_flow import get_profiles

        active_name = self.settings.get("active_flow_profile", "")
        profile = next(
            (item for item in get_profiles(self.settings) if item["name"] == active_name),
            None,
        )
        self._apply_flow_kai_behavior(
            profile.get("kai_behavior", "default") if profile else "default"
        )

    def _apply_flow_profile(
        self, name: str, modules: list[str], kai_behavior: str = "default"
    ) -> None:
        selected = [module for module in modules if module in self._module_widgets]
        self.settings.set("visible_modules", selected)
        self.settings.set("active_flow_profile", name)
        for module, widget in self._module_widgets.items():
            widget.set_visible(module in selected)
        self._apply_flow_kai_behavior(kai_behavior)
        self.apply_dimensions()
        application = self.get_application()
        if application is not None:
            application.settings.set("flow_last_suggested", "")

    def _apply_flow_kai_behavior(self, behavior: str = "default") -> None:
        """Apply a profile-scoped Kai preset without changing global preferences."""
        kai = getattr(self, "kai", None)
        if kai is None:
            return
        behavior = behavior if behavior in {"default", "discreet", "interactive", "cold"} else "default"
        if hasattr(kai, "set_cold_mode"):
            kai.set_cold_mode(
                behavior == "cold"
                or (behavior == "default" and bool(self.settings.get("kai_cold_mode", False)))
            )
        elif behavior == "cold":
            behavior = "default"

        apply_personality = getattr(kai, "apply_personality_settings", None)
        if not callable(apply_personality):
            return

        class _ProfileSettings:
            def __init__(self, base, selected_behavior):
                self.base = base
                self.selected_behavior = selected_behavior

            def get(self, key, default=None):
                if key == "kai_work_mode" and self.selected_behavior in {"discreet", "interactive"}:
                    return self.selected_behavior
                return self.base.get(key, default)

        apply_personality(_ProfileSettings(self.settings, behavior))

    def _switch_to_suggested_profile(self, name: str) -> None:
        from kairos_bar.core.kairos_flow import get_profiles

        profile = next(
            (item for item in get_profiles(self.settings) if item["name"] == name),
            None,
        )
        if profile is not None:
            self._apply_flow_profile(
                name, profile["modules"], profile.get("kai_behavior", "default")
            )

    def _on_position_toggled(self, button: Gtk.ToggleButton, position: str) -> None:
        if not button.get_active() or position not in POSITIONS:
            return
        if position == self.settings.get("position", "bottom"):
            return
        self.settings.set("position", position)
        if getattr(self, "_active_notes_controller", None) is not None:
            self._active_notes_controller.flush_save()
            self._active_notes_controller = None
        if hasattr(self, "_kai_dialog"):
            self._kai_dialog.update_position(position)
        if hasattr(self, "_kai_popover"):
            self._kai_popover.update_position(position)
        if hasattr(self, "_preferences_window"):
            self._preferences_window.set_position(
                Gtk.PositionType.BOTTOM
                if position == "top"
                else Gtk.PositionType.TOP
            )
        for button in self._module_widgets.values():
            module_popover = getattr(button, "_kairos_module_popover", None)
            if module_popover is not None:
                module_popover.set_position(
                    Gtk.PositionType.BOTTOM
                    if position == "top"
                    else Gtk.PositionType.TOP
                )
            media_popover = getattr(button, "_kairos_media_popover", None)
            if media_popover is not None:
                media_popover.set_position(
                    Gtk.PositionType.BOTTOM
                    if position == "top"
                    else Gtk.PositionType.TOP
                )
        self.apply_dimensions()

    def present_kai_message(self, message: KaiMessage) -> None:
        """Queue a message; only timers and deferred messages wake sleeping Kai."""
        if self.kai.is_sleeping:
            deferred = time.monotonic() - message.created_at >= 30.0
            if (
                message.source in {"timer", "holy_touch", "productivity_reminders", "delayed"}
                or deferred
            ):
                self.kai.wake_for_message(message.effective_duration_ms)
        self._kai_dialog.enqueue(message)

    def dismiss_kai_messages(self, sources: set[str] | frozenset[str]) -> int:
        return self._kai_dialog.dismiss_sources(sources)

    def _kai_message_ui_available(self) -> bool:
        if not hasattr(self, "kai") or self.kai.is_sleeping:
            return False
        if self.kai.movement.owner in {"drag", "receive", "processing"}:
            return False

        popovers = [
            getattr(self, "_kai_popover", None),
            getattr(self, "_preferences_window", None),
            getattr(self, "_color_popover", None),
        ]
        for widget in self._module_widgets.values():
            popovers.append(getattr(widget, "_kairos_module_popover", None))
            popovers.append(getattr(widget, "_kairos_media_popover", None))
        return not any(
            popover is not None and popover.get_visible()
            for popover in popovers
        )

    def _kai_autonomous_movement_available(self) -> bool:
        """Keep idle motion away from every open Kai/app popover or dialog."""
        if not self._kai_message_ui_available():
            return False
        dialog = getattr(self, "_kai_dialog", None)
        return dialog is None or not dialog.get_visible()

    def _on_kai_choice_toggled(
        self, button: Gtk.ToggleButton, key: str, value: str
    ) -> None:
        if not button.get_active():
            return
        if self.settings.get(key) != value:
            self.settings.set(key, value)
            if hasattr(self, "kai"):
                self.kai.apply_personality_settings(self.settings)

    def _on_kai_switch_toggled(
        self, switch: Gtk.Switch, _pspec: object, key: str
    ) -> None:
        self.settings.set(key, switch.get_active())
        if hasattr(self, "kai"):
            self.kai.apply_personality_settings(self.settings)

    def _on_kai_animation_intensity_changed(self, scale: Gtk.Scale) -> None:
        value = int(round(scale.get_value()))
        if self.settings.get("kai_animation_intensity", 100) != value:
            self._set_setting_live("kai_animation_intensity", value)
            self._update_dimension_value_labels()
            if hasattr(self, "kai"):
                self.kai.apply_personality_settings(self.settings)

    def _open_welcome_window(self, *, force: bool = False) -> None:
        from kairos_bar.interface.welcome_window import show_welcome_window

        show_welcome_window(self.get_application(), self.settings, force=force)

    def _on_blur_my_shell_toggled(
        self, switch: Gtk.Switch, _property: object
    ) -> None:
        self.settings.set("blur_my_shell_enabled", switch.get_active())
        self._sync_blur_my_shell_controls()
        self._apply_theme(self.theme_manager.theme, persist=False)

    def _sync_blur_my_shell_controls(self) -> None:
        enabled = bool(self.settings.get("blur_my_shell_enabled", True))
        if hasattr(self, "_blur_my_shell_switch"):
            self._blur_my_shell_switch.set_active(enabled)
        if hasattr(self, "_blur_hint_label"):
            self._blur_hint_label.set_text(
                "Personalize barra e popovers no Gestor de Extensões (Kairos Blur)"
                if self._blur_my_shell_active
                else "Ative a extensão Kairos Blur no GNOME Shell"
            )

    def _on_kai_message_action(self, action, _message: KaiMessage) -> None:
        if action.name == "application":
            application = self.get_application()
            if application is not None and action.target:
                application.activate_action(
                    action.target, GLib.Variant("s", action.value)
                )
            return
        if action.name == "open_module":
            button = self._module_widgets.get(action.target)
            module_info = MODULES.get(action.target)
            if button is not None and module_info is not None:
                self._show_module_popup(button, action.target, module_info[1])

    def _on_kai_speech_changed(self, switch: Gtk.Switch, _property: object) -> None:
        enabled = switch.get_active()
        self.settings.set("kai_speech_enabled", enabled)
        if not enabled and hasattr(self, "_kai_dialog"):
            self._kai_dialog.dismiss_sources({
                "spontaneous", "music_mpris", "kai_return", "petting",
                "holy_book_absence", "holy_book_reading", "holy_book_return",
                "manual_drag",
            })

    def _on_clock_changed(self, switch: Gtk.Switch, _property: object) -> None:
        visible = switch.get_active()
        self.settings.set("show_clock", visible)
        self.clock.set_visible(visible)
        self._schedule_movement_geometry()

    def _set_active_notes_controller(self, controller) -> None:
        self._active_notes_controller = controller

    def _on_theme_toggled(self, button: Gtk.ToggleButton, mode: str) -> None:
        if button.get_active() and mode != self.theme_manager.theme:
            self._apply_theme(mode, persist=True)

    def _popover_preference_color(self) -> str:
        saved = normalize_rgba_color(
            str(self.settings.get("background_color", DEFAULT_BACKGROUND_COLOR))
        )
        customized = bool(self.settings.get("background_color_customized", False))
        if customized and saved:
            return self._display_hex(saved)
        return "#F5F6F4" if self.theme_manager.theme == THEME_WHITE else "#1C1E1C"

    def _sync_popover_preferences_to_extension(self, color: str | None = None) -> None:
        if not self._blur_my_shell_active:
            return
        selected_color = self._display_hex(color or self._popover_preference_color())
        self._blur_my_shell.set_target_config(
            "popovers",
            {
                "tintColor": selected_color,
                "tintOpacity": clamp_percent(
                    self.settings.get("window_background_opacity", 0)
                ),
            },
        )

    def _sync_popover_preferences_from_extension(self, status: dict) -> None:
        config = status.get("popovers", {})
        if not isinstance(config, dict) or config.get("tintConfigured") is False:
            return
        changed = False
        opacity = config.get("tintOpacity")
        if isinstance(opacity, int) and not isinstance(opacity, bool):
            opacity = clamp_percent(opacity)
            if self.settings.get("window_background_opacity", 0) != opacity:
                if hasattr(self, "_settings_flush_source"):
                    self._set_setting_live("window_background_opacity", opacity)
                else:
                    self.settings.set("window_background_opacity", opacity)
                changed = True
                scale = getattr(self, "_window_opacity_scale", None)
                if scale is not None and round(scale.get_value()) != opacity:
                    scale.set_value(opacity)
        color = normalize_rgba_color(str(config.get("tintColor", "")))
        if color:
            color_hex = self._display_hex(color)
            default_color = (
                "#F5F6F4" if self.theme_manager.theme == THEME_WHITE else "#1C1E1C"
            )
            customized = bool(self.settings.get("background_color_customized", False))
            current_color = self._display_hex(
                str(self.settings.get("background_color", DEFAULT_BACKGROUND_COLOR))
            )
            if not (not customized and color_hex == default_color):
                if color_hex != current_color or not customized:
                    self.settings.set("background_color", color_hex)
                    self.settings.set("background_color_customized", True)
                    changed = True
                    self._sync_background_color_controls(color_hex)
        if changed:
            self._update_dimension_value_labels()
            if hasattr(self, "_opacity_surfaces"):
                self._apply_window_opacity()

    def _apply_theme(self, mode: str, *, persist: bool = True) -> None:
        if persist:
            self.theme_manager.set_theme(mode)
        theme_background = "#F5F6F4" if mode == THEME_WHITE else "#000000"
        saved_background = normalize_rgba_color(
            str(self.settings.get("background_color", DEFAULT_BACKGROUND_COLOR))
        )
        background_customized = bool(
            self.settings.get("background_color_customized", False)
        ) or (saved_background is not None and saved_background.upper() != DEFAULT_BACKGROUND_COLOR)
        panel_background = (
            saved_background if background_customized and saved_background
            else theme_background
        )
        css_panel_background = panel_background
        rgba = Gdk.RGBA()
        rgba.parse(panel_background)
        # Preserve foreground contrast based on the user's chosen base color
        # even when bar blur sets the surface background alpha to 0.
        panel_text, panel_muted = _color_foreground(rgba)

        blur_enabled = bool(self.settings.get("blur_my_shell_enabled", True))
        if self._blur_my_shell_active:
            self._blur_my_shell.set_bridge_enabled(blur_enabled)

        bar_blur_active = (
            blur_enabled
            and self._blur_my_shell_active
            and getattr(self, "_blur_bar_enabled_in_ext", True)
        )
        popovers_blur_active = (
            blur_enabled
            and self._blur_my_shell_active
            and getattr(self, "_blur_popovers_enabled_in_ext", True)
        )
        if bar_blur_active:
            rgba.alpha = 0.0
            css_panel_background = rgba.to_string()

        # Track real popover backgrounds in both modes. Without compositor
        # blur they are opaque; with blur they start at the theme's 18% alpha.
        popover_base = (
            panel_background
            if popovers_blur_active and background_customized
            else ("#F5F6F4" if mode == THEME_WHITE else "#1C1E1C")
        )
        self._sync_popover_preferences_to_extension(popover_base)
        popover_rgba = Gdk.RGBA()
        popover_rgba.parse(popover_base)
        popover_rgba.alpha = 0.18 if popovers_blur_active else 1.0
        popover_surface_color = (
            popover_rgba.to_string() if popovers_blur_active else popover_base
        )
        popover_background: str | None = (
            popover_surface_color if popovers_blur_active else None
        )
        theme_css = build_theme_css(
            mode,
            panel_background=css_panel_background,
            panel_text=panel_text,
            panel_muted=panel_muted,
            popover_background=popover_background,
        )
        self._theme_css.load_from_data(theme_css.encode("utf-8"))
        self._opacity_surfaces = self._window_surfaces(
            theme_css,
            css_panel_background,
            rgba,
            popover_surface_color,
            popover_rgba,
            # While bar blur is active, bar color/opacity belong exclusively
            # to Kairos Blur; keep .kairos-panel transparent at alpha 0.
            include_panel=not bar_blur_active,
        )
        self._apply_window_opacity()
        if getattr(self, "_active_notes_controller", None) is not None:
            self._active_notes_controller.apply_theme(mode)
        for btn_mode, btn in getattr(self, "_theme_buttons", {}).items():
            target_state = btn_mode == mode
            if btn.get_active() != target_state:
                btn.set_active(target_state)
        if not background_customized:
            self._sync_background_color_controls(panel_background)

    def _apply_background_color(self, color: str) -> None:
        normalized = normalize_rgba_color(color)
        if normalized is None:
            return
        self.settings.set("background_color", normalized)
        self.settings.set("background_color_customized", True)
        self._sync_background_color_controls(normalized)
        self._apply_theme(self.theme_manager.theme, persist=False)

    def _on_reset_background_color(self, _button: Gtk.Button) -> None:
        self.settings.set("background_color", DEFAULT_BACKGROUND_COLOR)
        self.settings.set("background_color_customized", False)
        theme_default = "#F5F6F4" if self.theme_manager.theme == THEME_WHITE else DEFAULT_BACKGROUND_COLOR
        self._sync_background_color_controls(theme_default)
        self._apply_theme(self.theme_manager.theme, persist=False)

    def _sync_background_color_controls(self, color: str) -> None:
        display_hex = self._display_hex(color)
        if hasattr(self, "_background_hex_entry") and self._background_hex_entry.get_text() != display_hex:
            self._background_hex_entry.handler_block(self._background_hex_handler)
            self._background_hex_entry.set_text(display_hex)
            self._background_hex_entry.handler_unblock(self._background_hex_handler)
            self._background_hex_entry.remove_css_class("invalid-color")
        if hasattr(self, "_color_chooser"):
            rgba = Gdk.RGBA()
            if rgba.parse(color):
                self._color_chooser.handler_block(self._color_chooser_handler)
                self._color_chooser.set_rgba(rgba)
                self._color_chooser.handler_unblock(self._color_chooser_handler)
        if hasattr(self, "_background_color_preview"):
            self._background_color_preview.queue_draw()

    def _on_background_hex_changed(self, entry: Gtk.Entry) -> None:
        color = normalize_rgba_color(entry.get_text())
        entry.remove_css_class("invalid-color")
        if color is None:
            if entry.get_text().strip():
                entry.add_css_class("invalid-color")
            return
        if (
            color != self.settings.get("background_color")
            or not self.settings.get("background_color_customized", False)
        ):
            self._apply_background_color(color)

    def _on_background_color_picked(self, chooser, _property=None) -> None:
        rgba = chooser.get_rgba()
        color = _rgba_string(
            round(rgba.red * 255),
            round(rgba.green * 255),
            round(rgba.blue * 255),
            round(rgba.alpha, 3),
        )
        if (
            color != self.settings.get("background_color")
            or not self.settings.get("background_color_customized", False)
        ):
            self._apply_background_color(color)

    def _update_clock(self) -> bool:
        now = datetime.now().astimezone()
        self.clock.set_text(now.strftime("%a, %d %b  •  %H:%M"))
        # Default quiet period: 22:00–06:00 local time; settings can change it.
        def _minutes(value: str, fallback: int) -> int:
            try:
                hour_text, minute_text = str(value).split(":", 1)
                hour, minute = int(hour_text), int(minute_text)
                if 0 <= hour <= 23 and 0 <= minute <= 59:
                    return hour * 60 + minute
            except (TypeError, ValueError):
                pass
            return fallback
        start = _minutes(self.settings.get("kai_sleep_start", "22:00"), 22 * 60)
        end = _minutes(self.settings.get("kai_sleep_end", "06:00"), 6 * 60)
        current = now.hour * 60 + now.minute
        schedule_active = (start <= current < end) if start < end else (current >= start or current < end)
        self.kai.set_sleep_condition("schedule", schedule_active)
        self.kai.set_sleep_condition(
            "study_mode", self.settings.get("active_flow_profile", "") == "Study Mode",
            wake_delay=180,
        )
        if time.monotonic() - self._fullscreen_poll_last_at >= 5.0:
            self._fullscreen_poll_last_at = time.monotonic()
            from kairos_bar.core.kairos_flow import check_fullscreen_state
            check_fullscreen_state(self.kai)
        self.kai.check_idle_behavior(
            flow_active="kairos_flow" in self.settings.get("visible_modules", [])
        )
        return GLib.SOURCE_CONTINUE
