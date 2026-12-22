"""Testy czystych funkcji programu (bez Ollamy i karty graficznej): python -m pytest tests"""
import json
import pytest
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import translate_mkv as t                    # noqa: E402


def cue(text, start="00:00:01,000", end="00:00:03,000"):
    return t.Cue(start, end, "", text)


# ---------------------------------------------------------------- SRT

def test_srt_roundtrip(tmp_path):
    cues = [cue("Привет!"), cue("- Да?\n- Нет.", "00:00:04,000", "00:00:06,500")]
    path = tmp_path / "a.srt"
    t.write_srt(cues, path)
    assert not (tmp_path / "a.srt.tmp").exists()          # zapis atomowy
    back = t.parse_srt(path.read_text(encoding="utf-8-sig"))
    assert [(c.start, c.end, c.text) for c in back] == [(c.start, c.end, c.text) for c in cues]


def test_parse_srt_skips_empty_and_bom():
    text = "﻿1\n00:00:01,000 --> 00:00:02,000\nРаз\n\n2\n00:00:03,000 --> 00:00:04,000\n\n"
    assert [c.text for c in t.parse_srt(text)] == ["Раз"]


def test_split_cue_dialog():
    prefix, italic, segs = t.split_cue(cue("- Ты где?\n- Дома."))
    assert segs == ["- Ты где?", "- Дома."] and not italic


def test_wrap_two_lines():
    text = "To jest dość długa kwestia, którą trzeba złamać na dwie linie"
    lines = t.wrap(text).split("\n")
    assert len(lines) == 2 and all(len(line) <= t.LINE_WIDTH + 5 for line in lines)


# ---------------------------------------------------------------- normy i zdania

def test_polish_norms():
    out, changed = t.polish_norms([cue('Mówił "jutro" o 14:30...'), cue("— Idziesz?\n— Nie."), cue("Wynik 2:1")])
    assert [c.text for c in out] == ["Mówił „jutro” o 14.30…", "- Idziesz?\n- Nie.", "Wynik 2:1"]
    assert changed == 2


def test_sentence_groups_and_split():
    cs = [cue("Мы должны срочно уехать отсюда,", "00:00:01,000", "00:00:02,000"),
          cue("пока они не вернулись.", "00:00:02,100", "00:00:04,000"),
          cue("- Да?\n- Нет.", "00:00:04,200", "00:00:05,000")]
    assert t.sentence_groups(cs) == [[0, 1], [2]]
    parts = t.split_translation("Musimy natychmiast stąd wyjechać, zanim oni wrócą.", [31, 22])
    assert parts == ["Musimy natychmiast stąd wyjechać,", "zanim oni wrócą."]


def test_split_translation_short_text():
    assert t.split_translation("Tak.", [10, 10]) == ["Tak.", ""]


# ---------------------------------------------------------------- jakość i języki

def test_detect_lang():
    ru = ["Я не знаю, что делать дальше, понимаешь меня?"] * 5
    en = ["I don't know what to do, you know what I mean?"] * 5
    assert t.detect_lang(ru) == "ru" and t.detect_lang(en) == "en"


def test_segment_issues_untranslated():
    assert t.segment_issues("Где капитан Тенишев?", "Где капитан Тенишев?", "ru")   # zostało po rosyjsku
    assert not t.segment_issues("Где капитан?", "Gdzie jest kapitan?", "ru")


def test_json_payload_and_reply():
    payload = json.loads(t.json_payload(["Раз", "Два"], {"kontekst": ["Ноль"], "dalej": [], "plec": {"1": "K"}}))
    assert payload["kwestie"] == {"1": "Раз", "2": "Два"} and payload["plec"] == {"1": "K"} and "dalej" not in payload
    assert t.parse_json_reply('```json\n{"1": "Raz", "2": "Dwa"}\n```', 2) == ["Raz", "Dwa"]


def test_tr_english():
    t.set_ui_lang("en")
    try:
        assert t.tr("    zapisano {0}", "a.srt") == "    saved a.srt"
    finally:
        t.set_ui_lang("pl")
    assert t.tr("    zapisano {0}", "a.srt") == "    zapisano a.srt"


def test_untr_restricted_to_choices():
    t.set_ui_lang("en")
    try:
        assert t.untr("Polish", t.TARGET_CHOICES) == "polski"
        assert t.untr("English", t.TARGET_CHOICES) == "angielski"
    finally:
        t.set_ui_lang("pl")


def test_target_language_paths():
    t.OUT["code"] = "en"
    try:
        assert t.source_order("auto") == ["ru", "uk"] and "en" not in t.source_order("auto")
        assert t.sub_output(Path("odcinek_rus.srt")).name == "odcinek.en.srt"
    finally:
        t.OUT["code"] = "pl"
    assert t.sub_output(Path("odcinek_rus.srt")).name == "odcinek.pl.srt"


def test_glossary_prompt_names(tmp_path):
    path = tmp_path / "slowniczek.json"
    path.write_text(json.dumps({"imiona": {
        "Серге": {"pisownia": "Siergiej", "warianty": {"Siergiej": 5}, "zablokuj": False, "plec": "M"},
        "Арин": {"pisownia": "Arina", "warianty": {"Arina": 1}, "zablokuj": False}}}), encoding="utf-8")
    assert t.glossary_prompt_names(path) == {"Серге": "Siergiej (M)"}    # pojedyncze wystąpienie nie trafia


def test_short_name():
    from asr_bench import short_name
    assert short_name("Serial.S01.E01.2024.Grupa.mkv") == "Serial S01E01"


def test_speech_translated_report_and_log(tmp_path):
    """Pliki ze słuchu: nowa kolumna "źródło", a dla starych wierszy — wpis w dzienniku; późniejsze z napisów wypada."""
    report, log = tmp_path / "r.csv", tmp_path / "d.txt"
    report.write_text("data;ocena;kwestii;uwagi;plik\n"
                      "2026-11-01 10:00;Gotowe;9;x;H:\\A\\a1.mkv\n"
                      "2026-11-01 11:00;Gotowe;9;x;H:\\A\\a2.mkv\n"
                      "2026-11-02 10:00;Gotowe;9;x;H:\\B\\b1.mkv;słuch (gigaam+whisper)\n"
                      "2026-11-02 11:00;Gotowe;9;x;H:\\B\\b2.mkv;napisy\n"
                      "2026-11-03 10:00;Gotowe;9;x;H:\\A\\a2.mkv;napisy\n", encoding="utf-8-sig")
    log.write_text("[10:00] a1.mkv\n    brak wbudowanych napisów — rozpoznaję mowę z dźwięku\n"
                   "[11:00] a2.mkv\n    brak wbudowanych napisów — rozpoznaję mowę z dźwięku\n", encoding="utf-8")
    assert t.speech_translated(report, log) == {"H:\\A\\a1.mkv": "2026-11-01 10:00", "H:\\B\\b1.mkv": "2026-11-02 10:00"}


