"""Native Qt chat surface for the local Kairos Synapse model."""
from __future__ import annotations

import threading
from PySide6.QtCore import QObject, QRunnable, QSize, QThreadPool, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)
from kairos_bar.core.synapse_runtime import SynapseRuntime, SynapseRuntimeError
from kairos_bar.interface.qt.icon_utils import symbolic_icon
from kairos_bar.interface.qt.theme import palette_for, resolve_theme_mode

SYSTEM_PROMPT = (
    "És Kai, o companheiro integrado na Kairos Bar. Nunca te apresentes como Synapse "
    "nem menciones o nome ou tamanho do modelo. Responde em português claro, com "
    "rigor, humildade e utilidade. Sê direto, explica quando necessário e admite "
    "quando não sabes. Não inventes fontes, factos ou capacidades."
)


class _ChatSignals(QObject):
    succeeded = Signal(object, str)
    failed = Signal(object, str)


class _ChatTask(QRunnable):
    def __init__(self, runtime: SynapseRuntime, messages: list[dict[str, str]]) -> None:
        super().__init__()
        self.runtime = runtime
        self.messages = messages
        self.signals = _ChatSignals()

    def run(self) -> None:
        try:
            self.signals.succeeded.emit(self, self.runtime.chat(self.messages))
        except SynapseRuntimeError as exc:
            self.signals.failed.emit(self, str(exc))
        except Exception as exc:
            self.signals.failed.emit(self, f"Erro inesperado no Synapse: {exc}")


