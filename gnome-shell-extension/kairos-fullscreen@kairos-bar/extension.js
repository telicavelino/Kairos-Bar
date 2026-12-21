/*
 * Kairos Fullscreen Bridge
 * Exposes the focused Mutter window's fullscreen state to Kairos Bar.
 */
import Gio from 'gi://Gio';
import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';

const OBJECT_PATH = '/org/kairos/KairosShell';
const INTERFACE_XML = `
<node>
  <interface name="org.kairos.KairosShell">
    <method name="IsActiveWindowFullscreen">
      <arg name="fullscreen" type="b" direction="out"/>
    </method>
  </interface>
</node>`;

export default class KairosFullscreenBridge extends Extension {
    enable() {
        this._exported = Gio.DBusExportedObject.wrapJSObject(INTERFACE_XML, this);
        this._exported.export(Gio.DBus.session, OBJECT_PATH);
    }

    disable() {
        if (this._exported) {
            this._exported.unexport();
            this._exported = null;
        }
    }

    IsActiveWindowFullscreen() {
        try {
            const win = global.display.focus_window;
            return Boolean(win && win.is_fullscreen());
        } catch (e) {
            console.error('[Kairos Fullscreen Bridge] Could not inspect focused window', e);
            return false;
        }
    }
}
