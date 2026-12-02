"""Keep taskbar popover anchors visually selected while their popover is open."""


def track_popover_anchor_state(anchor, popover) -> None:
    """Sync the anchor's open marker with GTK popover visibility."""
    def sync_visible(widget, *_args) -> None:
        if widget.get_visible():
            anchor.add_css_class("popover-open")
        else:
            anchor.remove_css_class("popover-open")

    popover.connect("notify::visible", sync_visible)
    popover.connect(
        "closed", lambda *_args: anchor.remove_css_class("popover-open")
    )
    sync_visible(popover)