def test_asr_leftovers_include_whisper_files(tmp_path):
    names = {p.name for p in t.asr_leftovers(tmp_path / "odc.mkv")}
    assert {"odc.rozpoznane.ru.srt", "odc.rozpoznane.ru.json", "odc.rozpoznane.ru.srt.pewnosc.json",
            "odc.rozpoznane.ru.srt.whisper.srt", "odc.rozpoznane.ru.srt.whisper.srt.pewnosc.json"} <= names


def test_media_duration_ignores_subtitles(tmp_path):
    """Napisy kończące się po filmie nie wydłużają długości używanej przy kontroli złożonego pliku."""
    import shutil, subprocess
    if not shutil.which("ffmpeg"):
        import pytest
        pytest.skip("brak ffmpeg")
    srt = tmp_path / "a.srt"
    srt.write_text("1\n00:00:01,000 --> 00:00:09,000\nTekst\n\n", encoding="utf-8")
    mkv = tmp_path / "a.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=d=3:s=160x120", "-i", str(srt),
                    "-map", "0", "-map", "1", "-c:v", "libx264", "-c:s", "srt", str(mkv)], check=True)
    assert t.duration(mkv) > 8 and abs(t.media_duration(mkv) - 3) < 0.5


def test_repeat_in_source_is_not_a_loop():
    """Powtórzenie słowa z łącznikiem w oryginale ("Ну-ка, ну-ка...") tłumaczone powtórzeniem to nie zapętlenie."""
    src = "Ну-ка, ну-ка, ну-ка, ну-ка, ну-ка. А что это с Настей случайно вышло?"
    out = "No, no, no, no, no. A co to z Nastią wyszło przypadkiem?"
    assert "zapętlenia" not in t.segment_issues(src, out, "ru")
    assert "zapętlenia" in t.segment_issues("А что это вышло?", "No, no, no, no, no. A co to wyszło?", "ru")


def test_reduplicated_sound_is_not_a_loop():
    """"Бу-бу-бу-бу-бу" (gadanie) przetłumaczone jako "Bu-bu-bu-bu-bu" to nie zapętlenie."""
    assert "zapętlenia" not in t.segment_issues("Бу-бу-бу-бу-бу.", "Bu-bu-bu-bu-bu.", "ru")


def test_mixed_alphabet_word_is_flagged():
    assert "w języku oryginału" in t.segment_issues("Обложили этого сукиного сына.", "Otoczyli tego sukinсына.", "ru")
    assert not t.segment_issues("Обложили этого сукиного сына.", "Otoczyli tego sukinsyna.", "ru")


def test_external_polish_ignores_backup(tmp_path):
    mkv = tmp_path / "odc.avi"
    mkv.write_bytes(b"x")
    t.write_srt([cue("Cześć, jak się masz?")], tmp_path / "odc.pl.bak.srt")
    assert t.external_polish(mkv) is None
    t.write_srt([cue("Cześć, jak się masz?")], tmp_path / "odc.polski.srt")
    assert t.external_polish(mkv).name == "odc.polski.srt"


def test_net_path_uses_share_when_drive_missing(tmp_path, monkeypatch):
    import string
    free = next(d for d in reversed(string.ascii_uppercase) if not Path(d + ":\\").exists())
    (tmp_path / "Serial").mkdir()
    (tmp_path / "Serial" / "odc.mkv").write_bytes(b"x")
    monkeypatch.setenv("MKV_DRIVE_MAP", f"{free}:={tmp_path}")
    assert t.net_path(Path(f"{free}:\\Serial\\odc.mkv")) == tmp_path / "Serial" / "odc.mkv"
    assert t.net_path(Path(f"{free}:\\Serial\\brak.mkv")) == Path(f"{free}:\\Serial\\brak.mkv")
    assert t.net_path(tmp_path / "Serial" / "odc.mkv") == tmp_path / "Serial" / "odc.mkv"


def test_wait_for_share(tmp_path, monkeypatch):
    """Zanik udziału: czekamy na powrót, a gdy nie wraca — ToolDown zatrzymuje kolejkę zamiast błędów w każdym pliku."""
    import string
    import pytest
    free = next(d for d in reversed(string.ascii_uppercase) if not Path(d + ":\\").exists())
    share = tmp_path / "udzial"
    monkeypatch.setenv("MKV_DRIVE_MAP", f"{free}:={share}")
    path = Path(f"{free}:\\Serial\\odc.mkv")
    assert t.network_path(path) and not t.network_path(tmp_path / "odc.mkv")
    with pytest.raises(t.ToolDown):
        t.wait_for_share(path, timeout=0.3, step=0.1)
    share.mkdir()
    t.wait_for_share(path, timeout=0.3, step=0.1)     # udział wrócił — bez wyjątku
    t.wait_for_share(tmp_path / "odc.mkv")            # dysk lokalny nie jest sprawdzany


def test_locate_done(tmp_path):
    moved = tmp_path / "skonczone" / "Serial" / "odc.mkv"
    moved.parent.mkdir(parents=True)
    moved.write_bytes(b"x")
    assert t.locate_done(tmp_path / "A" / "Serial" / "odc.mkv") == moved
    assert t.locate_done(tmp_path / "A" / "Inny" / "odc.mkv") is None


def test_transcribe_info_is_per_file(tmp_path):
    """D3: ścieżka audio z rozpoznania trafia do słownika pliku, nie do wspólnego stanu."""
    import argparse
    mkv = tmp_path / "a.mkv"
    srt = tmp_path / "a.rozpoznane.ru.srt"
    t.write_srt([cue("Привет, как дела?")], srt)
    (tmp_path / "a.rozpoznane.ru.json").write_text(json.dumps({"asr": "gigaam", "lang": "ru", "audio": 2}), encoding="utf-8")
    args = argparse.Namespace(resume=False, force=False, asr="gigaam", source="auto", diarize=False)
    first, second = {}, {}
    t.transcribe(mkv, [], args, str(tmp_path), info=first)
    assert first.get("audio_index") == 2 and second == {}
    assert not hasattr(t, "ASR_INFO")


def test_mux_error_on_share_is_network_error(tmp_path, monkeypatch):
    """Nieudane składanie pliku na serwerze (błąd sieci 59) — plik do wznowienia, a nie "Błąd"."""
    import string
    free = next(d for d in reversed(string.ascii_uppercase) if not Path(d + ":\\").exists())
    monkeypatch.setenv("MKV_DRIVE_MAP", f"{free}:={tmp_path}")
    assert isinstance(t.mux_error(Path(f"{free}:\S\a.mkv"), "x"), t.NetworkError)
    err = t.mux_error(tmp_path / "a.mkv", "x")
    assert isinstance(err, t.FatalError) and not isinstance(err, t.NetworkError)


def test_center_silent(tmp_path):
    """Sztuczne 5.1 (dialogi w lewym i prawym, pusty środek) — mowy nie szukamy w samym kanale centralnym."""
    import shutil, subprocess
    if not shutil.which("ffmpeg"):
        import pytest
        pytest.skip("brak ffmpeg")
    def make(name, center):
        out = tmp_path / name
        expr = "sin(440*2*PI*t)|sin(440*2*PI*t)|" + ("sin(300*2*PI*t)" if center else "0") + "|0|0|0"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc={expr}:d=4:s=48000",
                        "-af", "aformat=channel_layouts=5.1(side)", "-c:a", "ac3", str(out)], check=True)
        return out
    assert t.center_silent(make("pusty.mkv", False), 0, start=1, length=2)
    assert not t.center_silent(make("glos.mkv", True), 0, start=1, length=2)


