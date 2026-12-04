"""Testes unitários para kai_files — identificação dos formatos oficiais da Fase 5."""

import io
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from kairos_bar.interface.bar.kai_files import (
    KaiFileType,
    identify_file,
    identify_files,
)

PNG_MAGIC = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG_MAGIC = b"\xff\xd8\xff\xe0" + b"\x00" * 64
WEBP_MAGIC = b"RIFF\x20\x00\x00\x00WEBP" + b"\x00" * 64
BMP_MAGIC = b"BM" + b"\x00" * 64
PDF_MAGIC = b"%PDF-1.4\n" + b"\x00" * 64
TXT_CONTENT = b"Texto de teste para o Kai."
MP4_MAGIC = b"\x00\x00\x00\x20ftypisom" + b"\x00" * 64
EBML_MAGIC = b"\x1a\x45\xdf\xa3" + b"\x00" * 64
AVI_MAGIC = b"RIFF\x20\x00\x00\x00AVI " + b"\x00" * 64


def _make_zip_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("content.xml", "<doc/>")
    return buf.getvalue()


ZIP_MAGIC = _make_zip_bytes()


def _write_tmp(suffix: str, content: bytes) -> str:
    fd, path = tempfile.mkstemp(suffix=suffix)
    with os.fdopen(fd, "wb") as fh:
        fh.write(content)
    return path


class TestIdentifyImages(unittest.TestCase):
    def test_all_four_image_formats_identified(self):
        samples = [
            (".png", PNG_MAGIC, ["JPEG", "WEBP", "BMP", "ICO"]),
            (".jpg", JPEG_MAGIC, ["PNG", "WEBP", "BMP", "ICO"]),
            (".webp", WEBP_MAGIC, ["PNG", "JPEG", "BMP", "ICO"]),
            (".bmp", BMP_MAGIC, ["PNG", "JPEG", "WEBP", "ICO"]),
        ]
        for ext, data, expected_targets in samples:
            path = _write_tmp(ext, data)
            try:
                info = identify_file(path)
                self.assertEqual(info.file_type, KaiFileType.IMAGE, msg=ext)
                self.assertTrue(info.is_compatible, msg=ext)
                self.assertTrue(info.can_convert, msg=ext)
                self.assertEqual(info.available_formats, expected_targets, msg=ext)
            finally:
                os.unlink(path)

    def test_svg_is_recognized_and_offers_raster_and_icon_outputs(self):
        path = _write_tmp(
            ".svg",
            b'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"></svg>',
        )
        try:
            info = identify_file(path)
            self.assertEqual(info.file_type, KaiFileType.IMAGE)
            self.assertTrue(info.is_compatible)
            self.assertEqual(info.available_formats, ["PNG", "JPEG", "WEBP", "BMP", "ICO"])
        finally:
            os.unlink(path)

    def test_invalid_svg_root_is_rejected(self):
        path = _write_tmp(".svg", b'<html>not svg</html>')
        try:
            info = identify_file(path)
            self.assertEqual(info.file_type, KaiFileType.UNSUPPORTED)
            self.assertFalse(info.is_compatible)
        finally:
            os.unlink(path)

    def test_invalid_webp_and_bmp_magic_rejected(self):
        for ext in (".webp", ".bmp", ".png", ".jpg"):
            path = _write_tmp(ext, b"INVALID_DATA" + b"\x00" * 32)
            try:
                info = identify_file(path)
                self.assertEqual(info.file_type, KaiFileType.UNSUPPORTED, msg=ext)
                self.assertFalse(info.is_compatible)
            finally:
                os.unlink(path)


class TestIdentifyDocuments(unittest.TestCase):
    def test_all_four_document_formats_identified(self):
        samples = [
            (".pdf", PDF_MAGIC, ["TXT"]),
            (".docx", ZIP_MAGIC, ["PDF", "ODT"]),
            (".odt", ZIP_MAGIC, ["PDF", "DOCX"]),
            (".txt", TXT_CONTENT, ["PDF", "DOCX", "ODT"]),
        ]
        for ext, data, expected_targets in samples:
            path = _write_tmp(ext, data)
            try:
                info = identify_file(path)
                self.assertEqual(info.file_type, KaiFileType.DOCUMENT, msg=ext)
                self.assertTrue(info.is_compatible, msg=ext)
                self.assertEqual(info.available_formats, expected_targets, msg=ext)
            finally:
                os.unlink(path)

    def test_pdf_never_offers_docx_or_odt(self):
        path = _write_tmp(".pdf", PDF_MAGIC)
        try:
            info = identify_file(path)
            self.assertNotIn("DOCX", info.available_formats)
            self.assertNotIn("ODT", info.available_formats)
        finally:
            os.unlink(path)

    def test_corrupt_docx_odt_pdf_txt_rejected(self):
        for ext, bad in (
            (".pdf", b"not a pdf"),
            (".docx", b"not a zip"),
            (".odt", b"not a zip"),
            (".txt", b"binary\x00data"),
        ):
            path = _write_tmp(ext, bad)
            try:
                info = identify_file(path)
                self.assertEqual(info.file_type, KaiFileType.UNSUPPORTED, msg=ext)
                self.assertFalse(info.is_compatible)
            finally:
                os.unlink(path)


