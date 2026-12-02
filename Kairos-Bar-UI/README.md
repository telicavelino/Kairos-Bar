# Kairos-Bar UI reference

Independent HTML/CSS preview of the current Kairos-Bar GTK interface. It does not replace or modify the GTK application. The reference uses no JavaScript.

## Open

Open `index.html` directly in a browser. The preview uses local CSS and Lucide SVG files; it does not need a build step, server, framework, or network connection.

## Included

- The current bottom bar arrangement, launcher, clipboard, media, color picker, timer, tools, clock, and settings.
- The currently visible empty states for clipboard, media, and placeholder modules.
- Popovers for clipboard, media, color picker, timer, launcher, and tools.
- The Preferences window and its current controls for position, clock, background color/opacity, bar height, icon size, bar width, and exit action.
- Local Lucide outline SVGs and attribution/license information in `assets/icons/`.

This is a visual reference. Search disclosure, preferences visibility, color chooser disclosure, media state, and timer action states use native HTML controls and CSS only. The music and timer states are manual demonstrations; they do not connect to a media player or run a countdown. No album-cover asset or active MPRIS track is available in the current app state, so the music-note SVG is a stand-in cover for the simulated player state. The browser cannot terminate the GTK app, reserve screen space as a dock, or reproduce native GTK window decorations and chooser widgets exactly.

## Differences and limits

- The GTK media toolbar currently uses text glyphs for previous/play/next; this preview uses Lucide SVG controls because the UI reference was requested to use only Lucide icons.
- GTK's native `Gtk.ColorChooserWidget` could not be visually inspected in this session. The preview marks that widget as omitted instead of guessing its appearance; the background-color control uses a browser color input and therefore does not match GTK's native chooser.
- GTK popovers, dropdowns, switches, sliders, and system titlebar rendering are approximated in CSS. Their behavior and spacing can vary by GTK theme, toolkit version, scaling, and display server.
- Bar width is measured against the browser viewport here. GTK measures against the monitor work area.
- The preview places its bar at the viewport edge but does not reserve desktop space or provide dock behavior.

## Dock session finding

The current session reports `XDG_SESSION_TYPE=wayland`, `WAYLAND_DISPLAY=wayland-0`, `XDG_CURRENT_DESKTOP=zorin:GNOME`, and `GDMSESSION=zorin`. `DISPLAY=:0` is also set, which provides an XWayland display to X11 clients; it does not make the desktop session an X11 session. The existing Kairos-Bar dock integration explicitly requires an X11/GDK X11 window to set its X11 window-manager dock properties. Therefore, the reported message is consistent with this Wayland session, and the application falls back to an ordinary window. The dock issue remains unresolved; no compositor, session, or GTK code was changed for this reference project.
