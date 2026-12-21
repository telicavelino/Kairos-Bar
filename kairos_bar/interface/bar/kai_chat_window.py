"""Popover de conversa do Kai, com inferência local sob demanda."""

from __future__ import annotations

import shutil
import subprocess
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk

from kairos_bar.core.synapse_runtime import SynapseRuntime, SynapseRuntimeError
from kairos_bar.core.theme import THEME_WHITE, ThemeManager
from kairos_bar.interface.bar.glass import (
    ACRYLIC_GRAIN,
    ACRYLIC_SATURATION,
    FadingScroll,
    GlassBackdrop,
    GlassOverlay,
)
from kairos_bar.interface.bar.window_opacity import selectors_painted_with

SYSTEM_PROMPT = (
    "És Kai, o companheiro integrado na Kairos Bar. Nunca te apresentes como Synapse "
    "nem menciones o nome ou tamanho do modelo. Responde em português claro, com "
    "rigor, humildade e utilidade. Sê direto, explica quando necessário e admite "
    "quando não sabes. Não inventes fontes, factos ou capacidades."
)

# Blur of the content behind each control (px). Every button and text box uses the
# same strength; the quick-action chips are the strongest, as they sit right over
# the messages.
CONTROL_BLUR = 22.0
CHIP_BLUR = 28.0

# Texto da pílula do topo quando o Kai está livre (nome do contacto, como no iMessage).
_IDLE_STATUS = "Kai"

