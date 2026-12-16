"""Testy czystych funkcji audio_tools.py (podział na kwestie, filtr widm) — bez modeli i karty graficznej."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
np = pytest.importorskip("numpy")
sys.argv = sys.argv[:1]
import audio_tools as a                      # noqa: E402


def words(text, step=0.35):
    return [a.Word(" " + w, i * step, i * step + 0.3) for i, w in enumerate(text.split())]


def test_split_segment_prefers_sentence_end():
    text = ("Я не знаю, что тут происходит. Но мы должны срочно уехать отсюда, пока они не вернулись "
            "и не нашли нас всех здесь, понимаешь?")
    cues = a.split_segment(words(text))
    assert cues[0][2] == "Я не знаю, что тут происходит."
    assert all(len(c[2]) <= a.MAX_CUE_CHARS for c in cues)
    assert all(len(c[2].split()) >= 2 for c in cues)          # bez jednowyrazowych resztek


def test_split_segment_long_pause():
    ws = words("Раз два три") + [a.Word(" четыре", 5.0, 5.3)]
    assert [c[2] for c in a.split_segment(ws)] == ["Раз два три", "четыре"]


def test_drop_hallucinations():
    cues = [(0, 1, "Привет, как дела?", 0.9), (1, 2, "Субтитры сделал DimaTorzok", 0.9),
            (2, 3, "Да.", 0.9), (3, 4, "Да.", 0.9), (4, 5, "Да.", 0.9),
            (5, 6, "Я не знаю, что делать дальше", 0.9), (6, 7, "Я не знаю, что делать дальше", 0.9),
            (7, 8, "Я не знаю, что делать дальше", 0.9), (8, 9, "Thanks for watching!", 0.9), (9, 10, "шум", 0.1)]
    out, dropped = a.drop_hallucinations(cues)
    assert dropped == 4
    assert [c[2] for c in out].count("Да.") == 3                 # krótkie powtórki to dialog


def test_finish_cues_timing():
    out = a.finish_cues([(0, 1, "Да.", None), (1.1, 1.3, "Нет.", None), (5, 5.2, "Ага?", None), (5.3, 6, "Конечно.", None)])
    assert out[0][2] == "Да. Нет."                               # sklejone okruchy
    assert out[1][2] == "Ага?" and out[2][2] == "Конечно."        # po pytaniu bez sklejania
    assert out[1][1] <= out[2][0] - a.CUE_GAP + 1e-6             # przerwa przed następną kwestią


def test_dialog_merge():
    cues = [(0, 1, "Ты где?", None), (1.2, 2, "Дома.", None), (5, 6, "Иду.", None)]
    out, spk = a.dialog_merge(cues, ["A", "B", "B"])
    assert out[0][2] == "- Ты где?\n- Дома." and spk[0] == ["A", "B"] and len(out) == 2


def test_tts_lektor_delay_and_speed_cap(tmp_path, monkeypatch):
    import argparse, wave
    import numpy as np
    rate = 1000
    srt = tmp_path / "a.srt"
    srt.write_text("1\n00:00:01,000 --> 00:00:02,000\nKrótko.\n\n2\n00:00:02,000 --> 00:00:03,000\nDruga.\n\n"
                   "3\n00:00:10,000 --> 00:00:11,000\nTrzecia.\n", encoding="utf-8")

    class Fake:
        def __init__(self):
            self.rate = rate

        def speak(self, text):
            return np.full(3 * rate, 0.5, np.float32)          # 3 s mowy — nie mieści się w 1 s

    factors = []
    monkeypatch.setattr(a, "cached", lambda key, make: Fake())
    monkeypatch.setattr(a, "speed_up", lambda audio, r, f: (factors.append(f), audio[: int(len(audio) / f)])[1])
    out = tmp_path / "l.wav"
    a.tts(argparse.Namespace(srt=str(srt), out=str(out), engine="piper", voice=None, cache=None, model=None))
    assert factors and max(factors) <= a.MAX_SPEEDUP <= 1.15
    with wave.open(str(out)) as w:
        pcm = np.frombuffer(w.readframes(w.getnframes()), np.int16)
    first = int(np.flatnonzero(pcm)[0])
    assert first == int((1.0 + a.LEKTOR_DELAY) * rate)           # pierwsza kwestia 0,6 s po oryginale


def test_free_parks_models_in_ram_and_restores(monkeypatch):
    import sys, types
    torch = types.ModuleType("torch")                                 # testy idą bez PyTorch: atrapa modułu
    torch.nn = types.SimpleNamespace(Module=type("Module", (), {}))
    torch.nn.Linear = type("Linear", (torch.nn.Module,), {"__init__": lambda self, *a: None})
    torch.cuda = types.SimpleNamespace(empty_cache=lambda: None)
    monkeypatch.setitem(sys.modules, "torch", torch)
    moves = []
    monkeypatch.setattr(a, "_move", lambda part, device: moves.append((type(part).__name__, device)))
    monkeypatch.setattr(a, "free_ram_gb", lambda: 100.0)
    a._models.clear(); a._parked.clear()
    a._models[("demucs", "cuda")] = torch.nn.Linear(2, 2)
    a._models[("gigaam", "x", "silero", "cuda")] = object()          # sesja ONNX — nie do przeniesienia
    a._models[("qe", "cuda")] = ("tokenizer", torch.nn.Linear(2, 2))
    a.free()
    assert not a._models and set(a._parked) == {("demucs", "cuda"), ("qe", "cuda")}
    assert moves == [("Linear", "cpu"), ("Linear", "cpu")]
    loads = []
    model = a.cached(("demucs", "cuda"), lambda: loads.append(1))
    assert isinstance(model, torch.nn.Linear) and not loads and moves[-1] == ("Linear", "cuda")
    monkeypatch.setattr(a, "free_ram_gb", lambda: 5.0)                # mało RAM — model zwalniany jak dotąd
    a.free()
    assert ("demucs", "cuda") not in a._parked
    a._models.clear(); a._parked.clear()


def test_clip_check_rerecords_mismatched_clip(monkeypatch):
    import numpy as np
    assert a.clip_match("Panie kapitanie, mamy trzecią ofiarę.", "Panie kapitanie mamy trzecią ofiarę") == 1.0
    assert a.clip_match("Nie wiem, co się stało tamtej nocy w domu.", "Nie wiem.") < a.CLIP_CHECK_MIN
    monkeypatch.setattr(a, "trim_silence", lambda audio, rate: audio)

    class Engine:                             # pierwsza próba gubi koniec kwestii, druga jest pełna
        takes = iter([np.zeros(10, np.float32), np.ones(20, np.float32), np.ones(30, np.float32)])

        def speak(self, text):
            return next(self.takes)

    class Checker:
        def heard(self, audio, rate):
            return "Nie wiem." if len(audio) == 10 else "Nie wiem, co się stało tamtej nocy w domu"

    audio, score, tries = a.checked_speak(Engine(), Checker(), "Nie wiem, co się stało tamtej nocy w domu.", 16000)
    assert len(audio) == 20 and score == 1.0 and tries == 1
    audio, score, tries = a.checked_speak(Engine(), None, "Tak.", 16000)   # bez kontroli — jedno nagranie
    assert score is None and tries == 0


def test_elevenlabs_parallel_cost_and_dialogue(tmp_path, monkeypatch):
    import argparse
    import threading
    import numpy as np
    srt = tmp_path / "a.srt"
    srt.write_text("".join(f"{i}\n00:00:{i:02},000 --> 00:00:{i:02},900\nKwestia numer {i}.\n\n" for i in range(1, 9)),
                   encoding="utf-8")
    seen = set()

    class Fake:
        rate, model = 24000, "eleven_v4"
        left = 10_000

        def __init__(self, voice, model=None):
            pass

        def remaining(self):
            return self.left

        def speak(self, text):
            seen.add(threading.current_thread().name)
            return np.full(2400, 0.5, np.float32)

    monkeypatch.setattr(a, "ElevenLabsTTS", Fake)
    monkeypatch.setattr(a, "_models", {})
    args = argparse.Namespace(srt=str(srt), out=str(tmp_path / "o.wav"), engine="elevenlabs", voice=None,
                              model="eleven_v4", cache=str(tmp_path / "c"))
    a.tts(args)
    assert (tmp_path / "o.wav").exists() and len(seen) > 1          # kilka zapytań naraz
    assert a.eleven_credits("eleven_flash_v2_5", 1000) == 500 and a.eleven_credits("eleven_v4", 1000) == 1000
    Fake.left = 10                                                     # za mało kredytów — stop przed wydaniem
    args.cache, args.out = str(tmp_path / "c2"), str(tmp_path / "o2.wav")
    a._models.clear()
    with pytest.raises(SystemExit):
        a.tts(args)


def test_elevenlabs_v4_falls_back_to_dialogue(monkeypatch):
    import numpy as np
    mod = a
    e = object.__new__(a.ElevenLabsTTS)
    e.model, e.voice, e.dialogue = "eleven_v4", "x" * 20, False
    paths = []

    def request(method, path, body=None, timeout=120, soft=()):
        paths.append(path)
        if path.startswith("/text-to-speech") and 422 in soft:
            raise mod.ElevenSoftError("422: model not supported")
        return (np.ones(10, np.int16) * 1000).tobytes()

    e.request = request
    assert len(e.speak("Dzień dobry.")) == 10 and e.dialogue
    e.speak("Drugi raz.")
    assert [p.split("?")[0] for p in paths] == ["/text-to-speech/" + "x" * 20, "/text-to-dialogue", "/text-to-dialogue"]


def test_gigaam_v4_time_shift(monkeypatch):
    assert a.gigaam_shift("gigaam-v4-e2e-rnnt") == 0.15 and a.gigaam_shift("gigaam-v3-e2e-rnnt") == 0.0
    monkeypatch.setenv("MKV_GIGAAM_SHIFT_MS", "200")
    assert a.gigaam_shift("gigaam-v3-e2e-rnnt") == 0.2


def test_qe_model_choice(monkeypatch):
    """E7: MKV_QE_MODEL wybiera MetricX-24 XL (domyślnie) albo XXL; pełna nazwa modelu też działa."""
    import importlib
    for value, want in ((None, "xl-v2p6"), ("XXL", "xxl-v2p6"), ("org/inny-model", "org/inny-model")):
        if value is None:
            monkeypatch.delenv("MKV_QE_MODEL", raising=False)
        else:
            monkeypatch.setenv("MKV_QE_MODEL", value)
        assert want in importlib.reload(a).QE_MODEL
    monkeypatch.delenv("MKV_QE_MODEL", raising=False)
    importlib.reload(a)


def test_google_tts(monkeypatch, tmp_path):
    """E8: Google Chirp 3 HD — nazwa głosu, odczyt WAV z odpowiedzi, licznik darmowych znaków w miesiącu."""
    import base64, io, json, wave
    monkeypatch.setenv("GOOGLE_TTS_API_KEY", "x")
    assert a.GoogleTTS.voice_name("Charon (męski, spokojny)") == "pl-PL-Chirp3-HD-Charon"
    assert a.GoogleTTS.voice_name("pl-PL-Chirp3-HD-Kore") == "pl-PL-Chirp3-HD-Kore"
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
        w.writeframes((np.ones(2400) * 16384).astype(np.int16).tobytes())
    sent = []

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *e):
            return False

        def read(self):
            return json.dumps({"audioContent": base64.b64encode(buf.getvalue()).decode()}).encode()

    def fake_open(req, timeout=0):
        sent.append((req.headers, json.loads(req.data)))
        return Resp()

    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", fake_open)
    eng = a.GoogleTTS("Orus")
    audio = eng.speak("Dzień dobry.")
    assert len(audio) == 2400 and abs(audio[0] - 0.5) < 1e-3          # nagłówek WAV odcięty
    headers, body = sent[0]
    assert body["voice"] == {"languageCode": "pl-PL", "name": "pl-PL-Chirp3-HD-Orus"}
    assert headers.get("X-goog-api-key") == "x"                        # klucz w nagłówku, nie w adresie
    usage = tmp_path / "zuzycie.json"
    assert a.google_usage(path=usage) == 0
    a.google_usage(1200, usage)
    assert a.google_usage(path=usage) == 1200


def test_rover_vote():
    """E4: głosowanie słowo po słowie — dwa modele przeciw jednemu, imię ze słowniczka, wstawka i niepewne słowo."""
    W = lambda text, p=1.0: a._W(type("w", (), {"word": text, "start": 0, "end": 0, "probability": p})())
    words = lambda s, p=1.0: [W(x, p) for x in s.split()]
    text, n = a.rover_text(words("Я видел его вчера в парке."), words("я видела его вчера в парке"),
                           words("Я видела его вчера в парке."))
    assert text == "Я видела его вчера в парке." and n == 1             # interpunkcja z GigaAM v3 zostaje
    text, _ = a.rover_text(words("Это кулебин, говорю."), words("это кулибин говорю"), words("Это Кулибин, говорю."),
                           names=["Кулибин"])
    assert text == "Это Кулибин, говорю."                                 # zgoda dwóch i imię ze słowniczka
    text, _ = a.rover_text(words("Это кулебин, говорю."), words("это колебин говорю"), words("Это Кулибин, говорю."),
                           names=["Кулибин"])
    assert "Кулибин" in text                                              # imię wygrywa przy trzech różnych wersjах
    text, _ = a.rover_text(words("Ну пошли."), words("ну давай пошли"), words("Ну давай пошли."))
    assert text == "Ну давай пошли."                                      # wstawka, którą słyszą dwa modele
    text, _ = a.rover_text([W("Мм"), W("Пошли.", 0.9)][:0] + [W("эээ", 0.3), W("Пошли.")], words("пошли"), words("Пошли."))
    assert text == "Пошли."                                               # niepewne słowo, którego inni nie słyszą
    assert a.load_names(None) == []


def test_worker_tts_clips(monkeypatch, tmp_path):
    """Lektorzy z tts_env: próbka „Lektor”/plik WAV/gotowy głos, nagrania hurtem i ponowne nagranie niezgodnych."""
    monkeypatch.setattr(a, "MODELS", tmp_path)
    (tmp_path / "glosy").mkdir()
    (tmp_path / "glosy" / "lektorka.wav").write_bytes(b"x")
    wav = tmp_path / "moj.wav"
    wav.write_bytes(b"x")
    assert a.reference_voice("Lektorka (żeński, próbka VoxCPM2)")[0].endswith("lektorka.wav")
    assert a.reference_voice(str(wav)) == (str(wav), "")
    assert a.reference_voice("Wyatt") == ("Wyatt", "")

    calls = []

    class Fake:
        def run(self, texts, seconds=None):
            calls.append(list(texts))
            return [__import__('numpy').full(2400, 0.5 if len(calls) > 1 else 0.2, 'float32') for _ in texts]

    class Checker:
        def heard(self, audio, rate):         # pierwsze nagranie „przekręcone”, drugie poprawne
            return "zupełnie coś innego" if audio.max() < 0.3 else "nie wiem o czym pan mówi"

    texts = ["Nie wiem, o czym pan mówi.", "Tak."]
    made, redone, bad = a.worker_clips(Fake(), Checker(), texts, 24000)
    assert calls == [texts, ["Nie wiem, o czym pan mówi."]]   # „Tak.” za krótkie na kontrolę
    assert (redone, bad) == (1, 0) and made[texts[0]].max() > 0.4


def test_clip_check_empty_audio():
    """Pusty klip (lektor nic nie powiedział) nie wywraca kontroli — liczy się jako niezgodny."""
    checker = a.ClipChecker.__new__(a.ClipChecker)
    assert checker.heard(__import__('numpy').zeros(0, 'float32'), 24000) == ""
    assert a.clip_match("Nie wiem, o czym pan mówi.", "") == 0.0
