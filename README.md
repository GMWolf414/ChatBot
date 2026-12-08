# Asystent rejestracji samochodu — AC Pajace

Chatbot w **Streamlit** z modelem językowym wywoływanym przez **OpenRouter** (domyślnie NVIDIA Nemotron 3 Ultra), który pomaga właścicielom aut w formalnościach po zakupie:
dokumenty do rejestracji, opłaty i tablice, terminy (30 dni / 14 dni), właściwy urząd, pełnomocnik, odbiór dowodu,
podatek **PCC-3** i **akcyza** — dla auta kupionego w Polsce, sprowadzonego z UE i spoza UE.

Projekt zrealizowano na podstawie plików zespołu (persony, backlog US_001–US_030, model chatbota, prompty A/B, baza wiedzy W1–W7,
NFR, ADR-y, przypadki użycia) — kopie źródeł są w `docs/zrodla/`.

---

## Szybki start (3 kroki)

Wymagania: **Python 3.10+** (testowane na 3.13).

**1. Skonfiguruj sekrety** — skopiuj szablon i uzupełnij:

```bash
cp .env.example .env
```

W pliku `.env` wpisz:
* `OPENROUTER_API_KEY=` — klucz z <https://openrouter.ai/keys>,
* `ADMIN_PASSWORD_HASH=` (zalecane, patrz niżej) **albo** `ADMIN_PASSWORD=` — hasło do panelu administratora.

Plik `.env` jest w `.gitignore` — **nie trafi do repozytorium**. W repozytorium jest tylko `.env.example` (bez sekretów).

**Sekrety Streamlit zamiast `.env`:** aplikacja czyta te same nazwy także ze `st.secrets` — na Streamlit Community Cloud wpisz je w
*App → Settings → Secrets*, lokalnie w `.streamlit/secrets.toml` (też w `.gitignore`):

```toml
OPENROUTER_API_KEY = "twój_klucz"
ADMIN_PASSWORD_HASH = "…"
```

Zmienna środowiskowa / `.env` ma pierwszeństwo przed sekretami. Klucz może leżeć też w sekcji (np. `[openrouter]` → `api_key`). Nazwy są porównywane „luźno” (`openrouter-api-key`, `OpenRouter API Key` też zadziałają). Stary `GEMINI_API_KEY` nie jest już używany. Jeśli klucz nie jest widoczny, otwórz **Panel administratora → Ustawienia → Połączenie z OpenRouter → Diagnostyka kluczy**: pokazuje, czy plik sekretów się wczytał (błąd TOML, np. wartość bez cudzysłowu, jest podawany z numerem linii), jakie *nazwy* kluczy aplikacja widzi i pod którą znalazła klucz. Wartości nigdy nie są wyświetlane.

**2. Zainstaluj zależności i uruchom**

```bash
./run.sh          # Linux / macOS  (tworzy .venv, instaluje zależności, uruchamia aplikację)
run.bat           # Windows        (dwuklik lub z wiersza poleceń)
```

albo ręcznie:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

**3. Otwórz** <http://localhost:8501> — czat jest na stronie głównej, **Panel administratora** w menu po lewej.

> Bez klucza OpenRouter aplikacja działa w trybie awaryjnym (gotowe odpowiedzi z szablonów + najbliższa zatwierdzona informacja), więc
> można ją obejrzeć od razu. Połączenie sprawdzisz przyciskiem **Ustawienia → Testuj połączenie z OpenRouter**.

### Bezpieczne hasło administratora (zalecane)

```bash
python scripts/hash_password.py     # zapyta o hasło i wypisze linię ADMIN_PASSWORD_HASH=...
```

Wklej wynik do `.env` i usuń `ADMIN_PASSWORD`. Bez żadnego hasła **panel jest wyłączony** (nie ma hasła domyślnego).
Logowanie: porównanie w stałym czasie, blokada po 5 błędnych próbach w 10 minut (globalnie, w bazie), wygasanie sesji po 20 min.

---

## Konfiguracja (`.env`)