def test_elevenlabs_voice_and_cache_key(monkeypatch):
    """ElevenLabs bez sieci: identyfikator głosu z listy w oknie, brak klucza = czytelny błąd,
    gotowe kwestie lektora rozróżniają model (inny model = nagranie od nowa)."""
    import argparse
    import pytest
    import audio_tools as a
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    with pytest.raises(SystemExit):
        a.ElevenLabsTTS("George (JBFqnCBsd6RMkjVDRZzb)")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test")
    assert a.ElevenLabsTTS("George (JBFqnCBsd6RMkjVDRZzb)").voice == "JBFqnCBsd6RMkjVDRZzb"
    assert a.ElevenLabsTTS("nPczCjzI2devNBz1zQrb", "eleven_v3").model == "eleven_v3"
    v2 = argparse.Namespace(engine="elevenlabs", voice="x", model="eleven_multilingual_v2")
    v3 = argparse.Namespace(engine="elevenlabs", voice="x", model="eleven_v3")
    piper = argparse.Namespace(engine="piper", voice="x")
    assert a.clip_name(v2, "Tak.") != a.clip_name(v3, "Tak.")
    assert a.clip_name(piper, "Tak.") == a.clip_name(argparse.Namespace(engine="piper", voice="x", model=None), "Tak.")
    assert set(t.ELEVEN_MODELS.values()) >= {"eleven_multilingual_v2", "eleven_v3"}


def test_log_writer_timestamps_and_progress(tmp_path):
    import queue as q
    import re as _re
    import gui
    clock = [1000.0]
    w = gui.LogWriter(q.Queue(), tmp_path / "d.txt", clock=lambda: clock[0])
    w.write("    pierwszy etap")
    w.write("\n")
    w.write("\r  rozpoznawanie 10%")
    clock[0] += 5
    w.write("\r  rozpoznawanie 2")            # licznik w kawałkach; 10% zapisany (pierwszy), 20% za wcześnie
    w.write("0%")
    clock[0] += 10
    w.write("\r  rozpoznawanie 50%")
    clock[0] += 30
    w.write("\r  rozpoznawanie 70%")          # 50% zapisany: minęło 40 s od 10%
    clock[0] += 20
    w.write("\r  rozpoznawanie 100%\n")       # końcowy zawsze
    w.write("    drugi etap\n\n")
    lines = (tmp_path / "d.txt").read_text(encoding="utf-8").splitlines()
    ts = r"\d\d:\d\d:\d\d"
    assert _re.fullmatch(ts + r"     pierwszy etap", lines[0])
    assert [l[9:] for l in lines[1:4]] == ["  ↻ rozpoznawanie 10%", "  ↻ rozpoznawanie 50%", "  ↻ rozpoznawanie 100%"]
    assert _re.fullmatch(ts + r" \[\+1:05\]     drugi etap", lines[4])
    assert lines[5:] == [""]
    assert gui.LogWriter.span(3725) == "1:02:05"


def test_transient_errors_classified(monkeypatch):
    import socket
    import urllib.error
    stopped = []
    monkeypatch.setattr(t, "stop_helper", lambda: stopped.append(1))
    assert t.helper_error("RuntimeError: CUDA error: unspecified launch failure") is t.TransientError
    assert t.helper_error("torch.OutOfMemoryError: CUDA out of memory") is t.TransientError
    assert len(stopped) == 2                                   # proces audio do wymiany
    assert t.helper_error("ModuleNotFoundError: No module named 'torch'") is t.ToolDown
    assert t.helper_error("ValueError: zły plik") is t.FatalError
    assert t.helper_error("", empty_is_tool=True) is t.TransientError
    assert issubclass(t.TransientError, t.ToolDown)            # bez okna (CLI) dalej zatrzymuje pracę
    assert t.is_timeout(urllib.error.URLError(socket.timeout("timed out")))
    assert t.is_timeout(TimeoutError())
    assert not t.is_timeout(urllib.error.URLError(ConnectionRefusedError(10061, "refused")))


def test_qe_score_restarts_helper_after_cuda_error(monkeypatch):
    stopped = []
    monkeypatch.setattr(t, "stop_helper", lambda: stopped.append(1))
    monkeypatch.setattr(t, "ollama_unload", lambda: None)

    def boom(args):
        raise t.TransientError("CUDA error")
    monkeypatch.setattr(t, "run_helper", boom)
    assert t.qe_score([("a", "b")]) is None
    assert stopped == [1]


def test_autostart_flag_sets_env_and_opens_window(monkeypatch):
    called = {}
    monkeypatch.delenv("MKV_AUTOSTART", raising=False)
    monkeypatch.setattr(t, "run_gui", lambda paths: called.setdefault("paths", paths))
    monkeypatch.setattr(t.sys, "argv", ["translate_mkv.py", "--autostart"])
    t.entry()
    assert called["paths"] == [] and t.os.environ["MKV_AUTOSTART"] == "1"


def test_startup_command_and_keep_awake():
    import gui
    cmd = gui.startup_command()
    assert cmd.endswith("--autostart") and "translate_mkv.py" in cmd
    gui.keep_awake(True)                     # nie może rzucić wyjątku (poza Windows nic nie robi)
    gui.keep_awake(False)


def test_queue_file_backups_and_recovery(tmp_path):
    import gui
    q = tmp_path / "kolejka.json"
    gui.write_queue_file(q, {"items": [{"path": "a.mkv"}]})
    gui.write_queue_file(q, {"items": [{"path": "b.mkv"}]}, backup=True)     # a → .bak1
    gui.write_queue_file(q, {"items": [{"path": "c.mkv"}]}, backup=True)     # a → .bak2, b → .bak1
    assert json.loads((tmp_path / "kolejka.json.bak1").read_text(encoding="utf-8"))["items"][0]["path"] == "b.mkv"
    assert json.loads((tmp_path / "kolejka.json.bak2").read_text(encoding="utf-8"))["items"][0]["path"] == "a.mkv"
    data, src = gui.read_queue_file(q)
    assert src == q and data["items"][0]["path"] == "c.mkv"
    q.write_text('{"items": [', encoding="utf-8")                             # uszkodzony (np. zanik prądu)
    data, src = gui.read_queue_file(q)
    assert src.name == "kolejka.json.bak1" and data["items"][0]["path"] == "b.mkv"
    assert not q.exists() and list(tmp_path.glob("kolejka.json.uszkodzony-*"))  # nie zostanie nadpisany
    assert not list(tmp_path.glob("*.tmp"))


