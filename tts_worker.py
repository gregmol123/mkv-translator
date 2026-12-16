#!/usr/bin/env python3
"""Lektorzy z osobnego środowiska tts_env (transformers 5): Chatterbox Multilingual V3, Higgs TTS 3, ZONOS3-Mini.

Uruchamiany przez audio_tools.py (proces audio_env): dostaje plik JSON z zadaniami [{"text": ..., "out": ...npy}],
nagrywa każdą kwestię i zapisuje ją jako int16 .npy (częstotliwość: RATES[silnik]). Model wczytuje się raz na
wywołanie. Głos: plik WAV z próbką (klonowanie) — przy Higgs także tekst próbki (--voice-text) poprawia podobieństwo.

  tts_env\\Scripts\\python.exe tts_worker.py --engine chatterbox --jobs zadania.json --voice lektor.wav
"""
import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np

RATES = {"chatterbox": 24000, "higgs": 24000, "zonos": 44100}
ZONOS_RATE, ZONOS_MAX_RATE, ZONOS_MIN_RATE = 15.5, 22.0, 9.0   # tempo ZONOS: zwykłe, najszybsze, dolna granica limitu
# przypięte wersje kodu z Hugging Face (trust_remote_code) — przejrzane 15.12.2026
HIGGS_REPO, HIGGS_REV = "multimodalart/higgs-audio-v3-tts-4b-transformers", "30f01593ee6a12efa586c92455afe4b76e45095d"
ZONOS_REPO, ZONOS_REV = "Zyphra/ZONOS3-Mini-hf", "e39d30df560125d9c434acd5cb0e83e4c2d64e0d"


def load_voice(path):
    import soundfile as sf
    wav, sr = sf.read(path, dtype="float32", always_2d=True)
    return wav.T, sr                          # [kanały, próbki]


class Chatterbox:
    def __init__(self, voice, voice_text, device):
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS
        self.model = ChatterboxMultilingualTTS.from_pretrained(device=device, t3_model="v3")
        self.voice = voice

    def speak(self, text, seconds=None):
        wav = self.model.generate(text, language_id="pl", audio_prompt_path=self.voice or None)
        return wav.squeeze().float().cpu().numpy()


class Higgs:
    def __init__(self, voice, voice_text, device):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        self.tok = AutoTokenizer.from_pretrained(HIGGS_REPO, revision=HIGGS_REV)
        self.model = AutoModelForCausalLM.from_pretrained(HIGGS_REPO, revision=HIGGS_REV, trust_remote_code=True,
                                                          dtype=torch.bfloat16).to(device).eval()
        self.ref = None
        if voice:
            wav, sr = load_voice(voice)
            self.ref = (torch.from_numpy(wav), sr)
        self.voice_text = voice_text

    def speak(self, text, seconds=None):
        kw = {"temperature": 0.7, "top_p": 0.95}
        if self.ref is not None:
            kw.update(reference_audio=self.ref[0], reference_sample_rate=self.ref[1], reference_text=self.voice_text or None)
        return self.model.generate_speech(text, self.tok, **kw).float().numpy()


class Zonos:
    def __init__(self, voice, voice_text, device):
        import torch
        from transformers import AutoModel
        self.model = AutoModel.from_pretrained(ZONOS_REPO, revision=ZONOS_REV, trust_remote_code=True,
                                               dtype=torch.bfloat16).to(device).eval()
        self.kw = {}
        if voice and Path(voice).exists():
            wav, sr = load_voice(voice)
            self.kw["speaker_embedding"] = self.model.embed_speaker(wav, sr)
        elif voice:
            self.kw["voice"] = voice          # głos z wydania (np. "Wyatt") — angielski akcent

    def speak(self, text, seconds=None):
        size = len(text.encode("utf-8"))
        # tempo (bajty UTF-8 na sekundę) dopasowane do czasu na kwestię: bez tego ZONOS mówi wolno, a ok. 10% klipów
        # „rozjeżdża się” (model nie kończy) — stąd też limit długości: najwyżej ZONOS_MIN_RATE bajtów/s + 1 s
        rate = min(ZONOS_MAX_RATE, max(ZONOS_RATE, size / max(0.5, 0.9 * seconds))) if seconds else ZONOS_RATE
        frames = max(45, int(15 * (size / ZONOS_MIN_RATE + 1.0)))   # 15 ramek kodeka na sekundę, co najmniej 3 s
        # (krótkie „Tak.”, „Hura!” przy ciaśniejszym limicie wychodziły puste)
        out = self.model.generate(text, language="pl", condition_values={"speaking_rate": rate},
                                  max_new_frames=frames, **self.kw)
        return np.asarray(out.waveform, dtype=np.float32)


ENGINES = {"chatterbox": Chatterbox, "higgs": Higgs, "zonos": Zonos}
NAMES = {"chatterbox": "Chatterbox V3", "higgs": "Higgs TTS 3", "zonos": "ZONOS3-Mini"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", choices=list(ENGINES), required=True)
    ap.add_argument("--jobs", required=True)
    ap.add_argument("--voice", default="")
    ap.add_argument("--voice-text", default="")
    args = ap.parse_args()
    import torch
    device = "cuda" if torch.cuda.is_available() else "cpu"
    jobs = json.loads(Path(args.jobs).read_text(encoding="utf-8"))
    print(f"    {NAMES[args.engine]} ({device}) — wczytuję model...", flush=True)
    engine = ENGINES[args.engine](args.voice, args.voice_text, device)
    for n, job in enumerate(jobs, 1):
        audio = engine.speak(job["text"], job.get("seconds"))
        out = Path(job["out"])
        tmp = out.with_suffix(".tmp.npy")
        np.save(tmp, (np.clip(audio, -1, 1) * 32767).astype(np.int16))
        os.replace(tmp, out)
        print(f"\r    {NAMES[args.engine]}: nagrano {n}/{len(jobs)}", end="", flush=True)
    print(flush=True)


if __name__ == "__main__":
    sys.exit(main())
