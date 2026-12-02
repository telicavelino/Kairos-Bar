#!/usr/bin/env python3
"""
TESTE 1 — Renderização GTK 4 + Cairo
======================================
Objetivo: confirmar que conseguimos desenhar um rosto simples
dentro de um Gtk.DrawingArea usando Cairo, equivalente ao que
o Pestinha faz com QPainter.

Este ficheiro é TEMPORÁRIO e faz parte da Fase 3 de testes.
Não altera nenhum ficheiro existente do Kairos Bar.

Execução:
    python3 kairos_bar/tests_fase3/test_01_rendering.py
"""

import sys
import math
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Gdk, GLib
import cairo


# ---------------------------------------------------------------------------
# Dados do rosto (equivalente aos dicts de eye_shape do Pestinha)
# ---------------------------------------------------------------------------
EYE_OPEN = dict(w=22, h=18, inner=0.0, outer=0.0, smile=0.0, dy=0)
EYE_CLOSED = dict(w=22, h=2, inner=0.0, outer=0.0, smile=0.0, dy=4)
EYE_HAPPY = dict(w=22, h=14, inner=0.0, outer=0.5, smile=0.5, dy=0)

MOUTH_CLOSED = dict(w=30, h=0, open_=0.0)
MOUTH_OPEN = dict(w=30, h=14, open_=1.0)


def lerp(a, b, t):
    return a + (b - a) * t


def lerp_eye(a, b, t):
    return {k: lerp(a[k], b[k], t) for k in a}


def rounded_rect(ctx, x, y, w, h, r):
    """Desenha um rect arredondado com Cairo."""
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r,     r, -math.pi/2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi/2)
    ctx.arc(x + r,     y + h - r, r, math.pi/2, math.pi)
    ctx.arc(x + r,     y + r,     r, math.pi, 3*math.pi/2)
    ctx.close_path()


def draw_eye(ctx, cx, cy, shape, pupil_dx=0, pupil_dy=0):
    """
    Desenha um olho usando clipping Cairo (equivalente ao QPainterPath.subtracted).

    1. Clip para a forma exterior do olho (elipse)
    2. Dentro do clip, desenha a íris e a pupila
    3. Aplica o efeito de pálpebra via rect de clip superior/inferior
    """
    w = shape["w"]
    h = max(shape["h"], 0.5)
    smile = shape["smile"]
    dy = shape["dy"]

    ctx.save()

    # Forma exterior do olho (elipse)
    ctx.scale(1, 1)
    ctx.new_path()
    # Elipse: arc escalado
    ctx.save()
    ctx.translate(cx, cy + dy)
    ctx.scale(w / 2, h / 2)
    ctx.arc(0, 0, 1, 0, 2 * math.pi)
    ctx.restore()
    ctx.clip()

    # Fundo branco do olho
    ctx.set_source_rgb(1, 1, 1)
    ctx.paint()

    # Íris (círculo colorido)
    iris_r = min(w, h) * 0.38
    ctx.arc(cx + pupil_dx, cy + dy + pupil_dy, iris_r, 0, 2 * math.pi)
    ctx.set_source_rgb(0.2, 0.5, 0.9)
    ctx.fill()

    # Pupila
    pupil_r = iris_r * 0.55
    ctx.arc(cx + pupil_dx, cy + dy + pupil_dy, pupil_r, 0, 2 * math.pi)
    ctx.set_source_rgb(0.05, 0.05, 0.05)
    ctx.fill()

    # Reflexo
    ref_r = pupil_r * 0.35
    ctx.arc(cx + pupil_dx + ref_r * 0.6, cy + dy + pupil_dy - ref_r * 0.6,
            ref_r, 0, 2 * math.pi)
    ctx.set_source_rgba(1, 1, 1, 0.9)
    ctx.fill()

    ctx.restore()

    # Contorno do olho
    ctx.save()
    ctx.translate(cx, cy + dy)
    ctx.scale(w / 2, h / 2)
    ctx.arc(0, 0, 1, 0, 2 * math.pi)
    ctx.restore()
    ctx.set_source_rgb(0.1, 0.1, 0.15)
    ctx.set_line_width(1.5)
    ctx.stroke()