def test_queue_file_broken_without_backup_is_kept(tmp_path):
    import gui
    q = tmp_path / "kolejka.json"
    q.write_text("nie json", encoding="utf-8")
    assert gui.read_queue_file(q) == (None, None)
    kept = list(tmp_path.glob("kolejka.json.uszkodzony-*"))
    assert len(kept) == 1 and kept[0].read_text(encoding="utf-8") == "nie json"
    assert gui.read_queue_file(tmp_path / "brak.json") == (None, None)


def test_repair_parallel_same_model_with_context(monkeypatch):
    import threading
    monkeypatch.setattr(t, "ollama_names", lambda: ["gemma4:31b", "translategemma:27b"])
    t.set_repair_model(None)
    seen, lock = [], threading.Lock()

    class Fake(t.OllamaEngine):
        def __init__(self):
            self.model, self.parallel, self.lang = "gemma4:31b", 2, "ru"

        def translate(self, texts, context=()):
            with lock:
                seen.append((texts[0], tuple(context)))
            return ["Dzień dobry, jak się masz?"]

    main = Fake()
    helper = t.repair_engine(main)
    assert helper.model == "gemma4:31b"                         # domyślnie bez wymiany modelu
    flat = ["Привет, как дела?"] * 6
    done = ["Cześć"] + ["Dzień dobry, jak się masz?"] * 4 + ["Привет, как дела?"]   # 0: słaba wg QE, 5: po rosyjsku
    out, fixed, total = t.repair_segments(flat, done, main, "ru", extra=[0])
    assert (fixed, total) == (2, 2) and out[0] == out[5] == "Dzień dobry, jak się masz?"
    assert any(len(ctx) == 4 for _, ctx in seen)                # kwestia 5 widzi 4 poprzednie
    t.set_repair_model(None)


def test_qe_verify_keeps_only_improved_repairs(monkeypatch):
    flat = ["Привет, как дела?", "Где ты был вчера?", "Я тебя ждал."]
    before = ["Cześć, co tam?", "Gdzie byłeś wczoraj?", "Czekałem."]
    after = ["Cześć, jak się masz?", "Gdzie wczoraj byłeś?", "Czekałem."]
    monkeypatch.setattr(t, "qe_score", lambda pairs: [3.0, 12.0])        # 0: lepiej, 1: gorzej
    out, rejected, new = t.qe_verify(flat, before, after, {0: 9.0, 1: 10.0, 2: 1.0}, [0, 1], "ru")
    assert out == ["Cześć, jak się masz?", "Gdzie byłeś wczoraj?", "Czekałem."]
    assert rejected == 1 and new == {0: 3.0}
    monkeypatch.setattr(t, "qe_score", lambda pairs: None)               # ocena padła — naprawa zostaje
    assert t.qe_verify(flat, before, after, {0: 9.0, 1: 10.0}, [0, 1], "ru") == (after, 0, {})


def test_ollama_own_instance_and_fit_warning(monkeypatch, capsys):
    import io
    monkeypatch.setattr(t.os, "name", "nt")
    monkeypatch.setattr(t, "OLLAMA_URL", "http://127.0.0.1:11435")
    assert t.ollama_own_instance() and t.ollama_port() == 11435
    monkeypatch.setattr(t, "OLLAMA_URL", "http://localhost:11434")
    assert not t.ollama_own_instance()
    body = json.dumps({"models": [{"name": "gemma4:31b", "size": 30e9, "size_vram": 24e9}]}).encode()
    monkeypatch.setattr(t.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(body))
    t.ollama_fit_warning("gemma4:31b")
    out = capsys.readouterr().out
    assert "nie mieści się" in out and "24.0 z 30.0 GB" in out
    body = json.dumps({"models": [{"name": "gemma4:31b", "size": 20e9, "size_vram": 20e9}]}).encode()
    t.ollama_fit_warning("gemma4:31b")
    assert capsys.readouterr().out == ""


def test_asr_result_kept_and_restored(tmp_path, monkeypatch):
    monkeypatch.setattr(t, "APP_DIR", tmp_path / "app")
    film = tmp_path / "Serial S01E01.mkv"
    film.write_bytes(b"x")
    srt = film.with_suffix(".rozpoznane.ru.srt")
    srt.write_text("1\n00:00:01,000 --> 00:00:02,000\nПривет\n", encoding="utf-8")
    Path(str(srt) + ".pewnosc.json").write_text("[0.9]", encoding="utf-8")
    t.clean_after(film, "pl")
    assert not srt.exists()                                    # obok filmu nic nie zostaje
    assert (tmp_path / "app" / "rozpoznane" / film.name / ".rozpoznane.ru.srt").exists()
    moved = tmp_path / "skonczone" / film.name                 # przeniesiony do „skonczone”
    moved.parent.mkdir()
    film.rename(moved)
    assert t.restore_asr(moved)
    assert moved.with_suffix(".rozpoznane.ru.srt").read_text(encoding="utf-8").endswith("Привет\n")
    assert Path(str(moved.with_suffix(".rozpoznane.ru.srt")) + ".pewnosc.json").exists()
    assert not t.restore_asr(tmp_path / "inny.mkv")


def test_pre_commit_hook_finds_secrets_and_private_words():
    import importlib.util
    spec = importlib.util.spec_from_file_location("hook", Path(__file__).parent.parent / "tools" / "pre-commit.py")
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    diff = ("+++ b/a.py\n+TOKEN = 'hf_" + "a" * 34 + "'\n+url = 'http://10." + "1.2.3:11434'\n"
            "+# Film.TajnaGrupa.mkv\n+zwykla linia\n-hf_" + "b" * 34 + "\n")
    found = hook.check(diff, ["tajnagrupa"])
    assert [w for _, w, _ in found].count("token Hugging Face") == 1
    assert any("IP" in w for _, w, _ in found) and any("prywatne" in w for _, w, _ in found)
    assert all("a" * 10 not in frag for _, _, frag in found)      # sekret nie jest wypisywany w całości
    assert hook.check("+++ b/a.py\n+print('ok')\n", ["tajnagrupa"]) == []


def test_ntfy_message_without_paths():
    text = (r"ffmpeg nie odczytał pliku: B:\Filmy\Serial\odc 1.mkv: brak" "\n"
            r"udział \\serwer\plex\film.mkv i /mnt/user/plex/Rosyjskie/x.mkv, Ollama http://10." "0.0.5:11434 nie odpowiada")
    out = t.strip_paths(text)
    assert "Filmy" not in out and "serwer" not in out and "/mnt" not in out and "10.0" not in out
    assert "odc" in out and "film.mkv" in out and "x.mkv" in out and "nie odpowiada" in out
    assert t.strip_paths("gotowe 5, błędy 0 — czas 1 h 02 min") == "gotowe 5, błędy 0 — czas 1 h 02 min"


