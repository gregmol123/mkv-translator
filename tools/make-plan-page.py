"""Builds the "Plan prac MKV Translator" page (an Artifact) from TODO.md and PROGRESS.txt.

Same look and buttons as the LaunchBox FTP plan page: one column of sections, each item a row with its
text left and its action right (a tick when done, "Uruchom" sends the item to the Claude session through the
page's comments, "Odpowiedz" opens a comment for a decision). PROGRESS.txt, when it is fresh (12 h), becomes
the "W toku" box at the top.

    python -I tools/make-plan-page.py [out.html]      (default: .plan/plan-prac.html)
"""
import html
import json
import re
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TODO = REPO / "TODO.md"
PROGRESS = REPO / "PROGRESS.txt"
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / ".plan" / "plan-prac.html"

ITEM = re.compile(r"^(?P<indent>\s*)- \[(?P<mark>[ xX])\] (?P<text>.*)$")
# " - ok. 1-2 h, 0 zł, limit średni" / " - 5 min Twoje, 0 zł" at the end of an item: its chips.
TAIL = re.compile(r"^(?P<text>.*?) - (?P<tail>(?:ok\. )?[\d,]+(?:[–-][\d,]+)? ?(?:h|min)\b.*)$")


def inline(text: str) -> str:
    """Escapes the text and turns `code` into <code>."""
    parts = re.split(r"`([^`]+)`", text)
    return "".join(f"<code>{html.escape(p)}</code>" if i % 2 else html.escape(p) for i, p in enumerate(parts))


def chips(tail: str) -> str:
    out = []
    for part in [p.strip() for p in tail.split(",") if p.strip()]:
        low = part.lower()
        cls = ("needgpu" if "tak" in low else "freegpu") if low.startswith("gpu") else \
            "nogpu" if "zł" in low else "limit" if low.startswith("limit") else "time"
        out.append(f'<span class="chip {cls}">{html.escape(part)}</span>')
    return f'<div class="chips">{"".join(out)}</div>' if out else ""


def parse(lines):
    title, intro, sections = "Plan prac", [], []
    for line in lines:
        if line.startswith("# "):
            title = line[2:].strip()
        elif line.startswith("## "):
            sections.append({"name": line[3:].strip(), "items": []})
        elif (m := ITEM.match(line)) and sections:
            depth = len(m["indent"].expandtabs(2)) // 2
            item = {"done": m["mark"] != " ", "text": m["text"].strip(), "depth": depth, "parent": None}
            if depth:
                parents = [i for i in sections[-1]["items"] if i["depth"] < depth]
                item["parent"] = parents[-1]["text"] if parents else None
            sections[-1]["items"].append(item)
        elif line.strip() and sections and sections[-1]["items"] and line.startswith("    "):
            sections[-1]["items"][-1]["text"] += " " + line.strip()      # a wrapped item line
        elif line.strip() and not sections:
            intro.append(line.strip())
    return title, intro, sections


def progress_box() -> str:
    try:
        if time.time() - PROGRESS.stat().st_mtime > 12 * 3600:
            return ""
        lines = [l.strip() for l in PROGRESS.read_text(encoding="utf-8-sig").splitlines() if l.strip()]
    except OSError:
        return ""
    if not lines:
        return ""
    head, steps = lines[0], lines[1:]
    pct = next((l for l in reversed(steps) if re.search(r"\d+%\s*$", l)), None)
    if pct:
        steps.remove(pct)
    stamp = time.strftime("%d.%m, %H:%M", time.localtime(PROGRESS.stat().st_mtime))
    rows = []
    for i, s in enumerate(steps):
        if s.startswith("✓"):
            cls, mark, s = "done", "✓", s[1:].strip()
        elif s.upper().startswith(("BŁĄD", "BLAD")):
            cls, mark = "fail", "!"
        elif i == len(steps) - 1:
            cls, mark = "run", "▶"
        else:
            cls, mark = "todo", "·"
        rows.append(f'<li class="step {cls}"><span class="mark">{mark}</span><div class="body"><p class="text">{inline(s)}</p></div></li>')
    count = html.escape((pct or "") + f" · stan z {stamp}")
    done = bool(pct and pct.rstrip().endswith("100%"))
    return (f'<section class="sec progress{" idle" if done else ""}"><header class="sec-head"><h2>W toku: {inline(head)}</h2>'
            f'<span class="count">{count}</span></header><ul>{"".join(rows)}</ul></section>')


