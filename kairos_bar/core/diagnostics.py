"""Explicit, privacy-minimal diagnostic export contract.

This module never collects runtime data or sends anything. A caller must build
the report and explicitly ask for its JSON representation or save it.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import re


_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9_.+-]{1,80}$")


def _token(value: str, field: str) -> str:
    candidate = str(value)
    if not _SAFE_TOKEN.fullmatch(candidate):
        raise ValueError(f"{field} must be a short normalized token")
    return candidate


@dataclass(frozen=True, slots=True)
class DiagnosticIssue:
    """A stable error code; free-form logs and exception text are excluded."""

    code: str
    hresult: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", _token(self.code, "issue code"))
        if self.hresult:
            value = str(self.hresult)
            if not re.fullmatch(r"0x[0-9A-Fa-f]{8}", value):
                raise ValueError("hresult must use the normalized 0x1234ABCD form")
            object.__setattr__(self, "hresult", value.upper().replace("0X", "0x"))


@dataclass(frozen=True, slots=True)
class DiagnosticReport:
    """Small manually exportable snapshot containing only approved fields."""

    app_version: str
    os_family: str
    os_version: str
    architecture: str
    python_version: str
    capabilities: tuple[str, ...] = ()
    issues: tuple[DiagnosticIssue, ...] = ()
    schema_version: int = 1

    def __post_init__(self) -> None:
        for name in (
            "app_version",
            "os_family",
            "os_version",
            "architecture",
            "python_version",
        ):
            object.__setattr__(self, name, _token(getattr(self, name), name))
        object.__setattr__(
            self,
            "capabilities",
            tuple(sorted({_token(value, "capability") for value in self.capabilities})),
        )
        if not all(isinstance(issue, DiagnosticIssue) for issue in self.issues):
            raise TypeError("issues must contain DiagnosticIssue values")
        if self.schema_version != 1:
            raise ValueError("unsupported diagnostic schema version")

    def to_dict(self) -> dict[str, object]:
        """Return only the fixed schema; no paths, identity, content, or raw logs."""
        return {
            "schema_version": self.schema_version,
            "app_version": self.app_version,
            "os_family": self.os_family,
            "os_version": self.os_version,
            "architecture": self.architecture,
            "python_version": self.python_version,
            "capabilities": list(self.capabilities),
            "issues": [
                {"code": issue.code, **({"hresult": issue.hresult} if issue.hresult else {})}
                for issue in self.issues
            ],
        }

    def to_json(self) -> str:
        """Serialize for an explicit user-directed save or attachment."""
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n"
