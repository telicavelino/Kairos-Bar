"""Tests for the optional Blur my Shell window integration."""

import unittest

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from kairos_bar.core.blur_my_shell import BlurMyShellIntegration
from kairos_bar.core.theme import build_theme_css
from kairos_bar.core.settings import DEFAULTS, Settings


class BlurMyShellRuleTests(unittest.TestCase):
    def test_whitelist_matches_wayland_app_id(self):
        self.assertTrue(
            BlurMyShellIntegration.window_is_included(
                False, ["app.kairos.bar.synapse"], []
            )
        )

    def test_other_edition_window_identity_does_not_match(self):
        self.assertFalse(
            BlurMyShellIntegration.window_is_included(False, ["app.kairos.bar"], [])
        )

    def test_whitelist_matches_x11_startup_wm_class_case_insensitively(self):
        self.assertTrue(
            BlurMyShellIntegration.window_is_included(
                False, ["kairosbarsynapse"], []
            )
        )

    def test_wildcard_whitelist_matches(self):
        self.assertTrue(
            BlurMyShellIntegration.window_is_included(
                False, ["app.kairos.*"], []
            )
        )

    def test_enable_all_excludes_only_matching_blacklist(self):
        self.assertTrue(
            BlurMyShellIntegration.window_is_included(
                True, [], ["Plank", "Conky"]
            )
        )
        self.assertFalse(
            BlurMyShellIntegration.window_is_included(
                True, [], ["Kairos*"]
            )
        )

    def test_disabled_whitelist_does_not_match(self):
        self.assertFalse(
            BlurMyShellIntegration.window_is_included(False, [], [])
        )

    def test_background_blur_preference_has_safe_default_and_type(self):
        self.assertIs(DEFAULTS["blur_my_shell_enabled"], True)
        self.assertEqual(DEFAULTS["blur_style"], "blur")
        self.assertEqual(DEFAULTS["blur_radius"], 30)
        self.assertEqual(DEFAULTS["blur_brightness"], 85)
        self.assertEqual(DEFAULTS["blur_my_shell_opacity"], 86)
        self.assertTrue(Settings._valid_value("blur_my_shell_enabled", False))
        self.assertFalse(Settings._valid_value("blur_my_shell_enabled", 1))
        self.assertTrue(Settings._valid_value("blur_style", "blur"))
        self.assertTrue(Settings._valid_value("blur_style", "liquid_glass"))
        self.assertFalse(Settings._valid_value("blur_style", "invalid"))
        self.assertTrue(Settings._valid_value("blur_radius", 4))
        self.assertTrue(Settings._valid_value("blur_radius", 80))
        self.assertFalse(Settings._valid_value("blur_radius", 2))
        self.assertTrue(Settings._valid_value("blur_brightness", 20))
        self.assertTrue(Settings._valid_value("blur_brightness", 100))
        self.assertFalse(Settings._valid_value("blur_brightness", 10))
        self.assertTrue(Settings._valid_value("blur_my_shell_opacity", 10))
        self.assertTrue(Settings._valid_value("blur_my_shell_opacity", 100))
        self.assertFalse(Settings._valid_value("blur_my_shell_opacity", 86.5))

    def test_window_root_is_transparent_and_panel_paints_once(self):
        css = build_theme_css(
            "dark",
            panel_background="rgba(0, 0, 0, 0.86)",
            panel_text="#F2F4EF",
            panel_muted="#A3A79F",
        )
        import re
        root = re.search(
            r"window\.kairos-main-window,\s*window\.kairos-main-window\.background\s*\{([^}]*)\}",
            css,
        )
        panel = re.search(r"(?ms)^\.kairos-panel\s*\{([^}]*)\}", css)
        self.assertIsNotNone(root)
        self.assertIsNotNone(panel)
        self.assertIn("background-color: transparent", root.group(1))
        self.assertIn("background-color: rgba(0, 0, 0, 0.86)", panel.group(1))
        self.assertNotIn("rgba(", root.group(1))
        provider = Gtk.CssProvider()
        errors = []
        provider.connect(
            "parsing-error",
            lambda _provider, _section, error: errors.append(str(error)),
        )
        provider.load_from_string(css)
        self.assertEqual(errors, [])

    def test_blurred_dock_surface_keeps_popovers_opaque(self):
        css = build_theme_css(
            "dark",
            panel_background="rgba(0,0,0,0.86)",
            panel_text="#F2F4EF",
            panel_muted="#A3A79F",
        )
        self.assertIn("background-color: rgba(0,0,0,0.86)", css)
        self.assertIn("background-color: #1C1E1C", css)
        provider = Gtk.CssProvider()
        errors = []
        provider.connect(
            "parsing-error",
            lambda _provider, _section, error: errors.append(str(error)),
        )
        provider.load_from_string(css)
        self.assertEqual(errors, [])

    def test_translucent_popover_background_applies_to_all_popovers(self):
        css = build_theme_css(
            "dark",
            panel_background="rgba(0,0,0,0.6)",
            panel_text="#F2F4EF",
            panel_muted="#A3A79F",
            popover_background="rgba(28,30,28,0.6)",
        )
        self.assertIn("popover.kairos-preferences-popover > contents", css)
        self.assertIn("popover.module-popover > contents", css)
        self.assertIn("background-color: rgba(28,30,28,0.6)", css)
        provider = Gtk.CssProvider()
        errors = []
        provider.connect(
            "parsing-error",
            lambda _provider, _section, error: errors.append(str(error)),
        )
        provider.load_from_string(css)
        self.assertEqual(errors, [])

    def test_extension_schema_and_prefs_support_independent_bar_and_popovers(self):
        import json
        from pathlib import Path
        from gi.repository import Gio

        ext_dir = (
            Path(__file__).resolve().parent.parent
            / "gnome-shell-extension"
            / "kairos-blur-synapse@kairos-bar"
        )
        metadata = json.loads((ext_dir / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(
            metadata.get("settings-schema"),
            "org.gnome.shell.extensions.kairos-blur-synapse",
        )
        self.assertTrue((ext_dir / "prefs.js").is_file())
        prefs_source = (ext_dir / "prefs.js").read_text(encoding="utf-8")
        dynamic_source = (ext_dir / "render" / "dynamic_surface.js").read_text(encoding="utf-8")
        extension_source = (ext_dir / "extension.js").read_text(encoding="utf-8")
        self.assertIn("bar-tint-opacity", prefs_source)
        self.assertIn("bar-tint-color", prefs_source)
        self.assertIn("set_tint(color, opacity)", dynamic_source)
        self.assertIn("this.tintActor", dynamic_source)
        self.assertIn("Clutter.BindConstraint", dynamic_source)
        self.assertIn("rgba(", dynamic_source)
        self.assertIn("queue_redraw()", dynamic_source)
        self.assertIn("_pipelineConfigChanged", extension_source)
        self.assertIn("blurActor?.queue_redraw()", extension_source)
        schema_dir = ext_dir / "schemas"
        self.assertTrue((schema_dir / "gschemas.compiled").is_file())

        source = Gio.SettingsSchemaSource.new_from_directory(
            str(schema_dir), Gio.SettingsSchemaSource.get_default(), False
        )
        schema = source.lookup("org.gnome.shell.extensions.kairos-blur-synapse", True)
        self.assertIsNotNone(schema)
        keys = set(schema.list_keys())
        expected = {
            "global-enabled",
            "bar-enabled",
            "bar-style",
            "bar-sigma",
            "bar-brightness",
            "bar-refraction",
            "bar-noise",
            "bar-tint-opacity",
            "bar-tint-color",
            "popovers-enabled",
            "popovers-style",
            "popovers-sigma",
            "popovers-brightness",
            "popovers-refraction",
            "popovers-noise",
            "popovers-tint-opacity",
            "popovers-tint-color",
            "popovers-tint-configured",
        }
        self.assertTrue(expected.issubset(keys))

        backend = Gio.memory_settings_backend_new()
        gsettings = Gio.Settings.new_full(schema, backend, None)
        self.assertEqual(gsettings.get_int("bar-tint-opacity"), 0)
        self.assertEqual(gsettings.get_string("bar-tint-color"), "#000000")
        self.assertEqual(gsettings.get_double("bar-brightness"), 1.0)
        self.assertEqual(gsettings.get_double("popovers-brightness"), 1.0)
        self.assertFalse(gsettings.get_boolean("popovers-tint-configured"))
        gsettings.set_int("bar-tint-opacity", 64)
        gsettings.set_string("bar-tint-color", "#006747")
        gsettings.set_int("popovers-tint-opacity", 72)
        gsettings.set_string("popovers-tint-color", "#24382F")
        self.assertEqual(gsettings.get_int("bar-tint-opacity"), 64)
        self.assertEqual(gsettings.get_string("bar-tint-color"), "#006747")
        self.assertEqual(gsettings.get_int("popovers-tint-opacity"), 72)
        self.assertEqual(gsettings.get_string("popovers-tint-color"), "#24382F")
        gsettings.set_string("bar-style", "liquid_glass")
        gsettings.set_int("bar-sigma", 42)
        gsettings.set_string("popovers-style", "blur")
        gsettings.set_int("popovers-sigma", 16)
        self.assertEqual(gsettings.get_string("bar-style"), "liquid_glass")
        self.assertEqual(gsettings.get_int("bar-sigma"), 42)
        self.assertEqual(gsettings.get_string("popovers-style"), "blur")
        self.assertEqual(gsettings.get_int("popovers-sigma"), 16)

        gsettings.set_boolean("bar-enabled", False)
        self.assertFalse(gsettings.get_boolean("bar-enabled"))
        self.assertTrue(gsettings.get_boolean("popovers-enabled"))

    def test_window_preferences_omit_blur_sliders_and_auto_zero_bar_alpha(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from gi.repository import Gdk
        from kairos_bar.interface.bar.window import KairosBarWindow

        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")

        with tempfile.TemporaryDirectory() as tmpdir:
            settings = Settings(Path(tmpdir) / "settings.json")
            settings.set("background_color", "rgba(25, 35, 45, 0.85)")
            settings.set("background_color_customized", True)
            settings.set("window_background_opacity", 70)
            settings.set("blur_my_shell_enabled", True)

            app = Gtk.Application(application_id="test.kairos.blur.prefs")
            # Gtk.ApplicationWindow must only be created after application startup.
            app.register(None)
            # Keep the test isolated from the real desktop extension settings.
            with patch.object(BlurMyShellIntegration, "is_active", return_value=False):
                win = KairosBarWindow(app, settings)
            try:
                self.assertTrue(hasattr(win, "_blur_my_shell_switch"))
                self.assertFalse(hasattr(win, "_blur_opacity_scale"))
                self.assertFalse(hasattr(win, "_blur_radius_scale"))
                self.assertFalse(hasattr(win, "_blur_brightness_scale"))
                self.assertFalse(hasattr(win, "_blur_style_buttons"))

                captured_css = []
                captured_opacity_css = []
                orig_load = win._theme_css.load_from_data
                orig_opacity_load = win._opacity_css.load_from_data
                win._theme_css.load_from_data = lambda data: (
                    captured_css.append(data.decode("utf-8")),
                    orig_load(data),
                )
                win._opacity_css.load_from_data = lambda data: (
                    captured_opacity_css.append(data.decode("utf-8")),
                    orig_opacity_load(data),
                )

                win._blur_my_shell_active = True
                win._blur_bar_enabled_in_ext = True
                win._blur_popovers_enabled_in_ext = True
                with (
                    patch.object(win._blur_my_shell, "set_bridge_enabled", return_value=True),
                    patch.object(win._blur_my_shell, "set_target_config", return_value=True),
                ):
                    win._apply_theme("dark", persist=False)
                    normalized_css = captured_css[-1].replace(" ", "")
                    opacity_css = captured_opacity_css[-1].replace(" ", "")
                    self.assertIn("rgba(25,35,45,0)", normalized_css)
                    self.assertIn("rgba(25,35,45,0.18)", normalized_css)
                    self.assertNotIn(".kairos-panel", opacity_css)
                    self.assertIn("rgba(25,35,45,0.754)", opacity_css)
                    self.assertEqual(settings.get("window_background_opacity"), 70)

                    # Disabling bar blur in extension restores original user color & alpha.
                    win._blur_bar_enabled_in_ext = False
                    win._apply_theme("dark", persist=False)
                    self.assertIn("rgba(25,35,45,0.850)", captured_css[-1].replace(" ", ""))
                    self.assertIn(".kairos-panel{background-color:rgba(25,35,45,0.955);}", captured_opacity_css[-1].replace(" ", ""))
                    self.assertEqual(
                        settings.get("background_color"),
                        "rgba(25, 35, 45, 0.85)",
                    )

                    # Unconfigured extension defaults must not overwrite existing app preferences.
                    win._sync_popover_preferences_from_extension({
                        "popovers": {
                            "tintConfigured": False,
                            "tintOpacity": 0,
                            "tintColor": "",
                        }
                    })
                    self.assertEqual(settings.get("window_background_opacity"), 70)

                    # Extension-side popover controls update the existing app preferences.
                    win._sync_popover_preferences_from_extension({
                        "popovers": {
                            "tintConfigured": True,
                            "tintOpacity": 36,
                            "tintColor": "#123456",
                        }
                    })
                    self.assertEqual(settings.get("window_background_opacity"), 36)
                    self.assertEqual(settings.get("background_color"), "#123456")
                    self.assertTrue(settings.get("background_color_customized"))
            finally:
                win.destroy()


if __name__ == "__main__":
    unittest.main()
