"""Napisy SRT: kwestie, odczyt i zapis, łamanie linii, tempo czytania (X17: wydzielone z translate_mkv.py).

Moduł bez zależności od reszty programu — translate_mkv importuje stąd wszystkie nazwy (from subtitles import *),
więc dotychczasowe odwołania t.parse_srt, t.Cue itd. działają bez zmian.
"""
import os
import re
import textwrap
from dataclasses import dataclass
from pathlib import Path

__all__ = ["LINE_WIDTH", "TIMING_RE", "TAG_RE", "ASS_RE", "DIALOG_RE", "Cue", "parse_srt", "write_srt",
           "cyrillic_ratio", "split_cue", "wrap", "join_cue", "srt_seconds", "srt_stamp", "cue_cps",
           "CPS_WARN", "CPS_MAX"]

LINE_WIDTH = 42          # maksymalna długość linii napisów

TIMING_RE = re.compile(r"(\d+:\d+:\d+[,.]\d+)\s*-->\s*(\d+:\d+:\d+[,.]\d+)(.*)")
TAG_RE = re.compile(r"<[^>]+>")
ASS_RE = re.compile(r"\{\\[^}]*\}")
DIALOG_RE = re.compile(r"^\s*[-–—]")


@dataclass
class Cue:
    start: str
    end: str
    extra: str   # ewentualne współrzędne po znaczniku czasu
    text: str


def parse_srt(text):
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").lstrip("\ufeff")):
        lines = block.strip("\n").split("\n")
        for i, line in enumerate(lines[:2]):
            m = TIMING_RE.search(line)
            if m:
                body = "\n".join(lines[i + 1:]).strip()
                if body:
                    cues.append(Cue(m.group(1), m.group(2), m.group(3).rstrip(), body))
                break
    return cues


def write_srt(cues, path):
    """Zapis przez plik tymczasowy: przerwany zapis nie zostawia niepełnych napisów pod docelową nazwą."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8-sig", newline="\r\n") as f:
        for i, cue in enumerate(cues, 1):
            f.write(f"{i}\n{cue.start} --> {cue.end}{cue.extra}\n{cue.text}\n\n")
    os.replace(tmp, path)


def cyrillic_ratio(text):
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    return sum("Ѐ" <= c <= "ӿ" for c in letters) / len(letters)


def split_cue(cue):
    """Rozbija kwestię na (prefiks ASS, kursywa?, lista segmentów do tłumaczenia)."""
    prefix = "".join(ASS_RE.findall(cue.text))
    italic = cue.text.lstrip().lower().startswith("<i>")
    clean = TAG_RE.sub("", ASS_RE.sub("", cue.text))
    lines = [l.strip() for l in clean.split("\n") if l.strip()]
    if len(lines) > 1 and any(DIALOG_RE.match(l) for l in lines[1:]):
        segments = []                         # dialog: każda wypowiedź (od myślnika) osobno
        for line in lines:
            if DIALOG_RE.match(line) or not segments:
                segments.append(line)
            else:
                segments[-1] += " " + line    # dalszy ciąg zdania tej samej osoby
    else:
        segments = [" ".join(lines)]
    return prefix, italic, segments


def wrap(text):
    if len(text) <= LINE_WIDTH:
        return text
    # dwie możliwie równe linie, łamane na spacji najbliżej środka
    mid = len(text) // 2
    spaces = [i for i, c in enumerate(text) if c == " "]
    if spaces:
        cut = min(spaces, key=lambda i: abs(i - mid))
        a, b = text[:cut], text[cut + 1:]
        if max(len(a), len(b)) <= LINE_WIDTH + 6:
            return f"{a}\n{b}"
    return "\n".join(textwrap.wrap(text, LINE_WIDTH))


def join_cue(prefix, italic, segments):
    if len(segments) > 1:
        body = "\n".join(wrap(seg) if len(seg) > 55 else seg for seg in segments)
    else:
        body = wrap(segments[0]) if segments else ""
    if italic:
        body = f"<i>{body}</i>"
    return prefix + body


def srt_seconds(stamp):
    h, m, s = stamp.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def srt_stamp(seconds):
    ms = max(0, round(seconds * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def cue_cps(cue):
    """Szybkość czytania kwestii (znaki na sekundę); 0, gdy nie da się policzyć."""
    try:
        seconds = srt_seconds(cue.end) - srt_seconds(cue.start)
    except ValueError:
        return 0
    text = TAG_RE.sub("", ASS_RE.sub("", cue.text)).replace("\n", " ")
    return len(text) / seconds if seconds > 0 else 0


CPS_WARN, CPS_MAX = 17, 20                    # tempo czytania: norma Netflix PL dla dorosłych / granica błędu
