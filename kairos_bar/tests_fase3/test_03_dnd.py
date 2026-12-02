#!/usr/bin/env python3
"""
TESTE 3 — Drag and Drop com Gtk.DropTarget
============================================
Objetivo: confirmar que conseguimos arrastar ficheiros externos
para dentro de um widget GTK 4 usando Gtk.DropTarget.

Testa:
- Imagens: PNG, JPG, WEBP
- Vídeos: MP4, MKV, WEBM, MOV
- Documentos: PDF, DOCX, ODT, TXT
- Ficheiros incompatíveis
- Ficheiros sem extensão
- Múltiplos ficheiros numa operação
- Wayland vs X11: get_path() pode retornar None em Wayland com portal

Este ficheiro é TEMPORÁRIO — Fase 3 de testes.
Não altera nenhum ficheiro existente do Kairos Bar.

Execução:
    python3 kairos_bar/tests_fase3/test_03_dnd.py
"""

import sys
import os
import mimetypes
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gtk, Gdk, Gio, GLib


# ---------------------------------------------------------------------------
# Classificação de ficheiros (equivalente ao que o Pestinha fará)
# ---------------------------------------------------------------------------
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff", ".tif"}
VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".wmv", ".m4v"}
DOC_EXTS   = {".pdf", ".docx", ".doc", ".odt", ".ods", ".odp", ".txt", ".rtf", ".csv"}

IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp", "image/bmp", "image/gif", "image/tiff"}
VIDEO_MIMES = {"video/mp4", "video/x-matroska", "video/webm", "video/quicktime",
               "video/x-msvideo", "video/x-flv"}
DOC_MIMES   = {"application/pdf",
               "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
               "application/msword",
               "application/vnd.oasis.opendocument.text",
               "text/plain", "text/csv"}


def classify_file(path):
    """
    Classifica um ficheiro em: 'image', 'video', 'document', 'unknown'.
    Separa explicitamente extensão e MIME type para evitar confusão.
    """
    if not path:
        return "unknown", "ext=(nenhuma), mime=(sem path)"

    ext = os.path.splitext(path)[1].lower()
    mime, _ = mimetypes.guess_type(path)
    ext_label = ext if ext else "(nenhuma)"
    mime_label = mime if mime else "(desconhecido)"
    detail = f"ext={ext_label}, mime={mime_label}"

    if ext in IMAGE_EXTS:
        return "image", detail
    if ext in VIDEO_EXTS:
        return "video", detail
    if ext in DOC_EXTS:
        return "document", detail

    # Sem extensão: recorre apenas ao MIME type
    if not ext and mime:
        if mime in IMAGE_MIMES or mime.startswith("image/"):
            return "image", detail
        if mime in VIDEO_MIMES or mime.startswith("video/"):
            return "video", detail
        if mime in DOC_MIMES or mime == "text/plain":
            return "document", detail

    return "unknown", detail


def compat_color(category):
    """Cor para feedback visual."""
    return {
        "image":    "#2ecc71",   # verde
        "video":    "#3498db",   # azul
        "document": "#f39c12",   # laranja
        "unknown":  "#e74c3c",   # vermelho
    }.get(category, "#aaa")


