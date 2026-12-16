# Plan prac — MKV Translator

Stan na 14.12.2026. Źródło: raport `reports/Rozwój MKV Translator 2026.md` (badanie + rada AI). Czas: moja praca (S do pół dnia, M do dwóch dni, L więcej). Koszt: 0 zł, wszystko lokalnie, chyba że napisano inaczej. Limit Claude: ile zużyje z limitu subskrypcji (mały / średni / duży).

GPU: tak — punkt potrzebuje karty graficznej (modele, pomiary), więc kolidują z kolejką: na czas pracy kolejka stoi albo zwalnia; GPU: nie — sam kod, okno albo chmura, można robić przy działającej kolejce.

Kolejność: najpierw widoczność i odporność kolejki (N1–N4), bo bez znaczników czasu w dzienniku nie da się zmierzyć reszty; potem wydajność i jakość.

## Zrobione

- [x] Etapy 1–4 z raportu „Ulepszenia MKV Translatora” (A1–A12, B1–B12, C1–C7, D1–D5) — 21.11
- [x] Wydania 1.1–1.13 (ostatnie: lektor ElevenLabs, 5.1 z pustym środkiem, wznawianie po błędzie sieci) — GitHub v1.13
- [x] Przycisk „Odsłuchaj” próbki lektora (w kodzie, czeka na wydanie 1.14) — 08.12
- [x] Raport „Rozwój MKV Translator 2026” (6 obszarów: tłumaczenie i QE, rozpoznawanie mowy, lektor, wydajność GPU, podobne narzędzia, przegląd kodu) — 14.12

## Do decyzji (Ty)

- [x] **Z1** Wydanie 1.14 z przyciskiem „Odsłuchaj” od razu (wydane 14.12; N1–N4 pójdą w 1.15) - 5 min Twoje, GPU: nie
- [ ] **Z2** Dysk W: z powrotem przez kartę 10 Gb/s (sieć domowa) zamiast kabla 2,5 Gb/s - 1 min Twoje, GPU: nie
- [ ] **Z3** `TdrDelay=60` w rejestrze (mniej zatrzymań po błędzie karty; wymaga uprawnień administratora i restartu komputera) - 5 min Twoje, GPU: nie
- [ ] **Z4** Osobna instancja Ollamy tylko dla MKV Translatora (inny port), żeby inne programy jej nie spowalniały - 5 min Twoje, GPU: nie
- [ ] **Z5** Wgranie nowej wersji na Unraid, gdy serwer będzie włączony (potem zainstaluj.sh w terminalu Unraid) - 5 min Twoje, GPU: nie

## Natychmiast — odporność i widoczność kolejki

- [x] **N1** Znacznik czasu na każdym wierszu dziennika, liczniki postępu zapisywane co 30 s, czas trwania każdego etapu (gotowe w kodzie, wejdzie do 1.15) - ok. 1–2 h, limit mały, GPU: nie
- [x] **N2** Błędy przejściowe (CUDA/TDR, brak pamięci, Ollama za długo): restart procesu audio i 2 ponowienia pliku zamiast zatrzymania kolejki (gotowe w kodzie, wejdzie do 1.15) - ok. 2–3 h, limit mały, GPU: nie
- [x] **N3** Autostart bez okna „Przerwano” (wznawia sam), opcja „uruchamiaj z Windows” przy logowaniu, blokada uśpienia w trakcie kolejki (gotowe w kodzie, wejdzie do 1.15) - ok. 2–3 h, limit mały, GPU: nie
- [x] **N4** Bezpieczny `kolejka.json`: kopia uszkodzonego pliku, brak nadpisania pustą kolejką, rotacja `.bak`, ostrzeżenie o drugiej kolejce w `dist/` (gotowe w kodzie, wejdzie do 1.15) - ok. 1–2 h, limit mały, GPU: nie
- [x] **N5** Naprawa kwestii równolegle (4 naraz) albo partiami z kontekstem, model naprawy domyślnie ten sam co główny (gotowe w kodzie, wejdzie do 1.15) - ok. 2–3 h, limit mały, GPU: tak
- [x] **N6** Naprawa przyjmowana tylko, gdy MetricX się poprawi; „QE: brak” w raporcie, gdy ocena nie zadziałała (gotowe w kodzie, wejdzie do 1.15) - ok. 2 h, limit mały, GPU: tak
- [x] **N7** Stałe `num_ctx`, obsługa osobnej instancji Ollamy (port), ostrzeżenie, gdy model nie mieści się w karcie (gotowe w kodzie, wejdzie do 1.15) - ok. 1–2 h, limit mały, GPU: tak
- [x] **N8** Równoległość Ollamy 4 i pamięć KV q8_0, pomiar przed i po (zmierzone: 4 naraz = 1,48× szybciej, +1,9 GB VRAM; KV q8_0 już było włączone) - ok. 1–2 h, limit mały, GPU: tak
- [x] **N9** Test GigaAM-v4 i Multilingual-v2 w `asr_bench` (z Demucsem i bez, własne znaczniki słów zamiast alignera) (14.12: v4 bez wyraźnej przewagi nad v3 + Whisper, własne czasy słów gorsze od alignera; wzorzec słaby, powtórzyć na lepszym) - ok. 2–3 h, limit mały, GPU: tak
- [x] **N10** Lektor: wejście 0,5–0,7 s po kwestii, przyspieszenie najwyżej ~1,15×, głośność wg EBU R128 (gotowe w kodzie, wejdzie do 1.15) - ok. 2 h, limit mały, GPU: tak
- [x] **N11** Punkt kontrolny kasowany dopiero po zapisie napisów; zapamiętany wynik rozpoznawania mowy przy „Ponów” (gotowe w kodzie, wejdzie do 1.15) - ok. 2 h, limit mały, GPU: nie
- [x] **N12** Higiena repozytorium: przykładowy plik ustawień Unraid, hak przed commitem na sekrety, powiadomienia ntfy bez ścieżek (gotowe w kodzie, wejdzie do 1.15) - ok. 1–2 h, limit mały, GPU: nie

