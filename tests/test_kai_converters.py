"""Testes unitários para kai_converters — todas as conversões oficiais da Fase 5."""

import os
import shutil
import tempfile
import sys
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image  # type: ignore[import]

from kairos_bar.interface.bar.kai_converters import (
    ConversionResult,
    DocumentConverter,
    ImageConverter,
    VideoConverter,
    safe_output_path,
    _run_cancellable_process,
)


def _create_image(path: str, fmt: str) -> None:
    img = Image.new("RGBA", (8, 8), color=(29, 185, 84, 200))
    if fmt in ("JPEG", "BMP"):
        img = img.convert("RGB")
    img.save(path, format=fmt)


class TestCancellableProcess(unittest.TestCase):
    def test_cancellable_process_terminates_child_promptly(self):
        cancel_event = threading.Event()
        timer = threading.Timer(0.15, cancel_event.set)
        timer.start()
        started = time.monotonic()
        try:
            result, cancelled = _run_cancellable_process(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                timeout=5,
                cancel_event=cancel_event,
            )
        finally:
            timer.cancel()
        self.assertTrue(cancelled)
        self.assertIsNotNone(result.returncode)
        self.assertLess(time.monotonic() - started, 3.0)


class TestSafeOutputPath(unittest.TestCase):
    def test_collision_adds_suffix_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as out_dir:
            first = safe_output_path("/tmp/foto.png", out_dir, ".jpg")
            Path(first).touch()
            second = safe_output_path("/tmp/foto.png", out_dir, ".jpg")
            self.assertNotEqual(first, second)
            self.assertTrue(os.path.basename(second).startswith("foto_"))


class TestImageConversions(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp()
        self.out_dir = os.path.join(self.tmp_dir, "out")

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_all_four_image_formats_cross_conversions(self):
        sources = {
            ".png": ("PNG", ["JPEG", "WEBP", "BMP"]),
            ".jpg": ("JPEG", ["PNG", "WEBP", "BMP"]),
            ".webp": ("WEBP", ["PNG", "JPEG", "BMP"]),
            ".bmp": ("BMP", ["PNG", "JPEG", "WEBP"]),
        }
        for ext, (pil_fmt, targets) in sources.items():
            src = os.path.join(self.tmp_dir, f"img{ext}")
            _create_image(src, pil_fmt)
            for target in targets:
                res = ImageConverter.convert(src, target, self.out_dir)
                self.assertTrue(res.success, msg=f"{ext}->{target}: {res.error_message}")
                self.assertIsNotNone(res.output_path)
                self.assertTrue(os.path.exists(res.output_path or ""))
                self.assertGreater(os.path.getsize(res.output_path or ""), 0)

    def test_svg_converts_to_png_and_ico_when_native_renderer_is_available(self):
        from kairos_bar.interface.bar.kai_converters import _svg_available
        if not _svg_available():
            self.skipTest("No local SVG renderer is installed")
        source = os.path.join(self.tmp_dir, "kai.svg")
        Path(source).write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32">'
            '<rect width="32" height="32" fill="#1DB954"/></svg>',
            encoding="utf-8",
        )
        for target in ("PNG", "ICO"):
            result = ImageConverter.convert(source, target, self.out_dir)
            self.assertTrue(result.success, msg=f"SVG->{target}: {result.error_message}")
            with Image.open(result.output_path) as converted:
                converted.verify()

    def test_raster_image_can_be_converted_to_ico(self):
        source = os.path.join(self.tmp_dir, "kai.png")
        _create_image(source, "PNG")
        result = ImageConverter.convert(source, "ICO", self.out_dir)
        self.assertTrue(result.success, msg=result.error_message)
        with Image.open(result.output_path) as converted:
            self.assertEqual(converted.format, "ICO")

    def test_invalid_image_input_fails_gracefully(self):
        bad = os.path.join(self.tmp_dir, "corrupt.png")
        Path(bad).write_bytes(b"not an image")
        res = ImageConverter.convert(bad, "JPEG", self.out_dir)
        self.assertFalse(res.success)
        self.assertIsNotNone(res.error_message)


