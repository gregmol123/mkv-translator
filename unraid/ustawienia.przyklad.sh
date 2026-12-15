# Przykładowe ustawienia MKV Translatora na Unraid. Przy pierwszej instalacji zainstaluj.sh kopiuje ten plik
# jako ustawienia.sh — wpisz tam swoje wartości i uruchom zainstaluj.sh ponownie (ustawienia.sh nie trafia do repozytorium)

# Ollama na komputerze z kartą graficzną (adres w sieci lokalnej)
OLLAMA_URL="http://ADRES-KOMPUTERA:11434"

# foldery sprawdzane w poszukiwaniu nowych filmów (razem z podfolderami); każdy w osobnym cudzysłowie
FOLDERY=("/mnt/user/filmy")

# co ile minut sprawdzać foldery
CO_ILE_MINUT=30

# ile partii tłumaczyć naraz (jak "równolegle" w okienku; Ollama ma OLLAMA_NUM_PARALLEL=4)
ROWNOLEGLE=4

# powiadomienia na telefon (aplikacja ntfy, temat jak w oknie programu); puste = bez powiadomień
NTFY=""

# język źródłowy: auto (rosyjski, potem angielski i ukraiński), ru, en albo uk
JEZYK="auto"

# język napisów wynikowych: pl (polski) albo en (angielski, bez lektora)
CEL="pl"

# model Ollamy
MODEL="gemma4:31b"

# język komunikatów w logu kontenera: pl albo en
JEZYK_KOMUNIKATOW="pl"

# kopia oryginału przy podmianie: <nazwa>.orig.mkv kasowana po tylu dniach (0 = bez kopii; zajmuje miejsce jak film)
KOPIA_DNI=0
