#!/usr/bin/env python3
"""Narzędzia audio dla MKV Translator — uruchamiane Pythonem ze środowiska audio_env.

    audio_tools.py transcribe <dźwięk.wav> <wynik.srt> [--engine whisper|gigaam] [--separate]
                                                            rosyjska mowa -> napisy
    audio_tools.py tts <napisy.srt> <wynik.wav> --engine piper|xtts [--voice ...]
                                                            polskie napisy -> ścieżka lektora
    audio_tools.py check                                    kontrola modeli, pobranie brakujących plików
    audio_tools.py serve                                    polecenia z wejścia, modele zostają w pamięci
"""
import argparse
import importlib
import threading
import time
import traceback
import hashlib
import json
import os
import re
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parent
MODELS = BASE / "audio_models"
# modele trzymamy przy programie, nie w profilu użytkownika
os.environ.setdefault("HF_HOME", str(MODELS / "hf"))
os.environ.setdefault("TTS_HOME", str(MODELS))
os.environ.setdefault("COQUI_TOS_AGREED", "1")   # licencja CPML (niekomercyjna) zaakceptowana przy instalacji
# zmienna ustawiana przez antywirusy (np. Avast) wywraca OpenSSL w Pythonie: "no OPENSSL_Applink"
os.environ.pop("SSLKEYLOGFILE", None)
try:
    # certyfikaty z magazynu Windows — inaczej pobieranie modeli pada, gdy antywirus skanuje HTTPS
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

WHISPER_MODEL = "large-v3"
XTTS_MODEL = "tts_models/multilingual/multi-dataset/xtts_v2"
PIPER_VOICE = "pl_PL-darkman-medium"
XTTS_VOICE = "Damien Black"
# konwencja polskiego lektora: wchodzi chwilę po oryginale i nie brzmi na przyspieszonego
LEKTOR_DELAY = 0.6       # s — o tyle lektor wchodzi po początku kwestii (oryginał zdąży się zacząć)
MAX_SPEEDUP = 1.15       # o ile najwyżej przyspieszyć kwestię, która nie mieści się w czasie
LAG_SPEEDUP = 1.15       # ...także gdy lektor jest już spóźniony (wcześniej 1,8× — wyraźnie „przewijany” głos)
# podział na kwestie wg norm Netflix PL (B4)
MAX_CUE_CHARS = 84      # dwie linie po 42 znaki
MAX_CUE_SECONDS = 7.0
MIN_CUE_SECONDS = 0.83  # 20 klatek przy 24 kl./s
CUE_GAP = 0.083         # przerwa 2 klatki między kwestiami
CUE_TAIL = 0.4          # napis zostaje chwilę po ostatnim słowie
LONG_PAUSE = 1.0        # dłuższa pauza zawsze kończy kwestię

# język komunikatów: ten sam słownik co w translate_mkv.py, język przekazuje MKV_UI_LANG
try:
    from ui_en import EN
except ImportError:
    EN = {}
EDGE_RE = re.compile(r"(\s*)(.*?)(\s*)$", re.S)


def tr(text, *args):
    if os.environ.get("MKV_UI_LANG", "pl") != "pl":
        lead, core, trail = EDGE_RE.match(text).groups()
        text = lead + EN.get(core, core) + trail
    return text.format(*args) if args else text


TIMING_RE = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")


ERROR_LOG = BASE / "audio_blad.txt"           # pełne opisy błędów narzędzi audio


def log_error(stage):
    """Dopisuje do pliku pełny opis bieżącego wyjątku — sam ostatni wiersz nie mówi, co zawiodło."""
    try:
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')}  {stage}  {' '.join(sys.argv[1:])}\n")
            f.write(traceback.format_exc())
    except OSError:
        pass


_models = {}   # wczytane modele; w trybie "serve" zostają w pamięci między kolejnymi plikami
END_MARK = "\x1eKONIEC"                       # w trybie "serve": koniec polecenia, dalej kod wyniku i opis błędu
# X3: strażnik etapów — program nadrzędny dostaje znacznik etapu z limitem czasu i co minutę sygnał życia
STAGE_MARK, LIFE_MARK = "\x1eETAP", "\x1eZYJE"
LOAD_LIMIT = 600                              # s — wczytanie jednego modelu (z dysku, bez pobierania)
LIFE_EVERY = 60
_marks = {"on": False}                        # znaczniki tylko w trybie "serve" (czyta je translate_mkv.py)


def stage(limit, name=""):
    """Początek etapu z własnym limitem ciszy (s); 0 = limit domyślny programu nadrzędnego."""
    if _marks["on"]:
        print(f"\n{STAGE_MARK} {int(limit)} {name}", flush=True)


_parked = {}   # X4: modele odłożone z karty do RAM na czas tłumaczenia (wracają na kartę w kilka sekund)
PARK_MIN_FREE_GB = 8                          # tyle RAM musi zostać wolne po odłożeniu modelu, inaczej jest zwalniany


def free_ram_gb():
    try:
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        st = Status()
        st.dwLength = ctypes.sizeof(Status)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
        return st.ullAvailPhys / 1e9
    except Exception:
        try:
            return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1e9
        except (ValueError, OSError, AttributeError):
            return 0.0


def _movable(obj):
    """Części modelu, które da się przenieść między kartą a RAM: moduły PyTorch, potoki pyannote, Whisper
    (CTranslate2). Zwraca listę albo None (np. sesje ONNX — te są zwalniane i wczytywane od nowa)."""
    try:
        import torch
    except ImportError:
        return None
    if isinstance(obj, (tuple, list)):
        parts = [p for o in obj for p in (_movable(o) or [])]
        return parts or None
    if isinstance(obj, torch.nn.Module) or type(obj).__module__.startswith("pyannote") and hasattr(obj, "to"):
        return [obj]
    inner = getattr(obj, "model", None)
    if inner is not None and hasattr(inner, "unload_model") and hasattr(inner, "load_model"):
        return [inner]                        # faster-whisper: ctranslate2.models.Whisper
    if inner is not None and hasattr(getattr(inner, "model", None), "unload_model"):
        return [inner.model]                  # BatchedInferencePipeline -> WhisperModel -> Whisper
    if isinstance(inner, torch.nn.Module):
        return [inner]                        # opakowanie z modułem w środku (np. Qwen3ForcedAligner)
    return None


def _move(part, device):
    import torch
    if hasattr(part, "unload_model"):
        loaded = getattr(part, "model_is_loaded", None)
        if device == "cpu" and loaded is not False:
            part.unload_model(to_cpu=True)
        elif device != "cpu" and loaded is not True:
            part.load_model()
    else:
        part.to(torch.device(device))


def _size_gb(parts):
    total = 0
    for p in parts:
        if hasattr(p, "parameters"):
            total += sum(t.numel() * t.element_size() for t in p.parameters())
        else:
            total += 3e9                       # Whisper large-v3 w float16 — szacunek
    return total / 1e9


def cached(key, load):
    """Model z pamięci albo wczytany po raz pierwszy (load() wypisuje, że wczytuje)."""
    if key not in _models and key in _parked:     # X4: odłożony do RAM — wraca na kartę zamiast wczytywania z dysku
        obj, parts = _parked.pop(key)
        try:
            stage(LOAD_LIMIT, str(key[0]))
            for part in parts:
                _move(part, "cuda")
            _models[key] = obj
        except Exception:
            log_error(f"przywrócenie {key[0]} z RAM")
        finally:
            stage(0)
    if key not in _models:
        stage(LOAD_LIMIT, str(key[0]) if isinstance(key, tuple) else str(key))
        try:
            _models[key] = load()
        finally:
            stage(0)
    return _models[key]


def progress(label, done, total):
    print(f"\r    {label} {done}/{total}", end="", flush=True)


