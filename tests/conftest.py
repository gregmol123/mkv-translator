import pytest


@pytest.fixture(autouse=True)
def no_second_metric(monkeypatch):
    """Testy nie uruchamiają prawdziwego CometKiwi (proces audio, model 2,3 GB) — chyba że test podstawi własny."""
    monkeypatch.setenv("MKV_KIWI", "0")


@pytest.fixture(autouse=True)
def runs_file_in_tmp(monkeypatch, tmp_path):
    """X17: zapis konfiguracji przebiegu z testów trafia do katalogu tymczasowego, nie do przebiegi.jsonl programu."""
    import translate_mkv
    monkeypatch.setattr(translate_mkv, "RUNS_FILE", tmp_path / "przebiegi.jsonl")
