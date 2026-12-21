"""Per-control glass: blur of the content behind a widget, inside the app.

GTK has no ``backdrop-filter``. ``GlassBackdrop`` draws the ``source`` widget
(the layer that sits *behind* the control, e.g. the chat messages) blurred,
aligned with the control's position and clipped to its shape; the control's own
CSS tint, border and highlight are painted on top. The optional Acrylic material
adds the two other ingredients of the effect: a saturation boost of what shows
through and a fine grain.

The compositor already blurs the *desktop* behind the whole window; this layer
blurs what is *inside* the window behind each control, independently of it.
"""

from __future__ import annotations

import os
import weakref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk

# Acrylic material defaults for controls.
ACRYLIC_SATURATION = 1.35
ACRYLIC_GRAIN = 0.07

_GRAIN_TILE = 96
_NO_OFFSET = Graphene.Vec4().init(0, 0, 0, 0)
_OPAQUE = Gdk.RGBA()
_OPAQUE.parse("rgb(0, 0, 0)")
_grain_cache: dict[int, Gdk.Texture] = {}
_saturation_cache: dict[float, Graphene.Matrix] = {}


def _grain_texture(strength: float) -> Gdk.Texture:
    """Tileable monochrome noise whose *strength is baked into the alpha channel*.

    The strength cannot be applied with ``push_opacity``: around a repeat node the
    renderer drew the grain at full contrast. A premultiplied texture with a low
    alpha behaves the same on every renderer. Built once per strength and shared.
    """
    alpha = max(1, min(255, round(strength * 255)))
    texture = _grain_cache.get(alpha)
    if texture is None:
        pixels = bytearray(_GRAIN_TILE * _GRAIN_TILE * 4)
        for index, value in enumerate(os.urandom(_GRAIN_TILE * _GRAIN_TILE)):
            premultiplied = value * alpha // 255  # same value in R, G and B: neutral grey
            base = index * 4
            pixels[base] = pixels[base + 1] = pixels[base + 2] = premultiplied
            pixels[base + 3] = alpha
        texture = Gdk.MemoryTexture.new(
            _GRAIN_TILE, _GRAIN_TILE, Gdk.MemoryFormat.R8G8B8A8_PREMULTIPLIED,
            GLib.Bytes.new(bytes(pixels)), _GRAIN_TILE * 4,
        )
        _grain_cache[alpha] = texture
    return texture


def _saturation_matrix(saturation: float) -> Graphene.Matrix:
    """GSK color matrix (column vectors, column-major) that scales saturation."""
    matrix = _saturation_cache.get(saturation)
    if matrix is None:
        lr, lg, lb = 0.2126, 0.7152, 0.0722
        k = 1.0 - saturation
        rows = [
            [lr * k + saturation, lg * k, lb * k, 0.0],
            [lr * k, lg * k + saturation, lb * k, 0.0],
            [lr * k, lg * k, lb * k + saturation, 0.0],
            [0.0, 0.0, 0.0, 1.0],
        ]
        matrix = Graphene.Matrix()
        matrix.init_from_float([rows[r][c] for c in range(4) for r in range(4)])
        _saturation_cache[saturation] = matrix
    return matrix

