"""Motores de conversão de ficheiros para o Kai.

Formatos oficiais da Fase 5:
- Imagens (Pillow): PNG, JPEG, WebP, BMP.
- Documentos (LibreOffice headless + pdftotext): PDF, DOCX, ODT, TXT.
- Vídeos (FFmpeg ou GStreamer): MP4, WebM, MKV, AVI.

Garantias:
- Nunca sobrescreve o ficheiro original (usa safe_output_path).
- Valida existência, tamanho > 0 e integridade básica do ficheiro de saída.
- Informa explicitamente ferramentas ausentes sem instalar dependências.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable

from kairos_bar.interface.bar.kai_files import KaiFileType


def _run_cancellable_process(
    command: list[str],
    *,
    timeout: float,
    cancel_event=None,
) -> tuple[subprocess.CompletedProcess, bool]:
    """Run a child process with short polling so UI cancellation is responsive."""
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    started = time.monotonic()
    while True:
        if cancel_event is not None and cancel_event.is_set():
            try:
                process.terminate()
            except OSError:
                pass
            try:
                stdout, stderr = process.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                stdout, stderr = process.communicate()
            return subprocess.CompletedProcess(command, process.returncode, stdout, stderr), True
        remaining = timeout - (time.monotonic() - started)
        if remaining <= 0:
            process.kill()
            stdout, stderr = process.communicate()
            raise subprocess.TimeoutExpired(command, timeout, output=stdout, stderr=stderr)
        try:
            stdout, stderr = process.communicate(timeout=min(0.1, remaining))
            return subprocess.CompletedProcess(command, process.returncode, stdout, stderr), False
        except subprocess.TimeoutExpired:
            continue


# ---------------------------------------------------------------------------
# Resultado de conversão
# ---------------------------------------------------------------------------

@dataclass
class ConversionResult:
    """Resultado de uma operação de conversão."""

    success: bool
    output_path: str | None
    error_message: str | None
    format_in: str
    format_out: str

    @property
    def filename(self) -> str | None:
        if self.output_path:
            return os.path.basename(self.output_path)
        return None


# ---------------------------------------------------------------------------
# Utilitário: caminho de saída único
# ---------------------------------------------------------------------------

def safe_output_path(src_path: str, out_dir: str, out_ext: str) -> str:
    """Constrói um caminho de saída único sem nunca sobrescrever o original."""
    stem = Path(src_path).stem
    ext = out_ext if out_ext.startswith(".") else f".{out_ext}"
    candidate = os.path.join(out_dir, f"{stem}{ext}")
    if not os.path.exists(candidate):
        return candidate
    counter = 1
    while True:
        candidate = os.path.join(out_dir, f"{stem}_{counter}{ext}")
        if not os.path.exists(candidate):
            return candidate
        counter += 1


# ---------------------------------------------------------------------------
# Verificação de ferramentas disponíveis no sistema
# ---------------------------------------------------------------------------

def _pillow_available() -> bool:
    try:
        import PIL.Image  # noqa: F401
        return True
    except ImportError:
        return False


def _svg_available() -> bool:
    """Check the platform-native SVG rasterizer without network access."""
    if sys.platform == "win32":
        try:
            from PySide6.QtSvg import QSvgRenderer  # noqa: F401
            return True
        except ImportError:
            return False
    try:
        import gi
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
        return any(item.get_name().lower() == "svg" for item in GdkPixbuf.Pixbuf.get_formats())
    except (ImportError, ValueError):
        return False


def _load_svg_image(path: str, image_module):
    """Rasterize SVG locally using QtSvg on Windows or GdkPixbuf on Linux."""
    if sys.platform == "win32":
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtSvg import QSvgRenderer

        renderer = QSvgRenderer(path)
        if not renderer.isValid():
            raise ValueError("O ficheiro SVG não é válido ou não pode ser renderizado.")
        size = renderer.defaultSize()
        if size.isEmpty():
            view_box = renderer.viewBoxF()
            width = max(1, round(view_box.width()))
            height = max(1, round(view_box.height()))
        else:
            width, height = size.width(), size.height()
        if width > 4096 or height > 4096 or width * height > 16_777_216:
            raise ValueError("As dimensões do SVG excedem o limite de segurança (4096 px).")
        image = QImage(width, height, QImage.Format.Format_RGBA8888)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        renderer.render(painter)
        painter.end()
        pixels = bytes(image.constBits())[: image.sizeInBytes()]
        return image_module.frombytes(
            "RGBA", (width, height), pixels, "raw", "RGBA", image.bytesPerLine(), 1
        )

    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf

    pixbuf = GdkPixbuf.Pixbuf.new_from_file(path)
    width, height = pixbuf.get_width(), pixbuf.get_height()
    channels = pixbuf.get_n_channels()
    rowstride = pixbuf.get_rowstride()
    mode = "RGBA" if pixbuf.get_has_alpha() else "RGB"
    if channels != len(mode):
        raise ValueError("O renderizador SVG devolveu um formato de pixels inesperado.")
    return image_module.frombytes(
        mode, (width, height), bytes(pixbuf.get_pixels()), "raw", mode, rowstride, 1
    )


def _libreoffice_binary() -> str | None:
    if os.path.exists("/usr/bin/libreoffice"):
        return "/usr/bin/libreoffice"
    return shutil.which("libreoffice") or shutil.which("soffice")


def _pdftotext_binary() -> str | None:
    return shutil.which("pdftotext")


def _ffmpeg_binary() -> str | None:
    return shutil.which("ffmpeg")


@lru_cache(maxsize=1)
def _gstreamer_module():
    """Load GStreamer introspection once; it is an optional video backend."""
    try:
        import gi

        gi.require_version("Gst", "1.0")
        from gi.repository import Gst

        Gst.init(None)
        return Gst
    except (ImportError, ValueError):
        return None


_GSTREAMER_VIDEO_ELEMENTS: dict[str, tuple[str, ...]] = {
    "WEBM": ("webmmux", "vp8enc", "opusenc", "audioconvert", "audioresample"),
    "MKV": ("matroskamux", "x264enc", "h264parse", "avenc_aac", "aacparse"),
    "MP4": ("mp4mux", "x264enc", "h264parse", "avenc_aac", "aacparse"),
}


def _gstreamer_target_available(target: str) -> bool:
    gst = _gstreamer_module()
    if gst is None:
        return False
    required = (
        "uridecodebin", "queue", "videoconvert", "audioconvert",
        "audioresample", "filesink", *_GSTREAMER_VIDEO_ELEMENTS.get(target, ()),
    )
    return all(gst.ElementFactory.find(name) is not None for name in required)


# ---------------------------------------------------------------------------
# Matrizes oficiais de conversão por extensão
# ---------------------------------------------------------------------------

_IMAGE_CONVERSIONS: dict[str, list[str]] = {
    ".png":  ["JPEG", "WEBP", "BMP", "ICO"],
    ".jpg":  ["PNG", "WEBP", "BMP", "ICO"],
    ".jpeg": ["PNG", "WEBP", "BMP", "ICO"],
    ".webp": ["PNG", "JPEG", "BMP", "ICO"],
    ".bmp":  ["PNG", "JPEG", "WEBP", "ICO"],
    ".svg":  ["PNG", "JPEG", "WEBP", "BMP", "ICO"],
}

_DOCUMENT_CONVERSIONS: dict[str, list[str]] = {
    ".docx": ["PDF", "ODT"],
    ".odt":  ["PDF", "DOCX"],
    ".txt":  ["PDF", "DOCX", "ODT"],
    ".pdf":  ["TXT"],  # Apenas extração de texto (sem PDF -> DOCX/ODT)
}

_VIDEO_CONVERSIONS: dict[str, list[str]] = {
    ".mp4":  ["WEBM", "MKV"],
    ".webm": ["MP4"],
    ".mkv":  ["MP4"],
    ".avi":  ["MP4", "MKV"],
}


def get_supported_output_formats(
    extension: str, file_type: KaiFileType
) -> tuple[list[str], str | None]:
    """Devolve (formatos_de_destino_disponiveis, ferramenta_em_falta).

    Só apresenta uma conversão como disponível quando existe um processador
    funcional no sistema.
    """
    ext = extension.lower()
    if file_type == KaiFileType.IMAGE:
        if not _pillow_available():
            return [], "Pillow"
        if ext == ".svg" and not _svg_available():
            return [], "QtSvg (PySide6)" if sys.platform == "win32" else "librsvg (GdkPixbuf SVG loader)"
        return list(_IMAGE_CONVERSIONS.get(ext, [])), None

    if file_type == KaiFileType.DOCUMENT:
        if ext == ".pdf":
            if not _pdftotext_binary():
                return [], "pdftotext (poppler-utils)"
            return list(_DOCUMENT_CONVERSIONS[".pdf"]), None
        if not _libreoffice_binary():
            return [], "LibreOffice"
        return list(_DOCUMENT_CONVERSIONS.get(ext, [])), None

    if file_type == KaiFileType.VIDEO:
        formats = list(_VIDEO_CONVERSIONS.get(ext, []))
        if _ffmpeg_binary():
            return formats, None
        formats = [fmt for fmt in formats if _gstreamer_target_available(fmt)]
        if formats:
            return formats, None
        return [], "FFmpeg ou GStreamer com codecs de vídeo"

    return [], None


# ---------------------------------------------------------------------------
# Conversão de imagens (Pillow)
# ---------------------------------------------------------------------------

class ImageConverter:
    """Converte imagens raster e SVG usando Pillow e o renderizador SVG local."""

    OUTPUT_FORMATS_FOR = _IMAGE_CONVERSIONS

    @staticmethod
    def convert(src_path: str, out_format: str, out_dir: str) -> ConversionResult:
        """Converte uma imagem para o formato especificado e valida a saída."""
        src_ext = Path(src_path).suffix.lower()
        target_fmt = out_format.upper()

        try:
            from PIL import Image  # type: ignore[import]
        except ImportError:
            return ConversionResult(
                success=False,
                output_path=None,
                error_message="A biblioteca Pillow não está instalada.",
                format_in=src_ext,
                format_out=target_fmt,
            )

        out_ext_map = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "BMP": ".bmp", "ICO": ".ico"}
        if target_fmt not in out_ext_map:
            return ConversionResult(
                success=False,
                output_path=None,
                error_message=f"Formato de imagem não suportado: {target_fmt}.",
                format_in=src_ext,
                format_out=target_fmt,
            )

        out_path = safe_output_path(src_path, out_dir, out_ext_map[target_fmt])

        try:
            os.makedirs(out_dir, exist_ok=True)
            source_image = _load_svg_image(src_path, Image) if src_ext == ".svg" else Image.open(src_path)
            with source_image as img:
                img.load()
                save_img = img
                # JPEG e BMP padrão exigem modo sem canal alfa
                if target_fmt in ("JPEG", "BMP") and img.mode in ("RGBA", "P", "LA"):
                    rgba = img.convert("RGBA") if img.mode == "P" else img
                    background = Image.new("RGB", rgba.size, (255, 255, 255))
                    if rgba.mode in ("RGBA", "LA"):
                        background.paste(rgba, mask=rgba.split()[-1])
                    else:
                        background.paste(rgba)
                    save_img = background
                elif target_fmt in ("JPEG", "BMP") and img.mode != "RGB":
                    save_img = img.convert("RGB")

                save_kwargs = {"quality": 92} if target_fmt in ("JPEG", "WEBP") else {}
                if target_fmt == "ICO":
                    rgba = img.convert("RGBA")
                    scale = min(256 / rgba.width, 256 / rgba.height)
                    size = (max(1, round(rgba.width * scale)), max(1, round(rgba.height * scale)))
                    resized = rgba.resize(size, Image.Resampling.LANCZOS)
                    canvas = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
                    canvas.alpha_composite(resized, ((256 - size[0]) // 2, (256 - size[1]) // 2))
                    save_img = canvas
                    save_kwargs["sizes"] = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
                save_img.save(out_path, format=target_fmt, **save_kwargs)

            if not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
                return ConversionResult(
                    success=False,
                    output_path=None,
                    error_message="O ficheiro de saída foi criado mas está vazio.",
                    format_in=src_ext,
                    format_out=target_fmt,
                )

            # Validar integridade da imagem gerada
            with Image.open(out_path) as verify_img:
                verify_img.verify()

            return ConversionResult(
                success=True,
                output_path=out_path,
                error_message=None,
                format_in=src_ext,
                format_out=target_fmt,
            )
        except Exception as exc:  # noqa: BLE001
            if os.path.exists(out_path):
                try:
                    os.unlink(out_path)
                except OSError:
                    pass
            return ConversionResult(
                success=False,
                output_path=None,
                error_message=f"Erro ao converter a imagem: {exc}",
                format_in=src_ext,
                format_out=target_fmt,
            )


# ---------------------------------------------------------------------------
# Conversão de documentos (LibreOffice headless + pdftotext)
# ---------------------------------------------------------------------------

class DocumentConverter:
    """Converte documentos (PDF, DOCX, ODT, TXT) respeitando a matriz oficial."""

    OUTPUT_FORMATS_FOR = _DOCUMENT_CONVERSIONS

    @staticmethod
    def convert(
        src_path: str, out_format: str, out_dir: str, cancel_event=None
    ) -> ConversionResult:
        """Converte um documento para o formato de destino suportado."""
        src_ext = Path(src_path).suffix.lower()
        target_fmt = out_format.upper()

        allowed = _DOCUMENT_CONVERSIONS.get(src_ext, [])
        if target_fmt not in allowed:
            return ConversionResult(
                success=False,
                output_path=None,
                error_message=(
                    f"A conversão de {src_ext.upper()} para {target_fmt} não é suportada."
                ),
                format_in=src_ext,
                format_out=target_fmt,
            )

        try:
            os.makedirs(out_dir, exist_ok=True)
        except OSError as exc:
            return ConversionResult(
                success=False,
                output_path=None,
                error_message=f"Não foi possível criar a pasta de destino: {exc}",
                format_in=src_ext,
                format_out=target_fmt,
            )

        if src_ext == ".pdf" and target_fmt == "TXT":
            return DocumentConverter._pdf_to_txt(src_path, out_dir, cancel_event)

        return DocumentConverter._libreoffice_convert(
            src_path, src_ext, target_fmt, out_dir, cancel_event
        )

    @staticmethod
    def _pdf_to_txt(src_path: str, out_dir: str, cancel_event=None) -> ConversionResult:
        """Extrai texto de um PDF com pdftotext; falha se o PDF não tiver texto."""
        pdftotext = _pdftotext_binary()
        if not pdftotext:
            return ConversionResult(
                success=False,
                output_path=None,
                error_message="A ferramenta pdftotext não está instalada no sistema.",
                format_in=".pdf",
                format_out="TXT",
            )

        out_path = safe_output_path(src_path, out_dir, ".txt")
        try:
            result, cancelled = _run_cancellable_process(
                [pdftotext, "-enc", "UTF-8", src_path, out_path],
                timeout=30,
                cancel_event=cancel_event,
            )
            if cancelled:
                try:
                    os.unlink(out_path)
                except OSError:
                    pass
                return ConversionResult(False, None, "Conversão cancelada.", ".pdf", "TXT")
        except subprocess.TimeoutExpired:
            return ConversionResult(
                success=False,
                output_path=None,
                error_message="A extração de texto do PDF excedeu o tempo limite (30 s).",
                format_in=".pdf",
                format_out="TXT",
            )
        except Exception as exc:  # noqa: BLE001
            return ConversionResult(
                success=False,
                output_path=None,
                error_message=f"Erro ao executar pdftotext: {exc}",
                format_in=".pdf",
                format_out="TXT",
            )

        if result.returncode != 0:
            return ConversionResult(
                success=False,
                output_path=None,
                error_message=f"Falha ao extrair texto do PDF: {result.stderr.strip()}",
                format_in=".pdf",
                format_out="TXT",
            )

        if not os.path.exists(out_path):
            return ConversionResult(
                success=False,
                output_path=None,
                error_message="O ficheiro de texto extraído não foi criado.",
                format_in=".pdf",
                format_out="TXT",
            )

        try:
            content = Path(out_path).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return ConversionResult(
                success=False,
                output_path=None,
                error_message=f"Não foi possível validar o ficheiro extraído: {exc}",
                format_in=".pdf",
                format_out="TXT",
            )

        if not content.strip():
            try:
                os.unlink(out_path)
            except OSError:
                pass
            return ConversionResult(
                success=False,
                output_path=None,
                error_message=(
                    "Este PDF não possui texto extraível "
                    "(pode ser um documento digitalizado ou composto apenas por imagens)."
                ),
                format_in=".pdf",
                format_out="TXT",
            )

        return ConversionResult(
            success=True,
            output_path=out_path,
            error_message=None,
            format_in=".pdf",
            format_out="TXT",
        )

    @staticmethod
    def _libreoffice_convert(
        src_path: str, src_ext: str, target_fmt: str, out_dir: str, cancel_event=None
    ) -> ConversionResult:
        """Executa conversão de documento via LibreOffice headless em perfil isolado."""
        lo_binary = _libreoffice_binary()
        if not lo_binary:
            return ConversionResult(
                success=False,
                output_path=None,
                error_message="O LibreOffice não está instalado ou não foi encontrado.",
                format_in=src_ext,
                format_out=target_fmt,
            )

        out_ext = f".{target_fmt.lower()}"
        final_path = safe_output_path(src_path, out_dir, out_ext)

        # Usar subpasta temporária para o LibreOffice escrever sem colidir com ficheiros existentes
        with tempfile.TemporaryDirectory(prefix="kairos_lo_out_") as lo_out_dir, \
             tempfile.TemporaryDirectory(prefix="kairos_lo_prof_") as profile_dir:
            profile_url = Path(profile_dir).as_uri()
            cmd = [
                lo_binary,
                "--headless",
                "--norestore",
                f"-env:UserInstallation={profile_url}",
                "--convert-to", target_fmt.lower(),
                "--outdir", lo_out_dir,
                src_path,
            ]
            try:
                result, cancelled = _run_cancellable_process(
                    cmd, timeout=60, cancel_event=cancel_event
                )
                if cancelled:
                    return ConversionResult(
                        False, None, "Conversão cancelada.", src_ext, target_fmt
                    )
            except subprocess.TimeoutExpired:
                return ConversionResult(
                    success=False,
                    output_path=None,
                    error_message="O LibreOffice excedeu o tempo limite (60 s).",
                    format_in=src_ext,
                    format_out=target_fmt,
                )
            except Exception as exc:  # noqa: BLE001
                return ConversionResult(
                    success=False,
                    output_path=None,
                    error_message=f"Erro ao executar o LibreOffice: {exc}",
                    format_in=src_ext,
                    format_out=target_fmt,
                )

            if result.returncode != 0:
                err = (result.stderr or result.stdout).strip()
                return ConversionResult(
                    success=False,
                    output_path=None,
                    error_message=f"O LibreOffice terminou com erro (código {result.returncode}): {err}",
                    format_in=src_ext,
                    format_out=target_fmt,
                )

            produced = os.path.join(lo_out_dir, f"{Path(src_path).stem}{out_ext}")
            if not os.path.exists(produced) or os.path.getsize(produced) == 0:
                return ConversionResult(
                    success=False,
                    output_path=None,
                    error_message="O LibreOffice terminou mas o ficheiro de saída está ausente ou vazio.",
                    format_in=src_ext,
                    format_out=target_fmt,
                )

            # Validação de assinatura do ficheiro gerado
            if target_fmt == "PDF":
                with open(produced, "rb") as fh:
                    if not fh.read(4).startswith(b"%PDF"):
                        return ConversionResult(
                            success=False,
                            output_path=None,
                            error_message="O PDF gerado falhou a validação de assinatura.",
                            format_in=src_ext,
                            format_out=target_fmt,
                        )
            elif target_fmt in ("DOCX", "ODT"):
                if not zipfile.is_zipfile(produced):
                    return ConversionResult(
                        success=False,
                        output_path=None,
                        error_message=f"O ficheiro {target_fmt} gerado falhou a validação estrutural.",
                        format_in=src_ext,
                        format_out=target_fmt,
                    )

            shutil.move(produced, final_path)

        return ConversionResult(
            success=True,
            output_path=final_path,
            error_message=None,
            format_in=src_ext,
            format_out=target_fmt,
        )


# ---------------------------------------------------------------------------
# Conversão de vídeo (FFmpeg)
# ---------------------------------------------------------------------------

_VIDEO_CODEC_ARGS: dict[str, list[str]] = {
    "MP4": [
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
    ],
    "MKV": [
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
    ],
    "WEBM": [
        "-c:v", "libvpx-vp9", "-crf", "30", "-b:v", "0",
        "-c:a", "libopus", "-b:a", "128k",
    ],
}


def _convert_video_gstreamer(
    src_path: str,
    target_fmt: str,
    out_path: str,
    progress_cb: Callable[[float], None] | None = None,
    cancel_event=None,
) -> ConversionResult:
    """Transcode one video through GStreamer's decode/encode/mux pipeline."""
    src_ext = Path(src_path).suffix.lower()
    gst = _gstreamer_module()
    if gst is None:
        return ConversionResult(False, None, "As ligações GStreamer para Python não estão disponíveis.", src_ext, target_fmt)

    mux_name, video_encoder, *audio_support = _GSTREAMER_VIDEO_ELEMENTS[target_fmt]
    if target_fmt == "WEBM":
        video_chain = ["queue", "videoconvert", video_encoder]
        audio_chain = ["queue", "audioconvert", "audioresample", audio_support[0]]
    else:
        video_chain = ["queue", "videoconvert", video_encoder, "h264parse"]
        audio_chain = ["queue", "audioconvert", "audioresample", "avenc_aac", "aacparse"]

    pipeline = gst.Pipeline.new("kai-video-transcode")
    source = gst.ElementFactory.make("uridecodebin", "source")
    muxer = gst.ElementFactory.make(mux_name, "muxer")
    sink = gst.ElementFactory.make("filesink", "output")
    if not all((pipeline, source, muxer, sink)):
        return ConversionResult(False, None, "Não foi possível criar o pipeline GStreamer.", src_ext, target_fmt)

    source.set_property("uri", Path(src_path).resolve().as_uri())
    sink.set_property("location", out_path)
    if target_fmt == "MP4" and muxer.find_property("faststart"):
        muxer.set_property("faststart", True)
    for element in (source, muxer, sink):
        pipeline.add(element)
    if not muxer.link(sink):
        return ConversionResult(False, None, "Não foi possível ligar o muxer ao ficheiro de saída.", src_ext, target_fmt)

    linked_streams: set[str] = set()
    branch_errors: list[str] = []

    def add_branch(kind: str, factories: list[str]) -> None:
        elements = []
        for factory_name in factories:
            element = gst.ElementFactory.make(factory_name, None)
            if element is None:
                raise RuntimeError(f"Plugin GStreamer indisponível: {factory_name}")
            if factory_name == "x264enc":
                element.set_property("speed-preset", "veryfast")
                element.set_property("bitrate", 2500)
            elif factory_name == "avenc_aac":
                element.set_property("bitrate", 192000)
            elif factory_name == "opusenc":
                element.set_property("bitrate", 128000)
            elif factory_name == "vp8enc":
                element.set_property("deadline", 1)
                element.set_property("cpu-used", 4)
            pipeline.add(element)
            elements.append(element)
        for current, following in zip(elements, elements[1:]):
            if not current.link(following):
                raise RuntimeError(f"Não foi possível ligar o ramo GStreamer de {kind}.")
        if not elements[-1].link(muxer):
            raise RuntimeError(f"Não foi possível ligar {kind} ao muxer {target_fmt}.")
        sink_pad = elements[0].get_static_pad("sink")
        if sink_pad is None:
            raise RuntimeError(f"O ramo GStreamer de {kind} não tem entrada.")
        linked_streams.add(kind)
        for element in elements:
            if not element.sync_state_with_parent():
                raise RuntimeError(f"Não foi possível iniciar o ramo GStreamer de {kind}.")
        return sink_pad

    def on_pad_added(_source, pad) -> None:
        caps = pad.get_current_caps() or pad.query_caps(None)
        if not caps or caps.get_size() == 0:
            return
        media = caps.get_structure(0).get_name()
        kind = "video" if media.startswith("video/") else "audio" if media.startswith("audio/") else None
        if kind is None or kind in linked_streams:
            return
        try:
            sink_pad = add_branch(kind, video_chain if kind == "video" else audio_chain)
            result = pad.link(sink_pad)
            if result != gst.PadLinkReturn.OK:
                linked_streams.discard(kind)
                branch_errors.append(f"Falha ao ligar a faixa {kind}: {result.value_nick}")
        except Exception as error:  # noqa: BLE001 - callbacks must report through the bus loop
            branch_errors.append(str(error))

    source.connect("pad-added", on_pad_added)
    if pipeline.set_state(gst.State.PLAYING) == gst.StateChangeReturn.FAILURE:
        pipeline.set_state(gst.State.NULL)
        return ConversionResult(False, None, "GStreamer não conseguiu iniciar a conversão deste vídeo.", src_ext, target_fmt)

    bus = pipeline.get_bus()
    terminal = gst.MessageType.ERROR | gst.MessageType.EOS
    duration_ns = 0
    try:
        duration_ok, duration_ns = pipeline.query_duration(gst.Format.TIME)
        if not duration_ok:
            duration_ns = 0
    except (TypeError, AttributeError):
        duration_ns = 0

    failure = None
    last_progress = -1
    try:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                failure = "Conversão cancelada."
                break
            message = bus.timed_pop_filtered(100 * gst.MSECOND, terminal)
            if message is not None:
                if message.type == gst.MessageType.ERROR:
                    error, debug = message.parse_error()
                    failure = f"GStreamer: {error.message}"
                    if debug:
                        failure += f"\n{debug}"
                break
            if progress_cb is not None and duration_ns > 0:
                try:
                    position_ok, position_ns = pipeline.query_position(gst.Format.TIME)
                    if position_ok:
                        fraction = min(0.99, max(0.0, position_ns / duration_ns))
                        percent = int(fraction * 100)
                        if percent != last_progress:
                            progress_cb(fraction)
                            last_progress = percent
                except (TypeError, AttributeError):
                    pass
        if not failure and "video" not in linked_streams:
            failure = branch_errors[-1] if branch_errors else "O ficheiro não contém uma faixa de vídeo descodificável."
        if not failure and (not os.path.isfile(out_path) or os.path.getsize(out_path) == 0):
            failure = "GStreamer terminou sem criar um vídeo de saída válido."
        if not failure:
            with open(out_path, "rb") as output:
                header = output.read(12)
            valid_container = (
                target_fmt in {"WEBM", "MKV"} and header.startswith(b"\x1a\x45\xdf\xa3")
            ) or (target_fmt == "MP4" and len(header) >= 8 and header[4:8] == b"ftyp")
            if not valid_container:
                failure = f"A saída não tem uma assinatura válida de {target_fmt}."
    finally:
        pipeline.set_state(gst.State.NULL)

    if failure:
        try:
            os.unlink(out_path)
        except OSError:
            pass
        return ConversionResult(False, None, failure, src_ext, target_fmt)
    if progress_cb is not None:
        progress_cb(1.0)
    return ConversionResult(True, out_path, None, src_ext, target_fmt)


