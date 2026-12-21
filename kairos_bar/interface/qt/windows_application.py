"""Windows Qt application entry point for the Kairos Bar beta."""

from __future__ import annotations

import os
import sys
os.environ.setdefault("KAIROS_APP_ID", "kairos-bar-synapse")

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from kairos_bar.interface.qt.bar_window import APP_VERSION, KairosBarWindow
from kairos_bar.interface.qt.theme import apply_app_theme
from kairos_bar.interface.qt.welcome_dialog import WindowsWelcomeDialog
from importlib.resources import files


def main() -> int:
    if sys.platform != "win32":
        raise SystemExit("The Windows dock is available only on Windows 11.")
    application = QApplication(sys.argv)
    application.setApplicationName("Kairos Bar Synapse")
    apply_app_theme(application, "dark")
    application.setOrganizationName("Kairos")
    application.setApplicationVersion(APP_VERSION)
    application.setQuitOnLastWindowClosed(True)
    application.setWindowIcon(QIcon(str(files("kairos_bar").joinpath("assets/kairos_bar_synapse.ico"))))
    window = KairosBarWindow()
    window.show()
    welcome = WindowsWelcomeDialog(window)
    if not window.settings.value("welcome/completed", False, type=bool):
        def show_first_run_welcome():
            welcome.exec()
            window.settings.setValue("welcome/completed", True)
            window.settings.sync()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(650, show_first_run_welcome)
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
