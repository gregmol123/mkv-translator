"""Okno kolejki MKV Translatora (tkinter). Logika tłumaczenia jest w translate_mkv.py — ten moduł tylko ją wywołuje.

Uruchamiane przez translate_mkv.run_gui() (skrypt bez argumentów, --gui albo plik .exe).
"""
from translate_mkv import *                  # noqa: F401,F403 — okno korzysta z całej logiki programu
from translate_mkv import FINISHED_STATES    # noqa: F401
import translate_mkv                          # X5: MUX_LATER ustawiany na czas pliku


# ---------------------------------------------------------------- okno kolejki

class LogWriter:
    """Zastępuje stdout: przekazuje wypisywany tekst do okna i dopisuje go do pliku dziennika."""

    PROGRESS_EVERY = 30      # s — licznik postępu ("\r") trafia do pliku najwyżej co tyle sekund
    SHOW_GAP = 30            # s — od tej przerwy wiersz dostaje czas trwania poprzedniego etapu [+m:ss]
    LOG_MAX_BYTES = 20_000_000   # X6: większy dziennik idzie do dziennik.1.txt (najstarszy: dziennik.3.txt)
    LOG_KEEP = 3

    def __init__(self, events, log_file=None, clock=None):
        self.events = events
        self.log_file = log_file
        self.clock = clock or time.time
        self.at_line_start = True
        self.last_line = None        # kiedy zaczął się poprzedni wiersz (= początek etapu)
        self.last_progress = 0.0     # kiedy ostatnio zapisano licznik postępu
        self.counter = None          # zbierany licznik postępu (tekst po "\r"), None = zwykły tekst
        self.last_text_at = self.clock()   # X6: ostatni komunikat (także licznik) — do paska etapu i alarmu
        self.writes = 0

    def end_counter(self, now, out, final=False):
        """Zapisuje zebrany licznik: końcowy (zakończony nową linią) zawsze, pośredni najwyżej co PROGRESS_EVERY s."""
        counter, self.counter = (self.counter or "").strip(), None
        if counter and (final or now - self.last_progress >= self.PROGRESS_EVERY):
            self.last_progress = now
            out.append(("" if self.at_line_start else "\n") + f"{self.stamp(now)}   ↻ {counter}\n")
            self.at_line_start = True

    @staticmethod
    def span(seconds):
        s = int(seconds)
        return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"

    def stamp(self, now):
        return time.strftime("%H:%M:%S", time.localtime(now))

    def file_text(self, text):
        """Tekst do dziennika na dysku: znacznik czasu na początku każdego wiersza, przy dłuższej przerwie czas
        poprzedniego etapu, a z liczników nadpisywanych w miejscu ("\\r") — najwyżej jeden wpis co PROGRESS_EVERY s."""
        now, out = self.clock(), []
        for i, part in enumerate(text.split("\r")):
            if i:                                         # nowy licznik postępu: poprzedni jest już pełny
                self.end_counter(now, out)
                self.counter = ""
            if self.counter is not None:                  # licznik trwa do końca wiersza (może przyjść w kawałkach)
                seg, newline, part = part.partition("\n")
                self.counter += seg
                if not newline:
                    continue
                self.end_counter(now, out, final=True)
                if not self.at_line_start:
                    out.append("\n")
                    self.at_line_start = True
            for line in part.splitlines(keepends=True):
                if self.at_line_start and line.strip():
                    gap = now - self.last_line if self.last_line is not None else 0
                    out.append(self.stamp(now) + (f" [+{self.span(gap)}]" if gap >= self.SHOW_GAP else "") + " ")
                    self.last_line = now
                out.append(line)
                self.at_line_start = line.endswith("\n")
        return "".join(out)

    def rotate(self):
        """X6: dziennik ponad LOG_MAX_BYTES przesuwa się do dziennik.1.txt, starsze o jeden dalej."""
        path = Path(self.log_file)
        try:
            if path.stat().st_size < self.LOG_MAX_BYTES:
                return
            for n in range(self.LOG_KEEP, 0, -1):
                older = path.with_name(f"{path.stem}.{n}{path.suffix}")
                newer = path.with_name(f"{path.stem}.{n - 1}{path.suffix}") if n > 1 else path
                if newer.exists():
                    os.replace(newer, older)
        except OSError:
            pass

    def write(self, text):
        if not text:
            return
        self.last_text_at = self.clock()
        self.events.put(("log", text))
        if self.log_file:
            kept = self.file_text(text)
            if kept:
                self.writes += 1
                if self.writes % 200 == 1:
                    self.rotate()
                try:
                    with open(self.log_file, "a", encoding="utf-8") as f:
                        f.write(kept)
                except OSError:
                    pass

    def flush(self):
        pass


def ollama_models():
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=3) as r:
            return sorted(m["name"] for m in json.load(r).get("models", []))
    except (urllib.error.URLError, OSError, ValueError):
        return []


def changelog_text():
    """Treść CHANGELOG.md: obok skryptu, a w .exe — dołączona przy budowaniu (sys._MEIPASS)."""
    for folder in (Path(getattr(sys, "_MEIPASS", APP_DIR)), APP_DIR, Path(__file__).resolve().parent):
        try:
            return (folder / "CHANGELOG.md").read_text(encoding="utf-8")
        except OSError:
            continue
    return tr('Historia zmian jest na GitHubie: https://github.com/gregmol123/mkv-translator/blob/main/CHANGELOG.md')


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "MKV Translator"


def startup_command():
    """Polecenie dla autostartu Windows: okno kolejki, które samo wznawia pracę (--autostart)."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --autostart'
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    return f'"{pythonw if pythonw.exists() else sys.executable}" "{Path(__file__).resolve().with_name("translate_mkv.py")}" --gui --autostart'


def startup_enabled():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return bool(winreg.QueryValueEx(key, RUN_NAME)[0])
    except (ImportError, OSError):
        return False


def set_startup(on):
    """Włącza/wyłącza uruchamianie programu przy logowaniu do Windows (wpis Run bieżącego użytkownika).
    Przy logowaniu, a nie przy starcie systemu: dyski sieciowe i ich hasła istnieją dopiero w sesji użytkownika."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if on:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, startup_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass


def keep_awake(on):
    """Komputer nie zasypia, póki kolejka pracuje (ekran może się wyłączać). Wywoływane z wątku okna."""
    try:
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
    except (ImportError, AttributeError, OSError):
        pass                                  # poza Windows nic do zrobienia


QUEUE_BACKUPS = 2               # kolejka.json.bak1 (nowsza), .bak2
QUEUE_BACKUP_EVERY = 600        # s — kopia zapasowa kolejki najwyżej co tyle (zapis idzie przy każdej zmianie stanu)


def queue_backups(path):
    return [path.with_name(f"{path.name}.bak{n}") for n in range(1, QUEUE_BACKUPS + 1)]


