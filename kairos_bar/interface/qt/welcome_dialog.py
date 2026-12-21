"""Kairos Welcome: shared HTML/CSS onboarding hosted by Qt WebEngine on Windows."""
from __future__ import annotations

import ctypes
from importlib.resources import files
from urllib.parse import unquote

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QLabel, QPushButton, QHBoxLayout, QWidget,
)


ALLOWED_DOWNLOADS = {
    "https://raw.githubusercontent.com/telicavelino/Kairos-Bar/main/browser-extension/releases/0.2.0/kairos-bar-browser-context-chromium-v0.2.0.zip",
    "https://raw.githubusercontent.com/telicavelino/Kairos-Bar/main/browser-extension/releases/0.2.0/kairos-bar-browser-context-firefox-v0.2.0.zip",
}


def _running_under_wine() -> bool:
    """Return True only when this Windows process is hosted by Wine."""
    win_dll = getattr(ctypes, "WinDLL", None)
    if win_dll is None:
        return False
    try:
        ntdll = win_dll("ntdll")
        return getattr(ntdll, "wine_get_version", None) is not None
    except (OSError, AttributeError):
        return False


def _create_web_view(parent):
    """Load WebEngine only when the first-run welcome is actually needed."""
    from PySide6.QtCore import Signal
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView

    class WelcomePage(QWebEnginePage):
        host_message = Signal(str)

        def acceptNavigationRequest(self, url: QUrl, navigation_type, is_main_frame: bool) -> bool:  # noqa: N802
            if url.scheme().lower() == "kairos" and url.host().lower() == "welcome":
                payload = unquote(url.path().lstrip("/"))
                if payload:
                    self.host_message.emit(payload)
                return False
            if url.scheme().lower() in {"http", "https"} and navigation_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
                QDesktopServices.openUrl(url)
                return False
            return super().acceptNavigationRequest(url, navigation_type, is_main_frame)

    view = QWebEngineView(parent)
    page = WelcomePage(view)
    settings = view.settings()
    settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
    settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
    view.setPage(page)
    return view, page


class WindowsWelcomeDialog(QDialog):
    """Present the shared onboarding; use a safe diagnostic fallback under Wine."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Kairos Bar — Bem-vindo")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(820, 560)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        # QtWebChannel's Shiboken extension currently aborts under Wine 11.
        # Do not import QtWebEngine there: keep native Windows on the full
        # shared HTML/CSS welcome and use this diagnostic-only Qt fallback.
        if _running_under_wine():
            self.view = None
            self.page = None
            self._build_wine_fallback(root)
            return

        self.view, self.page = _create_web_view(self)
        self.view.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.view.setStyleSheet("background: transparent; border: 0;")
        self.view.page().setBackgroundColor(QColor(0, 0, 0, 0))
        self.page.setBackgroundColor(QColor(0, 0, 0, 0))
        self.page.host_message.connect(self._handle_host_message)
        root.addWidget(self.view)

        html_path = files("kairos_bar").joinpath("assets/welcome/index.html")
        url = QUrl.fromLocalFile(str(html_path))
        url.setQuery("embedded=1&platform=windows&mode=practical")
        self.view.setUrl(url)

    def _build_wine_fallback(self, root: QVBoxLayout) -> None:
        surface = QWidget(self)
        surface.setStyleSheet(
            "QWidget { background: #101714; color: #f2f7f4; }"
            "QLabel#title { color: #ffffff; font-size: 25px; font-weight: 650; }"
            "QLabel#body { color: #b9c9c1; font-size: 14px; }"
            "QPushButton { background: #006747; color: white; border: 0;"
            " border-radius: 12px; padding: 11px 22px; font-weight: 600; }"
        )
        layout = QVBoxLayout(surface)
        layout.setContentsMargins(52, 44, 52, 38)
        layout.setSpacing(18)
        layout.addStretch(1)
        title = QLabel("Kairos Bar Synapse")
        title.setObjectName("title")
        body = QLabel(
            "Ambiente de compatibilidade Wine detetado.\n\n"
            "O Qt WebChannel usado pela apresentação HTML da tela de boas-vindas "
            "não está a funcionar neste Wine. A aplicação está a usar esta tela "
            "nativa temporária apenas para permitir testar a barra e o Kai.\n\n"
            "No Windows nativo, a experiência completa de boas-vindas HTML/CSS "
            "continua ativa."
        )
        body.setObjectName("body")
        body.setWordWrap(True)
        body.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(title)
        layout.addWidget(body)
        layout.addStretch(2)
        actions = QHBoxLayout()
        actions.addStretch(1)
        continue_button = QPushButton("Continuar teste")
        continue_button.clicked.connect(self.accept)
        actions.addWidget(continue_button)
        layout.addLayout(actions)
        root.addWidget(surface)

    def _handle_host_message(self, message: str) -> None:
        if message == "complete":
            QTimer.singleShot(900, self.accept)
        elif message == "close":
            self.reject()
        elif message.startswith("download:"):
            target = message.partition(":")[2]
            if target in ALLOWED_DOWNLOADS:
                QDesktopServices.openUrl(QUrl(target))
        elif message.startswith("mode:"):
            mode = message.partition(":")[2]
            if mode not in {"performance", "practical", "potato"}:
                return
            window = self.parentWidget()
            settings = getattr(window, "settings", None)
            if settings is not None:
                settings.setValue("backdrop/enabled", mode == "practical")
                settings.sync()
            apply_backdrop = getattr(window, "_apply_backdrop", None)
            if callable(apply_backdrop):
                apply_backdrop()