def test_qe_candidates_best_of_pool(monkeypatch):
    flat = ["Ты где был вчера вечером?", "Я тебя ждал весь день."]
    before = ["Gdzie byłeś wczoraj?", "Czekałem cały dzień."]

    class Fake:
        versions = iter(["Gdzie byłeś wczoraj wieczorem?", "Gdzie ty byłeś wczoraj wieczorem?",
                         "Czekałem na ciebie cały dzień.", "Cały dzień na ciebie czekałem."])

        def translate(self, texts, context=()):
            return [next(self.versions)]

    monkeypatch.setattr(t, "QE_CANDIDATES", 2)
    monkeypatch.setattr(t, "REPAIR_PARALLEL", 1)                       # kolejność wersji jak w Fake
    scored = {}

    def qe(pairs):
        scores = {"Gdzie byłeś wczoraj wieczorem?": 4.0, "Gdzie ty byłeś wczoraj wieczorem?": 6.0,
                  "Czekałem na ciebie cały dzień.": 11.0, "Cały dzień na ciebie czekałem.": 12.0}
        scored["n"] = len(pairs)
        return [scores[c] for _, c in pairs]

    monkeypatch.setattr(t, "qe_score", qe)
    out, rejected, new = t.qe_verify(flat, before, list(before), {0: 9.0, 1: 10.0}, [0, 1], "ru", Fake())
    assert out == ["Gdzie byłeś wczoraj wieczorem?", "Czekałem cały dzień."]   # 1: oryginał lepszy od nowych
    assert new == {0: 4.0} and rejected == 0 and scored["n"] == 4         # oryginał nie jest oceniany ponownie


def test_first_person_gender_detect_and_fix(monkeypatch):
    assert t.speaker_gender_of("Я так устала сегодня.", "ru") == "K"
    assert t.speaker_gender_of("Я не был там.", "ru") == "M"
    assert t.speaker_gender_of("Я была, а я пришёл.", "ru") is None                 # dwie osoby
    assert t.speaker_gender_of("Сделала всё.", "ru", "M") is None                   # oryginał ważniejszy od głosu
    assert t.speaker_gender_of("Мне холодно.", "ru", "K") == "K"
    assert t.first_person_issue("Я так устала сегодня.", "Jestem dziś taki zmęczony, wróciłem późno.", "ru") == "K"
    assert t.first_person_issue("Я так устала сегодня.", "Wróciłam późno.", "ru") is None
    assert t.first_person_issue("Я не был там.", "Nie byłam tam.", "ru") == "M"
    assert t.first_person_issue("Я не был там.", "On tam był.", "ru") is None

    class Fake:
        calls = []

        def translate(self, texts, context=()):
            self.calls.append(context["plec"])
            return ["Nie byłem tam."]

    monkeypatch.setattr(t, "OUT", {**t.OUT, "code": "pl"})
    eng = Fake()
    flat = ["Я не был там.", "Привет."]
    out, fixed, found = t.fix_first_person(flat, ["Nie byłam tam.", "Cześć."], [None, None], eng, "ru")
    assert out == ["Nie byłem tam.", "Cześć."] and (fixed, found) == (1, 1) and eng.calls == [{"1": "M"}]


def test_stage_watchdog_markers_and_hang(monkeypatch, capsys):
    import pytest
    import io, queue as q

    class Proc:
        stdin = io.BytesIO()

        def poll(self):
            return None

        def kill(self):
            pass

    def setup(*chunks):
        box = q.Queue()
        for c in chunks:
            box.put(c)
        monkeypatch.setattr(t, "_helper", {"proc": Proc(), "errors": __import__("collections").deque(), "chunks": box})

    # znaczniki są wycinane z dziennika, także rozcięte między kawałki
    setup("wczytuję\n\x1eET".encode(), "AP 600 gigaam\nok\n\x1eZY".encode(), "JE\ngotowe\n\x1eKONIEC 0 \n".encode())
    t.run_persistent(["transcribe", "a", "b"])
    out = capsys.readouterr().out
    assert "wczytuję" in out and "gotowe" in out and "\x1e" not in out and "ZYJE" not in out
    # wczytywanie modelu ponad limit etapu -> HangError z nazwą modelu
    setup("\n\x1eETAP 1 gigaam\n".encode())
    with pytest.raises(t.HangError, match="gigaam"):
        t.run_persistent(["transcribe", "a", "b"])
    # sygnał życia nie jest postępem: same „żyję” przy długim etapie też kończą się limitem
    monkeypatch.setattr(t, "HELPER_SILENCE", 2)
    setup(*(["\n\x1eZYJE\n".encode()] * 3))
    with pytest.raises(t.HangError):
        t.run_persistent(["transcribe", "a", "b"])
    assert issubclass(t.HangError, t.TransientError)


def test_phase_mode_background_mux_and_needs_speech(tmp_path, monkeypatch):
    import argparse, subprocess
    film = tmp_path / "Film.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=300:d=3", "-f", "lavfi",
                    "-i", "color=c=black:s=64x64:d=3", "-shortest", str(film)], check=True)
    film.with_suffix(".pl.srt").write_text("1\n00:00:00,500 --> 00:00:02,000\nCześć.\n", encoding="utf-8")
    args = argparse.Namespace(mux=True, force=False, track=None, replace=False, whisper=True, asr="gigaam",
                              separate=False, diarize=False, lektor=None, voice=None, replace_audio=False,
                              source="ru", target="pl", resume=False, restart=False, backup_days=0)
    jobs = []
    monkeypatch.setattr(t, "MUX_LATER", jobs.append)
    t.process(film, args, None)
    out = film.with_suffix(".pl.mkv")
    assert len(jobs) == 1 and not out.exists()        # składanie odłożone — plik jeszcze nie powstał
    jobs[0]()
    assert out.exists() and any(s.get("codec_type") == "subtitle" for s in t.probe_streams(out, "s"))
    # needs_speech: plik bez napisów i bez rozpoznania -> tak; z gotowym rozpoznaniem albo napisami obok -> nie
    bare = tmp_path / "Bez.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=300:d=2", str(bare)], check=True)
    monkeypatch.setattr(t, "APP_DIR", tmp_path / "app")
    assert t.needs_speech(bare, args)
    bare.with_suffix(".rozpoznane.ru.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nДа\n", encoding="utf-8")
    assert not t.needs_speech(bare, args)
    assert not t.needs_speech(film, args)             # ma .pl.srt obok


def test_log_rotation_and_last_activity(tmp_path, monkeypatch):
    import gui, queue as q
    log = tmp_path / "dziennik.txt"
    monkeypatch.setattr(gui.LogWriter, "LOG_MAX_BYTES", 100)
    now = [1000.0]
    w = gui.LogWriter(q.Queue(), log, clock=lambda: now[0])
    for n in range(5):
        log.write_text("x" * 200, encoding="utf-8")       # dziennik ponad limit
        w.writes = 0                                       # sprawdzenie rozmiaru przy następnym zapisie
        now[0] += 10
        w.write(f"wiersz {n}\n")
    assert w.last_text_at == now[0]
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["dziennik.1.txt", "dziennik.2.txt", "dziennik.3.txt", "dziennik.txt"]
    assert "wiersz 4" in log.read_text(encoding="utf-8")


