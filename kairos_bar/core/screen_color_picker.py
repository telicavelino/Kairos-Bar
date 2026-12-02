"""Screen pixel capture through the XDG Desktop Portal Screenshot interface."""

from __future__ import annotations

import logging

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

LOGGER = logging.getLogger(__name__)
PORTAL_BUS_NAME = "org.freedesktop.portal.Desktop"
PORTAL_OBJECT_PATH = "/org/freedesktop/portal/desktop"
SCREENSHOT_INTERFACE = "org.freedesktop.portal.Screenshot"
REQUEST_INTERFACE = "org.freedesktop.portal.Request"


class ScreenColorPicker:
    """Ask the desktop portal to let the user select one screen pixel.

    The portal owns the picker UI and permission checks. No screenshot or
    cursor-following color simulation is performed by Kairos-Bar.
    """

    def __init__(self, on_color, on_error) -> None:
        self.on_color = on_color
        self.on_error = on_error
        self.connection: Gio.DBusConnection | None = None
        self.proxy: Gio.DBusProxy | None = None
        self.subscription_id = 0
        self._cancellable = Gio.Cancellable()
        self._closed = False
        self._warned_unavailable = False

    def start(self) -> bool:
        if self._closed:
            return False
        try:
            self.connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self.proxy = Gio.DBusProxy.new_sync(
                self.connection,
                Gio.DBusProxyFlags.NONE,
                None,
                PORTAL_BUS_NAME,
                PORTAL_OBJECT_PATH,
                SCREENSHOT_INTERFACE,
                None,
            )
            self.proxy.call(
                "PickColor",
                GLib.Variant("(sa{sv})", ("", {})),
                Gio.DBusCallFlags.NONE,
                10_000,
                self._cancellable,
                self._on_pick_color_reply,
                None,
            )
            return True
        except (GLib.Error, RuntimeError, OSError, TypeError, ValueError) as error:
            self._report_error(f"Portal de captura de cores indisponível: {error}")
            return False

    def _on_pick_color_reply(self, proxy, result, _data) -> None:
        if self._closed:
            return
        try:
            request_path = proxy.call_finish(result).unpack()[0]
            assert self.connection is not None
            self.subscription_id = self.connection.signal_subscribe(
                PORTAL_BUS_NAME,
                REQUEST_INTERFACE,
                "Response",
                request_path,
                None,
                Gio.DBusSignalFlags.NONE,
                self._on_response,
                None,
            )
        except (GLib.Error, RuntimeError, OSError, AssertionError, IndexError, TypeError) as error:
            self._report_error(f"O portal não iniciou a seleção de cor: {error}")

    def _on_response(
        self, _connection, _sender, _path, _interface, _signal, parameters, _data
    ) -> None:
        self._unsubscribe()
        if self._closed:
            return
        try:
            response, results = parameters.unpack()
            if response == 1:
                self.on_error("Seleção de cor cancelada.", True)
                return
            if response != 0:
                self.on_error("O portal não conseguiu capturar a cor do pixel.", False)
                return
            red, green, blue = results["color"]
            self.on_color(
                f"#{round(red * 255):02X}{round(green * 255):02X}{round(blue * 255):02X}"
            )
        except (KeyError, TypeError, ValueError) as error:
            self._report_error(f"Resposta inválida do portal de cores: {error}")

    def _report_error(self, message: str) -> None:
        if self._warned_unavailable:
            return
        self._warned_unavailable = True
        self.on_error(message, False)

    def _unsubscribe(self) -> None:
        if self.connection is not None and self.subscription_id:
            try:
                self.connection.signal_unsubscribe(self.subscription_id)
            except (GLib.Error, RuntimeError):
                LOGGER.debug("Could not remove portal request subscription", exc_info=True)
            self.subscription_id = 0

    def close(self) -> None:
        """Cancel an outstanding portal request and release its signal observer."""
        if self._closed:
            return
        self._closed = True
        self._cancellable.cancel()
        self._unsubscribe()
        self.proxy = None
        self.connection = None
