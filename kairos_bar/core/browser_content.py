"""Read locally classified active-browser context from native messaging hosts."""
from __future__ import annotations
import json, logging, os, tempfile, time
from pathlib import Path
LOGGER = logging.getLogger(__name__)


class BrowserContentMonitor:
    MAX_AGE_SECONDS = 45.0
    MAX_WEATHER_AGE_SECONDS = 3600.0
    VALID_CATEGORIES = {"gambling", "adult", "adult_search", "gambling_search"}
    VALID_WEATHER = {"rain", "storm", "snow", "cold", "hot", "clear", "pleasant"}

    def __init__(self, state_path: Path | None = None) -> None:
        cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        self.state_paths = [state_path] if state_path else [
            cache / "kairos-bar" / "browser-content.json",
            Path.home() / ".var/app/com.google.Chrome/cache/kairos-bar/browser-content.json",
        ]

    def snapshot(self) -> dict:
        newest = None
        newest_path = None
        for path in self.state_paths:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                timestamp = float(data.get("timestamp", 0))
                if newest is None or timestamp > newest[0]:
                    newest = (timestamp, data)
                    newest_path = path
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                continue
        if newest is None:
            return {
                "active": False,
                "category": "none",
                "host": "",
                "confidence": "none",
                "event_id": "",
                "tab_id": None,
                "window_id": None,
                "window_bounds": None,
                "state_path": None,
                "weather_condition": "none",
                "weather_timestamp": 0.0,
            }
        timestamp, data = newest
        category = data.get("category")
        age = time.time() - timestamp
        active = data.get("active") is True and category in self.VALID_CATEGORIES and 0 <= age <= self.MAX_AGE_SECONDS

        weather_cond = str(data.get("weather_condition", "none"))
        try:
            weather_ts = float(data.get("weather_timestamp", 0.0) or 0.0)
        except (TypeError, ValueError):
            weather_ts = 0.0
        weather_age = time.time() - weather_ts
        weather_valid = (
            weather_cond in self.VALID_WEATHER
            and 0 <= weather_age <= self.MAX_WEATHER_AGE_SECONDS
        )
        confidence = "high" if (active and category == "adult" and data.get("confidence") == "high") else "none"
        bounds = data.get("window_bounds") if isinstance(data.get("window_bounds"), dict) else None
        return {
            "active": active,
            "category": category if active else "none",
            "host": str(data.get("host", "")) if active else "",
            "confidence": confidence,
            "event_id": str(data.get("event_id", "")) if confidence == "high" else "",
            "tab_id": data.get("tab_id") if (confidence == "high" and isinstance(data.get("tab_id"), int)) else None,
            "window_id": data.get("window_id") if (confidence == "high" and isinstance(data.get("window_id"), int)) else None,
            "window_bounds": bounds if confidence == "high" else None,
            "state_path": newest_path,
            "weather_condition": weather_cond if weather_valid else "none",
            "weather_timestamp": weather_ts if weather_valid else 0.0,
        }

    def send_safe_browsing_close(
        self,
        *,
        action: str,
        tab_id: int | None,
        window_id: int | None,
        event_id: str,
        state_path: Path | None = None,
    ) -> bool:
        """Queue a local close command for the native messaging host."""
        if action not in {"tab", "window"}:
            return False
        target_state = state_path or next((p for p in self.state_paths if p.exists()), self.state_paths[0])
        cmd_path = target_state.with_name("safe-browsing-command.json")
        payload = json.dumps({
            "action": action,
            "tab_id": tab_id,
            "window_id": window_id,
            "event_id": event_id,
        })
        try:
            cmd_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, tmp = tempfile.mkstemp(prefix="safe-browsing-cmd-", dir=cmd_path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(payload)
                os.chmod(tmp, 0o600)
                os.replace(tmp, cmd_path)
            finally:
                try:
                    os.unlink(tmp)
                except FileNotFoundError:
                    pass
            return True
        except OSError as error:
            LOGGER.debug("Could not write safe browsing command: %s", error)
            return False
