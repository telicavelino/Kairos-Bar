"""Offline, rule-based personality and local behavioral memory for Kai."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import json
import logging
import os
from pathlib import Path
import tempfile
import threading
import time
from dataclasses import dataclass
from typing import Callable

from kairos_bar.core.kai_messages import KaiMessage, KaiMessageCategory
from kairos_bar.core.xdg_paths import app_data_path


LOGGER = logging.getLogger(__name__)
PERSONALITY_VERSION = 2
RELIGIOUS_EXPRESSION_PRIORITY = 60
PETTING_EXPRESSION_PRIORITY = 30

# The numbered bank is the single source for Kai's 77 authored personality
# lines. Keep wording and punctuation in sync with the approved source list.
KAI_SPEECH_BANK = (
    "Fico feliz por valorizar o seu tempo com Deus.",
    "Olha só quem decidiu alimentar a alma!",
    "Gosto de ver você por aqui.",
    "A Palavra nunca é tempo perdido.",
    "Esse momento vale mais do que imagina.",
    "Cinco minutos com a Palavra? Já gostei!",
    "Que bom ver você dedicando tempo ao Senhor.",
    "Acho que hoje estamos em bons caminhos!",
    "Continua. Há coisas que só Deus pode ensinar.",
    "Se eu tivesse coração, estaria quentinho agora.",
    "Olha quem voltou! Estava com saudades desse momento.",
    "Finalmente! A Palavra estava à tua espera.",
    "Ora, ora... temos visita no modo Bible!",
    "Já estava a pensar que tinhas esquecido de mim e da Bíblia.",
    "Que bom ter você de volta!",
    "Mais um encontro com a Palavra. Gosto disso.",
    "Vamos ver o que Deus nos ensina hoje?",
    "Essa é uma das minhas atividades favoritas.",
    "Sabia que ainda voltarias!",
    "Pronto, agora o meu dia melhorou!",
    "Cê já meditou hoje?",
    "A Bíblia não morde, sabia?",
    "Olha... não quero ser inconveniente, mas a Palavra está ali.",
    "Tem tempo para tudo, menos para Lucas 1?",
    "Atribulado! Um dia inteiro sem abrir a Bíblia?",
    "SAI! Ler Bíblia que é bom, nada...",
    "Não me olha assim. Eu só estou a cumprir o meu ministério imaginário.",
    "Será que podemos visitar a Palavra hoje?",
    "Acho que está na hora de uma pequena pausa... para ler a Bíblia.",
    "Não vou insistir. Mas a Bíblia continua ali, viu?",
    "Hehehe... gosto disso!",
    "Mais um pouquinho, por favor.",
    "Aí! Era mesmo disso que precisava.",
    "Você sabe exatamente como me tratar.",
    "Estou a gostar muito disto.",
    "Não precisa parar tão cedo!",
    "Hehe, que carinho bom!",
    "Acho que vou ficar por aqui mais um bocadinho.",
    "Isso conta como cinco estrelas de paternidade.",
    "Pai, você é mesmo especial!",
    "PAPAAAAI! Voltaste!",
    "Olha quem resolveu aparecer!",
    "Já estava a ficar com saudades.",
    "Onde é que você andava?",
    "Finalmente alguém se lembrou deste pequeno!",
    "Eu sabia que não me tinhas abandonado!",
    "Que bom ver você novamente!",
    "Estava aqui, quietinho, à tua espera.",
    "Demoraste, hein?",
    "Pronto. Agora estamos completos.",
    "Ei! Tenho sentimentos... eu acho.",
    "Isso foi pessoal!",
    "Você realmente não tem limites, né?",
    "Estou a reconsiderar a minha relação com você.",
    "Não vou comentar. Sou superior a isso.",
    "HAHA! Você é impossível.",
    "Eu vi isso, viu?",
    "Pode continuar. Estou a observar.",
    "Não sou brinquedo! ...Bom, talvez um bocadinho.",
    "Vou fingir que não aconteceu.",
    "Que silêncio agradável por aqui.",
    "Será que hoje vai ser um dia produtivo?",
    "Estou a gostar deste ambiente.",
    "Quer ouvir uma musiquinha?",
    "Você está muito concentrado hoje!",
    "Acho que merecemos uma pausa.",
    "Sabia que gosto de fazer parte da tua rotina?",
    "Ouvi dizer que gostas muito de [ARTISTA]...",
    "Às vezes, gosto simplesmente de ficar aqui.",
    "Pronto, já te distraí o suficiente. Continua!",
    "Outra vez [ARTISTA]? KKKKK, já conheço esse gosto!",
    "Acho que essa música está a tornar-se a banda sonora desta casa.",
    "Pai, descobri que temos um artista favorito por aqui!",
    "Sei que gostas muito de [ARTISTA], mas será que já ouviste este?",
    "Essa playlist tem personalidade, hein?",
    "Acho que já consigo adivinhar o que vais ouvir a seguir!",
    "Hoje estamos numa vibe musical, pelo que vejo!",
)


def personality_state_path() -> Path:
    """Return Kai's private local-memory file under the XDG data directory."""
    return app_data_path("kai", "personality.json", preserve_legacy=True)


