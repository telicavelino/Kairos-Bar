"""First native Windows dock shell: AppBar, Acrylic and the shared Kai runtime."""

from __future__ import annotations

from pathlib import Path
import ctypes
from ctypes import wintypes
import math
import threading
import time
import uuid
from urllib.parse import quote_plus

from PySide6.QtCore import Qt, QTimer, QSettings, QStandardPaths, QUrl, QSize, QEvent
from PySide6.QtGui import QColor, QPainter, QDesktopServices, QIcon, QCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QFrame,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSlider,
    QScrollArea,
    QLineEdit,
    QSystemTrayIcon,
    QMenu,
    QVBoxLayout,
    QWidget,
    QApplication,
)

from kairos_bar.core.backdrop import BackdropMode, BackdropPreferences
from kairos_bar.core.kai_behavior import KaiBehavior
from kairos_bar.core.synapse_runtime import SynapseRuntime
from kairos_bar.core.kai_affect import KaiAffectEngine
from kairos_bar.core.kai_messages import KaiMessage, KaiMessageAction, KaiMessageCategory, KaiMessageQueue
from kairos_bar.core.kai_runtime import KaiBehaviorCoordinator, KaiRuntime
from kairos_bar.core.kai_state import KaiConfig, KaiState
from kairos_bar.core.kai_stimuli import KaiStimuli
from kairos_bar.core.browser_content import BrowserContentMonitor
from kairos_bar.core.kai_movement import KaiMovement, KaiIdleMovementPolicy
from kairos_bar.interface.qt.dispatcher import QtOwnerThreadDispatcher
from kairos_bar.interface.qt.kai_widget import KaiCanvas, KaiQtAnimator
from kairos_bar.interface.qt.kai_chat_window import KaiChatWindow
from kairos_bar.interface.qt.file_converter import QtFileConverterDialog
from kairos_bar.interface.qt.icon_utils import install_press_feedback, symbolic_icon
from kairos_bar.interface.qt.theme import apply_app_theme, palette_for, resolve_theme_mode
from kairos_bar.interface.qt.windows_modules import WindowsModuleHub
from kairos_bar.interface.qt.windows_services import WindowsTimerService
from kairos_bar.interface.qt.welcome_dialog import WindowsWelcomeDialog
from kairos_bar.core.settings import Settings
from kairos_bar.core.holy_touch import HolyTouchScheduler, LocalBibleProvider
from kairos_bar.core.kai_personality import KaiPersonality, KaiPettingTracker
from kairos_bar.platform.windows.appbar import ScreenRect, Win32AppBar
from kairos_bar.platform.windows.backdrop import apply_system_backdrop


APP_VERSION = "0.1.7a1"
WM_SETTINGCHANGE = 0x001A
WM_DISPLAYCHANGE = 0x007E
WM_DPICHANGED = 0x02E0