## Następne — wydajność i jakość

- [x] **X1** Kilku kandydatów (3–5) dla słabych kwestii, MetricX wybiera najlepszego, oryginał zostaje w puli (gotowe w kodzie, wejdzie do 1.15) - ok. 6–8 h, limit średni, GPU: tak
- [x] **X2** Detektor rodzaju w 1. osobie (zrobiłem/zrobiłam wobec płci mówcy) z naprawą tylko tych kwestii (gotowe w kodzie, wejdzie do 1.15) - ok. 6–8 h, limit średni, GPU: tak
- [x] **X3** Strażnik etapów z sygnałem życia i limitem na wczytanie modelu; zawieszony plik ponawiany, nie stop kolejki (gotowe w kodzie, wejdzie do 1.15) - ok. 4–6 h, limit średni, GPU: nie
- [x] **X4** Modele audio i MetricX trzymane w RAM między plikami zamiast wczytywania od nowa (gotowe w kodzie, wejdzie do 1.15; rozpoznawanie mowy 41 s -> 11 s na wczytaniu) - ok. 6–8 h, limit średni, GPU: tak
- [x] **X5** Tryb fazowy: rozpoznawanie dla kilku plików, potem tłumaczenie, potem ocena; składanie MKV w tle (gotowe w kodzie, wejdzie do 1.15; bez osobnej fazy oceny MetricX) - ok. 12–16 h, limit duży, GPU: tak
- [x] **X6** Pasek etapu z czasem od ostatniego komunikatu, osobne ETA dla plików ze słuchu, rotacja dziennika, powiadomienie o pliku stojącym > 45 min (gotowe w kodzie, wejdzie do 1.15) - ok. 3–4 h, limit mały, GPU: nie
- [ ] **X7** Okno „Przegląd” dla „Do sprawdzenia”: tabela kwestii z MetricX, pewnością i powodem, edycja, odsłuch; na start plik uwag i „Otwórz w Subtitle Edit” (etap 1 gotowy w kodzie, wejdzie do 1.15: plik uwag i „Otwórz w Subtitle Edit”; samo okno „Przegląd” — do zrobienia) - ok. 8–16 h, limit duży, GPU: nie
- [x] **X8** Druga metryka jakości (CometKiwi albo chrF) przeciw faworyzowaniu przez MetricX (gotowe w kodzie, wejdzie do 1.15: CometKiwi zatwierdza wymiany wersji z X1) - ok. 4–6 h, limit średni, GPU: tak
- [x] **X9** Karty postaci (płeć, ty/Pan) w każdym poleceniu, streszczenie poprzednich odcinków w słowniczku (gotowe w kodzie, wejdzie do 1.15) - ok. 6–8 h, limit średni, GPU: tak
- [x] **X10** Skracanie każdej kwestii powyżej 20 zn/s, „Do sprawdzenia” od ~10% takich kwestii (gotowe w kodzie, wejdzie do 1.15) - ok. 2 h, limit mały, GPU: tak
- [x] **X11** Lokalny lektor FireRedTTS3 lub VoxCPM2 z kontrolą klipów przez rozpoznawanie mowy (gotowe w kodzie, wejdzie do 1.15: VoxCPM2 + kontrola klipów Whisperem) - ok. 8–12 h, limit średni, GPU: tak
- [x] **X12** Lektor: tekst skrócony przez model, 5.1 z lektorem w kanale centralnym (E-AC-3), etykieta ścieżki (gotowe w kodzie, wejdzie do 1.15) - ok. 6–8 h, limit średni, GPU: tak
- [x] **X13** ElevenLabs: 3–5 zapytań naraz, model v4, szacunek kosztu przed startem (gotowe w kodzie, wejdzie do 1.15; v4 nie sprawdzony na koncie) - ok. 2–3 h, limit mały, GPU: nie
- [x] **X14** Po N9: znaczniki słów i wykrywanie mowy z GigaAM zamiast alignera, Whisper tylko jako opcja (gotowe w kodzie, wejdzie do 1.15: v4 bez alignera z poprawką −150 ms, dokładność jak z alignerem; domyślne GigaAM+Whisper bez zmian — do decyzji) - ok. 4–6 h, limit średni, GPU: tak
- [x] **X15** Tryb obserwowania folderu: zwłoka przed nowym plikiem, plik wykluczający folder, odświeżenie Plexa, ścieżka „Polski (AI)” (gotowe w kodzie, wejdzie do 1.15) - ok. 3–4 h, limit mały, GPU: nie
- [x] **X16** Ustawienia per serial, edytor słowniczka w programie, widok pokrycia biblioteki, „Ponów wszystkie z tą przyczyną” (gotowe w kodzie, wejdzie do 1.15) - ok. 12–16 h, limit duży, GPU: nie
- [ ] **X17** Testy zdarzeń z produkcji, wydzielenie modułów napisów i silników, zapis konfiguracji przebiegu (etap 1 gotowy w kodzie, wejdzie do 1.15: testy zdarzeń z dziennika, moduł subtitles.py, przebiegi.jsonl; wydzielenie silników — do zrobienia) - ok. 8–12 h, limit średni, GPU: nie

