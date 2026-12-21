"""Small MPRIS client implemented with the session-bus Gio APIs."""

from __future__ import annotations

import logging
import time
from urllib.parse import urlparse

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib


MPRIS_PREFIX = "org.mpris.MediaPlayer2."
PLAYER_PATH = "/org/mpris/MediaPlayer2"
PLAYER_INTERFACE = "org.mpris.MediaPlayer2.Player"
PLAYLIST_INTERFACE = "org.mpris.MediaPlayer2.Playlists"
LOGGER = logging.getLogger(__name__)

# Only dedicated music players are trusted by default. General-purpose video
# players and browsers must prove a music-service origin before artists count.
MUSIC_PLAYER_IDS = frozenset({
    "spotify", "spotifyd", "spotify_player", "youtube-music", "youtube_music",
    "apple-music", "apple_music", "deezer", "tidal", "qobuz",
    "amazon-music", "amazon_music", "soundcloud", "audiomack",
    "boomplay", "anghami", "pandora", "lastfm", "last.fm",
    "bandcamp", "mixcloud", "beatport", "jamendo", "jiosaavn",
    "yandex-music", "yandex_music", "qqmusic", "netease-cloud-music",
    "melon", "flo", "genie", "line-music", "line_music",
    "rhythmbox", "lollypop", "strawberry", "clementine", "audacious",
    "tauon", "amberol", "elisa", "quodlibet", "fooyin",
})
MUSIC_SERVICE_HOSTS = frozenset({
    "open.spotify.com", "music.youtube.com", "music.apple.com",
    "www.deezer.com", "deezer.com", "listen.tidal.com", "tidal.com",
    "play.qobuz.com", "qobuz.com", "music.amazon.com",
    "music.amazon.co.uk", "soundcloud.com", "audiomack.com",
    "boomplay.com", "anghami.com", "pandora.com", "bandcamp.com",
    "mixcloud.com", "beatport.com", "jamendo.com", "jiosaavn.com",
    "music.yandex.com", "music.yandex.ru", "music.163.com",
    "y.qq.com", "melon.com", "music.line.me",
})

def explicit_content_status(metadata: dict | None) -> bool | None:
    """Read only explicit/clean flags actually supplied by the media provider.

    None means unknown; absence of a rating must never be treated as clean.
    """
    if not isinstance(metadata, dict):
        return None
    explicit_keys = (
        "mpris:explicit", "xesam:explicit", "explicit", "isExplicit",
        "itunes:explicit", "content:explicit",
    )
    rating_keys = (
        "mpris:contentRating", "xesam:contentRating", "contentRating",
        "content_rating", "parentalRating",
    )
    positive = {"explicit", "e", "true", "1", "yes", "adult", "parental advisory"}
    negative = {"clean", "not explicit", "false", "0", "no", "general", "none"}

    def unpack(value):
        if hasattr(value, "unpack"):
            try:
                return value.unpack()
            except (TypeError, ValueError):
                return value
        return value

    for key in explicit_keys:
        if key not in metadata:
            continue
        value = unpack(metadata[key])
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        token = str(value).strip().lower()
        if token in positive:
            return True
        if token in negative:
            return False

    for key in rating_keys:
        if key not in metadata:
            continue
        value = unpack(metadata[key])
        values = value if isinstance(value, (tuple, list, set)) else (value,)
        tokens = {str(unpack(item)).strip().lower() for item in values}
        if tokens & positive:
            return True
        if tokens and tokens <= negative:
            return False

    # Some browser MPRIS bridges expose YouTube's explicit label only in the
    # page title (for example, "Artist - Track (Explicit)"), not as a tag.
    title = str(unpack(metadata.get("xesam:title", ""))).strip().lower()
    artist = unpack(metadata.get("xesam:artist", []))
    artists = artist if isinstance(artist, (tuple, list)) else (artist,)
    has_artist = any(str(unpack(item)).strip() for item in artists)
    if has_artist and any(marker in title for marker in ("(explicit)", "[explicit]", " - explicit")):
        return True
    return None