class BackdropPreferencesDialog(QDialog):
    """Full Windows preferences, following the Linux control groups."""

    def __init__(
        self,
        settings: QSettings,
        parent: QWidget | None = None,
        on_live_change=None,
        app_settings: Settings | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Kairos Bar · Preferências")
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumSize(340, 400)
        self.resize(388, 560)
        self._settings = settings
        self._app_settings = app_settings if app_settings is not None else getattr(parent, "app_settings", None)
        self._on_live_change = on_live_change
        self._palette = palette_for(str(settings.value("appearance/theme", "dark")))
        self._background_customized = settings.value("bar/background_customized", False, type=bool)
        self._background_color = str(settings.value("bar/background_color", self._palette.panel)) if self._background_customized else self._palette.panel
        self._sliders: dict[str, QSlider] = {}
        self._slider_value_labels: list[QLabel] = []
        self._snapshot = self._capture_snapshot()

        self._heading_label = QLabel("PREFERÊNCIAS", self)
        self._shutdown_button = QPushButton(self)
        self._shutdown_button.setIconSize(QSize(15, 15)); self._shutdown_button.setFixedSize(28, 28)
        self._shutdown_button.setProperty("variant", "ghost")
        self._shutdown_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._shutdown_button.setToolTip("Sair da Kairos Bar")
        self._shutdown_button.clicked.connect(lambda: parent.close() if parent is not None else QApplication.quit())
        self._close_button = QPushButton(self)
        self._close_button.setIconSize(QSize(15, 15)); self._close_button.setFixedSize(28, 28)
        self._close_button.setProperty("variant", "ghost")
        self._close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._close_button.setToolTip("Fechar preferências"); self._close_button.clicked.connect(self.reject)
        self._welcome_button = QPushButton(self)
        self._welcome_button.setIconSize(QSize(15, 15)); self._welcome_button.setFixedSize(28, 28)
        self._welcome_button.setProperty("variant", "ghost")
        self._welcome_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._welcome_button.setToolTip("Rever ecrã de boas-vindas")
        self._welcome_button.clicked.connect(self._open_welcome)
        header = QHBoxLayout(); header.setContentsMargins(2, 0, 2, 2); header.setSpacing(4)
        header.addWidget(self._heading_label); header.addStretch(1); header.addWidget(self._shutdown_button); header.addWidget(self._welcome_button); header.addWidget(self._close_button)

        self._content_widget = QWidget()
        content = self._content_widget
        body = QVBoxLayout(content); body.setContentsMargins(2, 2, 6, 4); body.setSpacing(10)

        general = QGroupBox("Geral")
        form = QFormLayout(general); form.setSpacing(9); form.setLabelAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self.edge = QComboBox(); self.edge.addItem("Inferior", "bottom"); self.edge.addItem("Superior", "top")
        self.edge.setCurrentIndex(max(0, self.edge.findData(str(settings.value("bar/edge", "bottom")))))
        form.addRow("Posição da barra", self.edge)
        self.show_clock = QCheckBox("Mostrar relógio"); self.show_clock.setChecked(settings.value("bar/show_clock", True, type=bool)); form.addRow(self.show_clock)
        self.startup = QCheckBox("Iniciar com o Windows"); self.startup.setChecked(settings.value("startup/enabled", False, type=bool)); form.addRow(self.startup)
        self.theme = QComboBox(); self.theme.addItem("Escuro", "dark"); self.theme.addItem("Claro", "white")
        self.theme.setCurrentIndex(max(0, self.theme.findData(str(settings.value("appearance/theme", "dark")))))
        form.addRow("Tema", self.theme)
        self.color_button = QPushButton(self._background_color)
        self.color_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._refresh_color_button()
        self.reset_color_button = QPushButton("Repor")
        self.reset_color_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.reset_color_button.setToolTip("Usar a cor padrão do tema")
        self.reset_color_button.clicked.connect(self._reset_background_color)
        self.color_button.clicked.connect(self._choose_background_color)
        color_row = QHBoxLayout(); color_row.setSpacing(6); color_row.addWidget(self.color_button, 1); color_row.addWidget(self.reset_color_button)
        form.addRow("Cor de fundo", color_row)
        self.review_welcome_button = QPushButton("Rever ecrã de boas-vindas")
        self.review_welcome_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.review_welcome_button.setProperty("variant", "ghost")
        self.review_welcome_button.clicked.connect(self._open_welcome)
        form.addRow(self.review_welcome_button)
        self.edge.currentIndexChanged.connect(self._emit_live_change)
        self.show_clock.toggled.connect(self._emit_live_change)
        self.theme.currentIndexChanged.connect(self._theme_changed)
        body.addWidget(general)

        sizing = QGroupBox("Personalização")
        sizing_form = QFormLayout(sizing); sizing_form.setSpacing(8)
        self._add_slider(sizing_form, "bar/height", "Altura da barra", 44, 84, 56)
        self._add_slider(sizing_form, "appearance/icon_size", "Tamanho dos ícones", 12, 32, 20)
        self._add_slider(sizing_form, "appearance/media_control_size", "Controlos de media", 12, 36, 14)
        self._add_slider(sizing_form, "appearance/media_cover_size", "Cover art", 12, 48, 20)
        self._add_slider(sizing_form, "appearance/media_title_size", "Título da música", 8, 20, 12)
        self._add_slider(sizing_form, "appearance/media_artist_size", "Artista", 7, 18, 10)
        self._add_slider(sizing_form, "appearance/media_control_spacing", "Espaçamento de controlos", 0, 12, 2)
        self._add_slider(sizing_form, "appearance/clipboard_width", "Largura do clipboard", 300, 960, 440, step=20)
        body.addWidget(sizing)

        acrylic_group = QGroupBox("Fundo e transparência")
        acrylic_form = QFormLayout(acrylic_group); acrylic_form.setSpacing(8)
        self.acrylic = QCheckBox("Ativar Acrylic (Windows 11)"); self.acrylic.setChecked(settings.value("backdrop/enabled", False, type=bool)); acrylic_form.addRow(self.acrylic)
        self.tint = QSlider(Qt.Orientation.Horizontal); self.tint.setRange(0, 100); self.tint.setValue(int(settings.value("backdrop/tint_opacity", 100)))
        self.tint_value = QLabel(f"{self.tint.value()}%")
        self.tint_value.setMinimumWidth(40)
        self.tint_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._slider_value_labels.append(self.tint_value)
        self.tint.valueChanged.connect(lambda v: (self.tint_value.setText(f"{v}%"), self._emit_live_change()))
        self.acrylic.toggled.connect(self._emit_live_change)
        tint_row = QWidget(); tint_row.setStyleSheet("background: transparent;")
        tint_layout = QHBoxLayout(tint_row); tint_layout.setContentsMargins(0, 0, 0, 0); tint_layout.setSpacing(8)
        tint_layout.addWidget(self.tint, 1); tint_layout.addWidget(self.tint_value)
        acrylic_form.addRow("Opacidade", tint_row)
        self._acrylic_note = QLabel("O Acrylic depende dos efeitos do Windows 11. Quando indisponível, é usado um fundo opaco.")
        self._acrylic_note.setWordWrap(True)
        acrylic_form.addRow(self._acrylic_note); body.addWidget(acrylic_group)

        privacy_group = QGroupBox("Proteção e privacidade")
        privacy_form = QFormLayout(privacy_group); privacy_form.setSpacing(8)
        sb_enabled = bool(self._app_settings.get("safe_browsing_enabled", False)) if self._app_settings is not None else False
        sb_action = str(self._app_settings.get("safe_browsing_action", "tab")) if self._app_settings is not None else "tab"
        self.safe_browsing = QCheckBox("Proteção contra conteúdo adulto (Safe Browsing)")
        self.safe_browsing.setChecked(sb_enabled)
        privacy_form.addRow(self.safe_browsing)
        self.safe_browsing_action = QComboBox()
        self.safe_browsing_action.addItem("Fechar aba", "tab")
        self.safe_browsing_action.addItem("Fechar navegador", "window")
        self.safe_browsing_action.setCurrentIndex(max(0, self.safe_browsing_action.findData(sb_action)))
        self.safe_browsing_action.setEnabled(sb_enabled)
        self.safe_browsing.toggled.connect(self.safe_browsing_action.setEnabled)
        self.safe_browsing.toggled.connect(self._emit_live_change)
        self.safe_browsing_action.currentIndexChanged.connect(self._emit_live_change)
        privacy_form.addRow("Ação ao detetar", self.safe_browsing_action)
        body.addWidget(privacy_group)

        kai_group = QGroupBox("Personalidade do Kai")
        kai_form = QFormLayout(kai_group); kai_form.setSpacing(8)
        app_settings = self._app_settings
        self.kai_speech_enabled = QCheckBox("Ativar falas do Kai")
        self.kai_speech_enabled.setChecked(bool(app_settings.get("kai_speech_enabled", True)) if app_settings else True)
        kai_form.addRow(self.kai_speech_enabled)

        self.kai_reaction_frequency = QComboBox()
        for label, value in (("Baixa", "low"), ("Equilibrada", "balanced"), ("Alta", "high")):
            self.kai_reaction_frequency.addItem(label, value)
        self.kai_reaction_frequency.setCurrentIndex(max(0, self.kai_reaction_frequency.findData(str(app_settings.get("kai_reaction_frequency", "balanced")) if app_settings else "balanced")))
        kai_form.addRow("Frequência de reações", self.kai_reaction_frequency)

        self.kai_message_frequency = QComboBox()
        for label, value in (("Desligada", "off"), ("Baixa", "low"), ("Normal", "balanced"), ("Alta", "high")):
            self.kai_message_frequency.addItem(label, value)
        self.kai_message_frequency.setCurrentIndex(max(0, self.kai_message_frequency.findData(str(app_settings.get("kai_message_frequency", "balanced")) if app_settings else "balanced")))
        kai_form.addRow("Frequência de mensagens", self.kai_message_frequency)

        self.kai_work_mode = QComboBox()
        for label, value in (("Discreto", "discreet"), ("Equilibrado", "balanced"), ("Interativo", "interactive")):
            self.kai_work_mode.addItem(label, value)
        self.kai_work_mode.setCurrentIndex(max(0, self.kai_work_mode.findData(str(app_settings.get("kai_work_mode", "balanced")) if app_settings else "balanced")))
        kai_form.addRow("Modo de trabalho", self.kai_work_mode)

        self.kai_animation_intensity = QSlider(Qt.Orientation.Horizontal)
        self.kai_animation_intensity.setRange(25, 150); self.kai_animation_intensity.setSingleStep(5)
        self.kai_animation_intensity.setValue(max(25, min(150, int(app_settings.get("kai_animation_intensity", 100)) if app_settings else 100)))
        self.kai_animation_intensity_value = QLabel(f"{self.kai_animation_intensity.value()}%")
        intensity_row = QWidget(); intensity_layout = QHBoxLayout(intensity_row)
        intensity_layout.setContentsMargins(0, 0, 0, 0); intensity_layout.setSpacing(8)
        intensity_layout.addWidget(self.kai_animation_intensity, 1); intensity_layout.addWidget(self.kai_animation_intensity_value)
        self.kai_animation_intensity.valueChanged.connect(lambda value: self.kai_animation_intensity_value.setText(f"{value}%"))
        kai_form.addRow("Intensidade do Kai", intensity_row)

        self.kai_system_reactions_enabled = QCheckBox("Reações ao sistema")
        self.kai_battery_reactions_enabled = QCheckBox("Reações de bateria")
        self.kai_weather_reactions_enabled = QCheckBox("Reações meteorológicas")
        self.kai_cursor_play_enabled = QCheckBox("Brincadeiras com o cursor")
        for control, key in (
            (self.kai_system_reactions_enabled, "kai_system_reactions_enabled"),
            (self.kai_battery_reactions_enabled, "kai_battery_reactions_enabled"),
            (self.kai_weather_reactions_enabled, "kai_weather_reactions_enabled"),
            (self.kai_cursor_play_enabled, "kai_cursor_play_enabled"),
        ):
            control.setChecked(bool(app_settings.get(key, True)) if app_settings else True)
            kai_form.addRow(control)
        body.addWidget(kai_group)

        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff); scroll.setWidget(content)
        footer_sep = QFrame(self); footer_sep.setObjectName("preferencesDivider")
        save = QPushButton("Guardar"); save.setProperty("variant", "primary"); save.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        cancel = QPushButton("Cancelar"); cancel.setProperty("variant", "ghost"); cancel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        save.clicked.connect(self.accept); cancel.clicked.connect(self.reject)
        actions = QHBoxLayout(); actions.setContentsMargins(0, 4, 0, 0); actions.setSpacing(8)
        actions.addStretch(1); actions.addWidget(cancel); actions.addWidget(save)
        surface = QFrame(self); surface.setObjectName("preferencesSurface")
        layout = QVBoxLayout(surface); layout.setContentsMargins(14, 12, 14, 12); layout.setSpacing(8)
        layout.addLayout(header); layout.addWidget(scroll, 1); layout.addWidget(footer_sep); layout.addLayout(actions)
        outer = QVBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0); outer.addWidget(surface)
        self._apply_dialog_theme(str(settings.value("appearance/theme", "dark")))

    def _capture_snapshot(self) -> dict[str, object]:
        keys = (
            "bar/edge", "backdrop/enabled", "backdrop/tint_opacity",
            "bar/height", "startup/enabled", "bar/show_clock",
            "appearance/theme", "bar/background_color", "bar/background_customized",
            "appearance/icon_size", "appearance/media_control_size",
            "appearance/media_cover_size", "appearance/media_title_size",
            "appearance/media_artist_size", "appearance/media_control_spacing",
            "appearance/clipboard_width",
        )
        snapshot = {k: self._settings.value(k) for k in keys}
        if self._app_settings is not None:
            snapshot["__app_safe_browsing_enabled"] = bool(self._app_settings.get("safe_browsing_enabled", False))
            snapshot["__app_safe_browsing_action"] = str(self._app_settings.get("safe_browsing_action", "tab"))
            for key, default in (
                ("kai_speech_enabled", True), ("kai_reaction_frequency", "balanced"),
                ("kai_message_frequency", "balanced"), ("kai_work_mode", "balanced"),
                ("kai_animation_intensity", 100), ("kai_system_reactions_enabled", True),
                ("kai_battery_reactions_enabled", True), ("kai_weather_reactions_enabled", True),
                ("kai_cursor_play_enabled", True),
            ):
                snapshot[f"__app_{key}"] = self._app_settings.get(key, default)
        return snapshot

    def restore_snapshot(self) -> None:
        for key, value in self._snapshot.items():
            if key == "__app_safe_browsing_enabled":
                if self._app_settings is not None:
                    self._app_settings.set("safe_browsing_enabled", bool(value))
                continue
            if key == "__app_safe_browsing_action":
                if self._app_settings is not None:
                    self._app_settings.set("safe_browsing_action", str(value))
                continue
            if key.startswith("__app_"):
                if self._app_settings is not None:
                    self._app_settings.set(key.removeprefix("__app_"), value)
                continue
            if value is None:
                self._settings.remove(key)
            else:
                self._settings.setValue(key, value)
        self._settings.sync()

    def _emit_live_change(self, *_args) -> None:
        if callable(self._on_live_change):
            self._on_live_change(self)

    def _add_slider(self, form, key, label, minimum, maximum, default, step=1):
        slider = QSlider(Qt.Orientation.Horizontal); slider.setRange(minimum, maximum); slider.setSingleStep(step)
        slider.setPageStep(max(1, step * 2))
        slider.setValue(max(minimum, min(maximum, int(self._settings.value(key, default)))))
        value = QLabel(str(slider.value())); value.setMinimumWidth(34); value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._slider_value_labels.append(value)
        slider.valueChanged.connect(lambda number, target=value: (target.setText(str(number)), self._emit_live_change()))
        row = QWidget(); row.setStyleSheet("background: transparent;"); row_layout = QHBoxLayout(row); row_layout.setContentsMargins(0, 0, 0, 0); row_layout.setSpacing(8)
        row_layout.addWidget(slider, 1); row_layout.addWidget(value)
        form.addRow(label, row); self._sliders[key] = slider

    def _refresh_color_button(self):
        from PySide6.QtGui import QColor
        color = QColor(self._background_color)
        foreground = "#FFFFFF" if color.lightness() < 128 else "#161916"
        self.color_button.setText(self._background_color)
        self.color_button.setStyleSheet(f"QPushButton {{ background: {self._background_color}; color: {foreground}; border: 1px solid {self._palette.divider}; border-radius: 7px; padding: 5px 10px; font-weight: 600; }}")

    def _choose_background_color(self):
        from PySide6.QtGui import QColor
        color = QColorDialog.getColor(QColor(self._background_color), self, "Cor de fundo")
        if color.isValid():
            self._background_color = color.name().upper()
            self._background_customized = True
            self._refresh_color_button()
            self._emit_live_change()

    def _reset_background_color(self):
        self._background_customized = False
        self._background_color = palette_for(str(self.theme.currentData())).panel
        self._refresh_color_button()
        self._emit_live_change()

    def _apply_dialog_theme(self, mode: str) -> None:
        self._palette = palette_for(mode)
        self.setStyleSheet(
            "QDialog { background: transparent; border: none; }"
            f"QFrame#preferencesSurface {{ background: {self._palette.popover}; border: 1px solid {self._palette.border}; border-radius: 14px; }}"
            f"QFrame#preferencesDivider {{ background: {self._palette.divider}; max-height: 1px; border: 0; }}"
            f"QGroupBox {{ background: {self._palette.surface}; color: {self._palette.text}; border: 1px solid {self._palette.divider}; border-radius: 10px; margin-top: 12px; padding: 12px 10px 10px 10px; }}"
            f"QGroupBox::title {{ color: {self._palette.muted}; subcontrol-origin: margin; subcontrol-position: top left; left: 10px; padding: 0 6px; font-size: 11px; font-weight: 600; background: {self._palette.popover}; }}"
        )
        self._content_widget.setStyleSheet(
            f"QWidget {{ background: {self._palette.popover}; color: {self._palette.text}; }} "
            "QGroupBox QWidget, QGroupBox QLabel, QGroupBox QCheckBox { background: transparent; }"
        )
        self._heading_label.setStyleSheet(
            f"color: {self._palette.accent}; font-size: 12px; font-weight: 800; letter-spacing: 1.2px; background: transparent;"
        )
        self._shutdown_button.setIcon(symbolic_icon("kairos-power-symbolic.svg", idle_color=self._palette.text, hover_color=self._palette.danger_fg))
        self._close_button.setIcon(symbolic_icon("x-symbolic.svg", idle_color=self._palette.text, hover_color=self._palette.accent))
        self._welcome_button.setIcon(symbolic_icon("sun-symbolic.svg", idle_color=self._palette.text, hover_color=self._palette.accent))
        self._acrylic_note.setStyleSheet(f"color: {self._palette.muted}; font-size: 10px; background: transparent;")
        for label in self._slider_value_labels:
            label.setStyleSheet(f"color: {self._palette.muted}; font-weight: 600; background: transparent;")
        self._refresh_color_button()

    def _theme_changed(self, *_):
        mode = str(self.theme.currentData())
        if not self._background_customized:
            self._background_color = palette_for(mode).panel
        self._apply_dialog_theme(mode)
        self._emit_live_change()

    def save_preferences(self) -> None:
        self._settings.setValue("bar/edge", self.edge.currentData())
        self._settings.setValue("backdrop/enabled", self.acrylic.isChecked())
        self._settings.setValue("backdrop/tint_opacity", self.tint.value())
        self._settings.setValue("bar/height", self._sliders["bar/height"].value())
        self._settings.setValue("startup/enabled", self.startup.isChecked())
        self._settings.setValue("bar/show_clock", self.show_clock.isChecked())
        self._settings.setValue("appearance/theme", self.theme.currentData())
        self._settings.setValue("bar/background_color", self._background_color)
        self._settings.setValue("bar/background_customized", self._background_customized)
        for key, slider in self._sliders.items():
            self._settings.setValue(key, slider.value())
        if self._app_settings is not None:
            self._app_settings.set("safe_browsing_enabled", self.safe_browsing.isChecked())
            action = str(self.safe_browsing_action.currentData() or "tab")
            self._app_settings.set("safe_browsing_action", action if action in {"tab", "window"} else "tab")
            self._app_settings.set("kai_speech_enabled", self.kai_speech_enabled.isChecked())
            self._app_settings.set("kai_reaction_frequency", str(self.kai_reaction_frequency.currentData() or "balanced"))
            self._app_settings.set("kai_message_frequency", str(self.kai_message_frequency.currentData() or "balanced"))
            self._app_settings.set("kai_work_mode", str(self.kai_work_mode.currentData() or "balanced"))
            self._app_settings.set("kai_animation_intensity", self.kai_animation_intensity.value())
            self._app_settings.set("kai_system_reactions_enabled", self.kai_system_reactions_enabled.isChecked())
            self._app_settings.set("kai_battery_reactions_enabled", self.kai_battery_reactions_enabled.isChecked())
            self._app_settings.set("kai_weather_reactions_enabled", self.kai_weather_reactions_enabled.isChecked())
            self._app_settings.set("kai_cursor_play_enabled", self.kai_cursor_play_enabled.isChecked())
        self._settings.sync()


    def _open_welcome(self) -> None:
        """Reabre as boas-vindas por cima das preferências, sem tocar nas definições."""
        parent = self.parentWidget()
        if parent is None:
            return
        dialog = WindowsWelcomeDialog(parent)
        dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        QTimer.singleShot(0, dialog.raise_)
        QTimer.singleShot(0, dialog.activateWindow)
        dialog.exec()
        dialog.deleteLater()