def test_kiwi_vetoes_metricx_only_gains(monkeypatch):
    flat = ["Я тебя ждал весь день.", "Где ты был вчера?"]
    before = ["Czekałem cały dzień.", "Gdzie byłeś?"]
    after = ["Cały dzień.", "Gdzie byłeś wczoraj?"]
    monkeypatch.setattr(t, "qe_score", lambda pairs: [2.0, 3.0])                # MetricX: obie wymiany lepsze
    # CometKiwi: pary (stara, nowa) — 0: nowa wyraźnie gorsza (ucięta), 1: nowa lepsza
    monkeypatch.setattr(t, "kiwi_score", lambda pairs: [0.85, 0.66, 0.80, 0.86])
    out, rejected, new = t.qe_verify(flat, before, after, {0: 9.0, 1: 10.0}, [0, 1], "ru")
    assert out == ["Czekałem cały dzień.", "Gdzie byłeś wczoraj?"] and new == {1: 3.0} and rejected == 1
    monkeypatch.setattr(t, "kiwi_score", lambda pairs: None)                     # brak drugiej oceny — jak dotąd
    out, _, _ = t.qe_verify(flat, before, after, {0: 9.0, 1: 10.0}, [0, 1], "ru")
    assert out == after


def test_character_cards_and_previous_episodes(tmp_path, monkeypatch):
    monkeypatch.setattr(t, "OUT", {**t.OUT, "code": "pl"})
    path = tmp_path / "Serial.json"
    t.save_glossary(path, {"вика": {"pisownia": "Wika", "warianty": {"Wika": 3}}})
    t.remember_episode(path, "Serial - S01E01", "Wika poznaje Igora.",
                       {"Wika": {"plec": "K", "opis": "policjantka", "zwroty": "do Igora: ty; do szefa: Pan"},
                        "Igor": {"plec": "M"}})
    t.remember_episode(path, "Serial - S01E02", "Igor znika.", {"Wika": {"plec": "M", "opis": "kapitan policji"}})
    data = t.load_glossary_data(path)
    assert data["imiona"]["вика"]["pisownia"] == "Wika"                   # imiona zostają przy zapisie kart
    assert data["postacie"]["Wika"] == {"odcinki": 2, "plec": "K", "opis": "kapitan policji",
                                        "zwroty": "do Igora: ty; do szefa: Pan"}   # płeć z 1. odcinka nie jest zmieniana
    text = t.series_context(path, "Serial - S01E03")
    assert "- Wika (K): kapitan policji; do Igora: ty; do szefa: Pan" in text
    assert "[Serial - S01E01] Wika poznaje Igora." in text and "[Serial - S01E02] Igor znika." in text
    assert "S01E02" not in t.series_context(path, "Serial - S01E02")       # tylko wcześniejsze odcinki
    data["postacie"]["Wika"] = {"plec": "K", "zablokuj": True}             # karta poprawiona ręcznie
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    t.remember_episode(path, "Serial - S01E03", "x", {"Wika": {"plec": "M", "opis": "zmiana"}})
    assert t.load_glossary_data(path)["postacie"]["Wika"]["plec"] == "K"
    assert "postacie" in t.system_prompt("ru", None, None, text) or "Postacie serialu" in t.system_prompt("ru", None, None, text)


def test_shorten_fast_dialog_italic_and_threshold(monkeypatch):
    class Helper:
        model = "atrapa"
        seen = []

        def shorten(self, items):
            self.seen += items
            return [t.split(",")[0] + "." if "," in t else t for t, _ in items]

    helper = Helper()
    monkeypatch.setattr(t, "repair_engine", lambda e: helper)
    cues = [t.Cue("00:00:01,000", "00:00:02,000", "", "Nie wiem dokładnie, co się stało tamtej nocy."),
            t.Cue("00:00:03,000", "00:00:04,000", "", "- Gdzie byłeś, do diabła, cały wieczór?\n- W pracy, jak zwykle, szefie."),
            t.Cue("00:00:05,000", "00:00:06,000", "", "<i>Pamiętam to, jakby to było wczoraj rano.</i>"),
            t.Cue("00:00:07,000", "00:00:08,000", "", "Krótko.")]
    out, changed = t.shorten_fast(cues, None)
    assert changed == 3 and out[3].text == "Krótko."
    assert out[0].text == "Nie wiem dokładnie."
    assert out[1].text == "- Gdzie byłeś.\n- W pracy."                 # myślniki i podział wypowiedzi zostają
    assert out[2].text == "<i>Pamiętam to.</i>"                          # kursywa wraca wokół skróconego tekstu
    assert all(not text.startswith("-") for text, _ in helper.seen)
    fast = [t.Cue("00:00:01,000", "00:00:01,500", "", "Bardzo długa kwestia, która się nie mieści.")]
    slow = [t.Cue(f"00:00:{i:02},000", f"00:00:{i:02},900", "", "Tak.") for i in range(2, 12)]
    assert t.quality_check([], [], fast + slow)[0] == "Gotowe"           # 1 z 11 (9%) — poniżej progu
    assert t.quality_check([], [], fast * 2 + slow)[0] == "Do sprawdzenia"   # 2 z 12 (17%)


def test_helper_marks_stripped_with_crlf():
    text = "lektor: kwestia 2/4\r\n\x1eZYJE\r\n    dalej\r\n\x1eETAP 600 qe\r\nok"
    text = t.LIFE_MARK_RE.sub("", text)
    assert [m.groups() for m in t.STAGE_MARK_RE.finditer(text)] == [("600", "qe")]
    assert "\x1e" not in t.STAGE_MARK_RE.sub("", text) and "ZYJE" not in text


def test_lektor_label_surround_and_script(tmp_path, monkeypatch):
    audio = [{"channels": 6, "tags": {"title": "Polski lektor (Piper)"}}, {"channels": 2}]
    assert t.lektor_surround(audio, 0) and not t.lektor_surround(audio, 1)
    monkeypatch.setenv("MKV_LEKTOR_51", "0")
    assert not t.lektor_surround(audio, 0)
    assert t.lektor_label("voxcpm", True) == "Polski lektor (VoxCPM2, 5.1)"
    assert t.lektor_label(None, False) == "Polski lektor"
    assert t.is_lektor_track(audio[0]) and not t.is_lektor_track(audio[1])
    graph, codec = t.lektor_graph(1, "0:a:0", True)
    assert codec == ["eac3", "640k"] and "FC=c2+c6" in graph
    assert t.lektor_graph(1, "0:a:0", False)[1] == ["aac", "192k"]

    class Helper:
        model = "atrapa"

        def shorten(self, items):
            return ["Gdzie byłeś wieczorem?" for _ in items]

    monkeypatch.setattr(t, "repair_engine", lambda e: Helper())
    srt = tmp_path / "a.srt"
    t.write_srt([t.Cue("00:00:01,000", "00:00:02,000", "", "- Gdzie byłeś cały wieczór, do diabła?\n- W pracy."),
                 t.Cue("00:00:02,500", "00:00:05,000", "", "Dobrze.")], srt)
    out, n = t.lektor_script(srt, object(), tmp_path / "l.srt")
    cues = t.parse_srt(out.read_text(encoding="utf-8"))
    assert n == 1 and cues[0].text == "Gdzie byłeś wieczorem?" and cues[1].text == "Dobrze."
    assert "do diabła" in srt.read_text(encoding="utf-8")                 # napisy zostają pełne
    assert t.lektor_script(srt, None, tmp_path / "x.srt") == (srt, 0)


