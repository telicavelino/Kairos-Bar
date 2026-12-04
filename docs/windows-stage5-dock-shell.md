# Windows port — Qt dock and modules (Alpha)

The Windows implementation uses PySide6-Essentials for the UI, Win32 AppBar registration
for shell reservation, DWM system backdrops for Acrylic, and the shared
interface-independent Kai state/neural runtime.

## Implemented in source

- Frameless top/bottom AppBar dock with shell-change and DPI/display message handling.
- Native DWM Acrylic request on the bar, Kai popover, module hub and converter,
  with an opaque fallback when Acrylic is disabled or unavailable.
- Kai face renderer and Qt animator; click popover, pointer petting, local
  petting gesture recognition, manual drag with spring return and idle wandering
  constrained to collision-free regions.
- File drag-and-drop onto the bar, file validation, format selection and
  conversion on a worker thread. Image formats include SVG rasterization and
  ICO output through the Qt/Pillow backend.
- Offline Almeida (1911) Bible reader using the bundled SQLite database.
- Holy Touch scheduler with local verse and Daily Walk slots, preferences and
  local notifications. It runs while the bar is running, not only while the
  module window is open. The 18:00 verse is held in local settings while the
  Windows session is locked and delivered after unlock when WTS session
  notifications are available; desktop-state probing is used as a fallback.
- NotesStore-backed notes; persistent productivity reminders; a timer/Pomodoro
  service that remains active while module dialogs are closed and restores
  paused after restart.
- Clipboard history for text, images and file references, with capture toggles.
- Global Windows media keys (previous/play-pause/next/volume); media metadata
  and artwork are not yet integrated.
- Screen Color Picker, local color history/favorites, manual Kairos Flow
  profiles, web search via the default browser, Documents/Downloads shortcuts.
- Preferences for bar edge/height, clock, Acrylic tint and optional Windows
  startup registration.
- Alpha marker and tray menu.

## Smoke-test status

- Built the Windows x64 folder with PyInstaller 6.22.3, Python 3.12.10 and
  PySide6-Essentials 6.9.3. The resulting PE executable starts under Wine 11.0.
- The dock window became visible at 1920 × 56 px along the bottom edge, and the
  process remained running without startup output or an import error.
- This is a Linux/Wine smoke test, not a native Windows test. It cannot certify
  Windows Explorer AppBar reservation, DWM Acrylic, WTS session notifications
  or other Windows-shell behavior.

## Known limitations

- No Windows SMTC metadata/artwork integration yet; media controls send global
  media keys only.
- Kairos Flow now has profile rows with module counts, active-state indication,
  create/edit/delete controls, and a two-column module editor. Activating a
  profile updates the dock buttons and module visibility; deactivation restores
  the previous visible-module set. Profile definitions and normalization are
  toolkit-neutral and shared with the GTK implementation.
- Contextual application suggestions remain visibly disabled in the Windows
  UI until a privacy-reviewed foreground-app detection adapter is implemented.
- Document and video conversions depend on external LibreOffice/FFmpeg tools
  being installed and discoverable. Those backends need Windows-specific tests.
- The clipboard stores image copies under the local application data folder
  and file paths as references; it does not copy the referenced files.
- The native Windows screen Color Picker and Acrylic rendering need validation
  on Windows 11, including HDR, display scaling and multiple monitors.
- AppBar/DPI/multi-monitor recovery and startup registry behavior have source
  coverage only; they have not been exercised on a Windows machine.
- Native Windows validation is still outstanding for AppBar reservation, DWM/Acrylic,
  WTS lock/unlock notifications, DPI, multi-monitor recovery and startup registration.
  Clean install/uninstall, code signing and upgrade behavior also remain untested.

## Run from Windows development environment

    py -3.12 -m venv .venv-win
    .venv-win\Scripts\python.exe -m pip install -e ".[windows]"
    .venv-win\Scripts\python.exe tools\windows\run_alpha.py

## Build an alpha folder

    .\tools\windows\build_alpha.ps1

This creates a PyInstaller folder build under dist/windows-alpha. It is not
an installer, is not signed, and must not be described as a stable release.

## Kairos Flow parity update — 2026-12-03

The Windows Flow panel now follows the Linux reference layout: compact heading
with a plus action, short description, rounded profile rows on a subtly lighter
surface, module-count badges, active-state indicator, edit/delete actions, a
separator, and a contextual-suggestions control. The resting popup is sized to
366 × 323 px; the profile editor expands to 312 × 599 px. The
contextual-suggestions control is disabled with an explanation because Windows
foreground-app detection is not implemented.

The profile data contract lives in `kairos_bar/core/kairos_flow_profiles.py`
without GTK or Qt imports. The Windows UI applies and restores `visible_modules`
and updates the dock toolbar immediately. The shared profile contract has four
unit tests. Full host suite: 243 tests passed, 3 Qt tests skipped because
PySide6 is not installed in the Linux development environment. This does not
replace a native Windows 11 visual and interaction test.
