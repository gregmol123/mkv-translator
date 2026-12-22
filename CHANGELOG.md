# Historia zmian

Format według [Keep a Changelog](https://keepachangelog.com/pl/1.1.0/). Wersje programu odpowiadają wydaniom na GitHubie.

## [Niewydane]

## [1.18] — 2026-12-22

### Poprawione

- Rosyjskie słowa w polskich napisach („Wпрочем”, „квартиры”): program wykrywa każde słowo z cyrylicą, także całe (wcześniej tylko sklejone z dwóch alfabetów), i na końcu poprawia takie kwestie osobno: najpierw wstawia lukę w miejsce obcego słowa, a gdy model uparcie je powtarza, prosi o kilka wersji innymi słowami i bierze pierwszą bez cyrylicy. Nazwiska i skróty, z którymi model sobie nie poradzi, zapisuje polskimi literami.

## [1.17] — 2026-12-16

### Poprawione

- Lektorzy Chatterbox V3, Higgs TTS 3 i ZONOS3-Mini zapisują nagrane kwestie co 150 — przerwanie nie kasuje już całej pracy, a wznowienie rusza od miejsca zatrzymania.
- ZONOS3-Mini: tempo dopasowane do czasu kwestii i limit długości klipu (wcześniej mówił za wolno, ok. 10% klipów się „rozjeżdżało”); krótkie wtrącenia („Tak.”, „Hura!”) nie wychodzą już puste.
- Pusty klip lektora nie zatrzymuje kontroli klipów Whisperem — idzie do ponownego nagrania.
- Limit długości odpowiedzi modelu tłumaczącego: zapętlony model kończy się szybkim ponowieniem zamiast 15 minut czekania.

## [1.16] — 2026-12-15

### Dodane

- Trzech nowych lokalnych lektorów: Chatterbox V3, Higgs TTS 3 (najbardziej ekspresyjny, tylko użytek niekomercyjny) i ZONOS3-Mini (najszybszy). Działają w osobnym środowisku `tts_env` (`install_tts.bat`), kopiują głos z próbki WAV albo z polskiej próbki „Lektor”/„Lektorka” nagranej raz przez VoxCPM2; kwestie nagrywane są hurtem, a każdy klip sprawdza Whisper.
- Lektor Google Chirp 3 HD (chmura, milion znaków miesięcznie za darmo; klucz `GOOGLE_TTS_API_KEY`) z licznikiem zużycia — po przekroczeniu darmowego limitu program się zatrzymuje, chyba że ustawisz `MKV_GOOGLE_PAID=1`.
- Pamięć tłumaczeń serialu: dobrze ocenione pary kwestii (MetricX ≤ 2) trafiają do słowniczka serialu i jako przykłady do poleceń w kolejnych odcinkach (wyłączenie: `MKV_TM=0`).
- Rozpoznawanie mowy „GigaAM+v4+Whisper”: głosowanie słowo po słowie między trzema modelami, z podpowiedzią imion ze słowniczka.
- MetricX-24 XXL jako opcja (`MKV_QE_MODEL=xxl`, ok. 25 GB pamięci karty); domyślnie zostaje XL.
- Modele tłumaczące bez polecenia systemowego (Hunyuan HY-MT) dostają polecenie z ich karty modelu.

### Poprawione

- Tłumaczenie samego pliku `.srt` nie zostawia już pliku punktu kontrolnego `.part.json`.
- Więcej rodzajów zerwanych połączeń z Ollamą traktowanych jako błąd chwilowy (ponowienie zamiast błędu pliku).

## [1.15] — 2026-12-15

### Dodane

- Lepsze tłumaczenie: dla słabych kwestii model proponuje kilka wersji, a MetricX wybiera najlepszą, którą dodatkowo zatwierdza druga metryka (CometKiwi). Program sprawdza rodzaj w 1. osobie (zrobiłem/zrobiłam) według płci mówcy. Karty postaci (płeć, „ty”/„Pan”) i streszczenia poprzednich odcinków trafiają do polecenia dla modelu.
- Skracanie każdej kwestii szybszej niż 20 znaków na sekundę (z zachowaniem kursywy i myślników dialogowych); plik z ok. 10% wciąż za szybkich kwestii dostaje „Do sprawdzenia”.
- Lektor: lokalny VoxCPM2 z kontrolą nagranych klipów przez rozpoznawanie mowy; tekst lektora skracany przez model; przy dźwięku 5.1 lektor idzie w kanale centralnym (E-AC-3), a ścieżka ma czytelną etykietę. ElevenLabs: model v4, kilka zapytań naraz i szacunek kosztu przed startem.
- Tryb fazowy: rozpoznawanie mowy dla kilku plików, potem tłumaczenie; składanie MKV w tle. Modele audio i MetricX zostają w pamięci między plikami (wczytanie rozpoznawania mowy 41 s → 11 s).
- Tryb obserwowania folderu: zwłoka przed nowym plikiem, plik `.nie_tlumacz` wykluczający folder, odświeżenie biblioteki Plex, ścieżka „Polski (AI)”.
- Ustawienia per serial i edytor słowniczka w programie, okno „Pokrycie biblioteki”, polecenie „Ponów wszystkie z tą przyczyną błędu”; przyczyna błędu widoczna po zaznaczeniu pliku.
- Plik uwag i „Otwórz w Subtitle Edit” dla plików „Do sprawdzenia”.
- Znacznik czasu na każdym wierszu dziennika, czas trwania etapów, pasek etapu z czasem od ostatniego komunikatu, osobne ETA dla plików ze słuchu, powiadomienie o pliku stojącym ponad 45 minut.
- Opcja „uruchamiaj z Windows”, autostart bez okna „Przerwano”, blokada uśpienia komputera w trakcie kolejki.
- Zapis konfiguracji każdego przebiegu (wersja, modele, opcje, wynik) w `przebiegi.jsonl`.

### Poprawione

- Chwilowe awarie karty graficznej (reset sterownika, brak pamięci), za długa odpowiedź Ollamy i zerwane połączenie przy pobieraniu modelu: program restartuje proces audio i ponawia plik zamiast zatrzymywać kolejkę. Zawieszony etap jest wykrywany i ponawiany.
- Brak pakietu w środowisku audio zatrzymuje kolejkę od razu, zamiast oznaczać „Błędem” plik po pliku. Plik przeniesiony albo usunięty, a wciąż w kolejce, dostaje czytelny komunikat.
- Naprawa kwestii działa równolegle i jest przyjmowana tylko wtedy, gdy ocena jakości się poprawi; raport pokazuje „QE: brak”, gdy ocena nie zadziałała.
- Bezpieczniejszy `kolejka.json`: kopia uszkodzonego pliku, brak nadpisania pustą kolejką, kopie `.bak`.
- Punkt kontrolny jest kasowany dopiero po zapisie napisów; „Ponów” korzysta z zapamiętanego rozpoznania mowy.
- Lektor wchodzi 0,5–0,7 s po kwestii, przyspiesza najwyżej ok. 1,15× i ma głośność według EBU R128.
- Stałe okno kontekstu Ollamy, obsługa osobnej instancji (port) i ostrzeżenie, gdy model nie mieści się w karcie.

## [1.14] — 2026-12-14

### Dodane

- Przycisk „Odsłuchaj” w ustawieniach lektora: krótka próbka wybranego silnika i głosu (Piper, XTTS-v2, ElevenLabs) bez tłumaczenia całego filmu. Przy ElevenLabs próbka zużywa kilkadziesiąt znaków z abonamentu.

## [1.13] — 2026-12-04

### Dodane

- Lektor z ElevenLabs (modele Multilingual v2, v3, Flash v2.5 i Turbo v2.5) do wyboru w polu „Silnik”; głos z listy gotowych albo identyfikator/nazwa z konta. Klucz API w zmiennej środowiskowej `ELEVENLABS_API_KEY`. Dziennik pokazuje, ile znaków zużyje plik; przerwany lektor wznawia się bez ponownego płacenia za gotowe kwestie.

### Poprawione

- Dźwięk 5.1 z pustym kanałem centralnym (dialogi w lewym i prawym kanale, np. stare seriale z TV) jest rozpoznawany z całego miksu — wcześniej program nie znajdował w nim mowy.
- Nieudane składanie pliku MKV na serwerze (np. błąd sieci 59 przy krótkim zaniku łącza) wznawia plik po powrocie połączenia, zamiast oznaczać go jako „Błąd”.

## [1.12] — 2026-11-30

### Poprawione

- Kontrola zapętleń rozpoznaje powtórzenia słów z łącznikiem w oryginale („Ну-ка, ну-ка…”, „Нет-нет”) — wierne tłumaczenie takiego powtórzenia nie oznacza już pliku „Do sprawdzenia”. Dotyczy to także dźwięków sklejonych łącznikiem („Бу-бу-бу”).
- Chwilowy zanik łącza z serwerem nie oznacza już całej kolejki jako „Błąd”: program czeka na powrót udziału (do 15 minut, potem kolejka staje), a plik przerwany w trakcie wznawia.
- Plik dodany do tłumaczenia od nowa nie traci tego ustawienia po przerwaniu i wznowieniu kolejki — wcześniej był wtedy pomijany jako „Ma polskie”.
- Słowo sklejone z liter łacińskich i cyrylicy („sukinсына”, „MЧS”) jest traktowane jak kwestia w języku oryginału i tłumaczone jeszcze raz.

## [1.11] — 2026-11-29

### Poprawione

- „Ponów” przy pliku, który ma już napisy (gotowy, „ma już napisy”, do sprawdzenia), tłumaczy go od nowa — wcześniej plik był znowu pomijany.

## [1.10] — 2026-11-29

### Poprawione

- Plik na niepodłączonym dysku sieciowym (np. `W:` po restarcie komputera) jest otwierany przez adres udziału (`\\serwer\udział`) zamiast kończyć się błędem „No such file”. Udział program bierze z zapamiętanych połączeń Windows albo ze zmiennej `MKV_DRIVE_MAP` (np. `W:=\\serwer\udział`).

## [1.9] — 2026-11-29

### Poprawione

- Kontrola złożonego MKV porównuje długość obrazu i dźwięku, bez napisów. Stara polska ścieżka kończąca się kilka sekund po filmie wydłużała oryginał i nowy plik był odrzucany jako „za krótki” (błąd „długość … zamiast …”).
- Po wbudowaniu napisów program usuwa też pliki pośrednie Whispera z trybu dwóch modeli (`.rozpoznane.ru.srt.whisper.srt*`).
- Po udanym tłumaczeniu obok filmu zostaje tylko wynik: program usuwa wszystkie pliki pośrednie rozpoznawania mowy (`.rozpoznane.*`, pewność, mówcy, zapis Whispera), częściowe tłumaczenie i kopię poprzednich napisów `.pl.bak.srt` — także przy plikach AVI/TS.
- Kopia `.pl.bak.srt` nie jest już brana za gotowe polskie napisy (plik był pomijany jako „ma już napisy”).
- Słowniczki imion seriali są w folderze programu (`slowniczki\<serial>.json`), nie obok filmów; dawne `slowniczek.json` przenoszą się same. `MKV_GLOSSARY_DIR=.` przywraca stary układ.
- `.exe` uruchomiony prosto z folderu `dist` (po budowaniu) używa kolejki, dziennika i `audio_env` z folderu projektu.

## [1.8] — 2026-11-28

### Dodane

- Priorytety w kolejce: wysoki / normalny / niski (przycisk „Priorytet” i menu pod prawym przyciskiem). Następny plik to ten o najwyższym priorytecie, a wśród równych — pierwszy w tabeli. Priorytet zapisuje się z kolejką.
- Zmiana kolejności: przeciąganie wierszy myszą, przyciski ⤒ ▲ ▼ ⤓ (na początek, w górę, w dół, na koniec), Ctrl+↑/↓/Home/End.
- Tryb „tłumacz od nowa” (z „Popraw oznaczone” i „Seriale tłumaczone ze słuchu”) zapisuje się z kolejką i przetrwa zamknięcie programu.

### Zmienione

- Nowy wygląd okna: jasny, płaski, z niebieskim akcentem, paskami w tabeli i wyraźniejszymi nagłówkami; ostre litery przy skalowaniu ekranu 125–200%. Pasek stanu jest zawsze widoczny.

## [1.7] — 2026-11-28

### Dodane

- Narzędzia → „Zapisz kolejkę do pliku...”: cała kolejka (także zakończone pliki) do tabeli CSV dla Excela (plik, folder, napisy, stan) albo do listy pełnych ścieżek .txt.
- Narzędzia → „Seriale tłumaczone ze słuchu...”: lista folderów, w których tłumaczono z rozpoznanej mowy (z raportu jakości i dziennika), z liczbą plików na dysku; zaznaczone seriale trafiają do kolejki do tłumaczenia od nowa, listę można zapisać do CSV. Przeniesione do „skonczone” pliki są odnajdywane.
- Raport jakości ma nową kolumnę „źródło” (słuch z nazwą silnika albo napisy).
- Okna wyboru plików i folderów otwierają się w ostatnio użytym folderze, a na początku w folderze ze zmiennej `MKV_START_DIR` (np. `W:\plex`).

## [1.6] — 2026-11-22

### Zmienione
- **Okno programu w osobnym pliku `gui.py`** — rdzeń (`translate_mkv.py`) jest krótszy, a wersja na serwer nie ładuje tkintera. (D4)
- **Lektor ścisza tę ścieżkę dźwiękową, z której rozpoznano mowę**, a nie zawsze pierwszą; wynik rozpoznania (ścieżka, mówcy, pewność) należy do pliku, a nie do wspólnego stanu programu, więc nie przechodzi na następny film. (D3)
- **Przypięte wersje pakietów audio** (`requirements-audio.lock`): `install_audio.bat` instaluje dokładnie sprawdzony zestaw (199 pakietów, torch z CUDA 12.8). (D1)

### Dodane
- **Licencja MIT** dla kodu programu (`LICENSE`); modele zachowują własne licencje (XTTS-v2 — tylko niekomercyjnie). (Z4)
- **Testy automatyczne** (`python -m pytest tests`): 24 testy — napisy, normy, zdania, wykrywanie języka, podział mowy na kwestie, filtr widm i pełny przebieg na 30-sekundowym MKV (polska ścieżka, zachowana flaga „wymuszone”). (D2)
- `tools/make_unraid.py` — kopiuje aktualny program do `unraid/` i opcjonalnie na udział serwera (bez nadpisywania `ustawienia.sh`).
- **Składanie MKV przez mkvmerge** (MKVToolNix), gdy jest zainstalowany: rozdziały, załączniki, tagi i flagi ścieżek zostają w natywnej postaci Matroski; lektor powstaje w ffmpeg i jest dokładany jako osobna ścieżka. Bez MKVToolNix (np. na Unraid) program składa plik jak dotąd przez ffmpeg; `MKV_MKVMERGE=0` wymusza ffmpeg. (D5)

## [1.5] — 2026-11-21

### Dodane
- **Płeć mówiących z oryginału:** model odczytuje ją z rosyjskich form (сделал/сделала) i zachowuje w polskim (zrobiłem/zrobiłam); w słowniczku można wpisać `"plec": "K"/"M"` przy postaci. (C3)
- **Polskie normy zapisu napisów:** wielokropek jednym znakiem, cudzysłowy „…”, myślnik dialogowy `- `, godziny z kropką (14.30). (C4)
- **Ocena jakości bez wzorca (MetricX-24 XL):** po tłumaczeniu każda kwestia dostaje wynik 0–25; kwestie z wynikiem ≥ 8 idą do automatycznej naprawy, średnia trafia do raportu jakości. `MKV_QE=0` wyłącza. (C5)
- **Tłumaczenie całymi zdaniami przy rozpoznanej mowie:** zdanie rozcięte między kwestie idzie do modelu w całości i wraca do tych samych kwestii i czasów. W próbie lepszy wynik MetricX na takich zdaniach (5,21 wobec 5,59) i krótszy czas. `MKV_SENTENCES=0` wyłącza. (C7)
- **Porównanie modeli tłumaczenia** `tools/mt_bench.py` (MetricX bez wzorca) i obsługa modeli bez czatu (MiLMMT). Pomiar na 360 kwestiach: MiLMMT-46-12B 4,58 wobec 4,81 dla gemma4:31b i 2× szybciej, ale bez kontekstu, słowniczka i streszczenia, a MetricX może go faworyzować — domyślny model bez zmian. (C6)

## [1.4.1] — 2026-11-21

### Dodane
- **Numer wersji** w tytule okna, w dzienniku przy każdym Starcie i w wierszu poleceń (`--version`).
- **Historia zmian w programie:** Narzędzia → „Co nowego (historia zmian)”; po aktualizacji okno pokazuje się samo raz.

## [1.4] — 2026-11-21

### Dodane
- **Rozpoznawanie mówców** (pyannote community-1, opcja w „Gdy brak napisów”, `--diarize`, wymaga tokenu `HF_TOKEN`): każda kwestia dostaje mówcę, dwie krótkie wypowiedzi różnych osób łączą się w kwestię z myślnikami, a płeć mówiącego (z wysokości głosu) trafia do tłumacza, żeby dobrał „zrobiłem/zrobiłam”. (B12)
- **Dwa modele, wersja 2 — domyślny silnik rozpoznawania mowy:** GigaAM i Whisper zapisują całość, a model językowy wybiera lepszy zapis dla każdej minuty filmu. W pomiarze 10,8% błędu słów wobec 13,2% samego GigaAM + Demucs, przy ok. 3,5× dłuższym rozpoznawaniu. (B8)

## [1.3] — 2026-11-21

### Dodane
- **Nowy podział rozpoznanej mowy na kwestie** wg norm Netflix PL: cięcie w najlepszym miejscu (koniec zdania, przecinek, pauza), 2 × 42 znaki, 0,83–7 s, przerwa 2 klatki, napis 0,4 s po ostatnim słowie; po pytaniu kwestie nie są sklejane. (B4)
- **Pewność rozpoznania każdej kwestii** — raport jakości podaje liczbę niepewnych kwestii, powyżej 15% plik idzie „Do sprawdzenia”. (B7)
- **Silnik „GigaAM-RNNT”**: dokładniejsze słowa (12,0% wobec 13,1% w pomiarze), interpunkcję i wielkie litery dopisuje model językowy bez zmiany słów. (B9)
- **Whisper szybciej i dokładniej w czasie:** przetwarzanie w partiach (9× szybciej, 12,1% zamiast 12,6%) i wyrównanie czasów słów Qwen3-ForcedAligner (przesunięcie kwestii 275 → 153 ms) — domyślnie dla Whispera. (B10, B11)
- Opcje do eksperymentów w `audio_tools.py` i `tools/asr_bench.py`: wariant GigaAM (`--gigaam-model`), cięcie mowy (`--vad-silence-ms`, `--vad-max-s`), Silero VAD v6 (`--vad silero6`), separacja BS-RoFormer (`--sep roformer`), domieszka oryginału (`--sep-mix`), silnik Parakeet. W pomiarach nie poprawiły wyniku, więc są wyłączone. (B2, B3, B5, B6, B11)

## [1.2] — 2026-11-21

### Dodane
- Plan ulepszeń w `TODO.md` i raport badawczy o rozpoznawaniu mowy, standardach napisów i modelach tłumaczenia.
- Dokumentacja: `docs/ARCHITEKTURA.md`, `CONTRIBUTING.md`.
- **Eksperymentalnie: dwa modele naraz** (Silnik „GigaAM+Whisper”, `--asr gigaam+whisper`): GigaAM na głosie z Demucsa i Whisper na miksie, rozbieżne kwestie rozstrzyga model językowy, a wybór gubiący słowa jest odrzucany. W pomiarze B1 nie poprawia wyniku (13,0% wobec 13,0%) i trwa 2,6× dłużej — domyślnie wyłączone. (B8, pierwsza wersja)
- **Pomiar rozpoznawania mowy** `tools/asr_bench.py`: rosyjskie napisy z filmu jako wzorzec, błąd słów/znaków, przesunięcie kwestii i kwestie-widma dla kilku ustawień; pierwszy pomiar w `reports/asr_bench 2026-11-21 1658.md`. (B1)
- **Filtr halucynacji rozpoznawania mowy:** usuwa napisy-widma Whispera („Субтитры сделал…”, „Продолжение следует”, „Thanks for watching”), zapętlone zdania i kwestie o bardzo niskiej pewności. (A1)
- **Słowniczek imion w poleceniu dla modelu:** ustalona pisownia imion serialu trafia do tłumaczenia od razu, nie tylko do poprawek po fakcie. (A9)
- **Schemat odpowiedzi w Ollamie:** model musi zwrócić dokładnie tyle kwestii, ile dostał — mniej zgubionych kwestii i ponowień. (A10)
- **Tempo czytania wg norm Netflix PL:** raport jakości pokazuje osobno kwestie szybkie (17–20 znaków/s) i za szybkie (powyżej 20). (A11)
- **Kopia oryginału przy podmianie** (opcja w „Zapis wyniku”, `--backup-days`, `KOPIA_DNI` na Unraid): oryginał zostaje jako `<nazwa>.orig.mkv` i program kasuje go po podanej liczbie dni. Domyślnie wyłączona, bo zajmuje tyle miejsca co film. Kasowane są tylko kopie zapisane w `kopie_oryginalow.json`. (A4)

### Zmienione
- **Streszczenie odcinka dla tłumacza:** przed tłumaczeniem model raz streszcza cały odcinek (postaci, płeć, relacje, ty/Pan) i to streszczenie trafia do każdej partii jako tło. Ok. 10 s na plik; `MKV_SUMMARY=0` wyłącza. (C2)
- **Szerszy kontekst tłumaczenia:** model widzi też 4 kwestie po partii (zdania rozcięte między kwestie) i 5 ostatnich gotowych par oryginał → tłumaczenie, żeby trzymać formę „ty/Pan”, rodzaj mówiących i pisownię między partiami. (C1)
- **Język mowy z 8 próbek** rozłożonych po filmie (głosowanie z wagą pewności) zamiast jednej — piosenka albo lektor w jednym miejscu nie zmienia już wyniku; przy 5.1 próbki z kanału centralnego. (A8)
- **Pamięć karty:** przed rozpoznawaniem mowy Ollama zwalnia model, a po rozpoznawaniu proces audio zwalnia swoje modele — tłumaczenie nie spada częściowo na procesor. (A5)
- **5.1 z oddzielaniem głosu:** Demucs dostaje kanał centralny zamiast całego miksu; dziennik podaje użytą ścieżkę i liczbę kanałów. (A12)
- **Rozpoznany tekst (`.rozpoznane.ru.srt`)** jest używany ponownie tylko wtedy, gdy powstał tym samym silnikiem i w tym samym języku. (A3)

### Naprawione
- **Podmiana MKV zachowuje flagi ścieżek** „wymuszone”, „dla niesłyszących” i „komentarz” — wcześniej były zerowane; kontrola przed podmianą sprawdza teraz flagi i załączniki (czcionki napisów). (A2)
- **Zapis napisów przez plik tymczasowy** — przerwany zapis nie zostawia niepełnego pliku, który następny przebieg wbudowałby w film. (A3)
- **Limity czasu** dla ffmpeg i ffprobe oraz dla procesu audio — zawieszony dysk sieciowy nie blokuje kolejki, a Stop działa zawsze. (A6)
- **Pełny ślad nieprzewidzianego błędu** trafia do `dziennik.txt`. (A7)

## [1.1] — 2026-11-20

### Zmienione
- Rozpoznawanie mowy przy „Z języka: automatycznie” sprawdza język na próbce dźwięku zamiast ufać oznaczeniu ścieżki. Rosyjskie seriale oznaczone jako `eng` trafiały do Whispera zamiast GigaAM. Gdy próbka nic nie rozstrzyga (np. sama muzyka), zostaje oznaczenie ścieżki.

## [1.0] — 2026-11-03

Pierwsze wydanie na GitHubie. Zawiera całą dotychczasową pracę nad programem.

### Dodane
- **Język okna PL/EN:** przełącznik w oknie, `--ui-lang` w wierszu poleceń; teksty przez `tr()` i słownik `ui_en.py`.
- **Język napisów wynikowych:** polski albo angielski (`--target`); wynik `.pl.srt` / `.en.srt`, ścieżka „Polski” / „English” w MKV.
- **Wybór ścieżki napisów dla pliku** (prawy przycisk w kolejce) i kolumna „Napisy” w tabeli.
- **Model do poprawek** (`--repair-model`) i **model Whisper** (`--whisper-model`) do wyboru w oknie.
- **Pobieranie modeli Ollamy** z okna, z postępem.
- **Zmiana równoległości Ollamy** przed startem kolejki (restart Ollamy z `OLLAMA_NUM_PARALLEL`).
- **OCR napisów graficznych PGS** (EasyOCR) jako źródło do tłumaczenia.
- **Telegazeta** z plików TS i zamiana TS → MKV bez przekodowania.
- **Lektor** Piper albo XTTS-v2 nałożony na przyciszony oryginał; `--revoice` nagrywa lektora od nowa z gotowych napisów.
- **Kontrola jakości** każdego pliku (resztki języka źródłowego, zapętlenia, długość, tempo czytania), raport `raport_jakosci.csv`, stan „Do sprawdzenia”.
- **Automatyczna naprawa** podejrzanych kwestii drugim modelem i skracanie zbyt szybkich napisów.
- **Słowniczek imion** wspólny dla całego serialu (`slowniczek.json`).
- **Wykrywanie gotowych napisów** (wbudowanych i obok filmu) — plik oznaczany „Ma już napisy”.
- **Przenoszenie gotowych filmów** do folderu `skonczone` na dyskach lokalnych.
- **Szacowany czas końca** kolejki i powiadomienia (Windows, telefon przez ntfy).
- **Stały proces audio** — modele rozpoznawania mowy wczytują się raz na kolejkę.
- **Tryb serwera** `--watch` i kontener dla Unraid (`unraid/`).
- **Nazwy w formacie Plex** z możliwością cofnięcia.

### Zmienione
- Domyślny model tłumaczenia: `gemma4:31b` zamiast `translategemma:27b` — wygrał porównanie na dwóch serialach (`Chyornaya grafinya`, `Gorkij 53`). `translategemma:27b` jest teraz pierwszym modelem do poprawek.
- Tłumaczenie z angielskiego i ukraińskiego obok rosyjskiego.

### Naprawione
- Bezpieczna podmiana oryginału MKV: kontrola długości, ścieżek obrazu, dźwięku, napisów i rozdziałów przed zastąpieniem pliku.
- Filmy TS z obrazem z przeplotem (1080i) nie przechodziły do MKV — uzupełnianie znaczników czasu.
- Ścieżki „Forced” (kilka kwestii) nie są już wybierane jako źródło tłumaczenia.