def test_watch_extras_ai_title_exclusion_plex(tmp_path, monkeypatch):
    monkeypatch.setattr(t, "OUT", {**t.OUT, "code": "pl"})
    assert t.track_title() == "Polski (AI)"
    assert t.is_own_subtitle({"tags": {"title": "Polski"}}) and t.is_own_subtitle({"tags": {"title": "Polski (AI)"}})
    monkeypatch.setenv("MKV_AI_MARK", "0")
    assert t.track_title() == "Polski"
    (tmp_path / "A").mkdir()
    (tmp_path / "B" / "S1").mkdir(parents=True)
    for f in ("A/a.mkv", "B/b.mkv", "B/S1/c.mkv"):
        (tmp_path / f).write_bytes(b"x")
    (tmp_path / "B" / ".nie_tlumacz").write_text("")
    assert [f.name for f in t.collect([str(tmp_path)], True)] == ["a.mkv"]   # B i jego podfoldery pominięte
    monkeypatch.setenv("MKV_PLEX_PATH_MAP", "Y:\\=/mnt/user/")
    assert t.plex_path("Y:\\plex\\Serial\\Season 01") == "/mnt/user/plex/Serial/Season 01"
    assert t.plex_refresh(["Y:\\plex"]) == 0                                   # bez PLEX_URL/PLEX_TOKEN nic
    monkeypatch.setenv("PLEX_URL", "http://plex:32400")
    monkeypatch.setenv("PLEX_TOKEN", "abc")
    calls = []

    def opener(url):
        calls.append(url)
        return (b'<MediaContainer><Directory key="1"><Location path="/mnt/user/plex/Rosyjskie"/></Directory>'
                b'<Directory key="2"><Location path="/mnt/user/plex/Filmy"/></Directory></MediaContainer>')

    assert t.plex_refresh(["Y:\\plex\\Rosyjskie\\Serial"], opener) == 1
    assert calls[-1] == "http://plex:32400/library/sections/1/refresh?path=/mnt/user/plex/Rosyjskie/Serial"
    assert all("abc" not in c for c in calls)                                 # token tylko w nagłówku


def test_series_settings_coverage_reason(tmp_path, monkeypatch):
    import argparse
    monkeypatch.setattr(t, "OUT", {**t.OUT, "code": "pl"})
    monkeypatch.setenv("MKV_GLOSSARY_DIR", str(tmp_path / "sl"))
    season = tmp_path / "Serial" / "Season 01"
    season.mkdir(parents=True)
    for n in (1, 2, 3):
        (season / f"Serial - S01E0{n}.mkv").write_bytes(b"x")
    (season / "Serial - S01E01.pl.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nTak.\n", encoding="utf-8")
    video = season / "Serial - S01E02.mkv"
    gpath = t.glossary_file(video)
    t.save_glossary(gpath, {}, ustawienia={"asr": "whisper", "lektor": "", "zle": 1, "source": "xx"})
    assert t.series_settings(video) == {"asr": "whisper", "lektor": ""}
    args = t.apply_series_settings(video, argparse.Namespace(asr="gigaam+whisper", lektor="piper", source="auto"))
    assert args.asr == "whisper" and args.lektor is None and args.source == "auto"
    report = tmp_path / "raport.csv"
    report.write_text(f"data;ocena;kwestii;uwagi;plik\n2026;Do sprawdzenia;10;x;{season / 'Serial - S01E02.mkv'}\n",
                      encoding="utf-8-sig")
    g = t.library_coverage([str(tmp_path / "Serial")], report)[tmp_path / "Serial"]
    assert (g["files"], g["done"], g["check"]) == (3, 2, 1) and [f.name for f in g["missing"]] == ["Serial - S01E03.mkv"]
    a = t.reason_key("nie da się podmienić oryginału (Y:\\plex\\a.mkv) — plik „Serial S01E02.mkv” 1234 MB")
    b = t.reason_key("nie da się podmienić oryginału (Y:\\plex\\b.mkv) — plik „Inny S03E09.mkv” 99 MB")
    assert a == b and "Serial" not in a


# X17: zdarzenia z dziennika produkcyjnego (komunikaty skrócone, bez ścieżek) — program ma je klasyfikować tak:
@pytest.mark.parametrize("text, kind", [
    ("importlib.metadata.PackageNotFoundError: No package metadata was found for onnx-asr", "ToolDown"),
    ("ModuleNotFoundError: No module named 'onnx_asr.preprocessors.numpy_preprocessor'", "ToolDown"),
    ("torch.AcceleratorError: CUDA error: unknown error", "TransientError"),
    ("requests.exceptions.ConnectionError: (ProtocolError('Connection aborted.', "
     "RemoteDisconnected('Remote end closed connection without response'))", "TransientError"),
    ("TypeError: CometModel.predict() got an unexpected keyword argument 'enable_progress_bar'", "FatalError"),
    ("", "TransientError"),                                          # proces padł bez opisu
])
def test_production_helper_errors(text, kind, monkeypatch):
    monkeypatch.setattr(t, "stop_helper", lambda: None)
    assert t.helper_error(text, empty_is_tool=True).__name__ == kind


