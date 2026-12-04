# Lucide icon credits

Kairos-Bar bundles SVG icons from the Lucide icon library.

- Project: https://lucide.dev/
- Source: https://github.com/lucide-icons/lucide
- Icons used: `search`, `clipboard`, `music` (`eighth-note` SVG), `play`, `pause`, `skip-back`, `skip-forward`, `shuffle`, `repeat`, `volume-2`, `timer`, `rotate-ccw`, `kairos-rotate-ccw` (app-specific alias), `circle-stop`, `refresh-ccw`, `pipette`, `calendar-days`, `bell`, `wrench`, `flower`, `book`, `notebook-pen`, `cog`, `film`, `image`, `file`, `power`, and `x`, `kairos-x` (app-specific alias).
- The toolbar resolves the current upstream `pipette` and `timer` artwork through the app-specific names `kairos-pipette-symbolic` and `kairos-timer-symbolic`, avoiding same-named icons supplied by the desktop theme.
- The application close button resolves the supplied upstream `power` SVG through `kairos-power-symbolic`, avoiding substitution by a same-named desktop icon.
- The media popover resolves the supplied upstream `refresh-ccw` SVG through `kairos-refresh-ccw-symbolic`, avoiding theme substitution.
- There are no bundled icon fonts or external icon packages. The application SVGs are the Lucide assets in this directory; GTK's desktop theme is only used for the timer-completion notification icon (`alarm-symbolic`), which is outside the Kairos-Bar interface.
- License: ISC. The complete upstream license notice is included in `LICENSE`.

The SVGs are stored locally so the application does not need network access to display its icons. They use Lucide's 24 × 24 outline style and are recolorable through GTK's symbolic icon styling.
