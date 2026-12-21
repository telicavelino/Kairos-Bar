# Windows parity implementation handoff — 2026-12-21

## Workspace boundaries

- Windows KB working copy: `/home/telicavelino/Documentos/Projetos/Kairos Bar` (branch `windows-parity-2026-12-20`).
- Linux KB reference: `/home/telicavelino/Documentos/Projetos/Kairos Bar (Linux)`.
- Linux KBS reference: `/home/telicavelino/Documentos/Projetos/Kairos Bar Synapse`.
- Windows KBS project: `/home/telicavelino/Documentos/Projetos/Kairos Bar Synapse (Windows)`.

Linux references were not modified.

## Implemented & fixed in this continuation

1. **Safe Browsing preferences & action parity (KB & KBS)**:
   - Added `safe_browsing_enabled` (`False` default) and `safe_browsing_action` (`"tab"` default) to `kairos_bar/core/settings.py` `DEFAULTS`.
   - Added `"Proteção e privacidade"` section to `BackdropPreferencesDialog` in `kairos_bar/interface/qt/bar_window.py` with Safe Browsing toggle and action selector (`Fechar aba` / `Fechar navegador`), integrated with snapshot/restore on Cancel and live apply.
   - Updated `_poll_browser_content()` to use the configured `safe_browsing_action` instead of hardcoded `"tab"`.
2. **Preferences UI layout refinement (KB & KBS)**:
   - Unified the opacity slider row in `BackdropPreferencesDialog` to match the other sliders (`"Opacidade"` label + slider + fixed-width right-aligned `%` label), eliminating horizontal jitter when dragging from `0%` to `100%`, and widened the dialog to `388x560`.
3. **Windows Native Messaging `.cmd` launcher fix (KB & KBS)**:
   - Fixed `tools/windows/install_browser_native_host.py` to generate `kairos_browser_host.cmd` and point the manifest `"path"` to it (Windows Chrome/Edge/Brave/Firefox ignore `"args"` in native messaging manifests).
4. **Windows KBS direct Kai click & theme-synced `KaiChatWindow`**:
   - Clicking Kai directly in Windows KBS (`_on_kai_clicked`) now opens `KaiChatWindow` without a hit reaction or `KaiPopoverDialog`, matching Linux KBS; removed the redundant `"Kai"` toolbar button.
   - Upgraded `KaiChatWindow` (`kai_chat_window.py`) with `WA_TranslucentBackground` + rounded `QFrame#chatSurface`, Mac Tahoe Dark/White theme support (`apply_theme`), status indicator (`Inteligência local pronta`, `A iniciar Qwen3…`, `Qwen3 local · pronto`, `Qwen3 descarregado · memória libertada`), close button, and thread-safe idle unload signal.
   - Updated KBS tray icon menu/tooltip to `"Kairos Bar Synapse"`.

## Verified in Wine (`wine-11.0`, `C:\KairosPython312\python.exe`, PySide6 `6.9.3`, numpy `2.5.5`)

- Tested in two isolated prefixes (`/tmp/kairos-wine/kb` and `/tmp/kairos-wine/kbs`):
  - **KB**: `KairosBarWindow` (`1920x56`, `KaiCanvas 64x42`), `BackdropPreferencesDialog` (Safe Browsing controls, opacity slider, Dark <-> White live theme switch, Cancel snapshot restore), Kai click -> `KaiPopoverDialog`, `WindowsModuleHub`, and clean close.
  - **KBS**: `KairosBarWindow` (`1920x56`, `KaiCanvas 64x42`), direct Kai click -> `KaiChatWindow` (no `KaiPopoverDialog`, no redundant toolbar button), Dark/White theme switch, `new_conversation()`, close/reopen, Safe Browsing preferences, and clean close.
  - **Native Messaging**: `install_browser_native_host.py` generated `kairos_browser_host.cmd`, valid JSON manifest, and registered HKCU keys for Chrome, Edge, Brave, Chromium, and Firefox.

## Missão 2 — Visual audit, refinement, and distribution readiness

1. **White-theme toolbar & custom bar-color contrast (`KB` & `KBS`)**:
   - Fixed invisible white-on-white toolbar icons when switching to the White theme (`#F5F6F4`) or a light custom bar background: `_refresh_toolbar_appearance()` in `bar_window.py` now computes contrast-aware foreground (`#161916` vs `#F2F4EF`) and re-tints all toolbar icons, clock label, and hex entry live.
2. **Live theme switching inside Preferences (`KB` & `KBS`)**:
   - Added `_apply_dialog_theme(mode)` in `BackdropPreferencesDialog` so toggling `Escuro` ↔ `Claro` immediately updates the Preferences dialog surface, group boxes, labels, buttons, and icons.
3. **Bible popover right-edge clipping (`KB` & `KBS`)**:
   - Widened the Bible tab footprint in `_open_module()` from `(348, 390)` to `(384, 410)`, eliminating clipping of the `>` next-chapter button and bottom-right pin button.
4. **Distribution & frozen-bundle path resolution (`KBS`)**:
   - Updated `synapse_runtime.py` to resolve `sys._MEIPASS` and `Path(sys.executable).parent` (`llama-server.exe`, `bin/llama-server.exe`, `models/qwen3-0.6b/Qwen3-0.6B-Q4_K_M.gguf`) for PyInstaller `--onedir` builds (`tools/windows/build_alpha.ps1`).

