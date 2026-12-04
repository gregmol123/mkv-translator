"""Testy czystych funkcji programu (bez Ollamy i karty graficznej): python -m pytest tests"""
import json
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