def is_music_source(player_id: str, metadata: dict | None = None) -> bool:
    """Return true for trusted music apps/sites or a clearly attributed YouTube music track."""
    normalized = str(player_id or "").strip().lower()
    if normalized in MUSIC_PLAYER_IDS:
        return True
    metadata = metadata if isinstance(metadata, dict) else {}
    raw_urls = [metadata.get(key, "") for key in ("xesam:url", "url")]
    for raw_url in raw_urls:
        if not isinstance(raw_url, str) or not raw_url.strip():
            continue
        try:
            parsed = urlparse(raw_url.strip())
            host = (parsed.hostname or "").lower().removeprefix("www.")
        except ValueError:
            continue
        if host in MUSIC_SERVICE_HOSTS or any(host.endswith("." + domain) for domain in MUSIC_SERVICE_HOSTS):
            return True
        # General YouTube is not blanket-allowed. Require a real watch URL,
        # a title, and a non-empty artist attribution from the media bridge.
        if host in {"youtube.com", "m.youtube.com", "youtu.be"}:
            title = str(metadata.get("xesam:title", "")).strip().lower()
            artist = metadata.get("xesam:artist", [])
            artists = artist if isinstance(artist, (tuple, list)) else (artist,)
            if (
                (parsed.path == "/watch" and bool(parsed.query))
                or (host == "youtu.be" and bool(parsed.path.strip("/")))
            ):
                normalized_artists = [
                    str(value).strip().lower().removesuffix("vevo").strip()
                    for value in artists
                ]
                if title and any(
                    artist_name and artist_name in title
                    for artist_name in normalized_artists
                ):
                    return True
    return False