def page() -> str:
    title, intro, sections = parse(TODO.read_text(encoding="utf-8-sig").splitlines())
    open_total = sum(1 for s in sections for i in s["items"] if not i["done"])
    body = []
    for si, sec in enumerate(sections):
        decide = "decyzj" in sec["name"].lower()
        is_done_sec = sec["name"].lower().startswith("zrobione") or sec["name"].lower().startswith("odłożone")
        rows = []
        for ii, it in enumerate(sec["items"]):
            iid = f"i{si}-{ii}"
            m = TAIL.match(it["text"])
            text, tail = (m["text"], m["tail"]) if m and not it["done"] else (it["text"], "")
            sent = f"{it['parent']} → {it['text']}" if it["parent"] else it["text"]
            data = html.escape(json.dumps({"section": sec["name"], "text": sent}, ensure_ascii=False), quote=True)
            if it["done"]:
                action = '<span class="state done" aria-label="zrobione">✓</span>'
            elif decide and it["depth"] == 0:
                action = (f'<button class="act decide" data-mode="compose" data-target="{iid}">Odpowiedz</button>'
                          f'<button class="act run" data-mode="send" data-target="{iid}">▶ Uruchom</button>')
            else:
                action = f'<button class="act run" data-mode="send" data-target="{iid}">▶ Uruchom</button>'
            sub = " sub" if it["depth"] else ""
            rows.append(f'<li id="{iid}" class="item{sub}{" is-done" if it["done"] else ""}" data-item="{data}">'
                        f'<div class="body"><p class="text">{inline(text)}</p>{chips(tail)}</div>'
                        f'<div class="actions">{action}</div></li>')
        n_open = sum(1 for i in sec["items"] if not i["done"])
        count = f"{n_open} otwarte" if n_open else f"{len(sec['items'])}"
        hm = TAIL.match(sec["name"])
        name, htail = (hm["text"], hm["tail"]) if hm else (sec["name"], "")
        head = f'<h2>{inline(name)}</h2><span class="count">{count}</span>' + (chips(htail).replace('class="chips"', 'class="chips head"') if htail else "")
        if is_done_sec and n_open == 0:
            body.append(f'<details class="sec"><summary>{head}</summary><ul>{"".join(rows)}</ul></details>')
        else:
            cls = "sec decide" if decide else "sec"
            body.append(f'<section class="{cls}"><header class="sec-head">{head}</header><ul>{"".join(rows)}</ul></section>')
    intro_html = "".join(f'<p class="intro">{inline(p)}</p>' for p in intro)
    return TEMPLATE.replace("{{TITLE}}", html.escape("Plan prac MKV Translator")) \
        .replace("{{H1}}", inline(title)).replace("{{INTRO}}", intro_html) \
        .replace("{{OPEN}}", f"{open_total} otwartych pozycji") \
        .replace("{{UPDATED}}", time.strftime("%d.%m.%Y, %H:%M", time.localtime(TODO.stat().st_mtime))) \
        .replace("{{PROGRESS}}", progress_box()).replace("{{SECTIONS}}", "".join(body))


