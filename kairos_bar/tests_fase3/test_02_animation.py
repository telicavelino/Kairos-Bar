#!/usr/bin/env python3
"""
TESTE 2 — Animações GTK 4 + Cairo
====================================
Objetivo: confirmar que conseguimos animar o rosto suavemente
usando GLib.timeout_add e interpolação (lerp) entre estados.

Testa:
- Piscar dos olhos (blink automático)
- Fechar/abrir olhos manualmente
- Abrir/fechar boca
- Transição suave entre expressões (lerp por frame)
- Comparação GLib.timeout_add vs add_tick_callback

Este ficheiro é TEMPORÁRIO — Fase 3 de testes.
Não altera nenhum ficheiro existente do Kairos Bar.

Execução:
    python3 kairos_bar/tests_fase3/test_02_animation.py
"""

import sys
import math
import time
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib
import cairo


# ---------------------------------------------------------------------------
# Primitivas de desenho (reutilizadas do Teste 1)
# ---------------------------------------------------------------------------
def lerp(a, b, t):
    return a + (b - a) * t


def lerp_eye(a, b, t):
    return {k: lerp(a[k], b[k], t) for k in a}


def lerp_mouth(a, b, t):
    return {k: lerp(a[k], b[k], t) for k in a}


EYE_OPEN   = dict(w=22, h=18, inner=0.0, outer=0.0, smile=0.0, dy=0)
EYE_CLOSED = dict(w=22, h=1,  inner=0.0, outer=0.0, smile=0.0, dy=4)
EYE_HAPPY  = dict(w=22, h=12, inner=0.0, outer=0.5, smile=0.5, dy=0)
MOUTH_CLOSED = dict(w=30, h=2,  open_=0.0)
MOUTH_OPEN   = dict(w=34, h=14, open_=1.0)


def rounded_rect(ctx, x, y, w, h, r):
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r,     r, -math.pi/2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi/2)
    ctx.arc(x + r,     y + h - r, r, math.pi/2, math.pi)
    ctx.arc(x + r,     y + r,     r, math.pi, 3*math.pi/2)
    ctx.close_path()


def draw_eye_shape(ctx, cx, cy, shape):
    w = shape["w"]
    h = max(shape["h"], 0.5)
    dy = shape["dy"]

    ctx.save()
    ctx.translate(cx, cy + dy)
    ctx.scale(w / 2, h / 2)
    ctx.arc(0, 0, 1, 0, 2 * math.pi)
    ctx.restore()
    ctx.set_source_rgb(1, 1, 1)
    ctx.fill_preserve()
    ctx.set_source_rgb(0.1, 0.1, 0.15)
    ctx.set_line_width(1.5)
    ctx.stroke()

    # Íris + pupila (simplificado para velocidade)
    iris_r = min(w, h) * 0.38
    ctx.arc(cx, cy + dy, iris_r, 0, 2 * math.pi)
    ctx.set_source_rgb(0.2, 0.5, 0.9)
    ctx.fill()

    pupil_r = iris_r * 0.55
    ctx.arc(cx, cy + dy, pupil_r, 0, 2 * math.pi)
    ctx.set_source_rgb(0.05, 0.05, 0.05)
    ctx.fill()


def draw_mouth_shape(ctx, cx, cy, mouth):
    w = mouth["w"]
    h_val = max(mouth["h"], 0.5)
    open_ = mouth["open_"]

    ctx.save()
    if open_ < 0.1:
        ctx.move_to(cx - w/2, cy)
        ctx.curve_to(cx - w/4, cy + 4, cx + w/4, cy + 4, cx + w/2, cy)
        ctx.set_source_rgb(0.15, 0.1, 0.12)
        ctx.set_line_width(2.5)
        ctx.stroke()
    else:
        ctx.save()
        ctx.translate(cx, cy + h_val * 0.1)
        ctx.scale(w / 2, h_val / 2)
        ctx.arc(0, 0, 1, 0, 2 * math.pi)
        ctx.restore()
        ctx.set_source_rgb(0.08, 0.04, 0.06)
        ctx.fill_preserve()
        ctx.set_source_rgb(0.15, 0.1, 0.12)
        ctx.set_line_width(1.5)
        ctx.stroke()
    ctx.restore()


