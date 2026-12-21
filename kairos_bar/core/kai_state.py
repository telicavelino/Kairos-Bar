"""Interface-independent state model for Kai's existing expressions."""

from __future__ import annotations

from dataclasses import dataclass, field


EYE_SHAPES: dict[str, dict[str, float]] = {
    "neutral": {"w_ratio": 1.0, "h_ratio": 1.0, "inner": 0.0, "outer": 0.0, "dy": 0.0},
    "rejected": {"w_ratio": 1.05, "h_ratio": 0.16, "inner": 0.0, "outer": 0.0, "dy": 0.08},
    "interacting": {"w_ratio": 1.04, "h_ratio": 0.88, "inner": 0.0, "outer": 0.0, "dy": -0.06},
    "drag_hover": {"w_ratio": 1.16, "h_ratio": 1.16, "inner": 0.0, "outer": 0.0, "dy": -0.10},
    "surprised": {"w_ratio": 1.08, "h_ratio": 1.30, "inner": 0.0, "outer": 0.0, "dy": -0.04},
    "attentive": {"w_ratio": 1.04, "h_ratio": 1.04, "inner": 0.0, "outer": 0.0, "dy": -0.04},
    "happy": {"w_ratio": 1.10, "h_ratio": 0.78, "inner": 0.0, "outer": 0.0, "dy": -0.01},
    "calm": {"w_ratio": 1.00, "h_ratio": 0.88, "inner": 0.0, "outer": 0.0, "dy": 0.02},
    "sleepy": {"w_ratio": 1.00, "h_ratio": 0.48, "inner": 0.0, "outer": 0.0, "dy": 0.10},
    "frustrated": {"w_ratio": 1.05, "h_ratio": 0.72, "inner": 0.24, "outer": 0.04, "dy": 0.02},
    "angry": {"w_ratio": 1.08, "h_ratio": 0.70, "inner": 0.34, "outer": 0.02, "dy": 0.015},
    "sleeping": {"w_ratio": 1.08, "h_ratio": 0.12, "inner": 0.0, "outer": 0.0, "dy": 0.10},
    "confused": {"w_ratio": 1.04, "h_ratio": 1.00, "inner": 0.0, "outer": 0.0, "dy": 0.0},
    "melancholic": {"w_ratio": 1.00, "h_ratio": 0.82, "inner": 0.04, "outer": 0.20, "dy": 0.06},
}


def _lerp(current: float, target: float, factor: float) -> float:
    return current + (target - current) * factor


def _lerp_shape(
    current: dict[str, float], target: dict[str, float], factor: float
) -> dict[str, float]:
    """Interpolate eye-shape parameters without knowing the renderer."""
    return {key: _lerp(current[key], target[key], factor) for key in target}


def compute_scaled_metrics(
    width: int, height: int, config: "KaiConfig"
) -> tuple[float, float]:
    """Scale eye size/spacing uniformly so the existing Kai geometry fits."""
    avail_w = max(8.0, float(width) - 4.0)
    avail_h = max(8.0, float(height) - 4.0)
    req_eye = max(4.0, float(config.eye_size))
    req_spacing = max(2.0, float(config.eye_spacing))
    needed_w = 2.0 * req_eye + req_spacing
    needed_h = req_eye * 1.55
    scale = min(1.0, avail_w / needed_w, avail_h / needed_h)
    return max(3.0, req_eye * scale), max(1.5, req_spacing * scale)


@dataclass(frozen=True)
class KaiConfig:
    """Adjustable dimensions and eye proportions consumed by a renderer."""

    width: int = 64
    height: int = 42
    eye_size: int = 16
    eye_spacing: int = 10


@dataclass
class KaiState:
    """Single source of truth for facial and animation state."""

    expression: str = "neutral"
    current_shape: dict[str, float] = field(
        default_factory=lambda: dict(EYE_SHAPES["neutral"])
    )
    target_shape: dict[str, float] = field(
        default_factory=lambda: dict(EYE_SHAPES["neutral"])
    )
    blink_open: float = 1.0
    mouth_open: float = 0.0
    mouth_target: float = 0.0
    tilt: float = 0.0
    vertical_offset: float = 0.0

    def set_expression(self, expression: str) -> None:
        if expression not in EYE_SHAPES:
            expression = "neutral"
        self.expression = expression
        self.target_shape = dict(EYE_SHAPES[expression])
