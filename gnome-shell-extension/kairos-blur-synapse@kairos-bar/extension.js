import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';

import { Connections } from './conveniences/connections.js';
import { EffectsManager } from './pipelines/effects_manager.js';
import { PipelinesManager } from './pipelines/pipelines_manager.js';
import { DynamicPipeline } from './render/dynamic_surface.js';
import { track_painted_views } from './render/backdrop/painted_view.js';
import { clear_snippets } from './render/shader/snippet_cache.js';
import { attach_popup_mask } from './popup_mask.js';
import { compute_scale, place_dynamic_blur } from './window_geometry.js';

const KAIROS_CLASSES = new Set(['KairosBarSynapse', 'kairos-bar-synapse']);
const KAIROS_APP_ID = 'app.kairos.bar.synapse';
const BLUR_ACTOR_NAME = 'kairos-blur-backdrop';

const POPUP_WINDOW_TYPES = new Set([
    Meta.WindowType.DROPDOWN_MENU,
    Meta.WindowType.POPUP_MENU,
    Meta.WindowType.MENU,
    Meta.WindowType.UTILITY,
    Meta.WindowType.DIALOG,
    Meta.WindowType.OVERRIDE_OTHER,
]);

const OBJECT_PATH = '/org/kairos/KairosBlurSynapse';
const INTERFACE_XML = `
<node>
  <interface name="org.kairos.KairosBlurSynapse">
    <method name="SetEnabled">
      <arg name="enabled" type="b" direction="in"/>
    </method>
    <method name="SetTargetConfig">
      <arg name="target" type="s" direction="in"/>
      <arg name="config_json" type="s" direction="in"/>
    </method>
    <method name="GetConfig">
      <arg name="config" type="s" direction="out"/>
    </method>
    <method name="GetStatus">
      <arg name="status" type="s" direction="out"/>
    </method>
    <signal name="ConfigChanged">
      <arg name="status" type="s"/>
    </signal>
  </interface>
</node>`;

export default class KairosBlurBridgeExtension extends Extension {
    enable() {
        this._settings = this.getSettings();
        this._config = this._readSettingsConfig();
        this._connections = new Connections();
        this._mutterSettings = new Gio.Settings({ schema: 'org.gnome.mutter' });
        this._kairosPids = new Set();
        this._kairosDockWindows = new Set();
        this._trackedWindows = new Map();

        track_painted_views(this._connections);
        this._effectsManager = new EffectsManager(this._connections);
        this._pipelinesManager = new PipelinesManager(this._config);

        this._connections.connect(
            this._settings,
            'changed',
            () => this._onSettingsChanged()
        );

        this._exported = Gio.DBusExportedObject.wrapJSObject(INTERFACE_XML, this);
        this._exported.export(Gio.DBus.session, OBJECT_PATH);

        this._connections.connect(
            global.display,
            'window-created',
            (_display, metaWindow) => this._trackWindow(metaWindow)
        );
        this._connections.connect(
            global.display,
            'in-fullscreen-changed',
            () => this._reconcileAllVisibility()
        );
        this._connections.connect(
            Main.overview,
            ['showing', 'hidden'],
            () => this._reconcileAllVisibility()
        );

        this._scanWindows();
    }

    disable() {
        if (this._exported) {
            this._exported.unexport();
            this._exported = null;
        }
        for (const metaWindow of [...this._trackedWindows.keys()])
            this._untrackWindow(metaWindow);
        this._trackedWindows.clear();
        this._kairosDockWindows.clear();
        this._kairosPids.clear();

        this._connections?.disconnect_all();
        this._connections = null;
        this._effectsManager?.destroy?.();
        this._effectsManager = null;
        this._pipelinesManager?.destroy?.();
        this._pipelinesManager = null;
        this._mutterSettings = null;
        this._settings = null;
        clear_snippets();
    }

    _readTargetFromSettings(prefix) {
        return {
            enabled: this._settings.get_boolean(`${prefix}-enabled`),
            style: this._settings.get_string(`${prefix}-style`) === 'liquid_glass'
                ? 'liquid_glass'
                : 'blur',
            sigma: this._settings.get_int(`${prefix}-sigma`),
            brightness: this._settings.get_double(`${prefix}-brightness`),
            refraction: this._settings.get_double(`${prefix}-refraction`),
            noise: this._settings.get_double(`${prefix}-noise`),
            tintOpacity: this._settings.get_int(`${prefix}-tint-opacity`),
            tintColor: this._settings.get_string(`${prefix}-tint-color`),
            tintConfigured: prefix === 'popovers'
                ? this._settings.get_boolean('popovers-tint-configured')
                : true,
        };
    }