def draw_face(ctx, w, h, left_eye, right_eye, mouth):
    body_w, body_h = 110, 85
    bx = (w - body_w) / 2
    by = (h - body_h) / 2

    rounded_rect(ctx, bx, by, body_w, body_h, 18)
    ctx.set_source_rgb(0.96, 0.88, 0.76)
    ctx.fill_preserve()
    ctx.set_source_rgb(0.6, 0.45, 0.3)
    ctx.set_line_width(2)
    ctx.stroke()

    face_cx = w / 2
    face_cy = h / 2
    eye_y = face_cy - 8
    draw_eye_shape(ctx, face_cx - 20, eye_y, left_eye)
    draw_eye_shape(ctx, face_cx + 20, eye_y, right_eye)
    draw_mouth_shape(ctx, face_cx, face_cy + 18, mouth)


# ---------------------------------------------------------------------------
# Motor de animação
# ---------------------------------------------------------------------------
class FaceAnimator:
    """
    Interpola suavemente entre estados de rosto.
    Usa lerp com factor 0.18 por frame (60 FPS ≈ 16ms).
    Equivalente ao lerp_shape do Pestinha.
    """
    LERP_SPEED = 0.18

    def __init__(self):
        self.current_left  = dict(EYE_OPEN)
        self.current_right = dict(EYE_OPEN)
        self.current_mouth = dict(MOUTH_CLOSED)

        self.target_left   = dict(EYE_OPEN)
        self.target_right  = dict(EYE_OPEN)
        self.target_mouth  = dict(MOUTH_CLOSED)

        # Blink automático
        self._blink_countdown = 180   # frames até próximo piscar
        self._blink_phase = 0         # 0=aberto, 1=fechando, 2=abrindo
        self._blink_frame = 0
        self._is_blinking = False

        self.frame_count = 0
        self.frame_times = []

    def set_target(self, left=None, right=None, mouth=None):
        if left:
            self.target_left = dict(left)
        if right:
            self.target_right = dict(right)
        if mouth:
            self.target_mouth = dict(mouth)

    def tick(self):
        """Avança um frame. Retorna True se houve mudança visual."""
        t = self.LERP_SPEED
        changed = False

        def step_eye(cur, tgt):
            nonlocal changed
            new = lerp_eye(cur, tgt, t)
            if any(abs(new[k] - cur[k]) > 0.01 for k in cur):
                changed = True
            return new

        def step_mouth(cur, tgt):
            nonlocal changed
            new = lerp_mouth(cur, tgt, t)
            if any(abs(new[k] - cur[k]) > 0.01 for k in cur):
                changed = True
            return new

        # Blink automático
        self._blink_countdown -= 1
        if self._blink_countdown <= 0 and not self._is_blinking:
            self._is_blinking = True
            self._blink_frame = 0
            self._blink_phase = 1

        if self._is_blinking:
            self._blink_frame += 1
            if self._blink_phase == 1:   # fechando
                close_progress = min(self._blink_frame / 5, 1.0)
                blink_eye = lerp_eye(EYE_OPEN, EYE_CLOSED, close_progress)
                self.target_left = dict(blink_eye)
                self.target_right = dict(blink_eye)
                if self._blink_frame >= 5:
                    self._blink_phase = 2
                    self._blink_frame = 0
            elif self._blink_phase == 2:  # abrindo
                open_progress = min(self._blink_frame / 5, 1.0)
                blink_eye = lerp_eye(EYE_CLOSED, EYE_OPEN, open_progress)
                self.target_left = dict(blink_eye)
                self.target_right = dict(blink_eye)
                if self._blink_frame >= 5:
                    self._is_blinking = False
                    self._blink_countdown = 150 + (self.frame_count % 90)

        self.current_left  = step_eye(self.current_left, self.target_left)
        self.current_right = step_eye(self.current_right, self.target_right)
        self.current_mouth = step_mouth(self.current_mouth, self.target_mouth)

        self.frame_count += 1
        now = time.monotonic()
        self.frame_times.append(now)
        # Mantém só os últimos 60 timestamps para calcular FPS
        if len(self.frame_times) > 60:
            self.frame_times.pop(0)

        return True  # sempre redesenha durante animação

    def get_fps(self):
        if len(self.frame_times) < 2:
            return 0.0
        elapsed = self.frame_times[-1] - self.frame_times[0]
        if elapsed <= 0:
            return 0.0
        return (len(self.frame_times) - 1) / elapsed


