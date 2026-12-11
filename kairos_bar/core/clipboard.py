"""Persistent clipboard history with conservative credential filtering."""

from __future__ import annotations

import io
import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, GObject

from kairos_bar.core.xdg_paths import app_data_path


SENSITIVE_PATTERNS = (
    re.compile(r"\b(password|passwd|passphrase|secret|token|api[_-]?key)\b", re.I),
    re.compile(r"\bauthorization\s*:\s*(bearer|basic)\s+\S+", re.I),
    re.compile(r"\b(password|passwd|secret|token|api[_-]?key)\s*[:=]\s*\S+", re.I),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bsk-(?:proj|live|test)-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
)
MAX_HISTORY = 100
_IMAGE_DECODE_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kai-clipboard-image")
MAX_CLIPBOARD_MEDIA_BYTES = 64 * 1024 * 1024
MAX_CLIPBOARD_TEXT_CHARS = 1_000_000
MAX_CLIPBOARD_TEXT_BYTES = 4 * 1024 * 1024
MAX_CLIPBOARD_IMAGE_PIXELS = 16_000_000
MAX_CLIPBOARD_IMAGE_BYTES = 32 * 1024 * 1024
MAX_CLIPBOARD_TOTAL_BYTES = 256 * 1024 * 1024


def looks_sensitive(text: str) -> bool:
    return any(pattern.search(text) for pattern in SENSITIVE_PATTERNS)


