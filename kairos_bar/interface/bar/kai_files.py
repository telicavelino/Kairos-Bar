"""Identificação e validação de ficheiros recebidos pelo Kai.

Responsabilidades:
- KaiFileType: enumeração das categorias oficiais (Imagem, Vídeo, Documento, Incompatível).
- KaiFileInfo: resultado da identificação, separando reconhecimento de capacidade de conversão.
- identify_file / identify_files: extensão, MIME, bytes mágicos e disponibilidade do conversor.
"""

from __future__ import annotations

import mimetypes
import os
import zipfile
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Sequence


# ---------------------------------------------------------------------------
# Tipos suportados
# ---------------------------------------------------------------------------

class KaiFileType(Enum):
    """Classificação oficial dos ficheiros reconhecidos pelo Kai."""

    IMAGE = auto()
    VIDEO = auto()
    DOCUMENT = auto()
    UNSUPPORTED = auto()


# ---------------------------------------------------------------------------
# Mapeamentos de extensão → tipo
# ---------------------------------------------------------------------------

_IMAGE_EXTENSIONS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".svg"})
_VIDEO_EXTENSIONS: frozenset[str] = frozenset({".mp4", ".webm", ".mkv", ".avi"})
_DOCUMENT_EXTENSIONS: frozenset[str] = frozenset({".pdf", ".docx", ".odt", ".txt"})

_EXTENSION_MAP: dict[str, KaiFileType] = (
    {ext: KaiFileType.IMAGE for ext in _IMAGE_EXTENSIONS}
    | {ext: KaiFileType.VIDEO for ext in _VIDEO_EXTENSIONS}
    | {ext: KaiFileType.DOCUMENT for ext in _DOCUMENT_EXTENSIONS}
)

_TYPE_LABELS: dict[KaiFileType, str] = {
    KaiFileType.IMAGE: "Imagem",
    KaiFileType.VIDEO: "Vídeo",
    KaiFileType.DOCUMENT: "Documento",
    KaiFileType.UNSUPPORTED: "Incompatível",
}

_MAGIC_PNG = b"\x89PNG\r\n\x1a\n"
_MAGIC_JPEG = b"\xff\xd8"
_MAGIC_BMP = b"BM"
_MAGIC_PDF = b"%PDF"
_MAGIC_EBML = b"\x1a\x45\xdf\xa3"  # MKV / WebM


# ---------------------------------------------------------------------------
# Resultado da identificação
# ---------------------------------------------------------------------------

@dataclass
class KaiFileInfo:
    """Resultado completo da identificação de um único ficheiro."""

    path: str
    file_type: KaiFileType
    extension: str
    mime: str
    size_bytes: int
    label: str
    error: str | None = None
    available_formats: list[str] = field(default_factory=list)
    missing_tool: str | None = None

    @property
    def is_compatible(self) -> bool:
        """Verdadeiro se o ficheiro foi reconhecido como formato válido da lista oficial."""
        return self.file_type != KaiFileType.UNSUPPORTED and self.error is None

    @property
    def can_convert(self) -> bool:
        """Verdadeiro se existe pelo menos um formato de saída processável."""
        return self.is_compatible and bool(self.available_formats)

    @property
    def filename(self) -> str:
        return os.path.basename(self.path)


# ---------------------------------------------------------------------------
# Verificações de conteúdo (bytes mágicos / estrutura)
# ---------------------------------------------------------------------------

