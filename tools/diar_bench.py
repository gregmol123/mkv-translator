#!/usr/bin/env python3
"""E5: porównanie rozpoznawania mówców — pyannote community-1 (program) i NVIDIA Sortformer — bez ręcznych etykiet.

Wzorcem są ludzkie napisy obok filmu (.srt o tej samej nazwie): kwestia z dwoma wierszami od myślnika to dwie
różne osoby. Liczymy:
  myślniki   — w ilu takich kwestiach system przypisał obu połowom różnych mówców (więcej = lepiej),
  jednolitość — w ilu krótkich kwestiach bez myślnika (do 3 s) jeden mówca zajmuje ≥ 80% czasu (więcej = lepiej),
  pokrycie   — jaka część czasu kwestii ma przypisanego mówcę,
  mówców, czas działania.
Sortformer działa w osobnym środowisku z NeMo (--sortformer-python), bo NeMo kłóci się z pakietami audio_env.

Przykład:
  python tools/diar_bench.py odc1.avi odc2.avi --minutes 20 --sortformer-python C:/sortformer_env/Scripts/python.exe
"""
import argparse, json, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import translate_mkv as t                    # noqa: E402

PYANNOTE = """
import json, sys
sys.path.insert(0, sys.argv[3])
import audio_tools as a
audio, rate = a.load_wav(sys.argv[1])
device = a.use_torch_cuda_libs()
turns = a.diarize(audio[:, 0], device)
json.dump([[float(s), float(e), str(k)] for s, e, k in turns], open(sys.argv[2], "w"))
"""

SORTFORMER = """
import json, sys, torch
from nemo.collections.asr.models import SortformerEncLabelModel
model = SortformerEncLabelModel.from_pretrained(sys.argv[3]).eval()
if torch.cuda.is_available():
    model = model.cuda()
segs = model.diarize(audio=[sys.argv[1]], batch_size=1)[0]
out = []
for s in segs:
    start, end, spk = (s.split() if isinstance(s, str) else s)[:3]
    out.append([float(start), float(end), str(spk)])
json.dump(out, open(sys.argv[2], "w"))
"""


def dominant(turns, start, end):
    """(mówca o najdłuższym udziale, jego udział w czasie, udział czasu z jakimkolwiek mówcą)."""
    share = {}
    for s, e, k in turns:
        o = min(e, end) - max(s, start)
        if o > 0:
            share[k] = share.get(k, 0) + o
    if not share or end <= start:
        return None, 0.0, 0.0
    k = max(share, key=share.get)
    return k, share[k] / (end - start), min(1.0, sum(share.values()) / (end - start))