class TestDocumentConversions(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp()
        self.out_dir = os.path.join(self.tmp_dir, "out")
        self.txt_path = os.path.join(self.tmp_dir, "doc.txt")
        Path(self.txt_path).write_text("Kairos Bar Documento de Teste.", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_txt_docx_odt_pdf_official_conversions(self):
        if not (os.path.exists("/usr/bin/libreoffice") or shutil.which("libreoffice")):
            self.skipTest("LibreOffice não instalado")

        # 1. TXT -> PDF, DOCX, ODT
        for fmt in ("PDF", "DOCX", "ODT"):
            res = DocumentConverter.convert(self.txt_path, fmt, self.out_dir)
            self.assertTrue(res.success, msg=f"TXT->{fmt}: {res.error_message}")
            self.assertTrue(os.path.exists(res.output_path or ""))
            self.assertGreater(os.path.getsize(res.output_path or ""), 0)

        docx_src = os.path.join(self.out_dir, "doc.docx")
        odt_src = os.path.join(self.out_dir, "doc.odt")
        pdf_src = os.path.join(self.out_dir, "doc.pdf")
        self.assertTrue(zipfile.is_zipfile(docx_src))
        self.assertTrue(zipfile.is_zipfile(odt_src))

        # 2. DOCX -> PDF, ODT
        d2 = os.path.join(self.tmp_dir, "d2")
        for fmt in ("PDF", "ODT"):
            res = DocumentConverter.convert(docx_src, fmt, d2)
            self.assertTrue(res.success, msg=f"DOCX->{fmt}: {res.error_message}")

        # 3. ODT -> PDF, DOCX
        d3 = os.path.join(self.tmp_dir, "d3")
        for fmt in ("PDF", "DOCX"):
            res = DocumentConverter.convert(odt_src, fmt, d3)
            self.assertTrue(res.success, msg=f"ODT->{fmt}: {res.error_message}")

        # 4. PDF -> TXT (com texto extraível)
        if shutil.which("pdftotext"):
            res = DocumentConverter.convert(pdf_src, "TXT", d3)
            self.assertTrue(res.success, msg=f"PDF->TXT: {res.error_message}")
            extracted = Path(res.output_path or "").read_text(encoding="utf-8")
            self.assertIn("Kairos Bar", extracted)

    def test_pdf_to_docx_and_odt_explicitly_rejected(self):
        pdf = os.path.join(self.tmp_dir, "a.pdf")
        Path(pdf).write_bytes(b"%PDF-1.4\n")
        for forbidden in ("DOCX", "ODT"):
            res = DocumentConverter.convert(pdf, forbidden, self.out_dir)
            self.assertFalse(res.success)
            self.assertIn("não é suportada", res.error_message or "")

    def test_pdf_without_extractable_text_fails_gracefully(self):
        if not shutil.which("pdftotext"):
            self.skipTest("pdftotext não instalado")
        # Criar um PDF de imagem pura (sem texto) com Pillow
        img_pdf = os.path.join(self.tmp_dir, "scan.pdf")
        Image.new("RGB", (20, 20), color=(255, 255, 255)).save(img_pdf, "PDF")
        res = DocumentConverter.convert(img_pdf, "TXT", self.out_dir)
        self.assertFalse(res.success)
        self.assertIn("texto extraível", res.error_message or "")


class TestVideoConversions(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    @patch("kairos_bar.interface.bar.kai_converters._gstreamer_target_available", return_value=False)
    @patch("kairos_bar.interface.bar.kai_converters._ffmpeg_binary", return_value=None)
    def test_unavailable_without_video_backend(self, _ff, _gst):
        self.assertFalse(VideoConverter.check_available())
        res = VideoConverter.convert("/tmp/v.mp4", "WEBM", self.tmp_dir)
        self.assertFalse(res.success)
        self.assertIn("FFmpeg", res.error_message or "")

    def test_unsupported_video_pair_rejected(self):
        res = VideoConverter.convert("/tmp/v.webm", "AVI", self.tmp_dir)
        self.assertFalse(res.success)
        self.assertIn("não é suportada", res.error_message or "")

    @patch("kairos_bar.interface.bar.kai_converters._probe_duration", return_value=10.0)
    @patch("kairos_bar.interface.bar.kai_converters._ffmpeg_binary", return_value="/usr/bin/ffmpeg")
    @patch("kairos_bar.interface.bar.kai_converters.subprocess.Popen")
    def test_video_conversion_command_and_progress(self, mock_popen, _ff, _dur):
        # Simular execução bem-sucedida do FFmpeg criando o ficheiro de saída
        def fake_popen(cmd, **_kwargs):
            out_file = cmd[-1]
            Path(out_file).write_bytes(b"\x1a\x45\xdf\xa3" + b"\x00" * 64)
            proc = MagicMock()
            proc.stderr = iter(["frame= 10 time=00:00:05.00 bitrate=100kbits/s\n"])
            proc.returncode = 0
            proc.wait.return_value = 0
            return proc

        mock_popen.side_effect = fake_popen
        progress_values = []
        res = VideoConverter.convert(
            "/tmp/video.mp4", "WEBM", self.tmp_dir, progress_cb=progress_values.append
        )
        self.assertTrue(res.success, msg=res.error_message)
        self.assertTrue(any(0.4 < p <= 1.0 for p in progress_values))
        cmd_used = mock_popen.call_args[0][0]
        self.assertIn("libvpx-vp9", cmd_used)
        self.assertIn("libopus", cmd_used)


class TestConversionResult(unittest.TestCase):
    def test_filename_property(self):
        r = ConversionResult(True, "/tmp/out.webp", None, ".png", "WEBP")
        self.assertEqual(r.filename, "out.webp")


if __name__ == "__main__":
    unittest.main()