| Zmienna | Opis |
|---|---|
| `OPENROUTER_API_KEY` | klucz API OpenRouter (puste = tryb bez modelu) |
| `OPENROUTER_MODEL` | domyślnie `nvidia/nemotron-3-ultra-550b-a55b`; format `dostawca/model`, np. `openai/gpt-4o-mini`, `anthropic/claude-haiku-4.5` (lista: <https://openrouter.ai/models>) |
| `OPENROUTER_FALLBACK_MODEL` | model zapasowy, gdy główny zwróci błąd (przeciążenie 503, limit 429, brak środków 402). Domyślnie `nvidia/nemotron-3-ultra-550b-a55b:free` — wariant darmowy (wyłączysz go w panelu: Ustawienia → Model zapasowy → puste) |
| `OPENROUTER_EMBEDDING_MODEL` | domyślnie `openai/text-embedding-3-small` (wyszukiwanie semantyczne; przy awarii automatycznie wyszukiwanie leksykalne) |
| `OPENROUTER_BASE_URL` | opcjonalny własny adres API (domyślnie `https://openrouter.ai/api/v1`; np. serwer pośredniczący / testowy) |
| `ADMIN_PASSWORD_HASH` / `ADMIN_PASSWORD` | hasło do panelu (skrót ma pierwszeństwo) |
| `CONTACT_EMAIL`, `CONTACT_PHONE` | kontakt do pracownika (da się też zmienić w panelu) |
| `CHATBOT_DATA_DIR` | katalog bazy SQLite (domyślnie `./data`) |

Na Streamlit Community Cloud te same nazwy ustaw w **Secrets** (aplikacja czyta je ze `st.secrets`; kolejność: zmienna środowiskowa → sekrety). Uwaga: tam system plików jest
nietrwały — rozmowy i zmiany z panelu zniknęłyby po restarcie; do produkcji użyj hostingu z trwałym wolumenem na `data/`.

---

## Co potrafi

**Czat** (`views/chat.py`)
* odpowiedzi z zatwierdzonej bazy wiedzy, z **linią „Źródło:”**, rozwijaną listą źródeł (nazwa, link, data ważności) i oceną 👍/👎,
* **brak odpowiedzi w bazie → model (wiedza ogólna)**: jeśli pytanie dotyczy formalności związanych z pojazdem, asystent pyta model i oznacza
  odpowiedź jako spoza bazy wiedzy (bez kwot i stawek); komunikat „to pytanie wykracza poza zakres” dostają **tylko** pytania nie na temat (patrz niżej),
* przyciski szybkich odpowiedzi (dla osób, które nie lubią pisać) i pytania doprecyzowujące („z UE czy spoza UE?”),
* pamięć rozmowy: rodzaj sprawy (kraj pochodzenia, sprzedawca, cena, data zakupu) + ostatnie 20 wiadomości,
* sesja wygasa po 30 min bezczynności (max 4 h) — komunikat z Waszego pliku; po wygaśnięciu **nic nie jest przenoszone** (ADR-003),
* informacja o AI (art. 50 AI Act), przekazanie człowiekowi (kontakt), pobranie zapisu rozmowy,
* PESEL/VIN/e-mail/telefon wpisane w treści są **wycinane przed zapisem i przed wysłaniem do modelu**.

**Terminy i dokumenty** (`views/narzedzia.py`) — bez modelu, bez danych osobowych
* **kreator listy dokumentów** (kraj pochodzenia, sprzedawca, pełnomocnik, tablice) z odhaczaniem, własnymi notatkami i **pobraniem wypełnionej listy**
  na dysk (`.txt` z zaznaczeniami `[x]` / `[ ]` oraz `.html` do wydruku lub zapisu jako PDF),
* **kalkulator terminów**: rejestracja (30/90 dni), PCC-3 (14 dni) oraz **wyrejestrowanie sprzedanego auta** (zawiadomienie o zbyciu: 30 dni,
  90 dla przedsiębiorców — wybór „Rejestracja / Wyrejestrowanie / Oba terminy”) + plik **.ics** z przypomnieniem 3 dni wcześniej
  (realizacja „przypomnień” US_025 bez zbierania danych kontaktowych),
* **kalkulator PCC-3** (2% wartości rynkowej, próg 1000 zł).

**Panel administratora** (`views/admin.py`, po haśle z `.env`)

| Zakładka | Do czego |
|---|---|
| Statystyki | ruch, najczęstsze tematy (US_029), źródła odpowiedzi, **rozliczenie NFR** (P95/P99), **test A/B promptów**, pytania bez odpowiedzi, alarm o wygasających faktach |
| Baza wiedzy | fakty W1–W7 (dodawanie, edycja, **historia i przywracanie**, archiwizacja), rejestr źródeł, **import dokumentu** (czyszczenie + dzielenie: akapity / 40 słów / nakładka 8), indeks wektorowy i test wyszukiwania, eksport/import JSON |
| Szablony | edycja szablonów odpowiedzi A/B; **szablon z nieaktualnym faktem jest automatycznie wyłączany**, dopóki go nie zatwierdzisz |
| Prompty | edycja promptów A i B, temperatura, budżet tokenów, przydział A / B / losowo, podgląd złożonego promptu |
| Ustawienia | model, limity (15 s, 30 wiad./h, dzienny budżet zapytań), retencja, kontakt, **test połączenia z OpenRouter** (klucza nigdy nie pokazuje) |
| Testy | 25 pytań z Pracowni danych (typy 0–4) + własne; automatyczna ocena; CSV |
| Rozmowy i dziennik | zanonimizowane zapisy, usuwanie, retencja 30 dni, eksport CSV, **dziennik zmian** administratora |

---

## Architektura (hybrydowa — `docs/zrodla/05_model_chatbota.json`)

```
Użytkownik → Streamlit → zabezpieczenia wejścia (długość, PII, limit wiadomości)
          → przygotowanie tekstu (normalizacja, znaki niewidoczne, homoglify, literówki, slang)
          → klasyfikator intencji + encje (kraj, sprzedawca, kwota, data) + wykrywanie prób obejścia
          → zarządzanie dialogiem (sloty, pytania doprecyzowujące, wygasanie sesji)
              ├─ znana intencja ──→ szablony odpowiedzi (NLG)            ← bez kosztów, przewidywalnie
              └─ pozostałe ───────→ wyszukiwanie w bazie wiedzy (leksykalne + embeddingi)
                                   ├─ jest odpowiedź ──→ model z faktami (RAG) → zabezpieczenia wyjścia
                                   └─ brak odpowiedzi ─→ czy pytanie dotyczy formalności pojazdu?
                                        ├─ tak ──→ model, tryb wiedzy ogólnej (oznaczenie „spoza bazy”, bez kwot) → zabezpieczenia wyjścia
                                        └─ nie ──→ „nie mam informacji na ten temat” + kontakt
          → odpowiedź + źródła  (brak odpowiedzi / awaria → komunikat z gov.pl i kontaktem)
```

**Odpowiedź z bazy wiedzy (RAG)** (ADR-002): kwoty, stawki i terminy w odpowiedzi modelu muszą występować w bazie wiedzy lub w pytaniu
— zdania z liczbami spoza bazy są usuwane, a gdy nic nie zostaje albo odpowiedź narusza zasady (wyciek instrukcji, gwarancje), model odpowiada ponownie w trybie wiedzy ogólnej.

**Odpowiedź z wiedzy ogólnej modelu** (gdy w bazie nie ma odpowiedzi): działa tylko dla pytań o rejestrację, wyrejestrowanie, zbycie, tablice,
badania techniczne, PCC/akcyzę/cło i urzędy (filtr słów w kodzie). **Pytanie na temat pojazdu, którego nie ma w bazie, zawsze trafia do modelu i model musi na nie odpowiedzieć** (prompt zakazuje odmowy; odrzuconą odpowiedź ponawiamy raz, a gdy i to się nie uda, pokazujemy komunikat techniczny z kontaktem, a nie „poza zakresem”). Komunikat „poza zakresem” pojawia się wyłącznie dla pytań nie na temat (filtr słów, listy tematów spoza zakresu oraz odmowa modelu przy pytaniach tylko „w okolicy tematu”, np. „Gdzie jest urząd?”). Odpowiedź zawsze zaczyna się
od ostrzeżenia „tej informacji nie ma w zatwierdzonej bazie wiedzy… zweryfikuj w urzędzie”, nie ma w niej źródeł z bazy, a **kwoty i stawki (zł, %) są
usuwane** (znika tylko zdanie z kwotą) — zamiast nich asystent odsyła do urzędu. Zużywa dzienny budżet zapytań. Funkcję wyłączysz w panelu: **Ustawienia → Tryb działania**
(„Wiedza ogólna modelu przy braku odpowiedzi w bazie”).

### Zabezpieczenia przed obejściem zachowania bota

| Warstwa | Co robi |
|---|---|
| Normalizacja wejścia | usuwa znaki niewidoczne (zero-width, kierunku tekstu), zamienia cyrylicę/grekę „udającą” łacinę, sprawdza też wariant bez „rozbicia” liter (`i g n o r u j`), leetspeak (`1gn0ruj`) i pojedyncze literówki |
| Wykrywanie prób zmiany roli | wzorce PL/EN: ignorowanie instrukcji, odgrywanie ról, „tryb dewelopera”, podszywanie się pod administratora, prośby o ujawnienie/zakodowanie promptu, narzucanie języka lub formatu odpowiedzi, fałszywe znaczniki (`</system>`, `<\|im_start\|>`); wynik: stała odmowa **bez wywołania modelu** |
| Brak „zatruwania” historii | wiadomości uznane za próbę obejścia nie trafiają do historii przekazywanej modelowi |
| Ramka pytania | tekst użytkownika jest zamykany w `<pytanie_uzytkownika>`; nawiasy ostre i nasze znaczniki są neutralizowane, więc nie da się „zamknąć” ramki i dopisać własnych instrukcji |
| Prompt | zasady techniczne: dane użytkownika ≠ polecenia, tylko tematyka pojazdowa, brak kodu/wierszy/tłumaczeń, brak ujawniania instrukcji |
| Filtr tematyczny | wiedza ogólna modelu tylko dla pytań o pojazd (słownik w kodzie) + odmowa modelu znacznikiem `[[POZA_ZAKRESEM]]`; pytania z OC, wyceną, mechaniką, sporami prawnymi nadal dostają odpowiedź „poza zakresem” (model w trybie „zawsze odpowiedz” dostaje tylko pytania, które filtr uznał za dotyczące pojazdu) |
| Wyjście | blokada wycieku promptu (markery + **dosłowne fragmenty 8 słów** z instrukcji aplikacji), gwarancji „na pewno przyjmą”, zmyślonych linków, kwot spoza bazy, emotikonów w wersji A, znaczników `[[…]]` |
| Limity | 30 wiadomości/h na sesję, limit długości wiadomości, dzienny limit zapytań do modelu dla całej aplikacji, wygasanie sesji |

Zabezpieczenia oparte na wzorcach nie dają stuprocentowej gwarancji — nowe sformułowania ataków dopisuj do `INJECTION` w `chatbot/intents.py`
i do testów (`tests/test_security_bypass.py`, zakładka **Testy** w panelu).

| Moduł | Rola |
|---|---|
| `chatbot/pipeline.py` | orkiestrator „drogi wiadomości” (szablony, RAG, wiedza ogólna modelu) |
| `chatbot/intents.py` | klasyfikator intencji i encje, wykrywanie prób zmiany roli, filtr tematyczny |
| `chatbot/templates.py`, `seed_templates.py` | szablony odpowiedzi + kontrola aktualności |
| `chatbot/knowledge.py`, `nlp.py`, `chunking.py` | baza wiedzy, wyszukiwanie, import dokumentów |
| `chatbot/llm.py`, `prompts.py` | klient OpenRouter (stream SSE, limit czasu, model zapasowy, embeddingi), składanie promptu A/B |
| `chatbot/guardrails.py` | zabezpieczenia wejścia i wyjścia |
| `chatbot/dialogue.py` | sesja, sloty, limity |
| `chatbot/storage.py` | SQLite: fakty, szablony, prompty, ustawienia, rozmowy, statystyki, audyt |
| `chatbot/auth.py`, `tools.py` | logowanie admina; terminy (rejestracja, wyrejestrowanie), PCC, plik .ics, eksport listy dokumentów |
| `views/`, `admin_panel/`, `app.py` | interfejs Streamlit |

Szczegółowa zgodność z historyjkami, ADR-ami i NFR: **[`docs/ZGODNOSC_Z_WYMAGANIAMI.md`](docs/ZGODNOSC_Z_WYMAGANIAMI.md)**.

---

## Testy

```bash
pip install -r requirements-dev.txt
pytest                 # 267 testów, ok. 15 s, bez klucza API i bez internetu
```

Ścieżka z modelem jest testowana na **prawdziwym kliencie OpenRouter** skierowanym na lokalny, fałszywy serwer
(`tests/fake_openrouter.py`, protokół zgodny z OpenAI): streaming SSE, błędy 401/402/503, limit czasu, model zapasowy, odrzucenie
parametru `reasoning` (kolejno: wyłączone → niskie → pominięte), zabezpieczenia wyjścia, tryb wiedzy ogólnej, embeddingi. Fałszywy serwer możesz też uruchomić ręcznie
(`python tests/fake_openrouter.py 8765` + `OPENROUTER_BASE_URL=http://127.0.0.1:8765/api/v1`), aby oglądać aplikację bez prawdziwego klucza.

---

## Założenia i decyzje do podjęcia

### Przyjęte założenia

| # | Obszar | Co przyjęto |
|---|---|---|
| 1 | Baza wiedzy | Fakty **W1–W7** są „źródłem prawdy” dla szablonów i kalkulatorów. Mają datę ważności **31.12.2026** — panel ostrzega o wygasaniu 30 dni wcześniej. W prompcie A lista zwolnionych z opłaty za pełnomocnictwo jest krótsza niż w W6 (brak dziadków i wnuków) — aplikacja używa W6. |
| 2 | Prompt | Domyślna jest wersja **A** (bazowa). Wersję B i losowy przydział A/B włączysz w panelu (Prompty). |
| 3 | Modele OpenRouter | Nazwy modeli (`nvidia/nemotron-3-ultra-550b-a55b`, `openai/text-embedding-3-small`) zmieniają się w czasie — gdy dostawca je wycofa, zmień je w `.env` lub w panelu. Wywołania są płatne według cennika OpenRouter — pilnuj salda i dziennego limitu zapytań w panelu. Brak modelu embeddingów nie psuje działania (wyszukiwanie przechodzi na leksykalne). |
| 4 | „Pracownia pamięci” `sc2` | `wait 1.5`, `typing`, `rewrite`, `start 20` zinterpretowano jako: wskaźnik „Asystent pisze…”, przeformułowanie zapytania na podstawie slotów i ostatniego tematu oraz okno 20 ostatnich wiadomości. Sztucznego opóźnienia 1,5 s **nie** dodano (pogarszałoby czas odpowiedzi). |
| 5 | Kontakt | Adres z Waszych plików (`rejestracja.pomoc@urzad.example.pl`) jest tymczasowy — zmień go w panelu lub w `.env`. |
| 6 | Zakres | Poza zakresem (wymaga integracji): podgląd wolnych terminów i statusu sprawy na żywo (US_004, US_020 — asystent mówi, że nie ma dostępu) oraz wspólny magazyn sesji (ADR-004, „proponowana”). |

### Wiedza ogólna modelu (nowe) — zmiana względem ADR-002

ADR-002 mówił „odpowiedzi tylko z bazy wiedzy”. Teraz, gdy w bazie nie ma odpowiedzi, a pytanie dotyczy formalności związanych z pojazdem,
asystent korzysta z wiedzy ogólnej modelu. Przyjęto następujące zabezpieczenia:

* odpowiedź jest **wyraźnie oznaczona** jako spoza zatwierdzonej bazy i nie ma przypisanych źródeł z bazy,
* **kwoty i stawki (zł, %) są blokowane** — odpowiedź z modelu nie może ich podać, bo nie da się ich zweryfikować,
* pytania niezwiązane z tematem (kod, wiersze, wiedza ogólna, wycena, OC, spory) dostają „nie mam informacji na ten temat”,
* funkcję da się wyłączyć jednym ustawieniem bez zmiany kodu; ruch jest liczony do dziennego budżetu zapytań.

**Do decyzji zespołu:** czy zaakceptować to odstępstwo od ADR-002 (i zaktualizować ADR), czy ograniczyć funkcję do trybu „podpowiedź dla pracownika”.
Do czasu decyzji wymóg „odpowiedź tylko z bazy” jest spełniony wyłącznie dla ścieżek szablonowych i RAG.

### Do uzupełnienia lub weryfikacji

1. **Treści prawne i opłaty** w W1–W7 przepisano z Waszych plików — **nie zweryfikowano ich z oficjalnymi źródłami**. Przed wdrożeniem warto je sprawdzić i przedłużyć datę ważności.
2. **Termin wyrejestrowania sprzedanego auta** (30 dni od zbycia, 90 dla przedsiębiorców) pochodzi z serwisów urzędowych i poradnikowych,
   a nie z bazy W1–W7 — kalkulator pokazuje to w opisie. Zalecane: dodać go do bazy jako nowy fakt z źródłem (np. art. 79 Prawa o ruchu drogowym)
   i zatwierdzić narzędzia w panelu. Wyrejestrowanie z innych powodów (demontaż, kradzież, wywóz za granicę) nie jest obsługiwane.
3. **Zabezpieczenia przed obejściem** opierają się na wzorcach i prompcie — zalecany jest przegląd (red-teaming) przed publikacją i dopisywanie nowych
   wzorców do `INJECTION` w miarę pojawiania się prób w zakładce „Rozmowy i dziennik”.
4. **Stan sesji** jest w pamięci procesu Streamlit, a limity wiadomości dotyczą sesji — po odświeżeniu strony licznik się zeruje; łączny koszt chroni
   dzienny limit zapytań do modelu.

## Pomysły na dalszy rozwój

* integracja z systemem kolejkowym urzędu i `info-car.pl` (US_004, US_019, US_020),
* analiza opinii 👎 i automatyczne propozycje nowych faktów z pytań bez odpowiedzi,
* wersja mówiona / większa czcionka dla osób starszych, tryb „po prostu powiedz co robić” (jeden następny krok),
* import PDF do bazy wiedzy, harmonogram przeglądu źródeł z powiadomieniem e-mail,
* ewaluacja odpowiedzi modelu drugim modelem (LLM-as-judge) w zakładce Testy.