class VideoConverter:
    """Converte vídeos com FFmpeg ou com os codecs locais de GStreamer."""

    OUTPUT_FORMATS_FOR = _VIDEO_CONVERSIONS

    @staticmethod
    def check_available() -> bool:
        """Verifica se existe pelo menos um backend e um formato de saída."""
        return _ffmpeg_binary() is not None or any(
            _gstreamer_target_available(target) for target in _GSTREAMER_VIDEO_ELEMENTS
        )

    @staticmethod
    def convert(
        src_path: str,
        out_format: str,
        out_dir: str,
        progress_cb: Callable[[float], None] | None = None,
        cancel_event=None,
    ) -> ConversionResult:
        """Converte um vídeo preservando resolução, proporção e áudio."""
        src_ext = Path(src_path).suffix.lower()
        target_fmt = out_format.upper()

        allowed = _VIDEO_CONVERSIONS.get(src_ext, [])
        if target_fmt not in allowed:
            return ConversionResult(
                success=False,
                output_path=None,
                error_message=f"A conversão de {src_ext.upper()} para {target_fmt} não é suportada.",
                format_in=src_ext,
                format_out=target_fmt,
            )

        out_path = safe_output_path(src_path, out_dir, f".{target_fmt.lower()}")
        try:
            os.makedirs(out_dir, exist_ok=True)
        except OSError as exc:
            return ConversionResult(
                success=False,
                output_path=None,
                error_message=f"Não foi possível criar a pasta de destino: {exc}",
                format_in=src_ext,
                format_out=target_fmt,
            )

        ffmpeg = _ffmpeg_binary()
        if not ffmpeg:
            if not _gstreamer_target_available(target_fmt):
                return ConversionResult(
                    success=False,
                    output_path=None,
                    error_message="Não há FFmpeg nem codecs GStreamer suficientes para este formato de saída.",
                    format_in=src_ext,
                    format_out=target_fmt,
                )
            return _convert_video_gstreamer(
                src_path, target_fmt, out_path, progress_cb, cancel_event
            )

        duration_s = _probe_duration(ffmpeg, src_path)
        codec_args = _VIDEO_CODEC_ARGS[target_fmt]
        cmd = [ffmpeg, "-y", "-i", src_path, *codec_args, out_path]

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        except Exception as exc:  # noqa: BLE001
            return ConversionResult(
                success=False,
                output_path=None,
                error_message=f"Não foi possível iniciar o FFmpeg: {exc}",
                format_in=src_ext,
                format_out=target_fmt,
            )

        cancel_watcher = None
        if cancel_event is not None:
            import threading

            def terminate_on_cancel() -> None:
                while proc.poll() is None:
                    if cancel_event.wait(0.1):
                        try:
                            proc.terminate()
                            proc.wait(timeout=3)
                        except Exception:
                            try:
                                proc.kill()
                            except OSError:
                                pass
                        return

            cancel_watcher = threading.Thread(
                target=terminate_on_cancel,
                name="kai-video-cancel",
                daemon=True,
            )
            cancel_watcher.start()

        stderr_lines: list[str] = []
        if proc.stderr:
            for line in proc.stderr:
                stderr_lines.append(line)
                if progress_cb is not None and duration_s > 0 and "time=" in line:
                    elapsed = _parse_ffmpeg_time(line)
                    if elapsed is not None:
                        progress_cb(min(1.0, elapsed / duration_s))

        proc.wait()
        if cancel_watcher is not None:
            cancel_watcher.join(timeout=0.2)

        if cancel_event is not None and cancel_event.is_set():
            if os.path.exists(out_path):
                try:
                    os.unlink(out_path)
                except OSError:
                    pass
            return ConversionResult(
                False, None, "Conversão cancelada.", src_ext, target_fmt
            )

        if proc.returncode != 0:
            if os.path.exists(out_path):
                try:
                    os.unlink(out_path)
                except OSError:
                    pass
            stderr_text = "".join(stderr_lines[-20:]).strip()
            return ConversionResult(
                success=False,
                output_path=None,
                error_message=f"O FFmpeg terminou com erro (código {proc.returncode}):\n{stderr_text}",
                format_in=src_ext,
                format_out=target_fmt,
            )

        if not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
            return ConversionResult(
                success=False,
                output_path=None,
                error_message="O FFmpeg terminou mas o ficheiro de saída não foi criado ou está vazio.",
                format_in=src_ext,
                format_out=target_fmt,
            )

        if progress_cb is not None:
            progress_cb(1.0)

        return ConversionResult(
            success=True,
            output_path=out_path,
            error_message=None,
            format_in=src_ext,
            format_out=target_fmt,
        )


def _probe_duration(ffmpeg: str, path: str) -> float:
    """Obtém a duração do vídeo em segundos usando ffprobe ou FFmpeg."""
    ffprobe = shutil.which("ffprobe")
    tool = ffprobe or ffmpeg
    cmd = [
        tool, "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        path,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        return float(result.stdout.strip())
    except Exception:  # noqa: BLE001
        return 0.0


def _parse_ffmpeg_time(line: str) -> float | None:
    """Extrai o tempo decorrido (em segundos) de uma linha ``time=HH:MM:SS.cc``."""
    match = re.search(r"time=(\d+):(\d+):([\d.]+)", line)
    if not match:
        return None
    return int(match.group(1)) * 3600 + int(match.group(2)) * 60 + float(match.group(3))
