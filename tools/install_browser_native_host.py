#!/usr/bin/env python3
"""Register Kairos native messaging host for Firefox/Zen and Chromium browsers."""
import argparse, json, os, shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "tools" / "kairos_browser_host.py"
HOST_NAME = "app.kairos.bar.browser_context"
FIREFOX_ID = "kairos-browser-context@kairos-bar.app"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--chromium-extension-id", action="append", default=[], help="Chrome/Chromium/Brave extension ID from the browser extensions page; repeat for each browser if IDs differ")
    args = parser.parse_args()
    home = Path.home()
    destinations = [
        home / ".mozilla/native-messaging-hosts",
        home / ".zen/native-messaging-hosts",
        home / ".config/chromium/NativeMessagingHosts",
        home / ".config/google-chrome/NativeMessagingHosts",
        home / ".var/app/com.google.Chrome/config/google-chrome/NativeMessagingHosts",
        home / ".config/BraveSoftware/Brave-Browser/NativeMessagingHosts",
    ]
    manifests = []
    flatpak_root = home / ".var/app/com.google.Chrome"
    flatpak_host_dir = flatpak_root / "config/kairos-bar"
    flatpak_host_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    flatpak_host = flatpak_host_dir / "kairos_browser_host.py"
    shutil.copy2(HOST, flatpak_host)
    os.chmod(flatpak_host, 0o700)
    flatpak_wrapper = flatpak_host_dir / "kairos-browser-host"
    flatpak_wrapper.write_text(
        "#!/bin/sh\n"
        'export KAIROS_BROWSER_STATE_PATH="$HOME/.var/app/com.google.Chrome/cache/kairos-bar/browser-content.json"\n'
        'exec /usr/bin/python3 "$HOME/.var/app/com.google.Chrome/config/kairos-bar/kairos_browser_host.py"\n',
        encoding="utf-8",
    )
    os.chmod(flatpak_wrapper, 0o700)
    for directory in destinations:
        if "native-messaging-hosts" in str(directory) and ("mozilla" in str(directory) or ".zen" in str(directory)):
            manifest = {"name": HOST_NAME, "description": "Kairos Bar local browser context", "path": str(HOST), "type": "stdio", "allowed_extensions": [FIREFOX_ID]}
        else:
            if not args.chromium_extension_id:
                continue
            executable = flatpak_wrapper if ".var/app/com.google.Chrome/" in str(directory) else HOST
            manifest = {"name": HOST_NAME, "description": "Kairos Bar local browser context", "path": str(executable), "type": "stdio", "allowed_origins": [f"chrome-extension://{item}/" for item in args.chromium_extension_id]}
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        target = directory / f"{HOST_NAME}.json"
        target.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        os.chmod(target, 0o600)
        manifests.append(target)
    for item in manifests: print(item)
    if not manifests: print("No host manifests written; provide --chromium-extension-id for Chromium-based browsers.")

if __name__ == "__main__": main()