class KaiPopoverDialog(QDialog):
    """Windows equivalent of Kai's compact, anchored conversion popover."""

    def __init__(
        self,
        parent: QWidget | None = None,
        on_convert=None,
        files=None,
    ) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self._received_files = list(files or ())
        self.conversion_requested = False
        self.setWindowTitle("Kai")
        self.setMinimumWidth(268)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        palette = palette_for(resolve_theme_mode(parent))
        self.setStyleSheet(
            "QDialog { background: transparent; border: none; }"
            f"QFrame#kaiPopoverSurface {{ background: {palette.popover}; color: {palette.text}; border: 1px solid {palette.border}; border-radius: 14px; }}"
            f"QFrame#kaiDropCard {{ background: {palette.surface}; border: 1px dashed {palette.divider}; border-radius: 10px; }}"
            f"QLabel {{ color: {palette.text}; background: transparent; }}"
        )
        title = QLabel("KAI", self)
        title.setStyleSheet(f"color: {palette.accent}; font-size: 12px; font-weight: 800; letter-spacing: 2px;")
        title.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        welcome = QPushButton(self)
        welcome.setIcon(symbolic_icon("sun-symbolic.svg", idle_color=palette.text, hover_color=palette.accent))
        welcome.setIconSize(QSize(15, 15))
        welcome.setFixedSize(26, 26)
        welcome.setProperty("variant", "ghost")
        welcome.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        welcome.setToolTip("Rever ecrã de boas-vindas")
        welcome.clicked.connect(lambda: WindowsWelcomeDialog(parent).exec() if parent is not None else None)
        close = QPushButton(self)
        close.setIcon(symbolic_icon("x-symbolic.svg", idle_color=palette.text, hover_color=palette.accent))
        close.setIconSize(QSize(15, 15))
        close.setFixedSize(26, 26)
        close.setProperty("variant", "ghost")
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.setToolTip("Fechar")
        close.clicked.connect(self.close)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(welcome)
        header.addWidget(close)

        drop_card = QFrame(self)
        drop_card.setObjectName("kaiDropCard")
        drop_layout = QVBoxLayout(drop_card)
        drop_layout.setContentsMargins(12, 11, 12, 11)
        drop_layout.setSpacing(6)
        drop_icon = QLabel(drop_card)
        drop_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        drop_icon.setPixmap(symbolic_icon("file-symbolic.svg", size=24, idle_color=palette.accent, hover_color=palette.accent).pixmap(22, 22))
        prompt_text = (
            f"{len(self._received_files)} ficheiro(s) recebido(s)"
            if self._received_files
            else "Arrasta ficheiros para o Kai"
        )
        prompt = QLabel(prompt_text, drop_card)
        prompt.setWordWrap(True)
        prompt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        prompt.setStyleSheet("font-size: 12px; font-weight: 600;")
        if self._received_files:
            names = "\n".join(
                f"• {item.filename}" for item in self._received_files[:4]
            )
            if len(self._received_files) > 4:
                names += f"\n… e mais {len(self._received_files) - 4}"
            formats = QLabel(names, drop_card)
        else:
            formats = QLabel(
                "Imagens · PNG, JPEG, WebP, BMP, SVG\n"
                "Documentos · PDF, DOCX, ODT, TXT\n"
                "Vídeos · MP4, WebM, MKV, AVI",
                drop_card,
            )
        formats.setAlignment(Qt.AlignmentFlag.AlignCenter)
        formats.setStyleSheet(f"color: {palette.muted}; font-size: 10px;")
        drop_layout.addWidget(drop_icon)
        drop_layout.addWidget(prompt)
        drop_layout.addWidget(formats)

        convert = QPushButton(
            "Converter ficheiros" if self._received_files else "Converter ficheiros",
            self,
        )
        convert.setEnabled(bool(self._received_files) or callable(on_convert))
        convert.setObjectName("convertAction")
        convert.setProperty("variant", "primary")
        convert.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        convert.setStyleSheet(
            f"QPushButton#convertAction {{ color: {palette.accent_text}; background: {palette.accent}; border: 0; border-radius: 8px; padding: 8px 14px; font-weight: 650; }}"
            f"QPushButton#convertAction:hover {{ background: {palette.accent}; color: {palette.accent_text}; }}"
        )
        def start_conversion() -> None:
            self.conversion_requested = True
            self.close()
            if callable(on_convert):
                on_convert()

        convert.clicked.connect(start_conversion)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        surface = QFrame(self)
        surface.setObjectName("kaiPopoverSurface")
        layout = QVBoxLayout(surface)
        layout.setContentsMargins(13, 10, 13, 12)
        layout.setSpacing(10)
        layout.addLayout(header)
        layout.addWidget(drop_card)
        layout.addWidget(convert)
        outer.addWidget(surface)


class KaiSpeechPopover(QDialog):
    """Anchored speech bubble displayed above Kai for messages, reminders, and verses."""

    def __init__(self, parent: "KairosBarWindow") -> None:
        super().__init__(parent)
        self._bar = parent
        self._queue = KaiMessageQueue()
        self._current_id: str | None = None
        self._dismiss_timer = QTimer(self)
        self._dismiss_timer.setSingleShot(True)
        self._dismiss_timer.timeout.connect(self._on_timeout)
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMaximumWidth(286)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._surface = QFrame(self)
        self._surface.setObjectName("kaiSpeechSurface")
        self._card_layout = QVBoxLayout(self._surface)
        self._card_layout.setContentsMargins(11, 9, 11, 10)
        self._card_layout.setSpacing(5)
        outer.addWidget(self._surface)

        header = QHBoxLayout()
        header.setSpacing(6)
        self._title_label = QLabel("", self._surface)
        self._title_label.setWordWrap(True)
        self._close_button = QPushButton(self._surface)
        self._close_button.setFixedSize(22, 22)
        self._close_button.setProperty("variant", "ghost")
        self._close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._close_button.setToolTip("Fechar mensagem")
        self._close_button.clicked.connect(self.dismiss_current)
        header.addWidget(self._title_label, 1)
        header.addWidget(self._close_button, 0, Qt.AlignmentFlag.AlignTop)
        self._card_layout.addLayout(header)

        self._body_label = QLabel("", self._surface)
        self._body_label.setWordWrap(True)
        self._body_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._card_layout.addWidget(self._body_label)

        self._source_label = QLabel("", self._surface)
        self._source_label.hide()
        self._card_layout.addWidget(self._source_label)

        self._actions_widget = QWidget(self._surface)
        self._actions_layout = QHBoxLayout(self._actions_widget)
        self._actions_layout.setContentsMargins(0, 2, 0, 0)
        self._actions_layout.setSpacing(6)
        self._actions_widget.hide()
        self._card_layout.addWidget(self._actions_widget)
        self._apply_theme()

    def _apply_theme(self) -> None:
        palette = palette_for(resolve_theme_mode(self._bar))
        self.setStyleSheet(
            "QDialog { background: transparent; border: 0; }"
            f"QFrame#kaiSpeechSurface {{ background: {palette.popover}; color: {palette.text}; border: 1px solid {palette.border}; border-radius: 12px; }}"
            f"QLabel {{ background: transparent; color: {palette.text}; }}"
        )
        self._title_label.setStyleSheet(f"color: {palette.accent}; font-size: 11px; font-weight: 750;")
        self._body_label.setStyleSheet(f"color: {palette.text}; font-size: 12px;")
        self._source_label.setStyleSheet(f"color: {palette.muted}; font-size: 10px;")
        self._close_button.setIcon(symbolic_icon("x-symbolic.svg", idle_color=palette.text, hover_color=palette.accent))
        self._close_button.setIconSize(QSize(13, 13))

    def enqueue(self, message: KaiMessage) -> None:
        if self._queue.enqueue(message):
            self._show_current()

    def show_simple(self, title: str, body: str, *, source: str = "system", duration_ms: int = 5500, category: KaiMessageCategory = KaiMessageCategory.INFORMATION) -> None:
        msg = KaiMessage(
            id=f"{source}:{uuid.uuid4().hex[:8]}",
            category=category,
            title=title,
            body=body,
            source=source,
            duration_ms=duration_ms,
        )
        self.enqueue(msg)

    def _show_current(self) -> None:
        message = self._queue.current
        if message is None:
            self._current_id = None
            self._dismiss_timer.stop()
            self.hide()
            return
        if message.id != self._current_id:
            self._current_id = message.id
            self._apply_theme()
            self._title_label.setText(message.title)
            self._body_label.setText(message.body)
            is_verse = message.category is KaiMessageCategory.BIBLE_VERSE
            self._source_label.setText("Almeida (1911)")
            self._source_label.setVisible(is_verse)
            while self._actions_layout.count():
                item = self._actions_layout.takeAt(0)
                if item.widget() is not None:
                    item.widget().deleteLater()
            if message.actions:
                self._actions_layout.addStretch(1)
                for action in message.actions:
                    btn = QPushButton(action.label, self._actions_widget)
                    btn.setProperty("variant", "pill")
                    btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    btn.clicked.connect(lambda _c=False, m=message: self.dismiss_current(m.id))
                    self._actions_layout.addWidget(btn)
                self._actions_widget.show()
            else:
                self._actions_widget.hide()
            self.adjustSize()
            duration = message.effective_duration_ms
            if duration is not None and duration > 0:
                self._dismiss_timer.start(duration)
            else:
                self._dismiss_timer.stop()
        self.reposition()
        if not self.isVisible():
            self.show()
        self.raise_()

    def reposition(self) -> None:
        if not self._bar.isVisible():
            return
        self.adjustSize()
        canvas = self._bar.canvas
        center = canvas.mapToGlobal(canvas.rect().center())
        screen = QApplication.screenAt(center) or self._bar.screen() or QApplication.primaryScreen()
        available = screen.availableGeometry() if screen is not None else self._bar.geometry()
        x = center.x() - self.width() // 2
        if self._bar._edge == "top":
            y = self._bar.y() + self._bar.height() + 8
        else:
            y = self._bar.y() - self.height() - 8
        x = max(available.left() + 6, min(x, available.right() - self.width() - 6))
        y = max(available.top() + 6, min(y, available.bottom() - self.height() - 6))
        self.move(x, y)

    def _on_timeout(self) -> None:
        self.dismiss_current(self._current_id)

    def dismiss_current(self, message_id: str | None = None) -> None:
        self._dismiss_timer.stop()
        target_id = message_id or self._current_id
        if target_id is not None:
            self._queue.dismiss_current(target_id)
        self._current_id = None
        self._show_current()


