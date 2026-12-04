"""Platform-neutral preference and fallback contract for window backdrops."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re


class BackdropMode(str, Enum):
    ACRYLIC = "acrylic"
    OPAQUE = "opaque"


@dataclass(frozen=True, slots=True)
class BackdropPreferences:
    """User request; kept separate from what the current platform can render."""

    requested_mode: BackdropMode = BackdropMode.ACRYLIC
    tint_color: str = "#111111"
    tint_opacity_percent: int = 66

    def __post_init__(self) -> None:
        if not isinstance(self.requested_mode, BackdropMode):
            object.__setattr__(self, "requested_mode", BackdropMode(self.requested_mode))
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", self.tint_color):
            raise ValueError("tint_color must be a six-digit HEX color")
        if not 0 <= int(self.tint_opacity_percent) <= 100:
            raise ValueError("tint_opacity_percent must be between 0 and 100")
        object.__setattr__(self, "tint_opacity_percent", int(self.tint_opacity_percent))


@dataclass(frozen=True, slots=True)
class BackdropResolution:
    """Effective appearance plus an explanation, without changing preference."""

    requested: BackdropMode
    effective: BackdropMode
    reason: str = ""


def resolve_backdrop(
    preferences: BackdropPreferences,
    *,
    acrylic_supported: bool,
    native_call_succeeded: bool = True,
) -> BackdropResolution:
    """Resolve Acrylic support while retaining the user's requested setting."""
    if preferences.requested_mode is BackdropMode.OPAQUE:
        return BackdropResolution(BackdropMode.OPAQUE, BackdropMode.OPAQUE)
    if not acrylic_supported:
        return BackdropResolution(
            BackdropMode.ACRYLIC, BackdropMode.OPAQUE, "system-backdrop-unavailable"
        )
    if not native_call_succeeded:
        return BackdropResolution(
            BackdropMode.ACRYLIC, BackdropMode.OPAQUE, "system-backdrop-rejected"
        )
    return BackdropResolution(BackdropMode.ACRYLIC, BackdropMode.ACRYLIC)
