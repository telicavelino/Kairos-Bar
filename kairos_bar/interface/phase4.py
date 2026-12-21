"""Local productivity tools for Kairos-Bar phase 4."""

from __future__ import annotations

import ast
import colorsys
import hashlib
import logging
import math
import os
import threading
import uuid
import ipaddress
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk

from kairos_bar.core.motion import configure_stack

LOGGER = logging.getLogger(__name__)
_URL_SHORTENER_POOL = __import__("concurrent.futures").futures.ThreadPoolExecutor(
    max_workers=1, thread_name_prefix="kairos-url-shortener"
)


def _normalize_shortenable_url(value: str) -> str:
    """Validate an absolute public HTTP(S) URL before sharing it with is.gd."""
    value = str(value or "").strip()
    if not value or len(value) > 4096 or any(ch.isspace() for ch in value):
        raise ValueError("Introduz um URL válido.")
    try:
        parsed = urllib.parse.urlsplit(value)
        hostname = parsed.hostname
        _ = parsed.port  # Force validation of malformed ports.
    except ValueError as error:
        raise ValueError("O URL introduzido não é válido.") from error
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc or not hostname:
        raise ValueError("O URL deve começar por http:// ou https://.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs com credenciais não são aceites.")
    host = hostname.rstrip(".").lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError("URLs de redes locais não podem ser encurtados.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and (
        address.is_private or address.is_loopback or address.is_link_local
        or address.is_reserved or address.is_multicast or address.is_unspecified
    ):
        raise ValueError("URLs com endereços IP privados não são aceites.")
    return value