def srt_time(seconds):
    ms = max(0, round(seconds * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


# ---------------------------------------------------------------- halucynacje

# typowe "napisy-widma" Whispera (wyuczone z napisów w filmach z YouTube): pojawiają się w ciszy i przy muzyce
HALLUCINATION_RE = re.compile(
    r"субтитр\w*\s+(сделал|создавал|подготовил|делал)|редактор\s+субтитров|корректор\s+[А-ЯЁ]"
    r"|продолжение\s+следует|спасибо\s+за\s+просмотр|подписывайтесь\s+на\s+канал|ставьте\s+лайк"
    r"|dimatorzok|amara\.org|thanks?\s+(you\s+)?for\s+watching|subtitles?\s+by|please\s+subscribe"
    r"|like\s+and\s+subscribe|translated\s+by|transcript\s+by|www\.\S+\.(com|ru|org)",
    re.IGNORECASE)
MAX_REPEATS = 2                               # ta sama kwestia więcej razy z rzędu to zapętlenie, nie dialog


def drop_hallucinations(cues):
    """Usuwa napisy-widma, zapętlenia (ta sama kwestia > MAX_REPEATS razy z rzędu) i kwestie o bardzo
    niskiej pewności. cues: (start, koniec, tekst[, pewność]); zwraca (start, koniec, tekst, pewność) i liczbę usuniętych."""
    out, dropped, last, run = [], 0, None, 0
    for cue in cues:
        start, end, text = cue[:3]
        confidence = cue[3] if len(cue) > 3 else None
        key = re.sub(r"\W+", " ", text.lower()).strip()
        run = run + 1 if key and key == last else 1
        last = key
        # krótkie powtórki ("Да.", "Нет!") bywają prawdziwym dialogiem — zapętlenie liczy się dla dłuższych zdań
        looped = run > MAX_REPEATS and len(key) >= 12
        if HALLUCINATION_RE.search(text) or looped or confidence is not None and confidence < 0.3:
            dropped += 1
            continue
        out.append((start, end, text, confidence))
    return out, dropped


# ---------------------------------------------------------------- Whisper

def split_segment(words):
    """Dzieli rozpoznany fragment na kwestie o rozmiarze napisów: (start, koniec, tekst).

    Najpierw cięcia w długich pauzach; za długi kawałek dzielony w najlepszym miejscu: koniec zdania >
    przecinek/myślnik > dłuższa pauza, z wolą podziału bliżej środka i bez jednowyrazowych resztek."""
    groups, current = [], []
    for w in words:
        if current and w.start - current[-1].end > LONG_PAUSE:
            groups.append(current)
            current = []
        current.append(w)
    if current:
        groups.append(current)
    return [c for g in groups for c in _split_best(g)]


def _split_best(words):
    text = "".join(w.word for w in words).strip()
    if len(words) < 2 or len(text) <= MAX_CUE_CHARS and words[-1].end - words[0].start <= MAX_CUE_SECONDS:
        # pewność kwestii (B7): średnia pewność słów, gdy silnik ją podaje
        probs = [p for p in (getattr(w, "probability", None) for w in words) if p is not None]
        return [(words[0].start, words[-1].end, text, sum(probs) / len(probs) if probs else None)] if text else []
    best, best_score = 1, None
    for i in range(1, len(words)):
        left = "".join(w.word for w in words[:i]).rstrip()
        score = 3 if left.endswith((".", "!", "?", "…")) else 2 if left.endswith((",", ";", ":", "—", "–")) else 0
        score += 2 * min(max(0.0, words[i].start - words[i - 1].end), 1.0)
        score -= abs(len(left) - len(text) / 2) / max(1, len(text))   # bliżej środka = równiejsze kwestie
        if i < 2 or len(words) - i < 2:
            score -= 2                        # jednowyrazowa resztka na brzegu
        if best_score is None or score > best_score:
            best, best_score = i, score
    return _split_best(words[:best]) + _split_best(words[best:])


def load_wav(path):
    """Wczytuje 16-bitowy WAV (przygotowany przez ffmpeg) bez dekodera PyAV: (próbki × kanały, częstotliwość)."""
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            sys.exit("Oczekiwano 16-bitowego pliku WAV.")
        data = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        return data.reshape(-1, w.getnchannels()), w.getframerate()


def separate_vocals(audio, rate, device):
    """Oddziela głos od muzyki i efektów (Demucs); zwraca sam głos jako mono 16 kHz."""
    import torch
    import torchaudio.functional as F
    from demucs.apply import apply_model
    from demucs.pretrained import get_model

    def load():
        print(tr('    oddzielanie głosu od tła (Demucs) — wczytuję model...'), flush=True)
        return get_model("htdemucs").to(device).eval()

    model = cached(("demucs", device), load)  # wczytanie trwa ok. 35 s — w trybie "serve" tylko raz
    if rate != model.samplerate or audio.shape[1] != 2:
        sys.exit(tr("Demucs wymaga dźwięku stereo {0} Hz.", model.samplerate))
    vocals_at = model.sources.index("vocals")
    block = model.samplerate * 300            # po 5 minut, żeby nie trzymać całego filmu w pamięci
    parts = []
    for pos in range(0, len(audio), block):
        chunk = torch.from_numpy(audio[pos:pos + block].T.copy())
        ref = chunk.mean(0)
        mean, std = ref.mean(), ref.std() + 1e-8
        with torch.inference_mode():
            sources = apply_model(model, ((chunk - mean) / std)[None], device=device, split=True, overlap=0.25)[0]
        parts.append((sources[vocals_at] * std + mean).mean(0).cpu())
        done = min(100, round(100 * (pos + block) / len(audio)))
        print(tr('\r    oddzielanie głosu od tła: {0}%', done), end="", flush=True)
    print()
    torch.cuda.empty_cache()                  # bufory pośrednie; sam model zostaje w pamięci
    return F.resample(torch.cat(parts), rate, 16000).numpy()


ROFORMER_MODEL = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"   # BS-RoFormer (wokal), audio-separator


def separate_roformer(path, rate, device):
    """Oddziela głos modelem BS-RoFormer (B6, lepszy od htdemucs w testach separacji); zwraca mono 16 kHz."""
    import logging
    import torch
    import torchaudio.functional as F
    from audio_separator.separator import Separator
    out_dir = MODELS / "separator_out"

    def load():
        print(tr('    oddzielanie głosu od tła (BS-RoFormer) — wczytuję model...'), flush=True)
        sep = Separator(log_level=logging.WARNING, model_file_dir=str(MODELS / "separator"), output_dir=str(out_dir),
                        output_single_stem="Vocals", use_autocast=device == "cuda")
        sep.load_model(ROFORMER_MODEL)
        return sep

    sep = cached(("roformer", device), load)
    out_dir.mkdir(parents=True, exist_ok=True)
    print(tr('    oddzielanie głosu od tła (BS-RoFormer)...'), flush=True)
    files = [out_dir / Path(f).name for f in sep.separate(str(path))]
    try:
        vocals, vrate = load_wav(files[0])
    finally:
        for f in files:
            f.unlink(missing_ok=True)
    torch.cuda.empty_cache()
    mono = torch.from_numpy(vocals.mean(1).astype(np.float32))
    return F.resample(mono, vrate, 16000).numpy()


def use_torch_cuda_libs():
    """Udostępnia biblioteki CUDA dołączone do PyTorcha (dla ctranslate2 i onnxruntime); zwraca "cuda"/"cpu"."""
    import torch
    lib = Path(torch.__file__).parent / "lib"
    if str(lib) not in os.environ["PATH"]:    # w trybie "serve" wywoływane przy każdym pliku
        os.environ["PATH"] = f"{lib}{os.pathsep}{os.environ['PATH']}"
        os.add_dll_directory(str(lib))
    return "cuda" if torch.cuda.is_available() else "cpu"


def whisper_model(name, device):
    from faster_whisper import WhisperModel

    def load():
        print(tr('    Whisper {0} ({1}) — wczytuję model...', name, device), flush=True)
        return WhisperModel(name, device=device, compute_type="float16" if device == "cuda" else "int8")

    return cached(("whisper", name, device), load)


def whisper_cues(audio, args, device, words_out=None):
    """Kwestie Whispera (start, koniec, tekst, pewność); words_out: lista, do której trafiają wszystkie słowa."""
    model = whisper_model(args.model, device)
    # ustawienia nastawione na to, żeby nie gubić kwestii: czuły wykrywacz mowy (ciche dialogi, mowa
    # na tle muzyki), zachowywanie fragmentów o niskiej pewności i brak "ciągnięcia" poprzedniego tekstu,
    # przez które Whisper potrafi przeskoczyć dłuższy fragment
    options = dict(language=args.language, word_timestamps=True,
                   vad_filter=True, vad_parameters={"threshold": 0.25, "min_silence_duration_ms": 700, "speech_pad_ms": 500},
                   condition_on_previous_text=False, no_speech_threshold=0.85, log_prob_threshold=-1.5)
    if getattr(args, "hotwords", None):       # E4: imiona serialu jako podpowiedź dla dekodera
        options["hotwords"] = args.hotwords
    if args.whisper_batch:                    # B11: partie fragmentów naraz — kilka razy szybciej na mocnej karcie
        from faster_whisper import BatchedInferencePipeline
        pipe = cached(("whisper-batch", args.model, device), lambda: BatchedInferencePipeline(model))
        segments, info = pipe.transcribe(audio, beam_size=5, batch_size=args.whisper_batch, **options)
    else:
        segments, info = model.transcribe(audio, beam_size=8, hallucination_silence_threshold=2.0, **options)
    cues = []
    for seg in segments:
        # pewność fragmentu: średnie prawdopodobieństwo słów, a gdy go brak — z avg_logprob
        probs = [w.probability for w in seg.words or [] if w.probability is not None]
        confidence = sum(probs) / len(probs) if probs else 2.718 ** seg.avg_logprob
        if seg.avg_logprob < -1.0 and confidence < 0.4:
            confidence = 0.0                  # niska pewność dekodera i słów naraz — prawie zawsze widmo
        parts = split_segment(seg.words) if seg.words else [(seg.start, seg.end, seg.text.strip(), None)]
        # pewność kwestii z jej słów; fragment uznany za widmo (0.0) zostaje widmem w całości
        cues += [(*p[:3], 0.0 if confidence == 0.0 else p[3] if p[3] is not None else confidence) for p in parts]
        if words_out is not None and confidence > 0:
            words_out += seg.words or []
        done = round(100 * seg.end / info.duration) if info.duration else 100
        print(tr('\r    rozpoznawanie mowy: {0}%', min(100, done)), end="", flush=True)
    print()
    return cues


class Word:
    def __init__(self, word, start, end):
        self.word, self.start, self.end = word, start, end


PARAKEET_MODEL = "nemo-parakeet-tdt-0.6b-v3"   # onnx-asr; rosyjski, angielski, ukraiński i inne
# X14: GigaAM-v4 podaje czasy słów stale ok. 0,2 s za późno (pomiar 15.12 na 3×240 s: +195…+267 ms, v3: +40…+131,
# aligner: ok. +95); stała poprawka daje dokładność alignera bez jego kosztu. MKV_GIGAAM_SHIFT_MS nadpisuje.
GIGAAM_SHIFT = {"gigaam-v4-e2e-rnnt": 0.15, "gigaam-v4-rnnt": 0.15, "gigaam-v4-e2e-ctc": 0.15, "gigaam-v4-ctc": 0.15}


def gigaam_shift(name):
    value = os.environ.get("MKV_GIGAAM_SHIFT_MS")
    try:
        return float(value) / 1000 if value not in (None, "") else GIGAAM_SHIFT.get(name, 0.0)
    except ValueError:
        return GIGAAM_SHIFT.get(name, 0.0)


GIGAAM_MODEL = "gigaam-v3-e2e-rnnt"          # z interpunkcją i wielkimi literami — lepsze wejście dla tłumacza


VAD_SILENCE_MS, VAD_MAX_S = 250, 20           # cięcie mowy dla GigaAM: najkrótsza cisza i najdłuższy fragment


def silero_path(vad):
    """Folder z modelem Silero: "silero6" = v6 z pakietu silero-vad (mniej błędów na hałasie), "silero" = wbudowany."""
    if vad == "silero6":
        import silero_vad
        return Path(silero_vad.__file__).parent / "data"
    return None


def gigaam_cues(audio, device, name=GIGAAM_MODEL, silence_ms=VAD_SILENCE_MS, max_s=VAD_MAX_S, vad_name="silero",
                words_out=None):
    """GigaAM (wariant name z onnx-asr) z podziałem na fragmenty mowy przez Silero VAD."""
    import onnx_asr

    def load():
        print(tr('    {0} ({1}) — wczytuję model...', name, device), flush=True)
        cpu = ["CPUExecutionProvider"]
        # DEFAULT: bez tego cuDNN dobiera algorytm od nowa dla każdej długości fragmentu (kilkanaście razy wolniej)
        gpu = [("CUDAExecutionProvider", {"cudnn_conv_algo_search": "DEFAULT"})] if device == "cuda" else []
        return (onnx_asr.load_model(name, providers=gpu + cpu),
                onnx_asr.load_vad("silero", silero_path(vad_name), providers=cpu))

    model, vad = cached(("gigaam", name, vad_name, device), load)
    segments = model.with_vad(vad, threshold=0.25, min_silence_duration_ms=silence_ms, speech_pad_ms=150,
                              max_speech_duration_s=max_s).with_timestamps().recognize(audio, sample_rate=16000)
    total = len(audio) / 16000
    shift = gigaam_shift(name)
    cues = []
    for seg in segments:
        words = []
        logprobs = seg.logprobs or []
        stamps = [max(0.0, at - shift) for at in (seg.timestamps or [])]
        for n, (token, at) in enumerate(zip(seg.tokens or [], stamps)):
            if token.startswith(" ") or not words:
                words.append(Word(token, seg.start + at, seg.end))
                words[-1].logprobs = []
            else:
                words[-1].word += token       # dalszy kawałek tego samego słowa albo znak interpunkcyjny
            words[-1].last = seg.start + at
            if n < len(logprobs):
                words[-1].logprobs.append(logprobs[n])
        for w in words:                       # pewność słowa = średnie prawdopodobieństwo jego tokenów
            if w.logprobs:
                w.probability = float(np.exp(np.mean(w.logprobs)))
        # koniec słowa: krótko po jego ostatnim tokenie, nie dopiero na początku następnego (pauza to nie mowa)
        for prev, nxt in zip(words, words[1:]):
            prev.end = min(nxt.start, prev.last + 0.3)
        cues += split_segment(words) if words else [(seg.start, seg.end, seg.text.strip(), None)]
        if words_out is not None:
            words_out += words
        print(tr('\r    rozpoznawanie mowy: {0}%', min(100, round(100 * seg.end / total))), end="", flush=True)
    print()
    return cues


def merge_short(cues, gap=0.35, max_chars=MAX_CUE_CHARS, max_seconds=MAX_CUE_SECONDS):
    """Skleja sąsiednie króciutkie kwestie (VAD tnie mowę na każdej pauzie) w czytelne napisy.
    Po pytaniu nie skleja — odpowiedź zwykle mówi kto inny."""
    out = []
    for cue in cues:
        start, end, text = cue[:3]
        conf = cue[3] if len(cue) > 3 else None
        if out and start - out[-1][1] <= gap and len(out[-1][2]) + len(text) + 1 <= max_chars \
                and end - out[-1][0] <= max_seconds and not out[-1][2].rstrip().endswith("?"):
            prev = out[-1]
            if prev[3] is not None and conf is not None:   # pewność ważona długością tekstu
                conf = (prev[3] * len(prev[2]) + conf * len(text)) / (len(prev[2]) + len(text))
            out[-1] = (prev[0], end, f"{prev[2]} {text}", conf if conf is not None else prev[3])
        else:
            out.append((start, end, text, conf))
    return out


ALIGNER_MODEL = "Qwen/Qwen3-ForcedAligner-0.6B"
ALIGN_LANGS = {"ru": "Russian", "en": "English"}   # ukraińskiego aligner nie zna
ALIGN_BATCH = 32


def align_cues(audio, cues, language, device):
    """B10: dokładne granice kwestii z wymuszonego wyrównania (Qwen3-ForcedAligner): początek pierwszego
    i koniec ostatniego słowa w oknie kwestii ± 0,4 s. Kwestia, której wyrównanie zawiedzie, zostaje bez zmian."""
    if language not in ALIGN_LANGS or not cues:
        return cues
    import torch
    from qwen_asr import Qwen3ForcedAligner

    def load():
        print(tr('    wyrównanie czasów słów ({0}) — wczytuję model...', ALIGNER_MODEL), flush=True)
        return Qwen3ForcedAligner.from_pretrained(ALIGNER_MODEL, dtype=torch.bfloat16 if device == "cuda" else torch.float32,
                                                  device_map=device)

    model = cached(("aligner", device), load)
    out, moved = list(cues), 0
    for pos in range(0, len(cues), ALIGN_BATCH):
        batch, spans = [], []
        for k in range(pos, min(pos + ALIGN_BATCH, len(cues))):
            start, end = max(0.0, cues[k][0] - 0.4), cues[k][1] + 0.4
            batch.append((audio[int(start * 16000):int(end * 16000)], 16000))
            spans.append((k, start))
        try:
            results = model.align(audio=batch, text=[cues[k][2] for k, _ in spans],
                                  language=[ALIGN_LANGS[language]] * len(spans))
        except Exception:                     # np. za krótki fragment — ta partia zostaje z czasami rozpoznania
            log_error("align")
            continue
        for (k, offset), res in zip(spans, results):
            items = [it for it in getattr(res, "items", []) if it.end_time > it.start_time]
            if items:
                new = (offset + items[0].start_time, offset + items[-1].end_time)
                if new[1] - new[0] > 0.2:
                    out[k] = (new[0], new[1], *cues[k][2:])
                    moved += 1
        print(tr('\r    wyrównanie czasów słów: {0}/{1}', min(pos + ALIGN_BATCH, len(cues)), len(cues)), end="", flush=True)
    print()
    return out


DIAR_MODEL = "pyannote/speaker-diarization-community-1"
FEMALE_F0 = 165.0                             # Hz: mediana wysokości głosu, od której mówca uznawany jest za kobietę
DIALOG_MAX_CHARS = 2 * 42                     # dwie wypowiedzi z myślnikami mieszczą się w dwóch liniach


def diarize(audio, device):
    """B12: kto mówi kiedy (pyannote community-1, tryb "jeden mówca naraz"): lista (start, koniec, mówca).
    Model jest zablokowany warunkami licencji — wymaga tokenu HF_TOKEN zaakceptowanego przez użytkownika."""
    import torch
    from pyannote.audio import Pipeline
    token = os.environ.get("HF_TOKEN")
    if not token:
        print(tr('    rozpoznawanie mówców pominięte: brak tokenu HF_TOKEN (zob. README)'), flush=True)
        return []

    def load():
        print(tr('    rozpoznawanie mówców ({0}) — wczytuję model...', DIAR_MODEL), flush=True)
        pipe = Pipeline.from_pretrained(DIAR_MODEL, token=token)
        return pipe.to(torch.device(device))

    pipe = cached(("diar", device), load)
    print(tr('    rozpoznawanie mówców...'), flush=True)
    out = pipe({"waveform": torch.from_numpy(np.ascontiguousarray(audio, dtype=np.float32))[None], "sample_rate": 16000})
    ann = getattr(out, "exclusive_speaker_diarization", None) or getattr(out, "speaker_diarization", out)
    return [(seg.start, seg.end, spk) for seg, _, spk in ann.itertracks(yield_label=True)]


def speaker_genders(audio, turns):
    """Płeć mówców z wysokości głosu (mediana F0 z ich wypowiedzi): {mówca: "K"/"M"}; przybliżenie, nie pewnik."""
    import torch
    import torchaudio.functional as F
    pitches = {}
    for start, end, spk in turns:
        if end - start < 1.0:
            continue
        chunk = torch.from_numpy(np.ascontiguousarray(audio[int(start * 16000):int(end * 16000)], dtype=np.float32))
        f0 = F.detect_pitch_frequency(chunk, 16000, freq_low=70, freq_high=400)
        f0 = f0[(f0 > 70) & (f0 < 400)]
        if len(f0):
            pitches.setdefault(spk, []).append(float(f0.median()))
    return {spk: "K" if np.median(v) >= FEMALE_F0 else "M" for spk, v in pitches.items()}


def assign_speakers(cues, turns):
    """Mówca każdej kwestii: ten, który mówi najdłużej w jej czasie (None, gdy nikt)."""
    out = []
    for cue in cues:
        start, end = cue[0], cue[1]
        talk = {}
        for ts, te, spk in turns:
            overlap = min(end, te) - max(start, ts)
            if overlap > 0:
                talk[spk] = talk.get(spk, 0.0) + overlap
        out.append(max(talk, key=talk.get) if talk else None)
    return out


def dialog_merge(cues, speakers, gap=0.6):
    """Dwie krótkie, sąsiednie wypowiedzi różnych mówców -> jedna kwestia z myślnikami dialogowymi (norma napisów)."""
    out, spk_out = [], []
    k = 0
    while k < len(cues):
        a = cues[k]
        if k + 1 < len(cues):
            b = cues[k + 1]
            if speakers[k] and speakers[k + 1] and speakers[k] != speakers[k + 1] and b[0] - a[1] <= gap \
                    and len(a[2]) <= 42 and len(b[2]) <= 42 and b[1] - a[0] <= MAX_CUE_SECONDS \
                    and "\n" not in a[2] + b[2]:
                conf = [c[3] for c in (a, b) if len(c) > 3 and c[3] is not None]
                out.append((a[0], b[1], f"- {a[2]}\n- {b[2]}", min(conf) if conf else None))
                spk_out.append([speakers[k], speakers[k + 1]])
                k += 2
                continue
        out.append(a)
        spk_out.append([speakers[k]] if speakers[k] else [])
        k += 1
    return out, spk_out


def finish_cues(cues):
    """Wspólne wykończenie kwestii obu silników: sklejenie okruchów, ogon po ostatnim słowie, najkrótszy czas
    wyświetlania i przerwa 2 klatki przed następną kwestią (normy Netflix PL)."""
    cues = merge_short(sorted(cues, key=lambda c: c[0]))
    out = []
    for k, (start, end, text, conf) in enumerate(cues):
        nxt = cues[k + 1][0] if k + 1 < len(cues) else None
        shown = max(end + CUE_TAIL, start + MIN_CUE_SECONDS)
        if nxt is not None:
            shown = min(shown, nxt - CUE_GAP)
        out.append((start, max(shown, end), text, conf))
    return out


def to_mono16(audio, rate):
    """Miks do mono 16 kHz (dla Whispera, gdy GigaAM dostaje głos oddzielony Demucsem)."""
    import torch
    import torchaudio.functional as F
    mono = torch.from_numpy(audio.mean(1).astype(np.float32))
    return (F.resample(mono, rate, 16000) if rate != 16000 else mono).numpy()


ENSEMBLE_SIMILAR = 0.85                        # podobieństwo tekstów GigaAM i Whispera, od którego uznajemy zgodę


def norm_words(text):
    return " ".join(re.findall(r"[\w']+", text.lower().replace("ё", "е")))


def combine_asr(g_cues, w_words, w_cues):
    """Łączy dwa rozpoznania (B8): czasy i tekst kwestii z GigaAM, Whisper jako druga opinia.

    Zwraca (kwestie, warianty): warianty = {numer kwestii od 1: {"gigaam": ..., "whisper": ...}} tam, gdzie
    teksty się różnią — rozstrzyga je potem model językowy. Tekst, który ma tylko Whisper (GigaAM słyszy tam
    ciszę), jest odrzucany jako prawdopodobna halucynacja, chyba że Whisper jest go bardzo pewny."""
    import difflib
    # każde słowo Whispera trafia do jednej kwestii GigaAM: tej, w której leży jego środek, a gdy w żadnej —
    # do najbliższej w promieniu 0,6 s (czasy słów obu modeli różnią się o kilkaset ms, a słowa nie mogą
    # się dublować ani ginąć na granicach kwestii)
    owner = {}
    for k, w in enumerate(w_words):
        mid = (w.start + w.end) / 2
        dist = [(0 if s <= mid <= e else min(abs(mid - s), abs(mid - e)), n) for n, (s, e, *_) in enumerate(g_cues)]
        best = min(dist, default=(9, -1))
        if best[0] <= 0.6:
            owner.setdefault(best[1], []).append(k)
    rows, used = [], set()
    for n, (start, end, text, *_) in enumerate(g_cues):
        ws = owner.get(n, [])
        used.update(ws)
        w_text = "".join(w_words[k].word for k in ws).strip()
        differ = w_text and difflib.SequenceMatcher(None, norm_words(text), norm_words(w_text)).ratio() < ENSEMBLE_SIMILAR
        rows.append((start, end, text, {"gigaam": text, "whisper": w_text} if differ else None))
    only_whisper = kept = 0
    for start, end, text, confidence in w_cues:
        mine = [k for k, w in enumerate(w_words) if start - 0.01 <= w.start and w.end <= end + 0.01]
        if not mine or any(k in used for k in mine):
            continue
        only_whisper += 1
        if confidence >= 0.8 and len(text.split()) >= 3:   # wyraźna mowa, którą GigaAM przeoczył (np. szept)
            rows.append((start, end, text, None))
            kept += 1
    rows.sort(key=lambda r: r[0])
    variants = {n: r[3] for n, r in enumerate(rows, 1) if r[3]}
    print(tr('    dwa modele: {0} kwestii, rozbieżnych {1}, tylko Whisper: {2} (zostawione pewne: {3})',
             len(rows), len(variants), only_whisper, kept), flush=True)
    return [r[:3] for r in rows], variants


ROVER_MODELS = ("gigaam-v3-e2e-rnnt", "gigaam-v4-e2e-rnnt")   # E4: dwa GigaAM + Whisper = trzy głosy
NAME_MIN = 4                                  # E4: krótsze „imiona” ze słowniczka to zwykle ucięte rdzenie


def vote_key(word):
    return re.sub(r"[^\w]", "", word.lower().replace("ё", "е"))


def load_names(path):
    """E4: imiona serialu (oryginalna pisownia, po jednym w wierszu) — podpowiedź dla Whispera i głosowania."""
    if not path:
        return []
    try:
        names = [n.strip() for n in Path(path).read_text(encoding="utf-8").splitlines()]
    except OSError:
        return []
    return [n for n in dict.fromkeys(names) if len(n) >= NAME_MIN and re.fullmatch(r"[\w-]+", n)]


def owned_words(cues, words, radius=0.6):
    """Słowa innego modelu przypisane do kwestii (środek słowa w kwestii albo najbliższa w promieniu)."""
    owner = {}
    for w in words:
        mid = (w.start + w.end) / 2
        dist = [(0 if c[0] <= mid <= c[1] else min(abs(mid - c[0]), abs(mid - c[1])), n) for n, c in enumerate(cues)]
        best = min(dist, default=(9, -1))
        if best[0] <= radius:
            owner.setdefault(best[1], []).append(w)
    return owner


def _align(a, b):
    """Para słów: dla każdego słowa a — słowo b w tym samym miejscu albo None; wstawki b przed słowem a (indeks)."""
    import difflib
    ka, kb = [vote_key(w) for w in a], [vote_key(w) for w in b]
    match, inserts = [None] * len(a), {}
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ka, kb, autojunk=False).get_opcodes():
        if op == "equal" or (op == "replace" and i2 - i1 == j2 - j1):
            for k in range(i2 - i1):
                match[i1 + k] = b[j1 + k]
        elif op == "insert":
            inserts[i1] = b[j1:j2]
    return match, inserts


def _respell(old, new, name=False):
    """Nowe słowo z interpunkcją i wielką literą starego (GigaAM v3 ma najlepszą interpunkcję)."""
    m = re.match(r"^(\W*)(.*?)(\W*)$", old)
    core = re.sub(r"^\W+|\W+$", "", new)
    if m.group(2)[:1].isupper() or name:      # wielka litera na początku zdania i w imieniu
        core = core[:1].upper() + core[1:]
    return m.group(1) + core + m.group(3)


def rover_text(a, b, c, names=()):
    """E4: głosowanie słowo po słowie. a = słowa GigaAM v3 (szkielet, interpunkcja), b = GigaAM v4, c = Whisper.
    Zamiana słowa a, gdy b i c zgodnie słyszą inaczej albo gdy jeden z nich ma imię ze słowniczka, a a nie;
    słowo a znika, gdy oba pozostałe go nie mają, a a było niepewne; wstawka, gdy b i c wstawiają to samo.
    Zwraca (tekst, liczba zmian)."""
    stems = {vote_key(n)[:6] for n in names}
    is_name = lambda w: w is not None and len(vote_key(w)) >= NAME_MIN and vote_key(w)[:6] in stems
    mb, ib = _align(a, b)
    mc, ic = _align(a, c)
    out, changes = [], 0
    for i, word in enumerate(a + [None]):
        extra_b, extra_c = ib.get(i, []), ic.get(i, [])
        if extra_b and [vote_key(x) for x in extra_b] == [vote_key(x) for x in extra_c]:
            out += [x.strip() for x in extra_b]
            changes += 1
        if word is None:
            break
        wb, wc = mb[i], mc[i]
        ka, kb, kc = vote_key(word), wb and vote_key(wb), wc and vote_key(wc)
        if kb and kc and kb == kc and kb != ka:
            out.append(_respell(word, wc if re.sub(r"^\W+", "", wc)[:1].isupper() else wb, is_name(wb)))
            changes += 1
        elif not is_name(word) and (is_name(wb) and kb != ka or is_name(wc) and kc != ka):
            out.append(_respell(word, wb if is_name(wb) else wc, True))
            changes += 1
        elif wb is None and wc is None and b and c and getattr(word, "probability", 1.0) < 0.5 \
                and not re.search(r"[.!?…]$", word.strip()):
            changes += 1                      # dwa modele nic tu nie słyszą, a GigaAM v3 był niepewny
        else:
            out.append(word.strip())
    return " ".join(out).replace(" ,", ",").strip(), changes


class _W(str):
    """Słowo jako tekst z czasem i pewnością (dla rover_text)."""
    def __new__(cls, w):
        obj = str.__new__(cls, w.word)
        obj.start, obj.end, obj.probability = w.start, w.end, getattr(w, "probability", None) or 1.0
        return obj


def rover_cues(cues, a_words, b_words, c_words, names=()):
    """E4: kwestie GigaAM v3 (czasy, podział) z tekstem po głosowaniu trzech modeli."""
    own = {k: owned_words(cues, ws) for k, ws in (("a", a_words), ("b", b_words), ("c", c_words))}
    out, changed = [], 0
    for n, cue in enumerate(cues):
        a = [_W(w) for w in own["a"].get(n, [])]
        if not a:
            out.append(cue)
            continue
        text, k = rover_text(a, [_W(w) for w in own["b"].get(n, [])], [_W(w) for w in own["c"].get(n, [])], names)
        changed += k
        out.append((cue[0], cue[1], text or cue[2], *cue[3:]))
    print(tr('    głosowanie trzech modeli: zmieniono {0} słów w {1} kwestiach', changed, len(cues)), flush=True)
    return out


def transcribe(args):
    device = use_torch_cuda_libs()
    audio, rate = load_wav(args.audio)
    mix = None
    if args.separate:
        if args.engine in ("ensemble", "rover") or args.sep_mix:   # Whisper radzi sobie lepiej na miksie (B1)
            mix = to_mono16(audio, rate)
        if args.sep == "roformer":
            audio = separate_roformer(args.audio, rate, device)
        else:
            audio = separate_vocals(audio, rate, device)
        if args.sep_mix:                      # głos z domieszką oryginału: mniej zniekształceń z separacji
            n = min(len(audio), len(mix))
            audio = audio[:n] + args.sep_mix * mix[:n]
    elif rate != 16000 or audio.shape[1] != 1:
        sys.exit("Oczekiwano pliku WAV 16 kHz mono.")
    else:
        audio = audio[:, 0]
    if args.engine == "ensemble" and args.language == "ru":
        # B8 (wersja 2): dwa pełne zapisy — GigaAM (główny) i Whisper (<out>.whisper.srt, w partiach, z wyrównaniem
        # czasów); program wybiera potem lepszy zapis dla całych okien filmu (resolve_windows w translate_mkv.py)
        g_cues, _ = drop_hallucinations([c for c in gigaam_cues(audio, device, args.gigaam_model, args.vad_silence_ms,
                                                                 args.vad_max_s, args.vad) if c[2]])
        w_cues, _ = drop_hallucinations([c for c in whisper_cues(audio if mix is None else mix, args, device) if c[2]])
        if args.align:
            w_cues = align_cues(audio if mix is None else mix, w_cues, args.language, device)
        write_cues(finish_cues(g_cues), args.out)
        write_cues(finish_cues(w_cues), args.out + ".whisper.srt")
        print(tr('    rozpoznano {0} kwestii (GigaAM) i {1} (Whisper)', len(g_cues), len(w_cues)))
        return
    if args.engine == "rover" and args.language == "ru":
        # E4: GigaAM v3 (szkielet) i v4 na głosie z Demucsa, Whisper na miksie z imionami serialu jako podpowiedzią
        names = load_names(getattr(args, "names", None))
        args.hotwords = " ".join(names[:60]) or None
        a_words, b_words, c_words = [], [], []
        cues = gigaam_cues(audio, device, ROVER_MODELS[0], args.vad_silence_ms, args.vad_max_s, args.vad, a_words)
        gigaam_cues(audio, device, ROVER_MODELS[1], args.vad_silence_ms, args.vad_max_s, args.vad, b_words)
        whisper_cues(audio if mix is None else mix, args, device, c_words)
        cues = rover_cues([c for c in cues if c[2]], a_words, b_words, c_words, names)
        cues, dropped = drop_hallucinations(cues)
        write_cues(finish_cues(cues), args.out)
        print(tr('    rozpoznano {0} kwestii (głosowanie: GigaAM v3, GigaAM v4, Whisper)', len(cues)))
        return
    cues = None
    if args.engine == "parakeet":             # B11: NVIDIA Parakeet TDT v3 (25 języków europejskich)
        cues = gigaam_cues(audio, device, PARAKEET_MODEL, args.vad_silence_ms, args.vad_max_s, args.vad)
    if args.engine == "gigaam" and args.language == "ru":   # GigaAM zna tylko rosyjski
        # GigaAM potrafi sporadycznie paść przy wczytywaniu; ponawiamy, zamiast tracić gotowe oddzielenie głosu
        for attempt in range(1, 4):
            try:
                cues = gigaam_cues(audio, device, args.gigaam_model, args.vad_silence_ms, args.vad_max_s, args.vad)
                break
            except Exception as e:
                log_error(f"GigaAM, próba {attempt}")
                traceback.print_exc()
                _models.pop(("gigaam", args.gigaam_model, args.vad, device), None)   # następna próba wczytuje model od nowa
                print(tr('\n    GigaAM: błąd ({0}), próba {1} z 3', type(e).__name__, attempt), flush=True)
                importlib.invalidate_caches()
                time.sleep(5)
        if cues is None:
            print(tr('    GigaAM nie działa — rozpoznaję mowę Whisperem'), flush=True)
    if cues is None:
        cues = whisper_cues(audio, args, device)
    cues, dropped = drop_hallucinations([c for c in cues if c[2]])
    if dropped:
        print(tr('    usunięto {0} kwestii-widm (napisy z YouTube, zapętlenia, bardzo niska pewność)', dropped))
    if args.align:
        cues = align_cues(audio if mix is None else mix, cues, args.language, device)
    cues = finish_cues(cues)
    side = Path(args.out + ".mowcy.json")
    side.unlink(missing_ok=True)
    if args.diarize:                          # B12: mówcy, myślniki dialogowe i płeć mówiącego dla tłumacza
        voice = audio if mix is None else mix
        turns = diarize(voice, device)
        if turns:
            genders = speaker_genders(voice, turns)
            cues, spk = dialog_merge(cues, assign_speakers(cues, turns))
            side.write_text(json.dumps([[{"m": s, "p": genders.get(s)} for s in group] for group in spk]),
                            encoding="utf-8")
            n_dialog = sum(len(g) == 2 for g in spk)
            print(tr('    mówców: {0} ({1}), kwestii dialogowych z myślnikami: {2}', len(genders),
                     ", ".join(f"{k}={v}" for k, v in sorted(genders.items())), n_dialog), flush=True)
    write_cues(cues, args.out)
    print(tr('    rozpoznano {0} kwestii', len(cues)))


def write_cues(cues, out):
    """SRT (zapis atomowy) i obok <out>.pewnosc.json: pewność każdej kwestii (B7), gdy silnik ją podał."""
    tmp = Path(out + ".tmp")                   # zapis atomowy: przerwany nie zostawia niepełnego pliku
    with open(tmp, "w", encoding="utf-8") as f:
        for i, cue in enumerate(cues, 1):
            start, end, text = cue[:3]
            f.write(f"{i}\n{srt_time(start)} --> {srt_time(end)}\n{text}\n\n")
    os.replace(tmp, out)
    confidence = [round(c[3], 3) if len(c) > 3 and c[3] is not None else None for c in cues]
    side = Path(out + ".pewnosc.json")
    if any(c is not None for c in confidence):
        side.write_text(json.dumps(confidence), encoding="utf-8")
    else:
        side.unlink(missing_ok=True)


def detect(args):
    """Język mowy (Whisper, tylko fragmenty z mową); wynik "kod prawdopodobieństwo" w pliku args.out."""
    device = use_torch_cuda_libs()
    audio, rate = load_wav(args.audio)
    if rate != 16000 or audio.shape[1] != 1:
        sys.exit("Oczekiwano pliku WAV 16 kHz mono.")
    model = whisper_model(args.model, device)
    audio = audio[:, 0]
    window = 16000 * 30
    # każda 30-sekundowa próbka głosuje swoim językiem z wagą pewności; wynik: język i jego udział w głosach
    votes = {}
    for pos in range(0, max(1, len(audio) - window // 3), window):
        chunk = audio[pos:pos + window]
        try:
            lang, prob, _ = model.detect_language(chunk, vad_filter=True, language_detection_segments=1)
        except Exception:                     # próbka bez mowy (cisza, sama muzyka) nie głosuje
            continue
        votes[lang] = votes.get(lang, 0.0) + prob
    if not votes:
        sys.exit(tr("w próbkach dźwięku nie wykryto mowy"))
    lang = max(votes, key=votes.get)
    share = votes[lang] / sum(votes.values())
    Path(args.out).write_text(f"{lang} {share:.3f}", encoding="utf-8")
    summary = ", ".join(f"{k} {v / sum(votes.values()):.0%}" for k, v in sorted(votes.items(), key=lambda kv: -kv[1])[:3])
    print(tr('    rozpoznany język mowy: {0} (pewność {1:.0%}; głosy: {2})', lang, share, summary))


# ---------------------------------------------------------------- OCR napisów graficznych (PGS z Blu-ray)

def pgs_rle(data, width, height):
    """Dekoduje obraz PGS (RLE) do tablicy indeksów palety height × width."""
    img = np.zeros((height, width), np.uint8)
    x = y = i = 0
    n = len(data)
    while i < n and y < height:
        b = data[i]; i += 1
        if b:
            count, color = 1, b
        else:
            f = data[i]; i += 1
            if f == 0:                        # koniec linii
                x, y = 0, y + 1
                continue
            if f & 0x40:
                count = ((f & 0x3F) << 8) | data[i]; i += 1
            else:
                count = f & 0x3F
            if f & 0x80:
                color = data[i]; i += 1
            else:
                color = 0
        img[y, x:x + count] = color
        x += count
    return img


def pgs_frames(path):
    """Plansze napisów PGS: lista (start s, koniec s albo None, obraz w skali szarości: ciemny tekst na białym)."""
    import struct
    raw = Path(path).read_bytes()
    pos, palettes, objects, frames, current = 0, {}, {}, [], None
    while pos + 13 <= len(raw) and raw[pos:pos + 2] == b"PG":
        pts = struct.unpack(">I", raw[pos + 2:pos + 6])[0] / 90000
        kind, size = raw[pos + 10], struct.unpack(">H", raw[pos + 11:pos + 13])[0]
        seg = raw[pos + 13:pos + 13 + size]
        pos += 13 + size
        if kind == 0x16:                      # kompozycja: co i gdzie pokazać
            width, height = struct.unpack(">HH", seg[0:4])
            palette_id, count = seg[9], seg[10]
            placed, p = [], 11
            for _ in range(count):
                obj_id, _, flag, ox, oy = struct.unpack(">HBBHH", seg[p:p + 8])
                placed.append((obj_id, ox, oy))
                p += 16 if flag & 0x80 else 8
            if frames and frames[-1][1] is None:
                frames[-1][1] = pts           # poprzednia plansza znika (także przy pustej kompozycji)
            current = (pts, width, height, palette_id, placed) if placed else None
        elif kind == 0x14:                    # paleta: indeks -> (jasność, przezroczystość)
            pal = palettes.setdefault(seg[0], {})
            for p in range(2, len(seg) - 4, 5):
                pal[seg[p]] = (seg[p + 1], seg[p + 4])
        elif kind == 0x15:                    # obraz (może być w kilku kawałkach)
            obj_id, flags = struct.unpack(">H", seg[0:2])[0], seg[3]
            if flags & 0x80:
                w, h = struct.unpack(">HH", seg[7:11])
                objects[obj_id] = [w, h, bytearray(seg[11:])]
            elif obj_id in objects:
                objects[obj_id][2] += seg[4:]
        elif kind == 0x80 and current is not None:   # koniec zestawu: składamy planszę
            pts0, width, height, palette_id, placed = current
            pal = palettes.get(palette_id, {})
            lut_y = np.zeros(256, np.float32)
            lut_a = np.zeros(256, np.float32)
            for idx, (yy, aa) in pal.items():
                lut_y[idx], lut_a[idx] = yy, aa / 255
            parts = []
            for obj_id, ox, oy in placed:
                if obj_id in objects:
                    w, h, data = objects[obj_id]
                    parts.append((ox, oy, pgs_rle(bytes(data), w, h)))
            if parts:
                x0 = min(p[0] for p in parts); y0 = min(p[1] for p in parts)
                x1 = max(p[0] + p[2].shape[1] for p in parts); y1 = max(p[1] + p[2].shape[0] for p in parts)
                canvas = np.full((y1 - y0 + 20, x1 - x0 + 20), 255, np.uint8)
                for ox, oy, idx in parts:
                    # jasny tekst z ciemnym obrysem na przezroczystym tle -> ciemny tekst na białym
                    value = 255 - lut_y[idx] * lut_a[idx]
                    region = canvas[oy - y0 + 10:oy - y0 + 10 + idx.shape[0], ox - x0 + 10:ox - x0 + 10 + idx.shape[1]]
                    np.minimum(region, value.astype(np.uint8), out=region)
                frames.append([pts0, None, canvas])
            current = None
    return frames


OCR_CONTRACTIONS = {"Im": "I'm", "Ive": "I've", "Id": "I'd", "Youre": "You're", "youre": "you're", "Dont": "Don't",
                    "dont": "don't", "Cant": "Can't", "cant": "can't", "Wont": "Won't", "wont": "won't",
                    "Isnt": "Isn't", "isnt": "isn't", "Didnt": "Didn't", "didnt": "didn't", "Doesnt": "Doesn't",
                    "doesnt": "doesn't", "Thats": "That's", "thats": "that's", "Whats": "What's", "whats": "what's",
                    "Theyre": "They're", "theyre": "they're", "Hes": "He's", "Shes": "She's", "Youve": "You've",
                    "youve": "you've", "Wasnt": "Wasn't", "wasnt": "wasn't", "Couldnt": "Couldn't",
                    "couldnt": "couldn't", "Wouldnt": "Wouldn't", "wouldnt": "wouldn't", "Ill": "I'll"}


def ocr_cleanup(text, language):
    """Typowe pomyłki OCR w napisach: ';' zamiast ',', ':' zamiast '.', zgubione apostrofy (angielski)."""
    text = re.sub(r";(?=\s|$)", ",", text)
    text = re.sub(r"(?<=\w):(?=\s*$|\s*\n)", ".", text, flags=re.MULTILINE)
    text = re.sub(r"(?<=\w): (?=[A-ZА-ЯЁ])", ". ", text)       # "waste them: It's" -> "waste them. It's"
    text = re.sub(r"(?<![^\s\"(])\|(?![^\s,.!?'])", "I", text)  # pionowa kreska zamiast "I"
    text = re.sub(r":\.", ".", text).replace("_", ".")
    if language == "en":
        text = re.sub(r"\b[Il]Il\b|\bIIl\b", "I'll", text)
        text = re.sub(r"\b(go|no|Oh|oh|Hey|hey|Yes|yes|Come|come)l(?=\s|$)", r"\1!", text)   # "l" zamiast "!"
    if language == "en":
        text = re.sub(r"\b\w+\b", lambda m: OCR_CONTRACTIONS.get(m.group(), m.group()), text)
    return text


def ocr(args):
    """Napisy graficzne PGS (.sup) -> SRT przez EasyOCR na karcie graficznej."""
    import easyocr
    use_torch_cuda_libs()
    frames = pgs_frames(args.sup)
    if not frames:
        sys.exit(tr("w pliku nie ma plansz napisów PGS"))
    langs = {"ru": ["ru", "en"], "uk": ["uk", "en"]}.get(args.language, ["en"])

    def load():
        print(tr('    OCR (EasyOCR {0}) — wczytuję model...', '+'.join(langs)), flush=True)
        return easyocr.Reader(langs, gpu=True, model_storage_directory=str(MODELS / "easyocr"), verbose=False)

    reader = cached(("ocr", tuple(langs)), load)
    cues = []
    for n, (start, end, img) in enumerate(frames, 1):
        if img.shape[0] < 60:                 # małe litery czyta się lepiej po powiększeniu
            img = np.kron(img, np.ones((2, 2), np.uint8))
        found = reader.readtext(img, detail=1, paragraph=False)
        # wiersze: fragment należy do linii, gdy jego środek leży w jej pasie wysokości; w linii od lewej
        rows = []
        for box, text, _ in sorted(found, key=lambda r: min(p[1] for p in r[0])):
            top, bottom = min(p[1] for p in box), max(p[1] for p in box)
            mid = (top + bottom) / 2
            row = next((r for r in rows if r[0] <= mid <= r[1]), None)
            if row is None:
                rows.append([top, bottom, []])
                row = rows[-1]
            row[2].append((min(p[0] for p in box), text))
        lines = [" ".join(t for _, t in sorted(r[2])) for r in rows]
        text = ocr_cleanup("\n".join(l.strip() for l in lines if l.strip()), args.language)
        if text:
            if cues and cues[-1][2] == text and start - cues[-1][1] < 0.5:
                cues[-1][1] = end or start + 3    # ta sama plansza pokazana ponownie (np. zanikanie)
            else:
                cues.append([start, end or start + 3, text])
        progress(tr("OCR napisów: plansza"), n, len(frames))
    print()
    with open(args.out, "w", encoding="utf-8") as f:
        for i, (start, end, text) in enumerate(cues, 1):
            f.write(f"{i}\n{srt_time(start)} --> {srt_time(max(end, start + 0.5))}\n{text}\n\n")
    print(tr('    OCR: odczytano {0} kwestii z {1} plansz', len(cues), len(frames)))


# ---------------------------------------------------------------- lektor

def read_cues(path):
    """Zwraca listę (start w sekundach, tekst do przeczytania)."""
    cues = []
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    for block in re.split(r"\n\s*\n", text):
        lines = block.strip("\n").split("\n")
        for i, line in enumerate(lines[:2]):
            m = TIMING_RE.search(line)
            if m:
                h, mi, s, ms = (int(x) for x in m.groups()[:4])
                start = h * 3600 + mi * 60 + s + ms / 10 ** len(m.group(4))
                spoken = clean_for_speech(lines[i + 1:])
                if spoken:
                    cues.append((start, spoken))
                break
    return cues


def clean_for_speech(lines):
    out = []
    for line in lines:
        line = re.sub(r"<[^>]+>|\{\\[^}]*\}", "", line)          # znaczniki formatowania
        line = re.sub(r"[\[(][^\])]*[\])]", "", line)            # opisy dźwięków: [muzyka], (śmiech)
        line = re.sub(r"^\s*[-–—]\s*", "", line).strip(" ♪#")    # myślnik dialogowy
        if line:
            out.append(line)
    text = " ".join(out)
    return text if any(c.isalpha() for c in text) else ""


PIPER_VOICES = ["pl_PL-darkman-medium", "pl_PL-gosia-medium", "pl_PL-mc_speech-medium"]
GIGAAM_FILES = ["config.json", "v3_e2e_rnnt_encoder.onnx", "v3_e2e_rnnt_decoder.onnx", "v3_e2e_rnnt_joint.onnx",
                "v3_e2e_rnnt_vocab.txt"]
GIGAAM_V4_FILES = ["config.json", "v4_rnnt_e2e_encoder.onnx", "v4_rnnt_e2e_decoder.onnx", "v4_rnnt_e2e_joint.onnx",
                   "v4_rnnt_e2e_vocab.txt"]


def piper_model(voice):
    """Ścieżka do głosu Piper; brakujący głos (model albo jego opis .json) jest pobierany."""
    model = Path(voice) if voice.endswith(".onnx") else MODELS / "piper" / f"{voice}.onnx"
    if not model.exists() or not Path(str(model) + ".json").exists():
        print(tr('    pobieram głos Piper: {0}', voice), flush=True)
        model.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([sys.executable, "-m", "piper.download_voices", voice, "--data-dir", str(model.parent)],
                       check=True)
    return model


def check(args):
    """Sprawdza każdy składnik audio i dociąga brakujące pliki modeli; kod wyjścia 1, gdy coś nie działa."""
    failed = []

    def step(name, action):
        try:
            detail = action()
            print(tr('    ok    {0}{1}', name, ' — ' + detail if detail else ''), flush=True)
        except Exception as e:
            log_error(f"kontrola: {name}")
            failed.append(name)
            print(tr('    BŁĄD  {0}: {1}: {2}', name, type(e).__name__, str(e)[:200]), flush=True)

    def gpu():
        import torch
        device = use_torch_cuda_libs()
        if device != "cuda":
            raise RuntimeError(tr("PyTorch nie widzi karty graficznej (CUDA)"))
        import onnxruntime
        if "CUDAExecutionProvider" not in onnxruntime.get_available_providers():
            raise RuntimeError(tr("onnxruntime bez obsługi CUDA — GigaAM działałby na procesorze"))
        return torch.cuda.get_device_name(0)

    def whisper():
        from faster_whisper.utils import download_model
        folder = Path(download_model(WHISPER_MODEL))
        missing = [f for f in ("model.bin", "config.json", "tokenizer.json", "vocabulary.json")
                   if not (folder / f).exists()]
        if missing:
            raise FileNotFoundError(tr("brak plików: {0}", ", ".join(missing)))

    def gigaam():
        from huggingface_hub import snapshot_download
        folder = Path(snapshot_download("istupakov/gigaam-v3-onnx", allow_patterns=GIGAAM_FILES))
        snapshot_download("istupakov/silero-vad-onnx", allow_patterns=["config.json", "silero_vad.onnx"])
        missing = [f for f in GIGAAM_FILES if not (folder / f).exists()]
        if missing:
            raise FileNotFoundError(tr("brak plików: {0}", ", ".join(missing)))
        v4 = Path(snapshot_download("istupakov/gigaam-v4-onnx", allow_patterns=GIGAAM_V4_FILES))
        missing = [f for f in GIGAAM_V4_FILES if not (v4 / f).exists()]
        if missing:
            raise FileNotFoundError(tr("brak plików: {0}", ", ".join(missing)))
        import onnx_asr
        onnx_asr.load_vad("silero", providers=["CPUExecutionProvider"])

    def comet_kiwi():                         # X8: model z dostępem po akceptacji licencji na huggingface.co
        from comet import download_model
        download_model(KIWI_MODEL)

    def demucs():
        from demucs.pretrained import get_model
        get_model("htdemucs")

    def piper():
        from piper import PiperVoice
        for voice in PIPER_VOICES:
            PiperVoice.load(str(piper_model(voice)))
        return tr('{0} głosy', len(PIPER_VOICES))

    def xtts():
        from TTS.utils.manage import ModelManager
        folder = Path(ModelManager(progress_bar=False).download_model(XTTS_MODEL)[0] or MODELS / "tts")
        folder = folder if folder.is_dir() else folder.parent
        missing = [f for f in ("model.pth", "config.json", "vocab.json", "speakers_xtts.pth")
                   if not (folder / f).exists() or not (folder / f).stat().st_size]
        if missing:
            raise FileNotFoundError(tr("brak plików: {0}", ", ".join(missing)))

    for name, action in (("karta graficzna", gpu), ("Whisper large-v3", whisper), ("GigaAM v3 i v4 + wykrywanie mowy", gigaam),
                         (tr("Demucs (oddzielanie głosu)"), demucs), ("Piper", piper), ("XTTS-v2", xtts)):
        step(name, action)
    try:                                      # X11: opcjonalny lektor VoxCPM2 (5 GB) — pobierany przy pierwszym użyciu
        from huggingface_hub import snapshot_download
        snapshot_download(VOXCPM_MODEL, local_files_only=True)
        print(tr('    ok    VoxCPM2 (lektor)'), flush=True)
    except Exception:
        print(tr('    brak  VoxCPM2 (opcjonalny lektor, ok. 5 GB) — pobierze się przy pierwszym użyciu'), flush=True)
    try:                                      # X8: opcjonalna — bez niej wybór wersji opiera się na samym MetricX
        comet_kiwi()
        print(tr('    ok    CometKiwi (druga ocena jakości)'), flush=True)
    except Exception as e:
        print(tr('    brak  CometKiwi (opcjonalna druga ocena): {0} — zaakceptuj licencję na '
                 'https://huggingface.co/{1} i ustaw HF_TOKEN', type(e).__name__, KIWI_MODEL), flush=True)
    if failed:
        sys.exit(1)


class PiperTTS:
    def __init__(self, voice):
        from piper import PiperVoice
        model = piper_model(voice or PIPER_VOICE)
        self.voice = PiperVoice.load(str(model))
        self.rate = self.voice.config.sample_rate

    def speak(self, text):
        chunks = [c.audio_float_array for c in self.voice.synthesize(text)]
        return np.concatenate(chunks) if chunks else np.zeros(0, np.float32)


class XttsTTS:
    rate = 24000

    def __init__(self, voice):
        import torch
        from TTS.api import TTS
        self.torch = torch
        device = "cuda" if torch.cuda.is_available() else "cpu"
        print(tr('    XTTS-v2 ({0}) — wczytuję model...', device), flush=True)
        self.model = TTS(XTTS_MODEL, progress_bar=False).to(device).synthesizer.tts_model
        voice = voice or XTTS_VOICE
        if Path(voice).is_file():                 # próbka głosu do naśladowania
            self.latent, self.embedding = self.model.get_conditioning_latents(audio_path=[voice])
        else:
            speakers = self.model.speaker_manager.speakers
            if voice not in speakers:
                sys.exit(tr("Nieznany głos XTTS '{0}'. Dostępne: {1}", voice, ', '.join(sorted(speakers))))
            self.latent, self.embedding = speakers[voice].values()

    def speak(self, text):
        if text[-1] not in ".!?…":
            text += "."                           # bez kropki XTTS potrafi dopowiadać śmieci na końcu
        # XTTS czasem "halucynuje" dodatkowe dźwięki, zwłaszcza po krótkich kwestiach: gdy nagranie
        # jest podejrzanie długie, generujemy je ponownie i bierzemy najkrótszą wersję
        limit = (0.1 * len(text) + 1.0) * self.rate
        best = None
        for _ in range(3):
            with self.torch.inference_mode():
                out = self.model.inference(text, "pl", self.latent, self.embedding, temperature=0.6,
                                           repetition_penalty=8.0, top_k=40, top_p=0.8,
                                           enable_text_splitting=True)
            wav = out["wav"]
            wav = (wav.cpu().numpy() if hasattr(wav, "cpu") else np.asarray(wav)).astype(np.float32)
            wav = trim_silence(wav, self.rate)
            if best is None or len(wav) < len(best):
                best = wav
            if len(best) <= limit:
                break
        return best


VOXCPM_MODEL = "openbmb/VoxCPM2"               # X11: lokalny lektor 2B, 30 języków (w tym polski), Apache-2.0
VOXCPM_VOICE = "Mężczyzna w średnim wieku, spokojny, wyraźny głos lektora"


class VoxCpmTTS:
    """X11: VoxCPM2 — głos opisany słowami („Kobieta, ciepły głos”) albo naśladowany z próbki WAV; ok. 8 GB VRAM."""

    def __init__(self, voice):
        os.environ.setdefault("TQDM_DISABLE", "1")    # pasek postępu przy każdej kwestii zaśmiecałby dziennik
        import warnings
        warnings.filterwarnings("ignore")
        from voxcpm import VoxCPM
        print(tr('    VoxCPM2 — wczytuję model...'), flush=True)
        self.model = VoxCPM.from_pretrained(VOXCPM_MODEL, load_denoiser=False, optimize=False)
        self.rate = self.model.tts_model.sample_rate
        voice = (voice or VOXCPM_VOICE).strip()
        self.reference = voice if Path(voice).is_file() else None
        self.prefix = "" if self.reference else f"({voice.strip('()')})"

    def speak(self, text):
        wav = self.model.generate(text=self.prefix + text, reference_wav_path=self.reference,
                                  cfg_value=2.0, inference_timesteps=10)
        return np.asarray(wav, np.float32)


CLIP_CHECK_MIN = 0.75                         # X11: zgodność tekstu odczytanego z klipu z napisem (0–1)
CLIP_RETRIES = 2                              # tyle razy kwestia jest nagrywana ponownie, gdy się nie zgadza
CHECKED_ENGINES = ("xtts", "voxcpm", "chatterbox", "higgs", "zonos")   # modele generatywne: gubią albo dopowiadają słowa


def _plain(text):
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def clip_match(text, heard):
    """X11: podobieństwo napisu i tego, co rozpoznawanie mowy usłyszało w klipie (0–1)."""
    import difflib
    a, b = _plain(text), _plain(heard)
    return difflib.SequenceMatcher(None, a, b).ratio() if a else 1.0


class ClipChecker:
    """X11: Whisper odsłuchuje każdy wygenerowany klip; kwestia, której nie słychać tak jak w napisie, idzie
    do ponownego nagrania (najlepsza z prób zostaje)."""

    def __init__(self):
        self.model = whisper_model(WHISPER_MODEL, use_torch_cuda_libs())

    def heard(self, audio, rate):
        if len(audio) < rate // 10:           # pusty albo urwany klip (model nic nie powiedział) — nic nie słychać
            return ""
        import torch
        import torchaudio.functional as F
        wav = F.resample(torch.from_numpy(np.ascontiguousarray(audio, np.float32)), rate, 16000).numpy()
        segments, _ = self.model.transcribe(wav, language="pl", beam_size=1, vad_filter=False,
                                            condition_on_previous_text=False)
        return " ".join(s.text.strip() for s in segments)


def checked_speak(engine, checker, text, rate):
    """Nagrywa kwestię; z checker — do CLIP_RETRIES powtórek, gdy zgodność < CLIP_CHECK_MIN.
    Zwraca (dźwięk, zgodność albo None, liczba powtórek)."""
    audio = trim_silence(engine.speak(text), rate)
    if checker is None or len(_plain(text)) < 4:
        return audio, None, 0
    best, score, tries = audio, clip_match(text, checker.heard(audio, rate)), 0
    while score < CLIP_CHECK_MIN and tries < CLIP_RETRIES:
        tries += 1
        again = trim_silence(engine.speak(text), rate)
        value = clip_match(text, checker.heard(again, rate))
        if value > score:
            best, score = again, value
    return best, score, tries


ELEVEN_MODEL = "eleven_multilingual_v2"
ELEVEN_VOICE = "JBFqnCBsd6RMkjVDRZzb"          # George — gotowy głos z biblioteki ElevenLabs
ELEVEN_LANG_MODELS = {"eleven_flash_v2_5", "eleven_turbo_v2_5", "eleven_v3", "eleven_v4"}   # przyjmują language_code
ELEVEN_DIALOGUE_MODELS = {"eleven_v4"}        # X13: gdy zwykłe TTS ich nie przyjmie — przez Text to Dialogue
ELEVEN_HALF_PRICE = {"eleven_flash_v2_5", "eleven_turbo_v2_5"}   # 0,5 kredytu za znak, pozostałe 1
ELEVEN_PARALLEL = 4                           # X13: tyle kwestii naraz (limit planów: Free 2, Starter 3, Creator 5)


class ElevenSoftError(Exception):
    """Odpowiedź, na którą program ma plan B (inny adres, pominięcie sprawdzenia) zamiast kończyć pracę."""


def eleven_credits(model, chars):
    """X13: przybliżony koszt w kredytach ElevenLabs."""
    return int(round(chars * (0.5 if model in ELEVEN_HALF_PRICE else 1.0)))


class ElevenLabsTTS:
    """Lektor z chmury ElevenLabs (płatny, liczony w znakach). Klucz: zmienna środowiskowa ELEVENLABS_API_KEY.
    Głos: identyfikator (20 znaków), "Nazwa (identyfikator)" z listy w oknie albo nazwa głosu z konta."""
    rate = 24000
    API = "https://api.elevenlabs.io/v1"

    def __init__(self, voice, model=None):
        self.key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
        if not self.key:
            sys.exit(tr("Brak klucza ElevenLabs: ustaw zmienną środowiskową ELEVENLABS_API_KEY i uruchom program ponownie."))
        self.model = model or os.environ.get("ELEVENLABS_MODEL") or ELEVEN_MODEL
        self.voice = self.voice_id(voice or ELEVEN_VOICE)
        print(tr('    ElevenLabs: model {0}, głos {1}', self.model, self.voice), flush=True)

    def request(self, method, path, body=None, timeout=120, soft=()):
        import json, urllib.request, urllib.error
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.API + path, data=data, method=method,
                                     headers={"xi-api-key": self.key, "Content-Type": "application/json"})
        for attempt in range(6):
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return resp.read()
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", "replace")[:300]
                if e.code in soft:
                    raise ElevenSoftError(f"{e.code}: {detail}")
                if e.code == 401:
                    sys.exit(tr("ElevenLabs odrzucił klucz API (401) — sprawdź ELEVENLABS_API_KEY."))
                if e.code in (402, 403) or "quota" in detail.lower():
                    sys.exit(tr("ElevenLabs: brak znaków w abonamencie albo brak dostępu ({0}): {1}", e.code, detail))
                if e.code not in (429, 500, 502, 503, 504) or attempt == 5:
                    sys.exit(tr("ElevenLabs: błąd {0}: {1}", e.code, detail))
            except (urllib.error.URLError, TimeoutError) as e:
                if attempt == 5:
                    sys.exit(tr("ElevenLabs nie odpowiada: {0}", e))
            time.sleep(min(60, 2 ** attempt))  # limit zapytań albo chwilowa awaria — ponów z przerwą

    def voice_id(self, voice):
        import json
        m = re.search(r"\(([A-Za-z0-9]{20})\)\s*$", voice)
        if m:
            return m.group(1)
        if re.fullmatch(r"[A-Za-z0-9]{20}", voice):
            return voice
        voices = json.loads(self.request("GET", "/voices")).get("voices", [])
        for v in voices:
            if v.get("name", "").lower() == voice.lower():
                return v["voice_id"]
        sys.exit(tr("Nieznany głos ElevenLabs '{0}'. Na koncie: {1}", voice, ", ".join(v.get("name", "") for v in voices)))

    dialogue = False                          # X13: model działa tylko przez Text to Dialogue

    def remaining(self):
        """X13: kredyty pozostałe w abonamencie albo None (klucz bez prawa odczytu konta, błąd)."""
        import json
        try:
            info = json.loads(self.request("GET", "/user/subscription", timeout=30, soft=(400, 401, 403, 404)))
            return int(info["character_limit"]) - int(info["character_count"])
        except (ElevenSoftError, KeyError, TypeError, ValueError):
            return None

    def speak(self, text):
        if not self.dialogue:
            body = {"text": text, "model_id": self.model,
                    "voice_settings": {"stability": 0.5, "similarity_boost": 0.75}}
            if self.model in ELEVEN_LANG_MODELS:
                body["language_code"] = "pl"
            try:
                pcm = self.request("POST", f"/text-to-speech/{self.voice}?output_format=pcm_24000", body,
                                   soft=(400, 422) if self.model in ELEVEN_DIALOGUE_MODELS else ())
                return np.frombuffer(pcm[: len(pcm) // 2 * 2], np.int16).astype(np.float32) / 32768
            except ElevenSoftError:
                self.dialogue = True
                print(tr('    ElevenLabs: model {0} przez Text to Dialogue', self.model), flush=True)
        body = {"inputs": [{"text": text, "voice_id": self.voice}], "model_id": self.model, "language_code": "pl"}
        pcm = self.request("POST", "/text-to-dialogue?output_format=pcm_24000", body)
        return np.frombuffer(pcm[: len(pcm) // 2 * 2], np.int16).astype(np.float32) / 32768


GOOGLE_VOICE = "Charon"                       # E8: Google Chirp 3 HD — głos męski, spokojny
GOOGLE_FREE_CHARS = 1_000_000                 # tyle znaków Chirp 3 HD miesięcznie za darmo (potem płatne)
GOOGLE_PARALLEL = 4


class GoogleTTS:
    """E8: lektor Google Cloud Text-to-Speech, głosy Chirp 3 HD (pl-PL). Klucz API w GOOGLE_TTS_API_KEY
    (albo GOOGLE_API_KEY) — z projektu Google Cloud z włączonym Text-to-Speech API. Głos: nazwa z listy
    („Charon”, „Kore”…) albo pełna („pl-PL-Chirp3-HD-Charon”). Zużyte znaki liczone lokalnie na miesiąc."""
    rate = 24000
    API = "https://texttospeech.googleapis.com/v1/text:synthesize"

    def __init__(self, voice):
        self.key = (os.environ.get("GOOGLE_TTS_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
        if not self.key:
            sys.exit(tr("Brak klucza Google: ustaw zmienną środowiskową GOOGLE_TTS_API_KEY i uruchom program ponownie."))
        self.voice = self.voice_name(voice or GOOGLE_VOICE)
        print(tr('    Google: głos {0}', self.voice), flush=True)

    @staticmethod
    def voice_name(voice):
        voice = re.sub(r"\s*\(.*\)\s*$", "", voice).strip()
        return voice if voice.count("-") >= 3 else f"pl-PL-Chirp3-HD-{voice}"

    def request(self, body, timeout=120):
        import base64, json, urllib.request, urllib.error
        req = urllib.request.Request(self.API, data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"X-Goog-Api-Key": self.key, "Content-Type": "application/json"})
        for attempt in range(6):
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return base64.b64decode(json.loads(resp.read())["audioContent"])
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", "replace")[:300]
                if e.code in (401, 403):
                    sys.exit(tr("Google odrzucił klucz API albo Text-to-Speech API nie jest włączone ({0}): {1}",
                                e.code, detail))
                if e.code == 400:
                    sys.exit(tr("Google: błędne zapytanie (np. nieznany głos {0}): {1}", self.voice, detail))
                if e.code not in (429, 500, 502, 503, 504) or attempt == 5:
                    sys.exit(tr("Google: błąd {0}: {1}", e.code, detail))
            except (urllib.error.URLError, TimeoutError) as e:
                if attempt == 5:
                    sys.exit(tr("Google nie odpowiada: {0}", e))
            time.sleep(min(60, 2 ** attempt))

    def speak(self, text):
        import io
        data = self.request({"input": {"text": text},
                             "voice": {"languageCode": "-".join(self.voice.split("-")[:2]), "name": self.voice},
                             "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": self.rate}})
        if data[:4] == b"RIFF":               # LINEAR16 przychodzi z nagłówkiem WAV
            with wave.open(io.BytesIO(data)) as w:
                data = w.readframes(w.getnframes())
        return np.frombuffer(data[: len(data) // 2 * 2], np.int16).astype(np.float32) / 32768


def google_usage(chars=0, path=None):
    """E8: znaki Google TTS zużyte w bieżącym miesiącu (plik w folderze modeli); chars > 0 dopisuje zużycie."""
    import json
    path = Path(path or MODELS / "google_tts_zuzycie.json")
    month = time.strftime("%Y-%m")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if chars:
        data[month] = data.get(month, 0) + chars
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data), encoding="utf-8")
        except OSError:
            pass
    return data.get(month, 0)


# Lektorzy z osobnego środowiska tts_env (transformers 5 — audio_env zostaje na 4.x): proces tts_worker.py
WORKER_ENGINES = {"chatterbox": 24000, "higgs": 24000, "zonos": 44100}   # silnik -> częstotliwość klipów
WORKER_CHUNK = 150                            # tyle kwestii na jedno uruchomienie procesu tts_env (zapis po każdej partii)
WORKER_NAMES = {"chatterbox": "Chatterbox V3", "higgs": "Higgs TTS 3", "zonos": "ZONOS3-Mini"}
TTS_ENV = BASE / "tts_env" / "Scripts" / "python.exe"
REFERENCE_TEXT = ("Dzień dobry. Za chwilę zobaczą Państwo film, który przeczytam dla Państwa po polsku. "
                  "Proszę usiąść wygodnie i słuchać uważnie.")
REFERENCE_VOICES = {"lektor": "Mężczyzna w średnim wieku, spokojny, wyraźny głos lektora",
                    "lektorka": "Kobieta w średnim wieku, spokojny, wyraźny głos lektorki"}


def reference_voice(voice, engine=None):
    """Próbka głosu dla lektorów z tts_env: plik WAV użytkownika, gotowy głos ZONOS albo polski głos lektora
    nagrany raz przez VoxCPM2 (audio_models/glosy/lektor.wav). Zwraca (ścieżka albo nazwa, tekst próbki)."""
    voice = (voice or "").strip()
    if voice and Path(voice).is_file():
        return voice, ""
    key = "lektorka" if voice.lower().startswith("lektorka") else "lektor" if not voice or voice.lower().startswith("lektor") else None
    if key is None:
        return voice, ""                      # np. gotowy głos ZONOS („Wyatt”)
    path = MODELS / "glosy" / f"{key}.wav"
    if not path.exists():
        print(tr('    nagrywam polską próbkę głosu ({0}) przez VoxCPM2 — tylko raz', key), flush=True)
        vox = VoxCpmTTS(REFERENCE_VOICES[key])
        audio = trim_silence(vox.speak(REFERENCE_TEXT), vox.rate)
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(vox.rate)
            w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
        del vox
        import gc
        gc.collect()
        try:
            import torch
            torch.cuda.empty_cache()
        except ImportError:
            pass
    return str(path), REFERENCE_TEXT


class WorkerTTS:
    """Chatterbox V3 / Higgs TTS 3 / ZONOS3-Mini: nagrywanie partiami w procesie tts_env (model wczytuje się
    raz na wywołanie, więc kwestie idą hurtem — run(), a speak() to tylko awaryjnie jedna kwestia)."""

    def __init__(self, engine, voice):
        if not TTS_ENV.exists():
            sys.exit(tr("Brak środowiska tts_env dla lektora {0} — uruchom install_tts.bat.", WORKER_NAMES[engine]))
        self.engine, self.rate = engine, WORKER_ENGINES[engine]
        self.voice, self.voice_text = reference_voice(voice, engine)
        print(tr('    {0}: głos {1}', WORKER_NAMES[engine], Path(self.voice).name if self.voice else tr('domyślny')),
              flush=True)

    def run(self, texts, seconds=None):
        import tempfile
        seconds = seconds or {}
        with tempfile.TemporaryDirectory() as tmp:
            jobs = [{"text": text, "out": str(Path(tmp) / f"{k}.npy"), "seconds": seconds.get(text)}
                    for k, text in enumerate(texts)]
            spec = Path(tmp) / "zadania.json"
            spec.write_text(json.dumps(jobs, ensure_ascii=False), encoding="utf-8")
            env = dict(os.environ, HF_HOME=os.environ.get("HF_HOME", str(MODELS / "hf")), PYTHONIOENCODING="utf-8")
            res = subprocess.run([str(TTS_ENV), str(BASE / "tts_worker.py"), "--engine", self.engine, "--jobs", str(spec),
                                  "--voice", self.voice, "--voice-text", self.voice_text], env=env)
            if res.returncode != 0:
                sys.exit(tr("Lektor {0} zakończył się błędem (kod {1}).", WORKER_NAMES[self.engine], res.returncode))
            return [np.load(job["out"]).astype(np.float32) / 32767 for job in jobs]

    def speak(self, text):
        return self.run([text])[0]


def worker_clips(engine, checker, texts, rate, seconds=None):
    """Nagrania kwestii lektorem z tts_env hurtem, z kontrolą klipów: niezgodne idą do ponownego nagrania
    (też hurtem), zostaje najlepsza próba. Zwraca ({tekst: dźwięk}, ponownie nagranych, nadal niezgodnych)."""
    made = {t: trim_silence(a, rate) for t, a in zip(texts, engine.run(texts, seconds))}
    if checker is None:
        return made, 0, 0
    score = {t: clip_match(t, checker.heard(made[t], rate)) for t in texts if len(_plain(t)) >= 4}
    redone = set()
    for _ in range(CLIP_RETRIES):
        bad = [t for t, v in score.items() if v < CLIP_CHECK_MIN]
        if not bad:
            break
        redone.update(bad)
        for t, audio in zip(bad, engine.run(bad, seconds)):
            audio = trim_silence(audio, rate)
            value = clip_match(t, checker.heard(audio, rate))
            if value > score[t]:
                made[t], score[t] = audio, value
    return made, len(redone), sum(v < CLIP_CHECK_MIN for v in score.values())


def trim_silence(audio, rate, threshold=0.01):
    loud = np.flatnonzero(np.abs(audio) > threshold)
    if not len(loud):
        return audio[:0]
    pad = int(0.03 * rate)
    return audio[max(0, loud[0] - pad):loud[-1] + pad]


def speed_up(audio, rate, factor):
    res = subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0",
                          "-filter:a", f"atempo={factor:.3f}", "-f", "f32le", "pipe:1"],
                         input=audio.astype(np.float32).tobytes(), capture_output=True)
    return np.frombuffer(res.stdout, np.float32) if res.returncode == 0 and res.stdout else audio


def clip_name(args, text):
    """Nazwa pliku z nagraną kwestią — zależy od silnika, głosu i tekstu."""
    model = getattr(args, "model", None) or ""
    key = (f"{args.engine}|{args.voice}|{text}" if args.engine != "elevenlabs"
           else f"{args.engine}|{model}|{args.voice}|{text}").encode("utf-8")
    return hashlib.sha1(key).hexdigest()[:20] + ".npy"


def tts(args):
    cues = read_cues(args.srt)
    if not cues:
        sys.exit(tr("Brak kwestii do przeczytania."))
    engines = {"xtts": lambda: XttsTTS(args.voice), "piper": lambda: PiperTTS(args.voice),
               "voxcpm": lambda: VoxCpmTTS(args.voice),
               "elevenlabs": lambda: ElevenLabsTTS(args.voice, getattr(args, "model", None)),
               "google": lambda: GoogleTTS(args.voice),
               **{name: (lambda name=name: WorkerTTS(name, args.voice)) for name in WORKER_ENGINES}}
    engine = cached(("tts", args.engine, args.voice, getattr(args, "model", None)), engines[args.engine])
    rate = engine.rate
    checker = None                            # X11: kontrola klipów przez rozpoznawanie mowy
    if args.engine in CHECKED_ENGINES and os.environ.get("MKV_TTS_CHECK", "1") != "0":
        try:
            checker = cached(("clipcheck",), ClipChecker)
        except Exception as e:                # bez Whispera lektor działa jak dotąd
            print(tr('    kontrola klipów niedostępna: {0}', e), flush=True)
    redone, doubtful = 0, 0
    # punkt kontrolny: każda wygenerowana kwestia trafia do pliku, więc przerwany lektor
    # (XTTS to nawet ponad godzina na film) po wznowieniu generuje tylko brakujące
    cache = Path(args.cache) if args.cache else None
    if cache:
        cache.mkdir(parents=True, exist_ok=True)
        ready = sum((cache / clip_name(args, text)).exists() for _, text in cues)
        if ready:
            print(tr('    wznawiam lektora: {0} z {1} kwestii już gotowych', ready, len(cues)), flush=True)
    made = {}                                 # X13: kwestie nagrane z góry (ElevenLabs kilka naraz)
    if args.engine == "elevenlabs":           # usługa płatna od znaku — widać, ile zużyje ten plik
        missing = list(dict.fromkeys(text for _, text in cues
                                     if not (cache and (cache / clip_name(args, text)).exists())))
        chars = sum(len(t) for t in missing)
        cost, left = eleven_credits(engine.model, chars), engine.remaining() if missing else None
        print(tr('    ElevenLabs: {0} znaków do przeczytania, ok. {1} kredytów', chars, cost)
              + (tr(' (w abonamencie zostało {0})', left) if left is not None else ""), flush=True)
        if left is not None and cost > left:  # X13: stop przed wydaniem — plik i tak by nie powstał w całości
            sys.exit(tr("ElevenLabs: ten plik potrzebuje ok. {0} kredytów, a w abonamencie zostało {1} — "
                        "doładuj konto albo wybierz tańszy model (Flash).", cost, left))
    if args.engine == "google":               # E8: darmowy miesięczny limit znaków — widać, ile z niego zostało
        missing = list(dict.fromkeys(text for _, text in cues
                                     if not (cache and (cache / clip_name(args, text)).exists())))
        chars, used = sum(len(t) for t in missing), google_usage()
        print(tr('    Google: {0} znaków do przeczytania (w tym miesiącu zużyto {1} z {2} darmowych)',
                 chars, used, GOOGLE_FREE_CHARS), flush=True)
        if used + chars > GOOGLE_FREE_CHARS:
            print(tr('    Google: ten plik przekroczy darmowy limit miesięczny — nadwyżka jest płatna'), flush=True)
            if os.environ.get("MKV_GOOGLE_PAID") != "1":
                sys.exit(tr("Google: darmowy limit {0} znaków w tym miesiącu się skończy — przerwano. "
                            "Ustaw MKV_GOOGLE_PAID=1, żeby czytać dalej płatnie.", GOOGLE_FREE_CHARS))
    if args.engine in ("elevenlabs", "google"):
        workers = max(1, min(8, int(os.environ.get("MKV_ELEVEN_PARALLEL" if args.engine == "elevenlabs"
                                                   else "MKV_GOOGLE_PARALLEL",
                                                   ELEVEN_PARALLEL if args.engine == "elevenlabs" else GOOGLE_PARALLEL))))
        if missing and workers > 1:
            from concurrent.futures import ThreadPoolExecutor
            done = 0
            with ThreadPoolExecutor(workers) as pool:
                for text, audio in zip(missing, pool.map(lambda t: trim_silence(engine.speak(t), rate), missing)):
                    made[text] = audio
                    if cache:
                        saved = cache / clip_name(args, text)
                        tmp = saved.with_suffix(".tmp.npy")
                        np.save(tmp, (np.clip(audio, -1, 1) * 32767).astype(np.int16))
                        os.replace(tmp, saved)
                    done += 1
                    if args.engine == "google":
                        google_usage(len(text))
                    progress(tr("ElevenLabs: nagrano") if args.engine == "elevenlabs" else tr("Google: nagrano"),
                             done, len(missing))
            print()
    if args.engine in WORKER_ENGINES:         # lektor z tts_env: wszystkie brakujące kwestie jednym procesem
        missing = list(dict.fromkeys(text for _, text in cues
                                     if not (cache and (cache / clip_name(args, text)).exists())))
        room = {}                             # czas na kwestię (do następnej) — ZONOS dobiera do niego tempo
        for k, (start_s, text) in enumerate(cues):
            gap = cues[k + 1][0] - start_s if k + 1 < len(cues) else 6.0
            room[text] = min(room.get(text, gap), max(gap, 0.5))
        for start in range(0, len(missing), WORKER_CHUNK):   # partiami: przerwanie nie kasuje nagranych kwestii
            if len(missing) > WORKER_CHUNK:
                print(tr('    {0}: kwestie {1}–{2} z {3}', WORKER_NAMES[args.engine], start + 1,
                         min(start + WORKER_CHUNK, len(missing)), len(missing)), flush=True)
            made, again, bad = worker_clips(engine, checker, missing[start:start + WORKER_CHUNK], rate, room)
            redone, doubtful = redone + again, doubtful + bad
            for text, audio in made.items():
                if cache:
                    saved = cache / clip_name(args, text)
                    tmp = saved.with_suffix(".tmp.npy")
                    np.save(tmp, (np.clip(audio, -1, 1) * 32767).astype(np.int16))
                    os.replace(tmp, saved)
    clips, cursor, sped, late = [], 0.0, 0, 0
    for i, (start, text) in enumerate(cues):
        saved = cache / clip_name(args, text) if cache else None
        if text in made:
            audio = made[text]
        elif saved and saved.exists():
            audio = np.load(saved).astype(np.float32) / 32767
        else:
            audio, score, tries = checked_speak(engine, checker, text, rate)
            if args.engine == "google":
                google_usage(len(text))
            redone += tries > 0
            doubtful += score is not None and score < CLIP_CHECK_MIN
            if saved:
                tmp = saved.with_suffix(".tmp.npy")
                np.save(tmp, (np.clip(audio, -1, 1) * 32767).astype(np.int16))
                os.replace(tmp, saved)
        begin = max(start + LEKTOR_DELAY, cursor + 0.08)   # chwilę po oryginale, nie na poprzednią kwestię
        late += begin - start > LEKTOR_DELAY + 1.0
        if i + 1 < len(cues):
            slot = max(0.4, cues[i + 1][0] + LEKTOR_DELAY - begin)
            ratio = len(audio) / rate / slot
            if ratio > 1.03:
                # opóźniony lektor może mówić szybciej, żeby dogonić obraz
                limit = LAG_SPEEDUP if begin - start > LEKTOR_DELAY + 0.5 else MAX_SPEEDUP
                audio = speed_up(audio, rate, min(limit, ratio))
                sped += 1
        clips.append((int(begin * rate), audio))
        cursor = begin + len(audio) / rate
        progress(tr("lektor: kwestia"), i + 1, len(cues))
    print()
    track = np.zeros(max(pos + len(a) for pos, a in clips) + rate, np.float32)
    for pos, audio in clips:
        track[pos:pos + len(audio)] += audio
    peak = float(np.abs(track).max()) or 1.0
    pcm = (track / peak * 0.9 * 32767).astype(np.int16)
    with wave.open(args.out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    print(tr('    lektor: {0} kwestii, przyspieszono {1}', len(cues), sped))
    if checker is not None:
        print(tr('    kontrola klipów (Whisper): nagrano ponownie {0}, nadal niezgodnych z napisem {1}', redone, doubtful))
    if late:
        print(tr('    lektor: {0} kwestii zaczyna się ponad 1 s po czasie (za długi tekst przy szybkich dialogach)', late))


QE_MODELS = {"xl": "google/metricx-24-hybrid-xl-v2p6-bfloat16",      # ocena tłumaczenia bez wzorca (C5), Apache-2.0
             "xxl": "google/metricx-24-hybrid-xxl-v2p6-bfloat16"}    # E7: 13 mld parametrów, ok. 26 GB karty
QE_MODEL = QE_MODELS.get((os.environ.get("MKV_QE_MODEL") or "xl").lower(), os.environ.get("MKV_QE_MODEL"))
QE_TOKENIZER = "google/mt5-xl"
QE_TOKEN = 250089                             # logit tego tokenu to wynik MetricX (0 = idealnie, 25 = źle)


def qe(args):
    """C5: MetricX-24 w trybie bez wzorca ("source: ... candidate: ..."): plik JSON z parami [oryginał, tłumaczenie]
    -> plik JSON z wynikami 0–25 (mniej = lepiej)."""
    import torch
    from transformers import AutoTokenizer, MT5ForConditionalGeneration
    device = use_torch_cuda_libs()

    def load():
        print(tr('    ocena jakości tłumaczenia ({0}) — wczytuję model...', QE_MODEL), flush=True)
        tok = AutoTokenizer.from_pretrained(QE_TOKENIZER)
        model = MT5ForConditionalGeneration.from_pretrained(QE_MODEL, torch_dtype=torch.bfloat16).to(device).eval()
        return tok, model

    tok, model = cached(("qe", device), load)
    pairs = json.loads(Path(args.pairs).read_text(encoding="utf-8"))
    scores = []
    for pos in range(0, len(pairs), 32):
        batch = [f"source: {src} candidate: {hyp}" for src, hyp in pairs[pos:pos + 32]]
        enc = tok(batch, max_length=256, truncation=True, padding=True, return_tensors="pt")
        ids, mask = enc["input_ids"].to(device), enc["attention_mask"].to(device)
        # MetricX bez końcowego tokenu EOS (tak był uczony): ostatni niezerowy token każdej linii wycinamy maską
        last = mask.sum(1) - 1
        mask[torch.arange(len(batch)), last] = 0
        with torch.inference_mode():
            out = model(input_ids=ids, attention_mask=mask,
                        decoder_input_ids=torch.zeros((len(batch), 1), dtype=torch.long, device=device))
        scores += out.logits[:, 0, QE_TOKEN].float().clamp(0, 25).tolist()
        print(tr('\r    ocena jakości: {0}/{1}', min(pos + 32, len(pairs)), len(pairs)), end="", flush=True)
    print()
    Path(args.out).write_text(json.dumps([round(x, 2) for x in scores]), encoding="utf-8")


KIWI_MODEL = "Unbabel/wmt22-cometkiwi-da"     # X8: druga ocena bez wzorca (0–1, więcej = lepiej), CC BY-NC-SA


def kiwi(args):
    """X8: CometKiwi — niezależna od MetricX ocena par [oryginał, tłumaczenie]; plik JSON z wynikami 0–1.
    Pilnuje, żeby wybór wersji wg MetricX nie nagradzał tłumaczeń, które oszukują tylko ten jeden model."""
    import logging
    import warnings
    warnings.filterwarnings("ignore")
    logging.getLogger("pytorch_lightning").setLevel(logging.ERROR)
    logging.getLogger("lightning").setLevel(logging.ERROR)
    from comet import download_model, load_from_checkpoint
    device = use_torch_cuda_libs()

    def load():
        print(tr('    druga ocena jakości ({0}) — wczytuję model...', KIWI_MODEL), flush=True)
        return load_from_checkpoint(download_model(KIWI_MODEL)).eval()

    model = cached(("kiwi", device), load)
    pairs = json.loads(Path(args.pairs).read_text(encoding="utf-8"))
    data = [{"src": src, "mt": hyp} for src, hyp in pairs]
    out = model.predict(data, batch_size=32, gpus=1 if device == "cuda" else 0, progress_bar=False) if data else None
    scores = list(out.scores) if out else []
    print(tr('    druga ocena jakości: {0} par', len(scores)), flush=True)
    Path(args.out).write_text(json.dumps([round(float(x), 4) for x in scores]), encoding="utf-8")


def free(args=None):
    """Zwalnia modele z pamięci karty — przed tłumaczeniem dużym modelem w Ollamie (proces zostaje)."""
    if not _models:
        return
    parked, seen = [], set()
    for key, obj in list(_models.items()):
        parts = _movable(obj) if "cuda" in key else None
        fresh = [p for p in parts or [] if id(p) not in seen]
        if parts is not None and free_ram_gb() - _size_gb(fresh) >= PARK_MIN_FREE_GB:
            try:
                for part in fresh:
                    _move(part, "cpu")
                    seen.add(id(part))
                _parked[key] = (obj, parts)       # wspólne części (Whisper w dwóch kluczach) wracają z każdym
                parked.append(str(key[0]))
            except Exception:
                log_error(f"odłożenie {key[0]} do RAM")
    _models.clear()
    import gc
    gc.collect()
    try:
        import torch
        torch.cuda.empty_cache()
    except ImportError:
        pass
    print(tr('    modele audio zwolnione z pamięci karty') +
          (tr(' (w RAM do następnego pliku: {0})', ", ".join(parked)) if parked else ""), flush=True)


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("transcribe")
    t.add_argument("audio")
    t.add_argument("out")
    t.add_argument("--engine", choices=["whisper", "gigaam", "ensemble", "parakeet", "rover"], default="whisper")
    t.add_argument("--names", help="E4: plik z imionami serialu (po jednym w wierszu) — podpowiedź dla Whispera i głosowania")
    t.add_argument("--whisper-batch", type=int, default=0,
                   help=tr('Whisper w partiach po N fragmentów (np. 16; 0 = po kolei)'))
    t.add_argument("--model", default=WHISPER_MODEL, help=tr('model Whisper'))
    t.add_argument("--gigaam-model", default=GIGAAM_MODEL,
                   help=tr('wariant GigaAM z onnx-asr (np. gigaam-v3-rnnt, gigaam-multilingual-large-ctc)'))
    t.add_argument("--vad-silence-ms", type=int, default=VAD_SILENCE_MS,
                   help=tr('GigaAM: najkrótsza cisza dzieląca mowę (ms)'))
    t.add_argument("--diarize", action="store_true",
                   help=tr('rozpoznawanie mówców (pyannote): myślniki dialogowe i płeć mówiącego; wymaga HF_TOKEN'))
    t.add_argument("--align", action="store_true",
                   help=tr('dokładne czasy kwestii z wyrównania (Qwen3-ForcedAligner; rosyjski i angielski)'))
    t.add_argument("--sep", choices=["demucs", "roformer"], default="demucs",
                   help=tr('model oddzielania głosu przy --separate'))
    t.add_argument("--sep-mix", type=float, default=0.0,
                   help=tr('domieszka oryginału do oddzielonego głosu (0 = sam głos, np. 0.3)'))
    t.add_argument("--vad", choices=["silero", "silero6"], default="silero",
                   help=tr('wykrywacz mowy dla GigaAM: silero (wbudowany) albo silero6 (Silero VAD v6)'))
    t.add_argument("--vad-max-s", type=float, default=VAD_MAX_S, help=tr('GigaAM: najdłuższy fragment mowy (s)'))
    t.add_argument("--language", default="ru", help=tr('język mowy (ru, en, uk...); GigaAM obsługuje tylko ru'))
    t.add_argument("--separate", action="store_true",
                   help=tr('najpierw oddziel głos od muzyki (wejście: WAV stereo 44,1 kHz)'))
    s = sub.add_parser("tts")
    s.add_argument("srt")
    s.add_argument("out")
    s.add_argument("--engine", choices=["piper", "xtts", "voxcpm", "elevenlabs", "google", *WORKER_ENGINES], default="piper")
    s.add_argument("--model", help=tr('ElevenLabs: model (np. eleven_multilingual_v2, eleven_v3, eleven_flash_v2_5)'))
    s.add_argument("--voice", help=tr('Piper: nazwa głosu; XTTS: nazwa wbudowanego głosu albo plik WAV z próbką'))
    s.add_argument("--cache", help=tr('folder na gotowe kwestie — pozwala wznowić przerwane generowanie'))
    o = sub.add_parser("ocr")
    o.add_argument("sup")
    o.add_argument("out")
    o.add_argument("--language", default="en", help=tr('język napisów: ru, uk albo en'))
    d = sub.add_parser("detect")
    d.add_argument("audio")
    d.add_argument("out")
    d.add_argument("--model", default=WHISPER_MODEL)
    d.add_argument("--windows", type=int, default=1, help=tr('ile 30-sekundowych próbek zawiera plik (informacyjnie)'))
    q = sub.add_parser("qe")
    q.add_argument("pairs")
    q.add_argument("out")
    q = sub.add_parser("kiwi")
    q.add_argument("pairs")
    q.add_argument("out")
    sub.add_parser("check")
    sub.add_parser("free", help=tr('zwolnij modele z pamięci karty (tryb serve)'))
    sub.add_parser("serve", help=tr('praca ciągła: polecenia (JSON, po jednym w wierszu) czytane z wejścia, modele zostają w pamięci między plikami'))
    args = ap.parse_args()
    if args.cmd == "serve":
        return serve(ap)
    try:
        {"transcribe": transcribe, "tts": tts, "check": check, "detect": detect, "ocr": ocr, "qe": qe,
         "kiwi": kiwi}[args.cmd](args)
    except Exception:
        log_error(args.cmd)
        raise


def serve(ap):
    """Wykonuje kolejne polecenia transcribe/tts bez ponownego wczytywania modeli (oszczędza ~40 s na plik).

    Po każdym poleceniu wypisuje wiersz END_MARK z kodem 0 (sukces) albo 1 i opisem błędu.
    """
    _marks["on"] = True

    def life():                               # proces żyje (nie zamarł cały) — nawet gdy etap długo milczy
        while True:
            time.sleep(LIFE_EVERY)
            try:
                print(f"\n{LIFE_MARK}", flush=True)
            except (OSError, ValueError):
                return
    threading.Thread(target=life, daemon=True).start()
    for line in sys.stdin:
        if not line.strip():
            continue
        code, message = 0, ""
        try:
            argv = json.loads(line)
            sys.argv = [sys.argv[0], *argv]   # do opisu w audio_blad.txt
            args = ap.parse_args(argv)
            if args.cmd not in ("transcribe", "tts", "detect", "ocr", "free", "qe", "kiwi"):
                raise ValueError(tr('polecenie {0} nie działa w trybie serve', args.cmd))
            {"transcribe": transcribe, "tts": tts, "detect": detect, "ocr": ocr, "free": free, "qe": qe, "kiwi": kiwi}[args.cmd](args)
        except SystemExit as e:               # sys.exit("opis") w poleceniach i błędy argparse
            if e.code not in (None, 0):
                code, message = 1, str(e.code)
        except OSError as e:
            try:                              # program nadrzędny zamknięty (np. Stop) — wyjście jest martwe
                sys.stdout.write("\n")
                sys.stdout.flush()
            except OSError:
                return                        # kończymy po cichu, bez wpisu w audio_blad.txt
            log_error(line.strip()[:60])
            code, message = 1, f"{type(e).__name__}: {e}"
        except Exception as e:
            log_error(line.strip()[:60])
            traceback.print_exc()
            code, message = 1, f"{type(e).__name__}: {e}"
        message = " ".join(message.split())
        print(f"\n{END_MARK} {code} {message}", flush=True)


if __name__ == "__main__":
    main()
