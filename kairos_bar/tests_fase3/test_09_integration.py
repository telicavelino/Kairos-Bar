#!/usr/bin/env python3
"""
TESTE 9 — Fluxo Completo Integrado (Protótipo Isolado)
=======================================================
Objetivo: validar o fluxo fim-a-fim numa janela simulando a Kairos Bar:
1. Drag & Drop no widget Cairo do Pestinha
2. Deteção de tipo (imagem/vídeo/documento vs incompatível)
3. Animação de reação (abrir boca se compatível, fechar olhos se não)
4. Abertura de Gtk.Popover ancorado no widget
5. Conversão real de imagem (Pillow) em thread com progresso e conclusão

Este ficheiro é TEMPORÁRIO — Fase 3 de testes.
Não altera nenhum ficheiro existente do Kairos Bar.

Execução:
    python3 kairos_bar/tests_fase3/test_09_integration.py
"""

import os
import sys
import math
import mimetypes
import threading
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gtk, Gdk, Gio, GLib
from PIL import Image


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov"}
DOC_EXTS = {".pdf", ".docx", ".odt", ".txt"}


def classify_file(path):
    if not path:
        return "unknown"
    ext = os.path.splitext(path)[1].lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in DOC_EXTS:
        return "document"
    mime, _ = mimetypes.guess_type(path)
    if mime and mime.startswith("image/"):
        return "image"
    return "unknown"


