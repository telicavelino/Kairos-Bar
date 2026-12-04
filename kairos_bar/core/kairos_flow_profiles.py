"""Toolkit-neutral Kairos Flow profile definitions and validation."""
from __future__ import annotations
DEFAULT_PROFILES = [
    {"name": "Developer Mode", "modules": ["color_picker", "clipboard", "launcher", "timer", "media", "tools", "kairos_flow"]},
    {"name": "Study Mode", "modules": ["timer", "reminders", "holy_touch", "bible", "tools", "kairos_flow"]},
    {"name": "Creative Mode", "modules": ["color_picker", "media", "clipboard", "tools", "kairos_flow"]},
    {"name": "Gaming Mode", "modules": ["media", "timer", "launcher", "kairos_flow"]},
]
def normalize_profiles(stored) -> list[dict]:
    source = stored if isinstance(stored, list) and stored else DEFAULT_PROFILES
    valid = []
    for item in source:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        if not name:
            continue
        modules = item.get("modules", [])
        if not isinstance(modules, list):
            modules = []
        module_list = list(dict.fromkeys(str(m) for m in modules if isinstance(m, str) and m))
        if "kairos_flow" not in module_list:
            module_list.append("kairos_flow")
        valid.append({"name": name, "modules": module_list})
    return valid
def get_profiles(settings) -> list[dict]:
    return normalize_profiles(settings.get("flow_profiles", []))
