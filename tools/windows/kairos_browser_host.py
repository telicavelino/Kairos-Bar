#!/usr/bin/env python3
"""Shared Windows native-messaging bridge for KB and KBS; all state stays local."""
from __future__ import annotations
import json, os, struct, sys, tempfile, threading
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from kairos_bar.core.xdg_paths import app_cache_dir

STATE_PATHS = [
    app_cache_dir("kairos-bar") / "browser-content.json",
    app_cache_dir("kairos-bar-synapse") / "browser-content.json",
]
COMMAND_PATHS = [path.with_name("safe-browsing-command.json") for path in STATE_PATHS]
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
    with _STDOUT_LOCK:
        sys.stdout.buffer.write(struct.pack("=I", len(encoded)) + encoded)
        sys.stdout.buffer.flush()

def atomic_write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="browser-content-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        if os.name != "nt": os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        try: os.unlink(temporary)
        except FileNotFoundError: pass

def command_watcher():
    while not _STOP_EVENT.is_set():
        for path in COMMAND_PATHS:
            try:
                if not path.is_file(): continue
                command = json.loads(path.read_text(encoding="utf-8"))
                path.unlink(missing_ok=True)
                if isinstance(command, dict) and command.get("action") in {"tab", "window"}:
                    send_message({
                        "type": "kairos_safe_browsing_close",
                        "action": command["action"],
                        "tab_id": command.get("tab_id"),
                        "window_id": command.get("window_id"),
                        "event_id": str(command.get("event_id", ""))[:128],
                    })
            except Exception:
                pass
        _STOP_EVENT.wait(0.2)

def main():
    threading.Thread(target=command_watcher, daemon=True).start()
    try:
        while True:
            message = read_message()
            if message is None: break
            category = message.get("category", "none")
            if category not in VALID_CATEGORIES: category = "none"
            weather = str(message.get("weather_condition", "none"))
            if weather not in VALID_WEATHER: weather = "none"
            try: weather_timestamp = float(message.get("weather_timestamp", 0) or 0)
            except (TypeError, ValueError): weather_timestamp = 0.0
            bounds = message.get("window_bounds")
            safe_bounds = None
            if isinstance(bounds, dict):
                try: safe_bounds = {"left": int(bounds.get("left", 0)), "width": max(0, int(bounds.get("width", 0)))}
                except (TypeError, ValueError): pass
            data = {
                "active": bool(message.get("active")) and category != "none",
                "category": category, "host": str(message.get("host", ""))[:253],
                "timestamp": float(message.get("timestamp", 0)),
                "confidence": "high" if category == "adult" and message.get("confidence") == "high" else "none",
                "event_id": str(message.get("event_id", ""))[:128],
                "tab_id": message.get("tab_id") if isinstance(message.get("tab_id"), int) else None,
                "window_id": message.get("window_id") if isinstance(message.get("window_id"), int) else None,
                "window_bounds": safe_bounds, "weather_condition": weather,
                "weather_timestamp": weather_timestamp,
            }
            for path in STATE_PATHS:
                try: atomic_write(path, data)
                except OSError: pass
    finally:
        _STOP_EVENT.set()

if __name__ == "__main__": main()
