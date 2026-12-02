# Asystent rejestracji samochodu — AC Pajace

Chatbot w **Streamlit** z modelem **Google Gemini**, który pomaga właścicielom aut w formalnościach po zakupie:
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
* `GEMINI_API_KEY=` — klucz z <https://aistudio.google.com/apikey>,
* `ADMIN_PASSWORD_HASH=` (zalecane, patrz niżej) **albo** `ADMIN_PASSWORD=` — hasło do panelu administratora.

Plik `.env` jest w `.gitignore` — **nie trafi do repozytorium**. W repozytorium jest tylko `.env.example` (bez sekretów).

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

> Bez klucza Gemini aplikacja działa w trybie awaryjnym (gotowe odpowiedzi z szablonów + najbliższa zatwierdzona informacja), więc
> można ją obejrzeć od razu. Połączenie z Gemini sprawdzisz przyciskiem **Ustawienia → Testuj połączenie z Gemini**.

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
| `GEMINI_API_KEY` | klucz API Gemini (puste = tryb bez modelu) |
| `GEMINI_MODEL` | domyślnie `gemini-flash-latest` (alias aktualnego modelu Flash); można wpisać konkretną wersję, np. `gemini-2.5-flash` |
| `GEMINI_FALLBACK_MODEL` | model zapasowy, gdy główny zwróci błąd |
| `GEMINI_EMBEDDING_MODEL` | domyślnie `gemini-embedding-001` (wyszukiwanie semantyczne; przy awarii automatycznie wyszukiwanie leksykalne) |
| `GEMINI_BASE_URL` | opcjonalny własny adres API (np. serwer pośredniczący / testowy) |
| `ADMIN_PASSWORD_HASH` / `ADMIN_PASSWORD` | hasło do panelu (skrót ma pierwszeństwo) |
| `CONTACT_EMAIL`, `CONTACT_PHONE` | kontakt do pracownika (da się też zmienić w panelu) |
| `CHATBOT_DATA_DIR` | katalog bazy SQLite (domyślnie `./data`) |

Na Streamlit Community Cloud te same nazwy ustaw w **Secrets** (aplikacja czyta je ze `st.secrets`). Uwaga: tam system plików jest
nietrwały — rozmowy i zmiany z panelu zniknęłyby po restarcie; do produkcji użyj hostingu z trwałym wolumenem na `data/`.

---

## Co potrafi

**Czat** (`views/chat.py`)
* odpowiedzi tylko z zatwierdzonej bazy wiedzy, z **linią „Źródło:”**, rozwijaną listą źródeł (nazwa, link, data ważności) i oceną 👍/👎,
* przyciski szybkich odpowiedzi (dla osób, które nie lubią pisać) i pytania doprecyzowujące („z UE czy spoza UE?”),
* pamięć rozmowy: rodzaj sprawy (kraj pochodzenia, sprzedawca, cena, data zakupu) + ostatnie 20 wiadomości,
* sesja wygasa po 30 min bezczynności (max 4 h) — komunikat z Waszego pliku; po wygaśnięciu **nic nie jest przenoszone** (ADR-003),
* informacja o AI (art. 50 AI Act), przekazanie człowiekowi (kontakt), pobranie zapisu rozmowy,
* PESEL/VIN/e-mail/telefon wpisane w treści są **wycinane przed zapisem i przed wysłaniem do modelu**.

**Terminy i dokumenty** (`views/narzedzia.py`) — bez modelu, bez danych osobowych
* **kreator listy dokumentów** (kraj pochodzenia, sprzedawca, pełnomocnik, tablice) z odhaczaniem i wydrukiem,
* **kalkulator terminów** (30/90 dni rejestracja, 14 dni PCC-3) + plik **.ics** z przypomnieniem 3 dni wcześniej
  (realizacja „przypomnień” US_025 bez zbierania danych kontaktowych),
* **kalkulator PCC-3** (2% wartości rynkowej, próg 1000 zł).

**Panel administratora** (`views/admin.py`, po haśle z `.env`)

| Zakładka | Do czego |
|---|---|
| Statystyki | ruch, najczęstsze tematy (US_029), źródła odpowiedzi, **rozliczenie NFR** (P95/P99), **test A/B promptów**, pytania bez odpowiedzi, alarm o wygasających faktach |
| Baza wiedzy | fakty W1–W7 (dodawanie, edycja, **historia i przywracanie**, archiwizacja), rejestr źródeł, **import dokumentu** (czyszczenie + dzielenie: akapity / 40 słów / nakładka 8), indeks wektorowy i test wyszukiwania, eksport/import JSON |
| Szablony | edycja szablonów odpowiedzi A/B; **szablon z nieaktualnym faktem jest automatycznie wyłączany**, dopóki go nie zatwierdzisz |
| Prompty | edycja promptów A i B, temperatura, budżet tokenów, przydział A / B / losowo, podgląd złożonego promptu |
| Ustawienia | model, limity (15 s, 30 wiad./h, dzienny budżet zapytań), retencja, kontakt, **test połączenia z Gemini** (klucza nigdy nie pokazuje) |
| Testy | 25 pytań z Pracowni danych (typy 0–4) + własne; automatyczna ocena; CSV |
| Rozmowy i dziennik | zanonimizowane zapisy, usuwanie, retencja 30 dni, eksport CSV, **dziennik zmian** administratora |

---

## Architektura (hybrydowa — `docs/zrodla/05_model_chatbota.json`)

