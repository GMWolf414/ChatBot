# Asystent rejestracji samochodu — dokumentacja techniczna

Stan na: 2026-12-09 (gałąź `main`, po PR #1–#8). Dokument opisuje, jak działa aplikacja, z czego się składa, jak ją
skonfigurować, uruchomić, przetestować i wdrożyć. Opis dla użytkownika końcowego i założenia projektowe: `README.md`;
zgodność z wymaganiami: `docs/ZGODNOSC_Z_WYMAGANIAMI.md`.

## 1. Przegląd

| | |
|---|---|
| Rodzaj | czat w przeglądarce (Streamlit) + panel administratora, po polsku |
| Cel | formalności po zakupie samochodu w Polsce: dokumenty, opłaty, terminy, PCC-3, akcyza, cło, pełnomocnik, wyrejestrowanie po sprzedaży |
| Model językowy | **OpenRouter** (API zgodne z OpenAI), domyślnie `nvidia/nemotron-3-ultra-550b-a55b` |
| Architektura | hybrydowa (ADR-001): znane intencje → szablony; reszta → wyszukiwanie w bazie wiedzy (RAG) → model → kontrola wyjścia; brak odpowiedzi w bazie → model w trybie wiedzy ogólnej |
| Dane | SQLite (`data/chatbot.db`), jeden plik, bez zewnętrznej bazy |
| Język / środowisko | Python 3.11+ (devcontainer: 3.11; testowane też na 3.12/3.13), Streamlit ≥ 1.50 |
| Wdrożenie | Streamlit Community Cloud z gałęzi `main`; lokalnie `streamlit run app.py` |
| Testy | 267 testów `pytest`, bez internetu i bez prawdziwego klucza (fałszywy serwer OpenRouter) |

### Zależności (`requirements.txt`)
`streamlit>=1.50,<2`, `requests>=2.31,<3`, `python-dotenv>=1.0,<2`, `numpy>=1.26`, `tzdata`.
Dev (`requirements-dev.txt`): `-r requirements.txt`, `pytest>=8`. Brak SDK dostawców modeli — klient OpenRouter to ~340 linii na `requests`.

## 2. Struktura repozytorium

```
app.py                      punkt wejścia: nawigacja (4 strony), CSS dostępności, retencja
views/                      strony Streamlit
  chat.py                   czat (strumieniowanie, szybkie odpowiedzi, ocena 👍/👎, pobranie rozmowy)
  narzedzia.py              lista dokumentów (pobieranie TXT/HTML), kalkulator terminów (rejestracja/wyrejestrowanie), kalkulator PCC-3, .ics
  info.py                   „O asystencie i prywatność”
  admin.py                  logowanie + 7 zakładek panelu
admin_panel/                zakładki panelu: stats, kb_tab, templates_tab, prompts_tab, settings_tab, tests_tab, conversations_tab
chatbot/                    logika bez zależności od UI
  pipeline.py               orkiestrator „drogi wiadomości” (generator zdarzeń)
  llm.py                    klient OpenRouter (stream SSE, embeddingi, ping)
  config.py                 sekrety, ustawienia domyślne (SETTINGS), Runtime
  intents.py, nlp.py        klasyfikacja intencji/encji, normalizacja, TF-IDF, PII, wykrywanie prób obejścia
  guardrails.py             kontrola wejścia i wyjścia
  prompts.py                prompty (RAG, wiedza ogólna), neutralizacja wejścia, historia → wiadomości
  knowledge.py              baza wiedzy, wyszukiwanie leksykalne/semantyczne/hybrydowe
  templates.py, seed_templates.py   silnik szablonów (NLG) + 46 szablonów domyślnych
  dialogue.py               sesja, sloty, wygasanie, limit wiadomości
  tools.py                  terminy, PCC-3, listy kontrolne (TXT/HTML), plik .ics
  storage.py                SQLite: schemat, CRUD, statystyki, audyt, retencja
  auth.py                   hasło administratora (PBKDF2), blokada prób
  services.py               singletony Streamlit (`get_storage`, `get_pipeline`), retencja co godzinę
  chunking.py, evaluation.py   dzielenie tekstu przy imporcie źródeł; ocena zestawu testowego w panelu
data/seed/                  knowledge_base.json (4 źródła, 7 faktów W1–W7), prompts.json (A, B), test_questions.json
docs/zrodla/                materiały wejściowe projektu (persony, backlog, ADR, model chatbota)
scripts/hash_password.py    generator skrótu hasła administratora
tests/                      pytest + tests/fake_openrouter.py
.env.example, run.sh, run.bat, pytest.ini, .devcontainer/
```

## 3. Droga wiadomości (`chatbot/pipeline.py`)

`Pipeline.run(session, text)` jest generatorem zdarzeń `(kind, payload)`:

| zdarzenie | znaczenie |
|---|---|
| `chunk` | fragment tekstu do dopisania (strumieniowanie) |
| `replace` | zastąpienie całego dotychczasowego tekstu (np. po odrzuceniu przez kontrolę wyjścia; `replace ""` czyści ekran przed ponowną próbą) |
| `expired` | sesja wygasła, UI zaczyna nową rozmowę |
| `final` | `Reply` z metadanymi (trasa, źródła, szybkie odpowiedzi, flagi, czasy, model) |

Kolejność kroków:

1. **Wygaśnięcie sesji** → `expired`.
2. **Kontrola wejścia** (`check_input`): puste / za długie (limit `max_input_chars`, domyślnie 1000) / wycięcie danych osobowych.
3. **Limit wiadomości** (`rate_check`): okno przesuwne 60 min, `rate_limit_per_hour` = 30.
4. **Analiza** (`intents.analyze`): intencje specjalne, tematy, encje (sloty), zakres.
5. **Intencje specjalne** (zawsze deterministyczne): `injection`, `is_human`, `handoff`, `greeting`, `thanks`, `bye`, `simplify`.
6. **Decyzja** (`_respond`), zależna od `response_mode`:
   - `templates` — tylko szablony, bez modelu,
   - `hybrid` (domyślny) — jeden znany temat → szablon; kilka tematów albo brak szablonu → RAG + model,
   - `llm` — wszystko na temat idzie do RAG + model.
7. **Pytania nie na temat** (`oos`: ubezpieczenie, wycena, prawo, mechanika; `TASK_REQUEST`: „napisz wiersz/kod…”; brak domeny) → szablon `scope.*`.
8. **RAG** (`_rag`): wyszukanie `top_k` faktów → prompt z faktami → strumień z modelu → `_SentinelGate` → kontrola wyjścia → odpowiedź ze źródłem.
9. **Brak odpowiedzi w bazie** (fakty nie pokrywają pytania, model zwrócił `[[BRAK_W_BAZIE]]` albo napisał „nie mam informacji…”) → **tryb wiedzy ogólnej** (`_general`).
10. Zapis wiadomości, statystyk i historii (próby obejścia nie trafiają do historii przekazywanej modelowi).

### Trasy odpowiedzi (`Reply.route`)

| trasa | źródło odpowiedzi |
|---|---|
| `template` | szablon (także komunikaty „poza zakresem” `scope.*`) |
| `llm` | RAG + model, ze źródłami z bazy |
| `llm_general` | model w trybie wiedzy ogólnej (oznaczona jako spoza bazy) |
| `no_info` | „nie ma tej informacji w bazie” — tylko gdy brak modelu / limit dzienny / wyłączona wiedza ogólna |
| `fallback` | komunikat techniczny (model niedostępny albo odpowiedź odrzucona dwa razy): gov.pl + kontakt |
| `guard` | zablokowane wejście (próba obejścia, limit wiadomości, za długa wiadomość) |
| `system` | powitanie |

### Zasada zakresu tematu
Komunikat „to pytanie wykracza poza zakres” pojawia się **wyłącznie** dla pytań nie na temat. Pytanie o pojazd (`VEHICLE_SCOPE`),
którego nie ma w bazie, zawsze trafia do modelu, a prompt zabrania mu odmowy i znaczników. Pytania „w okolicy tematu”
(`DOMAIN` lub kontynuacja rozmowy) też trafiają do modelu, ale tylko one mogą dostać jego odmowę `[[POZA_ZAKRESEM]]`.

### Tryb wiedzy ogólnej (`_general`)
- Własny prompt (`GENERAL_PROMPT`) w dwóch wariantach: **na temat** („ZAWSZE odpowiedz”, bez znaczników) i **ścisły** (model może odmówić).
- Odpowiedź zaczyna się ostrzeżeniem `GENERAL_NOTICE` („tej informacji nie ma w zatwierdzonej bazie…”), bez źródeł z bazy, z linią „Oficjalne źródło do weryfikacji: gov.pl”.
- Kontrola wyjścia w trybie `money_redact`: zdania z kwotami/stawkami (zł, %) spoza pytania są **usuwane**, reszta zostaje.
- Odrzucona odpowiedź (pusta, wyciek instrukcji, gwarancja, same kwoty) jest **ponawiana raz** z dopiskiem `RETRY_NUDGE`; potem komunikat techniczny (`fallback`).
- Liczy się do dziennego limitu zapytań (`llm_call`). Wyłączane ustawieniem `general_llm_fallback`.

### Protokół znaczników i `_SentinelGate`
Modele sygnalizują: `[[BRAK_W_BAZIE]]` (RAG: baza nie zawiera odpowiedzi) i `[[POZA_ZAKRESEM]]` (wiedza ogólna: pytanie nie na temat).
`_SentinelGate` wstrzymuje pierwsze ~110 znaków strumienia i wykrywa: znacznik na początku odpowiedzi albo zdanie typu „nie mam informacji”
(regex `NON_ANSWER` na tekście po `fold()`). Znacznik w środku normalnej odpowiedzi jest tylko wycinany. Parametr `strip` oznacza znaczniki,
które nigdy nie mają trafić do użytkownika (tryb „na temat”).

### Kontrola odpowiedzi z bazy (RAG)
`check_output(..., numbers="all_redact")`: liczby z jednostkami (zł, %, dni) muszą występować w faktach, w pytaniu lub wynikać z prostego rachunku
(np. termin − dni od zakupu); zdania z innymi liczbami są usuwane. Gdy po usunięciu nic nie zostaje albo odpowiedź narusza zasady → model odpowiada ponownie w trybie ogólnym
(a gdy ten jest wyłączony → komunikat techniczny).

## 4. Klient modelu (`chatbot/llm.py`)

- Punkt końcowy: `POST {base}/chat/completions` (SSE, `stream: true`), `POST {base}/embeddings`. `base` = `OPENROUTER_BASE_URL` albo `https://openrouter.ai/api/v1`.
- Nagłówki: `Authorization: Bearer <klucz>`, `X-Title: Asystent rejestracji samochodu`. Klucz nigdy nie trafia do treści zapytania, bazy ani panelu.
- Role: wewnętrzne `model` → `assistant`; prompt systemowy jako wiadomość `system`.
- **Strumień**: wątek roboczy + kolejka; komentarze SSE (`: OPENROUTER PROCESSING`) są ignorowane; `[DONE]` kończy; błąd w trakcie strumienia (`error` w zdarzeniu) jest klasyfikowany.
- **Limity czasu**: pierwszy token w `llm_timeout_s` (domyślnie 15 s, zakres 3–60), całość w `max(3×timeout, 45 s)`.
- **Powtórzenia i zapasowy model**: do 2 prób na model (przerwa 0,8 s przy 429/5xx), potem `fallback_model`. Bez ponownej próby przy `auth`/`blocked`/po rozpoczęciu strumienia.
- **Rozumowanie** (`REASONING_VARIANTS`): kolejno `reasoning: {enabled:false}` → `{effort:"low"}` → bez parametru; przejście dalej tylko po błędzie 400 zawierającym „reason…”; udany wariant jest zapamiętywany per model.
- **`<think>…</think>`** w treści jest wycinane ze strumienia (`_ThinkFilter`, także rozbite na fragmenty).
- **Błędy → `LLMError.kind`**: 401/403→`auth` (moderacja→`blocked`), 402/429→`quota`, 408/timeout→`timeout`, ≥500/„overloaded”→`server`, 400/404/422→`bad_request`, pusta odpowiedź→`empty`, brak klucza→`no_key`.
- **Embeddingi**: `embed(texts, task_type, model)` (parametr `task_type` ignorowany); przy awarii wyszukiwanie wraca do trybu leksykalnego (bezpiecznik 10 min), użytkownik nie widzi błędu.
- `ping(model)` — test połączenia z panelu (Ustawienia). `get_client()` zwraca `None` bez klucza → tryb awaryjny bez modelu.

## 5. Konfiguracja

### Sekrety i zmienne środowiskowe
Źródła, w kolejności: zmienna środowiskowa / plik `.env` → `st.secrets` (Streamlit Cloud: *Settings → Secrets*; lokalnie `.streamlit/secrets.toml`).
Streamlit eksportuje sekrety najwyższego poziomu także jako zmienne środowiskowe, więc w panelu źródło może być opisane jako „.env / zmienna środowiskowa”.
Nazwy w `st.secrets` są porównywane „luźno” (wielkość liter, znaki inne niż litery/cyfry) także w sekcjach `[tabelach]`; ogólna nazwa (`api_key`, `key`, `token`) działa w sekcji `[openrouter]`.
Wartości-zaślepki z szablonu (`twoj_klucz`, `changeme`, …) są traktowane jak brak.

| Nazwa | Domyślnie | Opis |
|---|---|---|
| `OPENROUTER_API_KEY` | — | klucz API (brak = tryb awaryjny: szablony + najbliższy fakt) |
| `OPENROUTER_MODEL` | `nvidia/nemotron-3-ultra-550b-a55b` | model główny, format `dostawca/model` |
| `OPENROUTER_FALLBACK_MODEL` | `nvidia/nemotron-3-ultra-550b-a55b:free` | model zapasowy |
| `OPENROUTER_EMBEDDING_MODEL` | `openai/text-embedding-3-small` | embeddingi (wyszukiwanie semantyczne) |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | własny adres API (serwer pośredniczący / testowy) |
| `ADMIN_PASSWORD_HASH` | — | skrót PBKDF2 hasła administratora (zalecane; `python scripts/hash_password.py`) |
| `ADMIN_PASSWORD` | — | hasło jawnym tekstem (skrót ma pierwszeństwo); brak obu = panel wyłączony |
| `CONTACT_EMAIL`, `CONTACT_PHONE` | e-mail przykładowy / puste | kontakt pokazywany w odpowiedziach |
| `CHATBOT_DATA_DIR` | `./data` | katalog z bazą SQLite |
| `CHATBOT_NO_DOTENV` | — | tryb testowy: nie czyta `.env` ani sekretów Streamlit (`CHATBOT_TEST_SECRETS` włącza same sekrety) |

Ustawienia modeli zapisane w panelu bez znaku `/` (stare nazwy z czasów Gemini) są ignorowane na rzecz domyślnych.

### Ustawienia w panelu (tabela `settings`, nadpisują domyślne z `chatbot/config.py`)

| Grupa | Klucz | Domyślnie |
|---|---|---|
| Model językowy | `model`, `fallback_model`, `embedding_model` | jak wyżej |
| | `llm_timeout_s` | 15 s |
| | `thinking_headroom` | 1024 tokeny dodane do `max_tokens` |
| Tryb działania | `response_mode` | `hybrid` (`llm`, `templates`) |
| | `general_llm_fallback` | włączone |
| | `prompt_mode` | `A` (`B`, `AB` = losowo na rozmowę, test A/B) |
| | `retrieval_mode` | `auto` (`lexical`, `embeddings`, `hybrid`) |
| | `top_k` | 4 fragmenty |
| | `expired_policy` | `warn` (`block` = nie używaj faktów po dacie ważności) |
| Sesja i limity | `session_idle_min` / `session_max_hours` | 30 min / 4 godz. |
| | `history_messages` | 20 |
| | `rate_limit_per_hour` | 30 wiadomości na sesję |
| | `global_daily_llm_limit` | 3000 zapytań do modelu na dobę (0 = bez limitu) |
| | `max_input_chars` | 1000 |
| | `retention_days` | 30 dni |
| Organizacja | `org_name`, `contact_email`, `contact_phone`, `official_url`, `session_expired_message` | patrz `config.py` |

## 6. Baza wiedzy i wyszukiwanie

- **Fakty** W1–W7 (`data/seed/knowledge_base.json`): dokumenty (PL), właściwy urząd, tablice i opłaty, termin rejestracji, sprowadzenie z UE/spoza UE, pełnomocnik i odbiór dowodu, PCC-3. Każdy ma status (`approved`/…), źródło, datę ważności (seed: 31.12.2026) i wersjonowanie (`fact_versions`). Panel ostrzega o wygasaniu 30 dni wcześniej.
- **Rejestr źródeł** (`sources`): tytuł, link, właściciel, prawa, dane osobowe, ważność, odpowiedzialny. Linki w odpowiedzi modelu muszą pochodzić z rejestru (plus `gov.pl`, `podatki.gov.pl`, `puesc.gov.pl`, `info-car.pl`, `isap.sejm.gov.pl`, `e-urzad.gov.pl`).
- **Wyszukiwanie** (`KnowledgeBase.search`): leksykalne = TF-IDF z n-gramów znakowych (3–4) po normalizacji polskich znaków; semantyczne = embeddingi w tabeli `embeddings` (cosinus, `numpy`); `hybrid` = 0,5·leksykalne + 0,5·semantyczne. `auto` = hybrydowe, gdy jest klucz.
- **Bramka „czy baza dotyczy pytania”** (`_grounded`): pokrycie istotnych słów pytania (≥ 30 %) w trzech najlepszych fragmentach; poniżej → tryb wiedzy ogólnej.
- **Import źródeł**: `chunking.py` (czyszczenie, dzielenie po akapitach/zdaniach z nakładką) i zakładka „Baza wiedzy”.
- **Szablony** (`templates`, 46 domyślnych w `seed_templates.py`): wersje A i B, powiązanie z faktami; szablon jest używany tylko gdy jest włączony, fakty są zatwierdzone, nie zmieniły się od zatwierdzenia i (przy `block`) nie wygasły — inaczej obsługuje RAG.

## 7. Intencje, encje i dialog

- **Tematy** (`intents.TOPICS`, wagi wyrażeń regularnych, próg 1,5): `documents, fees, deadline, office, appointment, pcc, plates, proxy, pickup, status, reminder, translation, excise, customs, inspection, import`. Pytania o wtórniki, zabytki, sprzedaż i wyrejestrowanie (`OFF_TEMPLATE`, `SALE_DEREG`) nie dostają szablonów rejestracji zakupionego auta — idą do bazy/modelu.
- **Pytania spoza zakresu** (`OOS`): `insurance, valuation, legal, mechanics` + `TASK_REQUEST`.
- **Sloty** (`dialogue.SLOT_KEYS`): `origin` (pl / ue / non_ue / import), `seller` (private / company), `price`, `purchase_date`. Sloty żyją tylko w sesji; po wygaśnięciu nic nie jest przenoszone (ADR-003).
- **Prompt systemowy** wersji A i B (temperatura 0,2 / 0,3, `max_tokens` 450) edytowalne w panelu; do promptu RAG dodawane są: fakty, sloty, dzisiejsza data, zasady techniczne (`HARDENING`).
- **Narzędzia** (`tools.py`): termin rejestracji 30 dni (przedsiębiorcy 90), wyrejestrowanie po zbyciu 30 dni (90 dla przedsiębiorcy — do potwierdzenia w urzędzie), PCC-3 2 % powyżej 1000 zł w 14 dni; oceny terminu („stres”), listy kontrolne TXT/HTML, plik `.ics` z przypomnieniami.

## 8. Zabezpieczenia

| Obszar | Mechanizm |
|---|---|
| Dane osobowe | wycinane przed zapisem i wysłaniem do modelu: PESEL (z sumą kontrolną), e-mail, IBAN/konto, VIN, dowód osobisty, telefon |
| Wstrzykiwanie poleceń | `looks_like_injection`: normalizacja `fold()` (znaki niewidoczne, zamienniki Unicode), usuwanie odstępów, „leet”, dopasowanie rozmyte; odpowiedź szablonem `injection`, wiadomość nie trafia do historii |
| Wejście w prompcie | `neutralize()` + `wrap_user()` — treść użytkownika w znacznikach `<pytanie_uzytkownika>`, traktowana wyłącznie jako pytanie |
| Wyciek instrukcji | znaczniki nagłówków promptu + n-gram 8 słów z promptów (`leaks_secret`, `secret_texts`) |
| Fałszywe alarmy „wycieku” | kontakt i adres urzędowy, które prompt każe podać, są w `secret_texts()` zamaskowane (`zzkontaktzz`, `zzadreszz`); w trybie `redact=True` (tryb ogólny i RAG) usuwane są tylko pojedyncze zdania naruszające reguły, a nie cała odpowiedź |
| Zmyślone liczby i linki | kontrola liczb, domen i emotikonów (wersja A: bez emoji), brak gwarancji „na pewno przyjmą” |
| Nadużycia kosztowe | limit wiadomości/godz., dzienny limit zapytań do modelu, limit długości wiadomości, limit czasu |
| Panel | PBKDF2-SHA256 (240 000 iteracji), porównanie w stałym czasie, blokada po 5 nieudanych próbach w 10 min (globalnie, w bazie), opóźnienie 1 s, wygaśnięcie sesji po 20 min, dziennik audytu |
| Sekrety | wyłącznie `.env` / środowisko / `st.secrets`; panel pokazuje tylko nazwy i długość klucza, nigdy wartości |
| Retencja | rozmowy starsze niż `retention_days` usuwane automatycznie (co najwyżej raz na godzinę) |

## 9. Baza danych (SQLite, `data/chatbot.db`)

Tabele: `settings`, `sources`, `facts`, `fact_versions`, `embeddings`, `templates`, `prompts`, `test_cases`, `conversations`, `messages`
(trasa, intencja, flagi, czasy `t_first_ms`/`t_total_ms`, model, wersja promptu), `feedback`, `stats_daily` (liczniki dzienne: `intent`, `route`, `event`),
`audit`, `auth_attempts`. Indeksy na `messages(conv_id, ts)`, `conversations(started_at)`, `feedback(message_id)`. Seed ładowany przy pustej bazie (`seed_if_empty`).
Statystyki zdarzeń m.in.: `llm_call`, `unanswered`, `handoff_offered`, `output_guard_blocked`, `injection_blocked`, `rate_limited`, `daily_cap_reached`, `llm_error_<rodzaj>`, `model_off_topic`, `general_*`.

## 10. Panel administratora (7 zakładek)

Statystyki (P95/P99 czasu pierwszych słów vs NFR ≤ 3 s, trasy, tematy, zużycie limitu dziennego) · Baza wiedzy (fakty, źródła, import, embeddingi, test wyszukiwania) · Szablony ·
Prompty (A/B, test) · Ustawienia (stan połączenia z OpenRouter, diagnostyka sekretów, przycisk testu, parametry) · Testy (zestaw pytań typów 0–4, ocena heurystyczna `evaluation.py`) · Rozmowy i dziennik (podgląd, usuwanie, audyt).

## 11. Uruchomienie, testy, wdrożenie

```bash
# lokalnie
cp .env.example .env            # uzupełnij OPENROUTER_API_KEY i ADMIN_PASSWORD_HASH
pip install -r requirements.txt
streamlit run app.py            # albo ./run.sh (Linux/macOS), run.bat (Windows)

# testy
pip install -r requirements-dev.txt
pytest                          # 267 testów, ok. 20 s, bez internetu
python tests/fake_openrouter.py 8765   # ręcznie: fałszywy serwer + OPENROUTER_BASE_URL=http://127.0.0.1:8765/api/v1
```

Testy są hermetyczne (`CHATBOT_NO_DOTENV=1`, tymczasowa baza). `tests/fake_openrouter.py` mówi protokołem OpenAI (SSE, embeddingi) i steruje zachowaniem
znacznikami w pytaniu: `__TIMEOUT__ __503__ __503ALL__ __401__ __402__ __MIDERR__ __HALLUC__ __LEAK__ __EMOJI__ __LINK__ __NOKB__ __PLAINNO__ __OFFTOPIC__ __REFUSE__ __RETRY__ __MONEYMIX__ __THINK__ __STRAY__`.
Rozkład: `test_llm_path` (28), `test_general_fallback` (24), `test_pipeline_templates` (16), `test_nlp_intents` (15), `test_storage_tools_auth` (13),
`test_security_bypass` (10), `test_secrets` (8), `test_narzedzia_view` (5, AppTest Streamlit) — plus przypadki sparametryzowane.

**Streamlit Community Cloud**: wdrożenie z `main`; w *Settings → Secrets* wpisz `OPENROUTER_API_KEY = "…"` i `ADMIN_PASSWORD_HASH = "…"`; po zmianie sekretów *Reboot app*.
Diagnostyka: panel → Ustawienia → „Diagnostyka kluczy”.

**Diagnostyka odpowiedzi**: strona „O asystencie” pokazuje `Wersja aplikacji` (krótki SHA z `chatbot/version.py`). Po dopisaniu `?debug=1` do adresu pod każdą odpowiedzią widać linię `[debug] trasa=… · flagi=… · model=… · wersja=…`, a przy wyjątku w interfejsie — jego typ i treść (komunikat dla użytkownika jest wtedy taki sam jak przy awarii modelu, więc bez tej linii nie da się ich odróżnić). Aplikacja na Streamlit Cloud usypia się po bezczynności — pierwszy test wymaga kliknięcia „Yes, get this app back up!”.

## 12. Ograniczenia i uwagi operacyjne

- **Trwałość danych**: na Streamlit Cloud system plików jest nietrwały — rozmowy, statystyki i zmiany z panelu (ustawienia, fakty, szablony) w `data/chatbot.db` mogą zniknąć po restarcie/wdrożeniu. Do pracy produkcyjnej potrzebny jest trwały wolumen lub zewnętrzna baza.
- W repozytorium jest śledzony plik `data/chatbot.db` i katalogi `__pycache__/` mimo wpisów w `.gitignore` — warto je usunąć z indeksu (`git rm --cached`), by nie nadpisywać bazy przy wdrożeniach.
- **Koszty**: każde zapytanie do modelu jest płatne wg cennika OpenRouter (konto musi mieć środki; błąd 402 → `quota` → model zapasowy). Pilnuj salda i `global_daily_llm_limit`.
- **Model „myślący”**: gdy dostawca wymusza rozumowanie, pierwsze słowa mogą przekroczyć limit 15 s; pomaga `thinking_headroom` i model zapasowy.
- **Identyfikator `:free`** modelu zapasowego nie został zweryfikowany na żywym API — jeśli nie istnieje, zapasowy nie zadziała (zmień w panelu lub `OPENROUTER_FALLBACK_MODEL`).
- Ścieżka z prawdziwym OpenRouterem była testowana tylko na fałszywym serwerze; po wdrożeniu użyj *Ustawienia → Testuj połączenie z OpenRouter*.
- Kontrola wyjścia w trybie ogólnym usuwa kwoty i stawki, ale terminy w dniach są dozwolone (aplikacja dopisuje zalecenie weryfikacji); wiedza ogólna modelu może być niepełna lub nieaktualna — stąd stałe oznaczenie „spoza bazy”.
- Odpowiedzi mają charakter pomocniczy; ostateczne wymagania potwierdza wydział komunikacji.
