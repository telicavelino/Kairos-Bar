// Standalone pipeline manager for Kairos Blur (adapted from Blur my Shell, GPLv3).
const Signals = imports.signals;

export const PIPELINE_BAR_BLUR_ID = 'kairos_bar_blur';
export const PIPELINE_BAR_LIQUID_GLASS_ID = 'kairos_bar_liquid_glass';
export const PIPELINE_POPOVERS_BLUR_ID = 'kairos_popovers_blur';
export const PIPELINE_POPOVERS_LIQUID_GLASS_ID = 'kairos_popovers_liquid_glass';

function normalizeTargetConfig(raw, defaults) {
    const src = raw && typeof raw === 'object' ? raw : {};
    return {
        enabled: src.enabled !== undefined ? Boolean(src.enabled) : defaults.enabled,
        style: src.style === 'liquid_glass' ? 'liquid_glass' : 'blur',
        sigma: Math.max(4, Math.min(100, Math.round(Number(src.sigma ?? defaults.sigma)))),
        brightness: Math.max(0.2, Math.min(1.0, Number(src.brightness ?? defaults.brightness))),
        refraction: Math.max(0.0, Math.min(1.5, Number(src.refraction ?? defaults.refraction))),
        noise: Math.max(0.0, Math.min(0.30, Number(src.noise ?? defaults.noise))),
    };
}

function buildTargetEffects(prefix, targetCfg) {
    const radius = targetCfg.sigma;
    const brightness = targetCfg.brightness;
    const glassBlurRadius = Math.max(4, Math.min(48, Math.round(radius * 0.55)));
    const blurId = prefix === 'bar' ? PIPELINE_BAR_BLUR_ID : PIPELINE_POPOVERS_BLUR_ID;
    const glassId = prefix === 'bar' ? PIPELINE_BAR_LIQUID_GLASS_ID : PIPELINE_POPOVERS_LIQUID_GLASS_ID;

    const glassEffects = [
        {
            type: 'luminosity',
            id: `kairos_${prefix}_glass_luminosity`,
            params: {
                saturation_multiplicator: 1.12,
            },
        },
        {
            type: 'dual_kawase_blur',
            id: `kairos_${prefix}_glass_blur`,
            params: {
                unscaled_radius: glassBlurRadius,
                brightness,
            },
        },
        {
            type: 'refraction',
            id: `kairos_${prefix}_glass_refraction`,
            params: {
                blur_radius: 2,
                strength: targetCfg.refraction,
                edge_size: 28,
                falloff: 1.4,
                refraction_style: 0.27,
                specular_strength: 0.22,
                edge_shadow: 0.55,
                edge_glow: 0.45,
                tint: 0.0,
                backdrop_zoom: 1.03,
                shadow: 0.2,
                rgb_fringing: 0.13,
            },
        },
    ];

    if (targetCfg.noise > 0.001) {
        glassEffects.push({
            type: 'noise',
            id: `kairos_${prefix}_glass_noise`,
            params: {
                noise: targetCfg.noise,
            },
        });
    }

    return {
        [blurId]: {
            name: `Kairos ${prefix} Blur`,
            effects: [
                {
                    type: 'dual_kawase_blur',
                    id: `kairos_${prefix}_effect_blur`,
                    params: {
                        unscaled_radius: radius,
                        brightness,
                    },
                },
            ],
        },
        [glassId]: {
            name: `Kairos ${prefix} Liquid Glass`,
            effects: glassEffects,
        },
    };
}

export class PipelinesManager {
    constructor(initialConfig = null) {
        this._config = {
            bar: normalizeTargetConfig(initialConfig?.bar, {
                enabled: true,
                style: 'blur',
                sigma: 30,
                brightness: 1.0,
                refraction: 0.90,
                noise: 0.06,
            }),
            popovers: normalizeTargetConfig(initialConfig?.popovers, {
                enabled: true,
                style: 'blur',
                sigma: 24,
                brightness: 1.0,
                refraction: 0.90,
                noise: 0.06,
            }),
        };
        this.pipelines = this._buildPipelines(this._config);
    }

    _buildPipelines(config) {
        return {
            ...buildTargetEffects('bar', config.bar),
            ...buildTargetEffects('popovers', config.popovers),
        };
    }

    getPipelineIdForTarget(kind, style) {
        if (kind === 'popup') {
            return style === 'liquid_glass'
                ? PIPELINE_POPOVERS_LIQUID_GLASS_ID
                : PIPELINE_POPOVERS_BLUR_ID;
        }
        return style === 'liquid_glass'
            ? PIPELINE_BAR_LIQUID_GLASS_ID
            : PIPELINE_BAR_BLUR_ID;
    }

    updateConfig(config) {
        if (config?.bar)
            this._config.bar = normalizeTargetConfig(config.bar, this._config.bar);
        if (config?.popovers)
            this._config.popovers = normalizeTargetConfig(config.popovers, this._config.popovers);
        this.pipelines = this._buildPipelines(this._config);
        for (const [id, pipeline] of Object.entries(this.pipelines))
            this.emit(`${id}::pipeline-updated`, pipeline);
    }

    destroy() {
        this.disconnectAll?.();
    }
}

Signals.addSignalMethods(PipelinesManager.prototype);
