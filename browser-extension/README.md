# Kairos Bar Browser Context

The extension classifies the **active tab only**. It checks an expanded local list of adult and gambling domains and checks supported search-engine query parameters against local Portuguese and English keyword lists. It covers common international operators and adult platforms, but it is not an exhaustive blocklist or a content classifier. It does not read page text, forms, passwords, browsing history, or send URLs/search terms to a server. The native host receives only `active`, a category, the hostname, and a timestamp; the state file is stored under `~/.cache/kairos-bar/` with user-only permissions.

## Load the extension

- **Chromium / Chrome / Brave:** open the browser's Extensions page, enable Developer mode, choose **Load unpacked**, and select the `browser-extension/chromium` directory. Copy the extension ID shown on the card.
- **Firefox / Zen:** use `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on**, and select `browser-extension/firefox/manifest.json`. Temporary loading lasts only until that browser is closed; permanent Firefox distribution requires a signed extension package.

## Register the native host

Run from the Kairos Bar source directory:

```bash
python3 tools/install_browser_native_host.py --chromium-extension-id YOUR_EXTENSION_ID
```

For Firefox/Zen only, omit the option. For multiple Chromium-family browsers, repeat the option for each browser ID. Restart the browser after registering the host.

The extension and native host work locally. A browser must have the extension loaded and the native host registered before its active tab can affect Kai.
