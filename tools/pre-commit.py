"""Hak przed commitem: zatrzymuje commit, gdy dodawane linie zawierają sekret albo prywatną nazwę.

Instalacja (raz, w katalogu repozytorium):   python tools/pre-commit.py --install
Prywatne słowa (nazwy wydań, ścieżki, adresy — po jednym w linii, wielkość liter bez znaczenia) trzymaj w
.git/info/prywatne.txt: ten plik nie trafia do repozytorium. Pominięcie haka w wyjątkowej sytuacji: git commit --no-verify.
"""
import re
import subprocess
import sys
from pathlib import Path

SECRETS = [
    (r"hf_[A-Za-z0-9]{30,}", "token Hugging Face"),
    (r"\bsk_[A-Za-z0-9]{32,}", "klucz ElevenLabs"),
    (r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}", "klucz API (OpenAI/Anthropic)"),
    (r"gh[pousr]_[A-Za-z0-9]{36,}", "token GitHub"),
    (r"AKIA[0-9A-Z]{16}", "klucz AWS"),
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "klucz prywatny"),
    (r"(?i)\b(?:api[_-]?key|token|password|haslo|hasło)\s*[:=]\s*['\"][^'\"\s]{12,}['\"]", "hasło/klucz wpisany w kod"),
    (r"\b(?:192\.168|10\.\d{1,3})\.\d{1,3}\.\d{1,3}\b", "adres IP sieci lokalnej"),
]


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout


def private_words():
    path = Path(git("rev-parse", "--git-dir").strip() or ".git") / "info" / "prywatne.txt"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [w.strip() for w in lines if w.strip() and not w.lstrip().startswith("#")]


def check(diff, words):
    """Zwraca listę (plik, opis, fragment) dla dodanych linii z sekretem albo prywatnym słowem."""
    found, name = [], "?"
    rules = [(re.compile(p), what) for p, what in SECRETS]
    rules += [(re.compile(re.escape(w), re.I), "prywatne słowo z .git/info/prywatne.txt") for w in words]
    for line in diff.splitlines():
        if line.startswith("+++ "):
            name = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("+") and name != "tools/pre-commit.py":
            for rx, what in rules:
                m = rx.search(line)
                if m:
                    found.append((name, what, m.group(0)[:6] + "…"))
    return found


def install():
    hook = Path(git("rev-parse", "--git-path", "hooks").strip()) / "pre-commit"
    hook.write_text('#!/bin/sh\nexec python tools/pre-commit.py\n', encoding="utf-8", newline="\n")
    print(f"zainstalowano {hook}")


def main():
    if "--install" in sys.argv:
        return install()
    found = check(git("diff", "--cached", "-U0", "--no-color"), private_words())
    if found:
        print("Commit zatrzymany — w dodawanych liniach jest coś, co nie powinno trafić do repozytorium:")
        for name, what, frag in found:
            print(f"  {name}: {what} ({frag})")
        print("Usuń to z plików (git add ponownie) albo, jeśli to fałszywy alarm, git commit --no-verify.")
        sys.exit(1)


if __name__ == "__main__":
    main()
