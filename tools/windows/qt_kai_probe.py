"""Run the standalone Qt proof window; this does not start the Linux dock."""

from __future__ import annotations

import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def main() -> int:
    try:
        from PySide6.QtWidgets import QApplication
    except ModuleNotFoundError as error:
        if error.name == "PySide6":
            raise SystemExit(
                "The Qt proof requires PySide6 in the selected virtual environment."
            ) from error
        raise

    from kairos_bar.interface.qt.probe_window import QtKaiProbeWindow

    app = QApplication(sys.argv)
    # Keep Qt objects alive until the neural worker has stopped and its
    # temporary state directory has been cleaned by the background reaper.
    app.setQuitOnLastWindowClosed(False)
    window = QtKaiProbeWindow()
    window.shutdown_finished.connect(app.quit)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