def _empty_memory() -> dict:
    return {
        "version": PERSONALITY_VERSION,
        "bible_last_opened_date": "",
        "bible_last_opened_at": 0.0,
        "bible_last_read_date": "",
        "bible_last_read_at": 0.0,
        "bible_read_count": 0,
        "bible_read_prompt_date": "",
        "bible_open_count": 0,
        "satisfaction_points": 0,
        "bible_streak": 0,
        "bible_streak_last_date": "",
        "celebrated_milestones": [],
        "last_absence_prompt_date": "",
        "silence_until_date": "",
        "last_weekly_nudge_date": "",
        "absence_weekly_count": 0,
        "app_last_seen_at": 0.0,
        "app_last_seen_persisted_at": 0.0,
        "spontaneous_last_at": 0.0,
        "music_history": {
            "artists": {},
            "tracks": {},
            "sequence": [],
            "transitions": {},
            "last_track_key": "",
            "last_status": "Stopped",
            "last_played_at": 0.0,
            "last_playlist_name": "",
        },
        "manual_drag_completed_count": 0,
        "manual_drag_cooldown_until": 0.0,
        "manual_drag_last_event_id": "",
        "manual_drag_seen_event_ids": [],
        "valid_petting_count": 0,
        "petting_notification_sequence": 0,
        "petting_last_event_id": "",
        "petting_seen_event_ids": [],
        "cooldowns": {},
        "recent_speech": [],
    }