class GlassOverlay(Gtk.Overlay):
    """Overlay whose main child gets a hole under every registered glass control.

    A blurred copy drawn *over* the sharp content would still let the sharp text
    show through. Real frosted glass replaces what is behind it, so the main
    child is masked out inside each control's shape and only the blurred copy
    remains there.

    The holes are computed here, in the same snapshot that draws the controls,
    from their current allocation and transform. Computing them anywhere else
    (e.g. in the scroll's own cached snapshot) would lag one frame behind
    animated controls and let sharp text flicker at their edges.
    """

    __gtype_name__ = "KaiGlassOverlay"

    def __init__(self) -> None:
        super().__init__()
        self._glass = weakref.WeakSet()

    def register_glass(self, backdrop: "GlassBackdrop") -> None:
        self._glass.add(backdrop)

    def _holes(self) -> list[tuple[Graphene.Rect, float]]:
        holes = []
        for backdrop in tuple(self._glass):
            if not backdrop.get_mapped() or backdrop.get_root() is None:
                continue
            found, rect = backdrop.compute_bounds(self)
            if not found:
                continue
            # A revealer clips its child while it slides in or out: the hole must
            # not extend past what is actually painted.
            ancestor = backdrop.get_parent()
            while ancestor is not None and ancestor is not self:
                if isinstance(ancestor, Gtk.Revealer):
                    ok, bounds = ancestor.compute_bounds(self)
                    if ok:
                        rect = rect.intersection(bounds)[1] if rect.intersection(bounds)[0] else None
                    if rect is None:
                        break
                ancestor = ancestor.get_parent()
            if rect is None or rect.get_width() <= 0 or rect.get_height() <= 0:
                continue
            holes.append((rect, min(rect.get_width(), rect.get_height()) / 2.0))
        return holes

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        holes = self._holes() if hasattr(snapshot, "push_mask") else []
        main = self.get_child()
        child = self.get_first_child()
        while child is not None:
            if child is main and holes:
                snapshot.push_mask(Gsk.MaskMode.INVERTED_ALPHA)
                for rect, radius in holes:
                    shape = Gsk.RoundedRect()
                    shape.init_from_rect(rect, radius)
                    snapshot.push_rounded_clip(shape)
                    snapshot.append_color(_OPAQUE, rect)
                    snapshot.pop()
                snapshot.pop()
                self.snapshot_child(child, snapshot)
                snapshot.pop()
            else:
                self.snapshot_child(child, snapshot)
            child = child.get_next_sibling()


class GlassBackdrop(Gtk.Widget):
    """Desfoca o que está atrás deste widget, dentro do próprio chat.

    O GTK não tem backdrop-filter. Em vez disso, desenhamos a lista de mensagens
    (a ``source``) desfocada, alinhada com a posição deste widget e recortada na
    sua forma. Assim cada botão/contentor de vidro desfoca o texto que passa por
    baixo dele. Com ``fade`` ("top"/"bottom") o desfoque desvanece
    progressivamente, sem corte seco.
    """

    __gtype_name__ = "KaiGlassBackdrop"

    def __init__(
        self,
        source: Gtk.Widget,
        blur: float = 16.0,
        fade: str | None = None,
        saturation: float = 1.0,
        grain: float = 0.0,
        hole_in: GlassOverlay | None = None,
    ) -> None:
        super().__init__()
        self.set_can_target(False)
        self.set_can_focus(False)
        self._source = source
        self._blur = blur
        self._fade = fade
        self._saturation = saturation
        self._grain = grain
        if hole_in is not None:
            hole_in.register_glass(self)
        self._fade_px = (0.0, 1.0)
        self._paintable = Gtk.WidgetPaintable.new(source)
        # Weak reference: the paintable outlives this widget and still emits while
        # the window is torn down; a strong reference would also form a cycle.
        reference = weakref.ref(self)

        def invalidate(*_args) -> None:
            widget = reference()
            if widget is not None:
                try:
                    widget.queue_draw()
                except RuntimeError:  # already disposed during teardown
                    pass

        self._paintable.connect("invalidate-contents", invalidate)
        self._paintable.connect("invalidate-size", invalidate)

    def set_fade_px(self, near: float, far: float) -> None:
        """Pixels a partir da borda: opaco até ``near`` e transparente em ``far``."""
        if (near, far) != self._fade_px:
            self._fade_px = (near, far)
            self.queue_draw()

    @staticmethod
    def _alpha_stop(offset: float, alpha: float):
        color = Gdk.RGBA()
        color.parse(f"rgba(0, 0, 0, {alpha})")
        stop = Gsk.ColorStop()
        stop.offset = offset
        stop.color = color
        return stop

    def _draw_blurred_source(self, snapshot: Gtk.Snapshot, origin) -> None:
        snapshot.push_blur(self._blur)
        snapshot.save()
        snapshot.translate(Graphene.Point().init(-origin.x, -origin.y))
        self._paintable.snapshot(snapshot, self._source.get_width(), self._source.get_height())
        snapshot.restore()
        snapshot.pop()

    def _draw_grain(self, snapshot: Gtk.Snapshot, bounds) -> None:
        tile = Graphene.Rect().init(0, 0, _GRAIN_TILE, _GRAIN_TILE)
        snapshot.push_repeat(bounds, tile)
        snapshot.append_texture(_grain_texture(self._grain), tile)
        snapshot.pop()

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        width, height = self.get_width(), self.get_height()
        source = self._source
        if width <= 0 or height <= 0 or source.get_root() is None or not source.get_mapped():
            return
        found, origin = self.compute_point(source, Graphene.Point().init(0, 0))
        if not found:
            return
        bounds = Graphene.Rect().init(0, 0, width, height)
        if self._fade and hasattr(snapshot, "push_mask"):
            near = min(max(self._fade_px[0] / height, 0.0), 1.0)
            far = min(max(self._fade_px[1] / height, 0.0), 1.0)
            if self._fade == "top":
                stops = [
                    self._alpha_stop(0.0, 1.0), self._alpha_stop(near, 1.0),
                    self._alpha_stop(far, 0.0), self._alpha_stop(1.0, 0.0),
                ]
            else:
                stops = [
                    self._alpha_stop(0.0, 0.0), self._alpha_stop(1.0 - far, 0.0),
                    self._alpha_stop(1.0 - near, 1.0), self._alpha_stop(1.0, 1.0),
                ]
            snapshot.push_clip(bounds)
            snapshot.push_mask(Gsk.MaskMode.ALPHA)
            snapshot.append_linear_gradient(
                bounds, Graphene.Point().init(0, 0), Graphene.Point().init(0, height), stops
            )
            snapshot.pop()
            self._draw_blurred_source(snapshot, origin)
            snapshot.pop()
            snapshot.pop()
            return
        clip = Gsk.RoundedRect()
        clip.init_from_rect(bounds, min(width, height) / 2.0)
        snapshot.push_rounded_clip(clip)
        boosted = abs(self._saturation - 1.0) > 0.01
        if boosted:
            snapshot.push_color_matrix(_saturation_matrix(self._saturation), _NO_OFFSET)
        self._draw_blurred_source(snapshot, origin)
        if boosted:
            snapshot.pop()
        if self._grain > 0.0:
            self._draw_grain(snapshot, bounds)
        snapshot.pop()


