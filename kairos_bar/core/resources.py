"""Locate immutable application resources in source and installed layouts."""

from __future__ import annotations

from importlib import resources
from pathlib import Path
import sysconfig


def resource_candidates(*parts: str) -> tuple[Path, ...]:
    """Return packaged resources first, then checkout and legacy install paths.

    Wheels install the package as ordinary files, so ``importlib.resources``
    resolves resources from the actual installation location, including a
    per-user site-packages directory. The checkout and old data-files paths
    remain as compatibility fallbacks.
    """
    candidates: list[Path] = []
    try:
        package_resource = resources.files("kairos_bar").joinpath(*parts)
        candidates.append(Path(package_resource))
    except (ModuleNotFoundError, TypeError):
        # Zip-imported packages are not a supported GTK runtime layout: GTK's
        # CSS provider, icon theme and SQLite reader require filesystem paths.
        pass

    project_root = Path(__file__).resolve().parents[2]
    data_root = Path(sysconfig.get_path("data"))
    candidates.extend(
        (
            project_root.joinpath(*parts),
            data_root.joinpath("share", "kairos-bar", *parts),
        )
    )

    return tuple(dict.fromkeys(candidates))


def find_resource(*parts: str, required: bool = True) -> Path | None:
    """Find the first existing resource without assuming a checkout path."""
    for candidate in resource_candidates(*parts):
        if candidate.exists():
            return candidate
    if required:
        searched = ", ".join(str(path) for path in resource_candidates(*parts))
        raise FileNotFoundError(f"Kairos Bar resource not found: {searched}")
    return None


def icon_theme_path() -> Path | None:
    return find_resource("assets", "icons", required=False) or find_resource(
        "icons", required=False
    )