# ---------------------------------------------------------------------------
# Aplicação de teste
# ---------------------------------------------------------------------------
class AnimationTestApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="pt.kairos.test.animation")
        self.animator = FaceAnimator()
        self._timer_id = None

    def do_activate(self):
        win = Gtk.ApplicationWindow(application=self, title="Teste 2 — Animações")
        win.set_default_size(360, 280)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        vbox.set_margin_top(10)
        vbox.set_margin_bottom(10)
        vbox.set_margin_start(10)
        vbox.set_margin_end(10)
        win.set_child(vbox)

        lbl = Gtk.Label()
        lbl.set_markup("<b>FASE 3 — Teste 2: Animações (piscar automático + lerp)</b>")
        vbox.append(lbl)

        drawing = Gtk.DrawingArea()
        drawing.set_size_request(240, 140)
        drawing.set_hexpand(True)
        drawing.set_vexpand(True)
        drawing.set_draw_func(self.on_draw, None)
        self.drawing = drawing
        vbox.append(drawing)

        # Botões
        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        btn_box.set_halign(Gtk.Align.CENTER)
        vbox.append(btn_box)

        for txt, act in [
            ("Normal", "normal"),
            ("Fechar olhos", "close"),
            ("Abrir boca", "mouth"),
            ("Feliz", "happy"),
        ]:
            b = Gtk.Button(label=txt)
            b.connect("clicked", self.on_btn, act)
            btn_box.append(b)

        self.fps_label = Gtk.Label(label="FPS: —")
        vbox.append(self.fps_label)

        self.status_label = Gtk.Label(
            label="✅ Animação ativa — piscar automático a cada ~3s"
        )
        vbox.append(self.status_label)

        # Timer a 60 FPS usando GLib.timeout_add
        self._timer_id = GLib.timeout_add(16, self.on_tick)
        print("[TESTE 2] Animação iniciada a ~60 FPS via GLib.timeout_add(16)")

        win.connect("close-request", self.on_close)
        win.present()

    def on_tick(self):
        self.animator.tick()
        self.drawing.queue_draw()
        fps = self.animator.get_fps()
        self.fps_label.set_text(f"FPS: {fps:.1f} | Frames: {self.animator.frame_count}")
        return True  # continua

    def on_draw(self, area, ctx, w, h, data):
        ctx.set_source_rgb(0.92, 0.92, 0.95)
        ctx.rectangle(0, 0, w, h)
        ctx.fill()
        draw_face(ctx, w, h,
                  self.animator.current_left,
                  self.animator.current_right,
                  self.animator.current_mouth)

    def on_btn(self, btn, action):
        a = self.animator
        if action == "normal":
            a.set_target(left=EYE_OPEN, right=EYE_OPEN, mouth=MOUTH_CLOSED)
            self.status_label.set_text("Estado: normal (piscar automático ativo)")
        elif action == "close":
            a.set_target(left=EYE_CLOSED, right=EYE_CLOSED, mouth=MOUTH_CLOSED)
            self.status_label.set_text("Estado: olhos fechados (ficheiro incompatível)")
        elif action == "mouth":
            a.set_target(left=EYE_OPEN, right=EYE_OPEN, mouth=MOUTH_OPEN)
            self.status_label.set_text("Estado: boca aberta (ficheiro compatível!)")
        elif action == "happy":
            a.set_target(left=EYE_HAPPY, right=EYE_HAPPY, mouth=MOUTH_OPEN)
            self.status_label.set_text("Estado: feliz")

    def on_close(self, win):
        if self._timer_id:
            GLib.source_remove(self._timer_id)
        fps = self.animator.get_fps()
        print(f"[TESTE 2] Encerrado. FPS médio: {fps:.1f} | Total frames: {self.animator.frame_count}")
        return False


if __name__ == "__main__":
    import os
    print("=" * 60)
    print("FASE 3 — TESTE 2: Animações GTK4 + Cairo + GLib.timeout_add")
    print("=" * 60)
    print(f"XDG_SESSION_TYPE: {os.environ.get('XDG_SESSION_TYPE', 'não definido')}")
    app = AnimationTestApp()
    sys.exit(app.run(sys.argv))
