"""Native Windows module hub. UI adapters use Qt; domain data stays local/offline."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import ast
import colorsys
import ctypes
import math
import time

from html import escape
from PySide6.QtCore import Qt, QTimer, QDateTime, QSize, QRectF, Signal
from PySide6.QtGui import QColor, QDesktopServices, QKeySequence, QCursor, QLinearGradient, QPainter, QPen
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDateTimeEdit, QDialog, QFileDialog, QFormLayout, QLineEdit,
    QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QSpinBox, QTabWidget, QTextEdit, QTimeEdit, QVBoxLayout, QWidget,
    QGridLayout, QFrame, QScrollArea, QStackedWidget,
)

from kairos_bar.core.settings import Settings, DEFAULTS
from kairos_bar.core.kairos_flow_profiles import get_profiles, normalize_profiles
from kairos_bar.core.notes import NotesStore
from kairos_bar.core.holy_touch import (
    LocalBibleProvider, toggle_favorite,
    set_daily_activity, record_walk_action,
)
from kairos_bar.interface.qt.icon_utils import color_swatch_icon, install_press_feedback, symbolic_icon
from kairos_bar.interface.qt.theme import palette_for, resolve_theme_mode


class RuledNoteEditor(QTextEdit):
    """QTextEdit with ruled notebook lines matching the Linux Notes popover."""

    def __init__(self, paper_color: str, rule_color: str, text_color: str, parent=None) -> None:
        super().__init__(parent)
        self._paper_color = QColor(paper_color)
        self._rule_color = QColor(rule_color)
        self.setObjectName("notesEditor")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.document().setDocumentMargin(10)
        self.setStyleSheet(
            f"QTextEdit#notesEditor {{ background: {paper_color}; color: {text_color}; "
            "border: 0; border-radius: 10px; padding: 2px 6px; font-size: 13px; }"
        )
        self.verticalScrollBar().valueChanged.connect(lambda _v: self.viewport().update())

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self.viewport())
        painter.fillRect(self.viewport().rect(), self._paper_color)
        line_height = max(18, self.fontMetrics().lineSpacing())
        scroll_y = self.verticalScrollBar().value()
        margin = round(self.document().documentMargin())
        offset = (margin + line_height - (scroll_y % line_height)) % line_height
        if offset <= 3:
            offset += line_height
        painter.setPen(QPen(self._rule_color, 1))
        width = self.viewport().width()
        height = self.viewport().height()
        y = offset
        while y < height:
            painter.drawLine(10, y, max(10, width - 10), y)
            y += line_height
        painter.end()
        super().paintEvent(event)


class TimerRingWidget(QWidget):
    """Circular progress ring matching the Linux Timer popover."""

    def __init__(self, track_color: str, accent_color: str, parent=None) -> None:
        super().__init__(parent)
        self._track_color = QColor(track_color)
        self._accent_color = QColor(accent_color)
        self._progress = 0.0
        self.setFixedSize(102, 102)

    def set_progress(self, progress: float) -> None:
        clamped = max(0.0, min(1.0, float(progress)))
        if abs(clamped - self._progress) > 0.001:
            self._progress = clamped
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        stroke = 7.0
        inset = stroke / 2.0 + 4.0
        rect = QRectF(inset, inset, self.width() - 2 * inset, self.height() - 2 * inset)
        track_pen = QPen(self._track_color, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(track_pen)
        painter.drawEllipse(rect)
        if self._progress > 0.0:
            accent_pen = QPen(self._accent_color, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(accent_pen)
            painter.drawArc(rect, 90 * 16, round(-360 * 16 * self._progress))
        painter.end()


class ColorSpectrumWidget(QWidget):
    """Interactive HSV saturation/value canvas and hue slider matching Linux Gtk.ColorChooser."""

    colorChanged = Signal(QColor)

    def __init__(self, initial: QColor, border_color: str, parent=None) -> None:
        super().__init__(parent)
        self._border = QColor(border_color)
        self._hue = max(0, initial.hsvHue())
        self._sat = initial.hsvSaturation() / 255.0
        self._val = initial.value() / 255.0
        self._drag_target: str | None = None
        self.setMinimumHeight(148)
        self.setMaximumHeight(148)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def set_color(self, color: QColor) -> None:
        if not color.isValid():
            return
        hue = color.hsvHue()
        if hue >= 0:
            self._hue = hue
        self._sat = color.hsvSaturation() / 255.0
        self._val = color.value() / 255.0
        self.update()

    def current_color(self) -> QColor:
        return QColor.fromHsv(
            max(0, min(359, round(self._hue))),
            max(0, min(255, round(self._sat * 255))),
            max(0, min(255, round(self._val * 255))),
        )

    def _sv_rect(self) -> QRectF:
        return QRectF(0, 0, max(10, self.width()), max(10, self.height() - 22))

    def _hue_rect(self) -> QRectF:
        return QRectF(0, max(12, self.height() - 14), max(10, self.width()), 14)

    def _update_from_point(self, pos) -> None:
        sv = self._sv_rect()
        hue_rect = self._hue_rect()
        if self._drag_target == "sv":
            self._sat = max(0.0, min(1.0, (pos.x() - sv.left()) / max(1.0, sv.width())))
            self._val = max(0.0, min(1.0, 1.0 - (pos.y() - sv.top()) / max(1.0, sv.height())))
            self.update()
            self.colorChanged.emit(self.current_color())
        elif self._drag_target == "hue":
            ratio = max(0.0, min(1.0, (pos.x() - hue_rect.left()) / max(1.0, hue_rect.width())))
            self._hue = round(ratio * 359)
            self.update()
            self.colorChanged.emit(self.current_color())

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            self._drag_target = "hue" if pos.y() >= self._hue_rect().top() - 4 else "sv"
            self._update_from_point(pos)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_target is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._update_from_point(event.position())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._drag_target is not None:
            self._drag_target = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        sv = self._sv_rect()
        pure = QColor.fromHsv(self._hue, 255, 255)
        horiz = QLinearGradient(sv.topLeft(), sv.topRight())
        horiz.setColorAt(0.0, QColor("#FFFFFF"))
        horiz.setColorAt(1.0, pure)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(horiz)
        painter.drawRoundedRect(sv, 8, 8)

        vert = QLinearGradient(sv.topLeft(), sv.bottomLeft())
        vert.setColorAt(0.0, QColor(0, 0, 0, 0))
        vert.setColorAt(1.0, QColor(0, 0, 0, 255))
        painter.setBrush(vert)
        painter.drawRoundedRect(sv, 8, 8)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(self._border, 1))
        painter.drawRoundedRect(sv.adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)

        hx = sv.left() + self._sat * sv.width()
        hy = sv.top() + (1.0 - self._val) * sv.height()
        painter.setPen(QPen(QColor("#000000"), 2.5))
        painter.drawEllipse(QRectF(hx - 6, hy - 6, 12, 12))
        painter.setPen(QPen(QColor("#FFFFFF"), 1.5))
        painter.drawEllipse(QRectF(hx - 6, hy - 6, 12, 12))

        hr = self._hue_rect()
        hue_grad = QLinearGradient(hr.topLeft(), hr.topRight())
        for step in range(7):
            hue_grad.setColorAt(step / 6.0, QColor.fromHsv(min(359, step * 60), 255, 255))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(hue_grad)
        painter.drawRoundedRect(hr, 7, 7)

        kx = hr.left() + (self._hue / 359.0) * hr.width()
        painter.setBrush(QColor("#FFFFFF"))
        painter.setPen(QPen(QColor("#111111"), 1.2))
        painter.drawEllipse(QRectF(max(hr.left(), min(hr.right() - 12, kx - 6)), hr.top() + 1, 12, 12))
        painter.end()


class WindowsModuleHub(QDialog):
    """Windows counterpart for Bible, Holy Touch, notes, reminders and utilities."""

    def __init__(self, settings: Settings, parent: QWidget | None = None,
                 on_bible_opened=None, on_bible_read=None, on_kai_expression=None,
                 dispatcher=None, timer_service=None, initial_tab: int = 0,
                 on_profile_selected=None, on_color_selected=None):
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.settings = settings
        self.notes = NotesStore()
        self.bible = LocalBibleProvider()
        self.on_bible_opened = on_bible_opened
        self.on_bible_read = on_bible_read
        self.on_kai_expression = on_kai_expression
        self.dispatcher = dispatcher
        self.timer_service = timer_service
        self.on_profile_selected = on_profile_selected
        self.on_color_selected = on_color_selected
        self._current_verse = None
        self._bible_open_notified = False
        self.setObjectName("WindowsModuleHub")
        self.setWindowTitle("Kairos Bar · Módulos")
        self.setMinimumSize(250, 160)
        # A frameless Qt popup needs an alpha-capable native surface for rounded
        # corners. An opaque QDialog is always a rectangle, regardless of QSS.
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        palette = palette_for(resolve_theme_mode(parent))
        self._palette = palette
        self.setStyleSheet(
            "QDialog#WindowsModuleHub { background: transparent; border: none; }"
            f"QFrame#moduleHubSurface {{ background: {palette.popover}; border: 1px solid {palette.border}; border-radius: 14px; }}"
            f"QFrame#moduleHeaderDivider {{ background: {palette.divider}; max-height: 1px; border: 0; }}"
            f"QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget, QTabWidget, QStackedWidget {{ background: {palette.popover}; border: 0; }}"
            f"QTextEdit, QPlainTextEdit, QListWidget {{ background: {palette.surface_alt}; color: {palette.text}; border: 0; border-radius: 8px; padding: 6px; }}"
        )
        self._tab_titles = (
            "Almeida (1911)",
            "Holy Touch",
            "Notas",
            "Lembretes",
            "Timer & Pomodoro",
            "Clipboard",
            "Media Player",
            "Color Picker",
            "Ferramentas",
            "Kairos Flow",
            "Preferências",
        )
        self.tabs = QTabWidget(self)
        for page, label in (
            (self._build_bible(), "Bíblia"),
            (self._build_holy_touch(), "Holy Touch"),
            (self._build_notes(), "Notas"),
            (self._build_reminders(), "Lembretes"),
            (self._build_timer(), "Timer"),
            (self._build_clipboard(), "Clipboard"),
            (self._build_media(), "Media"),
            (self._build_color_picker(), "Cores"),
            (self._build_tools(), "Ferramentas"),
            (self._build_flow(), "Kairos Flow"),
            (self._build_settings(), "Preferências"),
        ):
            scroll = QScrollArea(self.tabs)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            scroll.setStyleSheet(f"QScrollArea {{ background: {palette.popover}; border: 0; }}")
            page.setObjectName("modulePage")
            page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            page.setStyleSheet(f"QWidget#modulePage {{ background: {palette.popover}; color: {palette.text}; }}")
            scroll.setWidget(page)
            self.tabs.addTab(scroll, label)
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)
        surface = QFrame(self)
        surface.setObjectName("moduleHubSurface")
        layout = QVBoxLayout(surface)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(6)
        outer_layout.addWidget(surface)

        self.header_title = QLabel("", surface)
        self.header_title.setStyleSheet(
            f"font-size: 13px; font-weight: 700; color: {self._palette.accent}; letter-spacing: 0.2px;"
        )
        close_button = QPushButton(surface)
        close_button.setIcon(symbolic_icon("x-symbolic.svg", idle_color=self._palette.text, hover_color=self._palette.accent))
        close_button.setIconSize(QSize(15, 15))
        close_button.setFixedSize(26, 26)
        close_button.setProperty("variant", "ghost")
        close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close_button.setToolTip("Fechar")
        close_button.clicked.connect(self.close)
        header = QHBoxLayout()
        header.setContentsMargins(2, 0, 0, 0)
        header.setSpacing(6)
        header.addWidget(self.header_title, 1)
        header.addWidget(close_button)
        header_divider = QFrame(surface)
        header_divider.setObjectName("moduleHeaderDivider")
        layout.addLayout(header)
        layout.addWidget(header_divider)
        layout.addWidget(self.tabs)
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().hide()
        self.tabs.setCurrentIndex(max(0, min(self.tabs.count() - 1, int(initial_tab))))
        self._apply_saved_flow_visibility()
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self._on_tab_changed(self.tabs.currentIndex())
        self.finished.connect(lambda *_: self._shutdown_services())

    def _page(self, title: str, description: str = ""):
        del title, description
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        return page, layout

    def _card(self, margins=(10, 9, 10, 9), spacing=6):
        card = QFrame()
        card.setProperty("class", "moduleCard")
        card.setStyleSheet(
            f"QFrame {{ background: {self._palette.surface}; border: 1px solid {self._palette.divider}; border-radius: 10px; }}"
            "QFrame QLabel, QFrame QCheckBox { background: transparent; border: 0; }"
        )
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(*margins)
        card_layout.setSpacing(spacing)
        return card, card_layout

    @staticmethod
    def _action_icon(label: str) -> str:
        text = label.casefold()
        rules = (
            (("limpar",), "list-x-symbolic.svg"),
            (("capítulo", "documentos", "downloads", "pasta de dados", "abrir pasta"), "file-symbolic.svg"),
            (("aleatório",), "shuffle-symbolic.svg"),
            (("favoritar", "favoritos"), "pin-symbolic.svg"),
            (("conclu", "marcar leitura", "guardar", "aplicar perfil"), "check-symbolic.svg"),
            (("histórico",), "calendar-days-symbolic.svg"),
            (("ainda não", "pausar"), "pause-symbolic.svg"),
            (("pomodoro", "temporizador"), "kairos-timer-symbolic.svg"),
            (("nova nota", "adicionar", "agendar"), "plus-symbolic.svg"),
            (("eliminar",), "trash-2-symbolic.svg"),
            (("iniciar", "reproduzir"), "play-symbolic.svg"),
            (("retomar", "reiniciar", "atualizar"), "rotate-ccw-symbolic.svg"),
            (("copiar",), "copy-symbolic.svg"),
            (("anterior",), "skip-back-symbolic.svg"),
            (("seguinte",), "skip-forward-symbolic.svg"),
            (("volume", "silenciar"), "volume-2-symbolic.svg"),
            (("capturar cor",), "kairos-pipette-symbolic.svg"),
            (("conversor",), "refresh-cw-symbolic.svg"),
            (("passagem",), "bible-symbolic.svg"),
        )
        for needles, filename in rules:
            if any(needle in text for needle in needles):
                return filename
        return "check-symbolic.svg"

    def _icon_button(self, icon_file: str, label: str, callback, layout=None, *, size: int = 34, icon_size: int = 16, primary: bool = False, danger: bool = False):
        button = QPushButton()
        idle = self._palette.accent_text if primary else self._palette.text
        hover = self._palette.accent_text if primary else (self._palette.danger_fg if danger else self._palette.accent)
        button.setIcon(symbolic_icon(icon_file, size=size, idle_color=idle, hover_color=hover))
        button.setIconSize(QSize(icon_size, icon_size))
        button.setFixedSize(size, size)
        button.setToolTip(label)
        button.setAccessibleName(label)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setAutoDefault(False)
        radius = size // 2
        if primary:
            button.setStyleSheet(
                f"QPushButton {{ background: {self._palette.accent}; color: {self._palette.accent_text}; border: 0; border-radius: {radius}px; padding: 0; }}"
                f"QPushButton:hover:!disabled {{ background: {self._palette.accent}; }}"
                f"QPushButton:disabled {{ background: {self._palette.surface_alt}; }}"
            )
        elif danger:
            button.setStyleSheet(
                f"QPushButton {{ background: {self._palette.surface}; color: {self._palette.text}; border: 0; border-radius: {radius}px; padding: 0; }}"
                f"QPushButton:hover:!disabled {{ background: {self._palette.danger_bg}; color: {self._palette.danger_fg}; }}"
                f"QPushButton:disabled {{ background: transparent; }}"
            )
        else:
            button.setStyleSheet(
                f"QPushButton {{ background: {self._palette.surface}; color: {self._palette.text}; border: 0; border-radius: {radius}px; padding: 0; }}"
                f"QPushButton:hover:!disabled {{ background: {self._palette.selected}; }}"
                f"QPushButton:pressed {{ background: {self._palette.accent}; }}"
                f"QPushButton:disabled {{ background: transparent; }}"
            )
        button.clicked.connect(callback)
        if layout is not None:
            layout.addWidget(button)
        return button

    def _pill_button(self, label: str, icon_file: str | None, callback, layout=None, *, primary: bool = False, danger: bool = False):
        button = QPushButton(label)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setAutoDefault(False)
        if icon_file:
            idle = self._palette.accent_text if primary else (self._palette.danger_fg if danger else self._palette.text)
            hover = self._palette.accent_text if primary else (self._palette.danger_fg if danger else self._palette.accent)
            button.setIcon(symbolic_icon(icon_file, size=20, idle_color=idle, hover_color=hover))
            button.setIconSize(QSize(14, 14))
        if primary:
            button.setProperty("variant", "primary")
        elif danger:
            button.setProperty("variant", "danger")
        button.clicked.connect(callback)
        if layout is not None:
            layout.addWidget(button)
        return button

    def _button(self, label, callback, layout):
        return self._icon_button(self._action_icon(label), label, callback, layout, size=34, icon_size=16)

    def _build_bible(self):
        page, layout = self._page("Almeida (1911)")
        controls = QHBoxLayout()
        controls.setSpacing(5)
        self.book = QComboBox()
        self.chapter = QSpinBox()
        self.chapter.setRange(1, 150)
        self.chapter.setFixedWidth(84)
        self.chapter.setPrefix("Cap. ")
        books = self.bible.list_books() if self.bible.ready else []
        for book in books:
            self.book.addItem(book["name"], book["usfm"])
        self.book.currentIndexChanged.connect(self._update_chapter_range)
        self.chapter.valueChanged.connect(self._load_chapter)
        prev_btn = self._icon_button("chevron-left-symbolic.svg", "Capítulo anterior", lambda: self._step_bible_chapter(-1), size=30, icon_size=14)
        next_btn = self._icon_button("chevron-right-symbolic.svg", "Próximo capítulo", lambda: self._step_bible_chapter(1), size=30, icon_size=14)
        controls.addWidget(self.book, 1)
        controls.addWidget(prev_btn)
        controls.addWidget(self.chapter)
        controls.addWidget(next_btn)
        layout.addLayout(controls)

        self.bible_text = QTextEdit()
        self.bible_text.setObjectName("bibleReader")
        self.bible_text.setFrameShape(QFrame.Shape.NoFrame)
        self.bible_text.setStyleSheet(
            f"QTextEdit#bibleReader {{ background: {self._palette.surface_alt}; color: {self._palette.text}; "
            "border: 0; border-radius: 10px; padding: 10px 12px; font-size: 12px; }"
        )
        self.bible_text.setReadOnly(True)
        layout.addWidget(self.bible_text, 1)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        translation_note = QLabel("Almeida (1911) · Offline")
        translation_note.setStyleSheet(f"color: {self._palette.muted}; font-size: 10px;")
        actions.addWidget(translation_note, 1)
        self._icon_button("shuffle-symbolic.svg", "Versículo aleatório", self._random_verse, actions, size=32, icon_size=15)
        self._icon_button("pin-symbolic.svg", "Favoritar", self._favorite_verse, actions, size=32, icon_size=15)
        layout.addLayout(actions)
        if books:
            last_book = str(self.settings.get("bible_last_book", "GEN"))
            index = self.book.findData(last_book)
            self.book.setCurrentIndex(max(0, index))
            self.chapter.setValue(int(self.settings.get("bible_last_chapter", 1)))
            self._load_chapter()
        else:
            self.bible_text.setPlainText("A base Almeida (1911) não está disponível ou não passou na validação.")
        return page

    def _step_bible_chapter(self, delta: int) -> None:
        books = self.bible.list_books() if self.bible.ready else []
        if not books:
            return
        current_usfm = self.book.currentData()
        cur_idx = next((i for i, b in enumerate(books) if b["usfm"] == current_usfm), 0)
        target = self.chapter.value() + delta
        if 1 <= target <= self.chapter.maximum():
            self.chapter.setValue(target)
            return
        if delta < 0 and cur_idx > 0:
            prev_book = books[cur_idx - 1]
            self.book.setCurrentIndex(cur_idx - 1)
            self.chapter.setValue(prev_book["chapters"])
        elif delta > 0 and cur_idx + 1 < len(books):
            self.book.setCurrentIndex(cur_idx + 1)
            self.chapter.setValue(1)

    def _update_chapter_range(self, *_):
        book = next((b for b in self.bible.list_books() if b["usfm"] == self.book.currentData()), None)
        if book:
            self.chapter.blockSignals(True)
            self.chapter.setRange(1, book["chapters"])
            self.chapter.setValue(1)
            self.chapter.blockSignals(False)
            self._load_chapter()

    def _load_chapter(self, *_):
        if not self.book.currentData():
            return
        try:
            data = self.bible.fetch_chapter(str(self.book.currentData()), self.chapter.value())
            html_lines = [
                f"<p style='margin: 0 0 6px 0; line-height: 1.45;'>"
                f"<span style='color: {self._palette.accent}; font-weight: 700;'>{n}</span> "
                f"{escape(verse)}</p>"
                for n, verse in data["verses"]
            ]
            self.bible_text.setHtml("".join(html_lines))
            self.settings.set("bible_last_book", data["book_id"])
            self.settings.set("bible_last_chapter", data["chapter"])
            self._current_verse = {
                "id": f"chapter:{data['book_id']}:{data['chapter']}",
                "reference": f"{data['book_name']} {data['chapter']}",
                "text": self.bible_text.toPlainText(),
                "translation": data["translation"],
            }
        except Exception as error:
            self.bible_text.setPlainText(f"Não foi possível abrir este capítulo: {error}")

    def _random_verse(self):
        try:
            verse = self.bible.fetch_random_passage()
            self._current_verse = verse
            self.bible_text.setHtml(
                f"<p style='margin: 0 0 8px 0; color: {self._palette.accent}; font-weight: 700;'>{escape(verse['reference'])}</p>"
                f"<p style='margin: 0; line-height: 1.5;'>{escape(verse['text'])}</p>"
            )
        except Exception as error:
            QMessageBox.warning(self, "Bíblia", str(error))

    def _on_tab_changed(self, index):
        if hasattr(self, "header_title") and 0 <= index < len(self._tab_titles):
            self.header_title.setText(self._tab_titles[index])
        if self.tabs.tabText(index) == "Bíblia" and not self._bible_open_notified:
            self._bible_open_notified = True
            if self.on_bible_opened:
                self.on_bible_opened()

    def _mark_read(self):
        set_daily_activity(self.settings, "reading", True)
        if self.on_bible_read:
            self.on_bible_read()
        self._notify("Bíblia", "Leitura marcada como concluída. Que a Palavra produza fruto.")

    def _favorite_verse(self):
        if not self._current_verse:
            return
        state = toggle_favorite(self.settings, self._current_verse)
        QMessageBox.information(self, "Bíblia", "Adicionado aos favoritos." if state else "Removido dos favoritos.")

    def _build_holy_touch(self):
        page, layout = self._page("Holy Touch")
        toggles_card, toggles_layout = self._card(margins=(10, 9, 10, 9), spacing=7)
        self.ht_enabled = QCheckBox("Ativar Holy Touch")
        self.ht_enabled.setChecked(bool(self.settings.get("holy_touch_enabled", False)))
        self.ht_verses = QCheckBox("Lembretes com passagens bíblicas")
        self.ht_verses.setChecked(bool(self.settings.get("holy_touch_verses_enabled", True)))
        self.ht_walks = QCheckBox("Lembretes Daily Walk")
        self.ht_walks.setChecked(bool(self.settings.get("holy_touch_daily_walk_enabled", True)))
        toggles_layout.addWidget(self.ht_enabled)
        toggles_layout.addWidget(self.ht_verses)
        toggles_layout.addWidget(self.ht_walks)
        layout.addWidget(toggles_card)

        schedule_card, schedule_layout = self._card(margins=(10, 9, 10, 9), spacing=6)
        verse_lbl = QLabel("Horários de passagens (HH:MM)")
        verse_lbl.setStyleSheet(f"color: {self._palette.muted}; font-size: 11px; font-weight: 600;")
        schedule_layout.addWidget(verse_lbl)
        self.verse_times = QTextEdit()
        self.verse_times.setFixedHeight(38)
        self.verse_times.setPlainText(", ".join(x["time"] for x in self.settings.get("holy_touch_verse_slots", []) if x.get("enabled", True)))
        schedule_layout.addWidget(self.verse_times)
        walk_lbl = QLabel("Horários Daily Walk (HH:MM)")
        walk_lbl.setStyleSheet(f"color: {self._palette.muted}; font-size: 11px; font-weight: 600;")
        schedule_layout.addWidget(walk_lbl)
        self.walk_times = QTextEdit()
        self.walk_times.setFixedHeight(38)
        self.walk_times.setPlainText(", ".join(x["time"] for x in self.settings.get("holy_touch_walk_slots", []) if x.get("enabled", True)))
        schedule_layout.addWidget(self.walk_times)
        layout.addWidget(schedule_card)

        self.ht_status = QLabel("As alterações são guardadas automaticamente.")
        self.ht_status.setWordWrap(True)
        self.ht_status.setStyleSheet(f"color: {self._palette.muted}; font-size: 10px; padding: 0 2px;")
        layout.addWidget(self.ht_status)
        self.ht_enabled.toggled.connect(self._save_holy_touch)
        self.ht_verses.toggled.connect(self._save_holy_touch)
        self.ht_walks.toggled.connect(self._save_holy_touch)
        self.verse_times.textChanged.connect(self._save_holy_touch)
        self.walk_times.textChanged.connect(self._save_holy_touch)
        layout.addStretch(1)
        return page

    def _show_verse_collection(self, title, setting_key):
        verses = self.settings.get(setting_key, [])
        dialog = VerseCollectionDialog(title, verses if isinstance(verses, list) else [], self)
        dialog.exec()

    def _record_walk(self, action):
        record_walk_action(self.settings, "walk:manual", action)
        self.ht_status.setText("Registado: " + ("Daily Walk concluído." if action == "complete" else "ainda não."))

    def _snooze_walk(self):
        from kairos_bar.core.holy_touch import snooze_walk
        snooze_walk(self.settings, "walk:manual", 10)
        self.ht_status.setText("Daily Walk adiado por 10 minutos.")

    @staticmethod
    def _slots_from_text(text):
        values = []
        for item in text.replace("\n", ",").split(","):
            value = item.strip()
            if len(value) == 5 and value[2] == ":" and value[:2].isdigit() and value[3:].isdigit():
                hour, minute = int(value[:2]), int(value[3:])
                if hour < 24 and minute < 60 and value not in [x["time"] for x in values]:
                    values.append({"time": value, "enabled": True})
        return values

    def _save_holy_touch(self):
        self.settings.set("holy_touch_enabled", self.ht_enabled.isChecked())
        self.settings.set("holy_touch_verses_enabled", self.ht_verses.isChecked())
        self.settings.set("holy_touch_daily_walk_enabled", self.ht_walks.isChecked())
        self.settings.set("holy_touch_verse_slots", self._slots_from_text(self.verse_times.toPlainText()))
        self.settings.set("holy_touch_walk_slots", self._slots_from_text(self.walk_times.toPlainText()))
        self.ht_status.setText("Preferências guardadas. O scheduler da barra aplica as alterações sem precisares de manter esta janela aberta.")

    def _show_holy_touch_event(self, event):
        if event.get("kind") == "verse":
            passage = event.get("verse", {})
            self._notify("Holy Touch · " + passage.get("reference", "Passagem bíblica"), passage.get("text", ""))
        else:
            self._notify("Holy Touch · Daily Walk", "Está na hora de fazer uma pausa consciente.")
        if self.on_kai_expression:
            self.on_kai_expression("happy")

    def _notify(self, title, body):
        parent = self.parentWidget()
        tray = getattr(parent, "_tray", None)
        if tray is not None:
            tray.showMessage(title, body[:240])
        else:
            QMessageBox.information(self, title, body[:1200])

    def _build_notes(self):
        page, layout = self._page("Notas")
        self.notes.ensure_active_note()

        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self._notes_toggle_button = self._pill_button("Notas", "book-symbolic.svg", self._toggle_notes_view)
        toolbar.addWidget(self._notes_toggle_button)
        toolbar.addStretch(1)
        self._icon_button("plus-symbolic.svg", "Nova nota", self._new_note, toolbar, size=30, icon_size=14)
        self._icon_button("trash-2-symbolic.svg", "Eliminar", self._request_delete_note, toolbar, size=30, icon_size=14, danger=True)
        layout.addLayout(toolbar)

        self._notes_confirm_bar = QFrame()
        self._notes_confirm_bar.setStyleSheet(
            f"QFrame {{ background: {self._palette.danger_bg}; border-radius: 8px; }}"
            "QLabel { background: transparent; font-weight: 600; font-size: 11px; }"
        )
        confirm_layout = QHBoxLayout(self._notes_confirm_bar)
        confirm_layout.setContentsMargins(10, 6, 8, 6)
        confirm_layout.setSpacing(6)
        confirm_lbl = QLabel("Eliminar esta nota?")
        confirm_layout.addWidget(confirm_lbl, 1)
        self._pill_button("Cancelar", None, lambda: self._notes_confirm_bar.hide(), confirm_layout)
        self._pill_button("Eliminar", None, self._confirm_delete_note, confirm_layout, danger=True)
        self._notes_confirm_bar.hide()
        layout.addWidget(self._notes_confirm_bar)

        self._notes_stack = QStackedWidget()
        editor_page = QWidget()
        editor_layout = QVBoxLayout(editor_page)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        editor_layout.setSpacing(6)
        self.note_title = QLineEdit()
        self.note_title.setPlaceholderText("Título da nota")
        self.note_title.setStyleSheet(
            f"QLineEdit {{ background: {self._palette.surface}; color: {self._palette.text}; "
            "border: 1px solid transparent; border-radius: 8px; padding: 7px 10px; font-size: 13px; font-weight: 650; }"
            f"QLineEdit:focus {{ border: 1px solid {self._palette.accent}; }}"
        )
        self.note_body = RuledNoteEditor(self._palette.paper, self._palette.paper_rule, self._palette.text)
        self.note_body.textChanged.connect(self._save_current_note)
        self.note_title.textChanged.connect(self._save_current_note)
        editor_layout.addWidget(self.note_title)
        editor_layout.addWidget(self.note_body, 1)

        list_page = QWidget()
        list_layout = QVBoxLayout(list_page)
        list_layout.setContentsMargins(0, 0, 0, 0)
        list_layout.setSpacing(6)
        self.note_list = QListWidget()
        self.note_list.setObjectName("notesList")
        self.note_list.setStyleSheet(
            f"QListWidget#notesList {{ background: {self._palette.surface_alt}; color: {self._palette.text}; border: 0; border-radius: 10px; padding: 6px; }}"
        )
        self.note_list.currentItemChanged.connect(self._select_note)
        self.note_list.itemClicked.connect(lambda _item: self._set_notes_view(0))
        list_layout.addWidget(self.note_list, 1)

        self._notes_stack.addWidget(editor_page)
        self._notes_stack.addWidget(list_page)
        layout.addWidget(self._notes_stack, 1)

        self._notes_status = QLabel("Guardado localmente")
        self._notes_status.setStyleSheet(f"color: {self._palette.muted}; font-size: 10px; padding: 0 2px;")
        layout.addWidget(self._notes_status)

        self._refresh_notes()
        return page

    def _set_notes_view(self, index: int) -> None:
        self._notes_stack.setCurrentIndex(index)
        if index == 1:
            self._notes_toggle_button.setText("Editor")
            self._notes_toggle_button.setToolTip("Voltar ao editor")
        else:
            count = len(self.notes.list_notes())
            self._notes_toggle_button.setText(f"Notas ({count})")
            self._notes_toggle_button.setToolTip("Ver lista de notas")

    def _toggle_notes_view(self) -> None:
        self._set_notes_view(0 if self._notes_stack.currentIndex() == 1 else 1)

    def _refresh_notes(self, selected=None):
        notes = self.notes.list_notes()
        self.note_list.blockSignals(True)
        self.note_list.clear()
        for note in notes:
            item = QListWidgetItem(note.title or "Sem título")
            item.setData(Qt.ItemDataRole.UserRole, note.id)
            self.note_list.addItem(item)
            if note.id == (selected or self.notes.active_note_id):
                self.note_list.setCurrentItem(item)
        self.note_list.blockSignals(False)
        current = self.notes.get_note(selected or self.notes.active_note_id or "")
        self.note_title.blockSignals(True)
        self.note_body.blockSignals(True)
        self.note_title.setText(current.title if current else "")
        self.note_body.setPlainText(current.content if current else "")
        self.note_title.blockSignals(False)
        self.note_body.blockSignals(False)
        if hasattr(self, "_notes_toggle_button"):
            self._set_notes_view(self._notes_stack.currentIndex())

    def _select_note(self, current, _previous):
        if current:
            self._refresh_notes(current.data(Qt.ItemDataRole.UserRole))
            self.notes.set_active_note(str(current.data(Qt.ItemDataRole.UserRole)))

    def _save_current_note(self, *_):
        current = self.note_list.currentItem()
        if current:
            self.notes.update_note(str(current.data(Qt.ItemDataRole.UserRole)), title=self.note_title.text(), content=self.note_body.toPlainText())
            current.setText(self.note_title.text() or "Sem título")
            if hasattr(self, "_notes_status"):
                self._notes_status.setText("Guardado localmente")

    def _new_note(self):
        note = self.notes.create_note("Nova nota", "")
        self._refresh_notes(note.id)
        self._set_notes_view(0)
        self.note_title.setFocus(Qt.FocusReason.OtherFocusReason)
        self.note_title.selectAll()

    def _request_delete_note(self):
        if self.note_list.currentItem() is not None:
            self._notes_confirm_bar.setVisible(not self._notes_confirm_bar.isVisible())

    def _confirm_delete_note(self):
        self._notes_confirm_bar.hide()
        current = self.note_list.currentItem()
        if current:
            self.notes.delete_note(str(current.data(Qt.ItemDataRole.UserRole)))
            self.notes.ensure_active_note()
            self._refresh_notes()

    def _delete_note(self):
        self._request_delete_note()

    def _build_reminders(self):
        page, layout = self._page("Lembretes")
        input_card, input_layout = self._card(margins=(10, 9, 10, 9), spacing=7)
        self.reminder_text = QLineEdit()
        self.reminder_text.setPlaceholderText("Escreve o lembrete…")
        self.reminder_text.returnPressed.connect(self._add_reminder)
        input_layout.addWidget(self.reminder_text)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.reminder_due = QDateTimeEdit(QDateTime.currentDateTime().addSecs(3600))
        self.reminder_due.setDisplayFormat("dd/MM/yyyy HH:mm")
        self.reminder_due.setCalendarPopup(True)
        row.addWidget(self.reminder_due, 1)
        self._pill_button("Agendar", "plus-symbolic.svg", self._add_reminder, row, primary=True)
        input_layout.addLayout(row)
        layout.addWidget(input_card)

        self.reminder_list = QListWidget()
        layout.addWidget(self.reminder_list, 1)
        self.reminder_empty = QLabel("Nenhum lembrete agendado")
        self.reminder_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.reminder_empty.setStyleSheet(
            f"background: {self._palette.surface_alt}; color: {self._palette.muted}; border-radius: 10px; padding: 18px; font-size: 11px;"
        )
        layout.addWidget(self.reminder_empty, 1)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        actions.addStretch(1)
        self._pill_button("Concluir", "check-symbolic.svg", self._complete_reminder, actions)
        self._pill_button("Eliminar", "trash-2-symbolic.svg", self._delete_reminder, actions, danger=True)
        layout.addLayout(actions)
        self._refresh_reminders()
        return page

    def _refresh_reminders(self):
        self.reminder_list.clear()
        for item in self.settings.get("productivity_items", []):
            if isinstance(item, dict):
                due = str(item.get("due_at", ""))
                try:
                    due_fmt = datetime.fromisoformat(due).astimezone().strftime("%d/%m · %H:%M")
                except ValueError:
                    due_fmt = due
                self.reminder_list.addItem(f"{'✓' if item.get('done') else '○'}  {item.get('text', 'Lembrete')} · {due_fmt}")
        has_items = self.reminder_list.count() > 0
        self.reminder_list.setVisible(has_items)
        if hasattr(self, "reminder_empty"):
            self.reminder_empty.setVisible(not has_items)

    def _add_reminder(self):
        text = self.reminder_text.text().strip()
        if not text:
            return
        items = list(self.settings.get("productivity_items", []))
        items.append({"id": str(time.time_ns()), "text": text, "due_at": self.reminder_due.dateTime().toPython().astimezone().isoformat(timespec="minutes"), "done": False})
        self.settings.set("productivity_items", items)
        self.reminder_text.clear()
        self._refresh_reminders()

    def _selected_reminder(self):
        index = self.reminder_list.currentRow()
        items = list(self.settings.get("productivity_items", []))
        return items, index

    def _complete_reminder(self):
        items, index = self._selected_reminder()
        if 0 <= index < len(items):
            items[index]["done"] = True
            self.settings.set("productivity_items", items)
            self._refresh_reminders()

    def _delete_reminder(self):
        items, index = self._selected_reminder()
        if 0 <= index < len(items):
            items.pop(index)
            self.settings.set("productivity_items", items)
            self._refresh_reminders()

    def _check_reminders(self):
        now = datetime.now().astimezone()
        items = list(self.settings.get("productivity_items", []))
        notified = set(self.settings.get("notified_reminders", []))
        changed = False
        for item in items:
            if not isinstance(item, dict) or item.get("done") or item.get("id") in notified:
                continue
            try:
                due = datetime.fromisoformat(item["due_at"]).astimezone()
            except (ValueError, KeyError, TypeError):
                continue
            if due <= now:
                self._notify("Lembrete · Kairos Bar", item.get("text", "Tens um lembrete."))
                notified.add(item["id"])
                changed = True
        if changed:
            self.settings.set("notified_reminders", list(notified))

    def _build_timer(self):
        page, layout = self._page("Timer & Pomodoro")
        saved_timer = self.settings.get("windows_timer_state", {})
        self._timer_remaining = max(0, int(saved_timer.get("remaining", 0))) if isinstance(saved_timer, dict) else 0
        self._timer_mode = str(saved_timer.get("mode", "timer")) if isinstance(saved_timer, dict) else "timer"
        self._timer_segment = str(saved_timer.get("segment", "focus")) if isinstance(saved_timer, dict) else "focus"
        initial = dict(self.timer_service.state) if self.timer_service is not None else {"remaining": 0, "status": "idle"}
        initial_remaining = max(0, int(initial.get("remaining", 0)))

        ring_container = QWidget()
        ring_grid = QGridLayout(ring_container)
        ring_grid.setContentsMargins(0, 2, 0, 2)
        self._timer_ring = TimerRingWidget(self._palette.divider, self._palette.accent)
        self.timer_display = QLabel(f"{initial_remaining // 60:02d}:{initial_remaining % 60:02d}" if initial_remaining else "25:00")
        self.timer_display.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.timer_display.setStyleSheet("font-size: 21px; font-weight: 700; background: transparent;")
        ring_grid.addWidget(self._timer_ring, 0, 0, Qt.AlignmentFlag.AlignCenter)
        ring_grid.addWidget(self.timer_display, 0, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(ring_container)

        self.timer_status = QLabel("Temporizador pausado restaurado." if initial_remaining else "Pronto")
        self.timer_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.timer_status.setStyleSheet(f"color: {self._palette.muted}; font-size: 11px;")
        layout.addWidget(self.timer_status)

        presets_row = QHBoxLayout()
        presets_row.setSpacing(5)
        presets_row.addStretch(1)
        self.timer_minutes = QSpinBox()
        self.timer_minutes.setRange(1, 240)
        self.timer_minutes.setValue(25)
        self.timer_minutes.setSuffix(" min")
        for mins in (5, 15, 25, 50):
            preset = QPushButton(f"{mins}m")
            preset.setProperty("variant", "pill")
            preset.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            preset.clicked.connect(lambda _c=False, m=mins: self.timer_minutes.setValue(m))
            presets_row.addWidget(preset)
        presets_row.addStretch(1)
        layout.addLayout(presets_row)

        cfg_card, cfg_layout = self._card(margins=(10, 8, 10, 8), spacing=6)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel("Temporizador"), 1)
        row.addWidget(self.timer_minutes)
        cfg_layout.addLayout(row)

        pomodoro = QHBoxLayout()
        pomodoro.setSpacing(6)
        self.focus_minutes = QSpinBox()
        self.focus_minutes.setRange(1, 240)
        self.focus_minutes.setValue(int(self.timer_service.state.get("focus_seconds", 1500)) // 60 if self.timer_service else 25)
        self.focus_minutes.setSuffix("m")
        self.break_minutes = QSpinBox()
        self.break_minutes.setRange(1, 120)
        self.break_minutes.setValue(int(self.timer_service.state.get("break_seconds", 300)) // 60 if self.timer_service else 5)
        self.break_minutes.setSuffix("m")
        pomodoro.addWidget(QLabel("Foco"))
        pomodoro.addWidget(self.focus_minutes)
        pomodoro.addStretch(1)
        pomodoro.addWidget(QLabel("Pausa"))
        pomodoro.addWidget(self.break_minutes)
        cfg_layout.addLayout(pomodoro)
        layout.addWidget(cfg_card)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch(1)
        self.timer_start_button = self._icon_button("play-symbolic.svg", "Iniciar temporizador", self._start_timer, actions, size=36, icon_size=16, primary=True)
        self.timer_pause_button = self._icon_button("pause-symbolic.svg", "Pausar", self._pause_timer, actions, size=36, icon_size=16, primary=True)
        self.timer_resume_button = self._icon_button("zap-symbolic.svg", "Retomar", self._resume_timer, actions, size=36, icon_size=16, primary=True)
        self.timer_reset_button = self._icon_button("rotate-ccw-symbolic.svg", "Reiniciar", self._reset_timer, actions, size=32, icon_size=15)
        self.timer_pomodoro_button = self._pill_button("Pomodoro", "kairos-timer-symbolic.svg", self._start_pomodoro, actions)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.timer_minutes.valueChanged.connect(lambda _v: self._refresh_idle_timer_display())
        if self.timer_service is not None:
            self.timer_service.changed.connect(self._update_timer_ui)
            self._update_timer_ui(dict(self.timer_service.state))
        else:
            self._update_timer_ui(initial)
        return page

    def _refresh_idle_timer_display(self) -> None:
        state = dict(self.timer_service.state) if self.timer_service is not None else {"status": "idle", "remaining": 0}
        if state.get("status", "idle") == "idle":
            self._update_timer_ui(state)

    def _update_timer_ui(self, state):
        status = state.get("status", "idle")
        segment = state.get("segment", "timer")
        remaining = max(0, int(state.get("remaining", 0)))
        if status == "idle" and remaining == 0:
            display_seconds = self.timer_minutes.value() * 60
            progress = 1.0
        else:
            display_seconds = remaining
            if segment == "focus" and self.timer_service is not None:
                total = max(1, int(self.timer_service.state.get("focus_seconds", display_seconds or 1)))
            elif segment == "break" and self.timer_service is not None:
                total = max(1, int(self.timer_service.state.get("break_seconds", display_seconds or 1)))
            else:
                total = max(1, self.timer_minutes.value() * 60, display_seconds)
            progress = max(0.0, min(1.0, display_seconds / total))
        if hasattr(self, "_timer_ring"):
            self._timer_ring.set_progress(progress)
        self.timer_display.setText(f"{display_seconds // 60:02d}:{display_seconds % 60:02d}")
        self.timer_status.setText(
            "Em execução · " + ("Foco" if segment == "focus" else "Pausa" if segment == "break" else "Temporizador")
            if status == "running" else "Em pausa" if status == "paused"
            else "Tempo concluído!" if status == "finished" else "Pronto"
        )
        running = status == "running"
        paused = status == "paused"
        active = running or paused
        self.timer_start_button.setVisible(not active)
        self.timer_pomodoro_button.setVisible(not active)
        self.timer_pause_button.setVisible(running)
        self.timer_resume_button.setVisible(paused)
        self.timer_reset_button.setVisible(active or status == "finished")

    def _start_timer(self):
        if self.timer_service is not None:
            self.timer_service.start(self.timer_minutes.value() * 60)

    def _start_pomodoro(self):
        if self.timer_service is not None:
            self.timer_service.start_pomodoro(
                self.focus_minutes.value() * 60,
                self.break_minutes.value() * 60,
            )

    def _pause_timer(self):
        if self.timer_service is not None:
            self.timer_service.pause()

    def _resume_timer(self):
        if self.timer_service is not None:
            self.timer_service.resume()

    def _reset_timer(self):
        if self.timer_service is not None:
            self.timer_service.reset()

    def _build_clipboard(self):
        page, layout = self._page("Clipboard")
        self.clipboard_search = QLineEdit()
        self.clipboard_search.setPlaceholderText("Pesquisar no histórico…")
        self.clipboard_search.textChanged.connect(self._refresh_clipboard)
        layout.addWidget(self.clipboard_search)

        self.clipboard_list = QListWidget()
        layout.addWidget(self.clipboard_list, 1)
        self.clipboard_empty = QLabel("O histórico está vazio.\nCopia texto, imagens ou ficheiros.")
        self.clipboard_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clipboard_empty.setStyleSheet(
            f"background: {self._palette.surface_alt}; color: {self._palette.muted}; border-radius: 10px; padding: 18px; font-size: 11px;"
        )
        layout.addWidget(self.clipboard_empty, 1)

        toggles = QHBoxLayout()
        toggles.setSpacing(12)
        self.capture_images = QCheckBox("Imagens")
        self.capture_images.setChecked(bool(self.settings.get("windows_clipboard_capture_images", True)))
        self.capture_images.toggled.connect(lambda value: self.settings.set("windows_clipboard_capture_images", value))
        self.capture_files = QCheckBox("Ficheiros")
        self.capture_files.setChecked(bool(self.settings.get("windows_clipboard_capture_files", True)))
        self.capture_files.toggled.connect(lambda value: self.settings.set("windows_clipboard_capture_files", value))
        toggles.addWidget(self.capture_images)
        toggles.addWidget(self.capture_files)
        toggles.addStretch(1)
        layout.addLayout(toggles)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        actions.addStretch(1)
        self._pill_button("Copiar", "copy-symbolic.svg", self._copy_clipboard, actions)
        self._pill_button("Limpar tudo", "list-x-symbolic.svg", self._clear_clipboard, actions, danger=True)
        layout.addLayout(actions)
        self._clipboard = QApplication.clipboard()
        self._refresh_clipboard()
        return page

    def _on_clipboard_changed(self):
        if self._clipboard is None or not self.settings.get("windows_clipboard_monitoring", True):
            return
        mime = self._clipboard.mimeData()
        if mime.hasImage() and self.settings.get("windows_clipboard_capture_images", True):
            from kairos_bar.core.xdg_paths import app_data_dir
            directory = app_data_dir() / "clipboard-images"
            directory.mkdir(parents=True, exist_ok=True)
            filename = f"clipboard-{time.time_ns()}.png"
            path = directory / filename
            image = self._clipboard.image()
            if not image.isNull() and image.save(str(path), "PNG"):
                self._record_clipboard_entry({"kind": "image", "image_path": str(path)})
            return
        if mime.hasUrls() and self.settings.get("windows_clipboard_capture_files", True):
            paths = [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]
            if paths:
                self._record_clipboard_entry({"kind": "files", "paths": paths[:100]})
                return
        self.capture_clipboard_text(self._clipboard.text())

    def _record_clipboard_entry(self, entry):
        entries = list(self.settings.get("windows_clipboard_history", []))
        if entries and entries[0] == entry:
            return
        entry["created_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        entries.insert(0, entry)
        self.settings.set("windows_clipboard_history", entries[:100])
        self._refresh_clipboard()

    def _refresh_clipboard(self):
        entries = self.settings.get("windows_clipboard_history", [])
        query = self.clipboard_search.text().strip().casefold() if hasattr(self, "clipboard_search") else ""
        self.clipboard_list.clear()
        for idx, entry in enumerate(entries):
            kind = entry.get("kind", "text")
            if kind == "image":
                label = "Imagem · " + Path(str(entry.get("image_path", ""))).name
            elif kind == "files":
                label = "Ficheiros · " + ", ".join(Path(x).name for x in entry.get("paths", [])[:3])
            else:
                label = str(entry.get("text", "")).replace("\n", " ").strip()[:240]
            if query and query not in label.casefold():
                continue
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, idx)
            self.clipboard_list.addItem(item)
        has_items = self.clipboard_list.count() > 0
        self.clipboard_list.setVisible(has_items)
        if hasattr(self, "clipboard_empty"):
            self.clipboard_empty.setVisible(not has_items)

    def _copy_clipboard(self):
        current = self.clipboard_list.currentItem()
        index = current.data(Qt.ItemDataRole.UserRole) if current is not None else self.clipboard_list.currentRow()
        entries = self.settings.get("windows_clipboard_history", [])
        if not (isinstance(index, int) and 0 <= index < len(entries) and self._clipboard):
            return
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QImage
        entry = entries[index]
        if entry.get("kind") == "image":
            image = QImage(entry.get("image_path", ""))
            if not image.isNull():
                self._clipboard.setImage(image)
        elif entry.get("kind") == "files":
            self._clipboard.setUrls([QUrl.fromLocalFile(path) for path in entry.get("paths", [])])
        else:
            self._clipboard.setText(entry.get("text", ""))

    def _clear_clipboard(self):
        from kairos_bar.core.xdg_paths import app_data_dir
        directory = (app_data_dir() / "clipboard-images").resolve()
        for entry in self.settings.get("windows_clipboard_history", []):
            if not isinstance(entry, dict) or entry.get("kind") != "image":
                continue
            try:
                path = Path(entry.get("image_path", "")).resolve()
                if path.is_relative_to(directory):
                    path.unlink(missing_ok=True)
            except (OSError, ValueError):
                continue
        self.settings.set("windows_clipboard_history", [])
        self._refresh_clipboard()

    def capture_clipboard_text(self, text):
        if not text or not self.settings.get("windows_clipboard_monitoring", True):
            return
        entries = list(self.settings.get("windows_clipboard_history", []))
        if entries and entries[0].get("text") == text:
            return
        self._record_clipboard_entry({"kind": "text", "text": text[:10000]})

    def _build_media(self):
        page, layout = self._page("Media Player")
        layout.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(10)
        self._media_cover = QLabel()
        self._media_cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(self._media_cover)

        info = QVBoxLayout()
        info.setSpacing(1)
        self.media_status = QLabel("Controlo multimédia")
        self.media_artist = QLabel("Windows Media")
        info.addStretch(1)
        info.addWidget(self.media_status)
        info.addWidget(self.media_artist)
        info.addStretch(1)
        top.addLayout(info, 1)

        output_badge = QLabel()
        output_badge.setFixedSize(24, 24)
        output_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        output_badge.setPixmap(symbolic_icon("volume-2-symbolic.svg", size=16, idle_color=self._palette.muted, hover_color=self._palette.muted).pixmap(14, 14))
        top.addWidget(output_badge, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top)

        progress_wrap = QVBoxLayout()
        progress_wrap.setSpacing(3)
        track = QFrame()
        track.setFixedHeight(3)
        track.setStyleSheet(f"QFrame {{ background: {self._palette.surface_alt}; border: 0; border-radius: 1px; }}")
        track_layout = QHBoxLayout(track)
        track_layout.setContentsMargins(0, 0, 0, 0)
        fill = QFrame(track)
        fill.setFixedHeight(3)
        fill.setStyleSheet(f"QFrame {{ background: {self._palette.accent}; border: 0; border-radius: 1px; }}")
        track_layout.addWidget(fill, 2)
        track_layout.addStretch(3)
        times = QHBoxLayout()
        elapsed = QLabel("00:00")
        elapsed.setStyleSheet(f"color: {self._palette.muted}; font-size: 9px;")
        duration = QLabel("--:--")
        duration.setStyleSheet(f"color: {self._palette.muted}; font-size: 9px;")
        times.addWidget(elapsed)
        times.addStretch(1)
        times.addWidget(duration)
        progress_wrap.addWidget(track)
        progress_wrap.addLayout(times)
        layout.addLayout(progress_wrap)

        self._media_controls_row = QHBoxLayout()
        self._media_controls_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._media_shuffle_btn = self._icon_button("shuffle-symbolic.svg", "Aleatório", lambda: None, self._media_controls_row, size=26, icon_size=13)
        self._media_shuffle_btn.setStyleSheet("QPushButton { background: transparent; border: 0; }")
        self._media_prev_btn = self._icon_button("skip-back-symbolic.svg", "Anterior", lambda: self._media_key(0xB1), self._media_controls_row, size=32, icon_size=14)
        self._media_play_btn = self._icon_button("play-symbolic.svg", "Reproduzir / Pausar", lambda: self._media_key(0xB3), self._media_controls_row, size=38, icon_size=16, primary=True)
        self._media_next_btn = self._icon_button("skip-forward-symbolic.svg", "Seguinte", lambda: self._media_key(0xB0), self._media_controls_row, size=32, icon_size=14)
        self._media_repeat_btn = self._icon_button("repeat-symbolic.svg", "Repetir", lambda: None, self._media_controls_row, size=26, icon_size=13)
        self._media_repeat_btn.setStyleSheet("QPushButton { background: transparent; border: 0; }")
        layout.addLayout(self._media_controls_row)
        self.apply_media_preferences()
        return page

    def apply_media_preferences(self) -> None:
        if not hasattr(self, "_media_cover"):
            return
        cover_size = max(32, min(56, int(self.settings.get("media_cover_size", 42) or 42)))
        title_size = max(10, min(18, int(self.settings.get("media_title_size", 12) or 12)))
        artist_size = max(9, min(15, int(self.settings.get("media_artist_size", 10) or 10)))
        ctrl_size = max(12, min(28, int(self.settings.get("media_control_size", 14) or 14)))
        ctrl_spacing = max(2, min(14, int(self.settings.get("media_control_spacing", 6) or 6)))
        self._media_cover.setFixedSize(cover_size, cover_size)
        self._media_cover.setStyleSheet(f"background: {self._palette.surface_alt}; border: 1px solid {self._palette.divider}; border-radius: 10px;")
        self._media_cover.setPixmap(symbolic_icon("music-symbolic.svg", size=cover_size, idle_color=self._palette.accent, hover_color=self._palette.accent).pixmap(max(16, cover_size // 2), max(16, cover_size // 2)))
        self.media_status.setStyleSheet(f"font-size: {title_size}px; font-weight: 650;")
        self.media_artist.setStyleSheet(f"color: {self._palette.muted}; font-size: {artist_size}px;")
        self._media_controls_row.setSpacing(ctrl_spacing)
        btn_side = max(26, ctrl_size + 16)
        for btn in (self._media_prev_btn, self._media_next_btn):
            btn.setFixedSize(btn_side, btn_side)
            btn.setIconSize(QSize(ctrl_size, ctrl_size))
            btn.setStyleSheet(
                f"QPushButton {{ background: {self._palette.surface}; color: {self._palette.text}; border: 0; border-radius: {btn_side // 2}px; padding: 0; }}"
                f"QPushButton:hover:!disabled {{ background: {self._palette.selected}; }}"
            )
        play_side = btn_side + 6
        self._media_play_btn.setFixedSize(play_side, play_side)
        self._media_play_btn.setIconSize(QSize(ctrl_size + 2, ctrl_size + 2))
        self._media_play_btn.setStyleSheet(
            f"QPushButton {{ background: {self._palette.accent}; color: {self._palette.accent_text}; border: 0; border-radius: {play_side // 2}px; padding: 0; }}"
            f"QPushButton:hover:!disabled {{ background: {self._palette.accent}; }}"
        )

    @staticmethod
    def _media_key(vk):
        if hasattr(ctypes, "windll"):
            user32 = ctypes.windll.user32
            user32.keybd_event(vk, 0, 0, 0)
            user32.keybd_event(vk, 0, 2, 0)

    def _build_color_picker(self):
        page, layout = self._page("Color Picker")
        initial_hex = str(self.settings.get("selected_color", "#FFFFFF")).upper()
        initial_color = QColor(initial_hex)
        if not initial_color.isValid():
            initial_color = QColor("#FFFFFF")
            initial_hex = "#FFFFFF"

        self._color_spectrum = ColorSpectrumWidget(initial_color, self._palette.divider)
        self._color_spectrum.colorChanged.connect(lambda c: self._set_selected_color(c, record_history=False))
        layout.addWidget(self._color_spectrum)

        preview_row = QHBoxLayout()
        preview_row.setSpacing(8)
        self.color_value = QLabel(initial_hex)
        self.color_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.color_value.setFixedHeight(32)
        preview_row.addWidget(self.color_value, 1)
        self._icon_button("kairos-pipette-symbolic.svg", "Capturar cor do ecrã", self._pick_screen_color, preview_row, size=32, icon_size=15, primary=True)
        self._color_fav_btn = self._icon_button("pin-symbolic.svg", "Favoritar / remover", self._toggle_color_favorite, preview_row, size=32, icon_size=15)
        layout.addLayout(preview_row)

        formats_card, formats_layout = self._card(margins=(8, 6, 8, 6), spacing=4)
        self._color_format_labels: dict[str, QLabel] = {}
        self._color_format_values: dict[str, str] = {}
        for fmt in ("HEX", "RGB", "HSL", "HSV"):
            row = QHBoxLayout()
            row.setSpacing(6)
            lbl = QLabel(f"{fmt}: —")
            lbl.setStyleSheet("font-size: 11px;")
            copy_btn = QPushButton("Copiar")
            copy_btn.setProperty("variant", "pill")
            copy_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            copy_btn.clicked.connect(lambda _c=False, k=fmt: QApplication.clipboard().setText(self._color_format_values.get(k, "")))
            row.addWidget(lbl, 1)
            row.addWidget(copy_btn)
            formats_layout.addLayout(row)
            self._color_format_labels[fmt] = lbl
        layout.addWidget(formats_card)

        hist_title = QLabel("Cores recentes e favoritas")
        hist_title.setStyleSheet(f"color: {self._palette.muted}; font-size: 11px; font-weight: 600;")
        layout.addWidget(hist_title)

        self.color_history = QListWidget()
        self.color_history.setMaximumHeight(92)
        self.color_history.itemClicked.connect(self._select_historical_color)
        layout.addWidget(self.color_history, 1)
        self.color_empty = QLabel("Ainda não há cores no histórico")
        self.color_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.color_empty.setStyleSheet(
            f"background: {self._palette.surface_alt}; color: {self._palette.muted}; border-radius: 10px; padding: 10px; font-size: 11px;"
        )
        layout.addWidget(self.color_empty, 1)

        self._selected_color = initial_hex
        self._set_selected_color(initial_color, record_history=False)
        self._refresh_colors()
        return page

    def set_color_from_hex(self, hex_color: str) -> None:
        color = QColor(hex_color)
        if color.isValid():
            self._color_spectrum.set_color(color)
            self._set_selected_color(color, record_history=False)

    def _pick_screen_color(self):
        picker = ScreenPixelPicker(self, self._on_screen_color_picked)
        picker.exec()

    def _on_screen_color_picked(self, color: QColor) -> None:
        self._color_spectrum.set_color(color)
        self._set_selected_color(color, record_history=True)

    def _set_selected_color(self, color, *, record_history: bool = True):
        self._selected_color = color.name().upper()
        self.color_value.setText(self._selected_color)
        foreground = "#111111" if color.lightness() > 128 else "#FFFFFF"
        self.color_value.setStyleSheet(
            f"font-size: 14px; font-weight: 700; padding: 4px 10px; "
            f"background: {self._selected_color}; color: {foreground}; "
            f"border: 1px solid {self._palette.divider}; border-radius: 8px;"
        )
        r, g, b = color.red(), color.green(), color.blue()
        h_hls, l_hls, s_hls = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
        h_hsv, s_hsv, v_hsv = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        self._color_format_values = {
            "HEX": self._selected_color,
            "RGB": f"rgb({r}, {g}, {b})",
            "HSL": f"hsl({round(h_hls * 360)}, {round(s_hls * 100)}%, {round(l_hls * 100)}%)",
            "HSV": f"hsv({round(h_hsv * 360)}, {round(s_hsv * 100)}%, {round(v_hsv * 100)}%)",
        }
        for fmt, lbl in self._color_format_labels.items():
            lbl.setText(f"{fmt}: {self._color_format_values[fmt]}")
        self.settings.set("selected_color", self._selected_color)
        if callable(self.on_color_selected):
            self.on_color_selected(self._selected_color)
        if record_history:
            history = list(self.settings.get("color_history", []))
            history = [value for value in history if str(value).upper() != self._selected_color]
            history.insert(0, self._selected_color)
            self.settings.set("color_history", history[:40])
            self._refresh_colors()

    def _select_historical_color(self, item):
        color = QColor(str(item.data(Qt.ItemDataRole.UserRole) or item.text().replace("★ ", "")))
        if color.isValid():
            self._color_spectrum.set_color(color)
            self._set_selected_color(color, record_history=False)

    def _refresh_colors(self):
        if not hasattr(self, "color_history"):
            return
        self.color_history.clear()
        favorites = list(self.settings.get("favorite_colors", []))
        self.color_favorites = set(favorites)
        history = [str(v).upper() for v in self.settings.get("color_history", [])]
        shown = list(dict.fromkeys([*(v.upper() for v in favorites), *history]))[:16]
        for value in shown:
            item = QListWidgetItem(("★ " if value in self.color_favorites else "") + value)
            item.setIcon(color_swatch_icon(value, self._palette.divider, size=16))
            item.setData(Qt.ItemDataRole.UserRole, value)
            self.color_history.addItem(item)
        has_colors = self.color_history.count() > 0
        self.color_history.setVisible(has_colors)
        if hasattr(self, "color_empty"):
            self.color_empty.setVisible(not has_colors)

    def _copy_color(self):
        QApplication.clipboard().setText(self._selected_color)

    def _toggle_color_favorite(self):
        favorites = list(self.settings.get("favorite_colors", []))
        if self._selected_color in favorites:
            favorites.remove(self._selected_color)
        else:
            favorites.append(self._selected_color)
        self.settings.set("favorite_colors", favorites[-100:])
        self._refresh_colors()

    def _build_tools(self):
        page, layout = self._page("Ferramentas")
        tabs_frame = QFrame()
        tabs_frame.setStyleSheet(
            f"QFrame {{ background: {self._palette.surface}; border: 1px solid {self._palette.divider}; border-radius: 9px; }}"
        )
        tabs_row = QHBoxLayout(tabs_frame)
        tabs_row.setContentsMargins(3, 3, 3, 3)
        tabs_row.setSpacing(3)
        stack = QStackedWidget()
        self._tools_stack = stack
        self._tools_tab_buttons = []
        pages = []
        for index, name in enumerate(("Calculadora", "Unidades", "Cor", "Relógio")):
            button = QPushButton(name)
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setStyleSheet(
                f"QPushButton {{ background: transparent; color: {self._palette.muted}; padding: 5px 6px; border: 0; border-radius: 6px; font-size: 11px; font-weight: 500; }}"
                f"QPushButton:hover:!checked {{ color: {self._palette.text}; background: {self._palette.surface_alt}; }}"
                f"QPushButton:checked {{ background: {self._palette.accent}; color: {self._palette.accent_text}; font-weight: 650; }}"
            )
            button.clicked.connect(lambda _checked=False, i=index: self._select_tools_page(i))
            tabs_row.addWidget(button, 1)
            self._tools_tab_buttons.append(button)
        layout.addWidget(tabs_frame)

        # Calculator: safe arithmetic only, matching the Linux input/result layout.
        calc = QWidget(); calc_layout = QVBoxLayout(calc); calc_layout.setContentsMargins(0, 2, 0, 0); calc_layout.setSpacing(8)
        calc_row = QHBoxLayout(); calc_row.setSpacing(6)
        self.tools_calc_input = QLineEdit(); self.tools_calc_input.setPlaceholderText("Ex.: (12 + 4) / 2")
        calc_button = QPushButton("Calcular"); calc_button.setProperty("variant", "primary"); calc_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        calc_result_card, calc_result = self._tools_result_card("Resultado aparece aqui")
        def calculate():
            try: calc_result.setText(str(self._safe_tools_calculate(self.tools_calc_input.text())))
            except Exception: calc_result.setText("Expressão inválida")
        calc_button.clicked.connect(calculate); self.tools_calc_input.returnPressed.connect(calculate)
        calc_row.addWidget(self.tools_calc_input, 1); calc_row.addWidget(calc_button)
        calc_layout.addLayout(calc_row); calc_layout.addWidget(calc_result_card, 1)
        pages.append(calc)

        # Units: one cycle button, one action button, one result — no duplicate selectors.
        unit = QWidget(); unit_layout = QVBoxLayout(unit); unit_layout.setContentsMargins(0, 2, 0, 0); unit_layout.setSpacing(8)
        unit_row = QHBoxLayout(); unit_row.setSpacing(6)
        self.tools_unit_input = QLineEdit(); self.tools_unit_input.setPlaceholderText("Valor")
        unit_pairs = ("km → mi", "mi → km", "°C → °F", "°F → °C", "kg → lb", "lb → kg")
        self._tools_unit_index = 0
        unit_type = QPushButton(unit_pairs[0]); unit_type.setFocusPolicy(Qt.FocusPolicy.NoFocus); unit_type.setToolTip("Clique para alternar conversão")
        unit_result_card, unit_result = self._tools_result_card("Resultado aparece aqui")
        def convert_units():
            try:
                n=float(self.tools_unit_input.text()); i=self._tools_unit_index
                values=(n*0.621371,n/0.621371,n*9/5+32,(n-32)*5/9,n*2.20462,n/2.20462)
                unit_result.setText(f"{values[i]:.6g}")
            except (ValueError, IndexError): unit_result.setText("Valor inválido")
        def cycle_unit():
            self._tools_unit_index=(self._tools_unit_index+1)%len(unit_pairs); unit_type.setText(unit_pairs[self._tools_unit_index])
            if self.tools_unit_input.text().strip(): convert_units()
        unit_type.clicked.connect(cycle_unit); unit_go=QPushButton("Converter"); unit_go.setProperty("variant", "primary"); unit_go.setFocusPolicy(Qt.FocusPolicy.NoFocus); unit_go.clicked.connect(convert_units); self.tools_unit_input.returnPressed.connect(convert_units)
        unit_row.addWidget(self.tools_unit_input,1); unit_row.addWidget(unit_type); unit_row.addWidget(unit_go)
        unit_layout.addLayout(unit_row); unit_layout.addWidget(unit_result_card, 1)
        pages.append(unit)

        # Color conversion: HEX input and one converter action.
        color = QWidget(); color_layout=QVBoxLayout(color); color_layout.setContentsMargins(0,2,0,0); color_layout.setSpacing(8)
        color_row=QHBoxLayout(); color_row.setSpacing(6)
        self.tools_color_input=QLineEdit(); self.tools_color_input.setPlaceholderText("#RRGGBB")
        color_result_card, color_result=self._tools_result_card("HEX · RGB · HSL · HSV")
        def convert_color():
            value=self.tools_color_input.text().strip().removeprefix("#")
            try:
                if len(value)!=6: raise ValueError
                r,g,b=(int(value[i:i+2],16) for i in (0,2,4)); h,l,s=colorsys.rgb_to_hls(r/255,g/255,b/255); hh,ss,v=colorsys.rgb_to_hsv(r/255,g/255,b/255)
                color_result.setText(f"#{value.upper()} · RGB({r}, {g}, {b})\nHSL({round(h*360)}°, {round(s*100)}%, {round(l*100)}%) · HSV({round(hh*360)}°, {round(ss*100)}%, {round(v*100)}%)")
            except ValueError: color_result.setText("HEX inválido")
        color_go=QPushButton("Converter"); color_go.setProperty("variant", "primary"); color_go.setFocusPolicy(Qt.FocusPolicy.NoFocus); color_go.clicked.connect(convert_color); self.tools_color_input.returnPressed.connect(convert_color)
        color_row.addWidget(self.tools_color_input,1); color_row.addWidget(color_go)
        color_layout.addLayout(color_row); color_layout.addWidget(color_result_card, 1)
        pages.append(color)

        # Clock: both live time and full Portuguese date, just like the Linux popover.
        clock=QWidget(); clock_layout=QVBoxLayout(clock); clock_layout.setContentsMargins(0,2,0,0); clock_layout.setSpacing(4)
        clock_card, clock_card_layout = self._card(margins=(12, 14, 12, 14), spacing=4)
        self.tools_clock_time=QLabel(); self.tools_clock_time.setAlignment(Qt.AlignmentFlag.AlignCenter); self.tools_clock_time.setStyleSheet("font-size: 26px; font-weight: 700;")
        self.tools_clock_date=QLabel(); self.tools_clock_date.setAlignment(Qt.AlignmentFlag.AlignCenter); self.tools_clock_date.setStyleSheet(f"color: {self._palette.muted}; font-size: 11px;")
        clock_card_layout.addStretch(1); clock_card_layout.addWidget(self.tools_clock_time); clock_card_layout.addWidget(self.tools_clock_date); clock_card_layout.addStretch(1)
        clock_layout.addWidget(clock_card, 1)
        self._tools_clock_timer=QTimer(self); self._tools_clock_timer.setInterval(1000); self._tools_clock_timer.timeout.connect(self._update_tools_clock); self._tools_clock_timer.start(); self._update_tools_clock()
        pages.append(clock)

        for widget in pages: stack.addWidget(widget)
        layout.addWidget(stack, 1)
        self._select_tools_page(0)
        return page

    def _tools_result_card(self, text):
        card, card_layout = self._card(margins=(10, 10, 10, 10), spacing=4)
        label = QLabel(text)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setWordWrap(True)
        label.setMinimumHeight(40)
        label.setStyleSheet(f"color: {self._palette.text}; font-size: 13px; font-weight: 600;")
        copy_btn = self._icon_button("copy-symbolic.svg", "Copiar resultado", lambda: QApplication.clipboard().setText(label.text()), size=26, icon_size=13)
        top = QHBoxLayout()
        top.addStretch(1)
        top.addWidget(copy_btn)
        card_layout.addLayout(top)
        card_layout.addWidget(label, 1)
        return card, label

    def _tools_result_label(self, text):
        label=QLabel(text); label.setAlignment(Qt.AlignmentFlag.AlignCenter); label.setWordWrap(True); label.setMinimumHeight(42)
        label.setStyleSheet(f"background: {self._palette.surface}; color: {self._palette.text}; border-radius: 8px; padding: 8px 10px; font-size: 12px;")
        return label

    @staticmethod
    def _safe_tools_calculate(expression):
        if len(expression)>160: raise ValueError("Expressão demasiado longa")
        allowed=(ast.Expression,ast.BinOp,ast.UnaryOp,ast.Constant,ast.Add,ast.Sub,ast.Mult,ast.Div,ast.FloorDiv,ast.Mod,ast.Pow,ast.USub,ast.UAdd,ast.Load)
        tree=ast.parse(expression,mode="eval")
        if any(not isinstance(node,allowed) for node in ast.walk(tree)): raise ValueError("Expressão não suportada")
        if any(isinstance(node,ast.Constant) and (not isinstance(node.value,(int,float)) or abs(node.value)>1e100) for node in ast.walk(tree)): raise ValueError("Valor inválido")
        result=eval(compile(tree,"<kairos-calculator>","eval"),{"__builtins__":{}},{})
        if not isinstance(result,(int,float)) or not math.isfinite(result): raise ValueError("Resultado inválido")
        return result

    def _select_tools_page(self,index):
        if not hasattr(self,"_tools_stack"): return
        self._tools_stack.setCurrentIndex(index)
        for i,button in enumerate(self._tools_tab_buttons): button.setChecked(i==index)

    def _update_tools_clock(self):
        now=datetime.now().astimezone()
        if hasattr(self,"tools_clock_time"):
            weekdays = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")
            months = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")
            self.tools_clock_time.setText(now.strftime("%H:%M:%S"))
            self.tools_clock_date.setText(f"{weekdays[now.weekday()]}, {now.day} de {months[now.month - 1]} de {now.year}")

    def _build_flow(self):
        page, layout = self._page("Kairos Flow")
        palette = self._palette
        intro_row = QHBoxLayout()
        intro_row.setSpacing(8)
        description = QLabel("Seleciona um perfil ou edita os módulos visíveis.")
        description.setWordWrap(True)
        description.setStyleSheet(f"color: {palette.muted}; font-size: 11px;")
        intro_row.addWidget(description, 1)
        self.flow_new_button = self._icon_button("plus-symbolic.svg", "Novo perfil", self._new_flow_profile, intro_row, size=28, icon_size=14)
        layout.addLayout(intro_row)

        self._flow_profiles = get_profiles(self.settings)
        self._flow_row_container = QWidget()
        self._flow_rows_layout = QVBoxLayout(self._flow_row_container)
        self._flow_rows_layout.setContentsMargins(0, 0, 0, 0)
        self._flow_rows_layout.setSpacing(5)
        layout.addWidget(self._flow_row_container)

        self._flow_edit_index = None
        self._flow_edit_box = QFrame()
        self._flow_edit_box.setStyleSheet(
            f"QFrame {{ background: {palette.surface}; border: 1px solid {palette.divider}; border-radius: 10px; }}"
            "QFrame QLabel, QFrame QCheckBox { background: transparent; border: 0; }"
        )
        edit_layout = QVBoxLayout(self._flow_edit_box)
        edit_layout.setContentsMargins(10, 9, 10, 9)
        edit_layout.setSpacing(7)
        self._flow_edit_heading = QLabel("Novo perfil")
        self._flow_edit_heading.setStyleSheet(f"font-weight: 700; color: {palette.accent};")
        edit_layout.addWidget(self._flow_edit_heading)
        self._flow_name = QLineEdit()
        self._flow_name.setPlaceholderText("Nome do perfil")
        edit_layout.addWidget(self._flow_name)
        self._flow_checks = {}
        modules_grid = QGridLayout()
        modules_grid.setContentsMargins(0, 0, 0, 0)
        modules_grid.setHorizontalSpacing(8)
        modules_grid.setVerticalSpacing(4)
        module_labels = {"launcher": "Pesquisa rápida", "clipboard": "Clipboard", "media": "Música", "color_picker": "Seletor de cor", "timer": "Timer", "reminders": "Lembretes", "tools": "Ferramentas", "kairos_flow": "Kairos Flow", "holy_touch": "Holy Touch", "bible": "Bíblia"}
        for index, (module, label) in enumerate(module_labels.items()):
            check = QCheckBox(label)
            if module == "kairos_flow":
                check.setChecked(True)
                check.setEnabled(False)
                check.setToolTip("Sempre visível para gerir perfis")
            self._flow_checks[module] = check
            modules_grid.addWidget(check, index // 2, index % 2)
        edit_layout.addLayout(modules_grid)
        edit_actions = QHBoxLayout()
        edit_actions.setSpacing(6)
        edit_actions.addStretch(1)
        self._flow_cancel_button = self._pill_button("Cancelar", None, self._cancel_flow_edit, edit_actions)
        self._flow_cancel_button.setProperty("variant", "ghost")
        self._flow_save_button = self._pill_button("Guardar", None, self._save_flow_profile, edit_actions, primary=True)
        edit_layout.addLayout(edit_actions)
        self._flow_edit_box.hide()
        layout.addWidget(self._flow_edit_box)

        self.flow_status = QLabel("")
        self.flow_status.setWordWrap(True)
        self.flow_status.setStyleSheet(f"color: {palette.muted}; font-size: 10px;")
        layout.addWidget(self.flow_status)

        layout.addStretch(1)
        suggestions_card, suggestions_card_layout = self._card(margins=(10, 7, 10, 7), spacing=0)
        suggestions_row = QHBoxLayout()
        suggestions_label = QLabel("Sugestões contextuais")
        suggestions_label.setStyleSheet(f"color: {palette.muted}; font-size: 11px;")
        suggestions_row.addWidget(suggestions_label, 1)
        self.flow_suggestions = QCheckBox()
        self.flow_suggestions.setChecked(bool(self.settings.get("flow_context_suggestions", False)))
        self.flow_suggestions.setEnabled(False)
        self.flow_suggestions.setToolTip("A deteção contextual de aplicações ainda não está disponível no Windows.")
        suggestions_row.addWidget(self.flow_suggestions)
        suggestions_card_layout.addLayout(suggestions_row)
        layout.addWidget(suggestions_card)
        self._refresh_flow_profile_rows()
        return page

    def _refresh_flow_profile_rows(self):
        while self._flow_rows_layout.count():
            item = self._flow_rows_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        active_name = str(self.settings.get("active_flow_profile", ""))
        for index, profile in enumerate(self._flow_profiles):
            active = profile["name"] == active_name
            row = QFrame()
            row.setObjectName("flowProfileRow")
            background = self._palette.selected if active else self._palette.surface
            border = self._palette.accent if active else self._palette.divider
            row.setStyleSheet(f"QFrame#flowProfileRow {{ background: {background}; border: 1px solid {border}; border-radius: 9px; }} QLabel {{ background: transparent; border: 0; }}")
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(10, 5, 6, 5)
            row_layout.setSpacing(5)
            name = QLabel(profile["name"])
            name.setStyleSheet(f"font-weight: {'700' if active else '500'}; color: {self._palette.accent if active else self._palette.text};")
            row_layout.addWidget(name, 1)
            count = QLabel(str(len(profile.get("modules", []))))
            count.setAlignment(Qt.AlignmentFlag.AlignCenter)
            count.setFixedSize(22, 22)
            count.setStyleSheet(f"background: {self._palette.surface_alt}; color: {self._palette.text}; border-radius: 7px; font-size: 10px; font-weight: 650;")
            row_layout.addWidget(count)
            activate = QPushButton("●" if active else "○")
            activate.setFixedSize(24, 24)
            activate.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            activate.setToolTip("Desativar perfil" if active else "Ativar perfil")
            activate.setStyleSheet(f"QPushButton {{ color: {self._palette.accent if active else self._palette.muted}; background: {self._palette.surface_alt if active else 'transparent'}; border: 0; border-radius: 12px; font-size: 13px; padding: 0; }} QPushButton:hover {{ color: {self._palette.accent}; background: {self._palette.surface_alt}; border-radius: 12px; }}")
            activate.clicked.connect(lambda _checked=False, idx=index: self._toggle_flow_profile(idx))
            row_layout.addWidget(activate)
            edit = QPushButton()
            edit.setIcon(symbolic_icon("pencil-symbolic.svg", idle_color=self._palette.text, hover_color=self._palette.accent))
            edit.setIconSize(QSize(13, 13))
            edit.setFixedSize(24, 24)
            edit.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            edit.setStyleSheet("QPushButton { background: transparent; border: 0; border-radius: 12px; padding: 0; }")
            edit.setToolTip("Editar perfil")
            edit.clicked.connect(lambda _checked=False, idx=index: self._edit_flow_profile(idx))
            row_layout.addWidget(edit)
            delete = QPushButton()
            delete.setIcon(symbolic_icon("trash-2-symbolic.svg", idle_color=self._palette.text, hover_color=self._palette.danger_fg))
            delete.setIconSize(QSize(13, 13))
            delete.setFixedSize(24, 24)
            delete.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            delete.setStyleSheet("QPushButton { background: transparent; border: 0; border-radius: 12px; padding: 0; }")
            delete.setToolTip("Eliminar perfil")
            delete.clicked.connect(lambda _checked=False, idx=index: self._delete_flow_profile(idx))
            row_layout.addWidget(delete)
            self._flow_rows_layout.addWidget(row)

    def _new_flow_profile(self):
        self._flow_edit_index = -1
        self._flow_edit_heading.setText("Novo perfil")
        self._flow_name.clear()
        for module, check in self._flow_checks.items():
            check.setChecked(module == "kairos_flow")
        self._flow_edit_box.show()
        self._flow_name.setFocus(Qt.FocusReason.OtherFocusReason)
        self.resize(max(self.width(), 366), 585)

    def _edit_flow_profile(self, index):
        if not 0 <= index < len(self._flow_profiles):
            return
        profile = self._flow_profiles[index]
        self._flow_edit_index = index
        self._flow_edit_heading.setText(f"Editar · {profile['name']}")
        self._flow_name.setText(profile["name"])
        modules = set(profile.get("modules", []))
        for module, check in self._flow_checks.items():
            check.setChecked(module in modules or module == "kairos_flow")
        self._flow_edit_box.show()
        self._flow_name.setFocus(Qt.FocusReason.OtherFocusReason)
        self.resize(max(self.width(), 366), 585)

    def _cancel_flow_edit(self):
        self._flow_edit_index = None
        self._flow_edit_box.hide()
        self.flow_status.clear()
        self.resize(max(self.width(), 366), 340)

    def _save_flow_profile(self):
        name = self._flow_name.text().strip()
        if not name:
            self.flow_status.setText("Indica um nome para o perfil.")
            self._flow_name.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        index = self._flow_edit_index
        duplicate = next((i for i, item in enumerate(self._flow_profiles) if item["name"].casefold() == name.casefold() and i != index), None)
        if duplicate is not None:
            self.flow_status.setText("Já existe um perfil com esse nome.")
            return
        modules = [module for module, check in self._flow_checks.items() if check.isChecked()]
        if "kairos_flow" not in modules:
            modules.append("kairos_flow")
        updated = {"name": name, "modules": modules}
        old_name = ""
        if index == -1:
            self._flow_profiles.append(updated)
        elif index is not None and 0 <= index < len(self._flow_profiles):
            old_name = self._flow_profiles[index]["name"]
            self._flow_profiles[index] = updated
        else:
            return
        self.settings.set("flow_profiles", self._flow_profiles)
        if old_name and self.settings.get("active_flow_profile", "") == old_name:
            self.settings.set("active_flow_profile", name)
            self.settings.set("visible_modules", modules)
            self._notify_active_profile(name, modules)
        self._cancel_flow_edit()
        self.flow_status.setText(f"Perfil {name} guardado.")
        self._refresh_flow_profile_rows()

    def _toggle_flow_profile(self, index):
        if not 0 <= index < len(self._flow_profiles):
            return
        profile = self._flow_profiles[index]
        active_name = str(self.settings.get("active_flow_profile", ""))
        if active_name == profile["name"]:
            restore = self.settings.get("pre_flow_visible_modules", [])
            if not isinstance(restore, list) or not restore:
                restore = DEFAULTS["visible_modules"]
            modules = list(restore)
            self.settings.set("active_flow_profile", "")
            self.settings.set("visible_modules", modules)
            self.settings.set("pre_flow_visible_modules", [])
            self._notify_active_profile("", modules)
            self.flow_status.setText(f"Perfil {profile['name']} desativado.")
        else:
            if not active_name:
                current = self.settings.get("visible_modules", DEFAULTS["visible_modules"])
                self.settings.set("pre_flow_visible_modules", list(current) if isinstance(current, list) else list(DEFAULTS["visible_modules"]))
            modules = list(profile["modules"])
            self.settings.set("active_flow_profile", profile["name"])
            self.settings.set("visible_modules", modules)
            self._notify_active_profile(profile["name"], modules)
            self.flow_status.setText(f"Perfil {profile['name']} ativado.")
        self._refresh_flow_profile_rows()

    def _delete_flow_profile(self, index):
        if not 0 <= index < len(self._flow_profiles):
            return
        removed = self._flow_profiles.pop(index)
        if self.settings.get("active_flow_profile", "") == removed["name"]:
            restore = self.settings.get("pre_flow_visible_modules", [])
            if not isinstance(restore, list) or not restore:
                restore = DEFAULTS["visible_modules"]
            modules = list(restore)
            self.settings.set("active_flow_profile", "")
            self.settings.set("visible_modules", modules)
            self.settings.set("pre_flow_visible_modules", [])
            self._notify_active_profile("", modules)
        if not self._flow_profiles:
            self._flow_profiles = normalize_profiles([])
        self.settings.set("flow_profiles", self._flow_profiles)
        self.flow_status.setText(f"Perfil {removed['name']} eliminado.")
        self._refresh_flow_profile_rows()

    def _notify_active_profile(self, name, modules):
        self._apply_saved_flow_visibility()
        if callable(self.on_profile_selected):
            self.on_profile_selected(list(modules))
        if name:
            self._notify("Kairos Flow", f"Perfil {name} aplicado.")

    def _apply_saved_flow_visibility(self):
        selected = set(self.settings.get("visible_modules", DEFAULTS["visible_modules"]))
        mapping = {"Bíblia": "bible", "Holy Touch": "holy_touch", "Notas": "notes", "Lembretes": "reminders", "Timer": "timer", "Clipboard": "clipboard", "Media": "media", "Cores": "color_picker", "Ferramentas": "tools", "Kairos Flow": "kairos_flow", "Preferências": "preferences"}
        for index in range(self.tabs.count()):
            module = mapping.get(self.tabs.tabText(index))
            self.tabs.setTabVisible(index, module in selected or module == "preferences")

    def _build_settings(self):
        page, layout = self._page("Preferências dos módulos")
        card, card_layout = self._card(margins=(10, 10, 10, 10), spacing=8)
        self.clipboard_monitor = QCheckBox("Monitorizar texto copiado")
        self.clipboard_monitor.setChecked(bool(self.settings.get("windows_clipboard_monitoring", True)))
        self.clipboard_monitor.toggled.connect(lambda value: self.settings.set("windows_clipboard_monitoring", value))
        card_layout.addWidget(self.clipboard_monitor)
        layout.addWidget(card)
        self._pill_button("Abrir pasta de dados", "file-symbolic.svg", self._open_data_directory, layout)
        layout.addStretch(1)
        return page

    def _open_data_directory(self):
        from kairos_bar.core.xdg_paths import app_data_dir
        path = app_data_dir()
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def showEvent(self, event):
        super().showEvent(event)
        try:
            from kairos_bar.core.backdrop import BackdropMode, BackdropPreferences
            from kairos_bar.platform.windows.backdrop import apply_system_backdrop
            parent = self.parentWidget()
            mode = str(parent.settings.value("appearance/theme", "dark")) if hasattr(parent, "settings") else "dark"
            palette = palette_for(mode)
            enabled = bool(parent.settings.value("backdrop/enabled", False, type=bool)) if hasattr(parent, "settings") else False
            preference = BackdropPreferences(
                requested_mode=BackdropMode.ACRYLIC if enabled else BackdropMode.OPAQUE,
                tint_color=palette.popover, tint_opacity_percent=100,
            )
            apply_system_backdrop(int(self.winId()), preference)
        except (AttributeError, OSError, TypeError, ValueError):
            pass

    def _shutdown_services(self):
        if hasattr(self, "_tools_clock_timer"):
            self._tools_clock_timer.stop()
        self.notes.save()


class VerseCollectionDialog(QDialog):
    """Browse local Holy Touch verse history or favorites."""

    def __init__(self, title: str, verses: list[dict], parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("Holy Touch · " + title)
        self.setMinimumSize(520, 420)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        palette = palette_for(resolve_theme_mode(parent))
        self.setStyleSheet(
            "QDialog { background: transparent; border: 0; }"
            f"QFrame#verseCollectionSurface {{ background: {palette.popover}; border: 1px solid {palette.border}; border-radius: 14px; }}"
        )
        self._verses = [item for item in verses if isinstance(item, dict)]

        heading = QLabel(f"HOLY TOUCH · {title.upper()}")
        heading.setStyleSheet(f"color: {palette.accent}; font-size: 12px; font-weight: 800; letter-spacing: 1px;")
        close_icon = QPushButton()
        close_icon.setIcon(symbolic_icon("x-symbolic.svg", idle_color=palette.text, hover_color=palette.accent))
        close_icon.setIconSize(QSize(15, 15))
        close_icon.setFixedSize(26, 26)
        close_icon.setProperty("variant", "ghost")
        close_icon.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close_icon.setToolTip("Fechar")
        close_icon.clicked.connect(self.accept)
        header = QHBoxLayout()
        header.addWidget(heading, 1)
        header.addWidget(close_icon)

        self.list = QListWidget()
        self.details = QTextEdit()
        self.details.setReadOnly(True)
        for verse in reversed(self._verses):
            item = QListWidgetItem(str(verse.get("reference", "Passagem")))
            item.setData(Qt.ItemDataRole.UserRole, verse)
            self.list.addItem(item)
        self.list.currentItemChanged.connect(self._show_selected)
        close = QPushButton("Fechar")
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.clicked.connect(self.accept)

        surface = QFrame(self)
        surface.setObjectName("verseCollectionSurface")
        layout = QVBoxLayout(surface)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        layout.addLayout(header)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.details, 2)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(surface)
        if self.list.count():
            self.list.setCurrentRow(self.list.count() - 1)
        else:
            self.details.setPlainText("Ainda não existem passagens guardadas.")

    def _show_selected(self, current, _previous):
        if current is None:
            self.details.clear()
            return
        verse = current.data(Qt.ItemDataRole.UserRole) or {}
        self.details.setPlainText(
            f"{verse.get('reference', '')} · {verse.get('translation_name', verse.get('translation', ''))}\n\n"
            f"{verse.get('text', '')}\n\nFonte: {verse.get('source', '')}"
        )

    def showEvent(self, event):
        super().showEvent(event)
        try:
            from kairos_bar.core.backdrop import BackdropMode, BackdropPreferences
            from kairos_bar.platform.windows.backdrop import apply_system_backdrop
            parent = self.parentWidget()
            while parent is not None and not hasattr(parent, "_effective_acrylic"):
                parent = parent.parentWidget()
            mode = str(parent.settings.value("appearance/theme", "dark")) if parent is not None else "dark"
            palette = palette_for(mode)
            enabled = parent.settings.value("backdrop/enabled", False, type=bool) if parent is not None else False
            preference = BackdropPreferences(
                requested_mode=BackdropMode.ACRYLIC if enabled else BackdropMode.OPAQUE,
                tint_color=palette.popover, tint_opacity_percent=100,
            )
            apply_system_backdrop(int(self.winId()), preference)
        except (AttributeError, OSError, TypeError, ValueError):
            pass


class ScreenPixelPicker(QDialog):
    """Fullscreen transparent eyedropper; hides itself before sampling a pixel."""

    def __init__(self, parent: QWidget, on_selected) -> None:
        super().__init__(parent, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self._on_selected = on_selected
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setWindowTitle("Color Picker")
        self.setStyleSheet(
            "QDialog { background: rgba(0,0,0,105); }"
            "QLabel { color: white; background: rgba(15,15,15,210); padding: 14px; font-size: 16px; }"
        )
        label = QLabel("Clica em qualquer ponto para capturar a cor · Esc para cancelar", self)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout = QVBoxLayout(self)
        layout.addStretch(1)
        layout.addWidget(label, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        if screen is not None:
            self.setGeometry(screen.geometry())

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mouseReleaseEvent(event)
        point = event.globalPosition().toPoint()
        self.hide()
        QTimer.singleShot(90, lambda p=point: self._capture_pixel(p))

    def _capture_pixel(self, point) -> None:
        screen = QApplication.screenAt(point)
        if screen is None:
            self.reject()
            return
        geometry = screen.geometry()
        scale = max(1.0, float(screen.devicePixelRatio()))
        x = round((point.x() - geometry.x()) * scale)
        y = round((point.y() - geometry.y()) * scale)
        pixmap = screen.grabWindow(0, x, y, 1, 1)
        if pixmap.isNull():
            self.reject()
            return
        color = pixmap.toImage().pixelColor(0, 0)
        self._on_selected(color)
        self.accept()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)