TEMPLATE = """<!DOCTYPE html>
<html lang="pl">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{TITLE}}</title>
<meta name="claude:search" content="Plan prac programu MKV Translator: lista zadań w sekcjach (zrobione, do decyzji, natychmiast, następne, eksperymenty), każde z szacunkiem czasu i przyciskiem Uruchom, który wysyła zadanie do sesji Claude. Lista kontrolna, roadmapa, backlog.">
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Space+Grotesk:wght@500;600&family=JetBrains+Mono:wght@400;500&display=swap">
<style>
/* Layout: one narrow column of sections; each item a row - text left, its action right. */
:root {
  --bg: #f6f7f9; --panel: #ffffff; --fg: #1b2230; --muted: #5d6779; --line: #dfe3ea;
  --accent: #2f5bd3; --accent-fg: #ffffff; --gpu: #b4531a; --gpu-bg: #fbeee5; --ok: #23824f; --ok-bg: #e5f4ec;
  --decide: #7a4fc4; --decide-bg: #f1ebfb; --chip-bg: #eef1f6;
  --display: "Space Grotesk", "Segoe UI", system-ui, sans-serif;
  --text: "Inter", "Segoe UI", system-ui, sans-serif;
  --mono: "JetBrains Mono", Consolas, monospace;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --bg: #11151c; --panel: #181e27; --fg: #e4e8ef; --muted: #98a2b3; --line: #2a3240;
  --accent: #7c9cf5; --accent-fg: #0e1320; --gpu: #f0a070; --gpu-bg: #3a2418; --ok: #6fd39c; --ok-bg: #173325;
  --decide: #b89af0; --decide-bg: #2a2140; --chip-bg: #222a36; color-scheme: dark; } }
:root[data-theme="dark"] {
  --bg: #11151c; --panel: #181e27; --fg: #e4e8ef; --muted: #98a2b3; --line: #2a3240;
  --accent: #7c9cf5; --accent-fg: #0e1320; --gpu: #f0a070; --gpu-bg: #3a2418; --ok: #6fd39c; --ok-bg: #173325;
  --decide: #b89af0; --decide-bg: #2a2140; --chip-bg: #222a36; color-scheme: dark; }
body { background: var(--bg); color: var(--fg); font: 14px/1.5 var(--text);
  padding-left: max(16px, env(safe-area-inset-left, 0px)); padding-right: max(16px, env(safe-area-inset-right, 0px));
  padding-block: 20px 40px; }
main { max-width: 760px; margin: 0 auto; display: grid; gap: 18px; }
h1 { font: 600 22px/1.2 var(--display); margin: 0; text-wrap: balance; }
h2 { font: 600 15px/1.3 var(--display); margin: 0; }
.top { display: grid; gap: 6px; }
.intro { color: var(--muted); margin: 0; max-width: 65ch; }
.summary { display: flex; flex-wrap: wrap; gap: 8px; }
.status { font-size: 13px; padding: 8px 12px; border-radius: 8px; background: var(--chip-bg); color: var(--muted); }
.status.ok { background: var(--ok-bg); color: var(--ok); }
.sec { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; }
.sec-head, summary { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
summary { cursor: pointer; list-style: none; }
summary::-webkit-details-marker { display: none; }
summary::before { content: "▸"; color: var(--muted); }
details[open] summary::before { content: "▾"; }
.count { font: 12px var(--mono); color: var(--muted); }
.sec.decide { border-color: var(--decide); }
ul { list-style: none; margin: 10px 0 0; padding: 0; display: grid; gap: 2px; }
.item { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 12px; align-items: start;
  padding: 8px 0; border-top: 1px solid var(--line); }
.item:first-child { border-top: 0; }
.item.sub { padding-left: 18px; }
.item.sub .text::before { content: "↳ "; color: var(--muted); }
.body { min-width: 0; display: grid; gap: 4px; }
.text { margin: 0; }
.is-done .text { color: var(--muted); }
.note { margin: 0; color: var(--muted); font-size: 13px; }
code { font: 12.5px var(--mono); background: var(--chip-bg); padding: 0 4px; border-radius: 4px; overflow-wrap: anywhere; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; }
.chip { font: 11.5px var(--mono); padding: 1px 7px; border-radius: 999px; background: var(--chip-bg); color: var(--muted); }
.chip.link { color: var(--accent); text-decoration: none; }
.chip.link:hover { text-decoration: underline; }
.chip.gpu { background: var(--gpu-bg); color: var(--gpu); }
.chip.nogpu { background: var(--ok-bg); color: var(--ok); }
.chip.needgpu { background: var(--gpu-bg); color: var(--gpu); font-weight: 600; }
.chip.freegpu { background: var(--ok-bg); color: var(--ok); }
.actions { display: flex; gap: 6px; flex-wrap: wrap; justify-content: flex-end; }
.act { font: 500 13px var(--text); border: 0; border-radius: 7px; padding: 6px 12px; cursor: pointer; white-space: nowrap; }
.act.run { background: var(--accent); color: var(--accent-fg); }
.act.decide { background: var(--decide-bg); color: var(--decide); }
.act:disabled { opacity: .45; cursor: default; }
.act.sent { background: var(--ok-bg); color: var(--ok); opacity: 1; }
.act:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.state.done { color: var(--ok); font-weight: 600; padding: 4px 8px; }
.sec.progress { border-color: var(--accent); }
.sec.progress.idle { border-color: var(--line); }
.step { display: grid; grid-template-columns: 22px minmax(0, 1fr); gap: 8px; padding: 5px 0; border-top: 1px solid var(--line); }
.step:first-child { border-top: 0; }
.step .mark { font-weight: 600; color: var(--muted); }
.step.done .mark { color: var(--ok); }
.step.run .mark { color: var(--accent); }
.step.fail .mark { color: var(--gpu); }
.step.run .text { font-weight: 600; }
.step.done .text { color: var(--muted); }
@media (max-width: 480px) { .item { grid-template-columns: 1fr; } .actions { justify-content: flex-start; } }
@media (prefers-reduced-motion: no-preference) { .act { transition: background .15s, opacity .15s; } }
</style>
<main>
  <div class="top"><h1>{{H1}}</h1>{{INTRO}}<div class="summary"><span class="chip time">{{OPEN}}</span><span class="chip">TODO.md z {{UPDATED}}</span><a class="chip link" href="https://claude.ai/artifact/8pHWHfnu5yZNt2ABeBXV1V" target="_blank" rel="noopener">Raport: Rozwój MKV Translator 2026 ↗</a></div><div id="status" class="status">Sprawdzam, czy przyciski mogą wysłać polecenie do sesji Claude…</div></div>{{PROGRESS}}{{SECTIONS}}
</main>
<script>
(async () => {
  const status = document.getElementById("status");
  const buttons = [...document.querySelectorAll(".act")];
  buttons.forEach(b => { b.disabled = true; });
  let comments = null;
  try { comments = await (window.claude && window.claude.use ? window.claude.use("comments") : null); } catch (e) { comments = null; }
  if (!comments) {
    status.textContent = "Przyciski działają tylko w podglądzie artefaktu w claude.ai lub aplikacji Claude. Tutaj plan jest tylko do czytania.";
    return;
  }
  async function check() {
    let can = "off";
    try { can = await comments.canSendToClaude(); } catch (e) { can = "off"; }
    status.textContent = {
      available: "▶ Uruchom wysyła pozycję do sesji Claude, która prowadzi MKV Translator. „Odpowiedz” otwiera pole komentarza na Twoją decyzję. Wydania i zmiany w działającej kolejce Claude i tak potwierdza z Tobą.",
      no_session: "Sesja Claude, która prowadzi ten plan, nie jest teraz otwarta. Otwórz ją w aplikacji, wtedy przyciski ożyją.",
      writers_only: "Możesz komentować, ale wysyłać do Claude może tylko edytor tego planu.",
      off: "Wysyłanie do Claude jest tu wyłączone; plan jest tylko do czytania."
    }[can] || "Wysyłanie do Claude jest teraz niedostępne.";
    status.classList.toggle("ok", can === "available");
    buttons.filter(b => b.dataset.mode === "send").forEach(b => { if (!b.classList.contains("sent")) b.disabled = can !== "available"; });
    buttons.filter(b => b.dataset.mode === "compose").forEach(b => { b.disabled = false; });
  }
  await check();
  document.addEventListener("visibilitychange", () => { if (!document.hidden) check(); });
  buttons.forEach(b => b.addEventListener("click", async () => {
    const li = document.getElementById(b.dataset.target);
    const item = JSON.parse(li.dataset.item);
    if (b.dataset.mode === "compose") {
      try { await comments.openComposer({ element: li }); }
      catch (e) { status.textContent = "Nie udało się otworzyć pola komentarza (" + (e && e.code || "błąd") + ")."; }
      return;
    }
    b.disabled = true;
    const label = b.textContent;
    b.textContent = "Wysyłam…";
    try {
      const anchor = await comments.anchorFor(li);
      await comments.sendToClaude({ anchor, text: "Uruchom z planu prac [" + item.section + "]: " + item.text });
      b.textContent = "Wysłane ✓";
      b.classList.add("sent");
    } catch (e) {
      const code = e && e.code;
      b.textContent = label;
      b.disabled = false;
      status.classList.remove("ok");
      status.textContent = code === "claude_unavailable" ? "Nie wysłano: sesja Claude nie może teraz odebrać polecenia."
        : code === "consent_required" ? "Nie wysłano: najpierw zezwól stronie na komentowanie (pojawi się pytanie)."
        : code === "forbidden" ? "Komentowanie ze strony jest tu wyłączone."
        : code === "rate_limited" ? "Za szybko - odczekaj chwilę i kliknij ponownie."
        : "Nie wysłano (" + (code || "błąd") + ").";
    }
  }));
})();
</script>
"""

if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(page(), encoding="utf-8")
    print(OUT)
