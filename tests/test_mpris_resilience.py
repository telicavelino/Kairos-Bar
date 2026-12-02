"""Optional MPRIS bus failures do not leave partial subscriptions or callbacks."""

import unittest
from unittest.mock import patch

from gi.repository import GLib

from kairos_bar.core.mpris import MprisPlayer


class _PartiallyFailingBus:
    def __init__(self):
        self.subscriptions = []
        self.unsubscribed = []

    def signal_subscribe(self, *args):
        if self.subscriptions:
            raise OSError("second subscription failed")
        self.subscriptions.append(args)
        return 41

    def signal_unsubscribe(self, subscription):
        self.unsubscribed.append(subscription)


class _CachedProperties:
    def __init__(self, properties):
        self.properties = properties

    def get_cached_property(self, name):
        return self.properties.get(name)


class MprisResilienceTests(unittest.TestCase):
    def test_snapshot_preserves_false_and_zero_properties(self):
        player = MprisPlayer.__new__(MprisPlayer)
        player.proxy = _CachedProperties(
            {
                "Metadata": GLib.Variant("a{sv}", {}),
                "PlaybackStatus": GLib.Variant("s", "Playing"),
                "Position": GLib.Variant("x", 0),
                "Shuffle": GLib.Variant("b", False),
                "LoopStatus": GLib.Variant("s", "None"),
                "Volume": GLib.Variant("d", 0.0),
                "CanSeek": GLib.Variant("b", False),
                "CanGoNext": GLib.Variant("b", False),
                "CanGoPrevious": GLib.Variant("b", False),
                "CanPlay": GLib.Variant("b", False),
                "CanPause": GLib.Variant("b", False),
            }
        )
        player.name = "org.mpris.MediaPlayer2.test"
        player.position_override = None
        player.playlist_proxy = None

        snapshot = player.snapshot()

        self.assertEqual(snapshot["position"], 0)
        self.assertEqual(snapshot["volume"], 0.0)
        self.assertFalse(snapshot["shuffle"])
        self.assertFalse(snapshot["can_seek"])
        self.assertFalse(snapshot["can_go_next"])
        self.assertFalse(snapshot["can_go_previous"])
        self.assertFalse(snapshot["can_play"])
        self.assertFalse(snapshot["can_pause"])

    def test_partial_signal_subscription_is_removed(self):
        player = MprisPlayer.__new__(MprisPlayer)
        player.connection = None
        player._closed = False
        player._connection_warning_logged = False
        player._connection_retry_after = 0.0
        bus = _PartiallyFailingBus()
        with patch("kairos_bar.core.mpris.Gio.bus_get_sync", return_value=bus):
            self.assertFalse(player._connect_session_bus())
            self.assertFalse(player._connect_session_bus())
        self.assertEqual(bus.unsubscribed, [41])
        self.assertIsNone(player.connection)

    def test_malformed_name_owner_signal_is_ignored(self):
        player = MprisPlayer.__new__(MprisPlayer)
        player.refresh = lambda: self.fail("malformed signal must not refresh MPRIS")
        player._name_owner_changed(None, None, None, None, None, object())


if __name__ == "__main__":
    unittest.main()
