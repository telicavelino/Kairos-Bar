#!/usr/bin/env python3
"""
Executor automatizado para validar os testes GUI (1, 2, 3, 4, 8, 9) em Wayland.
Este ficheiro é TEMPORÁRIO — Fase 3 de testes.
"""

import os
import sys
import time
import cairo
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gtk, Gdk, Gio, GLib

sys.path.insert(0, os.path.dirname(__file__))

import test_01_rendering as t1
import test_02_animation as t2
import test_03_dnd as t3
import test_04_popover as t4
import test_08_async as t8
import test_09_integration as t9


def run_gtk_for(app, actions_fn, timeout_ms=1200):
    """Arranca uma Gtk.Application, agenda ações e fecha automaticamente."""
    errors = []

    def on_activate_wrapper(*args):
        GLib.timeout_add(250, _do_actions)

    def _do_actions():
        try:
            actions_fn(app)
        except Exception as e:
            errors.append(str(e))
        GLib.timeout_add(timeout_ms, lambda: (app.quit(), False)[1])
        return False

    app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
    app.connect("activate", on_activate_wrapper)
    app.run([])
    if errors:
        raise RuntimeError("; ".join(errors))


def check_test1():
    print("\n--- TESTE 1: Rendering GTK4 + Cairo ---")
    # 1a. Offscreen Cairo surface check
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 240, 140)
    ctx = cairo.Context(surf)
    t1.draw_face(ctx, 240, 140, {
        "left_eye": dict(t1.EYE_OPEN),
        "right_eye": dict(t1.EYE_OPEN),
        "mouth": dict(t1.MOUTH_OPEN),
    })
    data = surf.get_data()
    assert any(b != 0 for b in data), "Surface vazia!"
    # 1b. Live GTK4 window check
    app = t1.TestApp()
    def act(a):
        a.on_state_change(None, "mouth")
        a.on_state_change(None, "closed")
        a.on_state_change(None, "happy")
    run_gtk_for(app, act, timeout_ms=400)
    print("[PASS] Teste 1: Cairo rendering offscreen + janela GTK4 em Wayland OK.")


def check_test2():
    print("\n--- TESTE 2: Animações ---")
    app = t2.AnimationTestApp()
    def act(a):
        a.on_btn(None, "mouth")
    run_gtk_for(app, act, timeout_ms=1100)
    fps = app.animator.get_fps()
    frames = app.animator.frame_count
    print(f"[PASS] Teste 2: Frames={frames}, FPS medido={fps:.1f}")
    assert frames >= 20, f"Poucos frames ({frames})"


