"""Window background opacity.

One preference (0-100 %) raises the alpha of every *window background* surface
towards fully opaque. Each surface starts from the alpha the theme already gives
it, so 0 % is exactly today's look (bar fully transparent over the compositor
blur, popovers at 18 %), and 100 % is a solid background.

Only ``background-color`` is overridden. Text, icons, buttons and every other
control keep their own colors, so they never become transparent.

The surfaces are not listed by hand: they are discovered in the CSS the theme
generated (every rule that paints the given color), so a new popover class added
to the theme follows the slider automatically.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

MIN_OPACITY = 0
MAX_OPACITY = 100

_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")


@dataclass(frozen=True)
class Surface:
    """A set of CSS selectors that paint one background color."""

    selectors: tuple[str, ...]
    red: float  # 0..1
    green: float
    blue: float
    alpha: float  # alpha the theme gives this surface today (0..1)


def clamp_percent(value: object) -> int:
    try:
        number = int(round(float(value)))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return MIN_OPACITY
    return max(MIN_OPACITY, min(MAX_OPACITY, number))


def mixed_alpha(base_alpha: float, percent: int) -> float:
    """Move ``base_alpha`` towards 1.0 by ``percent`` (0 = unchanged, 100 = opaque)."""
    base = max(0.0, min(1.0, float(base_alpha)))
    return base + (1.0 - base) * (clamp_percent(percent) / 100.0)


def selectors_painted_with(css: str, color: str) -> list[str]:
    """Selectors of every rule whose ``background-color`` is exactly ``color``."""
    needle = f"background-color: {color};"
    found: list[str] = []
    for selector_text, body in _RULE.findall(_COMMENT.sub("", css)):
        if needle not in body:
            continue
        # A preceding ``@define-color ...;`` statement can leak into the match.
        for selector in selector_text.split(";")[-1].split(","):
            selector = selector.strip()
            if selector and selector not in found:
                found.append(selector)
    return found


def _color(surface: Surface, percent: int) -> str:
    alpha = mixed_alpha(surface.alpha, percent)
    red, green, blue = (
        round(max(0.0, min(1.0, channel)) * 255)
        for channel in (surface.red, surface.green, surface.blue)
    )
    return f"rgba({red}, {green}, {blue}, {alpha:.3f})"


def build_window_opacity_css(percent: int, surfaces: Iterable[Surface | None]) -> str:
    """CSS that lifts each surface's background alpha; empty at 0 %."""
    percent = clamp_percent(percent)
    if percent <= MIN_OPACITY:
        return ""
    rules = []
    for surface in surfaces:
        if surface is None or not surface.selectors:
            continue
        rules.append(
            f"{', '.join(surface.selectors)} {{ background-color: {_color(surface, percent)}; }}"
        )
    return "\n".join(rules)
