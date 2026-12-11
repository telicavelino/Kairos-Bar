"""Testes unitários para kai_converters — todas as conversões oficiais da Fase 5."""

import os
import shutil
import tempfile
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
)


def _create_image(path: str, fmt: str) -> None:
    img = Image.new("RGBA", (8, 8), color=(29, 185, 84, 200))
    if fmt in ("JPEG", "BMP"):
        img = img.convert("RGB")
    img.save(path, format=fmt)


class TestSafeOutputPath(unittest.TestCase):
    def test_collision_adds_suffix_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as out_dir:
            first = safe_output_path("/tmp/foto.png", out_dir, ".jpg")
            second = safe_output_path("/tmp/foto.png", out_dir, ".jpg")
            self.assertNotEqual(first, second)
            self.assertTrue(Path(first).exists())
            self.assertTrue(os.path.basename(second).startswith("foto_"))


    def test_dangling_symlink_is_never_selected_as_output(self):
        with tempfile.TemporaryDirectory() as root:
            out_dir = Path(root) / "out"
            out_dir.mkdir()
            external = Path(root) / "outside.jpg"
            (out_dir / "foto.jpg").symlink_to(external)
            selected = Path(safe_output_path("/tmp/foto.png", str(out_dir), ".jpg"))
            self.assertNotEqual(selected, out_dir / "foto.jpg")
            self.assertTrue(selected.exists())
            self.assertFalse(external.exists())


class TestImageConversions(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp()
        self.out_dir = os.path.join(self.tmp_dir, "out")

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_all_four_image_formats_cross_conversions(self):
        sources = {
            ".png": ("PNG", ["JPEG", "WEBP", "BMP", "ICO"]),
            ".jpg": ("JPEG", ["PNG", "WEBP", "BMP", "ICO"]),
            ".webp": ("WEBP", ["PNG", "JPEG", "BMP", "ICO"]),
            ".bmp": ("BMP", ["PNG", "JPEG", "WEBP", "ICO"]),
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

    def test_image_to_ico_creates_multisize_transparent_icon(self):
        src = os.path.join(self.tmp_dir, "icon.png")
        Image.new("RGBA", (128, 128), (29, 185, 84, 180)).save(src, "PNG")
        result = ImageConverter.convert(src, "ICO", self.out_dir)
        self.assertTrue(result.success, msg=result.error_message)
        self.assertTrue((result.output_path or "").endswith(".ico"))
        with Image.open(result.output_path) as icon:
            self.assertEqual(icon.format, "ICO")
            self.assertIn((32, 32), icon.ico.sizes())
            self.assertIn((48, 48), icon.ico.sizes())

    def test_svg_converts_to_all_supported_raster_formats_and_ico(self):
        from kairos_bar.interface.bar.kai_converters import _svg_available

        if not _svg_available():
            self.skipTest("GdkPixbuf SVG loader (librsvg) is not installed")
        src = os.path.join(self.tmp_dir, "vector.svg")
        Path(src).write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="48" viewBox="0 0 64 48">'
            '<rect width="64" height="48" fill="#006747"/>'
            '<circle cx="32" cy="24" r="12" fill="#ffffff"/></svg>',
            encoding="utf-8",
        )
        for target in ("PNG", "JPEG", "WEBP", "BMP", "ICO"):
            result = ImageConverter.convert(src, target, self.out_dir)
            self.assertTrue(result.success, msg=f"SVG->{target}: {result.error_message}")
            self.assertTrue(os.path.isfile(result.output_path or ""))
            with Image.open(result.output_path) as output:
                self.assertEqual(output.format, target)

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
            proc.communicate.return_value = (
                "",
                "frame= 10 time=00:00:05.00 bitrate=100kbits/s\n",
            )
            proc.returncode = 0
            proc.poll.return_value = 0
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