class KaiChatWindow(QDialog):
    """A compact iMessage-inspired conversation window backed by local inference."""

    _idle_unloaded = Signal()

    def __init__(self, runtime: SynapseRuntime, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.runtime = runtime
        self.setWindowTitle("Kairos Synapse")
        self.setMinimumSize(390, 480)
        self.resize(430, 560)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        self._busy = False
        self._tasks: set[_ChatTask] = set()
        self._theme_mode = resolve_theme_mode(parent)
        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.setInterval(5 * 60 * 1000)
        self._idle_timer.timeout.connect(self._shutdown_idle_server)
        self._idle_unloaded.connect(self._on_idle_unloaded)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._surface = QFrame(self)
        self._surface.setObjectName("chatSurface")
        outer.addWidget(self._surface)

        root = QVBoxLayout(self._surface)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(8)
        heading = QVBoxLayout()
        heading.setSpacing(2)
        self._title = QLabel("Kairos Synapse", self._surface)
        self._title.setObjectName("chatTitle")
        self._status = QLabel("Inteligência local pronta", self._surface)
        self._status.setObjectName("chatSubtitle")
        heading.addWidget(self._title)
        heading.addWidget(self._status)
        header.addLayout(heading, 1)

        self._new_chat = QPushButton("Nova conversa", self._surface)
        self._new_chat.setProperty("variant", "ghost")
        self._new_chat.setObjectName("chatNewButton")
        self._new_chat.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._new_chat.clicked.connect(self.new_conversation)
        header.addWidget(self._new_chat)

        self._close_button = QPushButton(self._surface)
        self._close_button.setFixedSize(28, 28)
        self._close_button.setProperty("variant", "ghost")
        self._close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._close_button.setToolTip("Fechar conversa")
        self._close_button.clicked.connect(self.close)
        header.addWidget(self._close_button)
        root.addLayout(header)

        self._divider_top = QFrame(self._surface)
        self._divider_top.setObjectName("chatDivider")
        root.addWidget(self._divider_top)

        self.scroll = QScrollArea(self._surface)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.messages_host = QWidget(self.scroll)
        self.messages_host.setObjectName("chatMessagesHost")
        self.messages_layout = QVBoxLayout(self.messages_host)
        self.messages_layout.setContentsMargins(2, 4, 6, 4)
        self.messages_layout.setSpacing(11)
        self.messages_layout.addStretch(1)
        self.scroll.setWidget(self.messages_host)
        root.addWidget(self.scroll, 1)

        self._divider_bottom = QFrame(self._surface)
        self._divider_bottom.setObjectName("chatDivider")
        root.addWidget(self._divider_bottom)

        composer = QHBoxLayout()
        composer.setSpacing(8)
        self.entry = QLineEdit(self._surface)
        self.entry.setPlaceholderText("Mensagem para o Kai…")
        self.entry.returnPressed.connect(self.send_message)
        self.send_button = QPushButton("Enviar", self._surface)
        self.send_button.setObjectName("chatSendButton")
        self.send_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.send_button.clicked.connect(self.send_message)
        composer.addWidget(self.entry, 1)
        composer.addWidget(self.send_button)
        root.addLayout(composer)

        self.apply_theme(self._theme_mode)
        self._append_bubble("assistant", "Olá! Estou pronto para conversar contigo.")
        self._idle_timer.start()

    def apply_theme(self, mode: str | None = None) -> None:
        self._theme_mode = "white" if str(mode or resolve_theme_mode(self.parent())).strip().lower() == "white" else "dark"
        p = palette_for(self._theme_mode)
        assistant_bg = "#E9ECEF" if self._theme_mode == "white" else "#242424"
        assistant_fg = "#111827" if self._theme_mode == "white" else "#F5F7F6"
        user_bg = "#1ED760"
        user_fg = "#04170B"
        send_hover = "#3BE477"
        self.setStyleSheet(
            "QDialog { background: transparent; border: none; }"
            f"QFrame#chatSurface {{ background: {p.popover}; color: {p.text}; border: 0; border-radius: 26px; }}"
            f"QFrame#chatDivider {{ background: transparent; max-height: 1px; border: 0; }}"
            f"QLabel#chatTitle {{ color: {p.text}; font-size: 15px; font-weight: 750; background: transparent; }}"
            f"QLabel#chatSubtitle {{ color: {p.muted}; font-size: 11px; background: transparent; }}"
            "QScrollArea, QWidget#chatMessagesHost { border: 0; background: transparent; }"
            f"QLineEdit {{ background: {p.surface_alt}; color: {p.text}; border: 1px solid transparent; border-radius: 19px; padding: 9px 15px; }}"
            f"QLineEdit:focus {{ border: 1px solid #1ED760; }}"
            f"QPushButton#chatSendButton {{ background: {user_bg}; color: {user_fg}; border: 0; border-radius: 19px; padding: 10px 18px; font-weight: 600; }}"
            f"QPushButton#chatSendButton:hover:!disabled {{ background: {send_hover}; }}"
            f"QPushButton#chatSendButton:disabled {{ background: {p.surface_alt}; color: {p.muted}; }}"
            f"QPushButton#chatNewButton {{ background: {p.surface_alt}; color: {p.text}; border: 0; border-radius: 14px; padding: 6px 12px; }}"
            f"QFrame#assistantBubble {{ background: {assistant_bg}; border-radius: 19px; border-bottom-left-radius: 6px; }}"
            f"QFrame#userBubble {{ background: {user_bg}; border-radius: 19px; border-bottom-right-radius: 6px; }}"
            f"QLabel#assistantBubbleText {{ color: {assistant_fg}; font-size: 13px; background: transparent; }}"
            f"QLabel#userBubbleText {{ color: {user_fg}; font-size: 13px; background: transparent; }}"
        )
        self._close_button.setIcon(
            symbolic_icon("x-symbolic.svg", idle_color=p.text, hover_color=p.accent)
        )
        self._close_button.setIconSize(QSize(15, 15))

    def _append_bubble(self, role: str, text: str) -> None:
        frame = QFrame(self.messages_host)
        frame.setObjectName("userBubble" if role == "user" else "assistantBubble")
        frame.setMaximumWidth(320)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(15, 10, 15, 10)
        label = QLabel(text, frame)
        label.setObjectName("userBubbleText" if role == "user" else "assistantBubbleText")
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(label)
        row = QHBoxLayout()
        if role == "user":
            row.addStretch(1)
            row.addWidget(frame, 0, Qt.AlignmentFlag.AlignRight)
        else:
            row.addWidget(frame, 0, Qt.AlignmentFlag.AlignLeft)
            row.addStretch(1)
        self.messages_layout.insertLayout(self.messages_layout.count() - 1, row)
        QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum()))

    def send_message(self) -> None:
        text = self.entry.text().strip()
        if not text or self._busy:
            return
        self.entry.clear()
        self.messages.append({"role": "user", "content": text})
        self._append_bubble("user", text)
        self._busy = True
        self.entry.setEnabled(False)
        self.send_button.setEnabled(False)
        self.send_button.setText("A pensar…")
        self._status.setText("A iniciar Qwen3…")
        task = _ChatTask(self.runtime, list(self.messages))
        self._tasks.add(task)
        task.signals.succeeded.connect(self._on_answer)
        task.signals.failed.connect(self._on_error)
        QThreadPool.globalInstance().start(task)

    def _finish_task(self, task: _ChatTask, status: str) -> None:
        self._tasks.discard(task)
        self._busy = False
        self.entry.setEnabled(True)
        self.send_button.setEnabled(True)
        self.send_button.setText("Enviar")
        self._status.setText(status)
        self.entry.setFocus()
        self._idle_timer.start()

    @Slot(object, str)
    def _on_answer(self, task: _ChatTask, answer: str) -> None:
        self.messages.append({"role": "assistant", "content": answer})
        self._append_bubble("assistant", answer)
        self._finish_task(task, "Qwen3 local · pronto")

    @Slot(object, str)
    def _on_error(self, task: _ChatTask, error: str) -> None:
        self._append_bubble("assistant", error)
        self._finish_task(task, "Não foi possível iniciar o modelo")

    def new_conversation(self) -> None:
        if self._busy:
            return
        self.messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        while self.messages_layout.count() > 1:
            item = self.messages_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
            elif item.layout() is not None:
                while item.layout().count():
                    child = item.layout().takeAt(0)
                    if child.widget() is not None:
                        child.widget().deleteLater()
        self._append_bubble("assistant", "Nova conversa iniciada. Em que posso ajudar?")
        self._idle_timer.start()

    def _shutdown_idle_server(self) -> None:
        if self._busy:
            self._idle_timer.start()
            return

        def _unload() -> None:
            self.runtime.shutdown()
            self._idle_unloaded.emit()

        threading.Thread(target=_unload, name="synapse-idle-shutdown", daemon=True).start()

    @Slot()
    def _on_idle_unloaded(self) -> None:
        if not self._busy:
            self._status.setText("Qwen3 descarregado · memória libertada")

    def closeEvent(self, event) -> None:  # noqa: N802
        self._idle_timer.start()
        super().closeEvent(event)