    _readSettingsConfig() {
        return {
            globalEnabled: this._settings.get_boolean('global-enabled'),
            bar: this._readTargetFromSettings('bar'),
            popovers: this._readTargetFromSettings('popovers'),
        };
    }

    _pipelineConfigChanged(prev, next) {
        return ['bar', 'popovers'].some(key => {
            const a = prev?.[key];
            const b = next?.[key];
            if (!a || !b)
                return true;
            return a.style !== b.style
                || a.sigma !== b.sigma
                || a.brightness !== b.brightness
                || a.refraction !== b.refraction
                || a.noise !== b.noise;
        });
    }

    _onSettingsChanged() {
        const prevConfig = this._config;
        const prevBarStyle = prevConfig.bar.style;
        const prevPopoversStyle = prevConfig.popovers.style;
        this._config = this._readSettingsConfig();
        if (this._pipelineConfigChanged(prevConfig, this._config))
            this._pipelinesManager.updateConfig(this._config);
        this._updateTrackedTints();
        if (prevBarStyle !== this._config.bar.style)
            this._switchPipelinesForKind('dock');
        if (prevPopoversStyle !== this._config.popovers.style)
            this._switchPipelinesForKind('popup');
        this._reconcileAll();
        this._emitConfigChanged();
    }

    _updateTrackedTints() {
        for (const entry of this._trackedWindows.values()) {
            if (!entry.pipeline)
                continue;
            const target = this._getTargetConfig(entry.kind);
            if (entry.kind === 'dock')
                entry.pipeline.set_tint?.(target.tintColor, target.tintOpacity / 100);
            else
                entry.pipeline.set_tint?.('#000000', 0);
            entry.blurActor?.queue_redraw();
        }
    }

    _emitConfigChanged() {
        if (!this._exported)
            return;
        try {
            this._exported.emit_signal(
                'ConfigChanged',
                new GLib.Variant('(s)', [this.GetStatus()])
            );
        } catch (error) {
            console.error('[kairos-blur] Failed to emit ConfigChanged:', error);
        }
    }

    SetEnabled(enabled) {
        const next = Boolean(enabled);
        if (this._settings && this._settings.get_boolean('global-enabled') !== next)
            this._settings.set_boolean('global-enabled', next);
    }