```
Użytkownik → Streamlit → zabezpieczenia wejścia (długość, PII, limit wiadomości)
          → przygotowanie tekstu (normalizacja, literówki, slang)
          → klasyfikator intencji + encje (kraj, sprzedawca, kwota, data)
          → zarządzanie dialogiem (sloty, pytania doprecyzowujące, wygasanie sesji)
              ├─ znana intencja ──→ szablony odpowiedzi (NLG)            ← bez kosztów, przewidywalnie
              └─ pozostałe ───────→ wyszukiwanie w bazie wiedzy (leksykalne + embeddingi)
                                   → Gemini (strumieniowanie) → zabezpieczenia wyjścia
          → odpowiedź + źródła  (brak odpowiedzi / awaria → komunikat z gov.pl i kontaktem)
```

Zabezpieczenia wyjścia (ADR-002): kwoty, stawki i terminy w odpowiedzi modelu muszą występować w bazie wiedzy lub w pytaniu
(inaczej odpowiedź jest zastępowana komunikatem „brak informacji” + kontakt), blokada wycieku promptu, gwarancji „na pewno przyjmą”,
zmyślonych linków i emotikonów w wersji A.

| Moduł | Rola |
|---|---|
| `chatbot/pipeline.py` | orkiestrator „drogi wiadomości” |
| `chatbot/intents.py` | klasyfikator intencji i encje, wykrywanie prób zmiany roli |
| `chatbot/templates.py`, `seed_templates.py` | szablony odpowiedzi + kontrola aktualności |
| `chatbot/knowledge.py`, `nlp.py`, `chunking.py` | baza wiedzy, wyszukiwanie, import dokumentów |
| `chatbot/llm.py`, `prompts.py` | klient Gemini (stream, limit czasu, model zapasowy), składanie promptu A/B |
| `chatbot/guardrails.py` | zabezpieczenia wejścia i wyjścia |
| `chatbot/dialogue.py` | sesja, sloty, limity |
| `chatbot/storage.py` | SQLite: fakty, szablony, prompty, ustawienia, rozmowy, statystyki, audyt |
| `chatbot/auth.py`, `tools.py` | logowanie admina; terminy, PCC, plik .ics |
| `views/`, `admin_panel/`, `app.py` | interfejs Streamlit |

Szczegółowa zgodność z historyjkami, ADR-ami i NFR: **[`docs/ZGODNOSC_Z_WYMAGANIAMI.md`](docs/ZGODNOSC_Z_WYMAGANIAMI.md)**.

---

## Testy

```bash
pip install -r requirements-dev.txt
pytest                 # 136 testów, ok. 12 s, bez klucza API i bez internetu
```

Ścieżka z Gemini jest testowana na **prawdziwym SDK `google-genai`** skierowanym na lokalny, fałszywy serwer
(`tests/fake_gemini.py`, protokół REST Gemini): streaming SSE, błędy 401/503, limit czasu, model zapasowy, odrzucenie
konfiguracji „myślenia”, zabezpieczenia wyjścia, embeddingi. Fałszywy serwer możesz też uruchomić ręcznie
(`python tests/fake_gemini.py 8765` + `GEMINI_BASE_URL=http://127.0.0.1:8765`), aby oglądać aplikację bez prawdziwego klucza.

---

## Założenia i rzeczy do Waszej decyzji

1. **Baza wiedzy W1–W7 jest „źródłem prawdy”** i ma datę ważności **31.12.2026** — panel ostrzega o wygasaniu (30 dni wcześniej).
   Treści prawne/opłaty przepisano z Waszych plików i **nie zweryfikowano ich z oficjalnymi źródłami**. W prompcie A lista zwolnionych z opłaty
   za pełnomocnictwo jest krótsza niż w W6 (brak dziadków i wnuków) — aplikacja używa W6.
2. **Domyślna wersja promptu: A** (bazowa). Wersję B i losowy przydział A/B włączysz w panelu (Prompty).
3. **Nazwy modeli Gemini** (`gemini-flash-latest`, `gemini-embedding-001`) zmieniają się w czasie — jeśli Google je wycofa, zmień je w `.env`
   lub w panelu. Brak modelu embeddingów nie psuje działania (wyszukiwanie przechodzi na leksykalne).
4. Parametry „Pracowni pamięci” `sc2` (`wait 1.5`, `typing`, `rewrite`, `start 20`) zinterpretowano jako: wskaźnik „Asystent pisze…”,
   przeformułowanie zapytania do wyszukiwania na podstawie slotów i ostatniego tematu oraz okno 20 ostatnich wiadomości.
   Sztucznego opóźnienia 1,5 s **nie** dodano (pogarszałoby czas odpowiedzi).
5. Kontakt do pracownika to adres z Waszych plików (`rejestracja.pomoc@urzad.example.pl`) — zmień go w panelu / `.env`.
6. Nie zaimplementowano (poza zakresem lub wymaga integracji): podgląd wolnych terminów wizyt i statusu sprawy na żywo (US_004, US_020 — asystent
   uczciwie mówi, że nie ma dostępu), wspólny magazyn sesji (ADR-004, „proponowana” — Streamlit trzyma sesję w jednym procesie).

## Pomysły na dalszy rozwój

* integracja z systemem kolejkowym urzędu i `info-car.pl` (US_004, US_019, US_020),
* analiza opinii 👎 i automatyczne propozycje nowych faktów z pytań bez odpowiedzi,
* wersja mówiona / większa czcionka dla osób starszych, tryb „po prostu powiedz co robić” (jeden następny krok),
* import PDF do bazy wiedzy, harmonogram przeglądu źródeł z powiadomieniem e-mail,
* ewaluacja odpowiedzi modelu drugim modelem (LLM-as-judge) w zakładce Testy.
