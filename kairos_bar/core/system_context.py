"""Lightweight, local-only system context monitor for Kai's environmental reactions.

Monitors:
- System boot after downtime (/proc/uptime + /proc/sys/kernel/random/boot_id)
- Battery low / AC plugged-in (/sys/class/power_supply/BAT*)
- Sustained connectivity loss & recovery (Gio.NetworkMonitor)
- First-time application launches (local process comm names, no private titles)
- Rare, subtle idle reactions
"""

from __future__ import annotations

from pathlib import Path
import time
from typing import Callable

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib


DEFAULT_BOOT_WINDOW_SECONDS = 180.0
DEFAULT_OFFLINE_DEBOUNCE_SECONDS = 12.0
LOW_BATTERY_THRESHOLD = 20
LOW_BATTERY_RESET_THRESHOLD = 20

_IGNORED_COMMS = frozenset({
    "systemd", "dbus-daemon", "pipewire", "wireplumber", "gnome-shell",
    "xwayland", "python3", "python", "bash", "sh", "zsh", "sleep", "cat",
    "grep", "ps", "gvfsd", "at-spi-bus-launcher", "xdg-desktop-portal",
})


def read_system_uptime_seconds(proc_uptime: Path = Path("/proc/uptime")) -> float | None:
    try:
        raw = proc_uptime.read_text(encoding="utf-8").split()[0]
        return max(0.0, float(raw))
    except (OSError, ValueError, IndexError):
        return None


def read_boot_id(boot_id_path: Path = Path("/proc/sys/kernel/random/boot_id")) -> str:
    try:
        return boot_id_path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def read_ac_online(
    power_supply_dir: Path = Path("/sys/class/power_supply"),
) -> bool | None:
    """Return the AC/mains online state, independently of battery percentage."""
    try:
        if not power_supply_dir.is_dir():
            return None
        for entry in sorted(power_supply_dir.iterdir()):
            type_file = entry / "type"
            online_file = entry / "online"
            if not type_file.is_file() or not online_file.is_file():
                continue
            supply_type = type_file.read_text(encoding="utf-8").strip().lower()
            if supply_type in {"mains", "usb", "usb_c"}:
                return online_file.read_text(encoding="utf-8").strip() == "1"
    except OSError:
        return None
    return None


def read_battery_snapshot(
    power_supply_dir: Path = Path("/sys/class/power_supply"),
) -> tuple[int, str] | None:
    """Return (capacity_percent, status) for the first present battery, or None."""
    try:
        if not power_supply_dir.is_dir():
            return None
        for entry in sorted(power_supply_dir.iterdir()):
            if not entry.name.startswith("BAT"):
                continue
            cap_file = entry / "capacity"
            status_file = entry / "status"
            if not cap_file.is_file() or not status_file.is_file():
                continue
            capacity = int(cap_file.read_text(encoding="utf-8").strip())
            status = status_file.read_text(encoding="utf-8").strip()
            return max(0, min(100, capacity)), status
    except (OSError, ValueError):
        return None
    return None


