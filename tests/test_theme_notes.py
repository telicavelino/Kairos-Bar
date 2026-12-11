"""Persistence and theme regression tests for H8."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk

from kairos_bar.core.notes import NotesStore
from kairos_bar.core.theme import (
    DEFAULT_THEME,
    THEME_WHITE,
    ThemeManager,
    build_theme_css,
)
from kairos_bar.interface.popover_state import track_popover_anchor_state


class ThemeManagerTests(unittest.TestCase):
    def test_dark_default_and_theme_persistence(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "theme.json"
            manager = ThemeManager(path)
            self.assertEqual(manager.theme, DEFAULT_THEME)
            manager.set_theme(THEME_WHITE)
            self.assertEqual(ThemeManager(path).theme, THEME_WHITE)

    def test_corrupt_theme_is_backed_up_before_replacement(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "theme.json"
            original = '{"theme": "unknown"}\n'
            path.write_text(original, encoding="utf-8")
            manager = ThemeManager(path)

            backups = list(Path(folder).glob("theme.json.corrupt.*"))
            self.assertEqual(manager.theme, DEFAULT_THEME)
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), original)
            manager.set_theme(THEME_WHITE)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["theme"], THEME_WHITE)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), original)

    def test_generated_css_themes_panel_popovers_and_button_states(self):
        dark = build_theme_css("dark")
        white = build_theme_css(THEME_WHITE)
        self.assertIn("popover.module-popover > contents", dark)
        self.assertIn("popover.music-player-popover > contents", dark)
        self.assertIn("popover.kai-dialog > contents", dark)
        self.assertIn(".kairos-panel", dark)
        self.assertIn("window.kairos-main-window.background", dark)
        self.assertRegex(dark, r"window\.kairos-main-window\.background\s*\{[^}]*border-radius: 0;[^}]*box-shadow: none;")
        self.assertIn("border-radius: 0", dark)
        self.assertIn("background-color: #1C1E1C", dark)
        self.assertIn("background-color: #F5F6F4", white)
        self.assertIn("background-color: #000000", dark)  # Dark panel and Bible
        self.assertIn("background-color: #FFFFFF", white)  # White Bible
        self.assertIn("color: #F2F4EF", dark)  # Popover text is theme-owned
        self.assertIn("color: #161916", white)
        self.assertIn("background-color: #1ED760", dark)
        self.assertIn("background-color: #169C46", white)
        self.assertIn(".tools-tab-indicator", dark)
        self.assertIn("button.tools-tab-btn:checked", dark)
        self.assertIn("button.format-option-button:checked:hover", dark)
        self.assertIn("popover.kai-popover button.convert-action-button:not(:disabled):hover", dark)
        self.assertIn("popover.kai-popover button.convert-action-button:not(:disabled):hover label", dark)
        self.assertIn("background-color: #1ED760", dark)
        self.assertIn("color: #000000", dark)
        self.assertIn("popover.kai-popover button:not(.popover-close-button):not(.convert-action-button):not(:disabled):hover", dark)
        self.assertIn("popover.kai-popover button.format-option-button", dark)
        self.assertIn("button.tools-tab-btn:checked label", dark)
        self.assertIn("background-color: #FFFFFF", dark)
        self.assertIn("color: #000000", dark)
        self.assertIn("button.settings-close-button:hover image", dark)
        self.assertIn("button.reset-background-color-button:hover image", dark)
        self.assertIn("button.popover-close-button:hover image", dark)
        self.assertIn("popover.kai-popover button.flat.popover-close-button:hover", dark)
        self.assertIn("popover.kai-popover button.flat.popover-close-button:hover image", dark)
        self.assertIn("opacity 90ms ease-out", dark)
        self.assertIn("opacity: 0.76", dark)
        self.assertIn("background-color: transparent", dark)
        self.assertNotRegex(dark.lower(), r"background-color:\s*rgba\(")
        self.assertNotRegex(white.lower(), r"background-color:\s*rgba\(")

        for css in (dark, white):
            taskbar_rule = re.search(
                r"(?ms)^\.kairos-panel button\.taskbar-control:not\(:disabled\):hover image\.toolbar-icon\s*\{([^{}]*)\}",
                css,
            )
            self.assertIsNotNone(taskbar_rule)
            self.assertIn("color:", taskbar_rule.group(1))
            self.assertNotIn("background", taskbar_rule.group(1))

            popover_rule = re.search(
                r"(?ms)^(popover\.kairos-preferences-popover button[^{}]+)\{([^{}]*)\}",
                css,
            )
            self.assertIsNotNone(popover_rule)
            popover_selectors, popover_declarations = popover_rule.groups()
            self.assertIn("popover.music-player-popover button", popover_selectors)
            self.assertIn("popover.module-popover button", popover_selectors)
            self.assertIn("popover.kai-dialog button", popover_selectors)
            self.assertIn("background-color:", popover_declarations)
            self.assertIn("border: none", popover_declarations)
            Gtk.CssProvider().load_from_string(css)

    def test_custom_panel_color_does_not_recolor_dark_popover_text(self):
        css = build_theme_css(
            "dark",
            panel_background="#FFFFFF",
            panel_text="#202520",
            panel_muted="#646A65",
        )
        self.assertIn("background-color: #FFFFFF", css)
        self.assertIn("color: #202520", css)
        self.assertIn("popover.module-popover button", css)
        self.assertIn("color: #F2F4EF", css)
        Gtk.CssProvider().load_from_string(css)

    def test_base_css_has_no_button_hover_or_undefined_palette_names(self):
        css_path = Path(__file__).parents[1] / "kairos_bar/interface/styles/bar.css"
        source = css_path.read_text(encoding="utf-8")
        self.assertNotRegex(source, r"(?ms)(?:popover[^{}]*|[^{}]*button)[^{}]*button[^{}]*:hover")
        self.assertNotIn("@kairos_", source)

        provider = Gtk.CssProvider()
        errors = []
        provider.connect("parsing-error", lambda _provider, _section, error: errors.append(str(error)))
        provider.load_from_path(str(css_path))
        self.assertEqual(errors, [])

    def test_taskbar_active_and_checked_states_remain_transparent(self):
        for mode in ("dark", THEME_WHITE):
            with self.subTest(mode=mode):
                css = build_theme_css(mode)
                for state in ("active", "checked"):
                    match = next(
                        (
                            rule
                            for rule in re.finditer(r"(?ms)([^{}]+)\{([^{}]*)\}", css)
                            if f".kairos-panel button.taskbar-control:{state}" in rule.group(1)
                        ),
                        None,
                    )
                    self.assertIsNotNone(match, f"missing taskbar :{state} rule")
                    declarations = match.group(2)
                    self.assertIn("background-color: transparent", declarations)
                    self.assertIn("background-image: none", declarations)
                    self.assertIn("border: none", declarations)
                    self.assertIn("box-shadow: none", declarations)

    def test_taskbar_hover_colors_only_the_icon_green(self):
        for mode, accent in (("dark", "#1ED760"), (THEME_WHITE, "#169C46")):
            with self.subTest(mode=mode):
                css = build_theme_css(mode)
                match = re.search(
                    r"(?ms)^\.kairos-panel button\.taskbar-control:not\(:disabled\):hover image\.toolbar-icon\s*\{([^{}]*)\}",
                    css,
                )
                self.assertIsNotNone(match)
                declarations = match.group(1)
                self.assertIn(f"color: {accent}", declarations)
                self.assertNotRegex(declarations, r"\b(background|border|box-shadow)\b")
                self.assertIn(
                    ".kairos-panel button.taskbar-control.popover-open image.toolbar-icon",
                    css,
                )
                self.assertNotRegex(css, r"(?m)^\.kairos-panel button:hover")

    def test_popover_anchor_state_tracks_visibility_not_pointer_hover(self):
        class Anchor:
            def __init__(self):
                self.classes = set()

            def add_css_class(self, css_class):
                self.classes.add(css_class)

            def remove_css_class(self, css_class):
                self.classes.discard(css_class)

        class Popover:
            def __init__(self):
                self.visible = False
                self.handlers = {}

            def connect(self, signal, callback):
                self.handlers.setdefault(signal, []).append(callback)

            def get_visible(self):
                return self.visible

            def set_visible(self, visible):
                self.visible = visible
                for callback in self.handlers.get("notify::visible", []):
                    callback(self, None)

            def close(self):
                self.set_visible(False)
                for callback in self.handlers.get("closed", []):
                    callback(self)

        anchor = Anchor()
        popover = Popover()
        track_popover_anchor_state(anchor, popover)
        self.assertNotIn("popover-open", anchor.classes)

        popover.set_visible(True)
        self.assertIn("popover-open", anchor.classes)
        popover.close()
        self.assertNotIn("popover-open", anchor.classes)

    def test_clipboard_hover_uses_green_background_and_contrasting_text(self):
        for mode, expected_text in (("dark", "#000000"), (THEME_WHITE, "#FFFFFF")):
            with self.subTest(mode=mode):
                css = build_theme_css(mode)
                row = re.search(
                    r"(?ms)^popover\.module-popover \.clipboard-entry-row:hover,\s*"
                    r"popover\.module-popover \.clipboard-entry-row\.clipboard-entry-hover,\s*"
                    r"popover\.module-popover \.clipboard-entry-hover-target:hover,\s*"
                    r"popover\.module-popover \.clipboard-entry-hover-target\.clipboard-entry-hover\s*\{([^{}]*)\}",
                    css,
                )
                labels = re.search(
                    r"(?ms)^popover\.module-popover \.clipboard-entry-row:hover \.clipboard-entry-text,.*?\{([^{}]*)\}",
                    css,
                )
                self.assertIsNotNone(row)
                self.assertIsNotNone(labels)
                self.assertIn(f"color: {expected_text}", row.group(1))
                self.assertIn(f"color: {expected_text}", labels.group(1))
                self.assertIn("background-color: #1ED760" if mode == "dark" else "background-color: #169C46", row.group(1))

    def test_bible_and_kai_brand_do_not_pin_dark_theme_colors(self):
        project = Path(__file__).parents[1]
        bible_source = (project / "kairos_bar/interface/bible_popover.py").read_text(
            encoding="utf-8"
        )
        kai_source = (project / "kairos_bar/interface/bar/kai_popover.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("foreground='#1ED760'", bible_source)
        self.assertNotIn('foreground="#1DB954"', kai_source)
        self.assertIn("popover.kai-popover .kai-dialog-brand", build_theme_css("dark"))
        self.assertIn("popover.module-popover .timer-progress-ring", build_theme_css("white"))

    def test_music_popover_imports_after_removing_legacy_hover_controller(self):
        import kairos_bar.interface.media_popover as media_popover

        self.assertTrue(callable(media_popover.create_media_popover))

    def test_notes_toolbar_icon_is_the_bundled_lucide_notebook_pen(self):
        project = Path(__file__).parents[1]
        icon = project / "kairos_bar/assets/icons/hicolor/scalable/actions/notebook-pen-symbolic.svg"
        root = ET.parse(icon).getroot()
        paths = [node.attrib["d"] for node in root if node.tag.endswith("path")]
        self.assertEqual(
            paths,
            [
                "M13.4 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-7.4",
                "M2 6h4",
                "M2 10h4",
                "M2 14h4",
                "M2 18h4",
                "M21.378 5.626a1 1 0 1 0-3.004-3.004l-5.01 5.012a2 2 0 0 0-.506.854l-.837 2.87a.5.5 0 0 0 .62.62l2.87-.837a2 2 0 0 0 .854-.506z",
            ],
        )
        self.assertFalse(
            (project / "kairos_bar/assets/icons/hicolor/scalable/actions/sticky-note-symbolic.svg").exists()
        )
        window_source = (project / "kairos_bar/interface/bar/window.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('"notes": ("notebook-pen-symbolic", "Notas")', window_source)


class NotesStoreTests(unittest.TestCase):
    def test_create_edit_delete_and_reload(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "notes.json"
            store = NotesStore(path)
            note = store.create_note("Ideia", "rascunho")
            self.assertTrue(store.last_save_succeeded)
            store.update_note(note.id, title="Ideia final", content="texto guardado")
            self.assertTrue(store.last_save_succeeded)

            reloaded = NotesStore(path)
            loaded_note = reloaded.get_note(note.id)
            self.assertIsNotNone(loaded_note)
            self.assertEqual(loaded_note.title, "Ideia final")
            self.assertEqual(loaded_note.content, "texto guardado")
            self.assertTrue(reloaded.delete_note(note.id))
            self.assertEqual(NotesStore(path).list_notes(), [])

    def test_partial_corruption_preserves_original_and_valid_notes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "notes.json"
            valid_note = {
                "id": "note-1",
                "title": "Keep me",
                "content": "retained",
                "created_at": "2026-01-01T00:00:00+00:00",
                "updated_at": "2026-01-01T00:00:00+00:00",
            }
            original = json.dumps(
                {"version": 1, "active_note_id": "note-1", "notes": [valid_note, None]},
                ensure_ascii=False,
            )
            path.write_text(original, encoding="utf-8")
            store = NotesStore(path)

            self.assertEqual([note.id for note in store.list_notes()], ["note-1"])
            self.assertIn("inválida", store.last_load_warning)
            backups = list(Path(folder).glob("notes.json.corrupt.*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), original)

            store.update_note("note-1", content="edited safely")
            self.assertTrue(store.last_save_succeeded)
            self.assertEqual(store.get_note("note-1").content, "edited safely")
            self.assertEqual(backups[0].read_text(encoding="utf-8"), original)

    def test_invalid_json_is_preserved_before_recovery(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "notes.json"
            original = "{not-json\n"
            path.write_text(original, encoding="utf-8")
            store = NotesStore(path)

            backups = list(Path(folder).glob("notes.json.corrupt.*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), original)
            created = store.create_note("Recovered")
            self.assertTrue(store.last_save_succeeded)
            self.assertEqual(NotesStore(path).get_note(created.id).title, "Recovered")

    def test_failed_save_is_reported_and_failed_delete_is_rolled_back(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "notes.json"
            store = NotesStore(path)
            note = store.create_note("Keep me")
            with patch("kairos_bar.core.notes.os.replace", side_effect=OSError("read-only")):
                self.assertFalse(store.delete_note(note.id))

            self.assertFalse(store.last_save_succeeded)
            self.assertIn("read-only", store.last_save_error)
            self.assertIsNotNone(store.get_note(note.id))
            self.assertEqual(NotesStore(path).get_note(note.id).title, "Keep me")

    def test_failed_create_can_be_retried_without_another_edit(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "notes.json"
            store = NotesStore(path)
            with patch("kairos_bar.core.notes.os.replace", side_effect=OSError("read-only")):
                note = store.create_note("Retry me")
            self.assertFalse(store.last_save_succeeded)
            self.assertIsNotNone(store.get_note(note.id))

            store.update_note(note.id, title=note.title, content=note.content)
            self.assertTrue(store.last_save_succeeded)
            self.assertEqual(NotesStore(path).get_note(note.id).title, "Retry me")


class NotesPopoverGtkTests(unittest.TestCase):
    def test_open_close_and_live_theme_change_preserve_editor_content(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GTK display")
        Gtk.init()

        from kairos_bar.interface.notes_popover import NotesPopoverController

        with tempfile.TemporaryDirectory() as folder:
            display = Gdk.Display.get_default()
            provider = Gtk.CssProvider()
            provider.load_from_string(build_theme_css("dark"))
            Gtk.StyleContext.add_provider_for_display(
                display,
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 3,
            )
            store = NotesStore(Path(folder) / "notes.json")
            controller = NotesPopoverController(store, "dark")
            controller._buffer.set_text("texto antes da mudança de tema")

            window = Gtk.Window()
            anchor = Gtk.Button(label="Notas")
            window.set_child(anchor)
            popover = Gtk.Popover()
            popover.add_css_class("module-popover")
            popover.add_css_class("notes-popover")
            popover.set_child(controller.root)
            popover.set_parent(anchor)

            loop = GLib.MainLoop()
            opened = []
            text_colors = []
            popover.connect("closed", lambda *_args: loop.quit())

            def close_popover():
                popover.popdown()
                return GLib.SOURCE_REMOVE

            def open_popover():
                popover.popup()
                opened.append(popover.get_visible())
                dark_color = controller.root.get_color()
                text_colors.append((dark_color.red, dark_color.green, dark_color.blue))
                provider.load_from_string(build_theme_css("white"))
                controller.apply_theme("white")
                controller.root.queue_draw()

                def read_updated_style():
                    white_color = controller.root.get_color()
                    text_colors.append((white_color.red, white_color.green, white_color.blue))
                    GLib.timeout_add(50, close_popover)
                    return GLib.SOURCE_REMOVE

                # Let GTK process the CSS provider update before reading the
                # computed style; an immediate get_color() can return stale data.
                GLib.timeout_add(50, read_updated_style)
                return GLib.SOURCE_REMOVE

            def timeout():
                loop.quit()
                return GLib.SOURCE_REMOVE

            try:
                window.present()
                GLib.timeout_add(100, open_popover)
                GLib.timeout_add(2000, timeout)
                loop.run()
                self.assertEqual(opened, [True])
                self.assertFalse(popover.get_visible())
                self.assertEqual(controller.paper.mode, "white")
                self.assertGreater(text_colors[0][0], 0.8)
                self.assertLess(text_colors[1][0], 0.2)
                start, end = controller._buffer.get_bounds()
                self.assertEqual(
                    controller._buffer.get_text(start, end, False),
                    "texto antes da mudança de tema",
                )
                self.assertTrue(controller.flush_save())
                self.assertEqual(
                    NotesStore(store.path).list_notes()[0].content,
                    "texto antes da mudança de tema",
                )

                first_note_id = controller._current_note_id
                controller._on_new_note(None)
                second_note_id = controller._current_note_id
                self.assertNotEqual(first_note_id, second_note_id)
                self.assertEqual(len(store.list_notes()), 2)
                controller._on_request_delete(None)
                self.assertTrue(controller._confirm_bar.get_visible())
                controller._on_confirm_delete(None)
                self.assertIsNone(store.get_note(second_note_id))
                self.assertIsNotNone(store.get_note(first_note_id))
                controller._on_select_note(None, first_note_id)
                self.assertEqual(controller._current_note_id, first_note_id)
            finally:
                controller.cleanup()
                if popover.get_parent() is not None:
                    popover.unparent()
                window.destroy()
                Gtk.StyleContext.remove_provider_for_display(display, provider)


if __name__ == "__main__":
    unittest.main()