def _check_magic(path: str, extension: str) -> str | None:
    """Valida a assinatura binária ou estrutura básica do ficheiro."""
    try:
        with open(path, "rb") as fh:
            header = fh.read(4096)
    except OSError as exc:
        return f"Não foi possível ler o ficheiro: {exc}"

    if extension == ".png":
        if not header.startswith(_MAGIC_PNG):
            return "Conteúdo não corresponde a uma imagem PNG válida."
    elif extension in (".jpg", ".jpeg"):
        if not header.startswith(_MAGIC_JPEG):
            return "Conteúdo não corresponde a uma imagem JPEG válida."
    elif extension == ".bmp":
        if not header.startswith(_MAGIC_BMP):
            return "Conteúdo não corresponde a uma imagem BMP válida."
    elif extension == ".webp":
        if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"WEBP":
            return "Conteúdo não corresponde a uma imagem WebP válida."
    elif extension == ".svg":
        if b"<svg" not in header.lower():
            return "Conteúdo não corresponde a uma imagem SVG válida."
    elif extension == ".pdf":
        if not header.startswith(_MAGIC_PDF):
            return "Conteúdo não corresponde a um documento PDF válido."
    elif extension in (".docx", ".odt"):
        if not header.startswith(b"PK") or not zipfile.is_zipfile(path):
            return f"Conteúdo não corresponde a um documento {extension.upper()} válido."
    elif extension == ".txt":
        if b"\x00" in header:
            return "O ficheiro .txt parece conter dados binários."
    elif extension == ".mp4":
        if len(header) < 8 or header[4:8] != b"ftyp":
            return "Conteúdo não corresponde a um vídeo MP4 válido."
    elif extension in (".webm", ".mkv"):
        if not header.startswith(_MAGIC_EBML):
            return f"Conteúdo não corresponde a um vídeo {extension.upper()} válido."
    elif extension == ".avi":
        if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"AVI ":
            return "Conteúdo não corresponde a um vídeo AVI válido."

    return None


# ---------------------------------------------------------------------------
# Função principal de identificação
# ---------------------------------------------------------------------------

def identify_file(path: str) -> KaiFileInfo:
    """Identifica e valida um único ficheiro.

    Separa o reconhecimento do ficheiro (formato válido) da capacidade real
    de conversão (ferramentas instaladas e destinos suportados).
    """
    from kairos_bar.interface.bar.kai_converters import get_supported_output_formats

    extension = os.path.splitext(path)[1].lower()
    mime, _ = mimetypes.guess_type(path)
    mime = mime or "application/octet-stream"

    if not os.path.exists(path):
        return KaiFileInfo(
            path=path,
            file_type=KaiFileType.UNSUPPORTED,
            extension=extension,
            mime=mime,
            size_bytes=0,
            label=_TYPE_LABELS[KaiFileType.UNSUPPORTED],
            error="O ficheiro não existe.",
        )

    try:
        size = os.path.getsize(path)
    except OSError as exc:
        return KaiFileInfo(
            path=path,
            file_type=KaiFileType.UNSUPPORTED,
            extension=extension,
            mime=mime,
            size_bytes=0,
            label=_TYPE_LABELS[KaiFileType.UNSUPPORTED],
            error=f"Não foi possível obter o tamanho do ficheiro: {exc}",
        )

    if size == 0:
        return KaiFileInfo(
            path=path,
            file_type=KaiFileType.UNSUPPORTED,
            extension=extension,
            mime=mime,
            size_bytes=0,
            label=_TYPE_LABELS[KaiFileType.UNSUPPORTED],
            error="O ficheiro está vazio.",
        )

    file_type = _EXTENSION_MAP.get(extension, KaiFileType.UNSUPPORTED)
    if file_type == KaiFileType.UNSUPPORTED:
        return KaiFileInfo(
            path=path,
            file_type=KaiFileType.UNSUPPORTED,
            extension=extension,
            mime=mime,
            size_bytes=size,
            label=_TYPE_LABELS[KaiFileType.UNSUPPORTED],
            error=f"Formato não suportado: {extension!r}." if extension else "Formato desconhecido.",
        )

    magic_error = _check_magic(path, extension)
    if magic_error:
        return KaiFileInfo(
            path=path,
            file_type=KaiFileType.UNSUPPORTED,
            extension=extension,
            mime=mime,
            size_bytes=size,
            label=_TYPE_LABELS[KaiFileType.UNSUPPORTED],
            error=magic_error,
        )

    formats, missing_tool = get_supported_output_formats(extension, file_type)
    return KaiFileInfo(
        path=path,
        file_type=file_type,
        extension=extension,
        mime=mime,
        size_bytes=size,
        label=_TYPE_LABELS[file_type],
        available_formats=formats,
        missing_tool=missing_tool,
    )


def identify_files(paths: Sequence[str]) -> list[KaiFileInfo]:
    """Identifica uma lista de ficheiros preservando a ordem original."""
    return [identify_file(p) for p in paths]
