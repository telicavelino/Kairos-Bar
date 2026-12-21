"""Popover utilitário do Kai — recepção de ficheiros, conversão e resultados.

Responsabilidades:
- KaiPopover: Gtk.Popover ancorado ao KaiWidget com gestão de estados por Gtk.Stack.
- Estados internos: idle, files_received, converting, done, error.
- Integração com KaiOperationManager para conversões assíncronas.
- Abertura por drag-and-drop (drop compatível) e por clique no Kai.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk

from kairos_bar.interface.bar.kai_converters import (
    DocumentConverter,
    ImageConverter,
    VideoConverter,
)
from kairos_bar.interface.bar.kai_files import KaiFileInfo, KaiFileType, identify_files
from kairos_bar.interface.bar.kai_operations import (
    KaiOperation,
    KaiOperationManager,
    KaiOperationStatus,
)
from kairos_bar.core.xdg_paths import default_conversion_directory

if TYPE_CHECKING:
    from kairos_bar.interface.bar.kai import KaiWidget

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

_DEFAULT_OUTPUT_DIR = str(default_conversion_directory())

_TYPE_ICONS: dict[KaiFileType, str] = {
    KaiFileType.IMAGE:       "image-symbolic",
    KaiFileType.DOCUMENT:    "file-symbolic",
    KaiFileType.VIDEO:       "film-symbolic",
    KaiFileType.UNSUPPORTED: "circle-stop-symbolic",
}

# Formatos suportados são obtidos dinamicamente de kai_converters via KaiFileInfo.available_formats


# ---------------------------------------------------------------------------
# Utilitário de foco para dock X11 (mesmo padrão de window.py)
# ---------------------------------------------------------------------------

def _enable_entry_focus(entry: Gtk.Entry, *, select_all: bool = False) -> None:
    """Activa a janela dock no clique/foco para que o Entry receba teclado em X11."""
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
    click.connect("pressed", lambda *_args: focus_entry())
    if select_all:
        click.connect("released", lambda *_args: GLib.idle_add(select_after_event))
    entry.add_controller(click)


# ---------------------------------------------------------------------------
# Widget principal
# ---------------------------------------------------------------------------

class KaiPopover(Gtk.Popover):
    """Popover ancorado ao KaiWidget com interface de conversão de ficheiros."""

    def __init__(self, kai_widget: "KaiWidget", bar_position: str = "bottom") -> None:
        super().__init__()

        self._kai = kai_widget
        self._files: list[KaiFileInfo] = []
        self._manager = KaiOperationManager(
            on_progress=self._on_operation_progress,
            on_complete=self._on_operation_complete,
            on_error=self._on_operation_error,
        )
        self._current_op_id: str | None = None
        self._output_dir = _DEFAULT_OUTPUT_DIR
        self._conversion_woke_kai = False
        self._conversion_wake_source_id = 0

        # Configuração base
        self.add_css_class("kai-popover")
        self.set_autohide(True)
        self.set_can_focus(True)
        position = Gtk.PositionType.TOP if bar_position == "bottom" else Gtk.PositionType.BOTTOM
        self.set_position(position)
        self._bar_position = bar_position
        self.set_parent(kai_widget)
        self.set_has_arrow(True)
        # Limites de largura: compacto em ecrãs pequenos, sem crescer
        # excessivamente em ecrãs largos.
        self.set_size_request(220, -1)
        self.connect("closed", self._on_popover_closed)

        # Fechar com Escape
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

        # Construir interface
        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._stack.set_transition_duration(150)

        self._page_idle      = self._build_idle_page()
        self._page_files     = self._build_files_page()
        self._page_progress  = self._build_progress_page()
        self._page_done      = self._build_done_page()
        self._page_error     = self._build_error_page()

        self._stack.add_named(self._page_idle,     "idle")
        self._stack.add_named(self._page_files,    "files")
        self._stack.add_named(self._page_progress, "progress")
        self._stack.add_named(self._page_done,     "done")
        self._stack.add_named(self._page_error,    "error")

        # Cabeçalho com título KAI em maiúsculas e verde oficial + botão fechar Lucide
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        header.set_halign(Gtk.Align.FILL)
        title_lbl = Gtk.Label(label="KAI")
        title_lbl.add_css_class("popover-heading")
        title_lbl.add_css_class("kai-dialog-brand")
        title_lbl.set_xalign(0)
        title_lbl.set_hexpand(True)

        close_btn = Gtk.Button.new_from_icon_name("kairos-x-symbolic")
        close_btn.add_css_class("flat")
        close_btn.add_css_class("popover-close-button")
        close_btn.set_focus_on_click(False)
        close_btn.set_tooltip_text("Fechar")
        close_btn.update_property([Gtk.AccessibleProperty.LABEL], ["Fechar"])
        close_btn.connect("clicked", lambda _b: self.popdown())

        header.append(title_lbl)
        header.append(close_btn)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        outer.set_margin_top(6)
        outer.set_margin_bottom(6)
        outer.set_margin_start(9)
        outer.set_margin_end(9)
        outer.append(header)
        outer.append(self._stack)
        self.set_child(outer)

        self._show_idle()

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------

    def open_with_files(self, files: list[KaiFileInfo]) -> None:
        """Abre o popover com a lista de ficheiros identificados.

        Deve ser chamado após um drop compatível.
        """
        self._files = files
        compatible = [info for info in files if info.is_compatible]
        has_output_formats = bool(self._compute_available_formats(compatible))
        if has_output_formats and hasattr(self._kai, "begin_conversion_wake"):
            self._conversion_woke_kai = self._kai.begin_conversion_wake()
            if self._conversion_woke_kai and hasattr(self._kai, "animator"):
                # Brief open-mouth wake reaction on file arrival. Its own
                # timeout closes the mouth while the user chooses the format.
                self._kai.animator.trigger_mouth_test(650)
        self._refresh_files_page()
        self._stack.set_visible_child_name("files")
        self._present_and_popup()

    def open_idle(self) -> None:
        """Alterna a visibilidade do popover ao clicar no Kai."""
        if self.get_visible():
            self.popdown()
            return
        if self._manager.has_active:
            # Se há conversão em curso, mostrar progresso
            self._stack.set_visible_child_name("progress")
        else:
            self._show_idle()
        self._present_and_popup()

    def shutdown(self) -> None:
        """Stop queued and active conversions when the owning window closes."""
        self._finish_conversion_wake()
        self._manager.shutdown()

    def _on_popover_closed(self, _popover: Gtk.Popover) -> None:
        # Keep Kai near the received file while the file page is open. If the
        # user dismisses it without starting an operation, release that hold.
        if getattr(self._kai, "movement", None) is not None:
            self._kai.release_movement("receive")
        # Dismissing the format chooser before starting conversion must put
        # Kai back to his scheduled sleep state. Active conversions keep the
        # temporary wake until their result/cancel path finishes.
        if not self._manager.has_active:
            self._finish_conversion_wake()

    def _present_and_popup(self) -> None:
        """Garante foco na janela dock em X11 antes de abrir o popover."""
        root = self.get_root()
        if isinstance(root, Gtk.Window):
            root.present()
        self.popup()
        self.grab_focus()

    def _on_key_pressed(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.popdown()
            return True
        return False

    def notify_incompatible(self, filenames: list[str]) -> None:
        """Exibe uma mensagem de erro para ficheiros incompatíveis.

        NÃO abre o popover — apenas actualiza o estado de erro para
        quando o utilizador clicar manualmente no Kai.
        """
        names = ", ".join(filenames[:3])
        if len(filenames) > 3:
            names += f" e mais {len(filenames) - 3}"
        self._error_label.set_text(
            f"Formato não suportado:\n{names}\n\n"
            "Arrasta imagens (PNG, JPEG), documentos (PDF, TXT)\n"
            "ou vídeos MP4 (requer FFmpeg ou codecs GStreamer)."
        )
        # Não fazer popup — Kai já reagiu com expressão rejected

    # ------------------------------------------------------------------
    # Páginas
    # ------------------------------------------------------------------

    def update_position(self, bar_position: str) -> None:
        """Move the Kai popover to the screen-facing side of the dock."""
        if bar_position not in ("top", "bottom"):
            return
        self._bar_position = bar_position
        self.set_position(
            Gtk.PositionType.TOP
            if bar_position == "bottom"
            else Gtk.PositionType.BOTTOM
        )

    def _build_idle_page(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        box.set_halign(Gtk.Align.CENTER)

        icon = Gtk.Image.new_from_icon_name("plus-symbolic")
        icon.set_pixel_size(22)
        icon.set_opacity(0.55)
        box.append(icon)

        lbl = Gtk.Label(label="Arrasta ficheiros para o Kai")
        lbl.add_css_class("dim-label")
        lbl.set_justify(Gtk.Justification.CENTER)
        box.append(lbl)

        hint = Gtk.Label(
            label="PNG · JPEG · WebP · BMP · ICO\nPDF · DOCX · ODT · TXT\nMP4 · WebM · MKV · AVI"
        )
        hint.add_css_class("dim-label")
        hint.set_justify(Gtk.Justification.CENTER)
        hint.set_opacity(0.65)
        box.append(hint)

        return box

    def _build_files_page(self) -> Gtk.Box:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)

        # Cabeçalho
        heading = Gtk.Label()
        heading.add_css_class("popover-heading")
        heading.set_xalign(0)
        self._files_heading = heading
        outer.append(heading)

        # Lista de ficheiros
        self._files_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        outer.append(self._files_list_box)

        # Separador
        outer.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        # Formato de saída (botões toggle, sem Gtk.DropDown para não perder foco em X11)
        fmt_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        fmt_row.set_halign(Gtk.Align.FILL)
        fmt_lbl = Gtk.Label(label="Converter para:")
        fmt_lbl.set_xalign(0)
        fmt_lbl.set_hexpand(True)
        fmt_lbl.add_css_class("setting-label")
        self._format_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self._format_box.add_css_class("linked")
        self._format_box.set_halign(Gtk.Align.END)
        self._selected_format: str | None = None
        fmt_row.append(fmt_lbl)
        fmt_row.append(self._format_box)
        outer.append(fmt_row)

        # Directório de saída
        dir_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        dir_lbl = Gtk.Label(label="Pasta de destino:")
        dir_lbl.set_xalign(0)
        dir_lbl.set_hexpand(True)
        dir_lbl.add_css_class("setting-label")
        self._dir_entry = Gtk.Entry()
        self._dir_entry.set_editable(True)
        self._dir_entry.set_focusable(True)
        self._dir_entry.set_focus_on_click(True)
        self._dir_entry.set_text(_DEFAULT_OUTPUT_DIR)
        self._dir_entry.set_width_chars(10)
        self._dir_entry.set_max_width_chars(12)
        self._dir_entry.set_tooltip_text("Pasta onde os ficheiros convertidos serão guardados")
        _enable_entry_focus(self._dir_entry)
        dir_row.append(dir_lbl)
        dir_row.append(self._dir_entry)
        outer.append(dir_row)

        # Botão de conversão
        self._files_warning_label = Gtk.Label()
        self._files_warning_label.set_xalign(0)
        self._files_warning_label.set_wrap(True)
        self._files_warning_label.set_max_width_chars(34)
        self._files_warning_label.add_css_class("dim-label")
        self._files_warning_label.set_visible(False)
        outer.append(self._files_warning_label)

        self._convert_button = Gtk.Button(label="Converter")
        self._convert_button.set_focus_on_click(False)
        self._convert_button.add_css_class("convert-action-button")
        self._convert_button.set_halign(Gtk.Align.FILL)
        self._convert_button.connect("clicked", self._on_convert_clicked)
        outer.append(self._convert_button)

        return outer

    def _build_progress_page(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        self._progress_filename_label = Gtk.Label(label="A converter…")
        self._progress_filename_label.set_xalign(0)
        self._progress_filename_label.add_css_class("setting-label")
        self._progress_filename_label.set_ellipsize(3)  # PANGO_ELLIPSIZE_END
        box.append(self._progress_filename_label)

        self._progress_bar = Gtk.ProgressBar()
        self._progress_bar.set_show_text(True)
        self._progress_bar.set_pulse_step(0.08)
        box.append(self._progress_bar)

        cancel_btn = Gtk.Button(label="Cancelar")
        cancel_btn.set_halign(Gtk.Align.CENTER)
        cancel_btn.connect("clicked", self._on_cancel_clicked)
        box.append(cancel_btn)

        return box

    def _build_done_page(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        icon = Gtk.Image.new_from_icon_name("check-symbolic")
        icon.set_pixel_size(28)
        box.append(icon)

        self._done_label = Gtk.Label()
        self._done_label.set_justify(Gtk.Justification.CENTER)
        self._done_label.set_wrap(True)
        self._done_label.set_max_width_chars(32)
        box.append(self._done_label)

        buttons_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons_row.set_halign(Gtk.Align.CENTER)

        open_folder_btn = Gtk.Button(label="Abrir pasta")
        open_folder_btn.add_css_class("suggested-action")
        open_folder_btn.connect("clicked", self._on_open_folder_clicked)
        self._open_folder_button = open_folder_btn

        new_btn = Gtk.Button(label="Nova conversão")
        new_btn.connect("clicked", lambda _b: self._show_idle())

        buttons_row.append(open_folder_btn)
        buttons_row.append(new_btn)
        box.append(buttons_row)

        return box

    def _build_error_page(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        icon = Gtk.Image.new_from_icon_name("circle-stop-symbolic")
        icon.set_pixel_size(28)
        box.append(icon)

        self._error_label = Gtk.Label()
        self._error_label.set_justify(Gtk.Justification.CENTER)
        self._error_label.set_wrap(True)
        self._error_label.set_max_width_chars(34)
        box.append(self._error_label)

        retry_btn = Gtk.Button(label="Voltar")
        retry_btn.set_halign(Gtk.Align.CENTER)
        retry_btn.connect("clicked", lambda _b: self._show_idle())
        box.append(retry_btn)

        return box

    # ------------------------------------------------------------------
    # Lógica de preenchimento da página de ficheiros
    # ------------------------------------------------------------------

    def _refresh_files_page(self) -> None:
        """Actualiza a página de ficheiros com a lista actual de KaiFileInfo."""
        # Limpar lista anterior
        child = self._files_list_box.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self._files_list_box.remove(child)
            child = nxt

        n = len(self._files)
        if n == 1:
            self._files_heading.set_text("1 ficheiro recebido")
        else:
            self._files_heading.set_text(f"{n} ficheiros recebidos")

        compatible = [f for f in self._files if f.is_compatible]

        for info in self._files:
            row = self._build_file_row(info)
            self._files_list_box.append(row)

        # Formatos disponíveis: interseção dos formatos suportados
        formats = self._compute_available_formats(compatible)

        # Limpar botões anteriores
        fmt_child = self._format_box.get_first_child()
        while fmt_child:
            nxt = fmt_child.get_next_sibling()
            self._format_box.remove(fmt_child)
            fmt_child = nxt

        self._selected_format = formats[0] if formats else None
        first_btn: Gtk.ToggleButton | None = None
        for fmt in formats:
            btn = Gtk.ToggleButton(label=fmt)
            btn.add_css_class("format-option-button")
            btn.set_focus_on_click(False)
            if first_btn is None:
                first_btn = btn
                btn.set_active(True)
            else:
                btn.set_group(first_btn)
            btn.connect("toggled", self._on_format_toggled, fmt)
            self._format_box.append(btn)

        if not formats:
            empty_lbl = Gtk.Label(label="—")
            empty_lbl.add_css_class("dim-label")
            self._format_box.append(empty_lbl)

        can_convert = bool(compatible and formats)
        self._convert_button.set_sensitive(can_convert)

        missing_tools = sorted(
            {f.missing_tool for f in compatible if f.missing_tool}
        )
        if missing_tools:
            tools_txt = ", ".join(missing_tools)
            if "GStreamer" in tools_txt:
                message = "Para converter vídeos, é necessário FFmpeg ou GStreamer com os plugins de codecs correspondentes."
            else:
                message = f"Conversor indisponível: {tools_txt}."
            self._files_warning_label.set_text(message)
            self._files_warning_label.set_visible(True)
        elif compatible and not formats:
            self._files_warning_label.set_text(
                "Os ficheiros selecionados não têm um formato de saída comum suportado."
            )
            self._files_warning_label.set_visible(True)
        else:
            self._files_warning_label.set_visible(False)

        if not can_convert:
            self._convert_button.set_tooltip_text(
                "Nenhum ficheiro compatível ou formato de saída disponível."
            )
        else:
            self._convert_button.set_tooltip_text("")

    def _build_file_row(self, info: KaiFileInfo) -> Gtk.Box:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.set_margin_bottom(2)

        icon_name = _TYPE_ICONS.get(info.file_type, "text-x-generic-symbolic")
        icon = Gtk.Image.new_from_icon_name(icon_name)
        icon.set_pixel_size(16)
        row.append(icon)

        name_lbl = Gtk.Label(label=info.filename)
        name_lbl.set_xalign(0)
        name_lbl.set_hexpand(True)
        name_lbl.set_ellipsize(3)  # PANGO_ELLIPSIZE_END
        name_lbl.set_max_width_chars(28)
        row.append(name_lbl)

        badge_text = info.label if info.is_compatible else "Incompatível"
        badge = Gtk.Label(label=badge_text)
        badge.add_css_class("dim-label")
        badge.set_xalign(1)
        row.append(badge)

        if info.error:
            row.set_tooltip_text(info.error)

        return row

    @staticmethod
    def _compute_available_formats(files: list[KaiFileInfo]) -> list[str]:
        """Calcula os formatos de saída realmente suportados em comum."""
        convertible = [f for f in files if f.can_convert]
        if not convertible or len(convertible) != len(files):
            # Se algum ficheiro reconhecido não tem conversor disponível,
            # não prometer conversão conjunta para esse grupo.
            if not convertible:
                return []
        sets = [set(f.available_formats) for f in convertible if f.available_formats]
        if not sets:
            return []
        common = sets[0]
        for s in sets[1:]:
            common = common & s
        # Preservar a ordem declarada no primeiro ficheiro
        return [fmt for fmt in convertible[0].available_formats if fmt in common]

    # ------------------------------------------------------------------
    # Handlers de UI
    # ------------------------------------------------------------------

    def _on_format_toggled(self, button: Gtk.ToggleButton, fmt: str) -> None:
        if button.get_active():
            self._selected_format = fmt

    def _on_convert_clicked(self, _button: Gtk.Button) -> None:
        out_format = self._selected_format
        if not out_format:
            return

        compatible = [
            f for f in self._files
            if f.can_convert and out_format in f.available_formats
        ]
        if not compatible:
            return

        # The temporary wake (when needed) already began on file arrival,
        # before the format chooser was shown. Processing itself stays closed-mouth.
        if hasattr(self._kai, "animator"):
            # The wake reaction is separate from file processing. Once the
            # format has been chosen and processing begins, Kai keeps his
            # mouth closed for the entire conversion, including result wait.
            self._kai.animator.begin_file_processing(mouth_open=False)
        if hasattr(self._kai, "hold_movement"):
            self._kai.hold_movement("processing")

        # Obter directório de saída
        self._output_dir = self._dir_entry.get_text().strip() or _DEFAULT_OUTPUT_DIR

        # Submeter operações para todos os ficheiros compatíveis
        for info in compatible:
            op = KaiOperation.new(info, out_format, self._output_dir)
            self._manager.submit(op)

        # Mostrar progresso imediatamente
        first = compatible[0]
        self._progress_filename_label.set_text(first.filename)
        self._progress_bar.set_fraction(0.0)
        self._progress_bar.set_text("0%")
        self._stack.set_visible_child_name("progress")

    def _on_cancel_clicked(self, _button: Gtk.Button) -> None:
        self._manager.cancel_current()
        self._finish_conversion_wake()
        if hasattr(self._kai, "animator"):
            self._kai.animator.end_file_processing()
        if hasattr(self._kai, "release_movement"):
            self._kai.release_movement("processing")
            self._kai.release_movement("receive")
        self._show_idle()

    def _on_open_folder_clicked(self, _button: Gtk.Button) -> None:
        uri = Path(self._output_dir).as_uri()
        try:
            Gio.AppInfo.launch_default_for_uri(uri, None)
        except GLib.Error:
            pass  # Não bloquear se o gestor de ficheiros não estiver disponível

    # ------------------------------------------------------------------
    # Callbacks de operações (chamados na thread GTK via GLib.idle_add)
    # ------------------------------------------------------------------

    def _on_operation_progress(self, op_id: str, fraction: float) -> None:
        ops = self._manager.operations
        running = next((op for op in ops if op.id == op_id), None)
        if running:
            self._progress_filename_label.set_text(running.file_info.filename)
        self._progress_bar.set_fraction(fraction)
        self._progress_bar.set_text(f"{int(fraction * 100)}%")

    def _on_operation_complete(self, op_id: str, result) -> None:
        ops = self._manager.operations
        # Verificar se há mais operações pendentes ou em curso
        still_running = any(
            op.status in (KaiOperationStatus.PENDING, KaiOperationStatus.RUNNING)
            for op in ops
        )
        if still_running:
            return  # Aguardar o resto

        # Todas concluídas
        done_ops = [op for op in ops if op.status == KaiOperationStatus.DONE]
        failed_ops = [op for op in ops if op.status == KaiOperationStatus.FAILED]
        if hasattr(self._kai, "_emit_personality_event"):
            self._kai._emit_personality_event(
                "operation_failure" if failed_ops else "operation_success",
                succeeded=len(done_ops),
                failed=len(failed_ops),
            )
        if done_ops:
            last = done_ops[-1]
            filename = last.result.filename if last.result else "—"
            folder = os.path.dirname(last.result.output_path) if last.result and last.result.output_path else self._output_dir
            self._output_dir = folder
            if len(done_ops) == 1:
                self._done_label.set_text(
                    f"Convertido com sucesso:\n{filename}\n"
                    f"→ {last.out_format}"
                )
            else:
                self._done_label.set_text(
                    f"{len(done_ops)} ficheiros convertidos com sucesso\n"
                    f"→ {last.out_format}"
                )
            self._stack.set_visible_child_name("done")
            if hasattr(self._kai, "animator"):
                # For a conversion that woke Kai from natural sleep, releasing
                # the processing visual closes his mouth as soon as the result
                # arrives. Keep the existing completion-mouth animation for
                # conversions performed while Kai was already awake.
                if not self._conversion_woke_kai:
                    self._kai.animator.trigger_mouth_test(1000)
                self._kai.animator.end_file_processing()
            if hasattr(self._kai, "release_movement"):
                self._kai.release_movement("processing")
            self._schedule_conversion_wake_finish(1_050)
        else:
            # Nenhum com sucesso — mostrar erro
            failed = [op for op in ops if op.status == KaiOperationStatus.FAILED]
            msg = failed[0].error if failed else "Erro desconhecido."
            self._show_error(msg or "Erro desconhecido.")
            if hasattr(self._kai, "animator"):
                self._kai.animator.trigger_rejected(1200)
                self._kai.animator.end_file_processing()
            if hasattr(self._kai, "release_movement"):
                self._kai.release_movement("processing")
            self._schedule_conversion_wake_finish(1_250)

    def _on_operation_error(self, op_id: str, message: str) -> None:
        ops = self._manager.operations
        still_running = any(
            op.status in (KaiOperationStatus.PENDING, KaiOperationStatus.RUNNING)
            for op in ops
        )
        if not still_running:
            self._show_error(message)
            if hasattr(self._kai, "_emit_personality_event"):
                failed = [op for op in ops if op.status == KaiOperationStatus.FAILED]
                succeeded = [op for op in ops if op.status == KaiOperationStatus.DONE]
                self._kai._emit_personality_event(
                    "operation_failure",
                    succeeded=len(succeeded),
                    failed=len(failed),
                )
            if hasattr(self._kai, "animator"):
                self._kai.animator.trigger_rejected(1200)
                self._kai.animator.end_file_processing()
            if hasattr(self._kai, "release_movement"):
                self._kai.release_movement("processing")
            self._schedule_conversion_wake_finish(1_250)

    def _schedule_conversion_wake_finish(self, delay_ms: int) -> None:
        if not self._conversion_woke_kai:
            return
        if self._conversion_wake_source_id:
            GLib.source_remove(self._conversion_wake_source_id)
        self._conversion_wake_source_id = GLib.timeout_add(
            max(1, int(delay_ms)), self._on_conversion_wake_timeout
        )

    def _on_conversion_wake_timeout(self) -> bool:
        self._conversion_wake_source_id = 0
        self._finish_conversion_wake()
        return GLib.SOURCE_REMOVE

    def _finish_conversion_wake(self) -> bool:
        if self._conversion_wake_source_id:
            GLib.source_remove(self._conversion_wake_source_id)
            self._conversion_wake_source_id = 0
        if self._conversion_woke_kai:
            self._conversion_woke_kai = False
            if hasattr(self._kai, "end_conversion_wake"):
                self._kai.end_conversion_wake()
        return GLib.SOURCE_REMOVE

    # ------------------------------------------------------------------
    # Transições de estado
    # ------------------------------------------------------------------

    def _show_idle(self) -> None:
        self._manager.clear_completed()
        self._files = []
        self._stack.set_visible_child_name("idle")
        if hasattr(self._kai, "animator"):
            self._kai.animator.end_file_processing()
        if hasattr(self._kai, "release_movement"):
            self._kai.release_movement("processing")
            self._kai.release_movement("receive")

    def _show_error(self, message: str) -> None:
        self._error_label.set_text(message)
        self._stack.set_visible_child_name("error")
