"""Offline local notes store backed by JSON in ~/.local/share/kairos-bar/."""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from kairos_bar.core.xdg_paths import app_data_dir

LOGGER = logging.getLogger(__name__)


def notes_file() -> Path:
    """Resolve the notes storage path inside ~/.local/share/kairos-bar/."""
    return app_data_dir() / "notes.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Note:
    """Single note entry."""

    id: str
    title: str
    content: str
    created_at: str
    updated_at: str

    @classmethod
    def new(cls, title: str = "Nova nota", content: str = "") -> "Note":
        stamp = _now_iso()
        return cls(
            id=str(uuid.uuid4()),
            title=title,
            content=content,
            created_at=stamp,
            updated_at=stamp,
        )

    @classmethod
    def from_dict(cls, raw: object) -> "Note | None":
        if not isinstance(raw, dict):
            return None
        note_id = str(raw.get("id", "")).strip()
        if not note_id:
            return None
        title = str(raw.get("title", "Sem título"))
        content = str(raw.get("content", ""))
        created = str(raw.get("created_at") or _now_iso())
        updated = str(raw.get("updated_at") or created)
        return cls(
            id=note_id,
            title=title,
            content=content,
            created_at=created,
            updated_at=updated,
        )


class NotesStore:
    """Thread-safe offline JSON store for user notes."""

    SCHEMA_VERSION = 1

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or notes_file()
        self._lock = threading.RLock()
        self._notes: list[Note] = []
        self._active_note_id: str | None = None
        self._preservation_pending = False
        self.last_load_warning: str | None = None
        self.last_save_error: str | None = None
        self.last_save_succeeded = True
        self.load()

    def load(self) -> None:
        with self._lock:
            self.last_load_warning = None
            try:
                raw = self.path.read_text(encoding="utf-8")
                payload = json.loads(raw)
                if not isinstance(payload, dict):
                    raise ValueError("Root JSON value must be an object")
                raw_notes = payload.get("notes", [])
                if not isinstance(raw_notes, list):
                    raise ValueError("'notes' field must be a list")

                loaded: list[Note] = []
                skipped = 0
                for item in raw_notes:
                    parsed = Note.from_dict(item)
                    if parsed is not None:
                        loaded.append(parsed)
                    else:
                        skipped += 1

                if skipped:
                    preserved = self._preserve_corrupt_file()
                    self._preservation_pending = not preserved
                    warning = f"{skipped} entrada(s) inválida(s) encontrada(s)."
                    if preserved:
                        warning += " Cópia original preservada."
                    else:
                        warning += " A gravação ficará bloqueada até ser possível preservar o original."
                    self.last_load_warning = warning

                self._notes = loaded
                active = payload.get("active_note_id")
                if isinstance(active, str) and any(n.id == active for n in loaded):
                    self._active_note_id = active
                elif loaded:
                    self._active_note_id = loaded[0].id
                else:
                    self._active_note_id = None
            except FileNotFoundError:
                self._notes = []
                self._active_note_id = None
            except (json.JSONDecodeError, ValueError) as error:
                LOGGER.warning("Could not read notes at %s: %s", self.path, error)
                backup = self._preserve_corrupt_file()
                self._preservation_pending = backup is None
                self.last_load_warning = (
                    f"Ficheiro de notas corrompido preservado em {backup.name}."
                    if backup is not None
                    else "Ficheiro de notas corrompido; gravação bloqueada para preservar o original."
                )
                self._notes = []
                self._active_note_id = None
            except OSError as error:
                LOGGER.warning("Could not read notes at %s: %s", self.path, error)
                self._preservation_pending = True
                self.last_load_warning = (
                    "Não foi possível ler o ficheiro de notas; gravação bloqueada para evitar perda de dados."
                )
                self._notes = []
                self._active_note_id = None

    def save(self) -> bool:
        with self._lock:
            tmp: Path | None = None
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                if self._preservation_pending and self.path.exists():
                    if self._preserve_corrupt_file() is None:
                        raise OSError("cannot overwrite notes before preserving the original")
                    self._preservation_pending = False
                tmp = self.path.with_name(
                    f".{self.path.name}.tmp.{os.getpid()}.{threading.get_ident()}.{time.time_ns()}"
                )
                payload = {
                    "version": self.SCHEMA_VERSION,
                    "active_note_id": self._active_note_id,
                    "notes": [asdict(n) for n in self._notes],
                }
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    json.dump(payload, stream, indent=2, ensure_ascii=False)
                    stream.write("\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(tmp, self.path)
                self.last_save_error = None
                self.last_save_succeeded = True
                return True
            except OSError as error:
                LOGGER.warning("Could not save notes at %s: %s", self.path, error)
                self.last_save_error = str(error)
                self.last_save_succeeded = False
                return False
            finally:
                if tmp is not None:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass

    def list_notes(self) -> list[Note]:
        with self._lock:
            return sorted(self._notes, key=lambda n: n.updated_at, reverse=True)

    def get_note(self, note_id: str) -> Note | None:
        with self._lock:
            return next((n for n in self._notes if n.id == note_id), None)

    @property
    def active_note_id(self) -> str | None:
        with self._lock:
            return self._active_note_id

    def set_active_note(self, note_id: str) -> None:
        with self._lock:
            if any(n.id == note_id for n in self._notes):
                previous = self._active_note_id
                self._active_note_id = note_id
                if not self.save():
                    self._active_note_id = previous

    def ensure_active_note(self) -> Note:
        """Return the active note, or create an initial blank note if empty."""
        with self._lock:
            if self._active_note_id:
                existing = self.get_note(self._active_note_id)
                if existing is not None:
                    return existing
            if self._notes:
                first = self.list_notes()[0]
                self._active_note_id = first.id
                return first
            created = self.create_note(title="Nota 1", content="")
            return created

    def create_note(self, title: str = "Nova nota", content: str = "") -> Note:
        with self._lock:
            note = Note.new(title=title, content=content)
            self._notes.insert(0, note)
            self._active_note_id = note.id
            self.save()
            return note

    def update_note(
        self,
        note_id: str,
        *,
        title: str | None = None,
        content: str | None = None,
    ) -> Note | None:
        with self._lock:
            note = self.get_note(note_id)
            if note is None:
                return None
            changed = False
            if title is not None and title != note.title:
                note.title = title
                changed = True
            if content is not None and content != note.content:
                note.content = content
                changed = True
            if changed or not self.last_save_succeeded:
                note.updated_at = _now_iso()
                self.save()
            return note

    def delete_note(self, note_id: str) -> bool:
        with self._lock:
            previous_notes = self._notes
            previous_active = self._active_note_id
            before = len(previous_notes)
            self._notes = [n for n in self._notes if n.id != note_id]
            if len(self._notes) == before:
                return False
            if self._active_note_id == note_id:
                ordered = self.list_notes()
                self._active_note_id = ordered[0].id if ordered else None
            if not self.save():
                self._notes = previous_notes
                self._active_note_id = previous_active
                return False
            return True

    def _preserve_corrupt_file(self) -> Path | None:
        if not self.path.is_file():
            return None
        try:
            for suffix in range(1000):
                backup = self.path.with_name(
                    f"{self.path.name}.corrupt.{time.time_ns()}.{suffix}"
                )
                if backup.exists():
                    continue
                shutil.copy2(self.path, backup)
                return backup
            raise FileExistsError("could not allocate a unique notes backup name")
        except OSError as error:
            LOGGER.warning("Could not preserve corrupt notes file %s: %s", self.path, error)
            return None