class PetIntegrationPrototype(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="pt.kairos.test.integration")
        self.eye_open = 1.0
        self.mouth_open = 0.0
        self.target_eye = 1.0
        self.target_mouth = 0.0
        self.current_file = None
        self.current_category = None
        self.timer_id = None

    def do_activate(self):
        win = Gtk.ApplicationWindow(application=self, title="Teste 9 — Fluxo Integrado")
        win.set_default_size(520, 76)

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        bar.set_margin_top(6)
        bar.set_margin_bottom(6)
        bar.set_margin_start(12)
        bar.set_margin_end(12)
        win.set_child(bar)

        self.info_lbl = Gtk.Label(label="Arrasta uma imagem/vídeo/doc para o Pestinha →")
        self.info_lbl.set_hexpand(True)
        self.info_lbl.set_halign(Gtk.Align.START)
        bar.append(self.info_lbl)

        # Widget do Pestinha (DrawingArea com DropTarget + Popover)
        self.pet_box = Gtk.Box()
        bar.append(self.pet_box)

        self.drawing = Gtk.DrawingArea()
        self.drawing.set_size_request(64, 54)
        self.drawing.set_draw_func(self.on_draw, None)
        self.pet_box.append(self.drawing)

        drop = Gtk.DropTarget.new(Gio.File, Gdk.DragAction.COPY)
        drop.connect("enter", self.on_drag_enter)
        drop.connect("leave", self.on_drag_leave)
        drop.connect("drop", self.on_drop)
        self.drawing.add_controller(drop)

        # Popover ancorado ao widget do Pestinha
        self.popover = Gtk.Popover()
        self.popover.set_parent(self.pet_box)
        self.popover.set_autohide(True)
        self.popover.set_position(Gtk.PositionType.BOTTOM)

        pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        pop_box.set_margin_top(10)
        pop_box.set_margin_bottom(10)
        pop_box.set_margin_start(10)
        pop_box.set_margin_end(10)
        pop_box.set_size_request(300, -1)
        self.popover.set_child(pop_box)

        self.pop_file_lbl = Gtk.Label(label="Ficheiro: —")
        self.pop_file_lbl.set_halign(Gtk.Align.START)
        self.pop_file_lbl.set_ellipsize(3)  # END
        pop_box.append(self.pop_file_lbl)

        self.dir_entry = Gtk.Entry()
        self.dir_entry.set_text("/tmp/kairos_test_out")
        pop_box.append(self.dir_entry)

        self.fmt_dropdown = Gtk.DropDown.new_from_strings(["PNG", "JPG", "WEBP", "BMP"])
        pop_box.append(self.fmt_dropdown)

        self.stack = Gtk.Stack()
        pop_box.append(self.stack)

        self.convert_btn = Gtk.Button(label="Converter")
        self.convert_btn.add_css_class("suggested-action")
        self.convert_btn.connect("clicked", self.on_convert)
        self.stack.add_named(self.convert_btn, "ready")

        self.pbar = Gtk.ProgressBar()
        self.pbar.set_show_text(True)
        self.stack.add_named(self.pbar, "progress")

        done_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.done_lbl = Gtk.Label(label="✅ Guardado!")
        self.done_lbl.set_hexpand(True)
        done_box.append(self.done_lbl)
        self.stack.add_named(done_box, "done")

        self.timer_id = GLib.timeout_add(16, self.on_tick)
        win.connect("close-request", self.on_close)
        win.present()

    def on_tick(self):
        self.eye_open += (self.target_eye - self.eye_open) * 0.2
        self.mouth_open += (self.target_mouth - self.mouth_open) * 0.2
        self.drawing.queue_draw()
        return True

    def on_draw(self, area, ctx, w, h, data):
        # Corpo compacto para caber na barra
        ctx.set_source_rgb(0.95, 0.87, 0.74)
        ctx.rectangle(4, 4, w - 8, h - 8)
        ctx.fill_preserve()
        ctx.set_source_rgb(0.4, 0.3, 0.2)
        ctx.set_line_width(2)
        ctx.stroke()

        # Olhos
        eye_h = max(1.0, 8.0 * self.eye_open)
        for ex in (w * 0.35, w * 0.65):
            ctx.save()
            ctx.translate(ex, h * 0.4)
            ctx.scale(5.0, eye_h / 2.0)
            ctx.arc(0, 0, 1, 0, 2 * math.pi)
            ctx.restore()
            ctx.set_source_rgb(0.1, 0.1, 0.15)
            ctx.fill()

        # Boca
        ctx.save()
        if self.mouth_open < 0.1:
            ctx.move_to(w * 0.35, h * 0.7)
            ctx.line_to(w * 0.65, h * 0.7)
            ctx.set_source_rgb(0.15, 0.1, 0.1)
            ctx.set_line_width(2)
            ctx.stroke()
        else:
            ctx.translate(w * 0.5, h * 0.7)
            ctx.scale(9.0, max(1.5, 6.0 * self.mouth_open))
            ctx.arc(0, 0, 1, 0, 2 * math.pi)
            ctx.restore()
            ctx.save()
            ctx.set_source_rgb(0.1, 0.05, 0.08)
            ctx.fill()
        ctx.restore()

    def on_drag_enter(self, target, x, y):
        self.target_mouth = 0.6
        return Gdk.DragAction.COPY

    def on_drag_leave(self, target):
        self.target_mouth = 0.0

    def on_drop(self, target, value, x, y):
        path = value.get_path()
        cat = classify_file(path)
        self.current_file = path
        self.current_category = cat

        if cat == "unknown":
            self.target_eye = 0.05
            self.target_mouth = 0.0
            self.info_lbl.set_text(f"❌ Incompatível: {os.path.basename(path or '?')}")
            return True

        self.target_eye = 1.0
        self.target_mouth = 1.0
        self.info_lbl.set_text(f"✅ {cat.upper()}: {os.path.basename(path)}")
        self.pop_file_lbl.set_text(f"Ficheiro: {os.path.basename(path)} ({cat})")
        self.stack.set_visible_child_name("ready")
        self.popover.popup()
        return True

    def on_convert(self, btn):
        if not self.current_file:
            return
        self.stack.set_visible_child_name("progress")
        self.pbar.set_fraction(0.2)
        out_dir = self.dir_entry.get_text().strip() or "/tmp/kairos_test_out"
        fmt_item = self.fmt_dropdown.get_selected_item()
        fmt = fmt_item.get_string() if fmt_item else "PNG"

        threading.Thread(
            target=self._convert_worker,
            args=(self.current_file, out_dir, fmt),
            daemon=True,
        ).start()

    def _convert_worker(self, src, out_dir, fmt):
        try:
            os.makedirs(out_dir, exist_ok=True)
            base = os.path.splitext(os.path.basename(src))[0]
            dst = os.path.join(out_dir, f"{base}_converted.{fmt.lower()}")
            if self.current_category == "image":
                with Image.open(src) as img:
                    save_fmt = "JPEG" if fmt == "JPG" else fmt
                    out_img = img.convert("RGB") if save_fmt in ("JPEG", "BMP") else img
                    out_img.save(dst, save_fmt)
            GLib.idle_add(self._on_done, True, dst)
        except Exception as e:
            GLib.idle_add(self._on_done, False, str(e))

    def _on_done(self, ok, msg):
        if ok:
            self.pbar.set_fraction(1.0)
            self.done_lbl.set_text(f"✅ {os.path.basename(msg)}")
            self.stack.set_visible_child_name("done")
            self.target_mouth = 0.0
        else:
            self.info_lbl.set_text(f"Erro: {msg}")
            self.stack.set_visible_child_name("ready")
        return False

    def on_close(self, win):
        if self.timer_id:
            GLib.source_remove(self.timer_id)
        return False


if __name__ == "__main__":
    app = PetIntegrationPrototype()
    sys.exit(app.run(sys.argv))