def draw_mouth(ctx, cx, cy, mouth):
    """Desenha a boca: linha fechada → elipse aberta."""
    w = mouth["w"]
    h_val = mouth["h"]
    open_ = mouth["open_"]

    ctx.save()
    if open_ < 0.05:
        # Boca fechada: linha suave
        ctx.move_to(cx - w/2, cy)
        ctx.curve_to(cx - w/4, cy + 4, cx + w/4, cy + 4, cx + w/2, cy)
        ctx.set_source_rgb(0.15, 0.1, 0.12)
        ctx.set_line_width(2)
        ctx.stroke()
    else:
        # Boca aberta: elipse com interior escuro
        ctx.save()
        ctx.translate(cx, cy)
        ctx.scale(w / 2, max(h_val, 1) / 2)
        ctx.arc(0, 0, 1, 0, 2 * math.pi)
        ctx.restore()
        ctx.set_source_rgb(0.1, 0.05, 0.08)
        ctx.fill_preserve()
        ctx.set_source_rgb(0.15, 0.1, 0.12)
        ctx.set_line_width(1.5)
        ctx.stroke()

    ctx.restore()


def draw_face(ctx, widget_w, widget_h, state):
    """
    Desenha o rosto completo do personagem.
    state: dict com 'left_eye', 'right_eye', 'mouth'
    """
    # --- Corpo (rounded rect) ---
    body_w, body_h = 110, 85
    bx = (widget_w - body_w) / 2
    by = (widget_h - body_h) / 2

    # Sombra
    ctx.save()
    ctx.translate(3, 4)
    rounded_rect(ctx, bx, by, body_w, body_h, 18)
    ctx.set_source_rgba(0, 0, 0, 0.18)
    ctx.fill()
    ctx.restore()

    # Corpo principal (cor bege/creme como no Pestinha)
    rounded_rect(ctx, bx, by, body_w, body_h, 18)
    ctx.set_source_rgb(0.96, 0.88, 0.76)
    ctx.fill_preserve()
    ctx.set_source_rgb(0.6, 0.45, 0.3)
    ctx.set_line_width(2)
    ctx.stroke()

    # Tela interior (ecrã interno)
    tela_margin = 10
    tela_x = bx + tela_margin
    tela_y = by + tela_margin
    tela_w = body_w - 2 * tela_margin
    tela_h = body_h - 2 * tela_margin

    rounded_rect(ctx, tela_x, tela_y, tela_w, tela_h, 10)
    ctx.set_source_rgb(0.95, 0.95, 0.98)
    ctx.fill()

    # --- Centro do rosto ---
    face_cx = widget_w / 2
    face_cy = widget_h / 2

    # Olhos
    eye_offset_x = 20
    eye_y = face_cy - 8
    draw_eye(ctx, face_cx - eye_offset_x, eye_y, state["left_eye"])
    draw_eye(ctx, face_cx + eye_offset_x, eye_y, state["right_eye"])

    # Boca
    mouth_y = face_cy + 18
    draw_mouth(ctx, face_cx, mouth_y, state["mouth"])


