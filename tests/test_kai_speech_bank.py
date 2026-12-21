"""Exact Kai speech bank and offline contextual trigger coverage."""

from datetime import datetime, timedelta
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from kairos_bar.core.kai_personality import (
    KAI_SPEECH_BANK,
    KaiPersonality,
    KaiPersonalityMemory,
)


EXPECTED = (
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


class _Settings:
    def __init__(self, holy_touch=True):
        self.values = {"holy_touch_enabled": holy_touch}

    def get(self, key, default=None):
        return self.values.get(key, default)


class KaiSpeechBankTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "kai" / "personality.json"
        self.now = datetime(2026, 11, 27, 18, 30, tzinfo=ZoneInfo("Africa/Luanda"))
        self.memory = KaiPersonalityMemory(self.path)
        self.personality = KaiPersonality(
            _Settings(), memory=self.memory, now=lambda: self.now
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_bank_has_exactly_the_77_literal_unique_entries(self):
        self.assertEqual(len(KAI_SPEECH_BANK), 77)
        self.assertEqual(KAI_SPEECH_BANK, EXPECTED)
        self.assertEqual(len(set(KAI_SPEECH_BANK)), 77)
        self.assertEqual(KAI_SPEECH_BANK[60], "Que silêncio agradável por aqui.")
        self.assertEqual(KAI_SPEECH_BANK[63], "Quer ouvir uma musiquinha?")
        self.assertEqual(KAI_SPEECH_BANK[67], "Ouvi dizer que gostas muito de [ARTISTA]...")

    def test_opening_bible_module_alone_is_not_reading_or_a_return(self):
        self.memory.update(
            bible_last_read_date=(self.now.date() - timedelta(days=5)).isoformat()
        )
        self.assertEqual(self.personality.on_bible_opened(), ())
        state = self.memory.snapshot()
        self.assertEqual(state["bible_open_count"], 1)
        self.assertEqual(
            state["bible_last_read_date"],
            (self.now.date() - timedelta(days=5)).isoformat(),
        )
        self.assertIsNotNone(self.personality.check_daily_absence())

    def test_explicit_reader_navigation_speaks_from_1_to_10_then_11_to_20(self):
        first = self.personality.on_bible_read()
        self.assertIn(first.body, EXPECTED[:10])
        self.assertIsNone(self.personality.on_bible_read())  # one message per day
        state = self.memory.snapshot()
        self.assertEqual(state["bible_read_count"], 2)
        self.now += timedelta(days=1)
        resumed = self.personality.on_bible_read()
        self.assertIn(resumed.body, EXPECTED[10:20])
        self.assertEqual(resumed.source, "holy_book_return")
        self.assertEqual(self.memory.snapshot()["last_absence_prompt_date"], "")

    def test_absence_uses_actual_read_date_and_lines_21_to_30(self):
        self.memory.update(
            bible_last_read_date=(self.now.date() - timedelta(days=1)).isoformat()
        )
        self.assertEqual(self.personality.check_daily_absence().body, EXPECTED[20])
        self.now += timedelta(days=1)
        self.assertEqual(self.personality.check_daily_absence().body, EXPECTED[21])

        self.now = datetime(2026, 12, 9, 18, 30, tzinfo=ZoneInfo("Africa/Luanda"))
        self.memory.update(
            bible_last_read_date=(self.now.date() - timedelta(days=10)).isoformat(),
            last_weekly_nudge_date="",
        )
        self.assertEqual(self.personality.check_daily_absence().body, EXPECTED[27])
        self.now += timedelta(days=7)
        self.assertEqual(self.personality.check_daily_absence().body, EXPECTED[28])
        self.now += timedelta(days=7)
        self.assertEqual(self.personality.check_daily_absence().body, EXPECTED[29])

    def test_petting_lines_use_31_to_40_without_spiritual_refusal(self):
        confirmed = self.personality.handle_event("petting_confirmed")
        short = self.personality.handle_event("petting_short")
        prolonged = self.personality.handle_event("petting_prolonged")
        for response in (confirmed, short, prolonged):
            self.assertFalse(response.refuse_petting)
            self.assertEqual(response.message.source, "petting")
            self.assertIn(response.message.body, EXPECTED[30:40])
        self.assertNotIn("Bíblia", confirmed.message.body)

    def test_long_return_is_only_emitted_after_24_hours_and_persists(self):
        self.assertIsNone(self.personality.on_application_started())
        self.now += timedelta(hours=23)
        self.assertIsNone(self.personality.on_application_started())
        self.now += timedelta(hours=25)
        message = self.personality.on_application_started()
        self.assertIn(message.body, EXPECTED[40:50])
        self.assertEqual(message.source, "kai_return")
        self.assertIsNone(self.personality.on_application_started())

    def test_long_running_app_detects_return_on_deliberate_kai_interaction(self):
        with patch(
            "kairos_bar.core.kai_personality.time.time",
            side_effect=(100_000.0, 186_401.0, 186_402.0, 186_440.0),
        ):
            self.assertIsNone(self.personality.handle_event(
                "kai_interaction", {"idle_seconds": 120}
            ).message)
            recent = self.personality.handle_event(
                "petting_confirmed", {"idle_seconds": 600}
            )
            self.assertIn(recent.message.body, EXPECTED[30:34])

            self.now += timedelta(days=1, seconds=1)
            returned = self.personality.handle_event(
                "kai_interaction", {"idle_seconds": 24 * 60 * 60 + 1}
            )
            self.assertIn(returned.message.body, EXPECTED[40:50])
            self.assertEqual(returned.message.source, "kai_return")
            following = self.personality.handle_event(
                "petting_confirmed", {"idle_seconds": 24 * 60 * 60 + 2}
            )
            self.assertIn(following.message.body, EXPECTED[30:34])

    def test_manual_drag_seventh_pull_uses_the_approved_line(self):
        for number in range(1, 7):
            response = self.personality.handle_event(
                "manual_drag_completed", {"event_id": f"drag-{number}"}
            )
            self.assertIsNone(response.message)
        response = self.personality.handle_event(
            "manual_drag_completed", {"event_id": "drag-7"}
        )
        self.assertEqual(response.message.body, "Gostas muito, né?")
        self.assertIsNone(response.message.expression)

    def test_spontaneous_music_line_64_is_gated_by_playing_status(self):
        eligible_playing = [61, 62, 63, 65, 66, 67, 69, 70]
        self.memory.update(recent_speech=[
            {"id": f"bank:{number}", "source": "test"}
            for number in eligible_playing
        ])
        self.assertEqual(
            self.personality.check_spontaneous(
                idle_seconds=600, music_status="Playing"
            ).body,
            EXPECTED[60],
        )

        other_memory = KaiPersonalityMemory(Path(self.temp.name) / "other.json")
        other = KaiPersonality(_Settings(), memory=other_memory, now=lambda: self.now)
        other_memory.update(recent_speech=[
            {"id": f"bank:{number}", "source": "test"}
            for number in eligible_playing
        ])
        self.assertEqual(
            other.check_spontaneous(idle_seconds=600, music_status="Stopped").body,
            EXPECTED[63],
        )

    def test_spontaneous_line_68_uses_only_a_recurrent_local_artist(self):
        used = (61, 62, 63, 65, 66, 67, 69, 70)
        self.memory.update(
            recent_speech=[{"id": f"bank:{n}", "source": "test"} for n in used],
            music_history={
                "artists": {"Artist from history": 2},
                "tracks": {},
                "sequence": [],
                "transitions": {},
                "last_track_key": "",
                "last_status": "Stopped",
                "last_played_at": 0,
            },
        )
        message = self.personality.check_spontaneous(
            idle_seconds=600, music_status="Playing"
        )
        self.assertEqual(
            message.body, EXPECTED[67].replace("[ARTISTA]", "Artist from history")
        )
        self.assertNotIn("[ARTISTA]", message.body)

    @staticmethod
    def _snapshot(track_id, title, artist, status="Playing"):
        return {
            "available": True,
            "is_music_source": True,
            "track_id": track_id,
            "title": title,
            "artist": artist,
            "artists": [artist],
            "status": status,
        }

    def test_mpris_history_persists_deduplicates_and_substitutes_real_artist(self):
        with patch(
            "kairos_bar.core.kai_personality.time.time",
            side_effect=(100_000.0, 100_601.0, 101_202.0),
        ):
            first = self.personality.on_media_snapshot(
                self._snapshot("/track/1", "One", "Artist A")
            )
            self.assertEqual(first.body, EXPECTED[76])
            self.assertIsNone(self.personality.on_media_snapshot(
                self._snapshot("/track/1", "One", "Artist A")
            ))
            second = self.personality.on_media_snapshot(
                self._snapshot("/track/2", "Two", "Artist A")
            )
            self.assertEqual(second.body, EXPECTED[70].replace("[ARTISTA]", "Artist A"))
        history = self.memory.snapshot()["music_history"]
        self.assertEqual(history["artists"]["Artist A"], 2)
        self.assertEqual(len(history["sequence"]), 2)

        restored = KaiPersonalityMemory(self.path)
        restored_personality = KaiPersonality(
            _Settings(), memory=restored, now=lambda: self.now
        )
        with patch("kairos_bar.core.kai_personality.time.time", return_value=101_803.0):
            message = restored_personality.on_media_snapshot(
                self._snapshot("/track/3", "Three", "Other Artist")
            )
        self.assertIsNotNone(message)
        self.assertEqual(message.body, EXPECTED[73].replace("[ARTISTA]", "Artist A"))
        self.assertNotIn("[ARTISTA]", message.body)
        self.assertEqual(restored.snapshot()["music_history"]["artists"]["Artist A"], 2)

    def test_single_play_does_not_make_artist_favorite_and_missing_metadata_is_ignored(self):
        self.personality.on_media_snapshot(self._snapshot("/track/1", "One", "Solo"))
        history = self.memory.snapshot()["music_history"]
        self.assertEqual(history["artists"], {"Solo": 1})
        self.assertNotIn(73, self.personality._eligible_music_lines(history, "id:/track/1", ["Solo"]))

        before = len(history["sequence"])
        self.personality.on_media_snapshot({"available": True, "status": "Playing"})
        self.assertEqual(len(self.memory.snapshot()["music_history"]["sequence"]), before)

        no_player_memory = KaiPersonalityMemory(Path(self.temp.name) / "no-player.json")
        no_player = KaiPersonality(_Settings(), memory=no_player_memory, now=lambda: self.now)
        self.assertIsNone(no_player.on_media_snapshot({"available": False}))
        self.assertEqual(no_player_memory.snapshot()["music_history"]["sequence"], [])

    def test_non_music_mpris_metadata_never_becomes_an_artist(self):
        video_memory = KaiPersonalityMemory(Path(self.temp.name) / "video.json")
        video = KaiPersonality(_Settings(), memory=video_memory, now=lambda: self.now)
        snapshot = self._snapshot("/video/1", "A Film", "An Actor")
        snapshot.update({"player": "firefox", "is_music_source": False})
        self.assertIsNone(video.on_media_snapshot(snapshot))
        history = video_memory.snapshot()["music_history"]
        self.assertEqual(history["artists"], {})
        self.assertEqual(history["tracks"], {})
        self.assertEqual(history["sequence"], [])
        self.assertEqual(history["last_status"], "Stopped")

    def test_repeat_track_requires_an_observed_restart(self):
        with patch(
            "kairos_bar.core.kai_personality.time.time",
            side_effect=(100_000.0, 100_601.0),
        ):
            first = self.personality.on_media_snapshot(
                self._snapshot("/track/repeat", "Repeat", "Solo")
            )
            self.assertEqual(first.body, EXPECTED[76])
            self.personality.on_media_snapshot(
                self._snapshot("/track/repeat", "Repeat", "Solo", "Stopped")
            )
            repeated = self.personality.on_media_snapshot(
                self._snapshot("/track/repeat", "Repeat", "Solo")
            )
        self.assertEqual(
            repeated.body, EXPECTED[70].replace("[ARTISTA]", "Solo")
        )
        history = self.memory.snapshot()["music_history"]
        self.assertEqual(history["tracks"]["id:/track/repeat"]["plays"], 2)
        self.assertIn(72, self.personality._eligible_music_lines(
            history, "id:/track/repeat", ["Solo"]
        ))

    def test_repeated_transition_enables_deterministic_prediction_only_with_evidence(self):
        for track_id, title in (
            ("/track/a", "A"), ("/track/b", "B"),
            ("/track/a", "A"), ("/track/b", "B"),
            ("/track/a", "A"),
        ):
            self.personality.on_media_snapshot(
                self._snapshot(track_id, title, "Artist")
            )
        history = self.memory.snapshot()["music_history"]
        self.assertGreaterEqual(
            self.personality._predicted_successor_count(history, "id:/track/a"), 2
        )
        self.assertIn(76, self.personality._eligible_music_lines(
            history, "id:/track/a", ["Artist"]
        ))

    def test_top_artist_and_playlist_lines_require_real_history_or_playlist_data(self):
        snapshot = self._snapshot("/track/one", "One", "Top Artist")
        snapshot["playlist"] = "Actual playlist"
        self.personality.on_media_snapshot(snapshot)
        history = self.memory.snapshot()["music_history"]
        self.assertEqual(history["last_playlist_name"], "Actual playlist")
        self.assertIn(75, self.personality._eligible_music_lines(
            history, "id:/track/one", ["Top Artist"]
        ))
        self.assertNotIn(73, self.personality._eligible_music_lines(
            history, "id:/track/one", ["Top Artist"]
        ))

        history["artists"] = {"Top Artist": 3}
        history["tracks"] = {
            "id:/track/one": {"plays": 2, "title": "One", "artists": ["Top Artist"]},
            "id:/track/two": {"plays": 1, "title": "Two", "artists": ["Top Artist"]},
        }
        history["sequence"] = [
            {"key": "id:/track/one"}, {"key": "id:/track/two"}
        ]
        self.assertIn(73, self.personality._eligible_music_lines(
            history, "id:/track/two", ["Top Artist"]
        ))


if __name__ == "__main__":
    unittest.main()
