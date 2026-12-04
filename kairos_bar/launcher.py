"""Select the native Kairos Bar frontend for the current desktop platform."""

from __future__ import annotations

import importlib
import sys


def main() -> int:
    """Launch Qt on Windows and the existing GTK application on Linux."""
    module_name = (
        "kairos_bar.interface.qt.windows_application"
        if sys.platform == "win32"
        else "kairos_bar.core.application"
    )
    application = importlib.import_module(module_name)
    return int(application.main())
