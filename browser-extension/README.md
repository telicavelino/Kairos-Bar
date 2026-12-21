# Kairos Bar Browser Context

Kairos Bar Browser Context classifies the **active tab only**. It checks a local list of adult and gambling domains and supported search-engine query parameters against local Portuguese and English keyword lists. The list is not exhaustive and this is not a page-content classifier. It does not read page text, forms, passwords, or browsing history, and it does not send URLs or search terms to a server.

The native host receives only the active state, category, hostname, and timestamp. Its state file is stored under `~/.cache/kairos-bar/` with user-only permissions. Kai Weather Reactions are optional; location access is optional and requires the user's consent in the extension settings.

## Download packages

Ready-to-load ZIP packages are available in [`releases/0.2.0/`](releases/0.2.0/):

- `kairos-bar-browser-context-chromium-v0.2.0.zip` — Chrome, Edge, Brave and other Chromium-based browsers.
- `kairos-bar-browser-context-firefox-v0.2.0.zip` — Firefox-family package (including Zen where supported).

## Install on Chrome, Edge, Brave or another Chromium browser

1. Download and extract the Chromium ZIP to a permanent folder. Do not delete that folder after installation; the browser loads the extension from it.
2. Open the browser's extensions page:
   - Chrome: `chrome://extensions`
   - Edge: `edge://extensions`
   - Brave: `brave://extensions`
3. Turn on **Developer mode**.
4. Select **Load unpacked** and choose the extracted `chromium` package folder (the folder containing `manifest.json`).
5. Copy the extension ID shown on its card. You will need it when registering the native host below.

This is developer-mode installation. A ZIP downloaded from GitHub is not a signed Chrome Web Store or Microsoft Edge Add-ons installer.

## Install on Firefox or Zen

For temporary testing:

1. Download and extract the Firefox ZIP.
2. Open `about:debugging#/runtime/this-firefox`.
3. Select **Load Temporary Add-on**.
4. Choose the `manifest.json` inside the extracted Firefox package.

Temporary add-ons are removed when Firefox closes. For a persistent installation, use the signed listing from [Firefox Add-ons](https://addons.mozilla.org/) once the review is complete. Zen compatibility depends on its Firefox add-on support and signing policy; temporary loading is for testing, not permanent deployment.

## Register the native host (required for Kairos Bar integration)

Run this from the Kairos Bar source directory after loading the browser extension:

```bash
python3 tools/install_browser_native_host.py --chromium-extension-id YOUR_EXTENSION_ID
```

Replace `YOUR_EXTENSION_ID` with the ID copied from the Chromium browser. For Firefox/Zen only, omit the option:

```bash
python3 tools/install_browser_native_host.py
```

For multiple Chromium-family browsers, repeat the `--chromium-extension-id` option for each browser ID as supported by the installer. Restart the browser after registering the native host.

The browser extension and native host both need to be installed. The active tab can affect Kairos Bar only after the extension is loaded and the native host is registered.

## Privacy and permissions

See [`BROWSER_EXTENSION_PRIVACY.md`](../BROWSER_EXTENSION_PRIVACY.md) for the privacy policy and data-handling details. Review the permissions shown by your browser before installation.

## Development and tests

The source packages are in `chromium/` and `firefox/`. Run the extension tests from this directory:

```bash
node --test test/extension.test.mjs
```