    SetTargetConfig(target, configJson) {
        if (!this._settings || (target !== 'bar' && target !== 'popovers'))
            return;
        try {
            const parsed = JSON.parse(configJson);
            if (!parsed || typeof parsed !== 'object')
                return;
            if ('enabled' in parsed)
                this._settings.set_boolean(`${target}-enabled`, Boolean(parsed.enabled));
            if ('style' in parsed) {
                const style = parsed.style === 'liquid_glass' ? 'liquid_glass' : 'blur';
                this._settings.set_string(`${target}-style`, style);
            }
            if ('sigma' in parsed) {
                const sigma = Math.max(4, Math.min(100, Math.round(Number(parsed.sigma) || 30)));
                this._settings.set_int(`${target}-sigma`, sigma);
            }
            if ('brightness' in parsed) {
                const brightness = Math.max(0.2, Math.min(1.0, Number(parsed.brightness) || 0.85));
                this._settings.set_double(`${target}-brightness`, brightness);
            }
            if ('refraction' in parsed) {
                const refraction = Math.max(0.0, Math.min(1.5, Number(parsed.refraction) || 0.90));
                this._settings.set_double(`${target}-refraction`, refraction);
            }
            if ('noise' in parsed) {
                const noise = Math.max(0.0, Math.min(0.30, Number(parsed.noise) || 0.06));
                this._settings.set_double(`${target}-noise`, noise);
            }
            if ('tintOpacity' in parsed) {
                const opacity = Math.max(0, Math.min(100, Math.round(Number(parsed.tintOpacity) || 0)));
                this._settings.set_int(`${target}-tint-opacity`, opacity);
            }
            if ('tintColor' in parsed) {
                const color = String(parsed.tintColor);
                if (/^#[0-9a-fA-F]{6}$/.test(color))
                    this._settings.set_string(`${target}-tint-color`, color.toUpperCase());
            }
            if (target === 'popovers' && ('tintOpacity' in parsed || 'tintColor' in parsed))
                this._settings.set_boolean('popovers-tint-configured', true);
        } catch (error) {
            console.error('[kairos-blur] Invalid SetTargetConfig payload:', error);
        }
    }

    GetConfig() {
        return JSON.stringify({
            globalEnabled: this._config.globalEnabled,
            bar: this._config.bar,
            popovers: this._config.popovers,
        });
    }

    GetStatus() {
        let blurredCount = 0;
        let dockCount = 0;
        let popupCount = 0;
        for (const [metaWindow, entry] of this._trackedWindows.entries()) {
            if (entry.blurActor) {
                blurredCount += 1;
                if (this._isKairosDockWindow(metaWindow))
                    dockCount += 1;
                else
                    popupCount += 1;
            }
        }
        const barActive = Boolean(this._config.globalEnabled && this._config.bar.enabled);
        const popoversActive = Boolean(this._config.globalEnabled && this._config.popovers.enabled);
        return JSON.stringify({
            enabled: this._config.globalEnabled,
            globalEnabled: this._config.globalEnabled,
            barActive,
            popoversActive,
            bar: this._config.bar,
            popovers: this._config.popovers,
            standalone: true,
            trackedCount: this._trackedWindows.size,
            blurredCount,
            dockCount,
            popupCount,
        });
    }

    _isTargetEnabled(kind) {
        if (!this._config.globalEnabled)
            return false;
        if (kind === 'dock')
            return this._config.bar.enabled;
        if (kind === 'popup')
            return this._config.popovers.enabled;
        return false;
    }

    _getTargetConfig(kind) {
        return kind === 'popup' ? this._config.popovers : this._config.bar;
    }

    _isKairosDockWindow(metaWindow) {
        if (!metaWindow || metaWindow.get_window_type() !== Meta.WindowType.DOCK)
            return false;
        const wmClass = metaWindow.get_wm_class() || '';
        const appId = metaWindow.get_gtk_application_id() || '';
        return KAIROS_CLASSES.has(wmClass) || appId === KAIROS_APP_ID;
    }

    _isTransientForKairos(metaWindow) {
        let parent = metaWindow.get_transient_for?.();
        let depth = 0;
        while (parent && depth < 6) {
            if (this._kairosDockWindows.has(parent))
                return true;
            const wmClass = parent.get_wm_class() || '';
            const appId = parent.get_gtk_application_id() || '';
            if (KAIROS_CLASSES.has(wmClass) || appId === KAIROS_APP_ID)
                return true;
            parent = parent.get_transient_for?.();
            depth += 1;
        }
        return false;
    }

    _isKairosPopupWindow(metaWindow) {
        if (!metaWindow || !POPUP_WINDOW_TYPES.has(metaWindow.get_window_type()))
            return false;
        const wmClass = metaWindow.get_wm_class() || '';
        const appId = metaWindow.get_gtk_application_id() || '';
        const pid = metaWindow.get_pid?.() || 0;
        return (
            KAIROS_CLASSES.has(wmClass)
            || appId === KAIROS_APP_ID
            || (pid > 0 && this._kairosPids.has(pid))
            || this._isTransientForKairos(metaWindow)
        );
    }

    _classifyWindow(metaWindow) {
        if (this._isKairosDockWindow(metaWindow)) {
            this._kairosDockWindows.add(metaWindow);
            const pid = metaWindow.get_pid?.() || 0;
            if (pid > 0)
                this._kairosPids.add(pid);
            return 'dock';
        }
        if (this._isKairosPopupWindow(metaWindow))
            return 'popup';
        return null;
    }

    _scanWindows() {
        for (const actor of global.get_window_actors()) {
            const metaWindow = actor.meta_window;
            if (metaWindow)
                this._trackWindow(metaWindow);
        }
    }

    _trackWindow(metaWindow) {
        if (this._trackedWindows.has(metaWindow)) {
            this._reconcileWindow(metaWindow);
            return;
        }
        const entry = {
            kind: null,
            pipeline: null,
            blurActor: null,
            bgManager: null,
            windowActor: null,
        };
        this._trackedWindows.set(metaWindow, entry);

        this._connections.connect(
            metaWindow,
            ['notify::wm-class', 'notify::window-type', 'notify::gtk-application-id', 'notify::transient-for'],
            () => this._reconcileWindow(metaWindow)
        );
        this._connections.connect(
            metaWindow,
            'unmanaging',
            () => this._untrackWindow(metaWindow)
        );

        this._reconcileWindow(metaWindow);
    }

    _untrackWindow(metaWindow) {
        const entry = this._trackedWindows.get(metaWindow);
        if (!entry)
            return;
        this._removeBlur(metaWindow, entry);
        this._connections?.disconnect_all_for(metaWindow);
        this._trackedWindows.delete(metaWindow);
        this._kairosDockWindows.delete(metaWindow);
    }

    _switchPipelinesForKind(kind) {
        const style = this._getTargetConfig(kind).style;
        const pipelineId = this._pipelinesManager.getPipelineIdForTarget(kind, style);
        for (const entry of this._trackedWindows.values()) {
            if (entry.kind === kind && entry.pipeline)
                entry.pipeline.change_pipeline_to(pipelineId);
        }
    }

    _reconcileAll() {
        this._scanWindows();
        for (const metaWindow of this._trackedWindows.keys())
            this._reconcileWindow(metaWindow);
    }

    _reconcileAllVisibility() {
        for (const metaWindow of this._trackedWindows.keys())
            this._reconcileVisibility(metaWindow);
    }

    _reconcileWindow(metaWindow) {
        const entry = this._trackedWindows.get(metaWindow);
        if (!entry)
            return;
        const kind = this._classifyWindow(metaWindow);
        entry.kind = kind;

        if (kind !== null && this._isTargetEnabled(kind)) {
            if (!entry.blurActor)
                this._attachBlur(metaWindow, entry, kind);
            else
                this._updateGeometry(metaWindow);
            this._reconcileVisibility(metaWindow);
        } else if (entry.blurActor) {
            this._removeBlur(metaWindow, entry);
        }
    }

    _attachBlur(metaWindow, entry, kind) {
        const windowActor = metaWindow.get_compositor_private();
        if (!windowActor)
            return;

        const targetCfg = this._getTargetConfig(kind);
        const pipelineId = this._pipelinesManager.getPipelineIdForTarget(kind, targetCfg.style);
        const pipeline = new DynamicPipeline(
            this._effectsManager,
            this._pipelinesManager,
            pipelineId,
            { corner_radius: 0 }
        );
        const [blurActor, bgManager] = pipeline.create_background_with_effect(
            windowActor, BLUR_ACTOR_NAME
        );
        pipeline.set_tint(
            kind === 'dock' ? targetCfg.tintColor : '#000000',
            kind === 'dock' ? targetCfg.tintOpacity / 100 : 0
        );

        if (kind === 'popup')
            attach_popup_mask(pipeline, metaWindow);

        entry.pipeline = pipeline;
        entry.blurActor = blurActor;
        entry.bgManager = bgManager;
        entry.windowActor = windowActor;

        const repaint = () => {
            if (entry.blurActor?.mapped)
                entry.pipeline?.repaint_effect();
        };

        this._connections.connect(metaWindow, 'size-changed', () => this._updateGeometry(metaWindow));
        this._connections.connect(metaWindow, 'position-changed', repaint);
        this._connections.connect(
            metaWindow,
            ['notify::visible', 'workspace-changed'],
            () => this._reconcileVisibility(metaWindow)
        );
        this._connections.connect(
            windowActor,
            ['notify::x', 'notify::y', 'notify::translation-x', 'notify::translation-y', 'notify::scale-x', 'notify::scale-y'],
            repaint
        );
        this._connections.connect(windowActor, 'notify::visible', () => this._reconcileVisibility(metaWindow));
        this._connections.connect(windowActor, 'child-added', () => {
            if (entry.blurActor && entry.blurActor.get_parent() === windowActor)
                windowActor.set_child_below_sibling(entry.blurActor, null);
        });

        this._updateGeometry(metaWindow);
        this._reconcileVisibility(metaWindow);
    }

    _updateGeometry(metaWindow) {
        const entry = this._trackedWindows.get(metaWindow);
        if (!entry?.blurActor)
            return;
        const scale = compute_scale(metaWindow, this._mutterSettings);
        place_dynamic_blur(entry.blurActor, metaWindow, scale);
    }

    _reconcileVisibility(metaWindow) {
        const entry = this._trackedWindows.get(metaWindow);
        if (!entry?.blurActor)
            return;
        const monitor = metaWindow.get_monitor?.() ?? -1;
        const inFullscreen = monitor >= 0
            ? Boolean(global.display.get_monitor_in_fullscreen?.(monitor))
            : false;
        const visible = Boolean(
            this._isTargetEnabled(entry.kind)
            && !Main.overview.visible
            && !inFullscreen
            && (metaWindow.showing_on_its_workspace?.() ?? true)
        );
        if (visible)
            entry.blurActor.show();
        else
            entry.blurActor.hide();
    }

    _removeBlur(metaWindow, entry) {
        if (entry.windowActor)
            this._connections?.disconnect_all_for(entry.windowActor);
        entry.pipeline?.destroy();
        entry.bgManager?.destroy();
        entry.blurActor?.destroy();
        entry.pipeline = null;
        entry.bgManager = null;
        entry.blurActor = null;
        entry.windowActor = null;
    }
}
