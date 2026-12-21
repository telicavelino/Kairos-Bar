#!/usr/bin/env python3
"""Register the shared Kairos browser-context host for Chromium and Firefox."""
from __future__ import annotations
import argparse, json, os, sys
from pathlib import Path
import winreg

ROOT = Path(__file__).resolve().parents[2]
HOST = ROOT / "tools" / "windows" / "kairos_browser_host.py"
HOST_NAME = "app.kairos.bar.browser_context"
FIREFOX_ID = "kairos-browser-context@kairos-bar.app"
REGISTRY_ROOTS = {
    "chrome": r"Software\Google\Chrome\NativeMessagingHosts",
    "edge": r"Software\Microsoft\Edge\NativeMessagingHosts",
    "brave": r"Software\BraveSoftware\Brave-Browser\NativeMessagingHosts",
    "chromium": r"Software\Chromium\NativeMessagingHosts",
    "firefox": r"Software\Mozilla\NativeMessagingHosts",
}

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--chromium-extension-id", action="append", default=[])
    parser.add_argument("--firefox", action="store_true")
    args = parser.parse_args()
    if not args.chromium_extension_id and not args.firefox:
        parser.error("provide --chromium-extension-id ID and/or --firefox")
    local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    manifest_dir = local / "Kairos" / "BrowserContext" / "NativeMessagingHosts"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    launcher_cmd = manifest_dir / "kairos_browser_host.cmd"
    launcher_cmd.write_text(
        f'@echo off\r\n"{sys.executable}" "{HOST}" %*\r\n',
        encoding="utf-8",
    )
    manifest_path = manifest_dir / f"{HOST_NAME}.json"
    manifest = {
        "name": HOST_NAME,
        "description": "Kairos Bar local browser context (shared KB/KBS)",
        "path": str(launcher_cmd),
        "type": "stdio",
    }
    if args.chromium_extension_id:
        manifest["allowed_origins"] = [f"chrome-extension://{item.strip()}/" for item in args.chromium_extension_id]
    if args.firefox:
        manifest["allowed_extensions"] = [FIREFOX_ID]
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    targets = []
    if args.chromium_extension_id:
        targets.extend((name, REGISTRY_ROOTS[name]) for name in ("chrome", "edge", "brave", "chromium"))
    if args.firefox:
        targets.append(("firefox", REGISTRY_ROOTS["firefox"]))
    for browser, key_path in targets:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path + "\\" + HOST_NAME) as key:
            winreg.SetValueEx(key, None, 0, winreg.REG_SZ, str(manifest_path))
        print(f"Registered {browser}: {manifest_path}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