class KaiSystemContextMonitor:
    """Coordinates debounced, cooldown-bounded contextual reactions for Kai."""

    def __init__(
        self,
        settings,
        *,
        on_boot_welcome: Callable[[], None] | None = None,
        on_low_battery: Callable[[], None] | None = None,
        on_power_restored: Callable[[], None] | None = None,
        on_power_connected: Callable[[], None] | None = None,
        on_power_disconnected: Callable[[], None] | None = None,
        on_network_lost: Callable[[], None] | None = None,
        on_network_restored: Callable[[], None] | None = None,
        on_new_app: Callable[[str], None] | None = None,
        on_rare_reaction: Callable[[], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings = settings
        self._on_boot_welcome = on_boot_welcome
        self._on_low_battery = on_low_battery
        self._on_power_restored = on_power_restored
        self._on_power_connected = on_power_connected
        self._on_power_disconnected = on_power_disconnected
        self._on_network_lost = on_network_lost
        self._on_network_restored = on_network_restored
        self._on_new_app = on_new_app
        self._on_rare_reaction = on_rare_reaction
        self._clock = clock

        self._low_battery_latched = False
        self._was_discharging = False
        self._ac_online: bool | None = None
        self._last_battery_reaction_at = -1e9

        self._net_monitor: Gio.NetworkMonitor | None = None
        self._net_signal_id = 0
        self._offline_since: float | None = None
        self._offline_reacted = False
        self._last_network_reaction_at = -1e9

        self._seen_apps: set[str] = set(
            str(x) for x in (settings.get("kai_seen_apps", []) or [])
        )
        self._last_app_reaction_at = -1e9
        self._last_rare_reaction_at = self._clock()

        self._poll_source_id = 0
        self._power_poll_source_id = 0
        self._boot_checked = False

    def _frequency_multiplier(self) -> float:
        freq = str(self._settings.get("kai_reaction_frequency", "balanced"))
        return {"low": 2.0, "balanced": 1.0, "high": 0.55}.get(freq, 1.0)

    def _reactions_enabled(self) -> bool:
        return bool(self._settings.get("kai_system_reactions_enabled", True))

    def start(self) -> None:
        self._check_boot_welcome()
        self._seed_initial_apps()
        try:
            self._net_monitor = Gio.NetworkMonitor.get_default()
            if self._net_monitor is not None:
                self._net_signal_id = self._net_monitor.connect(
                    "network-changed", self._on_network_changed
                )
        except Exception:
            self._net_monitor = None
        # Seed the current AC state silently: starting Kai while plugged in is
        # not a plug-in event. Subsequent physical transitions are observable.
        self._ac_online = read_ac_online()
        # Sample battery immediately at startup so an already-low, discharging
        # battery does not wait for the slower contextual poll.
        self.evaluate_battery(read_battery_snapshot())
        if not self._poll_source_id:
            self._poll_source_id = GLib.timeout_add_seconds(15, self._on_poll)
        if not self._power_poll_source_id:
            self._power_poll_source_id = GLib.timeout_add_seconds(2, self._on_power_poll)

    def shutdown(self) -> None:
        if self._poll_source_id:
            GLib.source_remove(self._poll_source_id)
            self._poll_source_id = 0
        if self._power_poll_source_id:
            GLib.source_remove(self._power_poll_source_id)
            self._power_poll_source_id = 0
        if self._net_monitor is not None and self._net_signal_id:
            try:
                self._net_monitor.disconnect(self._net_signal_id)
            except Exception:
                pass
            self._net_signal_id = 0
        self._net_monitor = None

    def _check_boot_welcome(
        self,
        *,
        uptime_s: float | None = None,
        boot_id: str | None = None,
    ) -> bool:
        if self._boot_checked:
            return False
        self._boot_checked = True
        current_boot_id = read_boot_id() if boot_id is None else boot_id
        previous_boot_id = str(self._settings.get("kai_last_boot_id", ""))
        if current_boot_id and current_boot_id != previous_boot_id:
            self._settings.set("kai_last_boot_id", current_boot_id)
            uptime = read_system_uptime_seconds() if uptime_s is None else uptime_s
            if (
                previous_boot_id
                and uptime is not None
                and uptime <= DEFAULT_BOOT_WINDOW_SECONDS
                and self._reactions_enabled()
                and self._on_boot_welcome is not None
            ):
                self._on_boot_welcome()
                return True
        return False

    def evaluate_battery(self, snapshot: tuple[int, str] | None) -> None:
        if snapshot is None:
            return
        capacity, status = snapshot
        now = self._clock()
        discharging = status == "Discharging"
        charging = status in {"Charging", "Full"}
        cooldown = 180.0 * self._frequency_multiplier()

        if discharging:
            self._was_discharging = True
            if capacity <= LOW_BATTERY_THRESHOLD and not self._low_battery_latched:
                self._low_battery_latched = True
                if (
                    self._reactions_enabled()
                    and bool(self._settings.get("kai_battery_reactions_enabled", True))
                    and (now - self._last_battery_reaction_at) >= cooldown
                    and self._on_low_battery is not None
                ):
                    self._last_battery_reaction_at = now
                    self._on_low_battery()
        elif charging:
            was_low_or_discharging = self._low_battery_latched or (
                self._was_discharging and capacity <= 50
            )
            self._was_discharging = False
            if capacity >= LOW_BATTERY_RESET_THRESHOLD:
                self._low_battery_latched = False
            if (
                was_low_or_discharging
                and self._reactions_enabled()
                and bool(self._settings.get("kai_battery_reactions_enabled", True))
                and (now - self._last_battery_reaction_at) >= 30.0
                and self._on_power_restored is not None
                and self._on_power_connected is None
            ):
                # Backward-compatible fallback for callers without AC-state monitoring.
                self._low_battery_latched = False
                self._last_battery_reaction_at = now
                self._on_power_restored()

    def evaluate_power_connection(self, online: bool | None) -> None:
        """React to AC insertion/removal without relying on battery charge."""
        if online is None:
            return
        previous = self._ac_online
        self._ac_online = bool(online)
        if previous is None or previous == self._ac_online:
            return
        if not self._reactions_enabled() or not bool(
            self._settings.get("kai_battery_reactions_enabled", True)
        ):
            return
        callback = self._on_power_connected if self._ac_online else self._on_power_disconnected
        if callback is not None:
            if not self._ac_online:
                # Unplugging is itself a meaningful event. If the battery is
                # already at/below the low threshold, latch it so the next
                # battery sample does not replay the same animation.
                snapshot = read_battery_snapshot()
                if snapshot is not None and snapshot[0] <= LOW_BATTERY_THRESHOLD:
                    self._low_battery_latched = True
            callback()

    def _on_power_poll(self) -> bool:
        self.evaluate_power_connection(read_ac_online())
        # Battery level can cross the 20% threshold between 15-second polls.
        # Keep battery detection on the dedicated 2-second power poll instead.
        self.evaluate_battery(read_battery_snapshot())
        return GLib.SOURCE_CONTINUE

    def _on_network_changed(self, _monitor, available: bool) -> None:
        self.evaluate_network(bool(available))

    def evaluate_network(self, available: bool) -> None:
        now = self._clock()
        cooldown = 120.0 * self._frequency_multiplier()
        if not available:
            if self._offline_since is None:
                self._offline_since = now
            elif (
                not self._offline_reacted
                and (now - self._offline_since) >= DEFAULT_OFFLINE_DEBOUNCE_SECONDS
            ):
                self._offline_reacted = True
                if (
                    self._reactions_enabled()
                    and (now - self._last_network_reaction_at) >= cooldown
                    and self._on_network_lost is not None
                ):
                    self._last_network_reaction_at = now
                    self._on_network_lost()
        else:
            was_sustained_offline = self._offline_reacted
            self._offline_since = None
            self._offline_reacted = False
            if (
                was_sustained_offline
                and self._reactions_enabled()
                and (now - self._last_network_reaction_at) >= 20.0
                and self._on_network_restored is not None
            ):
                self._last_network_reaction_at = now
                self._on_network_restored()

    def _seed_initial_apps(self) -> None:
        if self._seen_apps:
            return
        for name in self._scan_desktop_comms():
            self._seen_apps.add(name)
        if self._seen_apps:
            self._settings.set("kai_seen_apps", sorted(self._seen_apps)[:120])

    @staticmethod
    def _scan_desktop_comms() -> set[str]:
        comms: set[str] = set()
        proc = Path("/proc")
        try:
            for entry in proc.iterdir():
                if not entry.name.isdigit():
                    continue
                comm_file = entry / "comm"
                try:
                    name = comm_file.read_text(encoding="utf-8").strip().lower()
                except OSError:
                    continue
                if (
                    name
                    and len(name) >= 3
                    and name not in _IGNORED_COMMS
                    and not name.startswith(("kworker", "gvfs", "ibus", "xdg-"))
                ):
                    comms.add(name)
        except OSError:
            pass
        return comms

    def evaluate_new_apps(self, current_comms: set[str]) -> None:
        if not current_comms:
            return
        new_apps = sorted(current_comms - self._seen_apps)
        if not new_apps:
            return
        self._seen_apps.update(new_apps)
        self._settings.set("kai_seen_apps", sorted(self._seen_apps)[:120])
        now = self._clock()
        cooldown = 300.0 * self._frequency_multiplier()
        if (
            self._reactions_enabled()
            and str(self._settings.get("kai_work_mode", "balanced")) != "discreet"
            and (now - self._last_app_reaction_at) >= cooldown
            and self._on_new_app is not None
        ):
            self._last_app_reaction_at = now
            self._on_new_app(new_apps[0])

    def _on_poll(self) -> bool:
        if self._net_monitor is not None:
            self.evaluate_network(bool(self._net_monitor.get_network_available()))
        self.evaluate_new_apps(self._scan_desktop_comms())

        now = self._clock()
        rare_interval = 2_700.0 * self._frequency_multiplier()
        if (
            self._reactions_enabled()
            and str(self._settings.get("kai_work_mode", "balanced")) != "discreet"
            and (now - self._last_rare_reaction_at) >= rare_interval
            and self._on_rare_reaction is not None
        ):
            self._last_rare_reaction_at = now
            self._on_rare_reaction()
        return GLib.SOURCE_CONTINUE
