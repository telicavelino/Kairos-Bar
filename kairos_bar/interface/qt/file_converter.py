"""Qt file-conversion dialog backed by Kai's existing conversion engines."""

from __future__ import annotations

from pathlib import Path
from threading import Event

from PySide6.QtCore import QStandardPaths, QObject, QThread, Signal, Slot, Qt, QTimer, QSize
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from kairos_bar.interface.bar.kai_converters import (
    DocumentConverter,
    ImageConverter,
    VideoConverter,
)
from kairos_bar.interface.bar.kai_files import KaiFileType, identify_file
from kairos_bar.interface.qt.icon_utils import install_press_feedback, symbolic_icon
from kairos_bar.interface.qt.theme import palette_for, resolve_theme_mode


class ConversionWorker(QObject):
    completed = Signal(object)
    progress = Signal(float)

    def __init__(self, engine, source: str, target: str, output_dir: str) -> None:
        super().__init__()
        self.engine = engine
        self.source = source
        self.target = target
        self.output_dir = output_dir
        self.cancel_event = Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    @Slot()
    def run(self) -> None:
        try:
            if self.engine is VideoConverter:
                result = self.engine.convert(
                    self.source, self.target, self.output_dir,
                    progress_cb=self.progress.emit,
                    cancel_event=self.cancel_event,
                )
            elif self.engine is DocumentConverter:
                result = self.engine.convert(
                    self.source, self.target, self.output_dir,
                    cancel_event=self.cancel_event,
                )
            elif self.cancel_event.is_set():
                result = RuntimeError("Conversão cancelada.")
            else:
                result = self.engine.convert(self.source, self.target, self.output_dir)
        except Exception as error:
            result = RuntimeError(str(error))
        self.completed.emit(result)


