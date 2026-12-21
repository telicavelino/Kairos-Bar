#!/usr/bin/env python3
"""Native messaging host. Stores only local category/hostname, optional weather, and Safe Browsing metadata."""
import json, os, struct, sys, tempfile, threading, time
from pathlib import Path

STATE = Path(os.environ.get("KAIROS_BROWSER_STATE_PATH", Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "kairos-bar" / "browser-content.json"))
CMD_PATH = STATE.with_name("safe-browsing-command.json")
VALID_CATEGORIES = {"none", "gambling", "adult", "adult_search", "gambling_search"}
VALID_WEATHER = {"none", "rain", "storm", "snow", "cold", "hot", "clear", "pleasant"}
_STDOUT_LOCK = threading.Lock()
_STOP_EVENT = threading.Event()


def read_message():
    raw_len = sys.stdin.buffer.read(4)
    if len(raw_len) != 4: return None
    length = struct.unpack("=I", raw_len)[0]
    if length > 1024 * 1024: return None
    raw = sys.stdin.buffer.read(length)
    if len(raw) != length: return None
    try: return json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError): return None


def send_message(payload: dict) -> None:
    encoded = json.dumps(payload).encode("utf-8")
    frame = struct.pack("=I", len(encoded)) + encoded
    with _STDOUT_LOCK:
        sys.stdout.buffer.write(frame)
        sys.stdout.buffer.flush()


def _command_watcher():
    while not _STOP_EVENT.is_set():
        try:
            if CMD_PATH.is_file():
                raw = CMD_PATH.read_text(encoding="utf-8")
                CMD_PATH.unlink(missing_ok=True)
                cmd = json.loads(raw)
                if isinstance(cmd, dict) and cmd.get("action") in {"tab", "window"}:
                    send_message({
                        "type": "kairos_safe_browsing_close",
                        "action": cmd["action"],
                        "tab_id": cmd.get("tab_id"),
                        "window_id": cmd.get("window_id"),
                        "event_id": str(cmd.get("event_id", ""))[:128],
                    })
        except Exception:
            pass
        _STOP_EVENT.wait(0.2)


def main():
    watcher = threading.Thread(target=_command_watcher, daemon=True)
    watcher.start()
    try:
        while True:
            msg = read_message()
            if msg is None: break
            category = msg.get("category", "none")
            if category not in VALID_CATEGORIES: category = "none"
            weather_cond = str(msg.get("weather_condition", "none"))
            if weather_cond not in VALID_WEATHER: weather_cond = "none"
            try:
                weather_ts = float(msg.get("weather_timestamp", 0) or 0)
            except (TypeError, ValueError):
                weather_ts = 0.0
            bounds = msg.get("window_bounds")
            safe_bounds = None
            if isinstance(bounds, dict):
                try:
                    safe_bounds = {
                        "left": int(bounds.get("left", 0)),
                        "width": max(0, int(bounds.get("width", 0))),
                    }
                except (TypeError, ValueError):
                    safe_bounds = None
            data = {
                "active": bool(msg.get("active")) and category != "none",
                "category": category,
                "host": str(msg.get("host", ""))[:253],
                "timestamp": float(msg.get("timestamp", 0)),
                "confidence": "high" if (category == "adult" and msg.get("confidence") == "high") else "none",
                "event_id": str(msg.get("event_id", ""))[:128],
                "tab_id": msg.get("tab_id") if isinstance(msg.get("tab_id"), int) else None,
                "window_id": msg.get("window_id") if isinstance(msg.get("window_id"), int) else None,
                "window_bounds": safe_bounds,
                "weather_condition": weather_cond,
                "weather_timestamp": weather_ts,
            }
            STATE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, tmp = tempfile.mkstemp(prefix="browser-content-", dir=STATE.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f: json.dump(data, f)
                os.chmod(tmp, 0o600); os.replace(tmp, STATE)
            finally:
                try: os.unlink(tmp)
                except FileNotFoundError: pass
    finally:
        _STOP_EVENT.set()


if __name__ == "__main__": main()