## Później — eksperymenty

- [ ] **E1** llama-server z przyspieszaczem MTP Gemmy 4 zamiast Ollamy (do ~2× szybsze generowanie) - ok. 8–12 h, limit średni, GPU: tak
- [x] **E2** Nowi kandydaci w `mt_bench`: Hunyuan-MT-7B, Bielik-11B-v3 (zrobione 16.12: 360 kwestii z 3 odcinków — HY-MT1.5-7B MetricX 4,37 i 2× szybszy niż gemma4:31b 4,57, ale 1 usterka; Bielik-11B-v3.2 6,37, 85 słabych, 20 usterek — odpada; HY-MT jako opcja) - ok. 3–4 h, limit mały, GPU: tak
- [x] **E3** Whisper large-v3-turbo w partiach, jeśli Whisper zostanie (zrobione 16.12: 4×240 s — turbo WER 12,0% wobec large-v3 12,8%, ok. 3× szybszy; GigaAM+turbo 12,0%) - ok. 2 h, limit mały, GPU: tak
- [x] **E4** Głosowanie słowo po słowie między modelami mowy z podpowiedzią imion (zrobione 15.12: opcja „GigaAM+v4+Whisper”; pomiar 4×240 s: WER 13,9%, z imionami 13,6%, obecne GigaAM+Whisper 13,2% — domyślne bez zmian) - ok. 6–8 h, limit średni, GPU: tak
- [x] **E5** Rozpoznawanie mówców Sortformer kontra obecne na 2–3 odcinkach (zrobione 16.12: 3 odcinki × 20 min — Sortformer v2.1 jednolitość 53% wobec pyannote 45%, myślniki 40% wobec 39%, ale najwyżej 4 mówców (pyannote ~8); v1 dużo gorszy; zostaje pyannote) - ok. 4–6 h, limit średni, GPU: tak
- [x] **E6** Pamięć tłumaczeń serialu (zatwierdzone pary jako przykłady w poleceniu) (gotowe w kodzie, wejdzie do 1.16: pary z MetricX ≤ 2 trafiają do słowniczka serialu, do każdej partii 6 najbardziej podobnych jako przykłady; próba na 2 odcinkach: 35 par z 1. odcinka użytych w 2.) - ok. 6–8 h, limit średni, GPU: tak
- [x] **E7** MetricX-24 XXL zamiast XL, jeśli pamięć karty pozwoli (zrobione 15.12: XXL jako opcja MKV_QE_MODEL=xxl; test 216 kwestii — trafność podobna do XL, lepiej tylko na nieprzetłumaczonych, 5× wolniej i 25 GB karty, więc domyślnie zostaje XL) - ok. 1–2 h, limit mały, GPU: tak
- [x] **E8** Lektor Google Chirp 3 HD (milion znaków miesięcznie za darmo) (gotowe w kodzie, wejdzie do 1.16: lektor „Google Chirp 3 HD”, klucz GOOGLE_TTS_API_KEY, licznik darmowego miliona znaków; nie sprawdzony na koncie — brak klucza) - ok. 3–4 h, limit mały, GPU: nie
- [ ] **E9** Mały serwer WWW ze stanem kolejki na telefon, webhook Sonarr, kolejka w SQLite - ok. 16–24 h, limit duży, GPU: nie
- [ ] **E10** Dubbing głosami aktorów (rozpoznawanie mówców + klonowanie głosu) - ok. 16–24 h, limit duży, GPU: tak
- [ ] **E11** vLLM przez WSL2 przy przebudowie na stałe serwery - ok. 16–24 h, limit duży, GPU: tak
