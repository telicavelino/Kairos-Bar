"""Regression tests for the per-control glass (blur of the content behind a control)."""

import os
import tempfile
import time
import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, GLib, Graphene, Gtk

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

from kairos_bar.interface.bar import glass


def _pump(milliseconds: int) -> None:
    end = time.monotonic() + milliseconds / 1000.0
    context = GLib.MainContext.default()
    while time.monotonic() < end:
        while context.pending():
            context.iteration(False)
        time.sleep(0.005)


class GlassTests(unittest.TestCase):
    def setUp(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        if Image is None:
            self.skipTest("Pillow is required to read pixels back")
        css = Gtk.CssProvider()
        css.load_from_data(b".glass-test-dot { background-color: #ff0000; }")
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER
        )

    def _render(self, overlay, window):
        tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
        tmp.close()
        self.addCleanup(os.unlink, tmp.name)
        width, height = overlay.get_width(), overlay.get_height()
        snapshot = Gtk.Snapshot()
        Gtk.WidgetPaintable.new(overlay).snapshot(snapshot, width, height)
        # Explicit viewport: with None the image is cropped to the drawn content.
        viewport = Graphene.Rect().init(0, 0, width, height)
        window.get_native().get_renderer().render_texture(snapshot.to_node(), viewport).save_to_png(tmp.name)
        return Image.open(tmp.name).convert("RGBA")

    def _scene(self, *, with_holes):
        """A transparent layer holding two small red dots, and a glass control over one."""
        window = Gtk.Window()
        overlay = glass.GlassOverlay()
        layer = Gtk.Fixed()
        layer.set_size_request(240, 120)
        for x, y in ((116, 56), (20, 20)):  # under the control, and well outside it
            dot = Gtk.Box()
            dot.add_css_class("glass-test-dot")
            dot.set_size_request(8, 8)
            layer.put(dot, x, y)
        overlay.set_child(layer)
        control = glass.GlassBackdrop(
            layer, blur=12.0, hole_in=overlay if with_holes else None
        )
        control.set_halign(Gtk.Align.CENTER)
        control.set_valign(Gtk.Align.CENTER)
        control.set_size_request(100, 50)
        overlay.add_overlay(control)
        window.set_child(overlay)
        window.present()
        self.addCleanup(window.destroy)
        _pump(900)
        return overlay, window

    def test_sharp_content_does_not_show_through_a_glass_control(self):
        overlay, window = self._scene(with_holes=True)
        image = self._render(overlay, window)
        under_control = image.getpixel((120, 60))
        outside_control = image.getpixel((24, 24))
        # Outside the control the dot stays sharp and solid.
        self.assertEqual(outside_control[:3], (255, 0, 0))
        self.assertEqual(outside_control[3], 255)
        # Under it only a faint, blurred trace of the dot may remain.
        self.assertLess(under_control[3], 80, f"sharp content leaks through the glass: {under_control}")

    def test_without_the_hole_the_sharp_content_would_leak(self):
        # Guards the test above: it must be able to detect the bug it targets.
        overlay, window = self._scene(with_holes=False)
        under_control = self._render(overlay, window).getpixel((120, 60))
        self.assertEqual(under_control[:3], (255, 0, 0))
        self.assertEqual(under_control[3], 255)

    def test_grain_strength_is_baked_into_the_texture_and_cached(self):
        subtle = glass._grain_texture(0.07)
        self.assertIs(subtle, glass._grain_texture(0.07))
        self.assertIsNot(subtle, glass._grain_texture(0.2))
        self.assertEqual((subtle.get_width(), subtle.get_height()), (96, 96))

    def test_saturation_matrix_really_saturates_in_pixels(self):
        # Pixel check of the matrix convention: a transposed matrix turns this
        # colour into (255, 0, 90), a hue shift, instead of a more vivid red.
        window = Gtk.Window()
        window.present()
        self.addCleanup(window.destroy)
        _pump(500)
        original = Gdk.RGBA()
        original.red, original.green, original.blue, original.alpha = 0.78, 0.31, 0.24, 1.0
        area = Graphene.Rect().init(0, 0, 8, 8)
        snapshot = Gtk.Snapshot()
        snapshot.push_color_matrix(glass._saturation_matrix(1.8), glass._NO_OFFSET)
        snapshot.append_color(original, area)
        snapshot.pop()
        tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
        tmp.close()
        self.addCleanup(os.unlink, tmp.name)
        window.get_native().get_renderer().render_texture(snapshot.to_node(), area).save_to_png(tmp.name)
        red, green, blue, _ = Image.open(tmp.name).convert("RGBA").getpixel((4, 4))
        # Expected M * (199, 79, 61) for s = 1.8, clamped: (255, 60, 28).
        for got, want in ((red, 255), (green, 60), (blue, 28)):
            self.assertLessEqual(abs(got - want), 3, f"got {(red, green, blue)}")
        self.assertIs(glass._saturation_matrix(1.8), glass._saturation_matrix(1.8))


if __name__ == "__main__":
    unittest.main()