def check_test3():
    print("\n--- TESTE 3: Drag and Drop (classificação + DropTarget) ---")
    samples = [
        ("/tmp/a.png", "image"),
        ("/tmp/b.jpg", "image"),
        ("/tmp/b2.jpeg", "image"),
        ("/tmp/c.webp", "image"),
        ("/tmp/d.mp4", "video"),
        ("/tmp/e.mkv", "video"),
        ("/tmp/f.webm", "video"),
        ("/tmp/g.mov", "video"),
        ("/tmp/h.pdf", "document"),
        ("/tmp/i.docx", "document"),
        ("/tmp/j.odt", "document"),
        ("/tmp/k.txt", "document"),
        ("/tmp/l.exe", "unknown"),
        ("/tmp/m.py", "unknown"),
        ("/tmp/sem_extensao", "unknown"),
    ]
    for path, expected in samples:
        cat, detail = t3.classify_file(path)
        assert cat == expected, f"{path}: esperado {expected}, obtido {cat} ({detail})"

    app = t3.DnDTestApp()
    def act(a):
        f_png = Gio.File.new_for_path("/tmp/kairos_test_images/sample_alpha.png")
        f_jpg = Gio.File.new_for_path("/tmp/kairos_test_images/sample.jpg")
        f_txt = Gio.File.new_for_path("/tmp/kairos_test_images/invalido.txt")

        # 1 ficheiro via Gdk.FileList deve ser DROP INDIVIDUAL
        a.on_drop_multi(None, Gdk.FileList.new_from_list([f_png]), 10, 10)
        # 1 ficheiro via Gio.File deve ser DROP INDIVIDUAL
        a.on_drop(None, f_txt, 10, 10)
        # 2 ficheiros via Gdk.FileList deve ser DROP MÚLTIPLO preservando ordem
        a.on_drop_multi(None, Gdk.FileList.new_from_list([f_jpg, f_txt]), 10, 10)

        buf_text = a.log_buffer.get_text(
            a.log_buffer.get_start_iter(), a.log_buffer.get_end_iter(), False
        )
        assert "DROP MÚLTIPLO: 1 ficheiros" not in buf_text, "1 ficheiro rotulado como DROP MÚLTIPLO!"
        assert "DROP INDIVIDUAL" in buf_text, "Falta rótulo DROP INDIVIDUAL"
        assert "DROP MÚLTIPLO: 2 ficheiros" in buf_text, "Falta rótulo DROP MÚLTIPLO: 2 ficheiros"
    run_gtk_for(app, act, timeout_ms=400)
    assert len(app.results) == 4
    assert [os.path.basename(r["path"]) for r in app.results] == [
        "sample_alpha.png", "invalido.txt", "sample.jpg", "invalido.txt"
    ], f"Ordem incorreta: {app.results}"
    backend = Gdk.Display.get_default().__gtype__.name
    print(f"[PASS] Teste 3: {len(samples)} tipos classificados, DROP INDIVIDUAL/MÚLTIPLO e ordem OK ({backend}).")


def check_test4():
    print("\n--- TESTE 4: Gtk.Popover Integrado ---")
    app = t4.PopoverTestApp()
    def act(a):
        a.popover.popup()
        assert a.popover.get_visible(), "Popover não ficou visível"
        a.on_toggle_pos(Gtk.Button())
        assert a.popover.get_position() == Gtk.PositionType.TOP
        a.popover.popdown()
    run_gtk_for(app, act, timeout_ms=400)
    print("[PASS] Teste 4: Popover ancorado, popup/popdown e TOP/BOTTOM OK.")


def check_test8():
    print("\n--- TESTE 8: Async + GTK ---")
    app = t8.AsyncTestApp()
    def act(a):
        a.on_start(None)
        GLib.timeout_add(350, lambda: (a.on_cancel(None), False)[1])
    run_gtk_for(app, act, timeout_ms=900)
    assert not (app.worker and app.worker.is_alive()), "Thread não terminou após cancelamento"
    print("[PASS] Teste 8: Threading + GLib.idle_add + cancelamento limpo OK.")


def check_test9():
    print("\n--- TESTE 9: Fluxo Completo Integrado ---")
    src = "/tmp/kairos_test_images/sample_alpha.png"
    assert os.path.exists(src), "Executa test_05_images.py primeiro para gerar sample_alpha.png"
    app = t9.PetIntegrationPrototype()
    def act(a):
        f = Gio.File.new_for_path(src)
        a.on_drop(None, f, 10, 10)
        assert a.popover.get_visible(), "Popover não abriu após drop compatível"
        assert a.target_mouth == 1.0, "Boca não abriu para ficheiro compatível"
        a.on_convert(None)
    run_gtk_for(app, act, timeout_ms=1000)
    out_file = "/tmp/kairos_test_out/sample_alpha_converted.png"
    assert os.path.isfile(out_file), f"Ficheiro convertido não encontrado: {out_file}"
    print(f"[PASS] Teste 9: Fluxo completo DnD -> Animação -> Popover -> Conversão OK ({out_file}).")


if __name__ == "__main__":
    print(f"Sessão Wayland/X11: XDG_SESSION_TYPE={os.environ.get('XDG_SESSION_TYPE')}")
    check_test1()
    check_test2()
    check_test3()
    check_test4()
    check_test8()
    check_test9()
    print("\nTODOS OS TESTES AUTOMATIZADOS PASSARAM!")
