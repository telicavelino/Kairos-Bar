import Adw from 'gi://Adw';
import Gio from 'gi://Gio';
import Gdk from 'gi://Gdk';
import Gtk from 'gi://Gtk';
import { ExtensionPreferences } from 'resource:///org/gnome/Shell/Extensions/js/extensions/prefs.js';

const STYLE_OPTIONS = [
    { key: 'blur', label: 'Blur' },
    { key: 'liquid_glass', label: 'Liquid Glass' },
];

function createSliderRow({ title, subtitle, settings, key, min, max, step, digits, formatValue }) {
    const row = new Adw.ActionRow({
        title,
        subtitle,
    });

    const adjustment = new Gtk.Adjustment({
        lower: min,
        upper: max,
        step_increment: step,
        page_increment: step * 5,
        value: digits === 0 ? settings.get_int(key) : settings.get_double(key),
    });

    const valueLabel = new Gtk.Label({
        label: formatValue(adjustment.get_value()),
        valign: Gtk.Align.CENTER,
        width_chars: 6,
        xalign: 1,
    });
    valueLabel.add_css_class('dim-label');
    valueLabel.add_css_class('numeric');

    const scale = new Gtk.Scale({
        orientation: Gtk.Orientation.HORIZONTAL,
        adjustment,
        draw_value: false,
        hexpand: false,
        valign: Gtk.Align.CENTER,
        width_request: 180,
    });
    scale.set_digits(digits);

    let updatingFromSettings = false;

    scale.connect('value-changed', () => {
        const val = scale.get_value();
        valueLabel.set_text(formatValue(val));
        if (updatingFromSettings)
            return;
        if (digits === 0)
            settings.set_int(key, Math.round(val));
        else
            settings.set_double(key, Number(val.toFixed(digits)));
    });

    const signalId = settings.connect(`changed::${key}`, () => {
        updatingFromSettings = true;
        const val = digits === 0 ? settings.get_int(key) : settings.get_double(key);
        if (Math.abs(scale.get_value() - val) > 0.0001)
            scale.set_value(val);
        valueLabel.set_text(formatValue(val));
        updatingFromSettings = false;
    });

    const box = new Gtk.Box({
        orientation: Gtk.Orientation.HORIZONTAL,
        spacing: 8,
        valign: Gtk.Align.CENTER,
    });
    box.append(scale);
    box.append(valueLabel);
    row.add_suffix(box);

    return { row, signalId };
}