## Wine limitations & items requiring real Windows 11 validation

- **Not validated through Wine** (requires real Windows 11 build 22621+):
  - Native DWM Acrylic (`DWMWA_SYSTEMBACKDROP_TYPE = DWMSBT_TRANSIENTWINDOW`), compositor blur behind the bar/popovers, and exact Windows 11 AppBar taskbar interaction.
  - `llama-server.exe` Windows binary execution and Qwen3-0.6B inference (no `llama-server.exe` bundled on Linux host).
  - PyInstaller `.exe` build (`tools/windows/build_alpha.ps1` requires Windows `.venv-win` and sufficient disk space).
  - Real Chrome/Edge/Firefox browser extension <-> `kairos_browser_host.cmd` end-to-end IPC on Windows.

## Parity status summary (KB & KBS Windows vs Linux)

- **Dock bar, Kai animations, Pestinha neural core, affect engine, petting, drag & drop**: Implementada e testada (Wine + host).
- **Preferences, themes (Dark/White), Safe Browsing toggle & action**: Implementada e testada (Wine + host).
- **KBS Synapse chat window, direct Kai click, idle unload, clean shutdown**: Implementada e testada (Qt/Wine; `llama-server.exe` inference pendente de binário Windows).
- **Browser extension & Native Messaging Host**: Implementada e testada (installer/manifest em Wine; browser real Windows pendente).
- **DWM Acrylic / Windows 11 compositor blur**: Implementada no código, bloqueada por limitação do ambiente (requer Windows 11 real).
- **Windows PyInstaller build (`build_alpha.ps1`)**: Pendente (requer ambiente Windows e espaço em disco).

## Independent continuation validation — 2026-12-21

The following checks were rerun after the previous agent session stopped:

- **Windows KB compileall**: passed.
- **Windows KB unittest**: 284 tests ran; 15 skipped; 1 failure. The failing test is `test_theme_notes.NotesPopoverGtkTests.test_open_close_and_live_theme_change_preserve_editor_content` in the GTK4 Notes popover test. It expected the root widget foreground to become dark after switching to the white theme, but read a red-channel value of `0.9490` (still light). This is a real failing assertion in the copied project test suite and must not be reported as green. The test exercises the GTK Notes popover, not the native Windows Qt bar; its relevance to the Windows build should be assessed, but it remains unresolved.
- **Windows KBS compileall**: passed.
- **Windows KBS unittest**: 288 tests ran; 15 skipped; all passed.
- **Windows KB `git diff --check`**: passed. Existing modified and untracked files were preserved.
- **Wine 11 / Python 3.12.10 / PySide6 6.9.3 / NumPy 2.5.5 smoke checks**: both Windows project imports passed. With `QT_QPA_PLATFORM=offscreen`, KB bar and Preferences instantiated and closed cleanly (bar geometry 1920x44; Preferences 388x560). KBS bar, Preferences, and KaiChatWindow instantiated; `new_conversation()` succeeded; all windows closed cleanly (bar geometry 1920x56; Preferences 388x560).
- These were **offscreen Qt lifecycle smoke tests**, not screenshot-based visual verification. They do not validate pixel-level appearance, real compositor blur, Acrylic/Mica, DWM, AppBar integration, llama-server.exe, or Qwen inference.
- The existing default Wine prefix `/home/telicavelino/.wine` was used and preserved. The temporary smoke-test script was removed after execution.
- Disk remained critically constrained at approximately 3.3 GB free (99% usage); no PyInstaller build was attempted.

### Remaining work / truthful status

1. Investigate and resolve or explicitly classify the single KB GTK Notes theme test failure; rerun the complete KB suite afterwards.
2. Perform screenshot-based visual verification in an interactive Wine desktop session. The offscreen smoke test above is not a substitute.
3. Validate native DWM Acrylic/Mica, Windows 11 AppBar, browser Native Messaging IPC, PyInstaller packaging, llama-server.exe and Qwen inference on a real Windows 11 environment.
4. Preserve the current working tree. The Windows KBS directory currently has no Git metadata at its project root, so its changes cannot be verified through `git status` there.

## Follow-up — GTK theme test race fixed and full suites green (2026-12-21)

Investigated the previously failing KB test `NotesPopoverGtkTests.test_open_close_and_live_theme_change_preserve_editor_content`.

**Root cause:** the test reloaded the GTK CSS provider and immediately queried `controller.root.get_color()` in the same callback. GTK had not yet processed the CSS invalidation, so the assertion observed the previous dark-theme computed color. The production theme path already reloads the provider and updates the Notes controller; this was a timing race in the regression test, not a confirmed application theme defect.

**Correction:** changed the test to read the computed white-theme color on a short GLib main-loop timeout (32 ms), allowing GTK to refresh style state. No production application code was changed.

**Verification after correction:**
- Focused GTK Notes live-theme test: passed.
- Windows KB: `compileall` passed; full suite **284 tests passed, 15 skipped, 0 failures**; `git diff --check` passed.
- Windows KBS: `compileall` passed; full suite **288 tests passed, 15 skipped, 0 failures**.
- Previous Wine Qt offscreen lifecycle smoke checks remain valid: KB bar/preferences and KBS bar/preferences/chat constructed and closed cleanly. These are not screenshot-based visual checks and do not validate native DWM blur.
- Disk remained at approximately 3.3 GB free; no packaging build was attempted.
