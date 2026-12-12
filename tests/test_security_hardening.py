from __future__ import annotations

import io
import json
import os
import struct
import tempfile
import zlib
import unittest
from pathlib import Path
from unittest.mock import patch

from kairos_bar.core.settings import Settings
from kairos_bar.core.clipboard import ClipboardHistory, looks_sensitive
from PIL import Image
from kairos_bar.core.kairos_flow import active_x11_profile
from kairos_bar.interface.phase3 import _fetch_artwork_worker, _ArtworkRedirectGuard
from unittest.mock import MagicMock
import subprocess
from urllib.request import Request


class SettingsHardeningTests(unittest.TestCase):
    def test_settings_save_does_not_follow_predictable_tmp_symlink(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            config = base / "config"
            config.mkdir()
            outside = base / "outside.json"
            outside.write_text("untouched", encoding="utf-8")
            (config / "settings.tmp").symlink_to(outside)
            settings = Settings(config / "settings.json")
            settings.set("show_clock", False)
            self.assertEqual(outside.read_text(encoding="utf-8"), "untouched")
            self.assertFalse((config / "settings.json").is_symlink())
            self.assertEqual((config / "settings.json").stat().st_mode & 0o777, 0o600)
            self.assertEqual(config.stat().st_mode & 0o777, 0o700)

    def test_existing_settings_and_directory_permissions_are_restricted(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "config"
            folder.mkdir(mode=0o775)
            path = folder / "settings.json"
            path.write_text(json.dumps({"show_clock": True}), encoding="utf-8")
            path.chmod(0o664)
            folder.chmod(0o775)
            Settings(path)
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_malformed_timer_state_is_ignored(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "settings.json"
            path.write_text(json.dumps({"timer_state": "broken"}), encoding="utf-8")
            settings = Settings(path)
            self.assertEqual(settings.get("timer_state"), {})

    def test_timer_state_rejects_unknown_enum_values(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "settings.json"
            path.write_text(json.dumps({"timer_state": {"status": "launched", "deadline": 123}}), encoding="utf-8")
            self.assertEqual(Settings(path).get("timer_state"), {})

    def test_non_object_json_settings_are_preserved(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "settings.json"
            original = '["not", "an", "object"]'
            path.write_text(original, encoding="utf-8")
            Settings(path)
            backups = list(Path(root).glob("settings.json.corrupt-*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), original)

    def test_corrupt_settings_are_preserved_before_recovery(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "settings.json"
            original = "{invalid json"
            path.write_text(original, encoding="utf-8")
            settings = Settings(path)
            backups = list(Path(root).glob("settings.json.corrupt-*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), original)
            settings.set("show_clock", False)
            self.assertFalse(json.loads(path.read_text(encoding="utf-8"))["show_clock"])


class ClipboardHardeningTests(unittest.TestCase):
    def test_known_token_shapes_are_filtered(self):
        for secret in (
            "ghp_abcdefghijklmnopqrstuvwxyz123456",
            "sk-proj-abcdefghijklmnopqrstuvwxyz123456",
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signature123456",
        ):
            self.assertTrue(looks_sensitive(secret), secret)

    def test_image_storage_checks_dimensions_before_decoding(self):
        chunk = b"IHDR" + struct.pack(">IIBBBBB", 5000, 5000, 8, 2, 0, 0, 0)
        payload = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", len(chunk) - 4) + chunk + struct.pack(">I", zlib.crc32(chunk) & 0xFFFFFFFF)
        self.assertIsNone(ClipboardHistory._store_image_payload(payload))

    def test_image_storage_uses_private_file_permissions(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "clipboard"
            with patch("kairos_bar.core.clipboard.app_data_path", return_value=folder):
                image_buffer = io.BytesIO()
                Image.new("RGB", (2, 2), (0, 100, 70)).save(image_buffer, format="PNG")
                entry = ClipboardHistory._store_image_payload(image_buffer.getvalue())
            self.assertIsNotNone(entry)
            path = Path(entry["path"])
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)

    def test_remove_payload_refuses_paths_outside_clipboard_directory(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            clipboard_dir = base / "clipboard"
            clipboard_dir.mkdir()
            external = base / "keep-me.png"
            external.write_bytes(b"keep")
            with patch("kairos_bar.core.clipboard.app_data_path", return_value=clipboard_dir):
                ClipboardHistory._remove_payload_file({"kind": "image", "path": str(external)})
            self.assertTrue(external.exists())

    def test_remove_payload_refuses_symlinks_inside_clipboard_directory(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            clipboard_dir = base / "clipboard"
            clipboard_dir.mkdir()
            external = base / "keep-me.png"
            external.write_bytes(b"keep")
            link = clipboard_dir / "payload.png"
            link.symlink_to(external)
            with patch("kairos_bar.core.clipboard.app_data_path", return_value=clipboard_dir):
                ClipboardHistory._remove_payload_file({"kind": "image", "path": str(link)})
            self.assertTrue(external.exists())
            self.assertTrue(link.is_symlink())


class ContextAndArtworkHardeningTests(unittest.TestCase):
    def test_kairos_flow_matches_exact_window_class_tokens_only(self):
        active = subprocess.CompletedProcess([], 0, 'window id # 0x123', '')
        decode = subprocess.CompletedProcess([], 0, 'WM_CLASS(STRING) = "decode", "Decode"', '')
        code = subprocess.CompletedProcess([], 0, 'WM_CLASS(STRING) = "code", "Code"', '')
        with patch("kairos_bar.core.kairos_flow.shutil.which", return_value="/usr/bin/xprop"), \
             patch("kairos_bar.core.kairos_flow.subprocess.run", side_effect=[active, decode]) as run:
            self.assertIsNone(active_x11_profile())
            self.assertNotIn("_NET_WM_NAME", run.call_args_list[1].args[0])
        with patch("kairos_bar.core.kairos_flow.shutil.which", return_value="/usr/bin/xprop"), \
             patch("kairos_bar.core.kairos_flow.subprocess.run", side_effect=[active, code]):
            self.assertEqual(active_x11_profile(), "Developer Mode")

    def test_artwork_worker_rejects_private_network_destination(self):
        with patch("kairos_bar.interface.phase3.socket.getaddrinfo", return_value=[(None, None, None, None, ("127.0.0.1", 80))]), \
             patch("kairos_bar.interface.phase3.urllib.request.urlopen") as request:
            self.assertIsNone(_fetch_artwork_worker("http://internal.example/art.png"))
            request.assert_not_called()

    def test_artwork_redirect_guard_rejects_loopback(self):
        guard = _ArtworkRedirectGuard()
        self.assertIsNone(guard.redirect_request(
            MagicMock(), MagicMock(), 302, "Found", {}, "http://127.0.0.1/admin"
        ))

    def test_artwork_worker_accepts_public_dns_hostnames(self):
        with tempfile.TemporaryDirectory() as root:
            cached = Path(root) / "cached-artwork"
            cached.write_bytes(b"cached-image")
            decoded = object()
            with patch("kairos_bar.interface.phase3.socket.getaddrinfo", return_value=[
                (None, None, None, None, ("184.31.3.35", 443))
            ]), patch("kairos_bar.interface.phase3._disk_cache_path", return_value=cached), \
                 patch("kairos_bar.interface.phase3._decode_scaled_pixbuf", return_value=decoded):
                self.assertIs(_fetch_artwork_worker("https://i.scdn.co/art.jpg"), decoded)

    def test_artwork_redirect_guard_allows_public_dns_hostnames(self):
        guard = _ArtworkRedirectGuard()
        with patch("kairos_bar.interface.phase3.socket.getaddrinfo", return_value=[
            (None, None, None, None, ("184.31.3.35", 443))
        ]):
            redirected = guard.redirect_request(
                Request("https://origin.example/start"), MagicMock(), 302,
                "Found", {}, "https://cdn.example/art.jpg"
            )
        self.assertIsNotNone(redirected)


class PackagingHardeningTests(unittest.TestCase):
    def test_deb_staging_excludes_all_backup_variants(self):
        import importlib.util
        build_path = Path(__file__).parents[1] / "debian" / "build_deb.py"
        spec = importlib.util.spec_from_file_location("kairos_build_deb", build_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        copy_tree = module.copy_tree
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            source = base / "source"
            source.mkdir()
            (source / "app.py").write_text("pass", encoding="utf-8")
            for name in ("app.py.bak", "app.py.bak-old", "app.py.bak.1", "app.py.tmp"):
                (source / name).write_text("stale", encoding="utf-8")
            destination = base / "dest"
            copy_tree(source, destination)
            self.assertEqual([item.name for item in destination.iterdir()], ["app.py"])


if __name__ == "__main__":
    unittest.main()
