#!/usr/bin/env python3
"""
TESTE 4 — Popover Integrado
=============================
Objetivo: confirmar que Gtk.Popover ancorado a um widget dentro
de uma barra funciona sem janelas independentes, posiciona-se
corretamente e sobrevive a redimensionamento/orientação.

Este ficheiro é TEMPORÁRIO — Fase 3 de testes.
Não altera nenhum ficheiro existente do Kairos Bar.

Execução:
    python3 kairos_bar/tests_fase3/test_04_popover.py
"""

import sys
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk


class PopoverTestApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="pt.kairos.test.popover")

    def do_activate(self):
        win = Gtk.ApplicationWindow(application=self, title="Teste 4 — Popover na Barra")
        win.set_default_size(640, 72)
        win.set_decorated(False)  # Simula barra sem moldura

        bar_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        bar_box.set_margin_top(8)
        bar_box.set_margin_bottom(8)
        bar_box.set_margin_start(16)
        bar_box.set_margin_end(16)
        win.set_child(bar_box)

        title_lbl = Gtk.Label()
        title_lbl.set_markup("<b>Kairos Bar (Simulação)</b>")
        title_lbl.set_hexpand(True)
        title_lbl.set_halign(Gtk.Align.START)
        bar_box.append(title_lbl)

        # Botão que representa o widget do Pestinha
        self.pet_btn = Gtk.MenuButton(label="🐾 Pestinha (Clica)")
        bar_box.append(self.pet_btn)

        # Popover ancorado ao pet_btn
        self.popover = Gtk.Popover()
        self.popover.set_autohide(True)
        self.popover.set_position(Gtk.PositionType.BOTTOM)
        self.pet_btn.set_popover(self.popover)

        pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        pop_box.set_margin_top(12)
        pop_box.set_margin_bottom(12)
        pop_box.set_margin_start(12)
        pop_box.set_margin_end(12)
        pop_box.set_size_request(320, -1)
        self.popover.set_child(pop_box)

        pop_title = Gtk.Label()
        pop_title.set_markup("<b>Conversor do Pestinha</b>")
        pop_title.set_halign(Gtk.Align.START)
        pop_box.append(pop_title)

        # 1. Caixa de texto com diretório de destino
        dir_lbl = Gtk.Label(label="Diretório de destino:")
        dir_lbl.set_halign(Gtk.Align.START)
        pop_box.append(dir_lbl)

        self.dir_entry = Gtk.Entry()
        self.dir_entry.set_text("/tmp/kairos_test")
        pop_box.append(self.dir_entry)

        # 2. Opções de conversão
        fmt_lbl = Gtk.Label(label="Formato de saída:")
        fmt_lbl.set_halign(Gtk.Align.START)
        pop_box.append(fmt_lbl)

        self.fmt_combo = Gtk.DropDown.new_from_strings(["PNG", "JPG", "WEBP"])
        pop_box.append(self.fmt_combo)

        # 3. Stack de estado (Preparação -> Progresso -> Concluído)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        pop_box.append(self.stack)

        # Página 1: Confirmar
        confirm_btn = Gtk.Button(label="Confirmar e Converter")
        confirm_btn.add_css_class("suggested-action")
        confirm_btn.connect("clicked", lambda b: self.stack.set_visible_child_name("progress"))
        self.stack.add_named(confirm_btn, "ready")

        # Página 2: Progresso
        prog_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.pbar = Gtk.ProgressBar()
        self.pbar.set_fraction(0.65)
        self.pbar.set_show_text(True)
        self.pbar.set_text("A converter... 65%")
        prog_box.append(self.pbar)
        done_sim_btn = Gtk.Button(label="(Simular conclusão)")
        done_sim_btn.connect("clicked", lambda b: self.stack.set_visible_child_name("done"))
        prog_box.append(done_sim_btn)
        self.stack.add_named(prog_box, "progress")

        # Página 3: Concluído
        done_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        done_lbl = Gtk.Label(label="✅ Concluído!")
        done_lbl.set_hexpand(True)
        reset_btn = Gtk.Button(label="Novo")
        reset_btn.connect("clicked", lambda b: self.stack.set_visible_child_name("ready"))
        done_box.append(done_lbl)
        done_box.append(reset_btn)
        self.stack.add_named(done_box, "done")

        # Alternar posição TOP/BOTTOM para testar orientação da barra
        pos_btn = Gtk.Button(label="Posição: BOTTOM")
        pos_btn.connect("clicked", self.on_toggle_pos)
        bar_box.append(pos_btn)

        close_btn = Gtk.Button(label="Fechar")
        close_btn.connect("clicked", lambda b: win.close())
        bar_box.append(close_btn)

        win.present()
        print("[TESTE 4] Barra simulada aberta com Gtk.Popover ancorado.")

    def on_toggle_pos(self, btn):
        if self.popover.get_position() == Gtk.PositionType.BOTTOM:
            self.popover.set_position(Gtk.PositionType.TOP)
            btn.set_label("Posição: TOP")
        else:
            self.popover.set_position(Gtk.PositionType.BOTTOM)
            btn.set_label("Posição: BOTTOM")


if __name__ == "__main__":
    print("=" * 60)
    print("FASE 3 — TESTE 4: Gtk.Popover Integrado")
    print("=" * 60)
    app = PopoverTestApp()
    sys.exit(app.run(sys.argv))
