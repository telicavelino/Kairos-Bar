# Windows copy — Stage 4 Qt Kai proof

This proof is a small, ordinary Qt Widgets window for exercising the shared
Kai model and worker. It is intentionally separate from the AppBar, taskbar,
monitor/DPI work, and the standalone Acrylic probe. It does not start the GTK
application.

## What is connected

- `KaiState` and the existing expression shapes are rendered by `KaiCanvas`
  with `QPainter`; the canvas draws the same green eyes and conditional mouth.
- `KaiQtAnimator` uses Qt timers for blink, expression interpolation, mouth
  interpolation, and expression priority. It does not alter the neural network,
  stimulus vocabulary, memory, or personality rules.
- A click on Kai or **Send POKE** records the existing `POKE` stimulus. The
  window sends snapshots to `KaiRuntime` from its Qt thread. Neural work stays
  on the runtime worker thread.
- `QtOwnerThreadDispatcher` returns worker results through a Qt signal with
  `QueuedConnection`, so `KaiBehaviorCoordinator`, `KaiBehavior`, labels, and
  animation state are updated on the Qt owner thread.
- On close, UI timers stop immediately, runtime shutdown is requested without
  joining on the UI thread, and the dispatcher rejects queued callbacks. A
  cleanup thread waits for the worker and then removes the proof's temporary
  neural-state directory. No user configuration or Kai data is read or written.

The proof currently implements only face rendering, blinking, neural motor to
existing-expression mapping, and POKE delivery. GTK popovers, petting gestures,
file drag/drop, autonomous movement, messages, preferences, AppBar behavior,
and Acrylic are outside this proof.

## Run the proof

In a Windows development virtual environment with Python, PySide6, and NumPy
available, from the project root:

```powershell
.\.venv-win\Scripts\python.exe tools\windows\qt_kai_probe.py
```

If preparing a new isolated environment, install only into that environment:

```powershell
py -3.12 -m venv .venv-win
.\.venv-win\Scripts\python.exe -m pip install PySide6 numpy
```

On Linux, if PySide6 is already available in the project virtual environment,
the same standalone proof can be launched from a graphical session with:

```text
.venv/bin/python tools/windows/qt_kai_probe.py
```

For a non-visual run, set `QT_QPA_PLATFORM=offscreen`; this is useful for the
automated Qt tests, but cannot validate how the window looks or feels.

The proof can still open if NumPy is absent, but `KaiRuntime` will report that
the neural worker is disabled; that is not a successful neural integration
test. The probe uses a temporary directory for its brain state and removes that
directory after the worker stops.

## Tests and host limits

Run the toolkit-neutral worker lifecycle test with:

```text
.venv/bin/python -m unittest discover -s tests -p 'test_kai_runtime_port.py'
```

When PySide6 is installed in the selected test environment, run the offscreen
Qt bridge, window-close, and QPainter tests with:

```text
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -p 'test_qt_kai_probe.py'
```

The Qt tests skip cleanly when PySide6 is unavailable. Offscreen tests verify
signal threading, cancellation after close, timer shutdown, and rendered
pixels; they do not substitute for visual interaction tests.

This implementation has not been run on Windows in this stage. Native Windows
window behavior, Windows packaging, DPI scaling, AppBar/taskbar interaction,
multi-monitor behavior, and DWM Acrylic remain unvalidated. This Linux host
also lacks PySide6, so only toolkit-neutral tests and static/import checks can
run here. Do not treat the Linux checks as Windows validation.
