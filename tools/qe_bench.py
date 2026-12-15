#!/usr/bin/env python3
"""E7: porównanie modeli oceny jakości (MetricX-24 XL i XXL) bez ludzkiej oceny.

Bierze kwestie z rosyjskich napisów (.srt), tłumaczy je raz modelem z Ollamy (jak program) i dokłada trzy rodzaje
zepsutych tłumaczeń: cudza kwestia (przesunięcie napisów), ucięta połowa, nieprzetłumaczony oryginał. Dobry model
oceny daje dobremu tłumaczeniu niższy wynik niż zepsutemu — liczymy, jak często (trafność parami), do tego czas,
szczytową pamięć karty i zgodność z CometKiwi (Spearman) na dobrych tłumaczeniach.

Przykład:
  python tools/qe_bench.py napisy1.srt napisy2.srt --models xl,xxl --cues 150
"""
import argparse, json, os, random, subprocess, sys, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import translate_mkv as t                    # noqa: E402


def gpu_used_mb():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
        return int(out.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return 0


def spearman(a, b):
    def ranks(x):
        order = sorted(range(len(x)), key=lambda i: x[i])
        r = [0.0] * len(x)
        for pos, i in enumerate(order):
            r[i] = pos
        return r
    ra, rb = ranks(a), ranks(b)
    n = len(a)
    if n < 3:
        return float("nan")
    ma, mb = sum(ra) / n, sum(rb) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    va = sum((x - ma) ** 2 for x in ra) ** 0.5
    vb = sum((y - mb) ** 2 for y in rb) ** 0.5
    return cov / (va * vb) if va and vb else float("nan")


def corrupt(src, good, rng):
    n = len(good)
    shifted = [good[(i + 7) % n] for i in range(n)]
    cut = [" ".join(g.split()[:max(1, len(g.split()) // 2)]) for g in good]
    return {"cudza kwestia": shifted, "ucięta połowa": cut, "nieprzetłumaczone": list(src)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("srts", nargs="+")
    ap.add_argument("--models", default="xl,xxl")
    ap.add_argument("--cues", type=int, default=150, help="ile kwestii z każdego pliku")
    ap.add_argument("--translator", default=t.OLLAMA_MODEL)
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "reports"))
    args = ap.parse_args()
    rng = random.Random(7)
    src = []
    for path in map(Path, args.srts):
        cues = t.parse_srt(path.read_text(encoding="utf-8-sig", errors="replace"))
        mid = max(0, len(cues) // 2 - args.cues // 2)
        src += [c for c in cues[mid:mid + args.cues] if len(c.text.split()) >= 3]
    engine = t.OllamaEngine(args.translator)
    engine.parallel, engine.lang = 2, "ru"
    t0 = time.time()
    good = [c.text for c in t.translate_cues(src, engine)]
    print(f"przetłumaczono {len(good)} kwestii w {time.time() - t0:.0f} s", flush=True)
    src_text = [c.text for c in src]
    bad = corrupt(src_text, good, rng)
    pairs = list(zip(src_text, good)) + [p for kind in bad.values() for p in zip(src_text, kind)]
    os.environ["MKV_KIWI"] = "1"
    kiwi = t.kiwi_score(list(zip(src_text, good))) or []
    t.stop_helper()
    results = {}
    for model in [m.strip() for m in args.models.split(",")]:
        os.environ["MKV_QE_MODEL"] = model
        t.ollama_unload()
        t.stop_helper()
        base, peak, stop = gpu_used_mb(), [0], threading.Event()

        def watch():
            while not stop.is_set():
                peak[0] = max(peak[0], gpu_used_mb())
                time.sleep(0.5)

        th = threading.Thread(target=watch, daemon=True)
        th.start()
        t1 = time.time()
        scores = t.qe_score(pairs[:1])            # pierwsze wywołanie = wczytanie modelu
        load = time.time() - t1
        t1 = time.time()
        scores = t.qe_score(pairs)
        took = time.time() - t1
        stop.set()
        th.join()
        t.stop_helper()
        if not scores:
            print(f"== {model}: ocena nie zadziałała", flush=True)
            continue
        n = len(good)
        g = scores[:n]
        acc = {}
        for k, kind in enumerate(bad):
            b = scores[n * (k + 1):n * (k + 2)]
            acc[kind] = sum(x < y for x, y in zip(g, b)) / n
        results[model] = {"good": sum(g) / n, "acc": acc, "load": load, "seconds": took,
                          "vram": max(0, peak[0] - base), "kiwi": spearman([-x for x in g], kiwi) if kiwi else None,
                          "scores": g}
        print(f"== {model}: dobre {results[model]['good']:.2f}, trafność "
              + ", ".join(f"{k} {v:.0%}" for k, v in acc.items())
              + f", wczytanie {load:.0f} s, ocena {took:.0f} s, karta +{results[model]['vram']} MB", flush=True)
    stamp = time.strftime("%Y-%m-%d %H%M")
    kinds = list(bad)
    lines = [f"# Porównanie modeli oceny jakości {stamp}", "",
             f"Pliki: {', '.join(Path(s).stem for s in args.srts)}; {len(good)} kwestii przetłumaczonych przez "
             f"{args.translator}. Trafność = jak często dobre tłumaczenie dostało lepszy wynik niż zepsute.", "",
             "| Model | Śr. wynik dobrych | " + " | ".join(f"Trafność: {k}" for k in kinds)
             + " | Zgodność z CometKiwi | Wczytanie (s) | Ocena (s) | Karta (MB) |",
             "|---|---|" + "---|" * len(kinds) + "---|---|---|---|"]
    for m, r in results.items():
        kw = f"{r['kiwi']:.2f}" if r["kiwi"] is not None else "—"
        lines.append(f"| {m} | {r['good']:.2f} | " + " | ".join(f"{r['acc'][k]:.1%}" for k in kinds)
                     + f" | {kw} | {r['load']:.0f} | {r['seconds']:.0f} | {r['vram']} |")
    if len(results) == 2:
        (a, ra), (b, rb) = results.items()
        lines += ["", f"Zgodność kolejności {a} i {b} na dobrych tłumaczeniach (Spearman): "
                  f"{spearman(ra['scores'], rb['scores']):.2f}"]
        diff = sorted(range(len(good)), key=lambda i: abs(ra["scores"][i] - rb["scores"][i]), reverse=True)[:8]
        lines += ["", "## Największe różnice", ""]
        for i in diff:
            lines.append(f"- {a} {ra['scores'][i]:.1f} / {b} {rb['scores'][i]:.1f} — RU: "
                         f"{src_text[i].replace(chr(10), ' / ')} → PL: {good[i].replace(chr(10), ' / ')}")
    out = Path(args.out) / f"qe_bench {stamp}.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[4:6 + len(results)]))
    print(f"Raport: {out}")


if __name__ == "__main__":
    main()