class MprisPlayer:
    def __init__(self) -> None:
        self.connection: Gio.DBusConnection | None = None
        self.name = None
        self.proxy = None
        self.playlist_proxy = None
        self._candidate_proxies: dict[str, Gio.DBusProxy] = {}
        self.on_change = None
        self._listeners: dict[int, object] = {}
        self._next_listener_id = 1
        self.position_override = None
        self._owner_subscription = 0
        self._seek_subscription = 0
        self._closed = False
        self._connection_warning_logged = False
        self._connection_retry_after = 0.0
        self._callback_warning_logged = False
        self._connect_session_bus()
        self.refresh()

    def _connect_session_bus(self) -> bool:
        if self._closed:
            return False
        if self.connection is not None and not self.connection.is_closed():
            return True
        if time.monotonic() < self._connection_retry_after:
            return False
        try:
            connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            owner_subscription = connection.signal_subscribe(
                "org.freedesktop.DBus",
                "org.freedesktop.DBus",
                "NameOwnerChanged",
                "/org/freedesktop/DBus",
                None,
                Gio.DBusSignalFlags.NONE,
                self._name_owner_changed,
            )
        except (GLib.Error, RuntimeError, OSError) as error:
            if not self._connection_warning_logged:
                LOGGER.warning("MPRIS is unavailable because the session bus cannot be reached: %s", error)
                self._connection_warning_logged = True
            self._connection_retry_after = time.monotonic() + 15.0
            return False
        try:
            seek_subscription = connection.signal_subscribe(
                None,
                PLAYER_INTERFACE,
                "Seeked",
                PLAYER_PATH,
                None,
                Gio.DBusSignalFlags.NONE,
                self._on_seeked,
            )
        except (GLib.Error, RuntimeError, OSError) as error:
            try:
                connection.signal_unsubscribe(owner_subscription)
            except (GLib.Error, RuntimeError):
                LOGGER.debug("Could not remove partial MPRIS subscription", exc_info=True)
            if not self._connection_warning_logged:
                LOGGER.warning("MPRIS is unavailable because signal subscription failed: %s", error)
                self._connection_warning_logged = True
            self._connection_retry_after = time.monotonic() + 15.0
            return False
        self.connection = connection
        self._owner_subscription = owner_subscription
        self._seek_subscription = seek_subscription
        self._connection_warning_logged = False
        self._connection_retry_after = 0.0
        return True

    def close(self) -> None:
        """Unsubscribe from session-bus signals when the toolbar closes."""
        self._listeners.clear()
        self.on_change = None
        self._closed = True
        if self.connection is None:
            return
        for name in ("_owner_subscription", "_seek_subscription"):
            subscription = getattr(self, name, 0)
            if subscription:
                try:
                    self.connection.signal_unsubscribe(subscription)
                except (GLib.Error, RuntimeError):
                    LOGGER.debug("Could not unsubscribe MPRIS signal", exc_info=True)
                setattr(self, name, 0)
        self._candidate_proxies.clear()
        self.proxy = None
        self.playlist_proxy = None
        self.name = None
        self.connection = None

    def _on_seeked(
        self, _connection, _sender, _path, _interface, _signal, parameters, _data=None
    ) -> None:
        if self.proxy is None:
            return
        try:
            pos = int(parameters.unpack()[0])
            self.position_override = pos
            self._emit_change()
        except (TypeError, ValueError, IndexError):
            self.refresh_position()

    def _name_owner_changed(
        self, _connection, _sender, _path, _interface, _signal, parameters, _data=None
    ) -> None:
        try:
            values = parameters.unpack()
            if len(values) != 3:
                return
            name = values[0]
        except (AttributeError, TypeError, ValueError):
            LOGGER.debug("Ignoring malformed D-Bus NameOwnerChanged signal")
            return
        if name.startswith(MPRIS_PREFIX):
            self.refresh()

    def refresh(self) -> None:
        if not self._connect_session_bus():
            self._candidate_proxies.clear()
            self._select_active_player()
            return
        assert self.connection is not None
        try:
            result = self.connection.call_sync(
                "org.freedesktop.DBus",
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus",
                "ListNames",
                GLib.Variant("()", ()),
                GLib.VariantType.new("(as)"),
                Gio.DBusCallFlags.NONE,
                1500,
                None,
            )
            names = result.unpack()[0]
        except (GLib.Error, RuntimeError, OSError) as error:
            LOGGER.debug("Could not enumerate MPRIS services: %s", error)
            self._candidate_proxies.clear()
            self._select_active_player()
            return
        candidates = sorted(name for name in names if name.startswith(MPRIS_PREFIX))
        for old_name in tuple(self._candidate_proxies):
            if old_name not in candidates:
                self._candidate_proxies.pop(old_name, None)
        for name in candidates:
            if name in self._candidate_proxies:
                continue
            try:
                proxy = Gio.DBusProxy.new_sync(
                    self.connection,
                    Gio.DBusProxyFlags.NONE,
                    None,
                    name,
                    PLAYER_PATH,
                    PLAYER_INTERFACE,
                    None,
                )
                self._candidate_proxies[name] = proxy
                proxy.connect("g-properties-changed", self._properties_changed)
            except (GLib.Error, RuntimeError, OSError) as error:
                LOGGER.debug("Could not connect to MPRIS service %s: %s", name, error)
                self._candidate_proxies.pop(name, None)
        self._select_active_player()
        self.refresh_position()

    def _select_active_player(self) -> None:
        previous_name = self.name
        candidates = list(self._candidate_proxies.items())
        statuses = {}
        for name, proxy in candidates:
            try:
                status = proxy.get_cached_property("PlaybackStatus")
                statuses[name] = status.unpack() if status is not None else "Stopped"
            except (GLib.Error, RuntimeError, AttributeError, TypeError):
                LOGGER.debug("Could not read MPRIS status for %s", name, exc_info=True)
                statuses[name] = "Stopped"
        playing = [name for name, _proxy in candidates if statuses[name] == "Playing"]
        paused = [name for name, _proxy in candidates if statuses[name] == "Paused"]
        if previous_name in playing:
            selected = previous_name
        elif playing:
            selected = playing[0]
        elif previous_name in paused:
            selected = previous_name
        elif paused:
            selected = paused[0]
        elif previous_name in self._candidate_proxies:
            selected = previous_name
        else:
            selected = candidates[0][0] if candidates else None
        self.name = selected
        self.proxy = self._candidate_proxies.get(selected) if selected else None
        if selected != previous_name:
            self.position_override = None
            self._connect_playlist_proxy(selected)
        self._emit_change()

    def _connect_playlist_proxy(self, service_name: str | None) -> None:
        """Attach the optional standard MPRIS Playlists interface, if present."""
        self.playlist_proxy = None
        if not service_name or self.connection is None:
            return
        try:
            proxy = Gio.DBusProxy.new_sync(
                self.connection,
                Gio.DBusProxyFlags.NONE,
                None,
                service_name,
                PLAYER_PATH,
                PLAYLIST_INTERFACE,
                None,
            )
            proxy.connect("g-properties-changed", self._playlist_properties_changed)
            self.playlist_proxy = proxy
        except (GLib.Error, RuntimeError, OSError) as error:
            # Playlists is optional in MPRIS. Track sequence history remains
            # available even when the active player does not implement it.
            LOGGER.debug("MPRIS player %s has no usable Playlists interface: %s", service_name, error)

    def _playlist_properties_changed(self, *_args) -> None:
        self._emit_change()

    def _properties_changed(self, proxy, changed, _invalidated) -> None:
        # Fast path: if the active player changed Metadata/Position/etc. without
        # changing PlaybackStatus, avoid re-scanning all candidate proxies.
        try:
            changed_keys = changed.keys() if changed is not None else ()
        except AttributeError:
            changed_keys = ()
        if proxy is self.proxy and "PlaybackStatus" not in changed_keys:
            self._emit_change()
            return
        self._select_active_player()

    def _emit_change(self) -> None:
        try:
            snapshot = self.snapshot()
        except (GLib.Error, RuntimeError, AttributeError, TypeError, ValueError):
            LOGGER.debug("Could not read the active MPRIS player snapshot", exc_info=True)
            return
        callback_failed = False
        if self.on_change:
            try:
                self.on_change(snapshot)
            except Exception:
                if not self._callback_warning_logged:
                    LOGGER.exception("MPRIS change callback failed")
                callback_failed = True
        for callback in tuple(self._listeners.values()):
            try:
                callback(snapshot)
            except Exception:
                if not self._callback_warning_logged:
                    LOGGER.exception("MPRIS listener failed")
                callback_failed = True
        self._callback_warning_logged = callback_failed

    def add_listener(self, callback) -> int:
        listener_id = self._next_listener_id
        self._next_listener_id += 1
        self._listeners[listener_id] = callback
        try:
            callback(self.snapshot())
        except Exception:
            LOGGER.exception("Initial MPRIS listener callback failed")
        return listener_id

    def remove_listener(self, listener_id: int) -> None:
        self._listeners.pop(listener_id, None)

    def refresh_position(self) -> None:
        if self.proxy is None or not self.name or self.connection is None:
            return
        try:
            self.connection.call(
                self.name,
                PLAYER_PATH,
                "org.freedesktop.DBus.Properties",
                "Get",
                GLib.Variant("(ss)", (PLAYER_INTERFACE, "Position")),
                GLib.VariantType.new("(v)"),
                Gio.DBusCallFlags.NONE,
                1500,
                None,
                self._position_finished,
                None,
            )
        except (GLib.Error, RuntimeError, OSError) as error:
            LOGGER.debug("Could not refresh MPRIS position: %s", error)

    def _position_finished(self, connection, result, _data=None) -> None:
        try:
            value = connection.call_finish(result).unpack()[0]
            while isinstance(value, GLib.Variant):
                value = value.unpack()
            self.position_override = int(value)
            self._emit_change()
        except (GLib.Error, TypeError, ValueError):
            pass

    def snapshot(self) -> dict:
        if self.proxy is None:
            return {"available": False}

        def property_value(variant, default):
            return variant.unpack() if variant is not None else default

        metadata_variant = self.proxy.get_cached_property("Metadata")
        metadata = property_value(metadata_variant, {})
        status_variant = self.proxy.get_cached_property("PlaybackStatus")
        status = property_value(status_variant, "Stopped")
        position_variant = self.proxy.get_cached_property("Position")
        shuffle_variant = self.proxy.get_cached_property("Shuffle")
        loop_variant = self.proxy.get_cached_property("LoopStatus")
        volume_variant = self.proxy.get_cached_property("Volume")
        can_seek_variant = self.proxy.get_cached_property("CanSeek")
        can_go_next_variant = self.proxy.get_cached_property("CanGoNext")
        can_go_prev_variant = self.proxy.get_cached_property("CanGoPrevious")
        can_play_variant = self.proxy.get_cached_property("CanPlay")
        can_pause_variant = self.proxy.get_cached_property("CanPause")
        position = self.position_override
        if position is None:
            position = property_value(position_variant, 0)
        playlist_name = ""
        playlist_proxy = getattr(self, "playlist_proxy", None)
        if playlist_proxy is not None:
            try:
                active_playlist = playlist_proxy.get_cached_property("ActivePlaylist")
                if active_playlist is not None:
                    valid, playlist = active_playlist.unpack()
                    if valid and isinstance(playlist, (tuple, list)) and len(playlist) >= 2:
                        playlist_name = str(playlist[1]).strip()
            except (GLib.Error, RuntimeError, AttributeError, TypeError, ValueError):
                LOGGER.debug("Could not read the active MPRIS playlist", exc_info=True)
        artists = metadata.get("xesam:artist", []) if isinstance(metadata, dict) else []
        if isinstance(artists, str):
            artist_list = [artists] if artists else []
            artist = artists
        else:
            artist_list = [str(value) for value in artists if str(value)]
            artist = ", ".join(artist_list)
        player_id = self.name.removeprefix(MPRIS_PREFIX)
        return {
            "available": True,
            "player": player_id,
            "is_music_source": is_music_source(player_id, metadata),
            "explicit": explicit_content_status(metadata),
            "playlist": playlist_name,
            "title": str(metadata.get("xesam:title", "")),
            "artist": artist,
            "artists": artist_list,
            "album": str(metadata.get("xesam:album", "")),
            "status": str(status),
            "shuffle": bool(property_value(shuffle_variant, False)),
            "loop_status": str(property_value(loop_variant, "None")),
            "volume": float(property_value(volume_variant, 1.0)),
            "art_url": str(metadata.get("mpris:artUrl", "")),
            "track_id": str(metadata.get("mpris:trackid", "")),
            "can_seek": bool(property_value(can_seek_variant, False)),
            "can_go_next": bool(property_value(can_go_next_variant, True)),
            "can_go_previous": bool(property_value(can_go_prev_variant, True)),
            "can_play": bool(property_value(can_play_variant, True)),
            "can_pause": bool(property_value(can_pause_variant, True)),
            "length": int(metadata.get("mpris:length", 0) or 0),
            "position": int(position),
            "progress": min(
                1.0,
                max(0.0, position / int(metadata.get("mpris:length", 0) or 1)),
            ),
        }

    def control(self, method: str) -> None:
        if self.proxy is None or method not in {"Previous", "PlayPause", "Next"}:
            return
        try:
            self.proxy.call(
                method,
                None,
                Gio.DBusCallFlags.NONE,
                3000,
                None,
                self._control_finished,
                None,
            )
        except (GLib.Error, RuntimeError, OSError) as error:
            LOGGER.debug("MPRIS control %s failed: %s", method, error)

    def toggle_shuffle(self) -> None:
        if self.proxy is None:
            return
        self._set_property(
            "Shuffle", GLib.Variant("b", not bool(self.snapshot().get("shuffle")))
        )

    def toggle_repeat(self) -> None:
        if self.proxy is None:
            return
        current = self.snapshot().get("loop_status", "None")
        next_value = "None" if current == "Track" else "Track"
        self._set_property("LoopStatus", GLib.Variant("s", next_value))

    def set_volume(self, value: float) -> None:
        if self.proxy is None:
            return
        self._set_property("Volume", GLib.Variant("d", min(1.0, max(0.0, value))))

    def seek_to(self, position_usec: int) -> bool:
        """Seek through MPRIS SetPosition, falling back to relative Seek."""
        if self.proxy is None:
            return False
        snapshot = self.snapshot()
        if not snapshot.get("can_seek"):
            return False

        target = max(0, int(position_usec))
        current = max(0, int(snapshot.get("position", 0)))
        track_id = snapshot.get("track_id")
        if track_id:
            try:
                self.proxy.call(
                    "SetPosition",
                    GLib.Variant("(ox)", (track_id, target)),
                    Gio.DBusCallFlags.NONE,
                    3000,
                    None,
                    self._set_position_finished,
                    (target, current),
                )
            except (GLib.Error, RuntimeError, OSError) as error:
                LOGGER.debug("MPRIS SetPosition failed: %s", error)
                return False
        else:
            return self._seek_relative(target - current)
        return True

    def _set_position_finished(self, proxy, result, positions) -> None:
        try:
            proxy.call_finish(result)
        except GLib.Error:
            target, current = positions
            self._seek_relative(target - current)
            return
        self.refresh_position()
        GLib.timeout_add(150, self._delayed_refresh_position)

    def _seek_relative(self, offset_usec: int) -> bool:
        if self.proxy is None:
            return False
        try:
            self.proxy.call(
                "Seek",
                GLib.Variant("(x)", (int(offset_usec),)),
                Gio.DBusCallFlags.NONE,
                3000,
                None,
                self._seek_finished,
                None,
            )
        except (GLib.Error, RuntimeError, OSError) as error:
            LOGGER.debug("MPRIS relative seek failed: %s", error)
            return False
        return True

    def _seek_finished(self, proxy, result, _data=None) -> None:
        try:
            proxy.call_finish(result)
        except GLib.Error:
            return
        self.refresh_position()
        GLib.timeout_add(150, self._delayed_refresh_position)

    def _delayed_refresh_position(self) -> bool:
        self.refresh_position()
        return GLib.SOURCE_REMOVE

    def _set_property(self, name: str, value: GLib.Variant) -> None:
        if self.proxy is None or self.connection is None or not self.name:
            return
        try:
            self.connection.call(
                self.name,
                PLAYER_PATH,
                "org.freedesktop.DBus.Properties",
                "Set",
                GLib.Variant("(ssv)", (PLAYER_INTERFACE, name, value)),
                None,
                Gio.DBusCallFlags.NONE,
                3000,
                None,
                self._property_finished,
                None,
            )
        except (GLib.Error, RuntimeError, OSError) as error:
            LOGGER.debug("Could not set MPRIS property %s: %s", name, error)

    @staticmethod
    def _property_finished(connection, result, _data=None) -> None:
        try:
            connection.call_finish(result)
        except GLib.Error:
            pass

    @staticmethod
    def _control_finished(proxy, result, _data=None) -> None:
        try:
            proxy.call_finish(result)
        except GLib.Error:
            pass