# Estilo iMessage com vidro. O GTK não tem backdrop-filter: o desfoque real do fundo
# vem do compositor/extensão (kairos-blur), por isso as superfícies são translúcidas
# e o raio do blur segue a configuração "blur_radius" da barra.
_CHAT_CSS = """
.kairos-chat-popover {
  background: transparent;
  background-image: none;
  box-shadow: none;
  border: none;
  outline: none;
}
.kairos-chat-popover > contents {
  padding: 0;
  background-color: transparent;
  background-image: none;
  color: __FG__;
  border: none;
  border-radius: 30px;
  box-shadow: 0 18px 48px rgba(0, 0, 0, 0.42);
}
.kairos-chat-popover > arrow {
  background-color: __SURFACE_BG__;
  background-image: none;
  border: 1px solid __GLASS_BORDER__;
  box-shadow: none;
}
.kairos-chat-popover .kai-chat-surface {
  min-width: 414px;
  min-height: 496px;
  padding: 0;
  background-color: __SURFACE_BG__;
  background-image: linear-gradient(180deg, __SURFACE_HI__ 0%, rgba(255, 255, 255, 0) 40%);
  color: __FG__;
  border: 1px solid __GLASS_BORDER__;
  border-radius: 30px;
  box-shadow: inset 0 1px 0 __INNER_HI__;
}

/* ---------- Topo: voltar, avatar + pílula do nome, ação ---------- */
.kairos-chat-popover button.kai-chat-glass,
.kairos-chat-popover button.kai-chat-glass:focus {
  min-width: 38px;
  min-height: 38px;
  padding: 0;
  border-radius: 999px;
  background-color: __GLASS_BG__;
  background-image: linear-gradient(180deg, __GLASS_HI__, rgba(255, 255, 255, 0));
  color: __FG__;
  border: 1px solid __GLASS_BORDER__;
  box-shadow: 0 3px 12px rgba(0, 0, 0, 0.16), inset 0 1px 0 __INNER_HI__;
  outline: none;
  transition: background-color 90ms ease;
}
.kairos-chat-popover button.kai-chat-glass:hover {
  background-color: __GLASS_BG_HOVER__;
  background-image: linear-gradient(180deg, __GLASS_HI__, rgba(255, 255, 255, 0));
  color: __FG__;
}
.kairos-chat-popover button.kai-chat-glass:active {
  background-color: __GLASS_BG_ACTIVE__;
  background-image: linear-gradient(180deg, __GLASS_HI__, rgba(255, 255, 255, 0));
  color: __FG__;
}
.kairos-chat-popover button.kai-chat-glass:disabled {
  opacity: 0.45;
}
.kairos-chat-popover drawingarea.kai-chat-avatar-big {
  min-width: 56px;
  min-height: 56px;
  border-radius: 999px;
  background-color: #000000;
  background-image: none;
  color: #FFFFFF;
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.35), inset 0 0 0 1px rgba(255, 255, 255, 0.12);
}
.kairos-chat-popover box.kai-chat-name-pill {
  padding: 4px 14px;
  border-radius: 999px;
  background-color: __GLASS_BG__;
  background-image: linear-gradient(180deg, __GLASS_HI__, rgba(255, 255, 255, 0));
  border: 1px solid __GLASS_BORDER__;
  box-shadow: 0 3px 12px rgba(0, 0, 0, 0.16), inset 0 1px 0 __INNER_HI__;
}
.kairos-chat-popover label.kai-chat-name {
  font-weight: 700;
  font-size: 14px;
  color: __FG__;
}
/* ---------- Balões ---------- */
.kairos-chat-popover label.kai-chat-bubble-text {
  font-size: 14px;
  padding: 10px 15px;
  border: none;
  box-shadow: none;
}
.kairos-chat-popover label.kai-chat-bubble-text.kai-chat-bubble-assistant {
  border-radius: 20px 20px 20px 6px;
  background-color: __RECV_BG__;
  background-image: none;
  color: __RECV_FG__;
}
.kairos-chat-popover label.kai-chat-bubble-text.kai-chat-bubble-user {
  border-radius: 20px 20px 6px 20px;
  background-color: #1ED760;
  background-image: linear-gradient(180deg, #2BE06C, #1ED760);
  color: #04170B;
}
.kairos-chat-popover label.kai-chat-sender {
  font-size: 11px;
  font-weight: 600;
  color: __MUTED__;
}
.kairos-chat-popover drawingarea.kai-chat-avatar-small {
  min-width: 28px;
  min-height: 28px;
}

/* ---------- Ações rápidas (revelam-se com o botão +) ---------- */
.kairos-chat-popover button.kai-chat-suggestion,
.kairos-chat-popover button.kai-chat-suggestion:focus,
.kairos-chat-popover button.kai-chat-suggestion:active {
  background-color: __GLASS_BG__;
  background-image: linear-gradient(180deg, __GLASS_HI__, rgba(255, 255, 255, 0));
  color: __FG__;
  border: 1px solid __GLASS_BORDER__;
  outline: none;
  border-radius: 999px;
  padding: 7px 13px;
  font-size: 12.5px;
  font-weight: 500;
  box-shadow: inset 0 1px 0 __INNER_HI__;
  transition: background-color 90ms ease;
}
.kairos-chat-popover button.kai-chat-suggestion:hover {
  background-color: __GLASS_BG_HOVER__;
  color: __FG__;
}

.kairos-chat-popover flowbox,
.kairos-chat-popover flowboxchild {
  padding: 0;
  background: transparent;
}

/* ---------- Compositor: + , pílula de vidro e enviar ---------- */
.kairos-chat-popover .kai-chat-composer {
  padding: 0;
  background: transparent;
  border: none;
  box-shadow: none;
}
.kairos-chat-popover box.kai-chat-composer-pill {
  min-height: 38px;
  padding: 0 14px;
  border-radius: 999px;
  background-color: __GLASS_BG__;
  background-image: linear-gradient(180deg, __GLASS_HI__, rgba(255, 255, 255, 0));
  border: 1px solid __GLASS_BORDER__;
  box-shadow: 0 3px 12px rgba(0, 0, 0, 0.14), inset 0 1px 0 __INNER_HI__;
}
.kairos-chat-popover box.kai-chat-composer-pill:focus-within {
  border-color: __RING__;
}
.kairos-chat-popover entry.kai-chat-prompt,
.kairos-chat-popover entry.kai-chat-prompt:focus,
.kairos-chat-popover entry.kai-chat-prompt:focus-within {
  padding: 6px 2px;
  min-height: 22px;
  background-color: transparent;
  background-image: none;
  color: __FG__;
  border: none;
  box-shadow: none;
  outline: none;
}
.kairos-chat-popover entry.kai-chat-prompt text placeholder {
  color: __MUTED__;
  opacity: 1;
}
/* Botão enviar: independente e sólido; só aparece quando há texto. */
.kairos-chat-popover button.kai-chat-send,
.kairos-chat-popover button.kai-chat-send:focus {
  min-width: 38px;
  min-height: 38px;
  margin: 0;
  padding: 0;
  border-radius: 999px;
  background-color: #1ED760;
  background-image: linear-gradient(180deg, #2BE06C, #1ED760);
  color: #04170B;
  border: none;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.22), inset 0 1px 0 rgba(255, 255, 255, 0.18);
  outline: none;
  opacity: 0;
  transform: scale(0.55);
  transition: opacity 240ms ease-in-out, transform 360ms cubic-bezier(0.2, 0.9, 0.25, 1);
}
.kairos-chat-popover button.kai-chat-send.kai-chat-send-visible {
  opacity: 1;
  transform: scale(1);
}
.kairos-chat-popover button.kai-chat-send:hover {
  background-image: linear-gradient(180deg, #4AE783, #2BE06C);
}
.kairos-chat-popover button.kai-chat-send.kai-chat-send-visible:active {
  background-image: linear-gradient(180deg, #1BC457, #19AE4E);
  transform: scale(0.94);
}
.kairos-chat-popover button.kai-chat-send.kai-chat-send-visible:disabled {
  opacity: 0.45;
}
"""