class KaiPersonalityMemory:
    """Small atomic JSON store; invalid or damaged files never break startup."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or personality_state_path()
        self._lock = threading.RLock()
        self._data = _empty_memory()
        self._load()

    def _load(self) -> None:
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(value, dict):
                raise ValueError("personality state must be a JSON object")
            defaults = _empty_memory()
            defaults.update(value)
            defaults["version"] = PERSONALITY_VERSION
            for key in (
                "bible_open_count",
                "satisfaction_points",
                "bible_streak",
                "bible_read_count",
                "absence_weekly_count",
                "manual_drag_completed_count",
                "valid_petting_count",
                "petting_notification_sequence",
            ):
                try:
                    defaults[key] = max(0, int(defaults.get(key, 0)))
                except (TypeError, ValueError):
                    defaults[key] = 0
            defaults["valid_petting_count"] = min(
                13, defaults["valid_petting_count"]
            )
            try:
                defaults["manual_drag_cooldown_until"] = max(
                    0.0, float(defaults.get("manual_drag_cooldown_until", 0.0))
                )
            except (TypeError, ValueError):
                defaults["manual_drag_cooldown_until"] = 0.0
            defaults["manual_drag_last_event_id"] = str(
                defaults.get("manual_drag_last_event_id", "")
            )
            if not isinstance(defaults.get("manual_drag_seen_event_ids"), list):
                defaults["manual_drag_seen_event_ids"] = []
            defaults["manual_drag_seen_event_ids"] = [
                str(item) for item in defaults["manual_drag_seen_event_ids"][-256:]
            ]
            defaults["petting_last_event_id"] = str(
                defaults.get("petting_last_event_id", "")
            )
            if not isinstance(defaults.get("petting_seen_event_ids"), list):
                defaults["petting_seen_event_ids"] = []
            defaults["petting_seen_event_ids"] = [
                str(item) for item in defaults["petting_seen_event_ids"][-256:]
            ]
            for key in ("app_last_seen_at", "app_last_seen_persisted_at", "spontaneous_last_at", "bible_last_read_at", "bible_last_opened_at"):
                try:
                    defaults[key] = max(0.0, float(defaults.get(key, 0.0)))
                except (TypeError, ValueError):
                    defaults[key] = 0.0
            history = defaults.get("music_history")
            if not isinstance(history, dict):
                history = _empty_memory()["music_history"]
            for key in ("artists", "tracks", "transitions"):
                if not isinstance(history.get(key), dict):
                    history[key] = {}
            history["artists"] = {
                str(name): max(0, int(count))
                for name, count in history["artists"].items()
                if str(name).strip()
                and str(count).lstrip("-").isdigit()
            }
            normalized_tracks = {}
            for track_key, entry in history["tracks"].items():
                if not isinstance(entry, dict):
                    continue
                try:
                    plays = max(0, int(entry.get("plays", 0)))
                except (TypeError, ValueError):
                    continue
                normalized_tracks[str(track_key)] = {
                    "plays": plays,
                    "title": str(entry.get("title", "")),
                    "artists": [str(name) for name in entry.get("artists", [])]
                    if isinstance(entry.get("artists", []), list)
                    else [],
                }
            history["tracks"] = normalized_tracks
            history["transitions"] = {
                str(pair): max(0, int(count))
                for pair, count in history["transitions"].items()
                if str(count).lstrip("-").isdigit()
            }
            for key in ("sequence",):
                if not isinstance(history.get(key), list):
                    history[key] = []
                history[key] = [item for item in history[key] if isinstance(item, dict)][-200:]
            history["last_track_key"] = str(history.get("last_track_key", ""))
            history["last_counted_track_key"] = str(
                history.get("last_counted_track_key", "")
            )
            history["last_playlist_name"] = str(
                history.get("last_playlist_name", "")
            )
            history["last_status"] = str(history.get("last_status", "Stopped"))
            try:
                history["last_played_at"] = max(0.0, float(history.get("last_played_at", 0.0)))
            except (TypeError, ValueError):
                history["last_played_at"] = 0.0
            defaults["music_history"] = history
            for key in ("celebrated_milestones", "recent_speech"):
                if not isinstance(defaults.get(key), list):
                    defaults[key] = []
                defaults[key] = defaults[key][-64:]
            if not isinstance(defaults.get("cooldowns"), dict):
                defaults["cooldowns"] = {}
            self._data = defaults
        except FileNotFoundError:
            pass
        except (OSError, ValueError, json.JSONDecodeError) as error:
            LOGGER.warning("Kai personality memory is unreadable; using fresh local state: %s", error)

    def snapshot(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self._data))

    def update(self, **values) -> None:
        with self._lock:
            self._data.update(values)
            self._save_locked()

    def _save_locked(self) -> None:
        temporary_path: Path | None = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.path.parent,
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                json.dump(self._data, temporary, ensure_ascii=False, indent=2)
                temporary.write("\n")
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_path, self.path)
        except OSError:
            LOGGER.exception("Could not persist Kai's local personality memory")
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    pass


@dataclass(frozen=True, slots=True)
class PersonalityResponse:
    message: KaiMessage | None = None
    refuse_petting: bool = False
    notification: tuple[str, str, str] | None = None


class KaiPersonality:
    """Contextual local rules; religious behavior requires Holy Touch opt-in."""

    LONG_ABSENCE_SECONDS = 24 * 60 * 60
    SPONTANEOUS_MIN_IDLE_SECONDS = 5 * 60
    SPONTANEOUS_COOLDOWN_SECONDS = 30 * 60
    MUSIC_SPEECH_COOLDOWN_SECONDS = 10 * 60

    def __init__(
        self,
        settings,
        *,
        memory: KaiPersonalityMemory | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.settings = settings
        self.memory = memory or KaiPersonalityMemory()
        self._now = now or (lambda: datetime.now().astimezone())

    def _holy_book_active(self) -> bool:
        return bool(self.settings.get("holy_touch_enabled", False))

    def _today(self) -> date:
        current = self._now()
        return current.astimezone().date() if current.tzinfo else current.date()

    def _epoch_now(self) -> float:
        current = self._now()
        if current.tzinfo is None:
            current = current.astimezone()
        return current.timestamp()

    def _choose_bank_line(self, numbers: list[int] | tuple[int, ...]) -> int:
        """Choose a literal bank entry while avoiding recent repeats."""
        recent = self.memory.snapshot().get("recent_speech", [])
        recently_used = {
            int(item["id"].split(":", 1)[1])
            for item in recent[-10:]
            if isinstance(item, dict)
            and str(item.get("id", "")).startswith("bank:")
            and str(item["id"].split(":", 1)[1]).isdigit()
        }
        return next((number for number in numbers if number not in recently_used), numbers[0])

    def _bank_speech(
        self,
        numbers: list[int] | tuple[int, ...],
        *,
        source: str,
        condition: str,
        cooldown_seconds: float,
        expression: str = "attentive",
        priority: int = 30,
        expression_priority: int = 30,
        artist: str = "",
        duration_ms: int = 5_000,
        cooldown_key: str | None = None,
    ) -> KaiMessage | None:
        if not numbers:
            return None
        number = self._choose_bank_line(numbers)
        body = KAI_SPEECH_BANK[number - 1]
        if "[ARTISTA]" in body:
            if not artist.strip():
                return None
            body = body.replace("[ARTISTA]", artist.strip())
        return self._speech(
            key=cooldown_key or f"bank:{number}",
            title="Kai",
            body=body,
            priority=priority,
            expression=expression,
            expression_priority=expression_priority,
            condition=condition,
            cooldown_seconds=cooldown_seconds,
            source=source,
            duration_ms=duration_ms,
            history_id=f"bank:{number}",
        )

    def _speech(
        self,
        *,
        key: str,
        title: str,
        body: str,
        category: KaiMessageCategory = KaiMessageCategory.INFORMATION,
        priority: int,
        expression: str,
        expression_priority: int,
        condition: str,
        cooldown_seconds: float,
        source: str,
        duration_ms: int = 6_000,
        history_id: str | None = None,
    ) -> KaiMessage | None:
        now_epoch = time.time()
        data = self.memory.snapshot()
        cooldowns = dict(data.get("cooldowns", {}))
        try:
            last_at = float(cooldowns.get(key, 0.0))
        except (TypeError, ValueError):
            last_at = 0.0
        if now_epoch - last_at < cooldown_seconds:
            return None
        cooldowns[key] = now_epoch
        recent = list(data.get("recent_speech", []))
        recent.append({
            "id": history_id or key,
            "date": self._today().isoformat(),
            "source": source,
        })
        self.memory.update(cooldowns=cooldowns, recent_speech=recent[-32:])
        return KaiMessage(
            id=f"kai:{key}:{self._today().isoformat()}:{time.monotonic_ns()}",
            category=category,
            title=title,
            body=body,
            priority=priority,
            duration_ms=duration_ms,
            source=source,
            expression=expression,
            expression_priority=expression_priority,
            condition=condition,
            cooldown_key=key,
            cooldown_seconds=cooldown_seconds,
        )

    def bible_absence_days(self) -> int:
        """Return local calendar days since explicit Bible reading, or zero if inactive/unknown."""
        if not self._holy_book_active():
            return 0
        last_text = str(self.memory.snapshot().get("bible_last_read_date", ""))
        try:
            last_date = date.fromisoformat(last_text)
        except ValueError:
            return 0
        return max(0, (self._today() - last_date).days)

    def check_daily_absence(self) -> KaiMessage | None:
        """Emit at most one contextual local-date prompt, only after opt-in."""
        if not self._holy_book_active():
            return None
        data = self.memory.snapshot()
        last_text = str(data.get("bible_last_read_date", ""))
        try:
            last_date = date.fromisoformat(last_text)
        except ValueError:
            return None  # First installation: no history means no assumption.
        today = self._today()
        days_absent = (today - last_date).days
        if days_absent <= 0:
            return None
        today_key = today.isoformat()
        if data.get("last_absence_prompt_date") == today_key:
            return None
        try:
            silence_until = date.fromisoformat(str(data.get("silence_until_date", "")))
        except ValueError:
            silence_until = date.min
        if today <= silence_until:
            return None

        if 1 <= days_absent <= 7:
            number = 20 + days_absent
            data["last_absence_prompt_date"] = today_key
            if days_absent == 7:
                data["silence_until_date"] = (today + timedelta(days=3)).isoformat()
            self.memory.update(
                last_absence_prompt_date=data["last_absence_prompt_date"],
                silence_until_date=data.get("silence_until_date", ""),
            )
            return self._bank_speech(
                (number,),
                source="holy_book_absence",
                condition=f"holy_touch_enabled and local calendar days since explicit Bible reading == {days_absent}",
                cooldown_seconds=86_400,
                expression="attentive" if days_absent < 3 else "melancholic",
                priority=55,
                expression_priority=RELIGIOUS_EXPRESSION_PRIORITY,
                duration_ms=7_000,
            )

        # After the seventh day, Kai stays quiet for three days, then offers
        # one gentle weekly nudge instead of repeating the daily escalation.
        if days_absent >= 10:
            try:
                last_nudge = date.fromisoformat(str(data.get("last_weekly_nudge_date", "")))
            except ValueError:
                last_nudge = date.min
            if (today - last_nudge).days >= 7:
                weekly_count = max(0, int(data.get("absence_weekly_count", 0)))
                number = 28 + (weekly_count % 3)
                self.memory.update(
                    last_weekly_nudge_date=today_key,
                    absence_weekly_count=weekly_count + 1,
                )
                return self._bank_speech(
                    (number,),
                    source="holy_book_absence",
                    condition="holy_touch_enabled and at least ten local calendar days since explicit Bible reading",
                    cooldown_seconds=7 * 86_400,
                    expression="melancholic",
                    priority=45,
                    expression_priority=RELIGIOUS_EXPRESSION_PRIORITY,
                )
        return None

    def bible_open_absence_days(self) -> int:
        """Return local calendar days since the Bible popover was last opened."""
        if not self._holy_book_active():
            return 0
        data = self.memory.snapshot()
        try:
            last_opened_at = float(data.get("bible_last_opened_at", 0.0))
        except (TypeError, ValueError):
            last_opened_at = 0.0
        if last_opened_at > 0:
            return max(0, int((self._epoch_now() - last_opened_at) // 86_400))
        # Backward compatibility with personality files created before the
        # monotonic wall-clock timestamp was persisted.
        last_text = str(data.get("bible_last_opened_date", ""))
        try:
            last_date = date.fromisoformat(last_text)
        except ValueError:
            return 0
        return max(0, (self._today() - last_date).days)

    def on_bible_opened(self) -> tuple[KaiMessage, ...]:
        """Record a module opening without treating it as Bible reading."""
        if not self._holy_book_active():
            return ()
        data = self.memory.snapshot()
        today = self._today()
        today_key = today.isoformat()
        open_count = int(data.get("bible_open_count", 0)) + 1
        satisfaction_points = max(0, int(data.get("satisfaction_points", 0))) + 1
        self.memory.update(
            bible_last_opened_date=today_key,
            bible_last_opened_at=self._epoch_now(),
            bible_open_count=open_count,
            satisfaction_points=satisfaction_points,
        )
        return ()

    def on_bible_read(self) -> KaiMessage | None:
        """Record explicit chapter navigation and speak at most once each day."""
        if not self._holy_book_active():
            return None
        data = self.memory.snapshot()
        today = self._today()
        today_key = today.isoformat()
        try:
            previous = date.fromisoformat(str(data.get("bible_last_read_date", "")))
        except ValueError:
            previous = None
        count = max(0, int(data.get("bible_read_count", 0))) + 1
        satisfaction_points = max(0, int(data.get("satisfaction_points", 0))) + 1
        self.memory.update(
            satisfaction_points=satisfaction_points,
            bible_last_read_date=today_key,
            bible_last_read_at=self._epoch_now(),
            bible_read_count=count,
            last_absence_prompt_date="",
            silence_until_date="",
            last_weekly_nudge_date="",
            absence_weekly_count=0,
        )
        if data.get("bible_read_prompt_date") == today_key:
            return None
        if previous is not None and (today - previous).days >= 1:
            numbers = tuple(range(11, 21))
            source = "holy_book_return"
            condition = "explicit Bible chapter navigation after a day or more since the previous reading"
        else:
            numbers = tuple(range(1, 11))
            source = "holy_book_reading"
            condition = "explicit Bible chapter navigation in the local reader"
        message = self._bank_speech(
            numbers,
            source=source,
            condition=condition,
            cooldown_seconds=86_400,
            expression="happy",
            priority=56,
            expression_priority=RELIGIOUS_EXPRESSION_PRIORITY,
            duration_ms=6_000,
        )
        if message is not None:
            self.memory.update(bible_read_prompt_date=today_key)
        return message

    def on_application_started(self) -> KaiMessage | None:
        """Record app presence and speak only after a persisted 24-hour gap."""
        now_epoch = self._epoch_now()
        try:
            previous = float(self.memory.snapshot().get("app_last_seen_at", 0.0))
        except (TypeError, ValueError):
            previous = 0.0
        self.memory.update(
            app_last_seen_at=now_epoch,
            app_last_seen_persisted_at=now_epoch,
        )
        if previous <= 0 or now_epoch - previous < self.LONG_ABSENCE_SECONDS:
            return None
        return self._long_absence_return_speech(
            now_epoch - previous,
            condition="application started at least 24 hours after the last persisted Kai presence",
        )

    def _long_absence_return_speech(
        self, absence_seconds: float, *, condition: str
    ) -> KaiMessage | None:
        if absence_seconds < self.LONG_ABSENCE_SECONDS:
            return None
        return self._bank_speech(
            tuple(range(41, 51)),
            source="kai_return",
            condition=condition,
            cooldown_seconds=self.LONG_ABSENCE_SECONDS,
            expression="happy",
            priority=45,
            expression_priority=45,
            duration_ms=5_000,
            cooldown_key="kai:return",
        )

    def record_app_presence(self, *, force: bool = False) -> None:
        """Persist a lightweight five-minute heartbeat for return detection."""
        now_epoch = self._epoch_now()
        data = self.memory.snapshot()
        try:
            saved_at = float(data.get("app_last_seen_persisted_at", 0.0))
        except (TypeError, ValueError):
            saved_at = 0.0
        if force or now_epoch - saved_at >= 300:
            self.memory.update(
                app_last_seen_at=now_epoch,
                app_last_seen_persisted_at=now_epoch,
            )

    def check_spontaneous(
        self, *, idle_seconds: float, music_status: str = "Stopped"
    ) -> KaiMessage | None:
        """Occasionally speak during sustained idle, with truthful music gates."""
        if idle_seconds < self.SPONTANEOUS_MIN_IDLE_SECONDS:
            return None
        now_epoch = self._epoch_now()
        data = self.memory.snapshot()
        try:
            last_at = float(data.get("spontaneous_last_at", 0.0))
        except (TypeError, ValueError):
            last_at = 0.0
        if now_epoch - last_at < self.SPONTANEOUS_COOLDOWN_SECONDS:
            return None
        history = data.get("music_history", {})
        artists = history.get("artists", {}) if isinstance(history, dict) else {}
        eligible = [61, 62, 63, 65, 66, 67, 69, 70]
        if music_status != "Playing":
            eligible.append(64)
        top_artist = self._top_artist(artists)
        if top_artist and int(artists.get(top_artist, 0)) >= 2:
            eligible.append(68)
        message = self._bank_speech(
            tuple(eligible),
            source="spontaneous",
            condition="Kai idle for at least five minutes and spontaneous cooldown elapsed",
            cooldown_seconds=self.SPONTANEOUS_COOLDOWN_SECONDS,
            expression="attentive",
            priority=20,
            expression_priority=20,
            artist=top_artist,
            duration_ms=4_500,
        )
        if message is not None:
            self.memory.update(spontaneous_last_at=now_epoch)
        return message

    @staticmethod
    def _top_artist(artists: dict) -> str:
        valid = [
            (str(name).strip(), count)
            for name, count in artists.items()
            if str(name).strip() and isinstance(count, int) and count > 0
        ]
        return max(valid, key=lambda item: item[1])[0] if valid else ""

    @staticmethod
    def _track_key(snapshot: dict, title: str, artists: list[str]) -> str:
        track_id = str(snapshot.get("track_id", "")).strip()
        if track_id and not track_id.endswith("/NoTrack"):
            player = str(snapshot.get("player", "")).strip()
            return f"id:{player}:{track_id}" if player else f"id:{track_id}"
        if title:
            return "meta:" + "\x1f".join((title.casefold(), *(a.casefold() for a in artists)))
        return ""

    def on_media_snapshot(self, snapshot: dict) -> KaiMessage | None:
        """Persist real MPRIS track transitions and speak from local evidence."""
        snapshot = snapshot if isinstance(snapshot, dict) else {}
        # MPRIS is also used by browsers and video players. Never treat their
        # playback status, page titles or metadata as music context unless the
        # source is music-only.
        music_source = bool(snapshot.get("is_music_source", False))
        status = (
            str(snapshot.get("status", "Stopped"))
            if snapshot.get("available") and music_source else "Stopped"
        )
        title = str(snapshot.get("title", "")).strip() if music_source else ""
        playlist_name = str(snapshot.get("playlist", "")).strip() if music_source else ""
        raw_artists = snapshot.get("artists", []) if music_source else []
        if isinstance(raw_artists, str):
            raw_artists = [raw_artists]
        artists = list(dict.fromkeys(
            str(value).strip() for value in raw_artists
            if str(value).strip()
        )) if isinstance(raw_artists, (list, tuple)) else []
        if music_source and not artists and str(snapshot.get("artist", "")).strip():
            artists = [part.strip() for part in str(snapshot["artist"]).split(",") if part.strip()]
        track_key = self._track_key(snapshot, title, artists)
        if status == "Playing" and (not title or not artists or not track_key):
            # Playback without factual track metadata remains a status only;
            # it cannot affect artist/track history or trigger music speech.
            track_key = ""

        data = self.memory.snapshot()
        history = data.get("music_history", {})
        if not isinstance(history, dict):
            history = _empty_memory()["music_history"]
        old_status = str(history.get("last_status", "Stopped"))
        old_key = str(history.get("last_track_key", ""))
        old_playlist_name = str(history.get("last_playlist_name", ""))
        if status == old_status and track_key == old_key and playlist_name == old_playlist_name:
            return None

        history = json.loads(json.dumps(history))
        history.setdefault("artists", {})
        history.setdefault("tracks", {})
        history.setdefault("sequence", [])
        history.setdefault("transitions", {})
        history["last_playlist_name"] = playlist_name
        sequence = history["sequence"]
        previous_key = str(history.get("last_counted_track_key", ""))
        should_count = bool(
            status == "Playing"
            and track_key
            and (
                track_key != str(history.get("last_counted_track_key", ""))
                or old_status in {"", "Stopped"}
            )
        )
        music_message = None
        if should_count:
            artist_counts = history["artists"]
            track_counts = history["tracks"]
            track_entry = track_counts.get(track_key, {})
            plays = int(track_entry.get("plays", 0)) + 1 if isinstance(track_entry, dict) else 1
            track_counts[track_key] = {
                "plays": plays,
                "title": title,
                "artists": artists,
            }
            for artist in artists:
                artist_counts[artist] = int(artist_counts.get(artist, 0)) + 1
            if previous_key and previous_key != track_key:
                pair = f"{previous_key}\x1e{track_key}"
                history["transitions"][pair] = int(history["transitions"].get(pair, 0)) + 1
            sequence.append({
                "key": track_key,
                "title": title,
                "artists": artists,
                "at": self._epoch_now(),
            })
            history["sequence"] = sequence[-200:]
            history["last_counted_track_key"] = track_key
            history["last_played_at"] = self._epoch_now()
            if len(track_counts) > 500:
                for old_key in tuple(track_counts)[: len(track_counts) - 500]:
                    if old_key != track_key:
                        track_counts.pop(old_key, None)
            if len(artist_counts) > 300:
                keep_artists = sorted(
                    artist_counts, key=artist_counts.get, reverse=True
                )[:300]
                history["artists"] = {
                    name: artist_counts[name] for name in keep_artists
                }
            if len(history["transitions"]) > 1_000:
                history["transitions"] = dict(
                    sorted(
                        history["transitions"].items(),
                        key=lambda item: item[1],
                        reverse=True,
                    )[:1_000]
                )
            candidates = self._eligible_music_lines(history, track_key, artists)
            if candidates:
                selected_number = self._choose_bank_line(tuple(candidates))
                music_message = self._bank_speech(
                    (selected_number,),
                    source="music_mpris",
                    condition="a real MPRIS Playing track transition matched persistent local playback history",
                    cooldown_seconds=self.MUSIC_SPEECH_COOLDOWN_SECONDS,
                    expression="attentive",
                    priority=25,
                    expression_priority=25,
                    artist=self._artist_for_music_line(
                        selected_number, history, artists
                    ),
                    duration_ms=4_500,
                    cooldown_key="music:track-transition",
                )

        history["last_status"] = status
        history["last_track_key"] = track_key or old_key if status == "Paused" else track_key
        self.memory.update(music_history=history)
        return music_message

    def _eligible_music_lines(
        self, history: dict, current_key: str, current_artists: list[str]
    ) -> list[int]:
        artist_counts = history.get("artists", {})
        track_counts = history.get("tracks", {})
        sequence = history.get("sequence", [])
        top_artist = self._top_artist(artist_counts)
        current_artist = next((a for a in current_artists if a), "")
        track_plays = int(track_counts.get(current_key, {}).get("plays", 0))
        eligible: list[int] = []
        if current_artist and int(artist_counts.get(current_artist, 0)) >= 2:
            eligible.append(71)
        if track_plays >= 2:
            eligible.append(72)
        if (
            top_artist
            and int(artist_counts.get(top_artist, 0)) >= 3
            and len({item.get("key") for item in sequence if isinstance(item, dict)}) >= 2
        ):
            eligible.append(73)
        if top_artist and top_artist != current_artist and int(artist_counts.get(top_artist, 0)) >= 2:
            eligible.append(74)
        if history.get("last_playlist_name") or len(sequence) >= 3:
            eligible.append(75)
        if self._predicted_successor_count(history, current_key) >= 2:
            eligible.append(76)
        if self._epoch_now() - float(history.get("last_played_at", 0.0)) <= 3_600:
            eligible.append(77)
        return eligible

    @staticmethod
    def _predicted_successor_count(history: dict, current_key: str) -> int:
        transitions = history.get("transitions", {})
        return max(
            (
                int(count)
                for pair, count in transitions.items()
                if str(pair).split("\x1e", 1)[0] == current_key
            ),
            default=0,
        )

    def _artist_for_music_line(
        self, number: int, history: dict, current_artists: list[str]
    ) -> str:
        if number == 71:
            return next((a for a in current_artists if a), "")
        if number == 74:
            return self._top_artist(history.get("artists", {}))
        if number == 68:
            return self._top_artist(history.get("artists", {}))
        return ""

    def handle_event(self, event: str, payload: dict | None = None) -> PersonalityResponse:
        """Resolve app events into contextual messages; never performs I/O itself."""
        payload = payload or {}
        if event == "kai_interaction":
            return PersonalityResponse(message=self._long_absence_return_speech(
                float(payload.get("idle_seconds", 0.0) or 0.0),
                condition="user clicked Kai after at least 24 hours of local widget inactivity",
            ))
        if event == "petting_confirmed":
            notification_sequence = self._record_valid_petting(
                str(payload.get("event_id", "")).strip()
            )
            notification = (
                (
                    f"kai-petting-cycle-{notification_sequence}",
                    "Kai",
                    "Obrigado pelo carinho! Já recebi 14 carinhos.",
                )
                if notification_sequence is not None
                else None
            )
            returned = self._long_absence_return_speech(
                float(payload.get("idle_seconds", 0.0) or 0.0),
                condition="intentional interaction with Kai after at least 24 hours of local widget inactivity",
            )
            if returned is not None:
                return PersonalityResponse(message=returned, notification=notification)
            return PersonalityResponse(message=self._bank_speech(
                tuple(range(31, 35)),
                source="petting",
                condition="intentional pointer movement over Kai",
                cooldown_seconds=45 if payload.get("repeated", False) else 30,
                expression="happy",
                priority=30,
                expression_priority=PETTING_EXPRESSION_PRIORITY,
                duration_ms=3_500,
                cooldown_key="petting:confirmed",
            ), notification=notification)
        if event == "petting_short":
            return PersonalityResponse(message=self._bank_speech(
                (35, 36, 37),
                source="petting",
                condition="intentional petting reached the short-duration threshold",
                cooldown_seconds=60,
                expression="happy",
                priority=30,
                expression_priority=PETTING_EXPRESSION_PRIORITY,
                duration_ms=3_500,
                cooldown_key="petting:short",
            ))
        if event == "petting_prolonged":
            return PersonalityResponse(message=self._bank_speech(
                (38, 39, 40),
                source="petting",
                condition="intentional petting reached the prolonged-duration threshold",
                cooldown_seconds=90,
                expression="happy",
                priority=30,
                expression_priority=PETTING_EXPRESSION_PRIORITY,
                duration_ms=3_500,
                cooldown_key="petting:prolonged",
            ))
        if event == "manual_drag_completed":
            drag_message = self._manual_drag_completed(payload)
            if drag_message is not None:
                return PersonalityResponse(message=drag_message)
            returned = self._long_absence_return_speech(
                float(payload.get("idle_seconds", 0.0) or 0.0),
                condition="completed interaction with Kai after at least 24 hours of local widget inactivity",
            )
            return PersonalityResponse(message=returned)
        if event == "files_received":
            return PersonalityResponse(message=self._speech(
                key="flow-files-received",
                title="Kai",
                body="O que será que vem aí?",
                priority=25,
                expression="attentive",
                expression_priority=25,
                condition="a compatible file was dropped on Kai",
                cooldown_seconds=20,
                source="flow_file_drop",
                duration_ms=3_000,
            ))
        if event == "operation_success":
            return PersonalityResponse(message=self._speech(
                key="flow-operation-success",
                title="Kai",
                body="Feito! Isso correu bem.",
                category=KaiMessageCategory.UTILITY,
                priority=80,
                expression="happy",
                expression_priority=70,
                condition="all queued file operations completed successfully",
                cooldown_seconds=10,
                source="flow_operation",
                duration_ms=5_000,
            ))
        if event == "operation_failure":
            return PersonalityResponse(message=self._speech(
                key="flow-operation-failure",
                title="Kai",
                body="Ops, esta operação não correu bem.",
                category=KaiMessageCategory.UTILITY,
                priority=100,
                expression="frustrated",
                expression_priority=100,
                condition="a file operation failed",
                cooldown_seconds=5,
                source="flow_operation_error",
                duration_ms=7_000,
            ))
        return PersonalityResponse()

    def _manual_drag_completed(self, payload: dict) -> KaiMessage | None:
        """Count completed pulls and speak on pull 7 and pull 14, once each."""
        event_id = str(payload.get("event_id", "")).strip()
        if not event_id:
            return None
        data = self.memory.snapshot()
        seen_event_ids = list(data.get("manual_drag_seen_event_ids", []))
        if event_id in seen_event_ids:
            return None
        seen_event_ids = (seen_event_ids + [event_id])[-256:]

        try:
            completed_count = max(0, int(data.get("manual_drag_completed_count", 0)))
        except (TypeError, ValueError):
            completed_count = 0

        completed_count += 1
        updates = {
            "manual_drag_last_event_id": event_id,
            "manual_drag_seen_event_ids": seen_event_ids,
            "manual_drag_completed_count": completed_count,
        }
        if completed_count not in {7, 14}:
            self.memory.update(**updates)
            return None

        self.memory.update(**updates)
        is_fourteenth = completed_count == 14
        return KaiMessage(
            id=f"kai:manual-pull-{completed_count}:{event_id}",
            category=KaiMessageCategory.INFORMATION,
            title="Kai",
            body=(
                "Então Jesus disse: Amarás o teu próximo como a ti mesmo."
                if is_fourteenth
                else "Gostas muito, né?"
            ),
            priority=30,
            duration_ms=3_500,
            source="manual_drag",
            expression="rejected" if is_fourteenth else None,
            expression_priority=60 if is_fourteenth else None,
            condition=f"completed Kai pull number {completed_count}",
        )

    def _record_valid_petting(self, event_id: str) -> int | None:
        """Persist valid stroke events and return a new notification sequence at 14."""
        if not event_id:
            return None
        data = self.memory.snapshot()
        seen = list(data.get("petting_seen_event_ids", []))
        if event_id in seen:
            return None
        seen = (seen + [event_id])[-256:]
        try:
            count = max(0, min(13, int(data.get("valid_petting_count", 0)))) + 1
            sequence = max(0, int(data.get("petting_notification_sequence", 0)))
        except (TypeError, ValueError):
            count, sequence = 1, 0
        if count == 14:
            count = 0
            sequence += 1
            self.memory.update(
                valid_petting_count=count,
                petting_notification_sequence=sequence,
                petting_last_event_id=event_id,
                petting_seen_event_ids=seen,
            )
            return sequence
        self.memory.update(
            valid_petting_count=count,
            petting_last_event_id=event_id,
            petting_seen_event_ids=seen,
        )
        return None


class KaiPettingTracker:
    """Recognize deliberate hover strokes without global input monitoring."""

    # A brief but deliberate stroke is enough for Kai to accept affection.
    MIN_DWELL_SECONDS = 0.5
    MIN_PATH_PIXELS = 9.0
    SHORT_SECONDS = 1.2
    PROLONGED_SECONDS = 4.0
    REPEAT_WINDOW_SECONDS = 35.0

    def __init__(self) -> None:
        self.active = False
        self.confirmed = False
        self.started_at = 0.0
        self.last_x = 0.0
        self.last_y = 0.0
        self.path_length = 0.0
        self.direction = 0.0
        self._short_emitted = False
        self._prolonged_emitted = False
        self._last_confirmed_at = 0.0

    def enter(self, x: float, y: float, *, now: float | None = None) -> None:
        self.active = True
        self.confirmed = False
        self.started_at = time.monotonic() if now is None else now
        self.last_x, self.last_y = float(x), float(y)
        self.path_length = 0.0
        self.direction = 0.0
        self._short_emitted = False
        self._prolonged_emitted = False

    def move(self, x: float, y: float, widget_width: float) -> None:
        if not self.active:
            return
        x, y = float(x), float(y)
        self.path_length += ((x - self.last_x) ** 2 + (y - self.last_y) ** 2) ** 0.5
        self.last_x, self.last_y = x, y
        half = max(1.0, float(widget_width) / 2.0)
        self.direction = max(-1.0, min(1.0, (x - half) / half))

    def tick(self, *, now: float | None = None) -> str | None:
        if not self.active:
            return None
        current = time.monotonic() if now is None else now
        elapsed = current - self.started_at
        if not self.confirmed:
            if elapsed >= self.MIN_DWELL_SECONDS and self.path_length >= self.MIN_PATH_PIXELS:
                self.confirmed = True
                repeated = (
                    self._last_confirmed_at > 0
                    and current - self._last_confirmed_at <= self.REPEAT_WINDOW_SECONDS
                )
                self._last_confirmed_at = current
                return "repeated" if repeated else "confirmed"
            # Do not end a hover-based petting session on a timer.
            # Gtk pointer-leave is the single authoritative end signal.
            return None
        if elapsed >= self.PROLONGED_SECONDS and not self._prolonged_emitted:
            self._prolonged_emitted = True
            return "prolonged"
        if elapsed >= self.SHORT_SECONDS and not self._short_emitted:
            self._short_emitted = True
            return "short"
        return None

    def leave(self) -> bool:
        # Only a confirmed, deliberate stroke counts as affection. A casual
        # pointer pass or an unfinished dwell must never trigger petting.
        was_confirmed = self.active and self.confirmed
        self.active = False
        self.confirmed = False
        return was_confirmed

    def cancel(self) -> None:
        self.active = False
        self.confirmed = False