def test_production_missing_file_and_run_log(tmp_path, monkeypatch):
    import argparse
    monkeypatch.setattr(t, "RUNS_FILE", tmp_path / "przebiegi.jsonl")
    monkeypatch.setattr(t, "wait_for_share", lambda p: None)
    monkeypatch.setenv("MKV_TEST_X", "1")
    monkeypatch.setenv("MKV_SECRET_TOKEN", "tajne")
    gone = tmp_path / "Метод - S01E02.mkv"                            # plik przeniesiony, a wciąż w kolejce
    args = argparse.Namespace(target="pl", lektor=None, asr="gigaam+whisper", force=False)
    with pytest.raises(t.FatalError, match="nie istnieje"):
        t.process(gone, args, None)
    rec = json.loads((tmp_path / "przebiegi.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert rec["wynik"].startswith("Błąd: FatalError") and rec["opcje"]["asr"] == "gigaam+whisper"
    assert rec["env"].get("MKV_TEST_X") == "1" and "MKV_SECRET_TOKEN" not in rec["env"] and rec["wersja"] == t.VERSION


def test_production_kiwi_failure_falls_back(monkeypatch):
    monkeypatch.setenv("MKV_KIWI", "1")
    monkeypatch.setattr(t, "_kiwi", {"off": False})
    monkeypatch.setattr(t, "ollama_unload", lambda: None)

    def broken(cmd):
        raise t.FatalError("narzędzie audio zakończyło się błędem: TypeError: CometModel.predict() got an "
                           "unexpected keyword argument 'enable_progress_bar'")

    monkeypatch.setattr(t, "run_helper", broken)
    assert t.kiwi_score([("а", "a")]) is None and t._kiwi["off"]          # jeden błąd — dalej bez drugiej oceny
    assert t.kiwi_score([("б", "b")]) is None


def test_translation_memory(tmp_path, monkeypatch):
    """E6: pamięć tłumaczeń serialu — podobne zatwierdzone pary jako przykłady, bez par z tego samego odcinka."""
    path = tmp_path / "slowniczek.json"
    pairs = [("Товарищ майор, разрешите доложить обстановку", "Towarzyszu majorze, pozwólcie zameldować sytuację"),
             ("Где ты был вчера вечером, скажи честно?", "Gdzie byłeś wczoraj wieczorem, powiedz szczerze?")]
    assert t.remember_pairs(path, "S01E01", pairs) == 2
    assert t.remember_pairs(path, "S01E02", [("Опять эта погода, опять дождь целый день", "Znowu ta pogoda, cały dzień deszcz")]) == 1
    t.remember_pairs(path, "S01E01", pairs[:1])                      # ponowne tłumaczenie odcinka zastępuje jego pary
    stored = t.load_glossary_data(path)["pamiec"]
    assert len(stored) == 2 and {p[2] for p in stored} == {"S01E01", "S01E02"}
    memory = t.TranslationMemory(stored, episode="S01E03")
    ex = memory.examples(["Товарищ майор, разрешите доложить!"])
    assert ex and ex[0][1].startswith("Towarzyszu majorze")
    assert memory.examples(["Совсем другая история про кошку"]) == []
    assert len(t.TranslationMemory(stored, episode="S01E01")) == 1      # odcinek nie podpowiada sam sobie


def test_translation_memory_in_prompt(tmp_path, monkeypatch):
    """E6: przykłady z pamięci trafiają do partii, a dobre pary z odcinka — do słowniczka."""
    path = tmp_path / "slowniczek.json"
    t.remember_pairs(path, "S01E01", [("Товарищ майор, разрешите доложить обстановку", "Towarzyszu majorze, melduję")])
    seen = []

    class Eng:
        batch_size, parallel, lang, episode = 10, 1, "ru", "S01E02"

        def translate(self, texts, context=None):
            seen.append(context)
            return ["Towarzyszu majorze, pozwólcie zameldować, że wszystko gotowe" if "майор" in x
                    else "Zwykła kwestia do przetłumaczenia teraz" for x in texts]

    monkeypatch.setattr(t, "qe_score", lambda pairs: [1.0] * len(pairs))
    monkeypatch.setattr(t, "repair_segments", lambda flat, done, eng, lang, bad: (done, 0, 0))
    monkeypatch.setattr(t, "qe_verify", lambda flat, before, done, old, bad, lang, eng: (done, 0, {}))
    monkeypatch.setattr(t, "fix_first_person", lambda flat, done, g, e, l: (done, 0, 0))
    monkeypatch.setattr(t, "series_context", lambda *a: None)
    cues = [t.Cue("00:00:01,000", "00:00:05,000", "", "Товарищ майор, разрешите доложить: всё готово"),
            t.Cue("00:00:06,000", "00:00:10,000", "", "Обычная реплика для перевода сейчас")]
    t.translate_cues(cues, Eng(), glossary=path, quality={})
    assert seen[0]["przyklady"] and seen[0]["przyklady"][0][1] == "Towarzyszu majorze, melduję"
    stored = t.load_glossary_data(path)["pamiec"]
    assert any(p[2] == "S01E02" and "майор" in p[0] for p in stored)


def test_asr_names_for_voting(tmp_path):
    """E4: imiona do rozpoznawania mowy — częste i zablokowane klucze słowniczka, bez krótkich rdzeni."""
    path = tmp_path / "s.json"
    t.save_glossary(path, {"Кулибин": {"pisownia": "Kulibin", "warianty": {"Kulibin": 5}},
                           "Аба": {"pisownia": "Abaj", "warianty": {"Abaj": 9}},
                           "Тарас": {"pisownia": "Taras", "warianty": {"Taras": 1}, "zablokuj": True},
                           "Пётр": {"pisownia": "Piotr", "warianty": {"Piotr": 1}}})
    assert t.asr_names(path) == ["Тарас", "Кулибин"]
    assert t.ASR_ENGINES["gigaam+v4+whisper"] == "rover"


def test_whole_cyrillic_word_is_flagged():
    src = "Влез в первую попавшуюся квартиру и всё перевернул."
    assert "w języku oryginału" in t.segment_issues(src, "Włamał się do pierwszej lepszej квартиры i wszystko wywrócił.", "ru")
    assert not t.segment_issues("Это буква Ъ в конце слова.", "To litera Ъ na końcu słowa.", "ru")


def test_fix_foreign_asks_model_then_falls_back(monkeypatch):
    class Fake(t.OllamaEngine):
        def __init__(self, answers):
            self.answers, self.asked, self.variants = answers, [], {}

        def _chat(self, messages, attempt=1, fmt=None):
            ask = json.loads(messages[1]["content"])
            if "kwestia" in ask:                                             # krok „kilka wersji innymi słowami”
                return json.dumps({"wersje": self.variants.get(ask["kwestia"], [])}, ensure_ascii=False)
            self.asked.append(ask["napis"])
            first = json.dumps({"napis": ask["napis"]}, ensure_ascii=False)       # model poprawia się w tej samej odpowiedzi
            good = json.dumps({"napis": self.answers.get(ask["napis"], ask["napis"])}, ensure_ascii=False)
            return f"```json\n{first}\n```\n\nPoprawka:\n```json\n{good}\n```"

    flat = ["Влез в чужую квартиру и ушёл.", "Впрочем, это уже детали.", "Дело Олега из УБОП.", "Он сел в салоне.", "Привет."]
    done = ["Włamał się do cudzej квартиры i wyszedł.", "Wпрочем, to już szczegóły.", "Sprawa Oлега z UBOП.",
            "Usiadł w салоnie.", "Cześć."]
    eng = Fake({"Włamał się do cudzej [...] i wyszedł.": "Włamał się do cudzego mieszkania i wyszedł."})
    monkeypatch.setattr(t, "repair_engine", lambda main: eng)
    out, fixed, found = t.fix_foreign(flat, done, eng, "ru")
    assert out[0] == "Włamał się do cudzego mieszkania i wyszedł."        # poprawka modelu
    assert out[1] == "Zresztą, to już szczegóły." and out[2] == "Sprawa Olega z UBOP."    # awaryjnie bez modelu
    assert out[3] == done[3] and out[4] == "Cześć."                        # zwykłego słowa nie zgadujemy
    assert (fixed, found) == (3, 4) and done[3] in eng.asked and "Usiadł w [...]." in eng.asked
    # model zawsze skleja ten sam wyraz: pomaga dopiero inne sformułowanie (pierwsza wersja bez cyrylicy)
    src, bad = "Я сразу заподозрила Павла.", "Od razu zapдозrzyłam Pawła."
    eng.variants[src] = ["Od razu zapдозrzyłam Pawła.", "Od razu podejrzewałam Pawła.", "Pomyślałam o Pawle."]
    assert t.fix_foreign([src], [bad], eng, "ru") == (["Od razu podejrzewałam Pawła."], 1, 1)