_THEME_TOKENS = {
    "dark": {
        "__FG__": "#F5F7FA",
        "__MUTED__": "rgba(235, 240, 245, 0.62)",
        "__SURFACE_BG__": "rgba(22, 25, 24, 0.34)",
        "__SURFACE_HI__": "rgba(255, 255, 255, 0.07)",
        "__INNER_HI__": "rgba(255, 255, 255, 0.11)",
        "__GLASS_BG__": "rgba(255, 255, 255, 0.10)",
        "__GLASS_BG_HOVER__": "rgba(255, 255, 255, 0.17)",
        "__GLASS_BG_ACTIVE__": "rgba(255, 255, 255, 0.24)",
        "__GLASS_HI__": "rgba(255, 255, 255, 0.07)",
        "__GLASS_BORDER__": "rgba(255, 255, 255, 0.03)",
        "__RECV_BG__": "rgba(48, 53, 51, 0.94)",
        "__RECV_FG__": "#FFFFFF",
        "__RING__": "rgba(30, 215, 96, 0.80)",
        "__SEND_FG__": "#FFFFFF",
    },
    "light": {
        "__FG__": "#0B0B0F",
        "__MUTED__": "rgba(60, 60, 67, 0.62)",
        "__SURFACE_BG__": "rgba(255, 255, 255, 0.30)",
        "__SURFACE_HI__": "rgba(255, 255, 255, 0.55)",
        "__INNER_HI__": "rgba(255, 255, 255, 0.85)",
        "__GLASS_BG__": "rgba(255, 255, 255, 0.46)",
        "__GLASS_BG_HOVER__": "rgba(255, 255, 255, 0.62)",
        "__GLASS_BG_ACTIVE__": "rgba(255, 255, 255, 0.76)",
        "__GLASS_HI__": "rgba(255, 255, 255, 0.60)",
        "__GLASS_BORDER__": "rgba(255, 255, 255, 0.72)",
        "__RECV_BG__": "#E9E9EB",
        "__RECV_FG__": "#000000",
        "__RING__": "rgba(30, 215, 96, 0.70)",
        "__SEND_FG__": "#063A19",
    },
}


def _build_chat_css(is_white: bool) -> str:
    css = _CHAT_CSS
    for token, value in _THEME_TOKENS["light" if is_white else "dark"].items():
        css = css.replace(token, value)
    return css


# Theme the chat stylesheet was last built with, so the window-opacity preference
# lifts exactly the surface the chat is actually painting.
_chat_is_white = False


def chat_surface_background() -> tuple[list[str], str]:
    """Selectors and color of the chat's translucent window background."""
    token = _THEME_TOKENS["light" if _chat_is_white else "dark"]["__SURFACE_BG__"]
    return selectors_painted_with(_build_chat_css(_chat_is_white), token), token



