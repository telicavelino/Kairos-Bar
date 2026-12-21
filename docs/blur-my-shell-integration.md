# Kairos Blur integration — Kairos Bar Synapse

Kairos Bar Synapse integrates optionally with its own GNOME Shell extension
**Kairos Blur — Synapse** (kairos-blur-synapse@kairos-bar). It has a dedicated
GSettings schema (org.gnome.shell.extensions.kairos-blur-synapse) and D-Bus
interface (org.kairos.KairosBlurSynapse), separate from the standard Kairos
Bar extension. The integration is optional.

## Main bar

When bar blur is enabled, the GTK panel background is set to alpha 0 so the
compositor's live Blur or Liquid Glass backdrop can show through. Text, icons,
Kai and controls remain fully opaque.

The Bar page in Kairos Blur — Synapse owns the bar's tint color and tint
opacity. These controls are independent from the app's **Opacidade do fundo**
preference.

## Popovers

The Popovers page exposes tint color and opacity controls. They are two-way
synchronized with the existing Kairos Bar Synapse preferences: tint color maps
to **Cor do fundo**, and tint opacity maps to **Opacidade do fundo**. There is
one stored value for each setting, so the two interfaces stay aligned.

## Window background opacity

The **Opacidade do fundo** slider under **Personalização** ranges from 0 to
100%. At 0%, the theme's current appearance is preserved; at 100%, supported
window backgrounds become opaque. Only background-color is changed: text,
icons, buttons and other controls are never faded.

When bar blur is active, the main panel is excluded from this slider so its
alpha remains exactly 0 for compositor blur. Popovers continue to follow the
shared color and opacity preferences.

Blur radius, brightness, style and Liquid Glass parameters remain independently
configurable for the bar and popovers in Kairos Blur — Synapse.
