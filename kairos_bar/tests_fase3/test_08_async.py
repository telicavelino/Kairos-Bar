#!/usr/bin/env python3
"""
TESTE 8 — Integração Async + GTK (threading + GLib.idle_add)
=============================================================
Objetivo: confirmar que trabalho em segundo plano atualiza uma
Gtk.ProgressBar sem bloquear a UI e suporta cancelamento limpo.

Este ficheiro é TEMPORÁRIO — Fase 3 de testes.
Não altera nenhum ficheiro existente do Kairos Bar.

Execução:
    python3 kairos_bar/tests_fase3/test_08_async.py
"""

import sys
import threading
import time
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib


class AsyncTestApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="pt.kairos.test.async")
        self.cancel_event = threading.Event()
        self.worker = None

    def do_activate(self):
        win = Gtk.ApplicationWindow(application=self, title="Teste 8 — Async + GTK")
        win.set_default_size(380, 200)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        vbox.set_margin_top(14)
        vbox.set_margin_bottom(14)
        vbox.set_margin_start(14)
        vbox.set_margin_end(14)
        win.set_child(vbox)

        lbl = Gtk.Label()
        lbl.set_markup("<b>FASE 3 — Teste 8: Threading + GLib.idle_add</b>")
        vbox.append(lbl)

        self.pbar = Gtk.ProgressBar()
        self.pbar.set_show_text(True)
        vbox.append(self.pbar)

        self.status_lbl = Gtk.Label(label="Pronto.")
        vbox.append(self.status_lbl)

        # Botão para testar que a UI continua responsiva durante a tarefa
        self.clicks = 0
        ping_btn = Gtk.Button(label="Testar responsividade UI (0)")
        ping_btn.connect("clicked", self.on_ping)
        vbox.append(ping_btn)

        ctl_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        ctl_box.set_halign(Gtk.Align.CENTER)
        vbox.append(ctl_box)

        self.start_btn = Gtk.Button(label="Iniciar (5s)")
        self.start_btn.connect("clicked", self.on_start)
        ctl_box.append(self.start_btn)

        self.cancel_btn = Gtk.Button(label="Cancelar")
        self.cancel_btn.set_sensitive(False)
        self.cancel_btn.connect("clicked", self.on_cancel)
        ctl_box.append(self.cancel_btn)

        win.connect("close-request", self.on_close)
        win.present()

    def on_ping(self, btn):
        self.clicks += 1
        btn.set_label(f"Testar responsividade UI ({self.clicks})")

    def on_start(self, btn):
        self.cancel_event.clear()
        self.start_btn.set_sensitive(False)
        self.cancel_btn.set_sensitive(True)
        self.status_lbl.set_text("A executar em background...")
        self.worker = threading.Thread(target=self._run_work, daemon=True)
        self.worker.start()

    def on_cancel(self, btn):
        self.cancel_event.set()
        self.status_lbl.set_text("A cancelar...")

    def _run_work(self):
        steps = 50
        for i in range(1, steps + 1):
            if self.cancel_event.is_set():
                GLib.idle_add(self._on_finished, True)
                return
            time.sleep(0.1)
            GLib.idle_add(self.pbar.set_fraction, i / steps)
        GLib.idle_add(self._on_finished, False)

    def _on_finished(self, cancelled):
        self.start_btn.set_sensitive(True)
        self.cancel_btn.set_sensitive(False)
        if cancelled:
            self.status_lbl.set_text("Cancelado pelo utilizador.")
            self.pbar.set_fraction(0.0)
        else:
            self.status_lbl.set_text("✅ Tarefa concluída sem bloquear UI!")
        return False

    def on_close(self, win):
        self.cancel_event.set()
        if self.worker and self.worker.is_alive():
            self.worker.join(timeout=1.0)
        return False


if __name__ == "__main__":
    app = AsyncTestApp()
    sys.exit(app.run(sys.argv))