class ClipboardHistory:
    """Observe clipboard changes and keep text, URLs, colors, files and images."""

    def __init__(self, settings, clipboard: Gdk.Clipboard | None = None) -> None:
        self.settings = settings
        display = Gdk.Display.get_default()
        self.clipboard = clipboard or (display.get_clipboard() if display else None)
        self._own_text: str | None = None
        self._ignore_own_until: float = 0.0
        self._listeners: list[Callable[[], None]] = []
        if self.clipboard is not None:
            self.clipboard.connect("changed", self._on_changed)
        self._secure_payload_storage()

    @staticmethod
    def _secure_payload_storage() -> None:
        folder = app_data_path("clipboard", preserve_legacy=True)
        try:
            if folder.is_symlink():
                return
            if folder.exists():
                folder.chmod(0o700)
                for item in folder.iterdir():
                    if item.is_file() and not item.is_symlink():
                        item.chmod(0o600)
        except OSError:
            pass

    def entries(self) -> list[dict]:
        stored = self.settings.get("clipboard_history", [])
        if not isinstance(stored, list):
            return []
        return [item for item in stored if isinstance(item, dict)]

    @staticmethod
    def _payload_path(entry: dict) -> Path | None:
        if not isinstance(entry, dict) or entry.get("kind") not in ("image", "video", "audio"):
            return None
        raw = entry.get("path")
        if not isinstance(raw, str) or not raw:
            return None
        try:
            folder_path = app_data_path("clipboard", preserve_legacy=True)
            if folder_path.is_symlink():
                return None
            if folder_path.exists():
                folder_path.chmod(0o700)
            folder = folder_path.resolve()
            candidate = Path(raw)
            if candidate.is_symlink():
                return None
            resolved = candidate.resolve(strict=False)
            if resolved.parent != folder or candidate.parent.resolve() != folder:
                return None
            if candidate.exists() and candidate.is_file():
                candidate.chmod(0o600)
            return candidate
        except (OSError, RuntimeError):
            return None

    def subscribe(self, callback: Callable[[], None]) -> None:
        """Notify a live history view when the stored items change."""
        if callback not in self._listeners:
            self._listeners.append(callback)

    def unsubscribe(self, callback: Callable[[], None]) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _notify_changed(self) -> None:
        for callback in tuple(self._listeners):
            callback()

    def copy(self, entry: dict) -> None:
        if self.clipboard is not None:
            self._ignore_own_until = time.monotonic() + 0.5
            kind = entry.get("kind")
            if kind in ("image", "video", "audio"):
                path = self._payload_path(entry)
                if path and path.is_file():
                    try:
                        if path.stat().st_size > MAX_CLIPBOARD_MEDIA_BYTES:
                            return
                        payload = GLib.Bytes.new(path.read_bytes())
                        mime_type = (
                            "image/png"
                            if kind == "image"
                            else entry.get("mime_type", "application/octet-stream")
                        )
                        provider = Gdk.ContentProvider.new_for_bytes(mime_type, payload)
                        self.clipboard.set_content(provider)
                    except (GLib.Error, OSError):
                        pass
            elif kind == "files":
                files = [Gio.File.new_for_uri(uri) for uri in entry.get("uris", [])]
                file_list = Gdk.FileList.new_from_list(files)
                value = GObject.Value()
                value.init(Gdk.FileList.__gtype__)
                value.set_object(file_list)
                self.clipboard.set_content(Gdk.ContentProvider.new_for_value(value))
            else:
                text = str(entry.get("text", ""))
                self._own_text = text
                val = GObject.Value()
                val.init(GObject.TYPE_STRING)
                val.set_string(text)
                encoded = GLib.Bytes.new(text.encode("utf-8"))
                provider = Gdk.ContentProvider.new_union([
                    Gdk.ContentProvider.new_for_bytes("text/plain;charset=utf-8", encoded),
                    Gdk.ContentProvider.new_for_bytes("text/plain", encoded),
                    Gdk.ContentProvider.new_for_value(val),
                ])
                if not self.clipboard.set_content(provider):
                    self.clipboard.set(text)

        # Delete the old position and promote the copied item to the top.
        entry_id = entry.get("id")
        entries = self.entries()
        promoted = dict(entry)
        promoted["created"] = int(time.time())
        remaining = [item for item in entries if item.get("id") != entry_id]
        remaining.insert(0, promoted)
        self.settings.set("clipboard_history", remaining)
        self._notify_changed()

    def remove(self, entry_id: str) -> None:
        entries = self.entries()
        removed = [entry for entry in entries if entry.get("id") == entry_id]
        kept = [entry for entry in entries if entry.get("id") != entry_id]
        self.settings.set("clipboard_history", kept)
        for entry in removed:
            self._remove_payload_file(entry)
        self._notify_changed()

    def clear(self) -> None:
        entries = self.entries()
        self.settings.set("clipboard_history", [])
        for entry in entries:
            self._remove_payload_file(entry)
        self._notify_changed()

    def set_pinned(self, entry_id: str, pinned: bool) -> None:
        self._update_flag(entry_id, "pinned", pinned)

    def set_favorite(self, entry_id: str, favorite: bool) -> None:
        self._update_flag(entry_id, "favorite", favorite)

    def _update_flag(self, entry_id: str, flag: str, value: bool) -> None:
        entries = self.entries()
        for entry in entries:
            if entry.get("id") == entry_id:
                entry[flag] = bool(value)
                break
        self.settings.set("clipboard_history", entries)
        self._notify_changed()

    # ── Pause / capture-type toggles ─────────────────────────────────────────

    @property
    def paused(self) -> bool:
        return bool(self.settings.get("clipboard_monitoring_paused", False))

    def set_paused(self, paused: bool) -> None:
        self.settings.set("clipboard_monitoring_paused", bool(paused))
        self._notify_changed()

    @property
    def capture_images(self) -> bool:
        return bool(self.settings.get("clipboard_capture_images", True))

    def set_capture_images(self, value: bool) -> None:
        self.settings.set("clipboard_capture_images", bool(value))

    @property
    def capture_files(self) -> bool:
        return bool(self.settings.get("clipboard_capture_files", True))

    def set_capture_files(self, value: bool) -> None:
        self.settings.set("clipboard_capture_files", bool(value))

    def clear_unpinned(self) -> None:
        """Remove all non-pinned entries (and their payload files)."""
        entries = self.entries()
        kept = [e for e in entries if e.get("pinned")]
        removed = [e for e in entries if not e.get("pinned")]
        self.settings.set("clipboard_history", kept)
        for entry in removed:
            self._remove_payload_file(entry)
        self._notify_changed()

    def _on_changed(self, clipboard: Gdk.Clipboard) -> None:
        if self.paused:
            return
        if time.monotonic() < self._ignore_own_until:
            self._ignore_own_until = 0.0
            return
        formats = clipboard.get_formats()
        image_available = formats.contain_gtype(Gdk.Texture) or any(
            formats.contain_mime_type(mime)
            for mime in (
                "image/png", "image/jpeg", "image/webp", "image/gif",
                "image/bmp", "image/tiff", "image/avif",
            )
        )
        if image_available:
            if self.capture_images:
                image_mimes = [
                    mime for mime in (formats.get_mime_types() or [])
                    if mime in {
                        "image/png", "image/jpeg", "image/webp", "image/gif",
                        "image/bmp", "image/tiff", "image/avif",
                    }
                ]
                # Read encoded bytes with a hard cap before decoding. Do not
                # fall back to read_texture_async, which decodes unbounded data.
                if image_mimes:
                    clipboard.read_async(
                        image_mimes,
                        GLib.PRIORITY_DEFAULT,
                        None,
                        self._on_image_read,
                    )
            return
        files_available = formats.contain_gtype(Gdk.FileList) or formats.contain_mime_type(
            "text/uri-list"
        )
        if files_available:
            if self.capture_files:
                clipboard.read_value_async(
                    Gdk.FileList.__gtype__,
                    GLib.PRIORITY_DEFAULT,
                    None,
                    self._on_files_read,
                )
            return
        media_mime_types = [
            mime_type
            for mime_type in (formats.get_mime_types() or [])
            if mime_type.startswith(("video/", "audio/"))
        ]
        if media_mime_types:
            clipboard.read_async(
                media_mime_types,
                GLib.PRIORITY_DEFAULT,
                None,
                self._on_media_read,
            )
            return
        text_mimes = [
            mime for mime in (formats.get_mime_types() or [])
            if mime in {"text/plain;charset=utf-8", "text/plain", "UTF8_STRING", "STRING"}
        ]
        if text_mimes:
            clipboard.read_async(
                text_mimes,
                GLib.PRIORITY_DEFAULT,
                None,
                self._on_text_stream,
            )

    def _on_text_stream(self, clipboard: Gdk.Clipboard, result, _data=None) -> None:
        try:
            stream, _mime_type = clipboard.read_finish(result)
        except (GLib.Error, TypeError, ValueError):
            return
        state = {"payload": bytearray()}

        def read_next(source, read_result, _read_data=None) -> None:
            try:
                chunk = source.read_bytes_finish(read_result).get_data()
            except (GLib.Error, TypeError, ValueError):
                return
            if not chunk:
                text = bytes(state["payload"]).decode("utf-8", "replace")
                if (
                    not text or len(text) > MAX_CLIPBOARD_TEXT_CHARS
                    or text == self._own_text or looks_sensitive(text)
                ):
                    self._own_text = None
                    return
                self._own_text = None
                entries = self.entries()
                if entries and entries[0].get("kind") == "text" and entries[0].get("text") == text:
                    return
                self._record({
                    "id": uuid.uuid4().hex,
                    "kind": "text",
                    "text": text,
                    "pinned": False,
                    "favorite": False,
                    "created": int(time.time()),
                })
                return
            if len(state["payload"]) + len(chunk) > MAX_CLIPBOARD_TEXT_BYTES:
                try:
                    source.close(None)
                except GLib.Error:
                    pass
                return
            state["payload"].extend(chunk)
            source.read_bytes_async(65536, GLib.PRIORITY_DEFAULT, None, read_next)

        stream.read_bytes_async(65536, GLib.PRIORITY_DEFAULT, None, read_next)

    def _on_media_read(self, clipboard: Gdk.Clipboard, result, _data=None) -> None:
        try:
            stream, mime_type = clipboard.read_finish(result)
        except (GLib.Error, TypeError, ValueError):
            return
        state = {"mime_type": mime_type, "payload": bytearray()}

        def read_next(source, read_result, _read_data=None) -> None:
            try:
                chunk = source.read_bytes_finish(read_result).get_data()
            except (GLib.Error, TypeError, ValueError):
                return
            if not chunk:
                payload = bytes(state["payload"])
                if not payload:
                    return
                folder = app_data_path("clipboard", preserve_legacy=True)
                extension = mime_type.split("/", 1)[-1].split(";", 1)[0]
                extension = re.sub(r"[^a-zA-Z0-9]+", "", extension)[:12] or "video"
                category = "Vídeo" if mime_type.startswith("video/") else "Áudio"
                try:
                    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
                    folder.chmod(0o700)
                    path = folder / f"{uuid.uuid4().hex}.{extension}"
                    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
                    with os.fdopen(fd, "wb") as output:
                        output.write(payload)
                except OSError:
                    return
                self._record(
                    {
                        "id": uuid.uuid4().hex,
                        "kind": mime_type.split("/", 1)[0],
                        "path": str(path),
                        "mime_type": mime_type,
                        "text": f"{category} copiado ({mime_type})",
                        "pinned": False,
                        "favorite": False,
                        "created": int(time.time()),
                    }
                )
                return
            if len(state["payload"]) + len(chunk) > MAX_CLIPBOARD_MEDIA_BYTES:
                try:
                    source.close(None)
                except GLib.Error:
                    pass
                return
            state["payload"].extend(chunk)
            source.read_bytes_async(
                65536,
                GLib.PRIORITY_DEFAULT,
                None,
                read_next,
            )

        stream.read_bytes_async(65536, GLib.PRIORITY_DEFAULT, None, read_next)

    def _on_files_read(self, clipboard: Gdk.Clipboard, result, _data=None) -> None:
        try:
            file_list = clipboard.read_value_finish(result).get_value()
            uris = [file.get_uri() for file in file_list.get_files()]
        except (GLib.Error, AttributeError, TypeError):
            return
        if len(uris) > 1000 or sum(len(uri) for uri in uris) > 1_000_000:
            return
        if not uris or looks_sensitive("\n".join(uris)):
            return
        self._record(
            {
                "id": uuid.uuid4().hex,
                "kind": "files",
                "uris": uris,
                "text": " ".join(uris),
                "pinned": False,
                "favorite": False,
                "created": int(time.time()),
            }
        )

    def _on_text_read(self, clipboard: Gdk.Clipboard, result, _data=None) -> None:
        try:
            text = clipboard.read_text_finish(result)
        except Exception:
            return
        if not text or len(text) > MAX_CLIPBOARD_TEXT_CHARS or text == self._own_text or looks_sensitive(text):
            self._own_text = None
            return
        self._own_text = None
        entries = self.entries()
        if entries and entries[0].get("kind") == "text" and entries[0].get("text") == text:
            return
        self._record(
            {
                "id": uuid.uuid4().hex,
                "kind": "text",
                "text": text,
                "pinned": False,
                "favorite": False,
                "created": int(time.time()),
            }
        )

    def _on_image_read(self, clipboard: Gdk.Clipboard, result, _data=None) -> None:
        try:
            stream, _mime_type = clipboard.read_finish(result)
        except (GLib.Error, TypeError, ValueError):
            return
        state = {"payload": bytearray()}

        def read_next(source, read_result, _read_data=None) -> None:
            try:
                chunk = source.read_bytes_finish(read_result).get_data()
            except (GLib.Error, TypeError, ValueError):
                return
            if not chunk:
                payload = bytes(state["payload"])
                if not payload:
                    return
                future = _IMAGE_DECODE_POOL.submit(self._store_image_payload, payload)

                def completed(done):
                    try:
                        entry = done.result()
                    except Exception:
                        entry = None
                    if entry is not None:
                        GLib.idle_add(
                            lambda: (self._record(entry), GLib.SOURCE_REMOVE)[1]
                        )

                future.add_done_callback(completed)
                return
            if len(state["payload"]) + len(chunk) > MAX_CLIPBOARD_IMAGE_BYTES:
                try:
                    source.close(None)
                except GLib.Error:
                    pass
                return
            state["payload"].extend(chunk)
            source.read_bytes_async(
                65536,
                GLib.PRIORITY_DEFAULT,
                None,
                read_next,
            )

        stream.read_bytes_async(65536, GLib.PRIORITY_DEFAULT, None, read_next)

    @staticmethod
    def _store_image_payload(payload: bytes) -> dict | None:
        """Validate image dimensions before full decode, then store privately."""
        path = None
        try:
            from PIL import Image
            with Image.open(io.BytesIO(payload)) as image:
                width, height = image.size
                if width <= 0 or height <= 0 or width * height > MAX_CLIPBOARD_IMAGE_PIXELS:
                    return None
                image.load()
                folder = app_data_path("clipboard", preserve_legacy=True)
                folder.mkdir(parents=True, exist_ok=True, mode=0o700)
                if folder.is_symlink():
                    return None
                folder.chmod(0o700)
                path = folder / f"{uuid.uuid4().hex}.png"
                fd = os.open(
                    path,
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0),
                    0o600,
                )
                with os.fdopen(fd, "wb") as output:
                    image.save(output, format="PNG")
            return {
                "id": uuid.uuid4().hex,
                "kind": "image",
                "path": str(path),
                "width": width,
                "height": height,
                "pinned": False,
                "favorite": False,
                "created": int(time.time()),
            }
        except Exception:
            if path is not None:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            return None

    def _on_texture_read(self, clipboard: Gdk.Clipboard, result, _data=None) -> None:
        try:
            texture = clipboard.read_texture_finish(result)
        except Exception:
            return
        if texture is None:
            return
        width, height = texture.get_width(), texture.get_height()
        if width <= 0 or height <= 0 or width * height > MAX_CLIPBOARD_IMAGE_PIXELS:
            return
        folder = app_data_path("clipboard", preserve_legacy=True)
        try:
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            folder.chmod(0o700)
            path = folder / f"{uuid.uuid4().hex}.png"
            if not texture.save_to_png(str(path)):
                return
        except OSError:
            return
        self._record(
            {
                "id": uuid.uuid4().hex,
                "kind": "image",
                "path": str(path),
                "width": width,
                "height": height,
                "pinned": False,
                "favorite": False,
                "created": int(time.time()),
            }
        )

    def _record(self, entry: dict) -> None:
        entries = self.entries()
        entries.insert(0, entry)
        self._save_limited(entries)

    def _save_limited(self, entries: list[dict]) -> None:
        try:
            max_entries = min(500, max(10, int(self.settings.get("clipboard_max_entries", MAX_HISTORY))))
        except (TypeError, ValueError):
            max_entries = MAX_HISTORY
        valid = [entry for entry in entries if isinstance(entry, dict)]
        pinned = [entry for entry in valid if entry.get("pinned")]
        other = [entry for entry in valid if not entry.get("pinned")]
        kept = pinned + other[: max(0, max_entries - len(pinned))]
        total = 0
        bounded = []
        for entry in kept:
            payload = self._payload_path(entry)
            size = 0
            if payload and payload.is_file():
                try:
                    size = payload.stat().st_size
                except OSError:
                    continue
            elif entry.get("kind") == "text":
                text_value = entry.get("text", "")
                if not isinstance(text_value, str) or len(text_value) > MAX_CLIPBOARD_TEXT_CHARS:
                    continue
                size = len(text_value.encode("utf-8"))
            elif entry.get("kind") == "files":
                uris = entry.get("uris", [])
                if not isinstance(uris, list) or len(uris) > 1000 or not all(isinstance(uri, str) for uri in uris):
                    continue
                size = sum(len(uri.encode("utf-8")) for uri in uris)
            if total + size > MAX_CLIPBOARD_TOTAL_BYTES:
                continue
            total += size
            bounded.append(entry)
        kept = bounded[:max_entries]
        kept_ids = {entry.get("id") for entry in kept}
        for entry in entries:
            if entry.get("id") not in kept_ids:
                self._remove_payload_file(entry)
        self.settings.set("clipboard_history", kept)
        self._notify_changed()

    @staticmethod
    def _remove_payload_file(entry: dict) -> None:
        path = ClipboardHistory._payload_path(entry)
        if path is None:
            return
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