def read_queue_file(path):
    """(dane, źródło) z kolejki: najpierw plik, a gdy jest uszkodzony albo go brak — najnowsza czytelna kopia.
    Uszkodzony plik zostaje przemianowany (…uszkodzony-RRRRMMDD-GGMM), żeby pierwszy zapis go nie nadpisał.
    (None, None), gdy nie ma żadnej czytelnej wersji."""
    broken = False
    for source in [path, *queue_backups(path)]:
        try:
            data = json.loads(source.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("zły format")
        except FileNotFoundError:
            continue
        except (OSError, ValueError, UnicodeDecodeError):
            broken = broken or source == path
            continue
        if broken:
            try:
                path.replace(path.with_name(f"{path.name}.uszkodzony-{time.strftime('%Y%m%d-%H%M')}"))
            except OSError:
                pass
        return data, source
    if broken:
        try:
            path.replace(path.with_name(f"{path.name}.uszkodzony-{time.strftime('%Y%m%d-%H%M')}"))
        except OSError:
            pass
    return None, None


def write_queue_file(path, data, backup=False):
    """Zapis kolejki odporny na zanik prądu: plik tymczasowy + fsync + podmiana; backup=True najpierw przesuwa
    kopie (.bak1 → .bak2) i kopiuje bieżący plik do .bak1."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=1))
        f.flush()
        os.fsync(f.fileno())
    if backup and path.exists():
        baks = queue_backups(path)
        for older, newer in zip(reversed(baks), reversed(baks[:-1])):
            if newer.exists():
                os.replace(newer, older)
        shutil.copy2(path, baks[0])
    os.replace(tmp, path)


def tk_error():
    import tkinter
    return tkinter.TclError


class QueueApp:
    WAITING, RUNNING = "Oczekuje", "W toku..."
    MUXING = "Składanie..."                  # X5: napisy gotowe, plik MKV składa się w tle

    # opcje okna zapisywane razem z kolejką
    SAVED_OPTIONS = ("recursive", "model", "mux", "keep", "force", "whisper", "asr", "separate",
                     "lektor", "voice", "replace_audio", "parallel", "move_done", "notify_toast", "ntfy_topic",
                     "source", "target", "repair_model", "whisper_model", "backup", "backup_days", "diarize", "phase")
    # listy wyboru, w których okno pokazuje tekst w swoim języku, a kolejka zapisuje klucz (tekst polski)
    AUTO = "automatycznie"
    CHOICE_OPTIONS = {"source": SOURCE_CHOICES, "target": TARGET_CHOICES, "lektor": ("brak",), "repair_model": (AUTO,)}
    FINISHED = FINISHED_STATES               # z tymi stanami film trafia do folderu skonczone
    # stan "Ma polskie" oznacza dziś napisy w wybranym języku docelowym (klucz zostaje dla zapisanych kolejek)
    STATE_LABELS = {"Ma polskie": "Ma już napisy"}
    STATE_COLORS = {"Gotowe": {"foreground": "#1a7f37"}, "Ma polskie": {"foreground": "#2f6f4f"},
                    "Do sprawdzenia": {"foreground": "#8250df"},
                    "Błąd": {"foreground": "#cf222e"}, "Przerwano": {"foreground": "#9a6700"},
                    "Pominięto": {"foreground": "#6e7781"},
                    "W toku...": {"foreground": "#0b5cad", "background": "#e3f0ff"},
                    "Składanie...": {"foreground": "#0b5cad"}}
    PROGRESS_RE = re.compile(r"(przetłumaczono|translated|lektor:?|voice-over:?|kwestia|cue|rozpozna\w*|recogni\w*)"
                             r"\D*(\d+)\s*/\s*(\d+)")

    def __init__(self, root, paths, queue_file=None):
        import queue
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk, self.root = tk, ttk, root
        self.events = queue.Queue()
        self.engine = None
        self.running = False
        self.current = None
        self.modes = {}                       # przerwane pliki: "resume" albo "restart"
        self.forced = set()                   # tłumaczone od nowa — przerwanie i wznowienie tego nie kasuje
        self.net_retries = {}                 # ile razy plik wznawiano po zaniku łącza z serwerem
        self.queue_backup_at = 0.0            # kiedy ostatnio zrobiono kopię kolejki (.bak1)
        self.transient_retries = {}           # ile razy plik ponawiano po chwilowym błędzie karty/Ollamy
        self.states = {}                      # stan pliku (klucz po polsku); w tabeli widać tr(stan)
        self.tracks = {}                      # ścieżka napisów wybrana ręcznie dla pliku (numer od 1)
        self.reasons = {}                     # X16: przyczyna błędu pliku (tekst błędu)
        self.prios = {}                       # priorytet pliku: 1 wysoki, -1 niski (brak = normalny)
        self.drag = None                      # przeciągany wiersz kolejki
        self.alive = True                     # False po przebudowie okna w innym języku
        self.roots = {}                       # folder dodany do kolejki, z którego pochodzi plik
        self.move_flag = False                # stan pola "gotowe → skonczone" odczytany w wątku okna
        self.durations = []                   # czasy plików przetworzonych w tej sesji (do szacowania końca)
        self.avg_seconds = None               # średni czas pliku z poprzednich sesji (zapisany z kolejką)
        self.kinds = []                       # X6: (ze słuchu?, czas) plików tej sesji — osobne ETA
        self.avg_kind = {}                    # X6: średnie z poprzednich sesji: {"speech": s, "subs": s}
        self.last_kind = False
        self.stuck_alerted = None             # X6: plik, o którego staniu już powiadomiono
        self.progress_base = ""
        self.file_started = self.run_started = None
        self.hang_streak = 0                  # X3: 1 = poprzedni plik pominięty po zawieszeniu
        from concurrent.futures import ThreadPoolExecutor
        self.mux_pool = ThreadPoolExecutor(max_workers=1)   # X5: składanie MKV w tle, po jednym pliku
        self.mux_pending = 0
        self.stop_reason = None               # awaria narzędzia, która zatrzymała kolejkę (do powiadomienia)
        self.queue_file = queue_file          # tu kolejka i jej stan czekają na następne uruchomienie
        self.plex_log = queue_file.with_name("plex_nazwy.json") if queue_file else None
        # dziennik obok programu: zostaje po zamknięciu okna, więc da się sprawdzić przyczynę błędów
        sys.stdout = sys.stderr = LogWriter(self.events, queue_file.with_name("dziennik.txt") if queue_file else None)

        root.title(tr('MKV Translator {0} — tłumaczenie napisów', VERSION))
        self.scale = max(1.0, root.winfo_fpixels("1i") / 96)   # skalowanie ekranu (1.0 = 100%)
        px = self.px
        root.geometry(f"{min(px(1320), root.winfo_screenwidth() - 40)}x{min(px(800), root.winfo_screenheight() - 90)}")
        root.minsize(px(1040), px(600))
        self.apply_theme(ttk.Style())

        # ---- pasek narzędzi: dodawanie i porządkowanie kolejki | narzędzia | start/stop
        bar = ttk.Frame(root, padding=(10, 10, 10, 6))
        bar.pack(fill="x")
        ttk.Button(bar, text=tr('＋ Dodaj pliki...'), command=self.add_files).pack(side="left")
        ttk.Button(bar, text=tr('＋ Dodaj folder...'), command=self.add_folder).pack(side="left", padx=(4, 0))
        self.recursive = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text=tr('z podfolderami'), variable=self.recursive).pack(side="left", padx=(6, 0))
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=10)
        for label, cmd in (("⤒", self.move_top), ("▲", lambda: self.move(-1)), ("▼", lambda: self.move(1)),
                           ("⤓", self.move_bottom)):
            ttk.Button(bar, text=label, command=cmd, width=3, style="Icon.TButton").pack(side="left", padx=(0, 2))
        prio_btn = ttk.Menubutton(bar, text=tr('Priorytet'), width=len(tr('Priorytet')) + 1)
        prio_menu = tk.Menu(prio_btn, tearoff=False)
        self.fill_menu(prio_menu, [(tr(label), lambda p=p: self.prioritize(p)) for p, label in self.PRIORITIES.items()])
        prio_btn["menu"] = prio_menu
        prio_btn.pack(side="left", padx=(6, 4))
        for label, cmd in ((tr("↻ Ponów"), self.requeue), (tr("✕ Usuń"), self.remove)):
            ttk.Button(bar, text=label, command=cmd, width=len(label) + 1).pack(side="left", padx=(0, 4))
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=10)
        tools = ttk.Menubutton(bar, text=tr('Narzędzia'), width=len(tr('Narzędzia')) + 1)
        menu = tk.Menu(tools, tearoff=False)
        self.fill_menu(menu, ((tr('Ustaw równoległość w Ollamie teraz (restart Ollamy)'),
                               lambda: self.apply_parallel(then_start=False)),
                              (tr('Popraw oznaczone „Do sprawdzenia”'), self.repair_flagged),
                              (tr('Seriale tłumaczone ze słuchu...'), self.speech_dialog),
                              (tr('Sprawdź, które pliki mają już napisy'), self.check_polish),
                              (tr('Pokrycie biblioteki...'), self.coverage_dialog),
                              (tr('Słowniczek i ustawienia serialu...'), self.glossary_dialog),
                              (tr('Nazwy Plex...'), self.plex_dialog), (tr('Zamień TS → MKV'), self.ts_to_mkv), None,
                              (tr('Zapisz kolejkę do pliku...'), self.export_queue),
                              (tr('Usuń zakończone z kolejki'), self.clear_done), (tr('Wyczyść całą kolejkę'), self.clear),
                              None, (tr('Raport jakości tłumaczeń'), self.open_report), (tr('Otwórz dziennik'), self.open_log),
                              (tr('Sprawdź instalację'), self.check_install), None,
                              (tr('Pobierz model Ollamy...'), self.pull_dialog), None,
                              (tr('Co nowego (historia zmian)'), self.changelog_dialog)))
        tools["menu"] = menu
        tools.pack(side="left")
        self.stop_btn = ttk.Button(bar, text=tr('■ Stop'), command=self.stop, state="disabled", style="Stop.TButton")
        self.stop_btn.pack(side="right")
        self.start_btn = ttk.Button(bar, text=tr('▶ Start'), command=self.start, style="Start.TButton")
        self.start_btn.pack(side="right", padx=(0, 6))
        # język okna: zmiana przebudowuje okno (kolejka i ustawienia zostają)
        self.ui_lang = tk.StringVar(value=UI_LANGS[ui["lang"]])
        lang_box = ttk.Combobox(bar, textvariable=self.ui_lang, values=list(UI_LANGS.values()), width=8,
                                state="readonly")
        lang_box.pack(side="right", padx=(0, 16))
        lang_box.bind("<<ComboboxSelected>>", lambda e: self.switch_ui_lang())
        ttk.Label(bar, text=tr('Język okna:')).pack(side="right", padx=(0, 4))

        # ---- środek: kolejka nad dziennikiem (lewa strona) i ustawienia (prawa strona)
        body = ttk.Panedwindow(root, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10)
        left = ttk.Panedwindow(body, orient="vertical")
        body.add(left, weight=1)

        qframe = ttk.Labelframe(left, text=tr('Kolejka'), padding=6, style="Head.TLabelframe")
        left.add(qframe, weight=3)
        self.tree = ttk.Treeview(qframe, columns=("prio", "file", "dir", "track", "state"), show="headings",
                                 selectmode="extended")
        for col, text, width, stretch in (("prio", tr("Priorytet"), 90, False), ("file", tr("Plik"), 360, True),
                                          ("dir", tr("Folder"), 280, True), ("track", tr("Napisy"), 70, False),
                                          ("state", tr("Stan"), 120, False)):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=self.px(width), stretch=stretch)
        self.tree.tag_configure("odd", background=self.C["stripe"])   # paski — najpierw, stany mają pierwszeństwo
        self.tree.tag_configure("high", font=("Segoe UI Semibold", 10))
        for state, colors in self.STATE_COLORS.items():
            self.tree.tag_configure(state, **colors)
        scroll = ttk.Scrollbar(qframe, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Delete>", lambda e: self.remove())
        self.tree.bind("<Double-1>", lambda e: self.open_folder())
        self.tree.bind("<Button-3>", self.context_menu)
        # przeciąganie wierszy myszą zmienia kolejność; Ctrl+strzałki / Ctrl+Home / Ctrl+End — z klawiatury
        self.tree.bind("<ButtonPress-1>", self.drag_start, add="+")
        self.tree.bind("<B1-Motion>", self.drag_motion, add="+")
        self.tree.bind("<ButtonRelease-1>", self.drag_end, add="+")
        self.tree.bind("<<TreeviewSelect>>", self.show_reason, add="+")
        for key, cmd in (("<Control-Up>", lambda: self.move(-1)), ("<Control-Down>", lambda: self.move(1)),
                         ("<Control-Home>", self.move_top), ("<Control-End>", self.move_bottom)):
            self.tree.bind(key, lambda e, cmd=cmd: (cmd(), "break")[1])
        self.row_menu = tk.Menu(root, tearoff=False)
        self.fill_menu(self.row_menu, ((tr('Otwórz folder'), self.open_folder),
                                       (tr('Ponów (ustaw jako oczekujące)'), self.requeue),
                                       (tr('Ponów wszystkie z tą przyczyną błędu'), self.requeue_same_reason),
                                       (tr('Słowniczek i ustawienia serialu...'), self.glossary_dialog),
                                       (tr('Wybierz ścieżkę napisów...'), self.track_dialog), None,
                                       (tr('Pokaż uwagi (kwestie do przejrzenia)'), self.open_notes),
                                       (tr('Otwórz w Subtitle Edit'), self.open_subtitle_edit), None))
        for prio, label in self.PRIORITIES.items():
            self.row_menu.add_command(label=tr('Priorytet: {0}', tr(label)), command=lambda p=prio: self.prioritize(p))
        self.row_menu.add_separator()
        self.fill_menu(self.row_menu, ((tr('Na początek kolejki'), self.move_top), (tr('W górę'), lambda: self.move(-1)),
                                       (tr("W dół"), lambda: self.move(1)), (tr('Na koniec kolejki'), self.move_bottom),
                                       None, (tr('Usuń z kolejki'), self.remove)))

        lframe = ttk.Labelframe(left, text=tr('Dziennik'), padding=4, style="Head.TLabelframe")
        left.add(lframe, weight=1)
        self.log = tk.Text(lframe, height=10, state="disabled", wrap="none", font=("Cascadia Mono", 9),
                           relief="flat", background=self.C["card"], foreground="#374151", borderwidth=0,
                           highlightthickness=0, padx=8, pady=6, selectbackground=self.C["select"])
        log_scroll = ttk.Scrollbar(lframe, command=self.log.yview)
        self.log.configure(yscrollcommand=log_scroll.set)
        log_scroll.pack(side="right", fill="y")
        self.log.pack(fill="both", expand=True)

        side = ttk.Frame(body, padding=(10, 0, 0, 0))
        body.add(side, weight=0)

        def group(title):
            frame = ttk.Labelframe(side, text=title, padding=(10, 2, 10, 4), style="Head.TLabelframe")
            frame.pack(fill="x", pady=(0, 6))
            frame.columnconfigure(1, weight=1)
            return frame

        def check(frame, row, text, var):
            ttk.Checkbutton(frame, text=text, variable=var).grid(row=row, column=0, columnspan=2, sticky="w", pady=1)

        g = group(tr('Tłumaczenie'))
        models = ollama_models()
        self.model = tk.StringVar(value=OLLAMA_MODEL if OLLAMA_MODEL in models or not models else models[0])
        ttk.Label(g, text=tr('Model:')).grid(row=0, column=0, sticky="w")
        row = ttk.Frame(g)
        row.grid(row=0, column=1, sticky="ew", pady=2)
        self.model_box = ttk.Combobox(row, textvariable=self.model, values=models, width=22)
        self.model_box.pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="⇩", width=3, command=self.pull_dialog).pack(side="left", padx=(4, 0))
        ttk.Label(g, text=tr('Do poprawek:')).grid(row=1, column=0, sticky="w")
        self.repair_model = tk.StringVar(value=tr(self.AUTO))
        self.repair_box = ttk.Combobox(g, textvariable=self.repair_model, values=[tr(self.AUTO), *models],
                                       width=26, state="readonly")
        self.repair_box.grid(row=1, column=1, sticky="ew", pady=2)
        ttk.Label(g, text=tr('Równolegle:')).grid(row=2, column=0, sticky="w")
        self.parallel = tk.IntVar(value=2)
        par = ttk.Frame(g)
        par.grid(row=2, column=1, sticky="w", pady=2)
        ttk.Spinbox(par, from_=1, to=8, width=4, textvariable=self.parallel).pack(side="left")
        # ile zapytań naraz przyjmuje sama Ollama (OLLAMA_NUM_PARALLEL); przy Starcie wyrównywane do pola obok
        self.server_par = ttk.Label(par, text="", style="Muted.TLabel")
        self.server_par.pack(side="left", padx=(8, 0))
        self.show_server_parallel()
        ttk.Label(g, text=tr('Z języka:')).grid(row=3, column=0, sticky="w")
        self.source = tk.StringVar(value=tr(self.AUTO))
        ttk.Combobox(g, textvariable=self.source, values=[tr(k) for k in SOURCE_CHOICES], width=14,
                     state="readonly").grid(row=3, column=1, sticky="w", pady=2)
        ttk.Label(g, text=tr('Na język:')).grid(row=4, column=0, sticky="w")
        self.target = tk.StringVar(value=tr("polski"))
        ttk.Combobox(g, textvariable=self.target, values=[tr(k) for k in TARGET_CHOICES], width=14,
                     state="readonly").grid(row=4, column=1, sticky="w", pady=2)
        self.force = tk.BooleanVar(value=False)
        check(g, 5, tr('tłumacz ponownie (nawet gdy napisy już są)'), self.force)

        g = group(tr('Zapis wyniku'))
        self.mux = tk.BooleanVar(value=True)
        self.keep = tk.BooleanVar(value=False)
        self.move_done = tk.BooleanVar(value=True)
        check(g, 0, tr('wbuduj napisy do pliku MKV'), self.mux)
        check(g, 1, tr('zostaw oryginał (kopia .pl.mkv / .en.mkv)'), self.keep)
        check(g, 2, tr('gotowe → folder „{0}” (dyski lokalne)', DONE_DIR), self.move_done)
        # kopia oryginału przy podmianie: zmiana nazwy na .orig.mkv, program kasuje ją po podanej liczbie dni
        self.backup = tk.BooleanVar(value=False)
        self.backup_days = tk.IntVar(value=7)
        row = ttk.Frame(g)
        row.grid(row=3, column=0, columnspan=2, sticky="w", pady=1)
        ttk.Checkbutton(row, text=tr('kopia oryginału .orig.mkv przez'), variable=self.backup).pack(side="left")
        ttk.Spinbox(row, from_=1, to=90, width=4, textvariable=self.backup_days).pack(side="left", padx=(4, 4))
        ttk.Label(row, text=tr('dni')).pack(side="left")

        g = group(tr('Gdy brak napisów'))
        self.whisper = tk.BooleanVar(value=True)
        self.asr = tk.StringVar(value="GigaAM+Whisper")   # B8: najmniej błędów w pomiarze (10,8% wobec 13,2%)
        self.separate = tk.BooleanVar(value=True)
        check(g, 0, tr('rozpoznaj mowę z dźwięku'), self.whisper)
        ttk.Label(g, text=tr('Silnik:')).grid(row=1, column=0, sticky="w")
        ttk.Combobox(g, textvariable=self.asr, values=["GigaAM", "GigaAM-RNNT", "GigaAM-v4", "Whisper", "GigaAM+Whisper",
                                                          "GigaAM-v4+Whisper", "GigaAM+v4+Whisper"], width=18,
                     state="readonly").grid(row=1, column=1, sticky="w", pady=2)
        # GigaAM zna tylko rosyjski — inne języki mowy zawsze rozpoznaje Whisper w wybranym rozmiarze
        ttk.Label(g, text=tr('Model Whisper:')).grid(row=2, column=0, sticky="w")
        self.whisper_model = tk.StringVar(value=WHISPER_MODELS[0])
        ttk.Combobox(g, textvariable=self.whisper_model, values=WHISPER_MODELS, width=14,
                     state="readonly").grid(row=2, column=1, sticky="w", pady=2)
        check(g, 3, tr('oddziel głos od muzyki (Demucs)'), self.separate)
        self.diarize = tk.BooleanVar(value=False)
        check(g, 4, tr('rozpoznawaj mówców (myślniki, płeć; pyannote)'), self.diarize)
        self.phase = tk.BooleanVar(value=True)
        check(g, 5, tr('tryb fazowy: mowa kilku plików pod rząd, składanie MKV w tle'), self.phase)

        g = group(tr('Lektor'))
        self.lektor = tk.StringVar(value=tr("brak"))
        self.voice = tk.StringVar()
        self.replace_audio = tk.BooleanVar(value=False)
        ttk.Label(g, text=tr('Silnik:')).grid(row=0, column=0, sticky="w")
        lektor_box = ttk.Combobox(g, textvariable=self.lektor, values=[tr("brak"), "Piper", "XTTS-v2", "VoxCPM2", *WORKER_TTS, *ELEVEN_MODELS, GOOGLE_NAME],
                                  width=26, state="readonly")
        lektor_box.grid(row=0, column=1, sticky="w", pady=2)
        lektor_box.bind("<<ComboboxSelected>>", lambda e: self.lektor_changed())
        ttk.Label(g, text=tr('Głos:')).grid(row=1, column=0, sticky="w")
        self.voice_box = ttk.Combobox(g, textvariable=self.voice, width=26, state="disabled")
        self.voice_box.grid(row=1, column=1, sticky="ew", pady=2)
        self.sample_btn = ttk.Button(g, text=tr('Próbka głosu...'), command=self.pick_sample, state="disabled")
        self.sample_btn.grid(row=2, column=1, sticky="w", pady=2)
        self.listen_btn = ttk.Button(g, text=tr('Odsłuchaj'), command=self.listen_voice, state="disabled")
        self.listen_btn.grid(row=2, column=1, sticky="e", pady=2)
        check(g, 3, tr('usuń oryginalne audio'), self.replace_audio)

        g = group(tr('Po zakończeniu kolejki'))
        self.notify_toast = tk.BooleanVar(value=True)
        self.ntfy_topic = tk.StringVar()
        check(g, 0, tr('powiadomienie Windows'), self.notify_toast)
        ttk.Label(g, text=tr('Telefon (ntfy):')).grid(row=1, column=0, sticky="w")
        ttk.Entry(g, textvariable=self.ntfy_topic, width=20).grid(row=1, column=1, sticky="ew", pady=2)
        ttk.Button(g, text=tr('Wyślij próbne'), command=self.test_notify).grid(row=2, column=1, sticky="w", pady=2)
        self.win_start = tk.BooleanVar(value=startup_enabled())
        ttk.Checkbutton(g, text=tr('uruchamiaj z Windows (kolejka rusza sama)'), variable=self.win_start,
                        command=self.toggle_startup).grid(row=3, column=0, columnspan=2, sticky="w", pady=2)

        # ---- pasek stanu: postęp całej kolejki i bieżącego pliku
        foot = ttk.Frame(root, padding=(10, 6, 10, 10))
        foot.pack(side="bottom", fill="x", before=body)   # pasek stanu zawsze widoczny, nawet w niskim oknie
        self.progress = ttk.Progressbar(foot, length=self.px(260), maximum=1)
        self.progress.pack(side="left")
        self.status = ttk.Label(foot, text=tr('Dodaj pliki lub foldery do kolejki.'))
        self.status.pack(side="left", padx=10)
        self.file_progress = ttk.Label(foot, text="", foreground=self.C["accent"])
        self.file_progress.pack(side="right")
        self.eta = ttk.Label(foot, text="", style="Muted.TLabel")
        self.eta.pack(side="right", padx=(0, 16))

        if not models:
            print(tr('UWAGA: Ollama nie odpowiada pod {0} — uruchom ją przed startem.', OLLAMA_URL))
        self.load_queue()
        self.add(paths)
        if os.environ.get("MKV_AUTOSTART") == "1":   # uruchomienie z harmonogramu/skryptu: kolejka rusza sama
            root.after(1500, lambda: self.start(auto=True))
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)

    # jasny, płaski wygląd: karty na szarym tle, niebieski akcent (motyw "clam" — działa wszędzie bez dodatków)
    C = {"bg": "#f3f4f6", "card": "#ffffff", "text": "#1f2937", "muted": "#6b7280", "accent": "#2563eb",
         "accent_hover": "#1d4ed8", "border": "#e5e7eb", "select": "#dbeafe", "stripe": "#f9fafb", "hover": "#eef2ff"}

    def px(self, n):
        """Wymiar w pikselach przeliczony na skalowanie ekranu."""
        return int(round(n * getattr(self, "scale", 1.0)))

    def apply_theme(self, style):
        c, font, px = self.C, ("Segoe UI", 10), self.px
        style.theme_use("clam")
        self.root.configure(background=c["bg"])
        for opt, value in (("*Menu.background", c["card"]), ("*Menu.foreground", c["text"]),
                           ("*Menu.activeBackground", c["select"]), ("*Menu.activeForeground", c["text"]),
                           ("*Menu.relief", "flat"), ("*Menu.font", font), ("*Toplevel.background", c["bg"]),
                           ("*TCombobox*Listbox.background", c["card"]), ("*TCombobox*Listbox.font", font),
                           ("*TCombobox*Listbox.selectBackground", c["select"]),
                           ("*TCombobox*Listbox.selectForeground", c["text"])):
            self.root.option_add(opt, value)
        style.configure(".", background=c["bg"], foreground=c["text"], font=font, bordercolor=c["border"],
                        lightcolor=c["bg"], darkcolor=c["bg"], troughcolor=c["border"], focuscolor=c["accent"],
                        selectbackground=c["select"], selectforeground=c["text"], insertcolor=c["text"])
        style.configure("TButton", background=c["card"], padding=(10, 5), relief="flat", borderwidth=1,
                        lightcolor=c["card"], darkcolor=c["card"])
        style.map("TButton", background=[("disabled", c["bg"]), ("pressed", c["select"]), ("active", c["hover"])],
                  foreground=[("disabled", "#9ca3af")], bordercolor=[("active", "#c7d2fe")])
        style.configure("Start.TButton", background=c["accent"], foreground="#ffffff", font=("Segoe UI", 10, "bold"),
                        padding=(18, 5), bordercolor=c["accent"], lightcolor=c["accent"], darkcolor=c["accent"])
        style.map("Start.TButton", background=[("disabled", "#93c5fd"), ("pressed", "#1e40af"),
                                               ("active", c["accent_hover"])],
                  foreground=[("disabled", "#ffffff")], bordercolor=[("active", c["accent_hover"])])
        style.configure("Stop.TButton", foreground="#b91c1c")
        style.configure("Icon.TButton", padding=(6, 5))
        style.configure("TMenubutton", background=c["card"], padding=(10, 5), relief="flat", borderwidth=1,
                        arrowcolor=c["muted"])
        style.map("TMenubutton", background=[("active", c["hover"])])
        style.configure("Head.TLabelframe", background=c["bg"], bordercolor="#d1d5db", relief="solid",
                        borderwidth=1, lightcolor=c["bg"], darkcolor=c["bg"])
        style.configure("Head.TLabelframe.Label", background=c["bg"], foreground=c["accent"],
                        font=("Segoe UI Semibold", 10))
        for name in ("Card.TFrame", "Card.TLabel", "Card.TCheckbutton"):
            style.configure(name, background=c["card"])
        style.configure("Muted.TLabel", foreground=c["muted"])
        style.configure("Card.Muted.TLabel", background=c["card"], foreground=c["muted"])
        style.map("Card.TCheckbutton", background=[("active", c["card"])])
        style.configure("TCheckbutton", indicatorbackground=c["card"], indicatorforeground="#ffffff",
                        indicatorrelief="flat", indicatormargin=(0, 0, 6, 0), padding=1)
        style.map("TCheckbutton", indicatorbackground=[("selected", c["accent"]), ("active", c["hover"])],
                  background=[("active", c["bg"])])
        for name in ("TCombobox", "TEntry", "TSpinbox"):
            style.configure(name, fieldbackground=c["card"], background=c["card"], arrowcolor=c["muted"],
                            padding=3, lightcolor=c["card"], darkcolor=c["card"])
            style.map(name, bordercolor=[("focus", c["accent"])], lightcolor=[("focus", c["accent"])],
                      fieldbackground=[("readonly", c["card"])])
        style.configure("Treeview", background=c["card"], fieldbackground=c["card"], foreground=c["text"],
                        rowheight=px(28), borderwidth=0, relief="flat")
        style.map("Treeview", background=[("selected", c["select"])], foreground=[("selected", c["text"])])
        style.configure("Treeview.Heading", background=c["stripe"], foreground=c["muted"], relief="flat",
                        font=("Segoe UI Semibold", 9), padding=(px(8), px(6)), borderwidth=0)
        style.map("Treeview.Heading", background=[("active", c["hover"])])
        style.configure("TProgressbar", background=c["accent"], troughcolor=c["border"], thickness=px(8),
                        bordercolor=c["border"], lightcolor=c["accent"], darkcolor=c["accent"])
        style.configure("TScrollbar", background="#d1d5db", troughcolor=c["card"], bordercolor=c["card"],
                        arrowcolor=c["muted"], lightcolor="#d1d5db", darkcolor="#d1d5db", gripcount=0)
        style.map("TScrollbar", background=[("active", "#9ca3af")])
        style.configure("TPanedwindow", background=c["bg"])
        style.configure("Sash", sashthickness=px(8), background=c["bg"], lightcolor=c["bg"], darkcolor=c["bg"])
        style.configure("TSeparator", background=c["border"])

    # ---- priorytety: wyższy idzie pierwszy, w obrębie priorytetu — kolejność w tabeli
    PRIORITIES = {1: "▲ wysoki", 0: "normalny", -1: "▼ niski"}

    def set_prio(self, item, prio):
        prio = prio if prio in self.PRIORITIES else 0
        if prio:
            self.prios[item] = prio
        else:
            self.prios.pop(item, None)
        self.tree.set(item, "prio", tr(self.PRIORITIES[prio]))

    def prioritize(self, prio):
        for item in self.tree.selection():
            self.set_prio(item, prio)
        self.update_status()

    def new_row(self, path, state=None, prio=0):
        """Nowy wiersz kolejki dla pliku (na końcu tabeli)."""
        path = Path(path)
        item = self.tree.insert("", "end", values=("", path.name, str(path.parent), "", ""))
        self.set_state(item, state or self.WAITING)
        self.set_prio(item, prio)
        return item

    def state_of(self, item):
        return self.states.get(item, self.WAITING)

    def set_state(self, item, state):
        self.states[item] = state
        self.tree.set(item, "state", tr(self.STATE_LABELS.get(state, state)))

    def set_track(self, item, track):
        if track:
            self.tracks[item] = int(track)
        else:
            self.tracks.pop(item, None)
        self.tree.set(item, "track", f"#{track}" if track else tr("auto"))

    def switch_ui_lang(self):
        """Przebudowuje okno w wybranym języku; kolejka i ustawienia przechodzą przez kolejka.json."""
        from tkinter import messagebox
        lang = next((k for k, v in UI_LANGS.items() if v == self.ui_lang.get()), "pl")
        if lang == ui["lang"]:
            return
        if self.running:
            self.ui_lang.set(UI_LANGS[ui["lang"]])
            messagebox.showinfo("MKV Translator", tr('Język okna można zmienić, gdy kolejka nie pracuje.'))
            return
        self.save_queue()
        set_ui_lang(lang)
        stop_helper()                         # proces audio wystartuje z komunikatami w nowym języku
        self.save_queue()
        self.alive = False
        for child in self.root.winfo_children():
            child.destroy()
        QueueApp(self.root, [], self.queue_file)

    def track_dialog(self):
        """Wybór ścieżki napisów do tłumaczenia dla zaznaczonego filmu (zamiast wyboru automatycznego)."""
        from tkinter import messagebox
        selected = [i for i in self.tree.selection() if i != self.current]
        if not selected:
            return
        item = selected[0]
        path = Path(self.tree.set(item, "dir")) / self.tree.set(item, "file")
        if path.suffix.lower() not in VIDEO_EXTS:
            messagebox.showinfo("MKV Translator", tr('Ścieżkę napisów wybiera się tylko dla filmów.'))
            return
        try:
            streams = subtitle_streams(path)
        except Exception as e:                # np. plik usunięty albo nieczytelny
            messagebox.showerror("MKV Translator", tr('Nie da się odczytać ścieżek: {0}', e))
            return
        if not streams:
            messagebox.showinfo("MKV Translator", tr('Plik nie ma wbudowanych napisów.'))
            return
        tk, ttk = self.tk, self.ttk
        win = tk.Toplevel(self.root)
        win.title(tr('Ścieżka napisów — {0}', path.name))
        win.transient(self.root)
        win.grab_set()
        frame = ttk.Frame(win, padding=10)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=tr('Którą ścieżkę tłumaczyć? (dotyczy {0} zaznaczonych plików)', len(selected))
                  ).pack(anchor="w")
        choice = tk.IntVar(value=self.tracks.get(item, 0))
        ttk.Radiobutton(frame, text=tr('automatycznie (najpełniejsza w języku źródłowym)'), value=0,
                        variable=choice).pack(anchor="w", pady=(6, 0))
        for n, st in enumerate(streams, 1):
            tags = st.get("tags", {})
            kind = tr("graficzne — OCR") if st.get("codec_name") == PGS else st.get("codec_name", "?")
            forced = tr(", wymuszone") if st.get("disposition", {}).get("forced") else ""
            text = f"#{n}  [{lang_of(st) or '?'}]  {tags.get('title', '')}  ({kind}{forced})"
            ttk.Radiobutton(frame, text=text, value=n, variable=choice).pack(anchor="w")

        def ok():
            for i in selected:
                self.set_track(i, choice.get() or None)
            self.save_queue()
            win.destroy()

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(10, 0))
        ttk.Button(buttons, text="OK", command=ok).pack(side="left")
        ttk.Button(buttons, text=tr('Anuluj'), command=win.destroy).pack(side="left", padx=6)

    def changelog_dialog(self):
        """Historia zmian (CHANGELOG.md, w .exe dołączony do programu) w osobnym oknie."""
        tk, ttk = self.tk, self.ttk
        if getattr(self, "log_win", None) and self.log_win.winfo_exists():
            self.log_win.lift()
            return
        text = changelog_text()
        win = self.log_win = tk.Toplevel(self.root)
        win.title(tr('Co nowego — MKV Translator {0}', VERSION))
        win.geometry(f"{self.px(820)}x{self.px(620)}")
        win.transient(self.root)
        frame = ttk.Frame(win, padding=8)
        frame.pack(fill="both", expand=True)
        box = tk.Text(frame, wrap="word", font=("Segoe UI", 10), relief="flat", padx=10, pady=8)
        scroll = ttk.Scrollbar(frame, command=box.yview)
        box.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        box.pack(fill="both", expand=True)
        box.tag_configure("h1", font=("Segoe UI", 15, "bold"), spacing3=6)
        box.tag_configure("h2", font=("Segoe UI", 12, "bold"), spacing1=12, spacing3=4, foreground="#0b5cad")
        box.tag_configure("h3", font=("Segoe UI", 10, "bold"), spacing1=6)
        for line in text.splitlines():
            clean = re.sub(r"\*\*|`|\[([^\]]+)\]\([^)]+\)", lambda m: m.group(1) or "", line)
            if line.startswith("### "):
                box.insert("end", clean[4:] + "\n", "h3")
            elif line.startswith("## "):
                box.insert("end", clean[3:] + "\n", "h2")
            elif line.startswith("# "):
                box.insert("end", clean[2:] + "\n", "h1")
            else:
                box.insert("end", ("• " + clean[2:] if clean.startswith("- ") else clean) + "\n")
        box.configure(state="disabled")
        ttk.Button(frame, text=tr('Zamknij'), command=win.destroy).pack(side="bottom", anchor="e", pady=(8, 0))

    def pull_dialog(self):
        """Pobieranie modelu do Ollamy (ollama pull) z postępem; po pobraniu odświeża listy modeli."""
        tk, ttk = self.tk, self.ttk
        if getattr(self, "pull_win", None) and self.pull_win.winfo_exists():
            self.pull_win.lift()
            return
        win = self.pull_win = tk.Toplevel(self.root)
        win.title(tr('Pobierz model Ollamy'))
        win.transient(self.root)
        frame = ttk.Frame(win, padding=10)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=tr('Nazwa modelu (z ollama.com/library), np. gemma4:31b:')).pack(anchor="w")
        name = tk.StringVar(value="translategemma:27b")
        ttk.Combobox(frame, textvariable=name, width=36,
                     values=["gemma4:31b", "translategemma:27b", "gemma4:26b", "qwen3.5:27b", "gemma3:27b",
                             "translategemma:12b", "gemma3:12b"]).pack(fill="x", pady=4)
        self.pull_bar = ttk.Progressbar(frame, length=360, maximum=1)
        self.pull_bar.pack(fill="x", pady=4)
        self.pull_label = ttk.Label(frame, text=tr('Duże modele mają 15–20 GB — pobieranie trwa kilka minut.'),
                                    foreground="#57606a")
        self.pull_label.pack(anchor="w")
        button = ttk.Button(frame, text=tr('Pobierz'))
        button.pack(anchor="e", pady=(8, 0))

        def start():
            model = name.get().strip()
            if not model:
                return
            button.configure(state="disabled")
            threading.Thread(target=self.pull_work, args=(model,), daemon=True).start()

        button.configure(command=start)

    def pull_work(self, model):
        """Wątek pobierania: /api/pull wysyła postęp jako wiersze JSON."""
        body = json.dumps({"model": model, "stream": True}).encode("utf-8")
        req = urllib.request.Request(f"{OLLAMA_URL}/api/pull", data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=3600) as r:
                for line in r:
                    data = json.loads(line or b"{}")
                    if data.get("error"):
                        raise FatalError(data["error"])
                    total, done = data.get("total"), data.get("completed")
                    self.events.put(("pull", data.get("status", ""), done / total if total and done else None,
                                     False))
            print(tr('\nPobrano model Ollamy: {0}', model))
            self.events.put(("pull", tr('Gotowe: {0}', model), 1.0, True))
        except (urllib.error.URLError, OSError, ValueError, FatalError) as e:
            print(tr('\nNie udało się pobrać modelu {0}: {1}', model, e))
            self.events.put(("pull", tr('Błąd: {0}', e), None, True))

    def pull_progress(self, status, fraction, finished):
        win = getattr(self, "pull_win", None)
        if win is not None and win.winfo_exists():
            self.pull_label.configure(text=status + (f"  {fraction:.0%}" if fraction is not None else ""))
            if fraction is not None:
                self.pull_bar.configure(value=fraction)
        if finished:                          # nowy model od razu na listach wyboru
            models = ollama_models()
            self.model_box.configure(values=models)
            self.repair_box.configure(values=[tr(self.AUTO), *models])

    def lektor_changed(self):
        voices = {"Piper": PIPER_VOICES, "XTTS-v2": XTTS_VOICES, "VoxCPM2": VOXCPM_VOICES, GOOGLE_NAME: GOOGLE_VOICES,
                  **{name: CLONE_VOICES for name in WORKER_TTS}}.get(self.lektor.get(),
                                                                    ELEVEN_VOICES if self.lektor.get() in ELEVEN_MODELS else [])
        self.voice_box.configure(values=voices, state="normal" if voices else "disabled")
        self.voice.set(voices[0] if voices else "")
        self.sample_btn.configure(state="normal" if self.lektor.get() in ("XTTS-v2", "VoxCPM2", *WORKER_TTS) else "disabled")
        self.listen_btn.configure(state="normal" if voices else "disabled")

    def listen_voice(self):
        """Krótka próbka wybranego lektora (ElevenLabs zużywa na nią kilkadziesiąt znaków z abonamentu)."""
        name, voice = self.lektor.get(), self.voice.get().strip()
        engine = {"Piper": "piper", "XTTS-v2": "xtts", "VoxCPM2": "voxcpm", GOOGLE_NAME: "google", **WORKER_TTS}.get(name) or ("elevenlabs" if name in ELEVEN_MODELS else None)
        if not engine:
            return
        self.listen_btn.configure(state="disabled")
        print("\n" + tr('Odsłuchanie lektora: {0}, {1}...', name, voice or tr('domyślny głos')))

        def run():
            import tempfile, winsound
            folder = Path(tempfile.mkdtemp(prefix="lektor_"))
            srt, wav = folder / "probka.srt", folder / "probka.wav"
            srt.write_text("1\n00:00:00,000 --> 00:00:05,000\nDzień dobry. Tak będzie brzmiał lektor w tym filmie.\n",
                           encoding="utf-8")
            try:
                cmd, env = helper_command()
                cmd += ["tts", str(srt), str(wav), "--engine", engine]
                if voice:
                    cmd += ["--voice", voice]
                if engine == "elevenlabs":
                    cmd += ["--model", ELEVEN_MODELS[name]]
                res = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if res.returncode == 0 and wav.exists():
                    winsound.PlaySound(str(wav), winsound.SND_FILENAME)
                else:
                    lines = [l for l in (res.stderr + res.stdout).splitlines() if l.strip()]
                    print(tr('Odsłuchanie nie powiodło się: {0}', lines[-1] if lines else res.returncode))
            except Exception as e:
                print(tr('Odsłuchanie nie powiodło się: {0}', e))
            finally:
                shutil.rmtree(folder, ignore_errors=True)
                self.root.after(0, lambda: self.listen_btn.configure(
                    state="normal" if self.voice_box.cget("state") != "disabled" else "disabled"))

        threading.Thread(target=run, daemon=True).start()

    def pick_sample(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(title=tr('Próbka głosu do naśladowania (6–30 s czystej mowy)'),
                                          filetypes=[(tr("Dźwięk"), "*.wav *.flac")])
        if path:
            self.voice.set(path)

    # ---- kolejka

    def add(self, paths):
        queued = {str(Path(self.tree.set(i, "dir")) / self.tree.set(i, "file")) for i in self.tree.get_children()}
        for p in map(Path, paths):
            root = p.resolve() if p.is_dir() else p.resolve().parent
            for f in collect([p], self.recursive.get()):
                f = f.resolve()
                if str(f) not in queued and f.suffix.lower() in SUB_EXTS | VIDEO_EXTS:
                    queued.add(str(f))
                    item = self.new_row(f)
                    self.set_track(item, None)
                    self.roots[item] = str(root)
        self.update_status()

    def finish_move(self, item, path):
        """Po zakończeniu: przeniesienie filmu z dysku lokalnego do folderu skonczone (w wątku roboczym)."""
        if not self.move_flag or path.suffix.lower() not in VIDEO_EXTS or not is_local(path) \
                or DONE_DIR in path.parts:          # już leży w "skonczone" (np. poprawiany ponownie)
            return
        try:
            new = move_done(path, self.roots.get(item) or path.parent)
            print(tr('    przeniesiono do {0}', new.parent))
            self.events.put(("renamed", item, new))
        except (FatalError, OSError) as e:
            print(tr('    nie przeniesiono do „{0}”: {1}', DONE_DIR, e))

    def start_dir(self, chosen=None):
        """Folder, w którym otwierają się okna wyboru: ostatnio użyty, a na początku MKV_START_DIR (np. W:\\plex)."""
        if chosen:
            self.last_dir = str(Path(chosen if Path(chosen).is_dir() else Path(chosen).parent))
            return self.last_dir
        for folder in (getattr(self, "last_dir", None), os.environ.get("MKV_START_DIR")):
            if folder and Path(folder).is_dir():
                return folder
        return None

    def add_files(self):
        from tkinter import filedialog
        files = filedialog.askopenfilenames(
            title=tr('Wybierz filmy MKV lub pliki napisów'), initialdir=self.start_dir(),
            filetypes=[(tr("Filmy i napisy"), "*.mkv *.avi *.mp4 *.m4v *.ts *.mov *.wmv *.mpg *.webm *.srt *.ass *.ssa *.vtt *.sub"),
                       ("Matroska", "*.mkv"),
                       (tr("Napisy"), "*.srt *.ass *.ssa *.vtt *.sub")])
        if files:
            self.start_dir(files[0])
            self.add(files)

    def add_folder(self):
        from tkinter import filedialog
        folder = filedialog.askdirectory(title=tr('Wybierz folder z filmami MKV lub napisami'),
                                         initialdir=self.start_dir())
        if folder:
            self.start_dir(str(Path(folder).parent))
            self.add([folder])

    def remove(self):
        for item in self.tree.selection():
            if item != self.current:          # pliku w toku nie da się usunąć
                self.tree.delete(item)
        self.update_status()

    def export_queue(self):
        """Zrzut kolejki: .csv (Excel: plik, folder, napisy, stan) albo .txt (pełne ścieżki, jedna w wierszu)."""
        from tkinter import filedialog, messagebox
        items = self.tree.get_children()
        if not items:
            messagebox.showinfo("MKV Translator", tr('Kolejka jest pusta.'))
            return
        path = filedialog.asksaveasfilename(
            title=tr('Zapisz kolejkę do pliku'), defaultextension=".csv", initialfile="kolejka.csv",
            filetypes=[(tr("Tabela CSV (Excel)"), "*.csv"), (tr("Lista ścieżek (tekst)"), "*.txt")])
        if not path:
            return
        rows = [[self.tree.set(i, c) for c in ("file", "dir", "track", "state")] for i in items]
        try:
            if path.lower().endswith(".txt"):
                Path(path).write_text("".join(str(Path(d) / f) + "\n" for f, d, _, _ in rows), encoding="utf-8")
            else:
                import csv
                with open(path, "w", encoding="utf-8-sig", newline="") as fh:
                    w = csv.writer(fh, delimiter=";")
                    w.writerow([tr("Plik"), tr("Folder"), tr("Napisy"), tr("Stan")])
                    w.writerows(rows)
        except OSError as e:
            messagebox.showerror("MKV Translator", tr('Nie zapisano kolejki: {0}', e))
            return
        messagebox.showinfo("MKV Translator", tr('Zapisano {0} pozycji kolejki do {1}', len(rows), path))

    def clear_done(self):
        for item in self.tree.get_children():
            if self.state_of(item) not in (self.WAITING, self.RUNNING):
                self.tree.delete(item)
        self.update_status()

    def clear(self):
        for item in self.tree.get_children():
            if item != self.current:
                self.tree.delete(item)
        self.update_status()

    def move(self, step):
        items = list(self.tree.selection())
        for item in (items if step < 0 else reversed(items)):
            index = self.tree.index(item) + step
            if 0 <= index < len(self.tree.get_children()):
                self.tree.move(item, "", index)
        if items:
            self.tree.see(items[0])
        self.update_status()

    def move_to(self, index):
        """Przenosi zaznaczone wiersze (z zachowaniem ich kolejności) na pozycję index."""
        items = [i for i in self.tree.get_children() if i in self.tree.selection()]
        for n, item in enumerate(items):
            self.tree.move(item, "", index + n if index >= 0 else "end")
        if items:
            self.tree.see(items[0])
        self.update_status()

    def move_top(self):
        self.move_to(0)

    def move_bottom(self):
        self.move_to(-1)

    def drag_start(self, event):
        row = self.tree.identify_row(event.y)
        self.drag = row if row and self.tree.identify_region(event.x, event.y) == "cell" else None

    def drag_motion(self, event):
        if not self.drag:
            return
        target = self.tree.identify_row(event.y)
        if target and target not in self.tree.selection():
            self.tree.configure(cursor="fleur")
            items = [i for i in self.tree.get_children() if i in self.tree.selection()]
            index = self.tree.index(target)
            for n, item in enumerate(items):
                self.tree.move(item, "", index + n if index < self.tree.index(items[0]) else index)
            self.tree.see(target)

    def drag_end(self, event):
        if self.drag:
            self.tree.configure(cursor="")
            self.drag = None
            self.update_status()

    def requeue(self):
        """Ustawia zaznaczone pliki z powrotem jako oczekujące — do ponownego tłumaczenia: pliki, które mają już
        napisy (gotowe, „ma już napisy”, do sprawdzenia), dostają tryb „od nowa”, żeby nie zostały znowu pominięte."""
        for item in self.tree.selection():
            if item != self.current:
                if self.state_of(item) in ("Gotowe", "Ma polskie", "Do sprawdzenia", "Pominięto"):
                    self.modes[item] = "repair"
                self.set_state(item, self.WAITING)
        self.update_status()

    def check_polish(self):
        """Sprawdza oczekujące pliki (w tle) i oznacza jako "Ma polskie" te, które mają już polskie napisy."""
        from tkinter import messagebox
        jobs = [(i, Path(self.tree.set(i, "dir")) / self.tree.set(i, "file")) for i in self.tree.get_children()
                if self.state_of(i) in (self.WAITING, "Błąd", "Pominięto")
                and Path(self.tree.set(i, "file")).suffix.lower() in VIDEO_EXTS]
        if self.running or not jobs:
            if not jobs:
                messagebox.showinfo("MKV Translator", tr('W kolejce nie ma oczekujących filmów do sprawdzenia.'))
            return
        self.running = True
        self.start_btn.configure(state="disabled")
        self.move_flag = self.move_done.get()
        OUT["code"] = TARGET_CHOICES.get(untr(self.target.get(), TARGET_CHOICES), "pl")

        def work():
            print(tr('\nSprawdzanie, czy są już napisy ({0}): {1} plików', target_adj(), len(jobs)))
            found = 0
            for item, f in jobs:
                try:
                    what = polish_embedded(f, subtitle_streams(f))
                    if what:
                        print(tr('    {0}: wbudowane — {1}', f.name, what))
                    else:
                        own = f.with_suffix(f".{OUT['code']}.srt")
                        side = own if own.exists() else external_polish(f)
                        what = side and f"obok filmu — {side.name}"
                        if what:
                            print(f"    {f.name}: {what}")
                except Exception as e:        # jeden nieczytelny plik nie może zawiesić okna
                    print(tr('    {0}: nie da się sprawdzić ({1})', f.name, e))
                    continue
                if what:
                    found += 1
                    self.events.put(("marked", item, "Ma polskie"))
                    self.finish_move(item, f)
            print(tr('Z gotowymi napisami: {0} z {1} (oznaczone „Ma już napisy” — Start je pomija)', found, len(jobs)))
            self.events.put(("checked",))

        threading.Thread(target=work, daemon=True).start()

    def ts_to_mkv(self):
        """Zamienia pliki TS z kolejki na MKV (w tle) i podmienia ich ścieżki w kolejce."""
        from tkinter import messagebox
        items = [i for i in self.tree.get_children()
                 if Path(self.tree.set(i, "file")).suffix.lower() in (".ts", ".m2ts") and i != self.current]
        if self.running or not items:
            if not items:
                messagebox.showinfo("MKV Translator", tr('W kolejce nie ma plików TS.'))
            return
        if not messagebox.askyesno("MKV Translator", tr('Zamienić {0} plików TS na MKV?\n\nObraz i dźwięk zostają bez zmian (bez przekodowania), polskie napisy .pl.srt trafiają do środka. Pliki TS zostaną usunięte po sprawdzeniu nowych.', len(items))):
            return
        self.running = True
        self.start_btn.configure(state="disabled")
        jobs = [(i, Path(self.tree.set(i, "dir")) / self.tree.set(i, "file")) for i in items]

        def work():
            print(tr('\nZamiana TS na MKV: {0} plików', len(jobs)))
            try:
                for item, src in jobs:
                    try:
                        dst = remux_to_mkv(src)
                        print(f"    {src.name} -> {dst.name}")
                        self.events.put(("renamed", item, dst))
                    except (FatalError, OSError) as e:
                        print(tr('    {0}: BŁĄD: {1}', src.name, e))
                        if src.with_suffix(".mkv").exists() and not src.exists():
                            self.events.put(("renamed", item, src.with_suffix(".mkv")))
            finally:
                self.events.put(("checked",))   # przycisk Start zawsze wraca

        threading.Thread(target=work, daemon=True).start()

    def check_install(self):
        """Kontrola instalacji w tle; wynik trafia do okna logu i dziennika."""
        if self.running:
            return
        cancel.clear()                        # po wcześniejszym Stop sprawdzenie nie może się od razu przerwać
        self.running = True
        self.start_btn.configure(state="disabled")
        self.status.configure(text=tr('Sprawdzam instalację...'))

        def work():
            try:
                check_install(self.model.get().strip())
            except Exception as e:
                print(tr('    BŁĄD: {0}: {1}', type(e).__name__, e))
            self.events.put(("checked",))

        threading.Thread(target=work, daemon=True).start()

    def plex_dialog(self):
        """Podgląd i zmiana nazw (oraz folderów) plików z kolejki na format Plex."""
        if self.running:                      # nie zmieniamy nazw plików, na których właśnie pracuje wątek w tle
            from tkinter import messagebox
            messagebox.showinfo("MKV Translator", tr('Zmiana nazw jest dostępna, gdy kolejka nie pracuje.'))
            return
        tk, ttk = self.tk, self.ttk
        items = {str(Path(self.tree.set(i, "dir")) / self.tree.set(i, "file")): i
                 for i in self.tree.get_children() if i != self.current}
        win = tk.Toplevel(self.root)
        win.title(tr('Nazwy w formacie Plex'))
        win.geometry(f"{self.px(1180)}x{self.px(560)}")
        win.transient(self.root)
        top = ttk.Frame(win, padding=8)
        top.pack(fill="x")
        folders = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text=tr('przenieś do folderów  Serial \\ Season NN'), variable=folders,
                        command=lambda: refresh()).pack(side="left")
        info = ttk.Label(top)
        info.pack(side="left", padx=16)
        frame = ttk.Frame(win, padding=(8, 0))
        frame.pack(fill="both", expand=True)
        table = ttk.Treeview(frame, columns=("old", "new", "note"), show="headings")
        for col, text, width in (("old", tr("Obecnie"), 470), ("new", tr("Po zmianie"), 470), ("note", tr("Uwagi"), 200)):
            table.heading(col, text=text)
            table.column(col, width=width)
        scroll = ttk.Scrollbar(frame, command=table.yview)
        table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        table.pack(fill="both", expand=True)
        buttons = ttk.Frame(win, padding=8)
        buttons.pack(fill="x")
        state = {"ready": []}

        def short(path):                      # dwa ostatnie foldery i nazwa — tyle wystarcza do oceny
            return str(Path(*path.parts[-3:])) if folders.get() else path.name

        def refresh():
            plan = plex_renames([Path(p) for p in items], folders.get())
            state["ready"] = [(old, new) for old, new, note in plan if not note]
            table.delete(*table.get_children())
            for old, new, note in plan:
                table.insert("", "end", values=(short(old), short(new), note))
            info.configure(text=tr('Do zmiany: {0}    pominięte: {1}    bez zmian: {2}', len(state['ready']), len(plan) - len(state['ready']), len(items) - len(plan)))
            apply_btn.configure(text=tr('Zmień ({0})', len(state['ready'])),
                                state="normal" if state["ready"] else "disabled")

        def apply():
            changed, journal = 0, plex_log_read(self.plex_log)
            for old, new in state["ready"]:
                try:
                    journal += plex_rename(old, new)
                    plex_log_write(journal, self.plex_log)
                except OSError as e:
                    print(tr('Nie zmieniono {0}: {1}', old.name, e))
                    continue
                self.tree.set(items[str(old)], "file", new.name)
                self.tree.set(items[str(old)], "dir", str(new.parent))
                changed += 1
            print(tr('\nZmieniono na format Plex: {0} plików', changed))
            self.save_queue()
            win.destroy()

        def undo(ask=True):
            from tkinter import messagebox
            count = len(plex_log_read(self.plex_log))
            if ask and not messagebox.askyesno(
                    "MKV Translator", tr('Przywrócić poprzednie nazwy i foldery ({0} plików, razem z napisami)?', count),
                    parent=win):
                return
            restored, failed = plex_undo(self.plex_log)
            by_path = {str(Path(self.tree.set(i, "dir")) / self.tree.set(i, "file")): i
                       for i in self.tree.get_children()}
            for current, original in restored:
                item = by_path.get(str(current))
                if item:
                    self.tree.set(item, "file", original.name)
                    self.tree.set(item, "dir", str(original.parent))
            print(tr('\nPrzywrócono stare nazwy: {0} plików', len(restored)) + (tr(', nie udało się: {0}', failed) if failed else ""))
            self.save_queue()
            win.destroy()

        apply_btn = ttk.Button(buttons, command=apply)
        apply_btn.pack(side="left")
        ttk.Button(buttons, text=tr('Anuluj'), command=win.destroy).pack(side="left", padx=6)
        logged = len(plex_log_read(self.plex_log))
        ttk.Button(buttons, text=tr('Przywróć stare nazwy ({0})', logged), command=undo,
                   state="normal" if logged and not self.running else "disabled").pack(side="right")
        refresh()
        return win, apply, folders, refresh, table, undo

    def load_queue(self):
        if not self.queue_file:
            return
        data, source = read_queue_file(self.queue_file)
        if data is None:
            if any(p.name.startswith(self.queue_file.name + ".uszkodzony") for p in self.queue_file.parent.iterdir()):
                print(tr('UWAGA: plik kolejki jest uszkodzony i nie ma czytelnej kopii — zachowany jako {0}.uszkodzony-…',
                         self.queue_file.name))
            return
        if source != self.queue_file:
            print(tr('UWAGA: plik kolejki był uszkodzony albo go brakowało — wczytano kopię {0}.', source.name))
        other = APP_DIR / "dist" / self.queue_file.name
        try:
            if other.resolve() != self.queue_file.resolve() and time.time() - other.stat().st_mtime < 7 * 86400:
                print(tr('UWAGA: obok jest druga, niedawno zmieniana kolejka ({0}) — pewnie z drugiej kopii programu. '
                         'Uruchamiaj jedną kopię, inaczej zmiany rozjeżdżają się między kolejkami.', other))
        except OSError:
            pass
        options = data.get("options", {})
        if options.get("seen_version") != VERSION:   # nowa wersja programu — pokaż, co się zmieniło
            self.root.after(800, self.changelog_dialog)
        self.avg_seconds = (data.get("stats") or {}).get("avg_seconds")
        self.avg_kind = (data.get("stats") or {}).get("avg_kind") or {}
        for name in self.SAVED_OPTIONS:
            if name in options and name != "voice":
                value = options[name]
                getattr(self, name).set(tr(value) if name in self.CHOICE_OPTIONS else value)
        self.lektor_changed()                 # lista głosów zależy od wybranego lektora
        if options.get("voice"):
            self.voice.set(options["voice"])
        for entry in data.get("items", []):
            path = Path(entry["path"])
            # plik przetwarzany w chwili zamknięcia programu traktujemy jak przerwany
            state = "Przerwano" if entry.get("state") in (self.RUNNING, self.MUXING) else entry.get("state", self.WAITING)
            item = self.new_row(path, state, entry.get("priority", 0))
            self.set_track(item, entry.get("track"))
            if entry.get("reason"):
                self.reasons[item] = entry["reason"]
            if entry.get("root"):
                self.roots[item] = entry["root"]
            if entry.get("mode") == "repair" and state in (self.WAITING, "Przerwano"):
                self.forced.add(item)             # „od nowa” przetrwa zamknięcie programu i przerwanie
                if state == self.WAITING:
                    self.modes[item] = "repair"

    def save_queue(self):
        if not self.queue_file:
            return
        items = [{"path": str(Path(self.tree.set(i, "dir")) / self.tree.set(i, "file")),
                  "state": self.state_of(i), "root": self.roots.get(i), "track": self.tracks.get(i),
                  **({"reason": self.reasons[i]} if self.reasons.get(i) and self.state_of(i) == "Błąd" else {}),
                  **({"mode": "repair"} if self.modes.get(i) == "repair" or i in self.forced else {}),
                  **({"priority": self.prios[i]} if self.prios.get(i) else {})}
                 for i in self.tree.get_children()]
        options = {name: self.safe_parallel() if name == "parallel" else getattr(self, name).get()
                   for name in self.SAVED_OPTIONS}   # puste pole "równolegle" nie może wywrócić zapisu
        for name in self.CHOICE_OPTIONS:
            options[name] = untr(options[name], self.CHOICE_OPTIONS[name])
        options["ui_lang"] = ui["lang"]
        options["seen_version"] = VERSION       # "Co nowego" pokazuje się raz po aktualizacji
        try:
            stats = {"avg_seconds": self.average_seconds(), "avg_kind": self.kind_averages()}
            backup = time.time() - self.queue_backup_at >= QUEUE_BACKUP_EVERY
            write_queue_file(self.queue_file, {"items": items, "options": options, "stats": stats}, backup)
            if backup:
                self.queue_backup_at = time.time()
        except OSError:
            pass                              # brak zapisu kolejki nie może przerywać pracy

    def update_status(self):
        self.save_queue()
        items = self.tree.get_children()
        for n, item in enumerate(items):      # kolor wiersza według stanu, paski co drugi wiersz
            state = self.state_of(item)
            tags = [state] + (["odd"] if n % 2 and state != self.RUNNING else []) \
                + (["high"] if self.prios.get(item, 0) > 0 and state == self.WAITING else [])
            self.tree.item(item, tags=tags)
        states = [self.state_of(i) for i in items]
        counts = {s: states.count(s) for s in set(states)}
        parts = [tr('w kolejce {0}', len(states))]
        for label, state in ((tr('czeka'), self.WAITING), (tr('gotowe'), "Gotowe"), (tr('do sprawdzenia'), "Do sprawdzenia"),
                             (tr('ma już napisy'), "Ma polskie"),
                             (tr("pominięte"), "Pominięto"), (tr("przerwane"), "Przerwano"), (tr("błędy"), "Błąd")):
            if counts.get(state):
                parts.append(f"{label} {counts[state]}")
        self.status.configure(text="  ·  ".join(parts))
        finished = len(states) - counts.get(self.WAITING, 0) - counts.get(self.RUNNING, 0) - counts.get(self.MUXING, 0)
        self.progress.configure(maximum=max(1, len(states)), value=finished)

    @staticmethod
    def fill_menu(menu, entries):
        """Pozycje menu: (etykieta, polecenie) albo None jako separator."""
        for entry in entries:
            if entry is None:
                menu.add_separator()
            else:
                menu.add_command(label=entry[0], command=entry[1])

    def show_server_parallel(self):
        if ollama_is_local():
            value = ollama_server_parallel()
            self.server_par.configure(text=tr('Ollama: {0}', value if value is not None else tr('domyślnie')))

    def apply_parallel(self, then_start):
        """Wyrównuje OLLAMA_NUM_PARALLEL do pola "Równolegle" (restart Ollamy w tle); potem ewentualnie kolejka."""
        want = self.safe_parallel()
        current = ollama_server_parallel()
        if not ollama_is_local() or current == want or (ollama_own_instance() and not own_ollama_started()):
            if not then_start:
                print(tr('\nOllama ma już ustawione: równolegle {0}', want) if ollama_is_local()
                      else tr('\nOllama działa na innym komputerze ({0}) — tam trzeba ją ustawić', OLLAMA_URL))
            return False
        if self.running:
            print(tr('\nOllamy nie restartuję w trakcie pracy — zmiana wejdzie przy następnym Starcie'))
            return False
        print(tr('\nOllama: równolegle {0} → {1} — restartuję Ollamę...', current if current is not None else tr('domyślnie'), want))
        self.running = True
        self.start_btn.configure(state="disabled")
        self.status.configure(text=tr('Restart Ollamy z nowym ustawieniem równoległości...'))

        def work():
            try:
                restart_ollama(want)
                print(tr('    Ollama działa z OLLAMA_NUM_PARALLEL={0}', want))
            except Exception as e:
                print(tr('    nie udało się zrestartować Ollamy: {0}', e))
            self.events.put(("ollama_ready", then_start))

        threading.Thread(target=work, daemon=True).start()
        return True

    def repair_flagged(self):
        """Ponowne tłumaczenie (z automatyczną naprawą) plików oznaczonych "Do sprawdzenia" — zaznaczonych,
        a gdy nic nie zaznaczono — wszystkich takich w kolejce."""
        from tkinter import messagebox
        chosen = [i for i in (self.tree.selection() or self.tree.get_children())
                  if self.state_of(i) == "Do sprawdzenia"]
        if not chosen:
            messagebox.showinfo("MKV Translator", tr('W kolejce nie ma plików „Do sprawdzenia”.'))
            return
        if not messagebox.askyesno("MKV Translator", tr('Przetłumaczyć ponownie {0} plików z automatyczną naprawą?\n\nObecne polskie napisy zostaną zastąpione nowymi (kopia .pl.bak.srt zostaje przy plikach AVI). Rozpoznana wcześniej mowa jest używana ponownie, jeśli program ją zapamiętał.', len(chosen))):
            return
        for item in chosen:
            self.modes[item] = "repair"
            self.set_state(item, self.WAITING)
        self.update_status()
        if not self.running:
            self.start()

    def speech_dialog(self):
        """Seriale (foldery), w których tłumaczono z rozpoznanej mowy — do ponownego przerobienia nową wersją."""
        from tkinter import filedialog, messagebox
        files = speech_translated()
        if not files:
            messagebox.showinfo("MKV Translator", tr('W raporcie jakości i dzienniku nie ma plików tłumaczonych ze słuchu.'))
            return
        tk, ttk = self.tk, self.ttk
        groups = {}                           # folder serii -> [(plik z raportu, gdzie jest teraz, data)]
        for path, date in files.items():
            groups.setdefault(str(Path(path).parent), []).append((path, locate_done(path), date))
        win = tk.Toplevel(self.root)
        win.title(tr('Seriale tłumaczone ze słuchu'))
        win.geometry(f"{self.px(1000)}x{self.px(560)}")
        win.transient(self.root)
        frame = ttk.Frame(win, padding=10)
        frame.pack(fill="both", expand=True)
        total = sum(len(v) for v in groups.values())
        ttk.Label(frame, text=tr('{0} plików w {1} folderach. Zaznacz seriale (Ctrl/Shift), które mają być przetłumaczone od nowa — rozpoznanie mowy i tłumaczenie obecną wersją programu. Obecne polskie napisy zostaną zastąpione.', total, len(groups)),
                  wraplength=960, justify="left").pack(anchor="w", pady=(0, 6))
        table = ttk.Treeview(frame, columns=("dir", "count", "found", "date"), show="headings", selectmode="extended")
        for col, text, width, stretch in (("dir", tr("Folder"), 640, True), ("count", tr("plików"), 70, False),
                                          ("found", tr("na dysku"), 80, False), ("date", tr("ostatnio"), 130, False)):
            table.heading(col, text=text)
            table.column(col, width=width, stretch=stretch)
        scroll = ttk.Scrollbar(frame, command=table.yview)
        table.configure(yscrollcommand=scroll.set)
        rows = {}
        for folder, entries in sorted(groups.items(), key=lambda kv: max(e[2] for e in kv[1]), reverse=True):
            found = sum(1 for e in entries if e[1])
            rows[table.insert("", "end", values=(folder, len(entries), found, max(e[2] for e in entries)))] = entries
        buttons = ttk.Frame(frame)
        buttons.pack(side="bottom", fill="x", pady=(8, 0))
        scroll.pack(side="right", fill="y")
        table.pack(fill="both", expand=True)

        def chosen():
            return [e for item in (table.selection() or ()) for e in rows[item]]

        def add_selected():
            entries = [e for e in chosen() if e[1]]
            if not entries:
                messagebox.showinfo("MKV Translator", tr('Zaznacz seriale, których pliki są na dysku.'), parent=win)
                return
            if not messagebox.askyesno("MKV Translator", tr('Dodać {0} plików do kolejki do tłumaczenia od nowa?\n\nObecne polskie napisy zostaną zastąpione nowymi.', len(entries)), parent=win):
                return
            wanted = {str(e[1].resolve()) for e in entries}
            self.add([str(e[1]) for e in entries])
            for item in self.tree.get_children():
                if item != self.current and \
                        str((Path(self.tree.set(item, "dir")) / self.tree.set(item, "file")).resolve()) in wanted:
                    self.modes[item] = "repair"
                    self.set_state(item, self.WAITING)
            self.update_status()
            win.destroy()

        def save_list():
            path = filedialog.asksaveasfilename(parent=win, title=tr('Zapisz listę do pliku'), defaultextension=".csv",
                                                initialfile="ze_sluchu.csv", filetypes=[(tr("Tabela CSV (Excel)"), "*.csv")])
            if not path:
                return
            import csv
            try:
                with open(path, "w", encoding="utf-8-sig", newline="") as fh:
                    w = csv.writer(fh, delimiter=";")
                    w.writerow([tr("Folder"), tr("Plik"), tr("ostatnio"), tr("teraz")])
                    for folder, entries in sorted(groups.items()):
                        for old, now, date in sorted(entries):
                            w.writerow([folder, Path(old).name, date, str(now) if now else tr("brak na dysku")])
            except OSError as e:
                messagebox.showerror("MKV Translator", tr('Nie zapisano listy: {0}', e), parent=win)

        ttk.Button(buttons, text=tr('Dodaj zaznaczone do kolejki (od nowa)'), command=add_selected).pack(side="left")
        ttk.Button(buttons, text=tr('Zapisz listę do pliku...'), command=save_list).pack(side="left", padx=6)
        ttk.Button(buttons, text=tr('Zamknij'), command=win.destroy).pack(side="right")

    def test_notify(self):
        topic = self.ntfy_topic.get().strip()
        notify("MKV Translator", tr('Próbne powiadomienie — tak będzie wyglądać informacja o końcu kolejki.'),
               topic or None, self.notify_toast.get())
        print(tr('\nWysłano próbne powiadomienie') + (tr(' (ntfy: {0})', topic) if topic else tr(' (tylko Windows)')))

    def average_seconds(self):
        """Średni czas jednego pliku: z tej sesji, a na początku — z poprzednich."""
        if self.durations:
            recent = self.durations[-20:]
            return sum(recent) / len(recent)
        return self.avg_seconds

    def kind_averages(self):
        """X6: średni czas pliku ze słuchu i z napisami (ostatnie 20 każdego rodzaju, inaczej z poprzednich sesji)."""
        out = dict(self.avg_kind)
        for key, flag in (("speech", True), ("subs", False)):
            recent = [d for k, d in self.kinds if k == flag][-20:]
            if recent:
                out[key] = sum(recent) / len(recent)
        return out

    def update_eta(self):
        self.update_stage()
        avg = self.average_seconds()
        waiting = sum(self.state_of(i) == self.WAITING for i in self.tree.get_children())
        if not self.running or not self.current or not avg:
            self.eta.configure(text="")
            return
        elapsed = time.time() - (self.file_started or time.time())
        kinds = self.kind_averages()
        share = sum(k for k, _ in self.kinds) / len(self.kinds) if self.kinds else None
        if share is not None and "speech" in kinds and "subs" in kinds:
            per_file = share * kinds["speech"] + (1 - share) * kinds["subs"]
        else:
            per_file = avg
        left = per_file * waiting + max(0.0, avg - elapsed)
        end = time.strftime("%H:%M", time.localtime(time.time() + left))
        text = tr('do końca ok. {0} (ok. {1})', fmt_duration(left), end)
        if "speech" in kinds and "subs" in kinds:
            text += tr(' · plik ze słuchu ~{0}, z napisami ~{1}', fmt_duration(kinds["speech"]), fmt_duration(kinds["subs"]))
        self.eta.configure(text=text)

    STUCK_AFTER = 45 * 60                     # X6: tyle bez żadnego komunikatu = plik stoi -> powiadomienie

    def update_stage(self):
        """X6: pasek etapu — czas od ostatniego komunikatu; po STUCK_AFTER jednorazowe powiadomienie."""
        if not self.running or not self.current:
            return
        quiet = time.time() - getattr(sys.stdout, "last_text_at", time.time())
        base = self.progress_base or self.tree.set(self.current, 'file') if self.tree.exists(self.current) else ""
        self.file_progress.configure(text=base + (tr(' · ostatni komunikat {0} temu', fmt_duration(quiet))
                                                  if quiet >= 60 else ""))
        if quiet >= self.STUCK_AFTER and self.stuck_alerted != self.current:
            self.stuck_alerted = self.current
            name = self.tree.set(self.current, 'file')
            text = tr('{0}: brak postępu od {1} — sprawdź dziennik', name, fmt_duration(quiet))
            print(tr('\n    UWAGA: {0}', text))
            topic = self.ntfy_topic.get().strip()
            if self.notify_toast.get() or topic:
                threading.Thread(target=notify, args=(tr('MKV Translator: plik stoi'), text, topic or None,
                                                      self.notify_toast.get()), daemon=True).start()

    def queue_finished(self):
        """Powiadomienie po zakończeniu kolejki albo jej zatrzymaniu przez awarię (nie po ręcznym Stop)."""
        if not self.run_started or (cancel.is_set() and not self.stop_reason):
            return
        states = [self.state_of(i) for i in self.tree.get_children()]
        summary = ", ".join(f"{label} {states.count(s)}" for label, s in
                            ((tr('gotowe'), "Gotowe"), (tr('do sprawdzenia'), "Do sprawdzenia"), (tr('ma już napisy'), "Ma polskie"),
                             (tr('błędy'), "Błąd"), (tr('czeka'), self.WAITING)) if states.count(s))
        took = fmt_duration(time.time() - self.run_started)
        if self.stop_reason:
            title, text = tr('MKV Translator: kolejka zatrzymana'), tr('{0}\n{1} (po {2})', self.stop_reason, summary, took)
        else:
            title, text = tr('MKV Translator: kolejka zakończona'), f"{summary} — czas {took}"
        topic = self.ntfy_topic.get().strip()
        if self.notify_toast.get() or topic:
            threading.Thread(target=notify, args=(title, text, topic or None, self.notify_toast.get()),
                             daemon=True).start()

    def open_report(self):
        if QUALITY_REPORT.exists():
            os.startfile(QUALITY_REPORT)
        else:
            from tkinter import messagebox
            messagebox.showinfo("MKV Translator", tr('Raport jakości jeszcze nie istnieje — powstaje przy tłumaczeniu.'))

    def open_log(self):
        log = self.queue_file.with_name("dziennik.txt") if self.queue_file else None
        if log and log.exists():
            os.startfile(log)

    def open_folder(self):
        selected = self.tree.selection()
        if selected:
            folder = Path(self.tree.set(selected[0], "dir"))
            if folder.exists():
                os.startfile(folder)

    def requeue_same_reason(self):
        """X16: wszystkie pliki z błędem o tej samej przyczynie (bez nazw plików i liczb) wracają do kolejki."""
        from tkinter import messagebox
        selected = [i for i in self.tree.selection() if self.reasons.get(i)]
        if not selected:
            messagebox.showinfo("MKV Translator", tr('Zaznacz plik ze stanem „Błąd” — przyczyna jest zapisywana od wersji 1.15.'))
            return
        key = reason_key(self.reasons[selected[0]])
        same = [i for i in self.tree.get_children() if i != self.current and self.state_of(i) == "Błąd"
                and reason_key(self.reasons.get(i, "")) == key]
        if not messagebox.askyesno("MKV Translator", tr('Przyczyna: {0}\n\nPonowić {1} plików z tą przyczyną?', key, len(same))):
            return
        for item in same:
            self.reasons.pop(item, None)
            self.set_state(item, self.WAITING)
        self.update_status()

    def show_reason(self, event=None):
        """X16: przyczyna błędu zaznaczonego pliku w pasku stanu."""
        selected = self.tree.selection()
        if len(selected) == 1 and self.state_of(selected[0]) == "Błąd" and self.reasons.get(selected[0]):
            self.status.configure(text=tr('Przyczyna błędu: {0}', self.reasons[selected[0]][:200]))

    def glossary_dialog(self):
        """X16: słowniczek serialu zaznaczonego pliku — imiona, postacie i ustawienia tylko dla tego serialu."""
        from tkinter import messagebox
        path = self.selected_path()
        if path is None:
            messagebox.showinfo("MKV Translator", tr('Zaznacz w kolejce plik z serialu.'))
            return
        OUT["code"] = TARGET_CHOICES.get(untr(self.target.get(), TARGET_CHOICES), "pl")
        gpath = glossary_file(path)
        data = load_glossary_data(gpath)
        names = {k: dict(v) for k, v in (data.get("imiona") or {}).items()}
        cards = {k: dict(v) for k, v in (data.get("postacie") or {}).items()}
        settings = clean_series_settings(data.get("ustawienia"))
        tk, ttk = self.tk, self.ttk
        win = tk.Toplevel(self.root)
        win.title(tr('Słowniczek serialu: {0}', gpath.stem))
        win.geometry(f"{self.px(980)}x{self.px(600)}")
        win.transient(self.root)
        frame = ttk.Frame(win, padding=10)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=str(gpath), foreground="#6b7280").pack(anchor="w")
        book = ttk.Notebook(frame)
        book.pack(fill="both", expand=True, pady=(6, 0))

        def table_tab(title, columns, rows, fields):
            """Zakładka z tabelą i polami edycji zaznaczonego wiersza; rows: {klucz: słownik}."""
            tab = ttk.Frame(book, padding=6)
            book.add(tab, text=title)
            table = ttk.Treeview(tab, columns=[c for c, _, _ in columns], show="headings", selectmode="browse")
            for col, text, width in columns:
                table.heading(col, text=text)
                table.column(col, width=self.px(width), stretch=col == columns[-1][0])
            scroll = ttk.Scrollbar(tab, command=table.yview)
            table.configure(yscrollcommand=scroll.set)
            edit = ttk.Frame(tab)
            edit.pack(side="bottom", fill="x", pady=(6, 0))
            scroll.pack(side="right", fill="y")
            table.pack(fill="both", expand=True)
            vars_ = {}
            for n, (field, label, kind) in enumerate(fields):
                ttk.Label(edit, text=label).grid(row=0, column=2 * n, sticky="w", padx=(0, 4))
                var = tk.BooleanVar() if kind == "bool" else tk.StringVar()
                vars_[field] = var
                if kind == "bool":
                    ttk.Checkbutton(edit, variable=var).grid(row=0, column=2 * n + 1, padx=(0, 10))
                elif isinstance(kind, tuple):
                    ttk.Combobox(edit, textvariable=var, values=kind, width=4, state="readonly").grid(
                        row=0, column=2 * n + 1, padx=(0, 10))
                else:
                    ttk.Entry(edit, textvariable=var, width=kind).grid(row=0, column=2 * n + 1, padx=(0, 10))

            def refresh():
                table.delete(*table.get_children())
                for key in sorted(rows, key=str.lower):
                    table.insert("", "end", iid=key, values=[key] + [rows[key].get(f, "") if f != "zablokuj" else
                                                                    ("✓" if rows[key].get(f) else "") for f, _, _ in fields])

            def pick(event=None):
                sel = table.selection()
                if sel:
                    for field, _, kind in fields:
                        vars_[field].set(bool(rows[sel[0]].get(field)) if kind == "bool" else rows[sel[0]].get(field, ""))

            def apply():
                sel = table.selection()
                if not sel:
                    return
                entry = rows[sel[0]]
                for field, _, kind in fields:
                    value = vars_[field].get()
                    if kind == "bool":
                        entry[field] = bool(value)
                    elif str(value).strip():
                        entry[field] = str(value).strip()
                    else:
                        entry.pop(field, None)
                refresh()
                table.selection_set(sel[0])

            def delete():
                sel = table.selection()
                if sel and messagebox.askyesno("MKV Translator", tr('Usunąć „{0}” ze słowniczka?', sel[0]), parent=win):
                    rows.pop(sel[0], None)
                    refresh()

            ttk.Button(edit, text=tr('Zmień zaznaczony'), command=apply).grid(row=0, column=2 * len(fields), padx=(6, 4))
            ttk.Button(edit, text=tr('Usuń'), command=delete).grid(row=0, column=2 * len(fields) + 1)
            table.bind("<<TreeviewSelect>>", pick)
            refresh()

        table_tab(tr('Imiona'), [("key", tr("rdzeń z oryginału"), 220), ("pisownia", tr("pisownia"), 200),
                                 ("plec", tr("płeć"), 60), ("zablokuj", tr("zablokuj"), 80)], names,
                  [("pisownia", tr("pisownia"), 24), ("plec", tr("płeć"), ("", "K", "M")), ("zablokuj", tr("zablokuj"), "bool")])
        table_tab(tr('Postacie'), [("key", tr("postać"), 200), ("plec", tr("płeć"), 60), ("opis", tr("opis"), 260),
                                   ("zwroty", tr("zwroty (ty / Pan)"), 260), ("zablokuj", tr("zablokuj"), 80)], cards,
                  [("plec", tr("płeć"), ("", "K", "M")), ("opis", tr("opis"), 26), ("zwroty", tr("zwroty"), 26),
                   ("zablokuj", tr("zablokuj"), "bool")])
        tab = ttk.Frame(book, padding=10)
        book.add(tab, text=tr('Ustawienia serialu'))
        ttk.Label(tab, text=tr('Puste pole = ustawienie z okna programu. Ustawienia działają dla wszystkich plików tego serialu, także w trybie pracy ciągłej.'),
                  wraplength=900, justify="left").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        svars = {}
        for n, (key, label) in enumerate((("asr", tr("rozpoznawanie mowy")), ("source", tr("język oryginału")),
                                          ("lektor", tr("lektor")), ("voice", tr("głos lektora")),
                                          ("tts_model", tr("model ElevenLabs")), ("diarize", tr("mówcy (pyannote)")),
                                          ("separate", tr("oddzielanie głosu (Demucs)"))), 1):
            ttk.Label(tab, text=label).grid(row=n, column=0, sticky="w", pady=2)
            allowed = SERIES_KEYS[key]
            current = settings.get(key)
            if allowed is None:
                var = tk.StringVar(value=current or "")
                ttk.Entry(tab, textvariable=var, width=50).grid(row=n, column=1, sticky="w")
            else:
                choices = [tr("(z okna)")] + [tr("bez lektora") if v == "" else str(v) for v in allowed]
                var = tk.StringVar(value=tr("(z okna)") if current is None else
                                   (tr("bez lektora") if current == "" else str(current)))
                ttk.Combobox(tab, textvariable=var, values=choices, width=24, state="readonly").grid(row=n, column=1, sticky="w")
            svars[key] = var

        def save():
            new = {}
            for key, var in svars.items():
                value, allowed = var.get(), SERIES_KEYS[key]
                if value in ("", tr("(z okna)")):
                    continue
                if value == tr("bez lektora"):
                    new[key] = ""
                elif allowed and isinstance(allowed[0], bool):
                    new[key] = value == "True"
                else:
                    new[key] = value
            save_glossary(gpath, names, postacie=cards, ustawienia=clean_series_settings(new) or {})
            print(tr('Zapisano słowniczek serialu: {0}', gpath))
            win.destroy()

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(8, 0))
        ttk.Button(buttons, text=tr('Zapisz'), command=save).pack(side="right")
        ttk.Button(buttons, text=tr('Anuluj'), command=win.destroy).pack(side="right", padx=6)

    def coverage_dialog(self):
        """X16: ile plików każdego serialu ma już polskie napisy — z folderów dodanych do kolejki albo wybranego."""
        from tkinter import filedialog, messagebox
        roots = sorted({r for r in self.roots.values() if r and Path(r).is_dir()})
        if not roots:
            folder = filedialog.askdirectory(title=tr('Wybierz folder biblioteki'), initialdir=self.start_dir())
            if not folder:
                return
            roots = [folder]
        OUT["code"] = TARGET_CHOICES.get(untr(self.target.get(), TARGET_CHOICES), "pl")
        tk, ttk = self.tk, self.ttk
        win = tk.Toplevel(self.root)
        win.title(tr('Pokrycie biblioteki'))
        win.geometry(f"{self.px(1000)}x{self.px(560)}")
        win.transient(self.root)
        frame = ttk.Frame(win, padding=10)
        frame.pack(fill="both", expand=True)
        info = ttk.Label(frame, text=tr('Liczę pliki w {0} folderach...', len(roots)))
        info.pack(anchor="w", pady=(0, 6))
        table = ttk.Treeview(frame, columns=("series", "files", "done", "pct", "check"), show="headings", selectmode="extended")
        for col, text, width, stretch in (("series", tr("Serial"), 560, True), ("files", tr("plików"), 70, False),
                                          ("done", tr("z napisami"), 90, False), ("pct", "%", 60, False),
                                          ("check", tr("do sprawdzenia"), 110, False)):
            table.heading(col, text=text)
            table.column(col, width=self.px(width), stretch=stretch)
        scroll = ttk.Scrollbar(frame, command=table.yview)
        table.configure(yscrollcommand=scroll.set)
        buttons = ttk.Frame(frame)
        buttons.pack(side="bottom", fill="x", pady=(8, 0))
        scroll.pack(side="right", fill="y")
        table.pack(fill="both", expand=True)
        rows = {}

        def show(groups):
            if not win.winfo_exists():
                return
            files = sum(g["files"] for g in groups.values())
            done = sum(g["done"] for g in groups.values())
            info.configure(text=tr('{0} seriali, {1} plików, z polskimi napisami {2} ({3}%). Zaznacz seriale i dodaj brakujące pliki do kolejki.',
                                   len(groups), files, done, round(100 * done / max(1, files))))
            for series, g in sorted(groups.items(), key=lambda kv: (kv[1]["done"] / max(1, kv[1]["files"]), str(kv[0]))):
                item = table.insert("", "end", values=(str(series), g["files"], g["done"],
                                                        round(100 * g["done"] / max(1, g["files"])), g["check"] or ""))
                rows[item] = g

        def work():
            groups = library_coverage(roots)
            self.root.after(0, lambda: show(groups))

        def add_missing():
            missing = [str(f) for item in table.selection() for f in rows[item]["missing"]]
            if not missing:
                messagebox.showinfo("MKV Translator", tr('Zaznaczone seriale nie mają plików bez napisów.'), parent=win)
                return
            self.add(missing)
            win.destroy()

        threading.Thread(target=work, daemon=True).start()
        ttk.Button(buttons, text=tr('Dodaj brakujące do kolejki'), command=add_missing).pack(side="left")
        ttk.Button(buttons, text=tr('Zamknij'), command=win.destroy).pack(side="right")

    def selected_path(self):
        selected = self.tree.selection()
        return Path(self.tree.set(selected[0], "dir")) / self.tree.set(selected[0], "file") if selected else None

    def open_notes(self):
        """X7: plik uwag pliku — kwestie słabe wg MetricX, z usterkami albo z niepewnym rozpoznaniem mowy."""
        from tkinter import messagebox
        path = self.selected_path()
        if path is None:
            return
        notes = notes_file(path)
        if notes.exists():
            os.startfile(notes)
        else:
            messagebox.showinfo("MKV Translator", tr('Brak uwag dla tego pliku (powstają przy tłumaczeniu od wersji 1.15).'))

    def open_subtitle_edit(self):
        """X7: napisy pliku w Subtitle Edit — .pl.srt obok filmu albo sam film (SE czyta napisy z MKV)."""
        from tkinter import messagebox
        path = self.selected_path()
        if path is None:
            return
        exe = subtitle_edit_exe()
        if not exe:
            messagebox.showinfo("MKV Translator", tr('Nie znaleziono Subtitle Edit. Zainstaluj go ze strony https://www.nikse.dk/subtitleedit (albo ustaw MKV_SUBTITLE_EDIT na ścieżkę do SubtitleEdit.exe).'))
            return
        srt = path.with_suffix(f".{OUT['code']}.srt")
        target = srt if srt.exists() else path
        subprocess.Popen([exe, str(target)])

    def context_menu(self, event):
        row = self.tree.identify_row(event.y)
        if row:
            if row not in self.tree.selection():
                self.tree.selection_set(row)
            self.row_menu.tk_popup(event.x_root, event.y_root)

    # ---- przetwarzanie

    def toggle_startup(self):
        try:
            set_startup(self.win_start.get())
            print(tr('Uruchamianie z Windows: {0}', tr('włączone') if self.win_start.get() else tr('wyłączone')))
        except (ImportError, OSError) as e:
            self.win_start.set(startup_enabled())
            print(tr('Nie udało się zmienić uruchamiania z Windows: {0}', e))

    def start(self, auto=False):
        """auto=True: start bez człowieka przy komputerze (autostart) — przerwane pliki wznawiają się bez pytania."""
        if self.running:
            return
        # Start ponawia przerwane, a gdy nic nie czeka — także błędne i pominięte.
        # Gotowych nie rusza: do ponownego tłumaczenia służy "Ponów zaznaczone".
        items = self.tree.get_children()
        interrupted = [i for i in items if self.state_of(i) == "Przerwano"]
        if interrupted:
            answer = True if auto else self.ask_resume(len(interrupted))
            if auto:
                print(tr('Autostart: wznawiam przerwane pliki ({0}) od miejsca przerwania.', len(interrupted)))
            if answer is None:
                return
            for item in interrupted:
                self.modes[item] = "resume" if answer else "restart"
                self.set_state(item, self.WAITING)
        if not any(self.state_of(i) == self.WAITING for i in items):
            for item in items:
                if self.state_of(item) in ("Błąd", "Pominięto"):
                    self.set_state(item, self.WAITING)
        if not any(self.state_of(i) == self.WAITING for i in items):
            self.status.configure(text=tr('Nic nie czeka w kolejce — dodaj pliki albo użyj „Ponów zaznaczone”.'))
            return
        cancel.clear()
        self.run_started, self.stop_reason = time.time(), None
        threading.Thread(target=prune_backups, daemon=True).start()   # stare kopie .orig.mkv
        print(time.strftime("\n===== Start %Y-%m-%d %H:%M =====") + f"  (MKV Translator {VERSION})")
        if self.apply_parallel(then_start=True):   # najpierw restart Ollamy z nową równoległością
            self.stop_btn.configure(state="normal")
            return
        self.running = True
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.next()

    def safe_parallel(self):
        try:
            return min(8, max(1, int(self.parallel.get())))
        except (tk_error(), ValueError):
            return 2

    def ask_resume(self, count):
        """True = kontynuuj przerwane pliki, False = zacznij je od nowa, None = anuluj."""
        from tkinter import messagebox
        return messagebox.askyesnocancel(
            "MKV Translator", tr('Przerwane pliki: {0}.\n\nTak — kontynuuj od miejsca przerwania\nNie — zacznij te pliki od nowa\nAnuluj — nie uruchamiaj kolejki', count))

    def stop(self):
        cancel.set()
        self.stop_btn.configure(state="disabled")
        print(tr('\nZatrzymuję po bieżącym fragmencie...'))

    def next(self):
        """Uruchamia następny oczekujący plik: najwyższy priorytet, a w nim pierwszy w tabeli
        — kolejkę można zmieniać w trakcie pracy."""
        waiting = [i for i in self.tree.get_children() if self.state_of(i) == self.WAITING]
        item = max(waiting, key=lambda i: self.prios.get(i, 0)) if waiting else None
        if item is None or cancel.is_set():
            if self.mux_pending:              # X5: plik składa się jeszcze w tle — koniec kolejki po nim
                self.current = None
                self.file_progress.configure(text=tr('składanie MKV w tle — czekam na koniec'))
                return
            self.running, self.current = False, None
            self.start_btn.configure(state="normal")
            self.stop_btn.configure(state="disabled")
            print(tr('\nZatrzymano.') if cancel.is_set() else tr('\nKolejka zakończona.'))
            self.file_progress.configure(text="")
            stop_helper()                     # karta graficzna wolna (np. dla gry), gdy kolejka nie pracuje
            keep_awake(False)
            self.queue_finished()
            self.update_status()
            self.update_eta()
            return
        keep_awake(True)
        self.current = item
        self.file_started = time.time()
        self.progress_base = tr('{0} — start', self.tree.set(item, 'file'))
        self.file_progress.configure(text=self.progress_base)
        self.set_state(item, self.RUNNING)
        self.tree.see(item)
        self.update_status()
        mkv = Path(self.tree.set(item, "dir")) / self.tree.set(item, "file")
        lektor = {"Piper": "piper", "XTTS-v2": "xtts", "VoxCPM2": "voxcpm", GOOGLE_NAME: "google", **WORKER_TTS}.get(self.lektor.get())
        tts_model = ELEVEN_MODELS.get(self.lektor.get())
        if tts_model:
            lektor = "elevenlabs"             # głos: gotowy z listy albo wpisany identyfikator/nazwa z konta
        try:
            backup_days = max(1, int(self.backup_days.get())) if self.backup.get() else 0
        except (tk_error(), ValueError):
            backup_days = 7 if self.backup.get() else 0
        args = argparse.Namespace(mux=self.mux.get(), force=self.force.get(), track=self.tracks.get(item),
                                  backup_days=backup_days,
                                  replace=not self.keep.get(),
                                  whisper=self.whisper.get(), asr=self.asr.get().lower().replace(" ", ""),
                                  separate=self.separate.get(), diarize=self.diarize.get(),
                                  lektor=lektor, tts_model=tts_model,
                                  voice=self.voice.get().strip() or None, replace_audio=self.replace_audio.get(),
                                  source=SOURCE_CHOICES.get(untr(self.source.get(), SOURCE_CHOICES), "auto"),
                                  target=TARGET_CHOICES.get(untr(self.target.get(), TARGET_CHOICES), "pl"),
                                  whisper_model=self.whisper_model.get())
        repair = untr(self.repair_model.get(), (self.AUTO,))
        set_repair_model(None if repair == self.AUTO else repair)
        mode = self.modes.pop(item, None)
        args.resume, args.restart = mode == "resume", mode == "restart"
        if mode == "repair":                  # "Popraw oznaczone": tłumaczenie od nowa mimo polskich napisów
            self.forced.add(item)
        if item in self.forced:               # także po wznowieniu przerwanego — inaczej "Ma polskie"
            args.force = True
        self.move_flag = self.move_done.get()
        threading.Thread(target=self.work, args=(item, mkv, args, self.model.get().strip(), self.safe_parallel()), daemon=True).start()

    def upcoming_speech(self, item, args):
        """X5: bieżący plik i następne oczekujące, które pójdą do rozpoznawania mowy (najwyżej PHASE_FILES)."""
        order = [item] + [i for i in self.tree.get_children() if i != item and self.state_of(i) == self.WAITING
                          and not self.modes.get(i)]
        found = []
        for i in order[:PHASE_FILES * 3]:     # sprawdzamy tylko najbliższe pliki — test jest tani, ale nie darmowy
            path = Path(self.tree.set(i, "dir")) / self.tree.set(i, "file")
            if needs_speech(path, args):
                found.append(path)
            elif i == item:
                return []                     # bieżący plik ma napisy — zwykły przebieg
            if len(found) >= PHASE_FILES:
                break
        return found if len(found) > 1 else []

    def work(self, item, mkv, args, model, parallel):
        jobs, background = [], False
        try:
            if self.engine is None or self.engine.model != model:
                self.engine = OllamaEngine(model)
            self.engine.parallel = parallel
            phase = self.phase.get()
            if phase and not args.force and not args.restart:
                batch = self.upcoming_speech(item, args)
                if batch:
                    prerecognize(batch, args, self.engine)
            translate_mkv.MUX_LATER = jobs.append if phase else None
            translate_mkv.SPEECH_USED["file"] = False
            try:
                state = process(mkv, args, self.engine)
            finally:
                translate_mkv.MUX_LATER = None
            self.hang_streak = 0              # X3: plik przeszedł — kolejne zawieszenie znów dotyczy jednego pliku
            self.last_kind = translate_mkv.SPEECH_USED["file"]
            if jobs:                          # X5: składanie w tle, a okno już bierze następny plik
                background = True
                self.mux_pending += 1
                self.events.put(("muxing", item, state))
                self.mux_pool.submit(self.run_mux, item, mkv, jobs[0], state)
            elif state in self.FINISHED:
                self.finish_move(item, mkv)
        except Cancelled:
            state = "Przerwano"
        except TransientError as e:
            # chwilowa awaria karty/Ollamy: nowy proces audio, przerwa i ponowienie pliku zamiast stopu na całą noc
            tries = self.transient_retries[item] = self.transient_retries.get(item, 0) + 1
            if tries > TRANSIENT_RETRIES and isinstance(e, HangError) and not self.hang_streak:
                # X3: zawiesza się ten jeden plik (np. uszkodzony dźwięk) — „Błąd” i następny plik, bez stopu kolejki
                print(tr('    BŁĄD: {0}\n    Plik zawiesza się {1} razy z rzędu — pomijam go, kolejka idzie dalej.', e, tries))
                stop_helper()
                self.hang_streak = 1
                self.reasons[item] = str(e)              # X16: przyczyna do „Ponów wszystkie z tą przyczyną”
                state = "Błąd"
            elif tries > TRANSIENT_RETRIES:
                print(tr('    BŁĄD: {0}\n    Ten sam błąd {1} razy z rzędu — zatrzymuję kolejkę (po naprawie wystarczy Start).',
                         e, tries))
                self.stop_reason = str(e)
                cancel.set()
                state = "Przerwano"
            else:
                print(tr('    chwilowy błąd ({0}) — restart procesu audio, ponowienie pliku za {1} s (próba {2} z {3})',
                         e, TRANSIENT_PAUSE, tries, TRANSIENT_RETRIES))
                stop_helper()
                state = self.WAITING
                self.modes[item] = "resume"
                for _ in range(TRANSIENT_PAUSE):  # przerwa z możliwością Stop
                    if cancel.wait(1):
                        state = "Przerwano"
                        break
        except ToolDown as e:
            # awaria Ollamy/środowiska audio dotyczy wszystkich plików — kolejka staje, zamiast oznaczać je jako błędne
            print(tr('    BŁĄD: {0}\n    Zatrzymuję kolejkę — po naprawie wystarczy Start (plik zostanie wznowiony).', e))
            self.stop_reason = str(e)
            cancel.set()
            state = "Przerwano"
        except (OSError, NetworkError) as e:
            # zanik łącza z serwerem w trakcie pliku: czekamy na udział i wznawiamy plik (najwyżej 3 razy)
            tries = self.net_retries[item] = self.net_retries.get(item, 0) + 1
            if not network_path(mkv) or tries > 3:
                print(tr('    BŁĄD: {0}: {1}', type(e).__name__, e))
                self.reasons[item] = str(e)              # X16: przyczyna do „Ponów wszystkie z tą przyczyną”
                state = "Błąd"
            else:
                print(tr('    błąd zapisu/odczytu w sieci ({0}) — wznowię plik po powrocie połączenia', e))
                try:
                    wait_for_share(mkv)
                    time.sleep(30)                # łącze po zaniku bywa jeszcze chwilę niestabilne
                    self.modes[item] = "resume"
                    state = self.WAITING
                except Cancelled:
                    state = "Przerwano"
                except ToolDown as down:
                    print(tr('    BŁĄD: {0}\n    Zatrzymuję kolejkę — po naprawie wystarczy Start (plik zostanie wznowiony).', down))
                    self.stop_reason = str(down)
                    cancel.set()
                    state = "Przerwano"
        except FatalError as e:
            print(tr('    BŁĄD: {0}', e))
            self.reasons[item] = str(e)              # X16: przyczyna do „Ponów wszystkie z tą przyczyną”
            state = "Błąd"
        except Exception as e:  # nieprzewidziany błąd nie może zatrzymać kolejki
            import traceback
            print(tr('    BŁĄD: {0}: {1}', type(e).__name__, e))
            print(traceback.format_exc())     # pełny ślad w dzienniku — inaczej nie da się znaleźć przyczyny
            self.reasons[item] = str(e)              # X16: przyczyna do „Ponów wszystkie z tą przyczyną”
            state = "Błąd"
        if not background:
            self.events.put(("done", item, state))

    def run_mux(self, item, mkv, job, state):
        """X5: składanie MKV jednego pliku w tle (po jednym naraz); po nim przeniesienie do „skonczone”."""
        try:
            job()
            if state in self.FINISHED:
                self.finish_move(item, mkv)
        except Exception as e:                # w tym FatalError z ffmpeg/mkvmerge — oryginał zostaje bez zmian
            print(tr('    BŁĄD składania w tle ({0}): {1}', mkv.name, e))
            self.reasons[item] = str(e)              # X16: przyczyna do „Ponów wszystkie z tą przyczyną”
            state = "Błąd"
        self.events.put(("muxed", item, state))

    def poll(self):
        import queue
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "log":
                    self.write_log(event[1])
                elif event[0] == "renamed":
                    if self.tree.exists(event[1]):
                        self.tree.set(event[1], "file", event[2].name)
                        self.tree.set(event[1], "dir", str(event[2].parent))
                    self.save_queue()
                elif event[0] == "marked":
                    if self.tree.exists(event[1]):
                        self.set_state(event[1], event[2])
                    self.update_status()
                elif event[0] == "ollama_ready":
                    self.engine = None            # nowy serwer — połączenie zestawiane od nowa
                    self.show_server_parallel()
                    if event[1] and not cancel.is_set():
                        self.next()               # kolejka startuje po restarcie Ollamy
                    else:
                        self.running = False
                        self.start_btn.configure(state="normal")
                        self.stop_btn.configure(state="disabled")
                        self.update_status()
                elif event[0] == "pull":
                    self.pull_progress(*event[1:])
                elif event[0] == "muxing":
                    if self.tree.exists(event[1]):
                        self.set_state(event[1], self.MUXING)
                    took = time.time() - (self.file_started or time.time())
                    if took > 20:
                        self.durations.append(took)
                        self.kinds.append((self.last_kind, took))
                    self.save_queue()
                    self.next()
                elif event[0] == "muxed":
                    self.mux_pending -= 1
                    if self.tree.exists(event[1]):
                        self.set_state(event[1], event[2])
                    self.forced.discard(event[1])
                    self.save_queue()
                    if self.running and self.current is None:
                        self.next()           # kolejka czekała już tylko na składanie w tle
                    else:
                        self.update_status()
                elif event[0] == "checked":
                    self.running = False
                    self.start_btn.configure(state="normal")
                    self.update_status()
                else:
                    if self.tree.exists(event[1]):
                        self.set_state(event[1], event[2])
                    if event[2] not in ("Przerwano", self.WAITING):
                        self.forced.discard(event[1])
                    took =time.time() - (self.file_started or time.time())
                    if event[2] in self.FINISHED and took > 20:   # szybkie pominięcia zaniżałyby średnią
                        self.durations.append(took)
                        self.kinds.append((self.last_kind, took))
                    self.save_queue()
                    self.next()
        except queue.Empty:
            pass
        finally:
            # okno przebudowane w innym języku — ta kopia przestaje odświeżać
            if self.alive:
                self.ticks = getattr(self, "ticks", 0) + 1
                if self.ticks % 50 == 0:      # co 5 s odświeżenie szacowanego końca
                    self.update_eta()
                self.root.after(100, self.poll)   # także po nieprzewidzianym błędzie — inaczej okno przestaje reagować

    def write_log(self, text):
        found = self.PROGRESS_RE.findall(text)
        if found and self.current and self.tree.exists(self.current):
            what, done, total = found[-1]
            self.progress_base = f"{self.tree.set(self.current, 'file')} — {what} {done}/{total}"
            self.file_progress.configure(text=self.progress_base)
        self.log.configure(state="normal")
        first, *rest = text.split("\r")
        self.log.insert("end", first)
        for part in rest:                     # "\r" = nadpisz bieżącą linię (licznik postępu)
            self.log.delete("end-1c linestart", "end-1c")
            self.log.insert("end", part)
        self.log.see("end")
        self.log.configure(state="disabled")

    def close(self):
        if self.mux_pending and not self.running:
            from tkinter import messagebox
            if not messagebox.askyesno("MKV Translator", tr('Plik MKV składa się jeszcze w tle. Zamknąć mimo to? (oryginał zostanie bez zmian, a plik złoży się przy następnym starcie)')):
                return
        if self.running:
            from tkinter import messagebox
            if not messagebox.askyesno("MKV Translator", tr('Tłumaczenie trwa. Przerwać i zamknąć?')):
                return
        self.save_queue()
        stop_helper()                         # proces audio z modelami w pamięci karty
        keep_awake(False)
        self.root.destroy()


def run_gui(paths):
    import tkinter as tk
    queue_file = APP_DIR / "kolejka.json"
    try:                                      # język okna zapisany z kolejką — potrzebny przed budową okna
        set_ui_lang(json.loads(queue_file.read_text(encoding="utf-8")).get("options", {}).get("ui_lang", "pl"))
    except (OSError, ValueError):
        pass
    if os.name == "nt":                       # ostre litery przy skalowaniu ekranu 125–200% (bez rozmycia przez Windows)
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    root = tk.Tk()
    QueueApp(root, paths, queue_file)
    root.mainloop()
    return 0