class KairosBarWindow(QMainWindow):
    """Frameless, shell-reserved Windows dock with native DWM Acrylic."""

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowTitle(f"Kairos Bar Synapse {APP_VERSION}")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # The dock must be activatable on Windows so native mouse activation
        # is not suppressed by WS_EX_NOACTIVATE-style behavior. Popovers keep
        # their own no-activation policy; the interactive dock does not.

        self.settings = QSettings("Kairos", "Kairos Bar Synapse")
        self._appbar: Win32AppBar | None = None
        self._appbar_ready = False
        self._running_under_wine = self._detect_wine_runtime()
        self._closing = False
        self._kai_popover: KaiPopoverDialog | None = None
        self._chat_window: KaiChatWindow | None = None
        self.synapse_runtime = SynapseRuntime()
        self._speech_popover = KaiSpeechPopover(self)
        self._drag_anchor_x: float | None = None
        self._file_drag_active = False
        self._movement_arrival_callback = None
        self._file_drag_watchdog = QTimer(self)
        self._file_drag_watchdog.setInterval(60)
        self._file_drag_watchdog.timeout.connect(self._check_file_drag_lifecycle)
        self._movement_obstacles: list[tuple[float, float]] = []
        self._active_module_dialog: WindowsModuleHub | None = None
        self._active_module_key: str | None = None
        self._effective_acrylic = False
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._close_transient_windows)
        self._edge = str(self.settings.value("bar/edge", "bottom"))
        self._height = max(44, min(84, int(self.settings.value("bar/height", 56))))
        self._theme_mode = str(self.settings.value("appearance/theme", "dark"))
        self._tint = QColor(palette_for(self._theme_mode).panel)
        self._tint_opacity = 100
        apply_app_theme(QApplication.instance(), self._theme_mode)

        self._dispatcher = QtOwnerThreadDispatcher(self)
        self.app_settings = Settings()
        self.personality = KaiPersonality(self.app_settings)
        self.timer_service = WindowsTimerService(self.app_settings, self)
        self.timer_service.notification.connect(
            lambda title, body: self._dispatcher.post(
                lambda t=title, b=body: self._tray.showMessage(t, b)
            )
        )
        self._clipboard = QApplication.clipboard()
        self._clipboard.dataChanged.connect(self._capture_clipboard)
        self._reminder_timer = QTimer(self)
        self._reminder_timer.setInterval(15000)
        self._reminder_timer.timeout.connect(self._check_productivity_reminders)
        self._personality_timer = QTimer(self)
        self._personality_timer.setInterval(60000)
        self._personality_timer.timeout.connect(self._poll_personality)
        self._session_locked = False
        self._wts_notifications_ready = False
        self._session_state_initialized = False
        self._session_lock_timer = QTimer(self)
        self._session_lock_timer.setInterval(5000)
        self._session_lock_timer.timeout.connect(self._refresh_session_lock_state)
        self._holy_touch = HolyTouchScheduler(
            self.app_settings,
            lambda event: self._dispatcher.post(lambda e=dict(event): self._handle_holy_touch(e)),
            provider=LocalBibleProvider(),
        )
        self.state = KaiState()
        self.affect_engine = KaiAffectEngine(clock=time.monotonic)
        self.config = KaiConfig(
            width=max(24, min(180, int(self.app_settings.get("kai_width", 64)))),
            height=max(18, min(96, int(self.app_settings.get("kai_height", 42)))),
            eye_size=max(2, min(48, int(self.app_settings.get("kai_eye_size", 16)))),
            eye_spacing=max(2, min(48, int(self.app_settings.get("kai_eye_spacing", 10)))),
        )
        self._toolbar_icon_size = max(12, min(32, int(self.settings.value("appearance/icon_size", self.app_settings.get("icon_size", 20))), self._height - 8))
        self._toolbar_button_size = max(28, self._toolbar_icon_size + 8)
        self.stimuli = KaiStimuli()
        self._browser_content = BrowserContentMonitor()
        self._last_safe_browsing_event_id = ""
        self.canvas = KaiCanvas(
            self.state, self.config, self._on_kai_clicked, self, self._set_petting,
            self._on_kai_drag_move, self._on_kai_drag_end,
        )
        self.canvas.setFixedSize(self.config.width, self.config.height)
        self.movement = KaiMovement()
        self.idle_movement_policy = KaiIdleMovementPolicy()
        self._last_activity_at = time.monotonic()
        self._last_move_at = self._last_activity_at
        self._movement_last_tick = self._last_activity_at
        self.petting_tracker = KaiPettingTracker()
        self._petting_timer = QTimer(self)
        self._petting_timer.setInterval(50)
        self._petting_timer.timeout.connect(self._tick_petting)
        self.animator = KaiQtAnimator(
            self.state, self.canvas.update,
            on_utility_override=self._on_utility_override,
            parent=self,
        )
        # The coordinator delivers raw neural motors; the affect engine, not a
        # direct motor-to-face mapping, owns the resulting emotional state.
        self.behavior = KaiBehavior(self.animator.show_neural_expression)
        self.behavior_coordinator = KaiBehaviorCoordinator(self._on_neural_motor)

        app_data = Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation
        ))
        state_directory = app_data / "kai"
        state_directory.mkdir(parents=True, exist_ok=True)
        self.runtime = KaiRuntime(
            self.behavior_coordinator.receive_neural_motor,
            state_path=state_directory / "brain-state.json",
            dispatcher=self._dispatcher,
        )

        # Keep an invisible diagnostics label for non-blocking platform status tooltips.
        self.alpha_label = QLabel(self)
        self.alpha_label.hide()
        content = QWidget(self)
        content.setObjectName("dockContent")
        content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        content.setStyleSheet("QWidget#dockContent { background: transparent; border: 0; }")
        self.clock = QLabel(content)
        self.clock.setObjectName("dockClock")
        self.clock.setToolTip("Data e hora locais")
        self.clock.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clock.setStyleSheet("QLabel#dockClock { background: transparent; border: 0; padding: 0 8px; font-size: 11px; font-weight: 600; }")
        self.clock.setVisible(self.settings.value("bar/show_clock", True, type=bool))
        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._update_clock)

        self.preferences_button = QPushButton(content)
        bar_palette = palette_for(self._theme_mode)
        self.preferences_button.setIcon(symbolic_icon(
            "cog-symbolic.svg", size=24,
            idle_color=bar_palette.text, hover_color=bar_palette.accent,
        ))
        self.preferences_button.setIconSize(QSize(self._toolbar_icon_size, self._toolbar_icon_size))
        self.preferences_button.setToolTip("Preferências")
        self.preferences_button.setFixedSize(self._toolbar_button_size, self._toolbar_button_size)
        self.preferences_button.setStyleSheet(
            "QPushButton { color: white; background: transparent; border: 0; font-size: 18px; }"
            "QPushButton:hover { color: #1ED760; background: transparent; }"
            "QPushButton:pressed { color: #1ED760; }"
        )
        self.preferences_button.clicked.connect(self._open_preferences)
        install_press_feedback(self.preferences_button)
        row = QHBoxLayout()
        row.setContentsMargins(8, 0, 8, 0)
        row.setSpacing(5)
        self.search_button = QPushButton(content)
        self.search_button.setIcon(symbolic_icon("search-symbolic.svg", idle_color=bar_palette.text, hover_color=bar_palette.accent))
        self.search_button.setIconSize(QSize(self._toolbar_icon_size, self._toolbar_icon_size))
        self.search_button.setToolTip("Pesquisa na Web")
        self.search_button.setFixedSize(self._toolbar_button_size, self._toolbar_button_size)
        self.search_button.setStyleSheet(
            "QPushButton { color: white; background: transparent; border: 0; font-size: 20px; }"
            "QPushButton:hover { color: #1ED760; background: transparent; }"
            "QPushButton:pressed { color: #1ED760; }"
        )
        self.search_button.clicked.connect(self._toggle_web_search)
        install_press_feedback(self.search_button)
        self.search_entry = QLineEdit(content)
        self.search_entry.setPlaceholderText("Pesquisar na Web…")
        self.search_entry.setFixedWidth(220)
        self.search_entry.setVisible(False)
        self.search_entry.returnPressed.connect(self._search_web)

        self._module_toolbar_buttons: list[QPushButton] = []
        self._module_toolbar_buttons_by_key: dict[str, QPushButton] = {}
        self._toolbar_icon_specs: list[tuple[QPushButton, str, int, bool]] = [
            (self.preferences_button, "cog-symbolic.svg", 24, True),
            (self.search_button, "search-symbolic.svg", 20, True),
        ]
        self._color_toolbar_widget: QWidget | None = None
        module_specs = (
            ("clipboard", "clipboard-symbolic.svg", "Clipboard", 5),
            ("media", "music-symbolic.svg", "Media Player", 6),
            ("color_picker", "kairos-pipette-symbolic.svg", "Color Picker", 7),
            ("timer", "kairos-timer-symbolic.svg", "Timer", 4),
            ("reminders", "bell-symbolic.svg", "Reminders", 3),
            ("tools", "wrench-symbolic.svg", "Ferramentas", 8),
            ("kairos_flow", "flower-symbolic.svg", "Kairos Flow", 9),
            ("holy_touch", "holy-touch-symbolic.svg", "Holy Touch", 1),
            ("bible", "bible-symbolic.svg", "Bíblia", 0),
            ("notes", "notebook-pen-symbolic.svg", "Notas", 2),
        )
        visible_modules = set(self.app_settings.get("visible_modules", [item[0] for item in module_specs]))
        self.search_button.setVisible("launcher" in visible_modules)
        row.addWidget(self.search_button, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.search_entry, 0, Qt.AlignmentFlag.AlignVCenter)
        for module_key, icon_file, tooltip, tab_index in module_specs:
            if module_key == "color_picker":
                color_box = self._build_color_picker_toolbar(
                    bar_palette, module_key in visible_modules, parent=content
                )
                self._color_toolbar_widget = color_box
                row.addWidget(color_box, 0, Qt.AlignmentFlag.AlignVCenter)
                continue
            module_button = QPushButton(content)
            module_button.setVisible(module_key in visible_modules)
            # Toolbar icons stay neutral; the popover itself communicates the active module.
            module_button.setIcon(symbolic_icon(icon_file, idle_color=bar_palette.text, hover_color=bar_palette.text))
            module_button.setIconSize(QSize(self._toolbar_icon_size, self._toolbar_icon_size))
            module_button.setFixedSize(self._toolbar_button_size, self._toolbar_button_size)
            module_button.setToolTip(tooltip)
            module_button.setStyleSheet(
                "QPushButton { color: white; background: transparent; border: 0; padding: 2px 3px; }"
                "QPushButton:hover, QPushButton:pressed { color: white; background: transparent; }"
            )
            module_button.clicked.connect(
                lambda _checked=False, key=module_key, index=tab_index, button=module_button: self._open_module(key, index, button)
            )
            install_press_feedback(module_button)
            row.addWidget(module_button, 0, Qt.AlignmentFlag.AlignVCenter)
            self._module_toolbar_buttons.append(module_button)
            self._module_toolbar_buttons_by_key[module_key] = module_button
            self._toolbar_icon_specs.append((module_button, icon_file, 20, False))

        row.addStretch(1)
        row.addWidget(self.clock, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.preferences_button, 0, Qt.AlignmentFlag.AlignVCenter)
        content.setLayout(row)
        self.canvas.setParent(content)
        self.canvas.move(8, max(0, (self._height - self.canvas.height()) // 2))
        self.canvas.raise_()
        self.setCentralWidget(content)
        self.setFixedHeight(self._height)
        self.setAcceptDrops(True)
        self._create_tray_icon()
        self._show_personality_message(self.personality.on_application_started())

        self._stimulus_timer = QTimer(self)
        self._stimulus_timer.setInterval(50)
        self._stimulus_timer.timeout.connect(self._submit_stimulus_snapshot)
        self._browser_content_timer = QTimer(self)
        self._browser_content_timer.setInterval(1000)
        self._browser_content_timer.timeout.connect(self._poll_browser_content)
        self._affect_timer = QTimer(self)
        self._affect_timer.setInterval(100)
        self._affect_timer.timeout.connect(self._tick_affect)
        self._movement_timer = QTimer(self)
        self._movement_timer.setInterval(16)
        self._movement_timer.timeout.connect(self._advance_movement)
        self._update_clock()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._appbar_ready:
            self._register_appbar()
            self._apply_backdrop()
            self.animator.start()
            self._clock_timer.start()
            self._stimulus_timer.start()
            self._browser_content_timer.start()
            self._affect_timer.start()
            self._movement_timer.start()
            self._petting_timer.start()
            self._configure_movement()
            self._holy_touch.start()
            self._reminder_timer.start()
            self._personality_timer.start()
            self._register_session_notifications()
            self._refresh_session_lock_state()
            if not self._wts_notifications_ready:
                self._session_lock_timer.start()
            if not self.runtime.start():
                self.alpha_label.setToolTip("Kai neural worker is unavailable")

    def _screen_bounds(self):
        screen = self.screen()
        if screen is None:
            return None
        geometry = screen.geometry()
        scale = max(1.0, float(self.devicePixelRatioF()))
        bounds = ScreenRect(
            round(geometry.left() * scale),
            round(geometry.top() * scale),
            round(geometry.right() * scale + scale),
            round(geometry.bottom() * scale + scale),
        )
        return screen, geometry, scale, bounds

    @staticmethod
    def _detect_wine_runtime() -> bool:
        """Detect Wine without invoking shell APIs that may be incomplete there."""
        win_dll = getattr(ctypes, "WinDLL", None)
        if win_dll is None:
            return False
        try:
            ntdll = win_dll("ntdll")
            return getattr(ntdll, "wine_get_version", None) is not None
        except (OSError, AttributeError):
            return False

    def _register_appbar(self) -> None:
        screen_data = self._screen_bounds()
        if screen_data is None:
            return
        _screen, geometry, scale, bounds = screen_data
        if self._running_under_wine:
            # Wine's shell AppBar implementation can hang or return desktop-sized
            # rectangles. A regular Qt dock is more reliable and does not need a
            # reservation from Explorer.
            self._appbar = None
            self._appbar_ready = True
            self.setGeometry(
                geometry.left(),
                geometry.bottom() - self._height + 1,
                geometry.width(),
                self._height,
            )
            self.alpha_label.setToolTip("Wine detected · using native Qt dock geometry")
            return
        self._appbar = Win32AppBar(int(self.winId()))
        self._reposition_appbar(geometry=geometry, scale=scale, bounds=bounds)

    def _reposition_appbar(self, *, geometry=None, scale=None, bounds=None) -> None:
        screen_data = self._screen_bounds()
        if screen_data is None:
            return
        _screen, current_geometry, current_scale, current_bounds = screen_data
        geometry = current_geometry if geometry is None else geometry
        scale = current_scale if scale is None else scale
        bounds = current_bounds if bounds is None else bounds
        if self._running_under_wine:
            self.setGeometry(
                geometry.left(),
                geometry.bottom() - self._height + 1,
                geometry.width(),
                self._height,
            )
            self._appbar_ready = True
            return
        if self._appbar is None:
            self._appbar = Win32AppBar(int(self.winId()))
        try:
            rect = self._appbar.position(
                bounds, edge=self._edge, thickness=round(self._height * scale)
            )
        except (OSError, RuntimeError, ValueError) as error:
            self._appbar = None
            self._appbar_ready = False
            self.alpha_label.setToolTip(f"AppBar unavailable: {error}")
            self.setGeometry(geometry.left(), geometry.bottom() - self._height + 1,
                             geometry.width(), self._height)
            return
        expected_height = min(max(1, round(self._height * scale)), bounds.height)
        # Wine's SHAppBarMessage implementation can report the entire monitor
        # rectangle as the reserved AppBar rectangle. Never let that expand the
        # dock into a desktop-sized window; fall back to a normal edge-aligned
        # Qt window when the shell returns an invalid reservation.
        if rect.width != bounds.width or rect.height != expected_height:
            self._appbar.unregister()
            self._appbar = None
            self._appbar_ready = False
            self.alpha_label.setToolTip(
                "AppBar returned invalid geometry; using edge-aligned fallback"
            )
            self.setGeometry(
                geometry.left(),
                geometry.bottom() - self._height + 1,
                geometry.width(),
                self._height,
            )
            return
        self._appbar_ready = True
        self.setGeometry(
            round(rect.left / scale), round(rect.top / scale),
            round(rect.width / scale), round(rect.height / scale),
        )

    def nativeEvent(self, event_type, message):  # noqa: N802 - Qt virtual method
        try:
            native_message = ctypes.cast(
                int(message), ctypes.POINTER(wintypes.MSG)
            ).contents
            message_id = int(native_message.message)
        except (TypeError, ValueError, OSError):
            return super().nativeEvent(event_type, message)
        if message_id == 0x02B1:  # WM_WTSSESSION_CHANGE
            session_change = int(native_message.wParam)
            if session_change == 0x7:  # WTS_SESSION_LOCK
                self._session_locked = True
                self._session_state_initialized = True
            elif session_change == 0x8:  # WTS_SESSION_UNLOCK
                self._session_locked = False
                self._session_state_initialized = True
                self._flush_pending_evening_verses()
        if message_id in {
            WM_SETTINGCHANGE,
            WM_DISPLAYCHANGE,
            WM_DPICHANGED,
            Win32AppBar.CALLBACK_MESSAGE,
        }:
            QTimer.singleShot(0, self._reposition_appbar)
        return super().nativeEvent(event_type, message)

    def _apply_backdrop(self) -> None:
        enabled = self.settings.value("backdrop/enabled", False, type=bool)
        self._tint_opacity = max(0, min(100, int(self.settings.value("backdrop/tint_opacity", 100))))
        preference = BackdropPreferences(
            requested_mode=BackdropMode.ACRYLIC if enabled else BackdropMode.OPAQUE,
            tint_color=self._tint.name(),
            tint_opacity_percent=self._tint_opacity,
        )
        result = apply_system_backdrop(int(self.winId()), preference)
        self._effective_acrylic = result.effective is BackdropMode.ACRYLIC
        self.alpha_label.setToolTip(
            "Acrylic ativo" if self._effective_acrylic
            else f"Fundo opaco · {result.reason or 'desativado'}"
        )
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        default_panel = palette_for(self._theme_mode).panel
        background_value = self.settings.value("bar/background_color", default_panel) if self.settings.value("bar/background_customized", False, type=bool) else default_panel
        panel = QColor(str(background_value))
        if not panel.isValid():
            panel = QColor(palette_for(self._theme_mode).panel)
        tint = self._tint if self._tint.isValid() else panel
        if not self._effective_acrylic:
            tint = panel
            alpha = 255
        else:
            alpha = round(self._tint_opacity * 255 / 100)
        painter.fillRect(self.rect(), QColor(tint.red(), tint.green(), tint.blue(), alpha))

    def _toggle_web_search(self) -> None:
        visible = not self.search_entry.isVisible()
        self.search_entry.setVisible(visible)
        if visible:
            self.search_entry.setFocus()
        else:
            self.search_entry.clear()

    def _search_web(self) -> None:
        query = self.search_entry.text().strip()
        if not query:
            return
        url = QUrl("https://www.google.com/search?q=" + quote_plus(query))
        QDesktopServices.openUrl(url)
        self.search_entry.clear()
        self.search_entry.setVisible(False)

    def _open_converter(self, initial_path: str | None = None) -> None:
        self.animator.begin_file_processing()
        self.movement.hold("processing")
        dialog = QtFileConverterDialog(self, initial_path=initial_path)
        try:
            dialog.exec()
        finally:
            self.animator.end_file_processing()
            self.movement.release("processing")
        if dialog.conversion_succeeded:
            self.animator.trigger_mouth_test(1000)
        elif (
            dialog.conversion_attempted
            and dialog.conversion_failed
            and not dialog.conversion_cancelled
        ):
            self.animator.trigger_rejected(1200)

    def _update_clock(self) -> None:
        from datetime import datetime
        now = datetime.now().astimezone()
        # Compact Portuguese date and time on one line, matching the Linux dock.
        weekdays = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")
        months = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")
        display = f"{weekdays[now.weekday()]}, {now.day} {months[now.month - 1]} · {now.hour}:{now.minute:02d}"
        self.clock.setText(display)
        self.clock.setToolTip(now.strftime("%A, %d %B %Y · %H:%M:%S"))

    def _on_kai_clicked(self) -> None:
        """Open the Synapse chat on a direct click on Kai without a hit reaction."""
        now = time.monotonic()
        idle_seconds = max(0.0, now - self._last_activity_at)
        self._last_activity_at = now
        response = self.personality.handle_event(
            "kai_interaction", {"idle_seconds": idle_seconds}
        )
        self._show_personality_response(response)
        self._open_kai_chat()

    def _send_poke(self) -> None:
        now = time.monotonic()
        idle_seconds = max(0.0, now - self._last_activity_at)
        self._last_activity_at = now
        self.stimuli.record_click()
        self.apply_affect_stimulus(-0.18, 0.18)
        response = self.personality.handle_event(
            "kai_interaction", {"idle_seconds": idle_seconds}
        )
        self._show_personality_response(response)
        self._open_kai_popover()

    def _show_personality_message(self, message) -> None:
        if message is None or not bool(self.app_settings.get("kai_speech_enabled", True)):
            return
        message_frequency = str(self.app_settings.get("kai_message_frequency", "balanced"))
        reaction_frequency = str(self.app_settings.get("kai_reaction_frequency", "balanced"))
        if message_frequency == "off":
            return
        cooldowns = {"low": 180.0, "balanced": 60.0, "high": 20.0}
        cooldown = max(cooldowns.get(message_frequency, 60.0), cooldowns.get(reaction_frequency, 60.0))
        now = time.monotonic()
        last_message = getattr(self, "_last_personality_message_at", 0.0)
        if now - last_message < cooldown:
            return
        self._last_personality_message_at = now
        self._speech_popover.enqueue(message)
        if message.expression:
            self.animator.set_behavior_expression(
                f"personality:{message.source}",
                message.expression,
                int(message.expression_priority or 30),
                message.duration_ms,
            )

    def _show_personality_response(self, response) -> None:
        self._show_personality_message(getattr(response, "message", None))
        notification = getattr(response, "notification", None)
        if notification is not None:
            _notification_id, title, body = notification
            self._speech_popover.show_simple(title, body[:240], source="personality-note")

    def _poll_personality(self) -> None:
        self.personality.record_app_presence()
        if self.app_settings.get("holy_touch_enabled", False):
            self._show_personality_message(self.personality.check_daily_absence())

    def _tick_petting(self) -> None:
        event = self.petting_tracker.tick()
        if event is None:
            return
        if event in {"confirmed", "repeated"}:
            response = self.personality.handle_event(
                "petting_confirmed",
                {"event_id": uuid.uuid4().hex, "repeated": event == "repeated", "idle_seconds": 0.0},
            )
        elif event == "short":
            response = self.personality.handle_event("petting_short")
        else:
            response = self.personality.handle_event("petting_prolonged")
        self._show_personality_response(response)

    def _create_tray_icon(self) -> None:
        self._tray = QSystemTrayIcon(QIcon(str(Path(__file__).parents[2] / "assets" / "kairos_bar_synapse.ico")), self)
        menu = QMenu()
        open_action = menu.addAction("Abrir Kairos Bar Synapse")
        open_action.triggered.connect(self.showNormal)
        modules_action = menu.addAction("Módulos")
        modules_action.triggered.connect(self._open_modules)
        menu.addSeparator()
        quit_action = menu.addAction("Sair")
        quit_action.triggered.connect(self.close)
        self._tray.setContextMenu(menu)
        self._tray.setToolTip("Kairos Bar Synapse")
        self._tray.show()

    def _capture_clipboard(self) -> None:
        if not self.app_settings.get("windows_clipboard_monitoring", True):
            return
        mime = self._clipboard.mimeData()
        from datetime import datetime
        entries = list(self.app_settings.get("windows_clipboard_history", []))
        entry = None
        if mime.hasImage() and self.app_settings.get("windows_clipboard_capture_images", True):
            from kairos_bar.core.xdg_paths import app_data_dir
            directory = app_data_dir() / "clipboard-images"
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / f"clipboard-{time.time_ns()}.png"
            image = self._clipboard.image()
            if not image.isNull() and image.save(str(path), "PNG"):
                entry = {"kind": "image", "image_path": str(path)}
        elif mime.hasUrls() and self.app_settings.get("windows_clipboard_capture_files", True):
            paths = [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]
            if paths:
                entry = {"kind": "files", "paths": paths[:100]}
        else:
            text = self._clipboard.text()
            if text:
                if entries and entries[0].get("kind", "text") == "text" and entries[0].get("text") == text:
                    return
                entry = {"kind": "text", "text": text[:10000]}
        if entry is not None:
            entry["created_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
            entries.insert(0, entry)
            discarded = entries[100:]
            self._remove_discarded_clipboard_images(discarded)
            self.app_settings.set("windows_clipboard_history", entries[:100])

    @staticmethod
    def _remove_discarded_clipboard_images(entries) -> None:
        from kairos_bar.core.xdg_paths import app_data_dir
        directory = (app_data_dir() / "clipboard-images").resolve()
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("kind") != "image":
                continue
            try:
                path = Path(entry.get("image_path", "")).resolve()
                if path.is_relative_to(directory):
                    path.unlink(missing_ok=True)
            except (OSError, ValueError):
                continue

    def _check_productivity_reminders(self) -> None:
        from datetime import datetime
        now = datetime.now().astimezone()
        items = list(self.app_settings.get("productivity_items", []))
        notified = set(self.app_settings.get("notified_reminders", []))
        changed = False
        for item in items:
            if not isinstance(item, dict) or item.get("done") or item.get("id") in notified:
                continue
            try:
                due = datetime.fromisoformat(str(item.get("due_at", ""))).astimezone()
            except (ValueError, TypeError):
                continue
            if due <= now:
                self._speech_popover.show_simple(
                    "Lembrete · Kairos Bar",
                    str(item.get("text", "Tens um lembrete."))[:240],
                    source="reminder",
                    category=KaiMessageCategory.REMINDER,
                )
                notified.add(item.get("id"))
                changed = True
        if changed:
            self.app_settings.set("notified_reminders", list(notified))

    def _is_evening_verse(self, event: dict) -> bool:
        return (
            event.get("kind") == "verse"
            and str(event.get("key", "")).startswith("verse:")
            and str(event.get("key", "")).endswith(":18:00")
        )

    def _store_pending_evening_verse(self, event: dict) -> None:
        key = str(event.get("key", ""))
        if not key:
            return
        values = self.app_settings.get("holy_touch_pending_verse_notifications", [])
        pending = [item for item in values if isinstance(item, dict)] if isinstance(values, list) else []
        if not any(str(item.get("key", "")) == key for item in pending):
            pending.append(dict(event))
        self.app_settings.set("holy_touch_pending_verse_notifications", pending[-31:])

    def _remove_pending_evening_verse(self, key: str) -> None:
        values = self.app_settings.get("holy_touch_pending_verse_notifications", [])
        pending = [item for item in values if isinstance(item, dict) and str(item.get("key", "")) != key] if isinstance(values, list) else []
        if pending != values:
            self.app_settings.set("holy_touch_pending_verse_notifications", pending)

    def _handle_holy_touch(self, event: dict) -> None:
        if self._is_evening_verse(event) and self._session_locked:
            self._store_pending_evening_verse(event)
            return
        self._deliver_holy_touch(event)

    def _deliver_holy_touch(self, event: dict) -> None:
        if event.get("kind") == "verse":
            verse = event.get("verse", {})
            self._speech_popover.show_simple(
                "Holy Touch · " + verse.get("reference", "Passagem bíblica"),
                verse.get("text", "")[:240],
                source="holy-touch-verse",
                duration_ms=7000,
                category=KaiMessageCategory.BIBLE_VERSE,
            )
            if self._is_evening_verse(event):
                self._remove_pending_evening_verse(str(event.get("key", "")))
        else:
            self._speech_popover.show_simple(
                "Holy Touch · Daily Walk",
                "Está na hora de fazer uma pausa consciente.",
                source="holy-touch-walk",
                duration_ms=6000,
                category=KaiMessageCategory.REMINDER,
            )
        self.animator.set_behavior_expression("holy-touch", "happy", 60, 3500)

    def _flush_pending_evening_verses(self) -> None:
        if self._session_locked:
            return
        if not self.app_settings.get("holy_touch_enabled", False) or not self.app_settings.get("holy_touch_verses_enabled", True):
            self.app_settings.set("holy_touch_pending_verse_notifications", [])
            return
        pending = self.app_settings.get("holy_touch_pending_verse_notifications", [])
        if not isinstance(pending, list):
            return
        for event in tuple(item for item in pending if isinstance(item, dict)):
            self._deliver_holy_touch(event)

    def _register_session_notifications(self) -> None:
        try:
            function = ctypes.windll.wtsapi32.WTSRegisterSessionNotification
            function.argtypes = (wintypes.HWND, wintypes.DWORD)
            function.restype = wintypes.BOOL
            result = function(wintypes.HWND(int(self.winId())), 0)
            self._wts_notifications_ready = bool(result)
            if not result:
                self.alpha_label.setToolTip("Windows session lock notifications are unavailable")
        except (AttributeError, OSError):
            self.alpha_label.setToolTip("Windows session lock notifications are unavailable")

    def _unregister_session_notifications(self) -> None:
        try:
            function = ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification
            function.argtypes = (wintypes.HWND,)
            function.restype = wintypes.BOOL
            function(wintypes.HWND(int(self.winId())))
        except (AttributeError, OSError):
            pass

    def _refresh_session_lock_state(self) -> None:
        try:
            if self._wts_notifications_ready and self._session_state_initialized:
                return
            user32 = ctypes.windll.user32
            open_desktop = user32.OpenInputDesktop
            open_desktop.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            open_desktop.restype = ctypes.c_void_p
            desktop = open_desktop(0, False, 0x0100)
            locked = not bool(desktop)
            if desktop:
                # Treat an unreadable desktop identity as locked: defer the
                # evening verse rather than risk showing it on the lock screen.
                locked = True
                desktop_name = ctypes.create_unicode_buffer(256)
                needed = wintypes.DWORD()
                get_info = user32.GetUserObjectInformationW
                get_info.argtypes = (
                    ctypes.c_void_p, wintypes.INT, ctypes.c_void_p,
                    wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                )
                get_info.restype = wintypes.BOOL
                if get_info(desktop, 2, desktop_name, ctypes.sizeof(desktop_name), ctypes.byref(needed)):
                    locked = desktop_name.value.casefold() == "winlogon"
                close_desktop = user32.CloseDesktop
                close_desktop.argtypes = (ctypes.c_void_p,)
                close_desktop.restype = wintypes.BOOL
                close_desktop(desktop)
            was_locked = self._session_locked
            self._session_locked = locked
            self._session_state_initialized = True
            if was_locked and not locked:
                self._flush_pending_evening_verses()
        except (AttributeError, OSError):
            # WTS lock/unlock notifications remain the fallback when desktop
            # inspection is denied by the current Windows session.
            return

    def _open_modules(self) -> None:
        self._open_module("bible", 0, None)

    def _open_module(self, module_key: str, tab_index: int, anchor: QWidget | None = None) -> None:
        if self._active_module_dialog is not None:
            active_key = self._active_module_key
            if self._active_module_dialog.isVisible():
                self._active_module_dialog.close()
            self._active_module_dialog = None
            self._active_module_key = None
            if active_key == module_key:
                return
        # Compact Qt popup dimensions follow the footprint of the GTK
        # module popovers. Each module is its own transient popup, not a tabbed
        # settings window.
        clipboard_width = max(300, min(960, int(self.settings.value("appearance/clipboard_width", 440))))
        sizes = {
            0: (384, 410), 1: (336, 355), 2: (348, 410), 3: (340, 355),
            4: (304, 375), 5: (clipboard_width, 375), 6: (272, 174), 7: (340, 440),
            8: (308, 224), 9: (348, 315), 10: (296, 170),
        }
        dialog = WindowsModuleHub(
            self.app_settings,
            self,
            on_bible_opened=self._on_bible_opened,
            on_bible_read=self._on_bible_read,
            on_kai_expression=lambda expression: self.animator.set_behavior_expression("bible", expression, 60, 3500),
            dispatcher=self._dispatcher,
            timer_service=self.timer_service,
            initial_tab=tab_index,
            on_profile_selected=self._apply_visible_modules,
            on_color_selected=self._sync_toolbar_color,
        )
        # WA_DeleteOnClose destroys the Qt object. Clear our Python reference as
        # soon as that happens so a later toolbar click never touches a dead C++ object.
        dialog.destroyed.connect(
            lambda *_args, d=dialog: self._clear_module_dialog_reference(d)
        )
        dialog.adjustSize()
        dialog.resize(*sizes.get(tab_index, (400, 440)))
        # Keep the hidden dialog reference until the next toolbar click. Qt.Popup
        # may hide it before the clicked signal reaches the dock button; retaining
        # the key lets that click toggle the same module closed instead of reopening it.
        self._active_module_dialog = dialog
        self._active_module_key = module_key
        screen = QApplication.screenAt(anchor.mapToGlobal(anchor.rect().center())) if anchor is not None else self.screen()
        available = screen.availableGeometry() if screen is not None else QApplication.primaryScreen().availableGeometry()
        max_width = max(260, available.width() - 16)
        max_height = max(240, available.height() - 16)
        dialog.setMaximumSize(max_width, max_height)
        dialog.resize(min(dialog.width(), max_width), min(dialog.height(), max_height))
        if anchor is not None:
            anchor_top = anchor.mapToGlobal(anchor.rect().topLeft())
            x = anchor_top.x() + anchor.width() // 2 - dialog.width() // 2
            y = anchor_top.y() - dialog.height() - 8 if self._edge == "bottom" else anchor_top.y() + anchor.height() + 8
        else:
            x = self.x() + self.width() // 2 - dialog.width() // 2
            y = self.y() - dialog.height() - 8 if self._edge == "bottom" else self.y() + self.height() + 8
        x = max(available.left() + 6, min(x, available.right() - dialog.width() - 6))
        y = max(available.top() + 6, min(y, available.bottom() - dialog.height() - 6))
        dialog.move(x, y)
        dialog.show()
        dialog.raise_()

    def _clear_module_dialog_reference(self, dialog) -> None:
        if self._active_module_dialog is dialog:
            self._active_module_dialog = None
            self._active_module_key = None

    def _build_color_picker_toolbar(
        self, bar_palette, visible: bool, *, parent: QWidget | None = None
    ) -> QWidget:
        container = QWidget(parent or self)
        container.setVisible(visible)
        container.setStyleSheet("background: transparent; border: 0;")
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        selected = str(self.app_settings.get("selected_color", "#FFFFFF")).upper()
        self.color_chip_button = QPushButton(container)
        swatch_side = max(18, min(26, self._toolbar_icon_size + 2))
        self.color_chip_button.setFixedSize(swatch_side, swatch_side)
        self.color_chip_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.color_chip_button.setToolTip("Abrir o seletor de cor")
        self.color_chip_button.clicked.connect(
            lambda _checked=False: self._open_module("color_picker", 7, self.color_chip_button)
        )
        install_press_feedback(self.color_chip_button)

        self.toolbar_hex_entry = QLineEdit(container)
        self.toolbar_hex_entry.setMaxLength(7)
        self.toolbar_hex_entry.setFixedWidth(64)
        self.toolbar_hex_entry.setFixedHeight(max(20, swatch_side))
        self.toolbar_hex_entry.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.toolbar_hex_entry.setPlaceholderText("#RRGGBB")
        self.toolbar_hex_entry.setToolTip("Código hexadecimal da cor do visualizador")
        self.toolbar_hex_entry.setText(selected[:7] if selected.startswith("#") else "#FFFFFF")
        self.toolbar_hex_entry.setStyleSheet(
            f"QLineEdit {{ background: {bar_palette.surface_alt}; color: {bar_palette.text}; "
            f"border: 1px solid {bar_palette.divider}; border-radius: 5px; padding: 0 4px; font-size: 10px; font-weight: 600; }}"
            f"QLineEdit:focus {{ border: 1px solid {bar_palette.accent}; }}"
        )
        self.toolbar_hex_entry.textChanged.connect(self._on_toolbar_hex_changed)

        self.screen_picker_button = QPushButton(container)
        self.screen_picker_button.setIcon(
            symbolic_icon("kairos-pipette-symbolic.svg", idle_color=bar_palette.text, hover_color=bar_palette.accent)
        )
        self._toolbar_icon_specs.append((self.screen_picker_button, "kairos-pipette-symbolic.svg", 20, True))
        self.screen_picker_button.setIconSize(QSize(self._toolbar_icon_size, self._toolbar_icon_size))
        self.screen_picker_button.setFixedSize(self._toolbar_button_size, self._toolbar_button_size)
        self.screen_picker_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.screen_picker_button.setToolTip("Capturar a cor de um pixel no ecrã")
        self.screen_picker_button.setStyleSheet(
            "QPushButton { background: transparent; border: 0; padding: 2px 3px; }"
            "QPushButton:hover, QPushButton:pressed { background: transparent; }"
        )
        self.screen_picker_button.clicked.connect(self._capture_screen_color)
        install_press_feedback(self.screen_picker_button)

        layout.addWidget(self.color_chip_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.toolbar_hex_entry, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.screen_picker_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self._apply_color_swatch_style(selected)
        return container

    def _apply_color_swatch_style(self, hex_color: str) -> None:
        if not hasattr(self, "color_chip_button"):
            return
        color = QColor(hex_color)
        if not color.isValid():
            color = QColor("#FFFFFF")
        bar_palette = palette_for(self._theme_mode)
        self.color_chip_button.setStyleSheet(
            f"QPushButton {{ background: {color.name().upper()}; border: 1px solid {bar_palette.divider}; border-radius: 5px; padding: 0; }}"
            f"QPushButton:hover {{ border: 1px solid {bar_palette.accent}; }}"
        )

    def _sync_toolbar_color(self, hex_color: str) -> None:
        normalized = str(hex_color).strip().upper()
        if not QColor(normalized).isValid():
            return
        self._apply_color_swatch_style(normalized)
        if hasattr(self, "toolbar_hex_entry"):
            short_hex = normalized[:7]
            if self.toolbar_hex_entry.text().upper() != short_hex:
                self.toolbar_hex_entry.blockSignals(True)
                self.toolbar_hex_entry.setText(short_hex)
                self.toolbar_hex_entry.blockSignals(False)

    def _on_toolbar_hex_changed(self, text: str) -> None:
        candidate = text.strip()
        if not candidate.startswith("#"):
            candidate = "#" + candidate
        if len(candidate) != 7:
            return
        color = QColor(candidate)
        if not color.isValid():
            return
        hex_value = color.name().upper()
        self.app_settings.set("selected_color", hex_value)
        history = [v for v in self.app_settings.get("color_history", []) if str(v).upper() != hex_value]
        history.insert(0, hex_value)
        self.app_settings.set("color_history", history[:40])
        self._apply_color_swatch_style(hex_value)
        if self._active_module_dialog is not None and self._active_module_key == "color_picker":
            if hasattr(self._active_module_dialog, "set_color_from_hex"):
                self._active_module_dialog.set_color_from_hex(hex_value)

    def _capture_screen_color(self) -> None:
        from kairos_bar.interface.qt.windows_modules import ScreenPixelPicker

        def on_picked(color: QColor) -> None:
            hex_value = color.name().upper()
            self.app_settings.set("selected_color", hex_value)
            history = [v for v in self.app_settings.get("color_history", []) if str(v).upper() != hex_value]
            history.insert(0, hex_value)
            self.app_settings.set("color_history", history[:40])
            self._sync_toolbar_color(hex_value)
            if self._active_module_dialog is not None and self._active_module_key == "color_picker":
                if hasattr(self._active_module_dialog, "set_color_from_hex"):
                    self._active_module_dialog.set_color_from_hex(hex_value)

        picker = ScreenPixelPicker(self, on_picked)
        picker.exec()

    def _apply_visible_modules(self, modules) -> None:
        visible = set(modules if isinstance(modules, (list, tuple, set)) else ())
        self.search_button.setVisible("launcher" in visible)
        if self._color_toolbar_widget is not None:
            self._color_toolbar_widget.setVisible("color_picker" in visible)
        for key, button in self._module_toolbar_buttons_by_key.items():
            button.setVisible(key in visible)
        if self._active_module_key and self._active_module_key not in visible:
            if self._active_module_dialog is not None:
                self._active_module_dialog.close()
            self._active_module_dialog = None
            self._active_module_key = None

    def _on_bible_opened(self):
        if self.app_settings.get("holy_touch_enabled", False):
            for message in self.personality.on_bible_opened():
                self._show_personality_message(message)

    def _on_bible_read(self):
        message = self.personality.on_bible_read()
        if message is not None:
            self._show_personality_message(message)

    def _file_drag_target_x(self, event=None) -> float:
        """Translate the current Qt DnD event into the dock's coordinate space.

        GTK's Linux implementation receives x directly from DropTarget's
        enter/motion/drop callbacks. Qt gives the same information relative to
        the receiving window, so map that event point to the central widget.
        Do not poll GetCursorPos here: native cursor coordinates can diverge
        from Qt logical coordinates (notably with Wine/DPI scaling).
        """
        content = self.centralWidget()
        if content is None:
            return self.movement.x

        if event is None:
            point = self.mapFromGlobal(QCursor.pos())
        else:
            position = event.position()
            point = position.toPoint() if hasattr(position, "toPoint") else position
        local = self.mapTo(content, point)
        return float(local.x() - self.canvas.width() / 2)

    @staticmethod
    def _has_local_file_urls(event) -> bool:
        mime = event.mimeData()
        return mime.hasUrls() and any(url.isLocalFile() for url in mime.urls())

    def _set_file_drag_active(self, active: bool) -> None:
        active = bool(active)
        if self._file_drag_active == active:
            return
        self._file_drag_active = active
        # Toolbar controls are normal obstacles while Kai is idle. While a file
        # is held, he gets the full dock lane so he can follow the pointer over
        # every button instead of getting trapped at the edge of one segment.
        self._configure_movement()

    def _start_file_drag_watchdog(self) -> None:
        # Wine's OLE drag loop does not reliably expose the physical mouse
        # button through Qt/GetAsyncKeyState. Polling it can cancel a perfectly
        # live drag while the file is stationary over the dock. In Wine, use
        # Qt's native dragEnter/dragMove/dragLeave/drop lifecycle instead.
        if self._running_under_wine:
            return
        if not self._file_drag_watchdog.isActive():
            self._file_drag_watchdog.start()

    def _stop_file_drag_watchdog(self) -> None:
        if self._file_drag_watchdog.isActive():
            self._file_drag_watchdog.stop()

    @staticmethod
    def _native_drag_button_down() -> bool:
        """Check the physical drag button even while Qt's OLE loop is active."""
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            return True
        # Under Wine/native Windows, Qt can temporarily report no Qt mouse
        # buttons while the external shell owns the drag loop. Query the OS as
        # a fallback so a live drag is not mistaken for a cancelled one.
        try:
            user32 = ctypes.windll.user32
            get_async_key_state = user32.GetAsyncKeyState
            get_async_key_state.argtypes = (ctypes.c_int,)
            get_async_key_state.restype = ctypes.c_short
            return any(
                get_async_key_state(button) & 0x8000
                for button in (0x01, 0x02, 0x04)
            )
        except (AttributeError, OSError, TypeError):
            return False

    def _check_file_drag_lifecycle(self) -> None:
        if not self._file_drag_active:
            self._stop_file_drag_watchdog()
            return
        # QDragLeaveEvent is not guaranteed on every shell cancellation path
        # (notably Escape/releasing outside the target). Once the physical
        # button is up, no file can still be in flight: release every drag state.
        if not self._native_drag_button_down():
            self._cancel_file_drag()

    def _cancel_file_drag(self) -> None:
        """Idempotently unwind an abandoned file drag without processing it."""
        self._stop_file_drag_watchdog()
        self.animator.end_drag_hover()
        self.movement.release("drag")
        self._set_file_drag_active(False)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if not self._has_local_file_urls(event):
            event.ignore()
            return
        self._set_file_drag_active(True)
        self._start_file_drag_watchdog()
        self.animator.start_drag_hover()
        self._last_activity_at = time.monotonic()
        # Same owner and target convention as Linux: event x minus half Kai.
        self.movement.request("drag", self._file_drag_target_x(event), running=True)
        event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if not self._has_local_file_urls(event):
            event.ignore()
            return
        if not self._file_drag_active:
            self._set_file_drag_active(True)
            self._start_file_drag_watchdog()
            self.animator.start_drag_hover()
        self._last_activity_at = time.monotonic()
        self.movement.request("drag", self._file_drag_target_x(event), running=True)
        event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._cancel_file_drag()
        event.accept()

    def dropEvent(self, event) -> None:  # noqa: N802
        """Receive local files, then handle them only when Kai reaches the drop point."""
        paths = [
            url.toLocalFile()
            for url in event.mimeData().urls()
            if url.isLocalFile()
        ]
        if not paths:
            self._cancel_file_drag()
            event.ignore()
            return

        # The drop is now committed; stop cancellation detection but keep the
        # hover expression until Kai reaches the receive point.
        self._stop_file_drag_watchdog()
        drop_x = self._file_drag_target_x(event)
        self._last_activity_at = time.monotonic()

        # Match GTK: the higher-priority receive owner takes over directly;
        # drag hover remains active until Kai actually reaches the destination.
        self._set_file_drag_active(False)
        accepted = self.move_to_x(
            "receive",
            drop_x,
            running=True,
            on_arrival=lambda received_paths=paths: self._handle_received_paths(received_paths),
        )
        if not accepted:
            # If no legal movement destination exists, process at the current
            # safe position rather than leaving a receive callback stranded.
            self._handle_received_paths(paths)
        event.acceptProposedAction()

    def move_to_x(
        self,
        owner: str,
        target_x: float,
        *,
        running: bool = False,
        priority: int | None = None,
        on_arrival=None,
    ) -> bool:
        """Request movement and dispatch on_arrival exactly once at arrival.

        This mirrors KaiWidget.move_to_x() on Linux. The frame timer owns only
        physics; arrival is a separate event and never inferred by polling a
        pending-files flag.
        """
        accepted = self.movement.request(
            owner, target_x, priority=priority, running=running
        )
        if not accepted:
            return False
        self._movement_arrival_callback = on_arrival
        if not self.movement.moving:
            self._schedule_movement_arrival()
        return True

    def hold_movement(self, owner: str, *, priority: int | None = None) -> bool:
        accepted = self.movement.hold(owner, priority=priority)
        if accepted:
            self._movement_arrival_callback = None
        return accepted

    def release_movement(self, owner: str) -> bool:
        released = self.movement.release(owner)
        if released:
            self._movement_arrival_callback = None
        return released

    def _schedule_movement_arrival(self) -> None:
        callback, self._movement_arrival_callback = self._movement_arrival_callback, None
        if callback is not None:
            QTimer.singleShot(0, callback)

    def _handle_received_paths(self, paths: list[str]) -> None:
        """Linux-equivalent post-arrival file identification and handoff."""
        from kairos_bar.interface.bar.kai_files import identify_files

        self.animator.end_drag_hover()
        infos = identify_files(paths)
        self._present_received_files(infos)

    def _present_received_files(self, infos) -> None:
        """Show the files popover while holding Kai at the receive position."""
        if not infos:
            self.release_movement("receive")
            return

        accepted = [item for item in infos if item.is_compatible]
        rejected = [item for item in infos if not item.is_compatible]
        if not accepted:
            self.animator.trigger_rejected(1400)
            names = ", ".join(item.filename for item in rejected[:3])
            self._tray.showMessage("Formato não suportado", names)
            self.release_movement("receive")
            return

        # Linux explicitly holds receive before presenting the popover. This
        # prevents any later frame or idle policy from moving Kai underneath it.
        self.hold_movement("receive")
        first_path = accepted[0].path
        dialog = KaiPopoverDialog(
            self,
            on_convert=lambda path=first_path: self._open_converter(path),
            files=infos,
        )
        self._kai_popover = dialog
        dialog.finished.connect(
            lambda _result, popover=dialog: self._on_received_popover_closed(popover)
        )
        dialog.adjustSize()
        point = self.canvas.mapToGlobal(self.canvas.rect().center())
        x = point.x() - dialog.width() // 2
        y = (
            self.y() - dialog.height() - 12
            if self._edge == "bottom"
            else self.y() + self.height() + 12
        )
        dialog.move(x, y)
        dialog.show()
        try:
            enabled = self.settings.value("backdrop/enabled", False, type=bool)
            preference = BackdropPreferences(
                requested_mode=BackdropMode.ACRYLIC if enabled else BackdropMode.OPAQUE,
                tint_color=palette_for(self._theme_mode).popover,
                tint_opacity_percent=100,
            )
            apply_system_backdrop(int(dialog.winId()), preference)
        except (AttributeError, OSError, TypeError, ValueError):
            pass

    def _on_received_popover_closed(self, popover: KaiPopoverDialog) -> None:
        if self._kai_popover is popover:
            self._kai_popover = None
        if not popover.conversion_requested:
            self.animator.close_mouth()
        self.release_movement("receive")

    def _open_kai_chat(self) -> None:
        if self._chat_window is None:
            self._chat_window = KaiChatWindow(self.synapse_runtime, self)
        if self._chat_window.isVisible():
            self._chat_window.raise_()
            self._chat_window.activateWindow()
            return
        self._chat_window.apply_theme(self._theme_mode)
        self._chat_window.adjustSize()
        anchor_widget = getattr(self, "canvas", self)
        anchor = anchor_widget.mapToGlobal(anchor_widget.rect().topLeft())
        screen = QApplication.screenAt(anchor_widget.mapToGlobal(anchor_widget.rect().center())) or self.screen()
        available = screen.availableGeometry() if screen is not None else QApplication.primaryScreen().availableGeometry()
        x = anchor.x() + anchor_widget.width() // 2 - self._chat_window.width() // 2
        y = anchor.y() - self._chat_window.height() - 10 if self._edge == "bottom" else anchor.y() + anchor_widget.height() + 10
        x = max(available.left() + 8, min(x, available.right() - self._chat_window.width() - 8))
        y = max(available.top() + 8, min(y, available.bottom() - self._chat_window.height() - 8))
        self._chat_window.move(x, y)
        self._chat_window.show()
        self._chat_window.raise_()
        self._chat_window.activateWindow()

    def _open_kai_popover(self) -> None:
        if self._kai_popover is not None and self._kai_popover.isVisible():
            self._kai_popover.close()
            return
        self._kai_popover = KaiPopoverDialog(self, on_convert=self._open_converter)
        self._kai_popover.adjustSize()
        point = self.canvas.mapToGlobal(self.canvas.rect().center())
        x = point.x() - self._kai_popover.width() // 2
        y = self.y() - self._kai_popover.height() - 12 if self._edge == "bottom" else self.y() + self.height() + 12
        self._kai_popover.move(x, y)
        self._kai_popover.show()
        try:
            enabled = self.settings.value("backdrop/enabled", False, type=bool)
            preference = BackdropPreferences(
                requested_mode=BackdropMode.ACRYLIC if enabled else BackdropMode.OPAQUE,
                tint_color=palette_for(self._theme_mode).popover,
                tint_opacity_percent=100,
            )
            apply_system_backdrop(int(self._kai_popover.winId()), preference)
        except (AttributeError, OSError, TypeError, ValueError):
            pass

    def _configure_movement(self) -> None:
        content = self.centralWidget()
        if content is None or content.width() <= 0:
            return
        obstacles = []
        widgets = (
            self.search_entry, self.search_button,
            *(w for w in (self._color_toolbar_widget,) if w is not None),
            *self._module_toolbar_buttons,
            self.clock, self.preferences_button,
        )
        for widget in widgets:
            if not widget.isVisible() or not content.isAncestorOf(widget):
                continue
            origin = widget.mapTo(content, widget.rect().topLeft())
            obstacles.append((float(origin.x()), float(widget.width())))
        self._movement_obstacles = list(obstacles)
        active_obstacles = [] if self._file_drag_active else self._movement_obstacles
        self.movement.configure(
            float(content.width()), float(self.canvas.width()), active_obstacles
        )
        self.canvas.move(round(self.movement.x), max(0, (content.height() - self.canvas.height()) // 2))
        self.canvas.raise_()
        self._movement_last_tick = time.monotonic()

    @staticmethod
    def _system_idle_seconds() -> float | None:
        class LastInputInfo(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

        try:
            info = LastInputInfo()
            info.cbSize = ctypes.sizeof(info)
            user32 = ctypes.windll.user32
            get_last_input = user32.GetLastInputInfo
            get_last_input.argtypes = (ctypes.POINTER(LastInputInfo),)
            get_last_input.restype = wintypes.BOOL
            if not get_last_input(ctypes.byref(info)):
                return None
            get_tick_count = user32.GetTickCount
            get_tick_count.restype = wintypes.DWORD
            tick_now = int(get_tick_count())
            elapsed_ms = (tick_now - int(info.dwTime)) & 0xFFFFFFFF
            return max(0.0, elapsed_ms / 1000.0)
        except (AttributeError, OSError, TypeError, ValueError):
            return None

    def _advance_movement(self) -> None:
        if self._closing or not self.movement.configured:
            return
        now = time.monotonic()
        elapsed = max(0.001, min(0.1, now - self._movement_last_tick))
        self._movement_last_tick = now
        pointer_over_bar = (
            False if self._file_drag_active
            else self.rect().contains(self.mapFromGlobal(QCursor.pos()))
        )
        system_idle = self._system_idle_seconds()
        last_activity = (
            now if pointer_over_bar
            else now - system_idle if system_idle is not None
            else self._last_activity_at
        )
        if (
            str(self.app_settings.get("kai_work_mode", "balanced")) != "discreet"
            and self.movement.owner == "rest"
            and self.idle_movement_policy.is_due(now, last_activity, self._last_move_at)
        ):
            target = self.idle_movement_policy.choose_target(self.movement)
            if target is not None and self.movement.request("wander", target):
                self._last_move_at = now
        x = self.movement.advance(elapsed)
        content = self.centralWidget()
        if content is not None:
            self.canvas.move(round(x), max(0, (content.height() - self.canvas.height()) // 2))
            if self._speech_popover.isVisible():
                self._speech_popover.reposition()
        if not self.movement.moving and self._movement_arrival_callback is not None:
            self._schedule_movement_arrival()
        if self.movement.owner == "wander" and not self.movement.moving:
            self.movement.release("wander")
            self._last_move_at = now

    def _on_kai_drag_move(self, global_x: float) -> None:
        content = self.centralWidget()
        if content is None:
            return
        if self._drag_anchor_x is None:
            self._drag_anchor_x = self.movement.x
        origin_x = content.mapToGlobal(content.rect().topLeft()).x()
        raw_target = float(global_x - origin_x - self.canvas.width() / 2)
        raw_delta = raw_target - self._drag_anchor_x
        # Elastic rubber-band resistance: Kai stretches less the farther you pull.
        max_stretch = 76.0
        resisted_delta = math.copysign(
            max_stretch * (1.0 - math.exp(-abs(raw_delta) / 95.0)),
            raw_delta,
        )
        elastic_x = self._drag_anchor_x + resisted_delta
        self._last_activity_at = time.monotonic()
        if self.movement.request("manual_drag", elastic_x, running=True):
            clamped_x = self.movement._segment_clamp(elastic_x)
            self.movement.x = clamped_x
            self.movement.velocity = 0.0
            self.canvas.move(round(clamped_x), max(0, (content.height() - self.canvas.height()) // 2))
            if self._speech_popover.isVisible():
                self._speech_popover.reposition()
        self.state.tilt = max(-0.18, min(0.18, resisted_delta / 280.0))
        self.canvas.update()
        self.animator.set_behavior_expression("manual-drag", "attentive", 20, None)

    def _on_kai_drag_end(self) -> None:
        self._drag_anchor_x = None
        self.state.tilt = 0.0
        self.canvas.update()
        self.movement.release("manual_drag")
        self.animator.release_behavior_expression("manual-drag")
        self._last_activity_at = time.monotonic()
        response = self.personality.handle_event(
            "manual_drag_completed",
            {"event_id": uuid.uuid4().hex, "idle_seconds": 0.0},
        )
        self._show_personality_response(response)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        QTimer.singleShot(0, self._configure_movement)

    def _set_petting(self, active: bool) -> None:
        if active:
            self._last_activity_at = time.monotonic()
            point = self.canvas.mapFromGlobal(QCursor.pos())
            if not self.petting_tracker.active:
                self.petting_tracker.enter(point.x(), point.y())
            self.petting_tracker.move(point.x(), point.y(), self.canvas.width())
            self.animator.set_behavior_expression("petting", "happy", 30, None)
        else:
            self.petting_tracker.leave()
            self.animator.release_behavior_expression("petting")

    def _submit_stimulus_snapshot(self) -> None:
        if not self._closing:
            self.runtime.submit_stimuli(self.stimuli.snapshot())

    def _poll_browser_content(self) -> None:
        """Consume only the extension's locally classified category metadata."""
        if self._closing:
            return
        snapshot = self._browser_content.snapshot()
        confirmed_adult = (
            snapshot.get("active") is True
            and snapshot.get("category") == "adult"
            and snapshot.get("confidence") == "high"
        )
        self.stimuli.set_inappropriate_content(1.0 if confirmed_adult else 0.0)
        if not confirmed_adult:
            self._last_safe_browsing_event_id = ""
            return
        event_id = str(snapshot.get("event_id", ""))
        if (
            event_id
            and event_id != self._last_safe_browsing_event_id
            and bool(self.app_settings.get("safe_browsing_enabled", False))
        ):
            self._last_safe_browsing_event_id = event_id
            action = str(self.app_settings.get("safe_browsing_action", "tab"))
            if action not in {"tab", "window"}:
                action = "tab"
            self._browser_content.send_safe_browsing_close(
                action=action,
                tab_id=snapshot.get("tab_id"),
                window_id=snapshot.get("window_id"),
                event_id=event_id,
                state_path=snapshot.get("state_path"),
            )

    def _on_neural_motor(self, motor: str | None) -> None:
        """Feed decoded motors into the same continuous affect model as Linux."""
        normalized = motor.strip().upper() if isinstance(motor, str) else None
        if normalized == "STARTLE":
            self.animator.set_behavior_expression(
                "neural-startle", "surprised", priority=1100, duration_ms=3000
            )
            return
        if normalized in {"CHEER", "ANGRY", "SAD", "SETTLE", "DROWSE", "WANDER"}:
            self.affect_engine.receive_motor(normalized)
            self._refresh_affect_visual()

    def apply_affect_stimulus(
        self, valence_delta: float, arousal_delta: float, *, urgent: bool = False
    ) -> None:
        self.affect_engine.apply_stimulus(
            valence_delta, arousal_delta, urgent=urgent
        )
        self._refresh_affect_visual()

    def _refresh_affect_visual(self) -> None:
        """Map continuous affect onto Kai's existing Qt face vocabulary."""
        visual = {
            "happy": "happy",
            "content": "calm",
            "curious": "calm",
            "calm": "calm",
            "angry": "angry",
            "melancholic": "melancholic",
            "sleepy": "sleepy",
        }.get(self.affect_engine.expression, "calm")
        self.animator.show_neural_expression(visual)

    def _tick_affect(self) -> None:
        if self._closing:
            return
        self.affect_engine.advance()
        self._refresh_affect_visual()

    def _on_utility_override(self, token: str, active: bool) -> None:
        self.behavior_coordinator.set_utility_override(token, active)

    def _set_startup_enabled(self, enabled: bool) -> None:
        if not hasattr(__import__("sys"), "platform") or __import__("sys").platform != "win32":
            return
        import sys
        import winreg
        import subprocess
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            if enabled:
                if getattr(sys, "frozen", False):
                    command = subprocess.list2cmdline([sys.executable])
                else:
                    command = subprocess.list2cmdline([
                        sys.executable, "-m", "kairos_bar.interface.qt.windows_application"
                    ])
                winreg.SetValueEx(key, "KairosBar", 0, winreg.REG_SZ, command)
            else:
                try:
                    winreg.DeleteValue(key, "KairosBar")
                except FileNotFoundError:
                    pass

    def _open_preferences(self) -> None:
        current = getattr(self, "_preferences_dialog", None)
        if current is not None and current.isVisible():
            current.raise_()
            current.activateWindow()
            return
        dialog = BackdropPreferencesDialog(self.settings, self, on_live_change=self._apply_live_preferences)
        dialog.adjustSize()
        self._preferences_dialog = dialog
        dialog.accepted.connect(lambda d=dialog: self._apply_preferences(d))
        dialog.rejected.connect(lambda d=dialog: self._revert_preferences(d))
        dialog.finished.connect(lambda *_args, d=dialog: setattr(self, "_preferences_dialog", None) if self._preferences_dialog is d else None)
        anchor = self.preferences_button
        anchor_top = anchor.mapToGlobal(anchor.rect().topLeft())
        screen = QApplication.screenAt(anchor.mapToGlobal(anchor.rect().center())) or self.screen()
        available = screen.availableGeometry() if screen is not None else QApplication.primaryScreen().availableGeometry()
        dialog.setMaximumSize(max(280, available.width() - 16), max(220, available.height() - 16))
        dialog.resize(min(dialog.width(), max(280, available.width() - 16)), min(dialog.height(), max(220, available.height() - 16)))
        x = anchor_top.x() + anchor.width() // 2 - dialog.width() // 2
        y = anchor_top.y() - dialog.height() - 8 if self._edge == "bottom" else anchor_top.y() + anchor.height() + 8
        x = max(available.left() + 6, min(x, available.right() - dialog.width() - 6))
        y = max(available.top() + 6, min(y, available.bottom() - dialog.height() - 6))
        dialog.move(x, y)
        # show() avoids QDialog.open() changing modality on some Wine/Qt builds.
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _apply_live_preferences(self, dialog: BackdropPreferencesDialog) -> None:
        dialog.save_preferences()
        self._sync_and_apply_settings()

    def _revert_preferences(self, dialog: BackdropPreferencesDialog) -> None:
        dialog.restore_snapshot()
        self._sync_and_apply_settings()

    def _apply_preferences(self, dialog: BackdropPreferencesDialog) -> None:
        dialog.save_preferences()
        try:
            self._set_startup_enabled(dialog.startup.isChecked())
        except OSError as error:
            self.settings.setValue("startup/enabled", False)
            self.settings.sync()
            self._speech_popover.show_simple(
                "Inicialização do Windows",
                f"Não foi possível guardar a preferência: {error}",
                source="startup-error",
            )
        self._sync_and_apply_settings()

    def _sync_and_apply_settings(self) -> None:
        self._height = max(44, min(84, int(self.settings.value("bar/height", 56))))
        self.setFixedHeight(self._height)
        self.clock.setVisible(self.settings.value("bar/show_clock", True, type=bool))
        icon_val = int(self.settings.value("appearance/icon_size", 20))
        self._toolbar_icon_size = max(12, min(32, icon_val, self._height - 8))
        self._toolbar_button_size = max(28, self._toolbar_icon_size + 8)
        for button in [self.preferences_button, self.search_button, *self._module_toolbar_buttons]:
            button.setIconSize(QSize(self._toolbar_icon_size, self._toolbar_icon_size))
            button.setFixedSize(self._toolbar_button_size, self._toolbar_button_size)
        if hasattr(self, "screen_picker_button"):
            self.screen_picker_button.setIconSize(QSize(self._toolbar_icon_size, self._toolbar_icon_size))
            self.screen_picker_button.setFixedSize(self._toolbar_button_size, self._toolbar_button_size)
            swatch_side = max(18, min(26, self._toolbar_icon_size + 2))
            self.color_chip_button.setFixedSize(swatch_side, swatch_side)
            self.toolbar_hex_entry.setFixedHeight(max(20, swatch_side))

        clipboard_width = max(300, min(960, int(self.settings.value("appearance/clipboard_width", 440))))
        self.app_settings.set("bar_height", self._height)
        self.app_settings.set("icon_size", icon_val)
        self.app_settings.set("clipboard_panel_width", clipboard_width)
        for qkey, akey, default in (
            ("appearance/media_control_size", "media_control_size", 14),
            ("appearance/media_cover_size", "media_cover_size", 20),
            ("appearance/media_title_size", "media_title_size", 12),
            ("appearance/media_artist_size", "media_artist_size", 10),
            ("appearance/media_control_spacing", "media_control_spacing", 2),
        ):
            self.app_settings.set(akey, int(self.settings.value(qkey, default)))

        if self._active_module_dialog is not None and self._active_module_dialog.isVisible():
            if self._active_module_key == "clipboard":
                self._active_module_dialog.resize(clipboard_width, self._active_module_dialog.height())
            elif hasattr(self._active_module_dialog, "apply_media_preferences"):
                self._active_module_dialog.apply_media_preferences()

        new_theme = str(self.settings.value("appearance/theme", "dark"))
        if new_theme != self._theme_mode:
            self._theme_mode = new_theme
            apply_app_theme(QApplication.instance(), new_theme)
            if self._chat_window is not None:
                self._chat_window.apply_theme(new_theme)
        panel_color = self.settings.value("bar/background_color", palette_for(new_theme).panel) if self.settings.value("bar/background_customized", False, type=bool) else palette_for(new_theme).panel
        self._tint = QColor(str(panel_color))
        self._refresh_toolbar_appearance(new_theme)
        new_edge = str(self.settings.value("bar/edge", "bottom"))
        edge_changed = new_edge != self._edge
        self._edge = new_edge
        if edge_changed:
            self._appbar_ready = False
            self._unregister_appbar()
            self._register_appbar()
        else:
            self._reposition_appbar()
        self._apply_backdrop()
        self.update()
        self._configure_movement()
        self._update_clock()
        if self._speech_popover.isVisible():
            self._speech_popover.reposition()

    def _refresh_toolbar_appearance(self, mode: str) -> None:
        bar_palette = palette_for(mode)
        panel_color = self._tint if getattr(self, "_tint", None) is not None and self._tint.isValid() else QColor(bar_palette.panel)
        fg_color = "#161916" if panel_color.lightness() >= 140 else "#F2F4EF"
        for button, icon_file, size, accent_hover in getattr(self, "_toolbar_icon_specs", ()):
            button.setIcon(
                symbolic_icon(
                    icon_file,
                    size=size,
                    idle_color=fg_color,
                    hover_color=bar_palette.accent if accent_hover else fg_color,
                )
            )
        self.clock.setStyleSheet(
            f"QLabel#dockClock {{ background: transparent; border: 0; padding: 0 8px; font-size: 11px; font-weight: 600; color: {fg_color}; }}"
        )
        if hasattr(self, "toolbar_hex_entry"):
            self.toolbar_hex_entry.setStyleSheet(
                f"QLineEdit {{ background: {bar_palette.surface_alt}; color: {bar_palette.text}; "
                f"border: 1px solid {bar_palette.divider}; border-radius: 5px; padding: 0 4px; font-size: 10px; font-weight: 600; }}"
                f"QLineEdit:focus {{ border: 1px solid {bar_palette.accent}; }}"
            )

    def _unregister_appbar(self) -> None:
        appbar, self._appbar = self._appbar, None
        self._appbar_ready = False
        if appbar is not None:
            appbar.unregister()

    def _close_transient_windows(self) -> None:
        """Close every top-level transient before the dock or Qt application exits."""
        for transient in (
            self._active_module_dialog,
            self._kai_popover,
            self._speech_popover,
            self._chat_window,
            getattr(self, "_preferences_dialog", None),
        ):
            if transient is not None:
                try:
                    transient.close()
                except RuntimeError:
                    # Qt.Popup/WA_DeleteOnClose may already have destroyed it.
                    pass
        self._active_module_dialog = None
        self._active_module_key = None
        self._kai_popover = None
        self._chat_window = None

    def closeEvent(self, event) -> None:  # noqa: N802
        if not self._closing:
            self._closing = True
            self._clock_timer.stop()
            self._stimulus_timer.stop()
            self._browser_content_timer.stop()
            self._affect_timer.stop()
            self._movement_timer.stop()
            self._stop_file_drag_watchdog()
            self._file_drag_active = False
            self._petting_timer.stop()
            self._holy_touch.stop()
            self._reminder_timer.stop()
            self._personality_timer.stop()
            self._session_lock_timer.stop()
            self._unregister_session_notifications()
            self.timer_service.shutdown()
            try:
                self._clipboard.dataChanged.disconnect(self._capture_clipboard)
            except (RuntimeError, TypeError):
                pass
            self._tray.hide()
            # Transient windows are independent Qt top-levels; close them
            # explicitly so none is left visible after the dock exits.
            self._close_transient_windows()
            self._movement_arrival_callback = None
            self.animator.stop()
            self.stimuli.reset()
            self.runtime.request_shutdown()
            threading.Thread(
                target=self.synapse_runtime.shutdown,
                name="synapse-windows-cleanup",
                daemon=True,
            ).start()
            self._dispatcher.close()
            self._unregister_appbar()
            threading.Thread(
                target=self.runtime.wait_stopped,
                kwargs={"timeout": None},
                name="kai-windows-cleanup",
                daemon=True,
            ).start()
        event.accept()
