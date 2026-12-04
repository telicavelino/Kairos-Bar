"""GTK lifecycle adapter for the UI-independent Kai neural runtime."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from gi.repository import GLib

from kairos_bar.core.kai_runtime import (
    MAX_SIMULATION_STEP_MS,
    SAVE_INTERVAL_SECONDS,
    SUPPORTED_KAI_CHANNELS,
    TICK_SECONDS,
    KaiBehaviorCoordinator,
    KaiRuntime as CoreKaiRuntime,
)
from kairos_bar.core.xdg_paths import app_data_path


def neural_state_path() -> Path:
    """Return Kai's private neural state location under the XDG data directory."""
    return app_data_path("kai", "brain-state.json", preserve_legacy=True)


class _GLibDispatcher:
    """Adapt the runtime's owner-thread port to GTK's main context."""

    @staticmethod
    def _invoke(callback: Callable[[], None]) -> bool:
        callback()
        return GLib.SOURCE_REMOVE

    def post(self, callback: Callable[[], None]) -> object:
        return GLib.idle_add(self._invoke, callback)

    def cancel(self, handle: object) -> None:
        try:
            GLib.source_remove(int(handle))
        except GLib.Error:
            pass


class KaiRuntime(CoreKaiRuntime):
    """Keep the GTK constructor stable while injecting GLib and XDG ports."""

    def __init__(
        self,
        on_motor_state: Callable[[str | None], None],
        *,
        state_path: Path | None = None,
        brain_factory: Callable[[], object] | None = None,
        decoder_factory: Callable[[], object] | None = None,
        tick_seconds: float = TICK_SECONDS,
    ) -> None:
        super().__init__(
            on_motor_state,
            state_path=state_path or neural_state_path(),
            dispatcher=_GLibDispatcher(),
            brain_factory=brain_factory,
            decoder_factory=decoder_factory,
            tick_seconds=tick_seconds,
        )


__all__ = [
    "KaiBehaviorCoordinator",
    "KaiRuntime",
    "MAX_SIMULATION_STEP_MS",
    "SAVE_INTERVAL_SECONDS",
    "SUPPORTED_KAI_CHANNELS",
    "TICK_SECONDS",
    "neural_state_path",
]