def _shorten_url_with_isgd(url: str) -> str:
    """Create a short link through the public is.gd API."""
    query = urllib.parse.urlencode({"format": "simple", "url": url})
    request = urllib.request.Request(
        f"https://is.gd/create.php?{query}",
        headers={"User-Agent": "Kairos-Bar/1.7 URL Shortener"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            result = response.read(2048).decode("utf-8", errors="replace").strip()
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise RuntimeError("Não foi possível contactar o serviço de encurtamento.") from error
    if not result.startswith(("https://is.gd/", "http://is.gd/")):
        message = result.removeprefix("Error:").strip()
        raise RuntimeError(message or "O serviço não conseguiu encurtar este URL.")
    return result


def build_productivity_module(module: str, settings):
    if module == "reminders":
        return _build_reminders(settings), None
    if module == "launcher":
        return _build_launcher()
    return _build_tools()


def _enable_entry_focus(entry: Gtk.Widget) -> None:
    """Activate the dock on pointer/focus input, then focus the tool widget."""
    entry.set_focusable(True)
    if hasattr(entry, "set_focus_on_click"):
        entry.set_focus_on_click(True)

    def focus_entry() -> None:
        root = entry.get_root()
        if isinstance(root, Gtk.Window):
            root.present()
            root.set_focus(entry)
        entry.grab_focus()

    focus = Gtk.EventControllerFocus()
    focus.connect("enter", lambda *_args: GLib.idle_add(
        lambda: (focus_entry(), GLib.SOURCE_REMOVE)[1]
    ))
    entry.add_controller(focus)

    click = Gtk.GestureClick()
    click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    click.connect("pressed", lambda *_args: focus_entry())
    entry.add_controller(click)


def _section(title: str):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.add_css_class("popover-content")
    box.set_size_request(300, -1)
    heading = Gtk.Label(label=title)
    heading.set_xalign(0)
    heading.add_css_class("popover-heading")
    box.append(heading)
    return box


def _item_due_at(item: dict) -> datetime | None:
    """Read new schedules and migrate old calendar dates to 09:00 locally."""
    value = item.get("due_at")
    if not value and item.get("date"):
        value = f"{item['date']}T09:00"
    try:
        due_at = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return due_at.astimezone() if due_at.tzinfo is None else due_at


def _build_reminders(settings):
    root = _section("Notificações agendadas")
    root.add_css_class("tools-panel")
    root.set_spacing(6)

    message = Gtk.Entry()
    _enable_entry_focus(message)
    message.set_placeholder_text("Texto da notificação")
    root.append(message)

    due_at = (datetime.now().astimezone() + timedelta(minutes=5)).replace(
        second=0, microsecond=0
    )
    sched_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    schedule = Gtk.Entry()
    _enable_entry_focus(schedule)
    schedule.set_text(due_at.strftime("%Y-%m-%d %H:%M"))
    schedule.set_placeholder_text("AAAA-MM-DD HH:MM")
    schedule.set_tooltip_text("Data e hora local da notificação")
    schedule.set_hexpand(True)
    add = Gtk.Button.new_with_label("Agendar")
    sched_row.append(schedule)
    sched_row.append(add)
    root.append(sched_row)

    status = Gtk.Label(label="A notificação aparece na data e hora escolhidas.")
    status.set_xalign(0)
    status.set_wrap(True)
    status.add_css_class("popover-note")
    root.append(status)

    scrolled = Gtk.ScrolledWindow()
    scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scrolled.set_propagate_natural_height(True)
    scrolled.set_max_content_height(170)
    rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    scrolled.set_child(rows)
    root.append(scrolled)

    def delete_item(index):
        items = list(settings.get("productivity_items", []))
        if 0 <= index < len(items):
            removed = items.pop(index)
            settings.set("productivity_items", items)
            due = _item_due_at(removed)
            key = removed.get("id") or (
                f"{due.isoformat(timespec='minutes')}:{removed.get('text', '')}"
                if due else ""
            )
            sent = [value for value in settings.get("notified_reminders", []) if value != key]
            settings.set("notified_reminders", sent)
            refresh()

    def refresh():
        child = rows.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            rows.remove(child)
            child = nxt
        items = settings.get("productivity_items", [])
        scheduled = [
            (index, item, _item_due_at(item))
            for index, item in enumerate(items)
            if isinstance(item, dict)
            and item.get("kind") in {"reminder", "event"}
            and _item_due_at(item) is not None
        ]
        scheduled.sort(key=lambda record: record[2])
        for index, item, due in scheduled:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.add_css_class("reminder-row")
            row.set_valign(Gtk.Align.CENTER)

            text_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            text_col.set_hexpand(True)
            time_lbl = Gtk.Label(label=due.strftime("%d/%m · %H:%M"))
            time_lbl.set_xalign(0)
            time_lbl.add_css_class("reminder-time-badge")
            msg_lbl = Gtk.Label(label=str(item.get("text", "")))
            msg_lbl.set_xalign(0)
            msg_lbl.set_wrap(True)
            text_col.append(time_lbl)
            text_col.append(msg_lbl)
            row.append(text_col)

            remove = Gtk.Button.new_from_icon_name("trash-2-symbolic")
            remove.set_focus_on_click(False)
            remove.add_css_class("clipboard-icon-btn")
            remove.add_css_class("clipboard-delete-btn")
            remove.set_tooltip_text("Cancelar notificação")
            remove.connect("clicked", lambda _b, i=index: delete_item(i))
            row.append(remove)
            rows.append(row)
        if rows.get_first_child() is None:
            empty = Gtk.Label(label="Nenhuma notificação agendada")
            empty.set_xalign(0.5)
            empty.add_css_class("popover-note")
            empty.add_css_class("tools-result-box")
            rows.append(empty)

    def add_item(_button):
        text = message.get_text().strip()
        try:
            scheduled_at = datetime.strptime(
                schedule.get_text().strip(), "%Y-%m-%d %H:%M"
            ).astimezone()
        except ValueError:
            schedule.add_css_class("invalid-color")
            status.set_text("Usa o formato AAAA-MM-DD HH:MM para a data e hora.")
            return
        schedule.remove_css_class("invalid-color")
        if not text:
            status.set_text("Escreve o texto da notificação.")
            message.grab_focus()
            return
        if scheduled_at <= datetime.now().astimezone():
            status.set_text("Escolhe uma data e hora futuras.")
            schedule.grab_focus()
            return
        items = list(settings.get("productivity_items", []))
        items.append({
            "id": uuid.uuid4().hex,
            "kind": "reminder",
            "due_at": scheduled_at.isoformat(timespec="minutes"),
            "text": text,
        })
        settings.set("productivity_items", items)
        message.set_text("")
        status.set_text("Notificação agendada.")
        refresh()

    add.connect("clicked", add_item)
    message.connect("activate", add_item)
    schedule.connect("changed", lambda entry: entry.remove_css_class("invalid-color"))
    refresh()
    return root


def notify_due_reminders(
    settings,
    application,
    *,
    on_due: Callable[[dict], None] | None = None,
):
    """Send each scheduled reminder once when its local due time arrives."""
    now = datetime.now().astimezone()
    sent = set(settings.get("notified_reminders", []))
    changed = False
    for item in settings.get("productivity_items", []):
        if not isinstance(item, dict) or item.get("kind") not in {"reminder", "event"}:
            continue
        due = _item_due_at(item)
        if due is None or due > now:
            continue
        text = str(item.get("text", ""))
        key = item.get("id") or f"{due.isoformat(timespec='minutes')}:{text}"
        legacy_key = f"{item.get('date')}:{text}" if item.get("date") else ""
        if key in sent or legacy_key in sent:
            continue
        notification = Gio.Notification.new("Kairos Bar · Lembrete")
        notification.set_body(text)
        notification_id = hashlib.sha256(str(key).encode("utf-8")).hexdigest()[:16]
        delivered = application.send_notification(
            f"kairos-reminder-{notification_id}", notification
        )
        if delivered is False:
            LOGGER.debug(
                "Reminder %s remains pending because notifications are unavailable",
                key,
            )
            continue
        sent.add(key)
        changed = True
        if on_due is not None:
            try:
                on_due({
                    "id": str(key),
                    "kind": item.get("kind", "reminder"),
                    "text": text,
                    "due_at": due.isoformat(timespec="minutes"),
                    "source": "productivity_reminders",
                })
            except Exception:
                LOGGER.exception("Could not enqueue personal reminder for Kai")
    if changed:
        settings.set("notified_reminders", sorted(sent))
    return GLib.SOURCE_CONTINUE


def _build_launcher():
    root = _section("Iniciador rápido")
    query = Gtk.SearchEntry()
    _enable_entry_focus(query)
    query.set_placeholder_text("Aplicações, ficheiros e pastas")
    root.append(query)
    scrolled = Gtk.ScrolledWindow()
    scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scrolled.set_min_content_height(180)
    listing = Gtk.ListBox()
    listing.add_css_class("launcher-results")
    scrolled.set_child(listing)
    root.append(scrolled)
    apps = Gio.AppInfo.get_all()
    home = Path.home()
    state = {"id": 0, "debounce": 0, "alive": True, "cancel": None}

    def launch(_row, app):
        try:
            app.launch([], None)
        except GLib.Error:
            pass

    def launch_path(_row, path):
        try:
            Gio.AppInfo.launch_default_for_uri(path.as_uri(), None)
        except GLib.Error:
            pass

    def search(_entry):
        needle = query.get_text().strip().casefold()
        state["id"] += 1
        token = state["id"]
        if state["cancel"] is not None:
            state["cancel"].set()
            state["cancel"] = None
        if state["debounce"]:
            GLib.source_remove(state["debounce"])
            state["debounce"] = 0
        while listing.get_first_child():
            listing.remove(listing.get_first_child())
        if not needle:
            return
        matches = []
        for app in apps:
            name = app.get_display_name() or ""
            if needle in name.casefold() and app.should_show():
                matches.append((name, app, None))
        cancel = threading.Event()
        state["cancel"] = cancel

        def walk_files(search_text, stop):
            found = []
            try:
                for base, dirs, files in os.walk(home):
                    if stop.is_set():
                        break
                    depth = Path(base).relative_to(home).parts
                    if len(depth) >= 4:
                        dirs[:] = []
                    dirs[:] = [d for d in dirs if not d.startswith(".") and d != "node_modules"]
                    for name in [*dirs, *files]:
                        if search_text in name.casefold():
                            found.append(Path(base) / name)
                            if len(found) >= 40:
                                return found
            except OSError:
                pass
            return found
        def render_files(found):
            if not state["alive"] or token != state["id"]:
                return GLib.SOURCE_REMOVE
            for path in found:
                matches.append((path.name, None, path))
            for name, app, path in matches[:40]:
                row = Gtk.ListBoxRow()
                label = Gtk.Label(label=name)
                label.set_xalign(0)
                label.set_margin_start(8)
                label.set_margin_top(5)
                label.set_margin_bottom(5)
                row.set_child(label)
                if app is not None:
                    row.connect("activate", launch, app)
                elif path is not None:
                    row.connect("activate", launch_path, path)
                listing.append(row)
            return GLib.SOURCE_REMOVE

        def begin_search():
            state["debounce"] = 0
            if not state["alive"] or token != state["id"]:
                return GLib.SOURCE_REMOVE
            future = _LAUNCHER_POOL.submit(walk_files, needle, cancel)

            def finished(result):
                try:
                    found = result.result()
                except Exception:
                    found = []
                GLib.idle_add(render_files, found)

            future.add_done_callback(finished)
            return GLib.SOURCE_REMOVE

        state["debounce"] = GLib.timeout_add(180, begin_search)

    query.connect("search-changed", search)
    def cleanup():
        state["alive"] = False
        state["id"] += 1
        if state["debounce"]:
            GLib.source_remove(state["debounce"])
            state["debounce"] = 0
        if state["cancel"] is not None:
            state["cancel"].set()

    return root, cleanup


_LAUNCHER_POOL = __import__("concurrent.futures").futures.ThreadPoolExecutor(max_workers=2)


def _safe_calculate(expression: str):
    """Evaluate a small arithmetic grammar with strict CPU/memory bounds."""
    if not isinstance(expression, str) or len(expression) > 160:
        raise ValueError("Expressão demasiado longa")
    tree = ast.parse(expression, mode="eval")
    nodes = list(ast.walk(tree))
    if len(nodes) > 40:
        raise ValueError("Expressão demasiado complexa")
    allowed_ops = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b,
                   ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b,
                   ast.FloorDiv: lambda a, b: a // b, ast.Mod: lambda a, b: a % b}
    def bounded(value):
        if isinstance(value, int):
            if value.bit_length() > 4096:
                raise ValueError("Resultado demasiado grande")
        elif not isinstance(value, (int, float)) or not math.isfinite(value) or abs(value) > 1e100:
            raise ValueError("Resultado inválido")
        return value
    def visit(node, depth=0):
        if depth > 16:
            raise ValueError("Expressão demasiado profunda")
        if isinstance(node, ast.Expression):
            return visit(node.body, depth + 1)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return bounded(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = visit(node.operand, depth + 1)
            return bounded(value if isinstance(node.op, ast.UAdd) else -value)
        if isinstance(node, ast.BinOp):
            left, right = visit(node.left, depth + 1), visit(node.right, depth + 1)
            if isinstance(node.op, ast.Pow):
                if not isinstance(right, (int, float)) or abs(right) > 100 or (isinstance(left, (int, float)) and abs(left) > 1e6):
                    raise ValueError("Potência demasiado grande")
                if isinstance(left, int) and isinstance(right, int) and right >= 0 and left not in (-1, 0, 1) and left.bit_length() * right > 4096:
                    raise ValueError("Resultado demasiado grande")
                return bounded(pow(left, right))
            for op_type, operation in allowed_ops.items():
                if isinstance(node.op, op_type):
                    return bounded(operation(left, right))
        raise ValueError("Expressão não suportada")
    try:
        return visit(tree)
    except (OverflowError, ZeroDivisionError) as error:
        raise ValueError("Operação matemática inválida") from error


def _tools_result_label(text: str) -> Gtk.Label:
    label = Gtk.Label(label=text)
    label.set_xalign(0.5)
    label.set_justify(Gtk.Justification.CENTER)
    label.set_halign(Gtk.Align.FILL)
    label.set_hexpand(True)
    label.set_wrap(True)
    label.add_css_class("tools-result-box")
    return label


def _build_tools():
    root = _section("Ferramentas")
    root.add_css_class("tools-panel")
    root.set_spacing(8)
    root.set_size_request(300, -1)

    pages = Gtk.Stack()
    pages.set_vhomogeneous(False)
    pages.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
    configure_stack(pages)

    # Segmented tab bar with smoothly sliding #1ED760 indicator behind black text.
    tab_overlay = Gtk.Overlay()
    tab_overlay.add_css_class("tools-tab-bar")

    tab_fixed = Gtk.Fixed()
    tab_fixed.set_can_target(False)
    tab_indicator = Gtk.Box()
    tab_indicator.add_css_class("tools-tab-indicator")
    tab_indicator.set_can_target(False)
    tab_fixed.put(tab_indicator, 0, 0)
    tab_overlay.set_child(tab_fixed)

    tab_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
    tab_box.set_homogeneous(False)
    tab_overlay.add_overlay(tab_box)
    tab_overlay.set_measure_overlay(tab_box, True)

    anim_state = {"id": 0, "x": 0.0, "w": 0.0, "initialized": False}

    def _animate_indicator_to(target_tab: Gtk.ToggleButton, instant: bool = False) -> None:
        ok, bounds = target_tab.compute_bounds(tab_box)
        if not ok or bounds.size.width <= 0:
            return
        tx = float(bounds.origin.x)
        ty = round(bounds.origin.y)
        tw = float(bounds.size.width)
        th = max(1, round(bounds.size.height))

        if anim_state["id"]:
            GLib.source_remove(anim_state["id"])
            anim_state["id"] = 0

        if instant or not anim_state["initialized"]:
            anim_state["x"] = tx
            anim_state["w"] = tw
            anim_state["initialized"] = True
            tab_indicator.set_size_request(round(tw), th)
            tab_fixed.move(tab_indicator, round(tx), ty)
            return

        sx, sw = anim_state["x"], anim_state["w"]
        duration = 0.22
        start_time = GLib.get_monotonic_time()

        def _step() -> bool:
            elapsed = (GLib.get_monotonic_time() - start_time) / 1_000_000.0
            p = min(1.0, elapsed / duration)
            eased = 1.0 - (1.0 - p) ** 3
            cx = sx + (tx - sx) * eased
            cw = sw + (tw - sw) * eased
            anim_state["x"] = cx
            anim_state["w"] = cw
            tab_indicator.set_size_request(max(1, round(cw)), th)
            tab_fixed.move(tab_indicator, round(cx), ty)
            if p >= 1.0:
                anim_state["id"] = 0
                return False
            return True

        anim_state["id"] = GLib.timeout_add(12, _step)

    first_tab = None
    tabs: list[Gtk.ToggleButton] = []
    for idx, label_text in enumerate(("Calculadora", "Unidades", "Cor", "Relógio", "Links")):
        tab = Gtk.ToggleButton(label=label_text)
        tab.set_focus_on_click(False)
        tab.set_hexpand(True)
        tab.add_css_class("tools-tab-btn")
        if first_tab is None:
            first_tab = tab
            tab.set_active(True)
        else:
            tab.set_group(first_tab)

        def _on_toggled(b: Gtk.ToggleButton, page_name: str = str(idx)) -> None:
            if b.get_active():
                pages.set_visible_child_name(page_name)
                _animate_indicator_to(b)

        tab.connect("toggled", _on_toggled)
        tab_box.append(tab)
        tabs.append(tab)

    tab_overlay.connect(
        "map",
        lambda *_: GLib.idle_add(lambda: (_animate_indicator_to(tabs[0], instant=True), False)[1]),
    )
    root.append(tab_overlay)

    # Calculadora: input + botão na mesma linha, resultado centralizado com fundo
    calc = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    calc_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    calc_input = Gtk.Entry()
    _enable_entry_focus(calc_input)
    calc_input.set_placeholder_text("Ex.: (12 + 4) / 2")
    calc_input.set_hexpand(True)
    calc_button = Gtk.Button.new_with_label("Calcular")
    calc_button.set_focus_on_click(False)
    calc_output = _tools_result_label("Resultado aparece aqui")

    def calculate(_button):
        try:
            calc_output.set_text(str(_safe_calculate(calc_input.get_text())))
        except Exception:
            calc_output.set_text("Expressão inválida")

    calc_button.connect("clicked", calculate)
    calc_input.connect("activate", calculate)
    calc_row.append(calc_input)
    calc_row.append(calc_button)
    calc.append(calc_row)
    calc.append(calc_output)

    # Conversor de unidades: valor + botão de ciclo de unidade + converter (sem DropDown)
    unit = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    unit_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    unit_input = Gtk.Entry()
    _enable_entry_focus(unit_input)
    unit_input.set_placeholder_text("Valor")
    unit_input.set_hexpand(True)
    unit_pairs = ("km → mi", "mi → km", "°C → °F", "°F → °C", "kg → lb", "lb → kg")
    unit_state = {"idx": 0}
    unit_type_btn = Gtk.Button.new_with_label(unit_pairs[0])
    unit_type_btn.set_focus_on_click(False)
    unit_type_btn.set_tooltip_text("Clique para alternar conversão")
    unit_button = Gtk.Button.new_with_label("Converter")
    unit_button.set_focus_on_click(False)
    unit_output = _tools_result_label("Resultado aparece aqui")

    def convert(*_args):
        try:
            n = float(unit_input.get_text())
            idx = unit_state["idx"]
            factors = [n * 0.621371, n / 0.621371, n * 9 / 5 + 32, (n - 32) * 5 / 9, n * 2.20462, n / 2.20462]
            unit_output.set_text(f"{factors[idx]:.6g}")
        except (ValueError, IndexError):
            unit_output.set_text("Valor inválido")

    def cycle_unit(_btn):
        unit_state["idx"] = (unit_state["idx"] + 1) % len(unit_pairs)
        unit_type_btn.set_label(unit_pairs[unit_state["idx"]])
        if unit_input.get_text().strip():
            convert()

    unit_type_btn.connect("clicked", cycle_unit)
    unit_button.connect("clicked", convert)
    unit_input.connect("activate", convert)
    unit_row.append(unit_input)
    unit_row.append(unit_type_btn)
    unit_row.append(unit_button)
    unit.append(unit_row)
    unit.append(unit_output)

    # Conversor de cor: input + botão na mesma linha, resultado em 2 linhas centralizado
    color = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    color_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    color_input = Gtk.Entry()
    _enable_entry_focus(color_input)
    color_input.set_placeholder_text("#RRGGBB")
    color_input.set_hexpand(True)
    color_button = Gtk.Button.new_with_label("Converter")
    color_button.set_focus_on_click(False)
    color_output = _tools_result_label("HEX · RGB · HSL · HSV")

    def convert_color(_button):
        value = color_input.get_text().strip().removeprefix("#")
        try:
            if len(value) != 6:
                raise ValueError
            r, g, b = (int(value[i : i + 2], 16) for i in (0, 2, 4))
            h, lightness, saturation = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
            hsv_h, hsv_s, hsv_v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
            color_output.set_text(
                f"#{value.upper()}  ·  RGB({r}, {g}, {b})\n"
                f"HSL({round(h*360)}°, {round(saturation*100)}%, {round(lightness*100)}%)  ·  "
                f"HSV({round(hsv_h*360)}°, {round(hsv_s*100)}%, {round(hsv_v*100)}%)"
            )
        except ValueError:
            color_output.set_text("HEX inválido")

    color_button.connect("clicked", convert_color)
    color_input.connect("activate", convert_color)
    color_row.append(color_input)
    color_row.append(color_button)
    color.append(color_row)
    color.append(color_output)

    # Encurtador de URLs: a chamada de rede ocorre fora da thread GTK.
    url_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
    url_input = Gtk.Entry()
    _enable_entry_focus(url_input)
    url_input.set_placeholder_text("https://exemplo.com/um-link-longo")
    shorten_button = Gtk.Button.new_with_label("Encurtar URL")
    shorten_button.set_focus_on_click(False)
    url_status = Gtk.Label(label="O URL será enviado ao serviço is.gd para gerar o link curto.")
    url_status.set_xalign(0)
    url_status.set_wrap(True)
    url_status.add_css_class("popover-note")
    url_result_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    url_result = Gtk.Entry()
    url_result.set_editable(False)
    url_result.set_hexpand(True)
    url_result.set_tooltip_text("URL encurtado")
    copy_url_button = Gtk.Button.new_with_label("Copiar")
    copy_url_button.set_focus_on_click(False)
    url_result_row.append(url_result)
    url_result_row.append(copy_url_button)
    url_result_row.set_visible(False)
    url_state = {"alive": True, "token": 0}

    def copy_short_url(_button):
        short_url = url_result.get_text().strip()
        if short_url:
            root.get_display().get_clipboard().set(short_url)
            url_status.set_text("Link curto copiado.")

    def complete_shortening(token, result=None, error=None):
        if not url_state["alive"] or token != url_state["token"]:
            return GLib.SOURCE_REMOVE
        shorten_button.set_sensitive(True)
        if error is not None:
            url_status.set_text(str(error))
            url_result_row.set_visible(False)
        else:
            url_result.set_text(result)
            url_result_row.set_visible(True)
            url_status.set_text("Link curto criado com sucesso.")
        return GLib.SOURCE_REMOVE

    def start_shortening(_button):
        try:
            original_url = _normalize_shortenable_url(url_input.get_text())
        except ValueError as error:
            url_status.set_text(str(error))
            url_input.grab_focus()
            return
        url_state["token"] += 1
        token = url_state["token"]
        shorten_button.set_sensitive(False)
        url_result_row.set_visible(False)
        url_status.set_text("A criar o link curto…")
        future = _URL_SHORTENER_POOL.submit(_shorten_url_with_isgd, original_url)

        def finished(task):
            try:
                result = task.result()
                GLib.idle_add(complete_shortening, token, result, None)
            except Exception as error:
                GLib.idle_add(complete_shortening, token, None, error)

        future.add_done_callback(finished)

    shorten_button.connect("clicked", start_shortening)
    url_input.connect("activate", start_shortening)
    copy_url_button.connect("clicked", copy_short_url)
    url_page.append(url_input)
    url_page.append(shorten_button)
    url_page.append(url_result_row)
    url_page.append(url_status)

    # Relógio: centralizado dentro de caixa com fundo
    clock = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    clock.add_css_class("tools-result-box")
    clock_label = Gtk.Label(label=datetime.now().astimezone().strftime("%H:%M:%S"))
    clock_label.set_xalign(0.5)
    clock_label.add_css_class("popover-heading")
    clock.append(clock_label)
    clock_note = Gtk.Label(label=datetime.now().astimezone().strftime("%A, %d %B %Y"))
    clock_note.set_xalign(0.5)
    clock_note.add_css_class("popover-note")
    clock.append(clock_note)

    def update_clock():
        now = datetime.now().astimezone()
        clock_label.set_text(now.strftime("%H:%M:%S"))
        clock_note.set_text(now.strftime("%A, %d %B %Y"))
        return GLib.SOURCE_CONTINUE

    clock_source = GLib.timeout_add_seconds(1, update_clock)
    for index, page in enumerate((calc, unit, color, clock, url_page)):
        pages.add_named(page, str(index))
    root.append(pages)

    def cleanup():
        url_state["alive"] = False
        url_state["token"] += 1
        GLib.source_remove(clock_source)
        if anim_state["id"]:
            GLib.source_remove(anim_state["id"])
            anim_state["id"] = 0

    return root, cleanup