def evaluate(turns, cues):
    dash_ok = dash_n = pure_ok = pure_n = 0
    covered = total = 0.0
    for c in cues:
        start, end = t.srt_seconds(c.start), t.srt_seconds(c.end)
        lines = [l for l in c.text.split("\n") if l.strip()]
        _, _, cov = dominant(turns, start, end)
        covered += cov * (end - start)
        total += end - start
        if len(lines) == 2 and all(t.DIALOG_RE.match(l) for l in lines):
            cut = start + (end - start) * len(lines[0]) / max(1, len(lines[0]) + len(lines[1]))
            a, _, _ = dominant(turns, start, cut)
            b, _, _ = dominant(turns, cut, end)
            dash_n += 1
            dash_ok += a is not None and b is not None and a != b
        elif len(lines) <= 2 and not any(t.DIALOG_RE.match(l) for l in lines) and end - start <= 3:
            k, part, _ = dominant(turns, start, end)
            pure_n += k is not None
            pure_ok += k is not None and part >= 0.8
    return {"dash": dash_ok / dash_n if dash_n else None, "dash_n": dash_n, "pure": pure_ok / pure_n if pure_n else None,
            "coverage": covered / total if total else 0, "speakers": len({k for *_, k in turns})}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("films", nargs="+")
    ap.add_argument("--minutes", type=float, default=20, help="ile minut od początku każdego filmu")
    ap.add_argument("--sortformer-python", required=True)
    ap.add_argument("--models", default="nvidia/diar_sortformer_4spk-v1,nvidia/diar_streaming_sortformer_4spk-v2.1")
    ap.add_argument("--out", default=str(ROOT / "reports"))
    args = ap.parse_args()
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for film in map(Path, args.films):
            ref = film.with_suffix(".srt")
            cues = [c for c in t.parse_srt(ref.read_text(encoding="utf-8-sig", errors="replace"))
                    if t.srt_seconds(c.end) <= args.minutes * 60]
            wav = Path(tmp) / "film.wav"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(film), "-t", str(args.minutes * 60), "-ac", "1",
                            "-ar", "16000", str(wav)], check=True)
            systems = [("pyannote community-1", [str(ROOT / "audio_env" / "Scripts" / "python.exe"), "-c", PYANNOTE],
                        [str(ROOT)])]
            systems += [(m.split("/")[-1], [args.sortformer_python, "-c", SORTFORMER], [m]) for m in args.models.split(",") if m]
            for name, cmd, extra in systems:
                out = Path(tmp) / "turns.json"
                out.unlink(missing_ok=True)
                t.ollama_unload()
                t0 = time.time()
                res = subprocess.run(cmd + [str(wav), str(out)] + extra, capture_output=True, text=True,
                                     encoding="utf-8", errors="replace",
                                     env=dict(__import__("os").environ, PYTHONIOENCODING="utf-8"))
                took = time.time() - t0
                if res.returncode != 0 or not out.exists():
                    print(f"{film.stem[:40]} {name}: błąd — {(res.stderr or res.stdout).strip().splitlines()[-1:]}", flush=True)
                    continue
                turns = json.loads(out.read_text())
                row = {"film": film.stem, "system": name, "seconds": round(took), **evaluate(turns, cues)}
                rows.append(row)
                print(f"{film.stem[:40]} {name:38} myślniki {row['dash']:.0%} (z {row['dash_n']}), jednolitość "
                      f"{row['pure']:.0%}, pokrycie {row['coverage']:.0%}, mówców {row['speakers']}, {took:.0f} s", flush=True)
    if not rows:
        return 1
    stamp = time.strftime("%Y-%m-%d %H%M")
    lines = [f"# Porównanie rozpoznawania mówców {stamp}", "",
             f"Po {args.minutes:g} min z filmów: {', '.join(Path(f).stem for f in args.films)}. Wzorzec: ludzkie napisy "
             "(kwestia z dwoma myślnikami = dwie osoby).", "",
             "| System | Myślniki: różni mówcy | Jednolitość krótkich kwestii | Pokrycie | Mówców (śr.) | Czas (s, śr.) |",
             "|---|---|---|---|---|---|"]
    for name in dict.fromkeys(r["system"] for r in rows):
        rs = [r for r in rows if r["system"] == name]
        dash = sum(r["dash"] * r["dash_n"] for r in rs if r["dash"] is not None) / max(1, sum(r["dash_n"] for r in rs))
        mean = lambda k: sum(r[k] for r in rs) / len(rs)
        lines.append(f"| {name} | {dash:.1%} | {mean('pure'):.1%} | {mean('coverage'):.0%} | {mean('speakers'):.1f} | {mean('seconds'):.0f} |")
    lines += ["", "| Film | System | Myślniki | Jednolitość | Pokrycie | Mówców | Czas (s) |", "|---|---|---|---|---|---|---|"]
    lines += [f"| {r['film']} | {r['system']} | {r['dash']:.0%} ({r['dash_n']}) | {r['pure']:.0%} | {r['coverage']:.0%} | "
              f"{r['speakers']} | {r['seconds']} |" for r in rows]
    out = Path(args.out) / f"diar_bench {stamp}.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[4:6 + len({r['system'] for r in rows})]))
    print(f"Raport: {out}")


if __name__ == "__main__":
    main()
