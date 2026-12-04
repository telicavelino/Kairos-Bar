# Kairos Bar for Windows — Stage 3 contracts

This note records the interface-independent contracts prepared before the Qt
UI and full Win32 AppBar are implemented. The existing GTK window remains the
Linux adapter. No AppBar registration or desktop integration is performed by
these contracts.

## Domain boundary

- `kairos_bar.core.kai_state` owns the current `KaiState`, `KaiConfig`, and
  expression-shape catalogue. Cairo/GTK consumes the state; a future Qt
  renderer must consume the same model.
- `kairos_bar.core.kai_behavior` preserves the existing decoder-to-expression
  mapping, duplicate suppression, and owner-thread rule.
- `kairos_bar.core.kai_expression_priority` preserves the utility-expression
  priority values, insertion-order tie breaking, and expiry decisions. The
  GTK animator still owns GLib timers and rendering; a future Qt animator can
  consume the same arbitration contract with Qt timers.
- `kairos_bar.core.kai_stimuli` remains the source of the observed `POKE` and
  `DRAG` inputs. It does not infer keyboard, application, or desktop activity.
- `kairos_bar.core.kai_movement` holds the collision-aware movement model and
  deterministic idle policy. The interface owns frame scheduling and geometry.
- `kairos_bar.core.kai_runtime` owns the isolated neural worker and state
  lifecycle. It has no GTK or Qt import; an injected dispatcher is responsible
  for delivering decoded changes on the UI thread. The present GTK adapter
  injects GLib. A Qt adapter can inject a queued Qt signal/dispatcher without
  changing the worker or neural network.
- Existing `kairos_bar.interface.bar.*` modules remain compatibility facades
  while the current application and tests are migrated incrementally.

The neural network, stimuli, motor thresholds, persistence fields, tick rate,
utility priority rules, personality logic, and renderer have not been changed
as part of this extraction.

## Characterization suite

`tests/test_kai_characterization.py` freezes expression names and fallback,
motor resolution, utility priorities and precedence, real POKE/DRAG vectors,
seeded idle-motion output, temporary personality-memory round trips, and
seeded original neural decoder output.
`tests/test_kai_runtime_port.py` verifies worker-to-owner dispatch, input
filtering, and cancellation on shutdown. These tests are reusable contracts
for a future Qt adapter. They do not claim visual equivalence; that requires a
Windows build and manual comparison.

## Windows Acrylic contract and visual proof

The Windows adapter uses the documented DWM
`DWMWA_SYSTEMBACKDROP_TYPE` attribute. `DWMSBT_TRANSIENTWINDOW` selects Desktop
Acrylic on Windows 11 build 22621 or later; the adapter reports an opaque
fallback when the OS build or native call does not support it. The requested
preference remains Acrylic in that case.

The documented DWM system-backdrop API does not provide a blur-radius or
strength slider. The settings contract therefore keeps tint color and tint
opacity separate from the native Acrylic request. The standalone
`tools/windows/acrylic_probe.py` has a tint-opacity slider; the slider changes
the translucent foreground tint, not DWM's blur strength. When DWM is
unavailable, the probe paints an opaque `#111111` surface. Run it on a Windows
11 22H2-or-later machine with PySide6 to visually verify real DWM Acrylic. It
is not an AppBar and is not integrated with the dock.

This host is Linux, so the Windows native call and visual result have not been
executed here. The probe is source-complete but must be run and visually
checked on Windows before Acrylic can be called validated. A successful DWM
return code confirms the attribute request was accepted; it cannot replace
visual confirmation that desktop policy and system effects rendered it.

## Manual diagnostic export and privacy

`kairos_bar.core.diagnostics.DiagnosticReport` serializes a fixed allowlist:
application/OS/Python versions, architecture, normalized capability tokens,
and stable issue codes/HRESULTs. It rejects free-form error text and paths. It
does not collect data, run on startup, write a file, send a report, or include
usernames, hostnames, personal paths, clipboard contents, music history,
notes, Bible history, personality, or neural memory. A later UI may create a
report only after an explicit beta-tester action and save it through a local
file picker; there is no upload or telemetry contract.

## Not implemented in this stage

- Qt Widgets application/window and renderer.
- Win32 AppBar registration, monitor selection, DPI handling, shell/taskbar
  coordination, or startup integration.
- Persistent Windows preferences/data paths.
- Preference UI for Acrylic/tint settings.
- A Qt dispatcher implementation.
- Beta-tester diagnostic collection UI or file picker.
- Windows execution, package build, or visual validation.