# ---------------------------------------------------------------------------
# Aplicação de teste
# ---------------------------------------------------------------------------
class DnDTestApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="pt.kairos.test.dnd")
        self.results = []

    def do_activate(self):
        win = Gtk.ApplicationWindow(application=self, title="Teste 3 — Drag and Drop")
        win.set_default_size(540, 480)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        vbox.set_margin_top(12)
        vbox.set_margin_bottom(12)
        vbox.set_margin_start(12)
        vbox.set_margin_end(12)
        win.set_child(vbox)

        lbl = Gtk.Label()
        lbl.set_markup("<b>FASE 3 — Teste 3: Drag and Drop (Gtk.DropTarget)</b>")
        vbox.append(lbl)

        display = Gdk.Display.get_default()
        backend_name = display.__gtype__.name if display else "desconhecido"
        session_type = os.environ.get("XDG_SESSION_TYPE", "não definido")
        gdk_backend = os.environ.get("GDK_BACKEND") or "(não definido)"

        session_info = (
            f"Tipo de sessão (XDG_SESSION_TYPE): {session_type}  |  "
            f"Backend efetivo (GDK): {backend_name}  |  "
            f"GDK_BACKEND: {gdk_backend}"
        )
        vbox.append(Gtk.Label(label=session_info))

        # Zona de Drop principal
        drop_frame = Gtk.Frame(label="Zona de Drop")
        vbox.append(drop_frame)

        drop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        drop_box.set_margin_top(8)
        drop_box.set_margin_bottom(8)
        drop_box.set_margin_start(8)
        drop_box.set_margin_end(8)
        drop_frame.set_child(drop_box)

        # Label de status do drop
        self.drop_label = Gtk.Label(label="⬇ Arrasta ficheiros para aqui")
        self.drop_label.set_size_request(-1, 80)
        self.drop_label.set_wrap(True)
        drop_box.append(self.drop_label)

        self.category_label = Gtk.Label(label="")
        drop_box.append(self.category_label)

        # Configurar DropTarget
        # Aceita Gio.File (ficheiros externos via DnD)
        drop_target = Gtk.DropTarget.new(Gio.File, Gdk.DragAction.COPY)
        drop_target.connect("drop", self.on_drop)
        drop_target.connect("enter", self.on_enter)
        drop_target.connect("leave", self.on_leave)
        drop_target.connect("motion", self.on_motion)
        drop_box.add_controller(drop_target)

        # Também testar com GdkFileList (múltiplos ficheiros)
        multi_drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        multi_drop.connect("drop", self.on_drop_multi)
        drop_box.add_controller(multi_drop)

        # Log de resultados
        log_frame = Gtk.Frame(label="Log de testes")
        log_frame.set_vexpand(True)
        vbox.append(log_frame)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        log_frame.set_child(scroll)

        self.log_view = Gtk.TextView()
        self.log_view.set_editable(False)
        self.log_view.set_monospace(True)
        self.log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        scroll.set_child(self.log_view)
        self.log_buffer = self.log_view.get_buffer()

        self.log("Sistema iniciado. Aguardando drops...")
        self.log(f"Tipo de sessão (XDG_SESSION_TYPE): {session_type}")
        self.log(f"Backend efetivo (GDK): {backend_name}")
        self.log(f"GDK_BACKEND: {gdk_backend}")
        self.log("Tipos suportados: Gio.File + Gdk.FileList")

        # Botão limpar
        clear_btn = Gtk.Button(label="Limpar log")
        clear_btn.connect("clicked", lambda b: self.log_buffer.set_text(""))
        vbox.append(clear_btn)

        win.present()
        print("[TESTE 3] Janela aberta. Aguardando drops de ficheiros...")

    def log(self, msg):
        end = self.log_buffer.get_end_iter()
        self.log_buffer.insert(end, msg + "\n")
        # Auto-scroll
        adj = self.log_view.get_vadjustment()
        if adj:
            adj.set_value(adj.get_upper())
        print(f"[DnD] {msg}")

    def on_enter(self, target, x, y):
        self.drop_label.set_text("📂 Larga o ficheiro!")
        return Gdk.DragAction.COPY

    def on_leave(self, target):
        self.drop_label.set_text("⬇ Arrasta ficheiros para aqui")

    def on_motion(self, target, x, y):
        return Gdk.DragAction.COPY

    def _resolve_file_path(self, gfile):
        path = gfile.get_path()
        uri = gfile.get_uri()
        if path is None and uri and uri.startswith("file://"):
            from urllib.parse import unquote
            path = unquote(uri[7:])
            self.log(f"⚠ Fallback URI → Path: {path}")
        return path, uri

    def _handle_files(self, files):
        """Processa 1 ficheiro (DROP INDIVIDUAL) ou 2+ ficheiros (DROP MÚLTIPLO)."""
        if not files:
            self.log("⚠ Drop vazio (0 ficheiros).")
            return

        if len(files) == 1:
            self.log("\n── DROP INDIVIDUAL ──")
            path, uri = self._resolve_file_path(files[0])
            self.log(f"URI: {uri}")
            self.log(f"Path: {path}")
            if not path:
                self.log("❌ Não foi possível obter o path do ficheiro.")
                return

            cat, detail = classify_file(path)
            basename = os.path.basename(path)
            size = os.path.getsize(path) if os.path.exists(path) else -1
            size_str = f"{size:,} bytes" if size >= 0 else "N/A"
            symbol = {"image": "🖼", "video": "🎬", "document": "📄"}.get(cat, "❓")

            self.log(f"Ficheiro: {basename}")
            self.log(f"Categoria: {symbol} {cat.upper()} ({detail})")
            self.log(f"Tamanho: {size_str}")

            if cat == "unknown":
                self.log("→ Resultado: INCOMPATÍVEL — Pestinha fecha os olhos")
                self.drop_label.set_markup(
                    f"<span color='#e74c3c'>❌ Incompatível: {basename}</span>"
                )
            else:
                self.log("→ Resultado: COMPATÍVEL — Pestinha abre a boca + popover")
                self.drop_label.set_markup(
                    f"<span color='{compat_color(cat)}'>"
                    f"✅ {symbol} {cat.upper()}: {basename}</span>"
                )

            self.results.append({"path": path, "cat": cat, "detail": detail})
            return

        # 2 ou mais ficheiros
        self.log(f"\n── DROP MÚLTIPLO: {len(files)} ficheiros ──")
        compat_count = 0
        for idx, gfile in enumerate(files, 1):
            path, uri = self._resolve_file_path(gfile)
            cat, detail = classify_file(path)
            basename = os.path.basename(path or uri or "?")
            symbol = {"image": "🖼", "video": "🎬", "document": "📄"}.get(cat, "❓")
            status = "COMPATÍVEL" if cat != "unknown" else "INCOMPATÍVEL"
            if cat != "unknown":
                compat_count += 1
            self.log(
                f"  [{idx}/{len(files)}] {basename} → {symbol} {cat.upper()} ({detail}) [{status}]"
            )
            if path:
                self.results.append({"path": path, "cat": cat, "detail": detail})

        self.drop_label.set_markup(
            f"<span color='#2ecc71'>📦 DROP MÚLTIPLO: {len(files)} ficheiros "
            f"({compat_count} compatíveis)</span>"
        )
        self.log(
            f"→ Receção múltipla preservou {len(files)} ficheiros na ordem original. "
            "(Conversão múltipla não implementada nesta fase.)"
        )

    def on_drop(self, target, value, x, y):
        """Drop de ficheiro único (Gio.File)."""
        try:
            self._handle_files([value])
        except Exception as e:
            self.log(f"❌ ERRO: {e}")
            import traceback
            self.log(traceback.format_exc())
        return True

    def on_drop_multi(self, target, value, x, y):
        """Drop via Gdk.FileList (1 ou múltiplos ficheiros)."""
        try:
            self._handle_files(list(value.get_files()))
        except Exception as e:
            self.log(f"❌ ERRO multi-drop: {e}")
            import traceback
            self.log(traceback.format_exc())
        return True


if __name__ == "__main__":
    print("=" * 60)
    print("FASE 3 — TESTE 3: Drag and Drop com Gtk.DropTarget")
    print("=" * 60)
    print(f"XDG_SESSION_TYPE: {os.environ.get('XDG_SESSION_TYPE', 'não definido')}")
    print(f"WAYLAND_DISPLAY: {os.environ.get('WAYLAND_DISPLAY', 'N/A')}")

    app = DnDTestApp()
    sys.exit(app.run(sys.argv))
