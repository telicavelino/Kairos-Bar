"""Gestor assíncrono de operações de conversão do Kai.

Responsabilidades:
- KaiOperationStatus: estados possíveis de uma operação.
- KaiOperation: dados de uma operação individual.
- KaiOperationManager: fila de conversões, threading e retorno ao GTK via GLib.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Callable

import gi

gi.require_version("GLib", "2.0")
from gi.repository import GLib

from kairos_bar.interface.bar.kai_converters import ConversionResult
from kairos_bar.interface.bar.kai_files import KaiFileInfo


# ---------------------------------------------------------------------------
# Estado das operações
# ---------------------------------------------------------------------------

class KaiOperationStatus(Enum):
    PENDING = auto()
    RUNNING = auto()
    DONE = auto()
    FAILED = auto()
    CANCELLED = auto()


# ---------------------------------------------------------------------------
# Operação individual
# ---------------------------------------------------------------------------

@dataclass
class KaiOperation:
    """Representa uma operação de conversão individual."""

    id: str
    file_info: KaiFileInfo
    out_format: str
    out_dir: str
    status: KaiOperationStatus = KaiOperationStatus.PENDING
    result: ConversionResult | None = None
    error: str | None = None
    progress: float = 0.0

    @staticmethod
    def new(file_info: KaiFileInfo, out_format: str, out_dir: str) -> "KaiOperation":
        """Cria uma nova operação com ID único."""
        return KaiOperation(
            id=str(uuid.uuid4()),
            file_info=file_info,
            out_format=out_format,
            out_dir=out_dir,
        )

    @property
    def is_terminal(self) -> bool:
        return self.status in (
            KaiOperationStatus.DONE,
            KaiOperationStatus.FAILED,
            KaiOperationStatus.CANCELLED,
        )


# ---------------------------------------------------------------------------
# Gestor de operações
# ---------------------------------------------------------------------------

ProgressCallback = Callable[[str, float], None]
CompleteCallback = Callable[[str, ConversionResult], None]
ErrorCallback = Callable[[str, str], None]


class KaiOperationManager:
    """Gere a fila de conversões em background e devolve resultados ao GTK.

    Todas as callbacks (on_progress, on_complete, on_error) são invocadas
    na thread principal do GTK via GLib.idle_add, sem bloquear a barra.
    """

    def __init__(
        self,
        on_progress: ProgressCallback | None = None,
        on_complete: CompleteCallback | None = None,
        on_error: ErrorCallback | None = None,
    ) -> None:
        self._on_progress = on_progress
        self._on_complete = on_complete
        self._on_error = on_error

        self._operations: list[KaiOperation] = []
        self._lock = threading.Lock()
        self._cancel_event = threading.Event()
        self._current_thread: threading.Thread | None = None
        self._cancel_requested = False
        self._closed = False
        self._running = False

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------

    def submit(self, operation: KaiOperation) -> None:
        """Adiciona uma operação à fila e inicia-a imediatamente.

        Se já estiver uma conversão em curso, a nova operação aguarda
        (cada operação é processada sequencialmente para não saturar o CPU).
        """
        with self._lock:
            if self._closed or (self._cancel_requested and self._running):
                operation.status = KaiOperationStatus.CANCELLED
                return
            if not self._running:
                self._cancel_requested = False
                self._cancel_event.clear()
            self._operations.append(operation)
        self._start_next()

    def cancel_current(self) -> None:
        """Cancel the active conversion and discard the rest of this batch."""
        with self._lock:
            self._cancel_requested = True
            self._cancel_event.set()
            for operation in self._operations:
                if operation.status == KaiOperationStatus.PENDING:
                    operation.status = KaiOperationStatus.CANCELLED
        # Do not block the GTK main thread; the worker observes the event and
        # terminates its child process within the polling interval.

    def shutdown(self) -> None:
        """Prevent future work and request cancellation of active work."""
        with self._lock:
            self._closed = True
            self._cancel_requested = True
            self._cancel_event.set()
            for operation in self._operations:
                if operation.status == KaiOperationStatus.PENDING:
                    operation.status = KaiOperationStatus.CANCELLED
        thread = self._current_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3.0)

    def clear_completed(self) -> None:
        """Remove da lista as operações em estado terminal."""
        with self._lock:
            self._operations = [op for op in self._operations if not op.is_terminal]

    @property
    def operations(self) -> list[KaiOperation]:
        """Cópia imutável da lista de operações (ordem de submissão)."""
        with self._lock:
            return list(self._operations)

    @property
    def has_active(self) -> bool:
        """True se houver pelo menos uma operação em curso ou pendente."""
        with self._lock:
            return any(
                op.status in (KaiOperationStatus.PENDING, KaiOperationStatus.RUNNING)
                for op in self._operations
            )

    # ------------------------------------------------------------------
    # Lógica interna
    # ------------------------------------------------------------------

    def _start_next(self) -> None:
        """Localiza a próxima operação PENDING e lança-a numa thread."""
        with self._lock:
            if self._closed or self._cancel_requested or self._cancel_event.is_set() or self._running:
                return
            pending = next(
                (op for op in self._operations if op.status == KaiOperationStatus.PENDING),
                None,
            )
            if pending is None:
                return
            pending.status = KaiOperationStatus.RUNNING
            self._running = True

        thread = threading.Thread(
            target=self._run_operation,
            args=(pending,),
            daemon=True,
            name=f"kai-convert-{pending.id[:8]}",
        )
        self._current_thread = thread
        thread.start()

    def _run_operation(self, op: KaiOperation) -> None:
        """Executa a conversão numa thread de background."""
        from kairos_bar.interface.bar.kai_converters import (
            DocumentConverter,
            ImageConverter,
            VideoConverter,
        )
        from kairos_bar.interface.bar.kai_files import KaiFileType

        def _progress(fraction: float) -> None:
            if self._cancel_event.is_set():
                return
            with self._lock:
                op.progress = fraction
            if self._on_progress:
                GLib.idle_add(self._on_progress, op.id, fraction)

        try:
            if self._cancel_event.is_set():
                self._mark_cancelled(op)
                return

            file_type = op.file_info.file_type

            if file_type == KaiFileType.IMAGE:
                result = ImageConverter.convert(op.file_info.path, op.out_format, op.out_dir)
            elif file_type == KaiFileType.DOCUMENT:
                result = DocumentConverter.convert(
                    op.file_info.path, op.out_format, op.out_dir,
                    cancel_event=self._cancel_event,
                )
            elif file_type == KaiFileType.VIDEO:
                result = VideoConverter.convert(
                    op.file_info.path, op.out_format, op.out_dir, _progress,
                    cancel_event=self._cancel_event,
                )
            else:
                self._mark_failed(op, "Tipo de ficheiro não suportado pelo conversor.")
                return

            if self._cancel_event.is_set():
                if result.output_path:
                    from kairos_bar.interface.bar.kai_converters import _discard_output
                    _discard_output(result.output_path)
                self._mark_cancelled(op)
                return

            if result.success:
                self._mark_done(op, result)
            else:
                self._mark_failed(op, result.error_message or "Erro desconhecido.")

        except Exception as exc:  # noqa: BLE001
            if self._cancel_event.is_set():
                self._mark_cancelled(op)
            else:
                self._mark_failed(op, f"Erro inesperado: {exc}")
        finally:
            with self._lock:
                self._running = False
            # Only dequeue after normal completion; cancellation/shutdown
            # deliberately leaves the remainder of the batch cancelled.
            GLib.idle_add(self._start_next)

    def _mark_done(self, op: KaiOperation, result: ConversionResult) -> None:
        with self._lock:
            op.status = KaiOperationStatus.DONE
            op.result = result
            op.progress = 1.0
        if self._on_complete:
            GLib.idle_add(self._on_complete, op.id, result)

    def _mark_failed(self, op: KaiOperation, message: str) -> None:
        with self._lock:
            op.status = KaiOperationStatus.FAILED
            op.error = message
        if self._on_error:
            GLib.idle_add(self._on_error, op.id, message)

    def _mark_cancelled(self, op: KaiOperation) -> None:
        with self._lock:
            op.status = KaiOperationStatus.CANCELLED
        # Não notificar callbacks para cancelamento silencioso