class TestIdentifyVideos(unittest.TestCase):
    def test_videos_recognized_but_not_convertible_without_any_backend(self):
        samples = [
            (".mp4", MP4_MAGIC),
            (".webm", EBML_MAGIC),
            (".mkv", EBML_MAGIC),
            (".avi", AVI_MAGIC),
        ]
        with patch("kairos_bar.interface.bar.kai_converters._ffmpeg_binary", return_value=None), patch(
            "kairos_bar.interface.bar.kai_converters._gstreamer_target_available", return_value=False
        ):
            for ext, data in samples:
                path = _write_tmp(ext, data)
                try:
                    info = identify_file(path)
                    # Regra 2: reconhecimento != capacidade de conversão
                    self.assertEqual(info.file_type, KaiFileType.VIDEO, msg=ext)
                    self.assertTrue(info.is_compatible, msg=ext)
                    self.assertFalse(info.can_convert, msg=ext)
                    self.assertEqual(info.available_formats, [], msg=ext)
                    self.assertIn("FFmpeg", info.missing_tool or "", msg=ext)
                finally:
                    os.unlink(path)

    def test_gstreamer_fallback_really_transcodes_video_without_ffmpeg(self):
        gst_launch = shutil.which("gst-launch-1.0")
        if not gst_launch:
            self.skipTest("gst-launch-1.0 is not installed")
        from kairos_bar.interface.bar.kai_converters import (
            VideoConverter,
            _gstreamer_target_available,
        )

        if not _gstreamer_target_available("MP4"):
            self.skipTest("GStreamer MP4 encoder/muxer plugins are not installed")
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "source.webm")
            command = [
                gst_launch, "-q", "webmmux", "name=mux", "!", "filesink",
                f"location={source}", "videotestsrc", "num-buffers=12", "!",
                "video/x-raw,width=160,height=90,framerate=12/1", "!", "vp8enc",
                "!", "queue", "!", "mux.video_0", "audiotestsrc", "num-buffers=12",
                "!", "audioconvert", "!", "audioresample", "!", "vorbisenc",
                "!", "queue", "!", "mux.audio_0",
            ]
            created = subprocess.run(command, capture_output=True, text=True, timeout=20)
            if created.returncode != 0:
                self.skipTest(f"Could not create GStreamer video fixture: {created.stderr[-300:]}")

            with patch("kairos_bar.interface.bar.kai_converters._ffmpeg_binary", return_value=None):
                result = VideoConverter.convert(source, "MP4", folder)
            self.assertTrue(result.success, msg=result.error_message)
            self.assertTrue(os.path.isfile(result.output_path or ""))
            with open(result.output_path, "rb") as output:
                self.assertEqual(output.read(8)[4:8], b"ftyp")

    def test_videos_convertible_when_ffmpeg_present(self):
        samples = [
            (".mp4", MP4_MAGIC, ["WEBM", "MKV"]),
            (".webm", EBML_MAGIC, ["MP4"]),
            (".mkv", EBML_MAGIC, ["MP4"]),
            (".avi", AVI_MAGIC, ["MP4", "MKV"]),
        ]
        with patch("kairos_bar.interface.bar.kai_converters._ffmpeg_binary", return_value="/usr/bin/ffmpeg"):
            for ext, data, expected in samples:
                path = _write_tmp(ext, data)
                try:
                    info = identify_file(path)
                    self.assertTrue(info.can_convert, msg=ext)
                    self.assertEqual(info.available_formats, expected, msg=ext)
                    self.assertIsNone(info.missing_tool)
                finally:
                    os.unlink(path)

    def test_invalid_video_magic_rejected(self):
        for ext in (".mp4", ".webm", ".mkv", ".avi"):
            path = _write_tmp(ext, b"BAD_VIDEO_HEADER" + b"\x00" * 32)
            try:
                info = identify_file(path)
                self.assertEqual(info.file_type, KaiFileType.UNSUPPORTED, msg=ext)
            finally:
                os.unlink(path)


class TestIdentifyGeneral(unittest.TestCase):
    def test_empty_and_nonexistent_and_gif_rejected(self):
        empty = _write_tmp(".png", b"")
        gif = _write_tmp(".gif", b"GIF89a" + b"\x00" * 20)
        try:
            self.assertFalse(identify_file(empty).is_compatible)
            self.assertFalse(identify_file(gif).is_compatible)
            self.assertFalse(identify_file("/tmp/nao_existe_kai.png").is_compatible)
        finally:
            os.unlink(empty)
            os.unlink(gif)

    def test_multiple_files_order_preserved(self):
        p1 = _write_tmp(".png", PNG_MAGIC)
        p2 = _write_tmp(".txt", TXT_CONTENT)
        p3 = _write_tmp(".pdf", PDF_MAGIC)
        try:
            infos = identify_files([p3, p1, p2])
            self.assertEqual([i.path for i in infos], [p3, p1, p2])
        finally:
            for p in (p1, p2, p3):
                os.unlink(p)


if __name__ == "__main__":
    unittest.main()
