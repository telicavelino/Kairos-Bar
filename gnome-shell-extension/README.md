# Kairos Bar — GNOME Shell Extensions

This directory contains the three GNOME Shell integrations maintained for Kairos Bar. They are separate extensions: install only the ones your setup needs.

## Available extensions

| Extension | Purpose | GNOME Shell |
| --- | --- | --- |
| **Kairos Blur** | Live blur / Liquid Glass backdrop effects for Kairos Bar and its popovers. | 46 |
| **Kairos Blur — Synapse** | Blur / Liquid Glass integration for the Synapse edition, with independent bar and popover effects. | 46 |
| **Kairos Fullscreen Bridge** | Shares the focused window's fullscreen state with Kairos Bar over the GNOME session bus. | 46 |

## Install from GNOME Extensions

When a package is approved and listed on [extensions.gnome.org](https://extensions.gnome.org/), open its listing and switch it on. The extension's listing will be linked here once it is published.

## Install manually from a ZIP

1. Download the `.shell-extension.zip` for the extension you want from [`releases/`](releases/).
2. Make sure the ZIP contains `metadata.json` at its top level for that extension. Do not extract it into an extra enclosing folder.
3. Install it for the current user with GNOME's command-line tool:

   ```bash
   gnome-extensions install --force ./kairos-blur@kairos-bar.shell-extension.zip
   ```

   Replace the filename with the ZIP you downloaded. For the Synapse blur package use `kairos-blur-synapse@kairos-bar.shell-extension.zip`; for the fullscreen bridge use `kairos-fullscreen@kairos-bar.shell-extension.zip`.
4. Log out and back in if your GNOME session does not discover the extension immediately.
5. Enable the extension:

   ```bash
   gnome-extensions enable kairos-blur@kairos-bar
   ```

   Use the matching UUID for the package you installed:
   - `kairos-blur@kairos-bar`
   - `kairos-blur-synapse@kairos-bar`
   - `kairos-fullscreen@kairos-bar`

6. Check its status with `gnome-extensions list` or `gnome-extensions info UUID`.

You can also open the GNOME Extensions app, find the installed extension, and switch it on there. On GNOME 46, use a compatible GNOME Shell session. These packages currently declare GNOME Shell 46 compatibility.

## Which should I install?

- **Kairos Bar (standard):** install **Kairos Blur** if you want its blur / Liquid Glass effects.
- **Kairos Bar Synapse:** install **Kairos Blur — Synapse** for the Synapse build's visual effects.
- **Fullscreen awareness:** install **Kairos Fullscreen Bridge** if your Kairos Bar build uses fullscreen-state detection. It is a small companion bridge, not a visual extension.

Do not install both blur variants unless you intentionally use both Kairos Bar editions; they are separate implementations.

## Compatibility and support

These extensions target GNOME Shell 46. Other GNOME Shell versions are not currently declared as supported. Report issues in the [Kairos Bar GitHub repository](https://github.com/telicavelino/Kairos-Bar/issues).