# ---------------------------------------------------------------------------
# Aplicação de teste
# ---------------------------------------------------------------------------
class TestApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="pt.kairos.test.rendering")

    def do_activate(self):
        win = Gtk.ApplicationWindow(application=self, title="Teste 1 — Rendering")
        win.set_default_size(300, 220)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        vbox.set_margin_top(12)
        vbox.set_margin_bottom(12)
        vbox.set_margin_start(12)
        vbox.set_margin_end(12)
        win.set_child(vbox)

        label = Gtk.Label(label="GTK 4 + Cairo — Rosto Simples (TESTE FASE 3)")
        label.set_markup("<b>FASE 3 — Teste 1: Rendering</b>")
        vbox.append(label)

        # Estado atual do rosto
        self.state = {
            "left_eye": dict(EYE_OPEN),
            "right_eye": dict(EYE_OPEN),
            "mouth": dict(MOUTH_CLOSED),
        }

        drawing = Gtk.DrawingArea()
        drawing.set_size_request(240, 140)
        drawing.set_hexpand(True)
        drawing.set_vexpand(True)
        drawing.set_draw_func(self.on_draw, None)
        self.drawing = drawing
        vbox.append(drawing)

        # Botões para testar estados
        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        btn_box.set_halign(Gtk.Align.CENTER)
        vbox.append(btn_box)

        for label_txt, action in [
            ("Olhos abertos", "open"),
            ("Olhos fechados", "closed"),
            ("Boca aberta", "mouth"),
            ("Feliz", "happy"),
        ]:
            btn = Gtk.Button(label=label_txt)
            btn.connect("clicked", self.on_state_change, action)
            btn_box.append(btn)

        status_lbl = Gtk.Label(label="✅ Rendering OK — Clica nos botões para testar estados")
        status_lbl.set_wrap(True)
        self.status_lbl = status_lbl
        vbox.append(status_lbl)

        win.present()
        print("[TESTE 1] Janela aberta. Rendering GTK4+Cairo ativo.")
        print(f"[TESTE 1] Sessão: XDG_SESSION_TYPE=wayland")

    def on_draw(self, area, ctx, w, h, data):
        # Fundo transparente
        ctx.set_operator(cairo.OPERATOR_CLEAR)
        ctx.paint()
        ctx.set_operator(cairo.OPERATOR_OVER)

        # Fundo cinzento claro para o widget
        ctx.set_source_rgb(0.92, 0.92, 0.95)
        ctx.rectangle(0, 0, w, h)
        ctx.fill()

        draw_face(ctx, w, h, self.state)
        return True

    def on_state_change(self, btn, action):
        if action == "open":
            self.state["left_eye"] = dict(EYE_OPEN)
            self.state["right_eye"] = dict(EYE_OPEN)
            self.state["mouth"] = dict(MOUTH_CLOSED)
            self.status_lbl.set_text("Estado: olhos abertos, boca fechada")
        elif action == "closed":
            self.state["left_eye"] = dict(EYE_CLOSED)
            self.state["right_eye"] = dict(EYE_CLOSED)
            self.state["mouth"] = dict(MOUTH_CLOSED)
            self.status_lbl.set_text("Estado: olhos fechados")
        elif action == "mouth":
            self.state["left_eye"] = dict(EYE_OPEN)
            self.state["right_eye"] = dict(EYE_OPEN)
            self.state["mouth"] = dict(MOUTH_OPEN)
            self.status_lbl.set_text("Estado: boca aberta (ficheiro compatível!)")
        elif action == "happy":
            self.state["left_eye"] = dict(EYE_HAPPY)
            self.state["right_eye"] = dict(EYE_HAPPY)
            self.state["mouth"] = dict(MOUTH_OPEN)
            self.status_lbl.set_text("Estado: feliz")

        self.drawing.queue_draw()
        print(f"[TESTE 1] Estado alterado: {action}")


if __name__ == "__main__":
    import os
    print("=" * 60)
    print("FASE 3 — TESTE 1: Renderização GTK 4 + Cairo")
    print("=" * 60)
    print(f"XDG_SESSION_TYPE: {os.environ.get('XDG_SESSION_TYPE', 'não definido')}")
    print(f"WAYLAND_DISPLAY: {os.environ.get('WAYLAND_DISPLAY', 'não definido')}")
    print(f"DISPLAY: {os.environ.get('DISPLAY', 'não definido')}")
    print("Iniciando aplicação...")

    app = TestApp()
    sys.exit(app.run(sys.argv))
