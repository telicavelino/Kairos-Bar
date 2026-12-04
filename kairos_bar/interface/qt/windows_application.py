"""Windows Qt application entry point for the Kairos Bar beta."""

from __future__ import annotations

import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from kairos_bar.interface.qt.bar_window import APP_VERSION, KairosBarWindow
from kairos_bar.interface.qt.theme import apply_app_theme
from importlib.resources import files


def main() -> int:
    if sys.platform != "win32":
        raise SystemExit("The Windows dock is available only on Windows 11.")
    application = QApplication(sys.argv)
    application.setApplicationName("Kairos Bar")
    apply_app_theme(application, "dark")
    application.setOrganizationName("Kairos")
    application.setApplicationVersion(APP_VERSION)
    application.setQuitOnLastWindowClosed(True)
    application.setWindowIcon(QIcon(str(files("kairos_bar").joinpath("assets/kairos_bar.ico"))))
    window = KairosBarWindow()
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
