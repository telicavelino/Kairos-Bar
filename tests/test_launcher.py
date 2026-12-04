"""Platform launcher dispatch stays lazy and does not import both UI stacks."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from kairos_bar import launcher


class LauncherTests(unittest.TestCase):
    def test_windows_selects_qt_frontend(self):
        fake = SimpleNamespace(main=lambda: 7)
        with (
            patch("kairos_bar.launcher.sys.platform", "win32"),
            patch("kairos_bar.launcher.importlib.import_module", return_value=fake) as load,
        ):
            self.assertEqual(launcher.main(), 7)
        load.assert_called_once_with("kairos_bar.interface.qt.windows_application")

    def test_linux_keeps_gtk_frontend(self):
        fake = SimpleNamespace(main=lambda: 3)
        with (
            patch("kairos_bar.launcher.sys.platform", "linux"),
            patch("kairos_bar.launcher.importlib.import_module", return_value=fake) as load,
        ):
            self.assertEqual(launcher.main(), 3)
        load.assert_called_once_with("kairos_bar.core.application")


if __name__ == "__main__":
    unittest.main()
