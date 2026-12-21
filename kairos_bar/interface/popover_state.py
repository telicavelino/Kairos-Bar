"""Keep taskbar popover anchors visually selected while their popover is open."""

from kairos_bar.core.motion import attach_popover_motion


def track_popover_anchor_state(anchor, popover) -> None:
    """Sync the anchor's open marker and motion hooks with GTK popover visibility."""
    attach_popover_motion(popover)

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