class KaiChatWindow(Gtk.Popover):
    """Popover de chat ancorado diretamente no widget do Kai."""

    def __init__(self, parent: Gtk.Window, kai_widget: Gtk.Widget, bar_position: str = "bottom") -> None:
        super().__init__()
        self._parent_window = parent
        self._runtime = SynapseRuntime()
        self._history: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        self._busy = False
        self._shutting_down = False
        self._idle_unload_source = 0

        self.add_css_class("kairos-chat-popover")
        self.set_autohide(True)
        self.set_can_focus(True)
        self.set_has_arrow(True)
        self.set_position(Gtk.PositionType.TOP if bar_position == "bottom" else Gtk.PositionType.BOTTOM)
        self.set_size_request(420, 500)
        self.set_parent(kai_widget)
        # Kai stays awake (even during the sleep schedule) while the chat is
        # visible, and goes back to sleep as soon as it closes.
        self._kai_widget = kai_widget
        self.connect("map", lambda *_: self._set_kai_chat_open(True))
        self.connect("closed", lambda *_: self._set_kai_chat_open(False))
        self.connect("unmap", lambda *_: self._set_kai_chat_open(False))

        display = Gdk.Display.get_default()
        if display is not None:
            provider = Gtk.CssProvider()
            global _chat_is_white
            _chat_is_white = ThemeManager().theme == THEME_WHITE
            provider.load_from_data(_build_chat_css(_chat_is_white))
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1
            )
            self._css_provider = provider

        # A lista de mensagens ocupa toda a altura e passa POR BAIXO do topo e do
        # compositor, que ficam em camadas de vidro por cima (sem cortes secos).
        root = GlassOverlay()
        self._root = root
        root.add_css_class("kai-chat-surface")
        # O CSS deste GTK não tem "overflow": o recorte nos cantos redondos faz-se pela API.
        root.set_overflow(Gtk.Overflow.HIDDEN)
        self.set_child(root)

        self._conversation = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=11)
        self._conversation.set_valign(Gtk.Align.START)
        self._conversation.set_margin_start(12)
        self._conversation.set_margin_end(12)
        self._scroll = FadingScroll()
        self._scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._scroll.set_vexpand(True)
        self._scroll.set_child(self._conversation)
        root.set_child(self._scroll)
        bottom = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        # Topo no estilo do iMessage: voltar | avatar + pílula do nome | ação.
        header = Gtk.CenterBox()
        back_button = self._glass_icon_button("chevron-left-symbolic", "Fechar")
        back_button.connect("clicked", lambda *_: self.popdown())
        header.set_start_widget(self._glass(back_button))

        identity = Gtk.Overlay()
        avatar = Gtk.DrawingArea()
        avatar.add_css_class("kai-chat-avatar-big")
        avatar.set_size_request(56, 56)
        avatar.set_halign(Gtk.Align.CENTER)
        avatar.set_valign(Gtk.Align.START)
        avatar.set_margin_bottom(40)
        gaze = {"x": 0.0, "y": 0.0}

        def draw_kai_avatar(_area, context, width: int, height: int) -> None:
            center_x, center_y = width / 2.0, height / 2.0
            # Desenha o fundo diretamente: o CSS do DrawingArea não estava
            # a pintar o círculo de forma consistente no GTK.
            context.arc(center_x, center_y, min(width, height) / 2.0, 0, 6.283185307179586)
            context.set_source_rgb(0.0, 0.0, 0.0)
            context.fill()

            eye_size = 10.0
            context.set_source_rgb(1.0, 1.0, 1.0)
            for side in (-1.0, 1.0):
                x = center_x + side * 8.0 + gaze["x"] - eye_size / 2.0
                y = center_y + gaze["y"] - eye_size / 2.0
                radius = 2.2
                context.new_sub_path()
                context.arc(x + eye_size - radius, y + radius, radius, -1.5708, 0)
                context.arc(x + eye_size - radius, y + eye_size - radius, radius, 0, 1.5708)
                context.arc(x + radius, y + eye_size - radius, radius, 1.5708, 3.1416)
                context.arc(x + radius, y + radius, radius, 3.1416, 4.7124)
                context.close_path()
                context.fill()

        avatar.set_draw_func(draw_kai_avatar)
        avatar_motion = Gtk.EventControllerMotion()

        def track_avatar_gaze(_controller, x: float, y: float) -> None:
            center_x = self.get_width() / 2.0
            gaze["x"] = max(-3.0, min(3.0, (x - center_x) * 0.025))
            gaze["y"] = max(-3.0, min(3.0, (y - 28.0) * 0.025))
            avatar.queue_draw()
        avatar_motion.connect("motion", track_avatar_gaze)
        self.add_controller(avatar_motion)
        identity.set_child(avatar)
        name_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        name_pill.add_css_class("kai-chat-name-pill")
        name_pill.set_halign(Gtk.Align.CENTER)
        name_pill.set_valign(Gtk.Align.END)
        self._status = Gtk.Label(label=_IDLE_STATUS)
        self._status.add_css_class("kai-chat-name")
        self._status.add_css_class("kai-chat-status")
        name_pill.append(self._status)
        identity.add_overlay(self._glass(name_pill))
        header.set_center_widget(identity)

        self._new_chat_button = self._glass_icon_button("notebook-pen-symbolic", "Nova conversa")
        self._new_chat_button.connect("clicked", lambda *_: self._new_conversation())
        header.set_end_widget(self._glass(self._new_chat_button))
        header.set_valign(Gtk.Align.START)
        header.set_margin_top(12)
        header.set_margin_start(12)
        header.set_margin_end(12)
        self._header = header

        suggestions = Gtk.FlowBox()
        suggestions.set_selection_mode(Gtk.SelectionMode.NONE)
        suggestions.set_max_children_per_line(2)
        suggestions.set_min_children_per_line(1)
        suggestions.set_row_spacing(5)
        suggestions.set_column_spacing(5)
        suggestions.set_homogeneous(False)
        for label, action in (
            ("Resumir texto na tela", self._summarize_screen_selection),
            ("Resumir texto copiado", lambda: self._use_clipboard("Resume este texto de forma clara e organizada:")),
            ("Explicar texto copiado", lambda: self._use_clipboard("Explica este texto de forma simples, sem perder o rigor:")),
            ("Traduzir texto copiado", lambda: self._use_clipboard("Traduz este texto para português:")),
            ("Ajudar com código", lambda: self._set_prompt("Ajuda-me a compreender ou resolver este código:")),
        ):
            button = Gtk.Button(label=label)
            button.add_css_class("kai-chat-suggestion")
            button.connect("clicked", lambda _button, callback=action: callback())
            suggestions.insert(self._glass(button, blur=CHIP_BLUR), -1)
        # As ações rápidas ficam recolhidas e abrem com o botão "+", como em iMessage.
        self._suggestions_revealer = Gtk.Revealer()
        self._suggestions_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_UP)
        self._suggestions_revealer.set_reveal_child(False)
        self._suggestions_revealer.set_child(suggestions)
        bottom.append(self._suggestions_revealer)

        composer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        composer.add_css_class("kai-chat-composer")
        plus_button = self._glass_icon_button("plus-symbolic", "Ações rápidas")
        plus_button.set_valign(Gtk.Align.END)
        plus_button.connect(
            "clicked",
            lambda *_: self._suggestions_revealer.set_reveal_child(
                not self._suggestions_revealer.get_reveal_child()
            ),
        )
        # Só o + e a caixa de texto são vidro (com desfoque das mensagens por trás).
        composer.append(self._glass(plus_button))

        pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        pill.add_css_class("kai-chat-composer-pill")
        pill.set_hexpand(True)
        self._prompt = Gtk.Entry()
        self._prompt.set_hexpand(True)
        self._prompt.set_has_frame(False)
        self._prompt.set_placeholder_text("Fala comigo…")
        self._prompt.add_css_class("kai-chat-prompt")
        self._prompt.connect("activate", self._on_send)
        self._prompt.connect("changed", self._on_prompt_changed)
        pill.append(self._prompt)
        pill_glass = self._glass(pill)
        pill_glass.set_margin_start(8)
        composer.append(pill_glass)

        # Enviar: botão independente (como o +), só visível com texto. O revelador
        # desliza da direita e a caixa de texto encolhe em sincronia; o botão
        # entra com opacidade + escala (CSS), à maneira do macOS.
        self._send_button = Gtk.Button()
        send_icon = Gtk.Image.new_from_icon_name("send-horizontal-symbolic")
        send_icon.set_pixel_size(18)
        self._send_button.set_child(send_icon)
        self._send_button.set_size_request(38, 38)
        self._send_button.set_valign(Gtk.Align.END)
        self._send_button.set_hexpand(False)
        self._send_button.set_vexpand(False)
        self._send_button.set_margin_start(8)
        self._send_button.add_css_class("kai-chat-send")
        self._send_button.set_tooltip_text("Enviar")
        self._send_button.connect("clicked", self._on_send)
        self._send_revealer = Gtk.Revealer()
        self._send_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_LEFT)
        self._send_revealer.set_transition_duration(340)
        self._send_revealer.set_valign(Gtk.Align.END)
        self._send_revealer.set_reveal_child(False)
        self._send_revealer.set_child(self._send_button)
        composer.append(self._send_revealer)
        bottom.append(composer)

        bottom.set_valign(Gtk.Align.END)
        bottom.set_margin_start(12)
        bottom.set_margin_end(12)
        bottom.set_margin_bottom(14)
        self._bottom = bottom
        # Faixa de desfoque progressivo só por trás do topo. Em baixo não há faixa:
        # as mensagens passam nítidas atrás do + e da caixa de texto, que é que
        # as desfocam (vidro), como no iMessage.
        self._top_band = GlassBackdrop(self._conversation, blur=28.0, fade="top")
        self._top_band.set_valign(Gtk.Align.START)
        self._insets = (-1, -1)
        for layer in (self._top_band, header, bottom):
            root.add_overlay(layer)
        bottom.add_tick_callback(self._sync_insets)

        key_controller = Gtk.EventControllerKey()
        key_controller.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_controller)

    def _glass(self, widget: Gtk.Widget, blur: float = CONTROL_BLUR) -> Gtk.Overlay:
        """Envolve um widget num contentor que desfoca as mensagens por trás dele."""
        holder = Gtk.Overlay()
        holder.set_child(GlassBackdrop(
            self._conversation, blur=blur,
            saturation=ACRYLIC_SATURATION, grain=ACRYLIC_GRAIN, hole_in=self._root,
        ))
        holder.add_overlay(widget)
        holder.set_measure_overlay(widget, True)
        holder.set_halign(widget.get_halign())
        holder.set_valign(widget.get_valign())
        holder.set_hexpand(widget.get_hexpand())
        holder.set_vexpand(widget.get_vexpand())
        return holder

    def _sync_insets(self, _widget, _clock) -> bool:
        """Mantém as mensagens livres do topo/compositor, que flutuam por cima."""
        top = self._header.get_height() + self._header.get_margin_top()
        bottom = self._bottom.get_height() + self._bottom.get_margin_bottom()
        if top > 0 and bottom > 0 and (top, bottom) != self._insets:
            self._insets = (top, bottom)
            self._conversation.set_margin_top(top + 4)
            self._conversation.set_margin_bottom(bottom + 6)
            top_fade = (top * 0.45, top + 14.0)
            self._scroll.set_fades(top_fade, (0.0, 0.0))
            self._top_band.set_fade_px(*top_fade)
            self._top_band.set_size_request(-1, int(top_fade[1]) + 6)
        return GLib.SOURCE_CONTINUE

    @staticmethod
    def _glass_icon_button(icon_name: str, tooltip: str) -> Gtk.Button:
        button = Gtk.Button()
        icon = Gtk.Image.new_from_icon_name(icon_name)
        icon.set_pixel_size(18)
        button.set_child(icon)
        button.set_size_request(38, 38)
        button.set_valign(Gtk.Align.START)
        button.set_halign(Gtk.Align.CENTER)
        button.set_hexpand(False)
        button.set_vexpand(False)
        button.add_css_class("kai-chat-glass")
        button.set_tooltip_text(tooltip)
        return button

    def _on_prompt_changed(self, entry: Gtk.Entry) -> None:
        has_text = bool(entry.get_text().strip())
        if has_text:
            self._send_button.add_css_class("kai-chat-send-visible")
        else:
            self._send_button.remove_css_class("kai-chat-send-visible")
        self._send_revealer.set_reveal_child(has_text)

    def _new_conversation(self) -> None:
        if self._busy or self._shutting_down:
            return
        child = self._conversation.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            self._conversation.remove(child)
            child = next_child
        # Uma conversa nova é também uma sessão Synapse nova: libertar
        # imediatamente o modelo anterior e voltar ao arranque sob demanda.
        self._runtime.shutdown()
        self._runtime = SynapseRuntime()
        self._history = [{"role": "system", "content": SYSTEM_PROMPT}]
        self._status.set_text(_IDLE_STATUS)
        self._prompt.grab_focus()

    def present(self) -> None:
        if self._shutting_down:
            return
        if self.get_visible():
            self.popdown()
            return
        self._parent_window.present()
        self.popup()
        self._prompt.grab_focus()

    def _append_message(self, role: str, content: str) -> None:
        is_user = role == "user"
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        row.set_halign(Gtk.Align.END if is_user else Gtk.Align.START)
        if not is_user:
            # Avatar compacto do Kai: círculo preto e apenas os dois olhos,
            # sem a imagem/logótipo da aplicação por baixo.
            avatar = Gtk.DrawingArea()
            avatar.add_css_class("kai-chat-avatar-small")
            avatar.set_size_request(28, 28)
            avatar.set_valign(Gtk.Align.END)

            def draw_small_kai_avatar(_area, context, width: int, height: int) -> None:
                center_x, center_y = width / 2.0, height / 2.0
                context.arc(center_x, center_y, min(width, height) / 2.0, 0, 6.283185307179586)
                context.set_source_rgb(0.0, 0.0, 0.0)
                context.fill()

                # Os centros dos olhos são espelhados em torno do centro do círculo.
                eye_size = 5.5
                eye_radius = 1.3
                eye_offset = 4.5
                eye_y = center_y - eye_size / 2.0
                context.set_source_rgb(1.0, 1.0, 1.0)
                for eye_x in (center_x - eye_offset - eye_size / 2.0,
                              center_x + eye_offset - eye_size / 2.0):
                    context.new_sub_path()
                    context.arc(eye_x + eye_size - eye_radius, eye_y + eye_radius, eye_radius, -1.5708, 0)
                    context.arc(eye_x + eye_size - eye_radius, eye_y + eye_size - eye_radius, eye_radius, 0, 1.5708)
                    context.arc(eye_x + eye_radius, eye_y + eye_size - eye_radius, eye_radius, 1.5708, 3.1416)
                    context.arc(eye_x + eye_radius, eye_y + eye_radius, eye_radius, 3.1416, 4.7124)
                    context.close_path()
                    context.fill()

            avatar.set_draw_func(draw_small_kai_avatar)
            row.append(avatar)
        bubble = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        bubble.set_size_request(1, -1)
        bubble.set_hexpand(False)
        if not is_user:
            sender = Gtk.Label(label="Kai")
            sender.add_css_class("kai-chat-sender")
            sender.set_xalign(0)
            sender.set_margin_start(12)
            bubble.append(sender)
        label = Gtk.Label(label=content)
        label.add_css_class("kai-chat-bubble-text")
        label.add_css_class("kai-chat-bubble-user" if is_user else "kai-chat-bubble-assistant")
        label.set_wrap(True)
        label.set_xalign(0)
        label.set_selectable(True)
        label.set_max_width_chars(40 if is_user else 36)
        bubble.append(label)
        row.append(bubble)
        self._conversation.append(row)
        GLib.idle_add(self._scroll_to_bottom)

    def _scroll_to_bottom(self) -> bool:
        adjustment = self._scroll.get_vadjustment()
        adjustment.set_value(adjustment.get_upper() - adjustment.get_page_size())
        return GLib.SOURCE_REMOVE

    def _set_busy(self, busy: bool, status: str) -> None:
        self._busy = busy
        self._prompt.set_sensitive(not busy)
        self._send_button.set_sensitive(not busy)
        self._new_chat_button.set_sensitive(not busy)
        self._status.set_text(status)
        if not busy:
            self._prompt.grab_focus()

    def _set_prompt(self, text: str) -> None:
        self._prompt.set_text(text)
        self._prompt.grab_focus()
        self._prompt.set_position(-1)

    def _read_clipboard(self, primary: bool, instruction: str) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        clipboard = display.get_primary_clipboard() if primary else display.get_clipboard()
        clipboard.read_text_async(None, self._on_clipboard_read, (instruction, primary))

    def _on_clipboard_read(self, clipboard, result, data) -> None:
        instruction, primary = data
        try:
            text = clipboard.read_text_finish(result)
        except Exception:
            text = None
        if not text or not text.strip():
            if primary and shutil.which("xclip"):
                # GTK nem sempre consegue ler a seleção primária em todos os
                # ambientes X11. O xclip serve apenas como fallback, sem
                # recorrer ao clipboard normal (que poderia conter texto antigo).
                threading.Thread(
                    target=self._read_primary_selection_fallback,
                    args=(instruction,),
                    daemon=True,
                ).start()
                return
            message = (
                "Não consegui obter uma seleção de texto. Seleciona o texto na aplicação "
                "de origem e volta a carregar em «Resumir texto na tela»."
                if primary else "Não encontrei texto copiado. Copia o texto e tenta novamente."
            )
            self._append_message("assistant", message)
            return
        self._set_prompt(f"{instruction}\n\n{text.strip()}")
        self._on_send()

    def _read_primary_selection_fallback(self, instruction: str) -> None:
        try:
            result = subprocess.run(
                ["xclip", "-o", "-selection", "primary"],
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=1.5,
            )
            text = result.stdout.strip() if result.returncode == 0 else ""
        except (OSError, subprocess.TimeoutExpired):
            text = ""
        GLib.idle_add(self._finish_primary_selection_fallback, instruction, text)

    def _finish_primary_selection_fallback(self, instruction: str, text: str) -> bool:
        if self._shutting_down:
            return GLib.SOURCE_REMOVE
        if not text:
            self._append_message(
                "assistant",
                "Não consegui obter uma seleção de texto. Seleciona o texto na aplicação "
                "de origem e volta a carregar em «Resumir texto na tela».",
            )
            return GLib.SOURCE_REMOVE
        self._set_prompt(f"{instruction}\n\n{text}")
        self._on_send()
        return GLib.SOURCE_REMOVE

    def _summarize_screen_selection(self) -> None:
        self._read_clipboard(
            True,
            "Resume o texto que selecionei no ecrã. Organiza as ideias principais:",
        )

    def _use_clipboard(self, instruction: str) -> None:
        self._read_clipboard(False, instruction)

    def _on_send(self, *_args) -> None:
        if self._busy or self._shutting_down:
            return
        prompt = self._prompt.get_text().strip()
        if not prompt:
            return
        self._prompt.set_text("")
        if self._idle_unload_source:
            GLib.source_remove(self._idle_unload_source)
            self._idle_unload_source = 0
        self._suggestions_revealer.set_reveal_child(False)
        self._append_message("user", prompt)
        self._history.append({"role": "user", "content": prompt})
        self._set_busy(True, "A pensar…")
        history = [dict(message) for message in self._history]
        threading.Thread(target=self._run_inference, args=(history,), daemon=True).start()

    def _run_inference(self, history: list[dict[str, str]]) -> None:
        try:
            answer = self._runtime.chat(history)
        except SynapseRuntimeError as exc:
            GLib.idle_add(self._finish_error, f"Não consegui responder agora.\n\n{exc}")
            return
        GLib.idle_add(self._finish_answer, answer)

    def _finish_answer(self, answer: str) -> bool:
        if self._shutting_down:
            return GLib.SOURCE_REMOVE
        self._history.append({"role": "assistant", "content": answer})
        self._append_message("assistant", answer)
        self._set_busy(False, _IDLE_STATUS)
        self._schedule_idle_unload()
        return GLib.SOURCE_REMOVE

    def _finish_error(self, message: str) -> bool:
        if self._shutting_down:
            return GLib.SOURCE_REMOVE
        self._append_message("assistant", message)
        self._set_busy(False, "Tenta novamente.")
        self._schedule_idle_unload()
        return GLib.SOURCE_REMOVE

    def _schedule_idle_unload(self) -> None:
        if self._idle_unload_source:
            GLib.source_remove(self._idle_unload_source)
        self._idle_unload_source = GLib.timeout_add_seconds(300, self._unload_if_idle)

    def _unload_if_idle(self) -> bool:
        self._idle_unload_source = 0
        if self._shutting_down or self._busy:
            return GLib.SOURCE_REMOVE
        self._status.set_text(_IDLE_STATUS)
        self._runtime.shutdown()
        return GLib.SOURCE_REMOVE

    def _on_key_pressed(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.popdown()
            return True
        return False

    def _set_kai_chat_open(self, is_open: bool) -> None:
        setter = getattr(self._kai_widget, "set_chat_open", None)
        if callable(setter):
            setter(is_open)

    def shutdown(self) -> None:
        self._shutting_down = True
        self._set_kai_chat_open(False)
        if self._idle_unload_source:
            GLib.source_remove(self._idle_unload_source)
            self._idle_unload_source = 0
        self._runtime.shutdown()
        if self.get_parent() is not None:
            self.unparent()
