"""Validated XDG locations and non-destructive migration helpers."""

from __future__ import annotations

import logging
import os
from pathlib import Path
import shutil
import sys


LOGGER = logging.getLogger(__name__)


def _xdg_home(variable: str, default: Path) -> Path:
    configured = os.environ.get(variable, "").strip()
    if configured:
        path = Path(configured).expanduser()
        if path.is_absolute():
            return path
        LOGGER.warning("Ignoring non-absolute %s value", variable)
    return default.expanduser()


def _windows_home(variable: str, fallback: Path) -> Path:
    configured = os.environ.get(variable, "").strip()
    if configured:
        path = Path(configured).expanduser()
        if path.is_absolute():
            return path
        LOGGER.warning("Ignoring non-absolute %s value", variable)
    return fallback.expanduser()


def config_home() -> Path:
    if sys.platform == "win32":
        return _windows_home("APPDATA", Path.home() / "AppData" / "Roaming")
    return _xdg_home("XDG_CONFIG_HOME", Path.home() / ".config")


def data_home() -> Path:
    if sys.platform == "win32":
        return _windows_home("LOCALAPPDATA", Path.home() / "AppData" / "Local")
    return _xdg_home("XDG_DATA_HOME", Path.home() / ".local" / "share")


def cache_home() -> Path:
    if sys.platform == "win32":
        return _windows_home("LOCALAPPDATA", Path.home() / "AppData" / "Local") / "Cache"
    return _xdg_home("XDG_CACHE_HOME", Path.home() / ".cache")


def app_config_dir(application: str | None = None) -> Path:
    return config_home() / (application or os.environ.get("KAIROS_APP_ID", "kairos-bar"))


def app_data_dir(application: str | None = None) -> Path:
    return data_home() / (application or os.environ.get("KAIROS_APP_ID", "kairos-bar"))


def app_cache_dir(application: str | None = None) -> Path:
    return cache_home() / (application or os.environ.get("KAIROS_APP_ID", "kairos-bar"))


def app_cache_path(*parts: str, preserve_legacy: bool = False) -> Path:
    target = app_cache_dir().joinpath(*parts)
    if preserve_legacy:
        legacy = Path.home() / ".cache" / "kairos-bar" / Path(*parts)
        if target != legacy and not target.exists() and legacy.is_dir():
            _copy_directory_if_missing(target, legacy)
    return target


def _copy_file_if_missing(target: Path, legacy: Path) -> bool:
    if target.exists() or target == legacy or not legacy.is_file():
        return target.exists()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(legacy, target)
    except OSError as error:
        LOGGER.warning(
            "Could not preserve existing data from %s at %s: %s",
            legacy,
            target,
            error,
        )
        return False
    LOGGER.info("Copied existing Kairos data to the configured XDG location")
    return True


def settings_file() -> Path:
    """Resolve settings under XDG_CONFIG_HOME, copying the legacy file if needed."""
    target = app_config_dir() / "settings.json"
    legacy = Path.home() / ".config" / "kairos-bar" / "settings.json"
    if _copy_file_if_missing(target, legacy):
        return target
    if target == legacy or not legacy.is_file():
        return target
    # If a custom config directory cannot be written, retain the readable legacy file.
    return legacy


def _copy_directory_if_missing(target: Path, legacy: Path) -> None:
    if target.exists() or target == legacy or not legacy.is_dir():
        return
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(legacy, target)
    except OSError as error:
        LOGGER.warning(
            "Could not preserve existing data directory %s at %s: %s",
            legacy,
            target,
            error,
        )
        return
    LOGGER.info("Copied existing Kairos data directory to the configured XDG location")


def app_data_path(*parts: str, preserve_legacy: bool = False) -> Path:
    """Return an app data path; optionally copy its former default location."""
    target = app_data_dir().joinpath(*parts)
    if preserve_legacy:
        legacy = Path.home() / ".local" / "share" / "kairos-bar" / Path(*parts)
        if target.suffix:
            _copy_file_if_missing(target, legacy)
        else:
            _copy_directory_if_missing(target, legacy)
    return target


def user_special_directory(name: str) -> Path | None:
    """Resolve the platform's user directory without assuming it exists."""
    if sys.platform == "win32":
        if name == "DIRECTORY_DOCUMENTS":
            configured = os.environ.get("USERPROFILE", "").strip()
            base = Path(configured).expanduser() if configured else Path.home()
            return base / "Documents"
        return None
    try:
        from gi.repository import GLib

        directory = getattr(GLib.UserDirectory, name)
        value = GLib.get_user_special_dir(directory)
    except (ImportError, AttributeError, TypeError, ValueError):
        return None
    if not value:
        return None
    path = Path(value).expanduser()
    return path if path.is_absolute() else None


def default_conversion_directory() -> Path:
    """Prefer the configured Documents directory; fall back to app data."""
    documents = user_special_directory("DIRECTORY_DOCUMENTS")
    if documents is not None:
        return documents / "Kairos Bar" / "Conversions"
    return app_data_dir() / "conversions"