class QtFileConverterDialog(QDialog):
    """Choose a local file and run only conversions supported on this PC."""

    def __init__(self, parent: QWidget | None = None, initial_path: str | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("Kairos Bar · Conversor")
        self.setMinimumWidth(400)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        palette = palette_for(resolve_theme_mode(parent))
        self.setStyleSheet(
            "QDialog { background: transparent; border: 0; }"
            f"QFrame#converterSurface {{ background: {palette.popover}; color: {palette.text}; border: 1px solid {palette.border}; border-radius: 14px; }}"
            f"QFrame#converterFileCard {{ background: {palette.surface}; border: 1px solid {palette.divider}; border-radius: 10px; }}"
        )
        self._close_when_finished = False
        self.conversion_succeeded = False
        self.conversion_attempted = False
        self.conversion_cancelled = False
        self.conversion_failed = False
        self._file_path: str | None = None
        self._file_type: KaiFileType | None = None
        self._worker: ConversionWorker | None = None
        self._thread: QThread | None = None

        heading = QLabel("CONVERSOR", self)
        heading.setStyleSheet(f"color: {palette.accent}; font-size: 12px; font-weight: 800; letter-spacing: 1.2px;")
        close_icon = QPushButton(self)
        close_icon.setIcon(symbolic_icon("x-symbolic.svg", idle_color=palette.text, hover_color=palette.accent))
        close_icon.setIconSize(QSize(15, 15))
        close_icon.setFixedSize(26, 26)
        close_icon.setProperty("variant", "ghost")
        close_icon.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close_icon.setToolTip("Fechar")
        close_icon.clicked.connect(self.reject)
        header = QHBoxLayout()
        header.addWidget(heading)
        header.addStretch(1)
        header.addWidget(close_icon)

        file_card = QFrame(self)
        file_card.setObjectName("converterFileCard")
        card_layout = QVBoxLayout(file_card)
        card_layout.setContentsMargins(12, 10, 12, 10)
        card_layout.setSpacing(6)
        self.file_label = QLabel("Nenhum ficheiro selecionado", file_card)
        self.file_label.setWordWrap(True)
        self.file_label.setStyleSheet("font-size: 13px; font-weight: 650;")
        self.status_label = QLabel("Seleciona um ficheiro para ver os formatos disponíveis.", file_card)
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet(f"color: {palette.muted}; font-size: 11px;")
        self.progress_bar = QProgressBar(file_card)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.hide()
        card_layout.addWidget(self.file_label)
        card_layout.addWidget(self.status_label)
        card_layout.addWidget(self.progress_bar)

        format_row = QHBoxLayout()
        format_row.setSpacing(8)
        format_caption = QLabel("Formato de saída", self)
        format_caption.setStyleSheet(f"color: {palette.muted}; font-size: 11px; font-weight: 600;")
        self.formats = QComboBox(self)
        self.formats.setEnabled(False)
        format_row.addWidget(format_caption)
        format_row.addWidget(self.formats, 1)

        self.choose_button = QPushButton("Escolher ficheiro…", self)
        self.choose_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.choose_button.clicked.connect(self._choose_file)
        self.convert_button = QPushButton("Converter", self)
        self.convert_button.setObjectName("convertAction")
        self.convert_button.setProperty("variant", "primary")
        self.convert_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.convert_button.setStyleSheet(
            f"QPushButton#convertAction {{ color: {palette.accent_text}; background: {palette.accent}; border: 0; border-radius: 8px; padding: 7px 14px; font-weight: 650; }}"
            f"QPushButton#convertAction:hover:!disabled {{ color: {palette.accent_text}; background: {palette.accent}; }}"
            f"QPushButton#convertAction:disabled {{ color: {palette.muted}; background: {palette.surface_alt}; }}"
        )
        self.convert_button.setEnabled(False)
        self.convert_button.clicked.connect(self._convert)
        close = QPushButton("Fechar", self)
        close.setProperty("variant", "ghost")
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.clicked.connect(self.reject)
        for button in (self.choose_button, self.convert_button, close):
            install_press_feedback(button)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        actions.addWidget(self.choose_button)
        actions.addStretch(1)
        actions.addWidget(close)
        actions.addWidget(self.convert_button)

        surface = QFrame(self)
        surface.setObjectName("converterSurface")
        layout = QVBoxLayout(surface)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)
        layout.addLayout(header)
        layout.addWidget(file_card)
        layout.addLayout(format_row)
        layout.addLayout(actions)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(surface)
        if initial_path:
            self._load_file(initial_path)

    @staticmethod
    def _output_directory() -> Path:
        documents_value = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        )
        documents = Path(documents_value) if documents_value else Path.home() / "Documents"
        output = documents / "Kairos Bar" / "Conversions"
        output.mkdir(parents=True, exist_ok=True)
        return output

    def _choose_file(self) -> None:
        path, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "Selecionar ficheiro",
            "",
            "Ficheiros suportados (*.png *.jpg *.jpeg *.webp *.bmp *.svg *.pdf *.docx *.odt *.txt *.mp4 *.webm *.mkv *.avi);;Todos os ficheiros (*)",
        )
        if not path:
            return
        self._load_file(path)

    def _load_file(self, path: str) -> None:
        self._file_path = path
        self.progress_bar.hide()
        info = identify_file(path)
        self._file_type = info.file_type
        self.file_label.setText(Path(path).name)
        self.formats.clear()
        self.formats.addItems(info.available_formats)
        self.formats.setEnabled(bool(info.available_formats))
        self.convert_button.setEnabled(bool(info.available_formats))
        if info.error:
            message = info.error
        elif info.missing_tool:
            message = f"Falta uma ferramenta necessária: {info.missing_tool}."
        elif info.available_formats:
            message = f"{info.label} · {len(info.available_formats)} formatos disponíveis."
        else:
            message = "Não existe uma conversão disponível para este ficheiro."
        self.status_label.setText(message)

    def _convert(self) -> None:
        if not self._file_path or self._file_type is None:
            return
        target = self.formats.currentText()
        if not target:
            return
        engine = {
            KaiFileType.IMAGE: ImageConverter,
            KaiFileType.DOCUMENT: DocumentConverter,
            KaiFileType.VIDEO: VideoConverter,
        }.get(self._file_type)
        if engine is None:
            self.status_label.setText("Tipo de ficheiro incompatível.")
            return
        self.conversion_attempted = True
        self.convert_button.setEnabled(False)
        self.choose_button.setEnabled(False)
        self.formats.setEnabled(False)
        self.status_label.setText("A converter…")
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(engine is VideoConverter)
        self._thread = QThread(self)
        self._worker = ConversionWorker(
            engine, self._file_path, target, str(self._output_directory())
        )
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.completed.connect(self._conversion_finished)
        self._worker.progress.connect(self._conversion_progress)
        self._worker.completed.connect(self._thread.quit)
        self._worker.completed.connect(self._worker.deleteLater)
        self._thread.finished.connect(self._thread.deleteLater)
        self._thread.finished.connect(self._on_thread_finished)
        self._thread.start()

    def _conversion_progress(self, value: float) -> None:
        self.progress_bar.setValue(max(0, min(100, round(value * 100))))

    def _conversion_finished(self, result) -> None:
        if isinstance(result, RuntimeError):
            message = str(result)
            self.conversion_cancelled = "cancel" in message.casefold()
            self.conversion_failed = not self.conversion_cancelled
            self.status_label.setText(message)
        elif result.success and result.output_path:
            self.conversion_succeeded = True
            self.status_label.setText(f"Concluído: {result.output_path}")
        else:
            message = result.error_message or "A conversão falhou."
            self.conversion_cancelled = "cancel" in message.casefold()
            self.conversion_failed = not self.conversion_cancelled
            self.status_label.setText(message)
        self.convert_button.setEnabled(True)
        self.choose_button.setEnabled(True)
        self.formats.setEnabled(True)
        self._worker = None

    def _on_thread_finished(self) -> None:
        self._thread = None
        if self._close_when_finished:
            QTimer.singleShot(0, self.close)

    def showEvent(self, event) -> None:  # noqa: N802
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

    def reject(self) -> None:
        if self._thread is not None and self._thread.isRunning():
            self.conversion_cancelled = True
            self._close_when_finished = True
            if self._worker is not None:
                self._worker.cancel()
            self.status_label.setText("A cancelar a conversão…")
            self.convert_button.setEnabled(False)
            self.choose_button.setEnabled(False)
            self.formats.setEnabled(False)
            return
        super().reject()

    def done(self, result: int) -> None:
        if self._thread is not None and self._thread.isRunning():
            self._close_when_finished = True
            self.status_label.setText("A conversão está em curso. A janela fechará quando terminar.")
            return
        super().done(result)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._thread is not None and self._thread.isRunning():
            self._close_when_finished = True
            event.ignore()
            return
        super().closeEvent(event)