function buildTargetPage({ settings, prefix, title, iconName, description }) {
    const page = new Adw.PreferencesPage({
        title,
        icon_name: iconName,
    });
    const signalIds = [];

    const generalGroup = new Adw.PreferencesGroup({
        title,
        description,
    });

    const enableRow = new Adw.SwitchRow({
        title: prefix === 'bar' ? 'Ativar desfoque na barra' : 'Ativar desfoque nos popovers',
        subtitle: prefix === 'bar'
            ? 'Quando ativo com o interruptor da Kairos Bar, o fundo da barra fica transparente para exibir o efeito.'
            : 'Aplica o efeito selecionado aos popovers da Kairos Bar mantendo textos e ícones nítidos.',
    });
    settings.bind(`${prefix}-enabled`, enableRow, 'active', Gio.SettingsBindFlags.DEFAULT);
    generalGroup.add(enableRow);

    const styleModel = new Gtk.StringList();
    for (const opt of STYLE_OPTIONS)
        styleModel.append(opt.label);

    const styleRow = new Adw.ComboRow({
        title: 'Estilo do efeito',
        subtitle: 'Alterna entre desfoque tradicional e Liquid Glass.',
        model: styleModel,
    });

    const syncComboFromSettings = () => {
        const current = settings.get_string(`${prefix}-style`);
        const idx = STYLE_OPTIONS.findIndex(opt => opt.key === current);
        const targetIdx = idx >= 0 ? idx : 0;
        if (styleRow.get_selected() !== targetIdx)
            styleRow.set_selected(targetIdx);
    };
    syncComboFromSettings();

    styleRow.connect('notify::selected', () => {
        const selected = styleRow.get_selected();
        const opt = STYLE_OPTIONS[selected] || STYLE_OPTIONS[0];
        if (settings.get_string(`${prefix}-style`) !== opt.key)
            settings.set_string(`${prefix}-style`, opt.key);
    });
    signalIds.push(settings.connect(`changed::${prefix}-style`, syncComboFromSettings));
    generalGroup.add(styleRow);
    page.add(generalGroup);

    const blurGroup = new Adw.PreferencesGroup({
        title: 'Desfoque e Brilho',
    });

    const sigmaSlider = createSliderRow({
        title: 'Intensidade do blur',
        subtitle: 'Raio do desfoque Dual Kawase aplicado ao fundo.',
        settings,
        key: `${prefix}-sigma`,
        min: 4,
        max: 100,
        step: 1,
        digits: 0,
        formatValue: v => `${Math.round(v)} px`,
    });
    signalIds.push(sigmaSlider.signalId);
    blurGroup.add(sigmaSlider.row);

    const brightnessSlider = createSliderRow({
        title: 'Brilho',
        subtitle: 'Luminosidade do fundo desfocado.',
        settings,
        key: `${prefix}-brightness`,
        min: 0.2,
        max: 1.0,
        step: 0.05,
        digits: 2,
        formatValue: v => `${Math.round(v * 100)}%`,
    });
    signalIds.push(brightnessSlider.signalId);
    blurGroup.add(brightnessSlider.row);
    page.add(blurGroup);

    if (prefix === 'bar') {
        const tintGroup = new Adw.PreferencesGroup({
            title: 'Cor e opacidade da barra',
            description: 'Ajusta a camada de cor sobre o desfoque. O fundo GTK permanece com alpha 0 para o efeito aparecer.',
        });
        const tintOpacitySlider = createSliderRow({
            title: 'Opacidade da cor',
            subtitle: '0% mostra apenas o blur; 100% aplica a cor escolhida por completo.',
            settings,
            key: 'bar-tint-opacity',
            min: 0,
            max: 100,
            step: 1,
            digits: 0,
            formatValue: v => `${Math.round(v)}%`,
        });
        signalIds.push(tintOpacitySlider.signalId);
        tintGroup.add(tintOpacitySlider.row);

        const colorRow = new Adw.ActionRow({
            title: 'Cor da barra',
            subtitle: 'Cor aplicada sobre o fundo desfocado.',
        });
        const colorButton = new Gtk.ColorButton({
            use_alpha: false,
            valign: Gtk.Align.CENTER,
        });
        const initialColor = new Gdk.RGBA();
        initialColor.parse(settings.get_string('bar-tint-color'));
        colorButton.set_rgba(initialColor);
        colorButton.connect('color-set', () => {
            const rgba = colorButton.get_rgba();
            const hex = '#' + [rgba.red, rgba.green, rgba.blue]
                .map(channel => Math.round(channel * 255).toString(16).padStart(2, '0'))
                .join('')
                .toUpperCase();
            settings.set_string('bar-tint-color', hex);
        });
        const colorSignal = settings.connect('changed::bar-tint-color', () => {
            const rgba = new Gdk.RGBA();
            if (rgba.parse(settings.get_string('bar-tint-color')))
                colorButton.set_rgba(rgba);
        });
        signalIds.push(colorSignal);
        colorRow.add_suffix(colorButton);
        colorRow.set_activatable_widget(colorButton);
        tintGroup.add(colorRow);
        page.add(tintGroup);
    } else {
        const syncGroup = new Adw.PreferencesGroup({
            title: 'Cor e opacidade',
            description: 'Sincronizadas com as opções Cor do fundo e Opacidade do fundo nas Preferências da Kairos Bar.',
        });
        const tintOpacitySlider = createSliderRow({
            title: 'Opacidade dos popovers',
            subtitle: '0% mantém a translucidez padrão; 100% torna o fundo opaco.',
            settings,
            key: 'popovers-tint-opacity',
            min: 0,
            max: 100,
            step: 1,
            digits: 0,
            formatValue: v => `${Math.round(v)}%`,
        });
        signalIds.push(tintOpacitySlider.signalId);
        signalIds.push(settings.connect('changed::popovers-tint-opacity', () => {
            settings.set_boolean('popovers-tint-configured', true);
        }));
        syncGroup.add(tintOpacitySlider.row);

        const colorRow = new Adw.ActionRow({
            title: 'Cor dos popovers',
            subtitle: 'Altera também a cor correspondente nas Preferências da Kairos Bar.',
        });
        const colorButton = new Gtk.ColorButton({
            use_alpha: false,
            valign: Gtk.Align.CENTER,
        });
        const initialColor = new Gdk.RGBA();
        if (!initialColor.parse(settings.get_string('popovers-tint-color')))
            initialColor.parse('#1C1E1C');
        colorButton.set_rgba(initialColor);
        colorButton.connect('color-set', () => {
            const rgba = colorButton.get_rgba();
            const hex = '#' + [rgba.red, rgba.green, rgba.blue]
                .map(channel => Math.round(channel * 255).toString(16).padStart(2, '0'))
                .join('')
                .toUpperCase();
            settings.set_string('popovers-tint-color', hex);
            settings.set_boolean('popovers-tint-configured', true);
        });
        const colorSignal = settings.connect('changed::popovers-tint-color', () => {
            const rgba = new Gdk.RGBA();
            if (rgba.parse(settings.get_string('popovers-tint-color')))
                colorButton.set_rgba(rgba);
        });
        signalIds.push(colorSignal);
        colorRow.add_suffix(colorButton);
        colorRow.set_activatable_widget(colorButton);
        syncGroup.add(colorRow);
        page.add(syncGroup);
    }

    const glassGroup = new Adw.PreferencesGroup({
        title: 'Liquid Glass',
        description: 'Parâmetros adicionais da pipeline Liquid Glass.',
    });

    const refractionSlider = createSliderRow({
        title: 'Força de refração',
        subtitle: 'Intensidade da refração óptica nas bordas.',
        settings,
        key: `${prefix}-refraction`,
        min: 0.0,
        max: 1.5,
        step: 0.05,
        digits: 2,
        formatValue: v => `${v.toFixed(2)}`,
    });
    signalIds.push(refractionSlider.signalId);
    glassGroup.add(refractionSlider.row);

    const noiseSlider = createSliderRow({
        title: 'Granulação do vidro',
        subtitle: 'Textura sutil sobre a superfície Liquid Glass.',
        settings,
        key: `${prefix}-noise`,
        min: 0.0,
        max: 0.30,
        step: 0.01,
        digits: 2,
        formatValue: v => `${Math.round(v * 100)}%`,
    });
    signalIds.push(noiseSlider.signalId);
    glassGroup.add(noiseSlider.row);
    page.add(glassGroup);

    const syncSensitivity = () => {
        const enabled = settings.get_boolean(`${prefix}-enabled`);
        const isGlass = settings.get_string(`${prefix}-style`) === 'liquid_glass';
        styleRow.set_sensitive(enabled);
        blurGroup.set_sensitive(enabled);
        glassGroup.set_sensitive(enabled && isGlass);
    };
    syncSensitivity();
    signalIds.push(settings.connect(`changed::${prefix}-enabled`, syncSensitivity));
    signalIds.push(settings.connect(`changed::${prefix}-style`, syncSensitivity));

    return {
        page,
        cleanup: () => {
            for (const id of signalIds)
                settings.disconnect(id);
        },
    };
}

export default class KairosBlurPreferences extends ExtensionPreferences {
    fillPreferencesWindow(window) {
        const settings = this.getSettings();
        const barTab = buildTargetPage({
            settings,
            prefix: 'bar',
            title: 'Barra principal',
            iconName: 'preferences-desktop-display-symbolic',
            description: 'Configurações exclusivas da barra principal da Kairos Bar.',
        });
        const popoversTab = buildTargetPage({
            settings,
            prefix: 'popovers',
            title: 'Popovers',
            iconName: 'view-paged-symbolic',
            description: 'Configurações exclusivas dos popovers (Calendário, Áudio, Notas, Preferências, etc.).',
        });

        window.add(barTab.page);
        window.add(popoversTab.page);
        window.set_default_size(620, 620);

        window.connect('close-request', () => {
            barTab.cleanup();
            popoversTab.cleanup();
            return false;
        });
    }
}
