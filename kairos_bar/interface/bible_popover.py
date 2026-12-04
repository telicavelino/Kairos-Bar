"""Compact, complete Mini Bible popover reader backed by Almeida (1911) SQLite."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from kairos_bar.core.holy_touch import LocalBibleProvider, TRANSLATION_NAME


def _nav_icon_btn(icon: str, tooltip: str) -> Gtk.Button:
    btn = Gtk.Button()
    btn.set_focus_on_click(False)
    btn.set_tooltip_text(tooltip)
    img = Gtk.Image.new_from_icon_name(icon)
    img.set_pixel_size(14)
    img.add_css_class("module-icon")
    btn.set_child(img)
    btn.add_css_class("bible-nav-btn")
    return btn


def build_bible_popover(settings, on_read=None) -> Gtk.Widget:
    provider = LocalBibleProvider()
    books = provider.list_books()
    book_by_usfm = {b["usfm"]: b for b in books}

    saved_book = str(settings.get("bible_last_book", "GEN"))
    if saved_book not in book_by_usfm and books:
        saved_book = books[0]["usfm"]
    saved_chapter = int(settings.get("bible_last_chapter", 1) or 1)

    state = {
        "usfm": saved_book,
        "chapter": saved_chapter,
        "pending_usfm": saved_book,
    }

    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    root.add_css_class("popover-content")
    root.add_css_class("bible-panel")
    root.set_size_request(330, -1)

    # ── Top navigation bar ───────────────────────────────────────────────────
    header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    header.add_css_class("bible-header")

    book_btn = Gtk.Button()
    book_btn.set_focus_on_click(False)
    book_btn.set_hexpand(True)
    book_btn.set_tooltip_text("Escolher livro")
    book_btn.add_css_class("bible-selector-btn")
    book_btn_lbl = Gtk.Label(label="Gênesis ▾")
    book_btn_lbl.set_xalign(0)
    book_btn_lbl.set_ellipsize(3)  # Pango.EllipsizeMode.END
    book_btn.set_child(book_btn_lbl)
    header.append(book_btn)

    prev_btn = _nav_icon_btn("chevron-left-symbolic", "Capítulo anterior")
    header.append(prev_btn)

    chap_btn = Gtk.Button(label="Cap. 1 ▾")
    chap_btn.set_focus_on_click(False)
    chap_btn.set_tooltip_text("Escolher capítulo")
    chap_btn.add_css_class("bible-selector-btn")
    chap_btn.add_css_class("bible-chap-btn")
    header.append(chap_btn)

    next_btn = _nav_icon_btn("chevron-right-symbolic", "Próximo capítulo")
    header.append(next_btn)

    root.append(header)

    # ── Stack: reader | books | chapters ─────────────────────────────────────
    stack = Gtk.Stack()
    stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
    stack.set_transition_duration(140)
    stack.set_hhomogeneous(True)
    stack.set_vhomogeneous(False)

    # 1. Reader view
    reader_scroll = Gtk.ScrolledWindow()
    reader_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    reader_scroll.set_min_content_height(220)
    reader_scroll.set_max_content_height(265)
    reader_scroll.set_propagate_natural_height(True)
    reader_scroll.add_css_class("bible-reader-scroll")

    reader_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    reader_box.add_css_class("bible-reader-box")
    verses_label = Gtk.Label()
    verses_label.set_use_markup(True)
    verses_label.set_wrap(True)
    verses_label.set_xalign(0)
    verses_label.set_yalign(0)
    verses_label.add_css_class("bible-verses-text")
    reader_box.append(verses_label)

    footer_note = Gtk.Label(label=TRANSLATION_NAME)
    footer_note.set_xalign(0)
    footer_note.add_css_class("popover-note")
    reader_box.append(footer_note)
    reader_scroll.set_child(reader_box)
    stack.add_named(reader_scroll, "reader")

    # 2. Books view
    books_view = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    book_search = Gtk.SearchEntry()
    from kairos_bar.interface.phase4 import _enable_entry_focus
    _enable_entry_focus(book_search)
    book_search.set_placeholder_text("Pesquisar livro...")
    book_search.set_editable(True)
    book_search.set_focusable(True)
    book_search.set_focus_on_click(True)
    books_view.append(book_search)

    books_scroll = Gtk.ScrolledWindow()
    books_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    books_scroll.set_min_content_height(200)
    books_scroll.set_max_content_height(230)
    books_scroll.set_propagate_natural_height(True)

    books_grid = Gtk.Grid()
    books_grid.set_row_spacing(4)
    books_grid.set_column_spacing(4)
    books_grid.set_column_homogeneous(True)
    books_scroll.set_child(books_grid)
    books_view.append(books_scroll)
    stack.add_named(books_view, "books")

    # 3. Chapters view
    chapters_view = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    chapters_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    back_to_books = _nav_icon_btn("chevron-left-symbolic", "Voltar aos livros")
    chapters_hdr.append(back_to_books)
    chapters_title = Gtk.Label(label="")
    chapters_title.set_xalign(0)
    chapters_title.set_hexpand(True)
    chapters_title.add_css_class("bible-chapters-title")
    chapters_hdr.append(chapters_title)
    chapters_view.append(chapters_hdr)

    chapters_scroll = Gtk.ScrolledWindow()
    chapters_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    chapters_scroll.set_min_content_height(200)
    chapters_scroll.set_max_content_height(230)
    chapters_scroll.set_propagate_natural_height(True)

    chapters_grid = Gtk.Grid()
    chapters_grid.set_row_spacing(4)
    chapters_grid.set_column_spacing(4)
    chapters_grid.set_column_homogeneous(True)
    chapters_scroll.set_child(chapters_grid)
    chapters_view.append(chapters_scroll)
    stack.add_named(chapters_view, "chapters")

    root.append(stack)

    # ── Helpers ──────────────────────────────────────────────────────────────
    def _load_chapter(usfm: str, chapter: int, *, user_initiated: bool = False) -> None:
        book_info = book_by_usfm.get(usfm)
        if not book_info:
            return
        max_chap = book_info["chapters"]
        chapter = max(1, min(max_chap, int(chapter)))
        state["usfm"] = usfm
        state["chapter"] = chapter
        settings.set("bible_last_book", usfm)
        settings.set("bible_last_chapter", chapter)

        book_btn_lbl.set_text(f"{book_info['name']} ▾")
        chap_btn.set_label(f"Cap. {chapter} ▾")

        try:
            data = provider.fetch_chapter(usfm, chapter)
            lines = [
                f"<span weight='bold' size='small'>{num}</span> "
                f"{GLib.markup_escape_text(text)}"
                for num, text in data["verses"]
            ]
            verses_label.set_markup("\n".join(lines))
            if user_initiated and callable(on_read):
                on_read()
        except Exception as err:
            verses_label.set_text(f"Erro ao carregar capítulo: {err}")

        vadj = reader_scroll.get_vadjustment()
        if vadj is not None:
            vadj.set_value(0.0)
        stack.set_visible_child_name("reader")

    def _populate_chapters(usfm: str) -> None:
        child = chapters_grid.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            chapters_grid.remove(child)
            child = nxt

        book_info = book_by_usfm.get(usfm)
        if not book_info:
            return
        state["pending_usfm"] = usfm
        chapters_title.set_text(f"{book_info['name']} · {book_info['chapters']} capítulos")
        cols = 6
        for c in range(1, book_info["chapters"] + 1):
            btn = Gtk.Button(label=str(c))
            btn.set_focus_on_click(False)
            btn.add_css_class("bible-grid-btn")
            if usfm == state["usfm"] and c == state["chapter"]:
                btn.add_css_class("bible-grid-btn-active")
            btn.connect(
                "clicked",
                lambda _b, ch=c, u=usfm: _load_chapter(
                    u, ch, user_initiated=True
                ),
            )
            idx = c - 1
            chapters_grid.attach(btn, idx % cols, idx // cols, 1, 1)

    def _populate_books(query: str = "") -> None:
        child = books_grid.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            books_grid.remove(child)
            child = nxt

        q = query.casefold().strip()
        filtered = [b for b in books if not q or q in b["name"].casefold()]
        cols = 2
        for idx, b in enumerate(filtered):
            btn = Gtk.Button(label=b["name"])
            btn.set_focus_on_click(False)
            btn.add_css_class("bible-grid-btn")
            btn.add_css_class("bible-book-btn")
            if b["usfm"] == state["usfm"]:
                btn.add_css_class("bible-grid-btn-active")
            lbl = btn.get_child()
            if isinstance(lbl, Gtk.Label):
                lbl.set_xalign(0)
                lbl.set_ellipsize(3)

            def _pick_book(_btn, u=b["usfm"]):
                _populate_chapters(u)
                stack.set_visible_child_name("chapters")

            btn.connect("clicked", _pick_book)
            books_grid.attach(btn, idx % cols, idx // cols, 1, 1)

    def _step_chapter(delta: int) -> None:
        if not books:
            return
        cur_book = book_by_usfm.get(state["usfm"])
        if not cur_book:
            return
        target_chap = state["chapter"] + delta
        if 1 <= target_chap <= cur_book["chapters"]:
            _load_chapter(state["usfm"], target_chap, user_initiated=True)
            return
        cur_idx = next((i for i, b in enumerate(books) if b["usfm"] == state["usfm"]), 0)
        if delta < 0 and cur_idx > 0:
            prev_book = books[cur_idx - 1]
            _load_chapter(
                prev_book["usfm"], prev_book["chapters"], user_initiated=True
            )
        elif delta > 0 and cur_idx + 1 < len(books):
            next_book = books[cur_idx + 1]
            _load_chapter(next_book["usfm"], 1, user_initiated=True)

    # ── Bindings ─────────────────────────────────────────────────────────────
    book_btn.connect(
        "clicked",
        lambda *_: (
            stack.set_visible_child_name("reader")
            if stack.get_visible_child_name() == "books"
            else (_populate_books(book_search.get_text()), stack.set_visible_child_name("books"))
        ),
    )
    chap_btn.connect(
        "clicked",
        lambda *_: (
            stack.set_visible_child_name("reader")
            if stack.get_visible_child_name() == "chapters"
            else (_populate_chapters(state["usfm"]), stack.set_visible_child_name("chapters"))
        ),
    )
    back_to_books.connect(
        "clicked",
        lambda *_: (_populate_books(book_search.get_text()), stack.set_visible_child_name("books")),
    )
    book_search.connect("search-changed", lambda e: _populate_books(e.get_text()))
    prev_btn.connect("clicked", lambda *_: _step_chapter(-1))
    next_btn.connect("clicked", lambda *_: _step_chapter(1))

    _load_chapter(state["usfm"], state["chapter"])
    return root