class FadingScroll(Gtk.ScrolledWindow):
    """Lista de mensagens cujo conteúdo nítido desvanece sob o topo e o compositor.

    Complementa as faixas ``GlassBackdrop``: onde o texto nítido desaparece, surge
    a cópia desfocada, como no efeito de bordas do iOS (sem corte seco).
    """

    __gtype_name__ = "KaiFadingScroll"

    def __init__(self) -> None:
        super().__init__()
        self._top = (0.0, 0.0)
        self._bottom = (0.0, 0.0)

    def set_fades(self, top: tuple[float, float], bottom: tuple[float, float]) -> None:
        if (top, bottom) != (self._top, self._bottom):
            self._top, self._bottom = top, bottom
            self.queue_draw()

    def _snapshot_children(self, snapshot: Gtk.Snapshot) -> None:
        child = self.get_first_child()
        while child is not None:
            self.snapshot_child(child, snapshot)
            child = child.get_next_sibling()

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        width, height = self.get_width(), self.get_height()
        top_near, top_far = self._top
        bottom_near, bottom_far = self._bottom
        if not hasattr(snapshot, "push_mask") or height <= 0 or (top_far <= 0 and bottom_far <= 0):
            self._snapshot_children(snapshot)
            return

        def at(pixels: float) -> float:
            return min(max(pixels / height, 0.0), 1.0)

        stop = GlassBackdrop._alpha_stop
        stops = [stop(0.0, 0.0), stop(at(top_near), 0.0), stop(at(top_far), 1.0)]
        if bottom_far > 0:
            stops += [stop(1.0 - at(bottom_far), 1.0), stop(1.0 - at(bottom_near), 0.0), stop(1.0, 0.0)]
        else:
            stops.append(stop(1.0, 1.0))
        bounds = Graphene.Rect().init(0, 0, width, height)
        snapshot.push_mask(Gsk.MaskMode.ALPHA)
        snapshot.append_linear_gradient(
            bounds, Graphene.Point().init(0, 0), Graphene.Point().init(0, height), stops
        )
        snapshot.pop()
        self._snapshot_children(snapshot)
        snapshot.pop()

