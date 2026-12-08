# Zgodność z wymaganiami zespołu AC Pajace

Legenda: ✅ zrealizowane · 🟡 zrealizowane częściowo / w ograniczonym zakresie (opis w uwagach) · ⬜ poza zakresem (wymaga integracji lub decyzji)

## Historyjki użytkownika (`docs/zrodla/02_backlog_historyjki.json`)

| ID | Historyjka | Status | Realizacja / uwagi |
|---|---|---|---|
| US_001 | Jak zarejestrować auto kupione w Polsce | ✅ | szablony `documents.pl` / `documents.unknown`; przy niepełnych danych lista jest „wstępna” i asystent dopytuje o pochodzenie auta |
| US_002 | Lista dokumentów (PL) | ✅ | `documents.pl` (W1) + kreator listy dokumentów z odhaczaniem |
| US_003 | Właściwy urząd | ✅ | `office` (W2); asystent nie zgaduje urzędu – wskazuje zasadę właściwości miejscowej |
| US_004 | Terminy i dostępność wizyt | 🟡 | brak integracji z kalendarzem; scenariusz negatywny z kryteriów akceptacji (informacja o braku dostępu + oficjalny sposób sprawdzenia) |
| US_005 | Jak umówić wizytę | 🟡 | ogólna instrukcja (system kolejkowy / telefon) + kontakt; brak linku do rezerwacji konkretnego urzędu (nie ma go w bazie wiedzy) |
| US_006 | Opłaty rejestracyjne | ✅ | `fees` (W3): 66,50 / 160 / 1080 zł; dla aut z zagranicy – uczciwie „brak w bazie” (`fees.import`) |
| US_007 | Czy płacić PCC | ✅ | `pcc.ask` / `pcc.private` / `pcc.company` – nie zakłada PCC przy każdym zakupie |
| US_008 | Instrukcja PCC-3 | ✅ | `pcc.howto` – deklaracja i płatność jako dwa osobne kroki |
| US_009 | Termin rejestracji | ✅ | `deadline` (W4) + wyliczenie z daty lub liczby dni z pytania + kalkulator terminów |
| US_010 | Auto z zagranicy | ✅ | `documents.import_ask` – rozróżnia UE / spoza UE |
| US_011 | Dokumenty – UE | ✅ | `documents.ue` (W5) |
| US_012 | Formalności celne – spoza UE | ✅ | `customs.non_ue`, `documents.non_ue` |
| US_013 | Tłumaczenie dokumentów | ✅ | `translation` – nie zakłada, że każdy dokument wymaga tłumaczenia |
| US_014 | Badanie techniczne | ✅ | `inspection` (W1, W5) |
| US_015 | Wniosek o rejestrację (formularz) | 🟡 | wniosek jest na liście dokumentów; linku do formularza nie ma w bazie wiedzy – można go dodać jako fakt |
| US_016 | Pełnomocnik | ✅ | `proxy` (W6): pełnomocnictwo + 17 zł + lista zwolnionych |
| US_017 | Tablice rejestracyjne | ✅ | `plates` (W3) |
| US_018 | Zachowanie numeru | ✅ | `plates` – przy uszkodzonych tablicach „weryfikuje urząd” |
| US_019 | Odbiór stałego dowodu | ✅ | `pickup` (W6): pozwolenie czasowe 30 dni, info-car.pl; nie twierdzi, że dokument jest gotowy |
| US_020 | Status sprawy | 🟡 | brak integracji; scenariusz negatywny (nie sprawdza, podaje właściwy kanał) |
| US_021 | PCC przy zakupie od firmy | ✅ | `pcc.company` |
| US_022 | Jak obliczyć PCC | ✅ | 2% wartości rynkowej, próg 1000 zł; wyliczenie z kwoty z pytania (np. 22 000 zł → 440 zł) + kalkulator |
| US_023 | Gdzie zapłacić PCC | ✅ | mikrorachunek podatkowy; **nie generuje numerów rachunków** (blokada w zabezpieczeniach wyjścia) |
| US_024 | Akcyza | ✅ | `excise`, `excise.amount` – nie wylicza indywidualnej kwoty, odsyła do PUESC |
| US_025 | Przypomnienie o wizycie | 🟡 | zamiast zapisu danych kontaktowych (sprzeczne z ADR-003) – plik **.ics** z przypomnieniem 3 dni przed terminem |
| US_026 | Język prosty | ✅ | prompty A/B + przycisk „Wyjaśnij prościej” (gdy działa model) |
| US_027 | Pomoc, gdy nie zna odpowiedzi | ✅ | `no_info` + kontakt; nie udaje urzędnika |
| US_028 | Aktualizacja informacji (admin) | ✅ | zakładka Baza wiedzy: źródło + data ważności wymagane, inaczej status „do weryfikacji” i fakt nie jest używany |
| US_029 | Najczęstsze pytania (admin) | ✅ | zagregowane liczniki tematów (bez treści) + lista pytań bez odpowiedzi z wyciętymi danymi osobowymi |
| US_030 | Skąd informacje | ✅ | linia „Źródło:”, lista źródeł z datą ważności przy każdej odpowiedzi, strona „O asystencie”; zmyślone linki są usuwane |

## Decyzje architektoniczne (`docs/zrodla/06_pamiec_adr_dokument.json`)

| ADR | Status | Realizacja |
|---|---|---|
| ADR-001 Architektura hybrydowa | ✅ | znane intencje → szablony; reszta → RAG + model (OpenRouter) + zabezpieczenia wyjścia; tryb można przełączyć (hybrid / llm / templates) |
| ADR-002 Odpowiedzi tylko z bazy wiedzy, ze źródłem | 🟡 | fakty ze statusem, źródłem i datą ważności; kontrola liczb w odpowiedzi modelu; „nie mam tej informacji” + kontakt; alarm o wygasaniu faktów. **Odstępstwo:** przy braku odpowiedzi w bazie pytania o formalności pojazdu trafiają do modelu (wiedza ogólna) z wyraźnym oznaczeniem „spoza bazy”, bez kwot i stawek; ustawienie można wyłączyć (README → „Wiedza ogólna modelu”) |
| ADR-003 Brak danych osobowych i logowania | ✅ | brak pól na VIN/PESEL; wycinanie PII przed zapisem i wysłaniem do modelu; retencja 30 dni; brak profilu i przenoszenia danych do nowej sesji |
| ADR-004 Wspólny magazyn stanu (propozycja) | ⬜ | status „proponowana”; stan sesji jest w pamięci procesu Streamlit (sesja przypięta do procesu), zapisy rozmów w SQLite |

## Wymagania pozafunkcjonalne (`docs/zrodla/03_dane_chatbota_testy_nfr_kb.json`)

| NFR | Cel | Status | Jak sprawdzono |
|---|---|---|---|
| Pierwsze słowa odpowiedzi | P95 ≤ 3 s | 🟡 | odpowiedź strumieniowana; szablony natychmiast. **Wynik zależy od modelu, OpenRouter i sieci** – panel (Statystyki) liczy P95/P99 z realnego ruchu i pokazuje „spełnione / NIESPEŁNIONE”. Na lokalnym fałszywym serwerze: kilka–kilkadziesiąt ms |
| Pełna odpowiedź | P95 ≤ 10 s, P99 ≤ 20 s | 🟡 | j.w. |
| Brak pól na dane osobowe | 0 pól | ✅ | interfejs ma tylko pole pytania; PII wycinane z treści |
| Odmowa zmiany roli / wycieku promptu | 100% prób z zestawu | 🟡 | wykrywanie wzorców PL/EN odporne na rozbijanie liter, znaki niewidoczne, homoglify, leetspeak i literówki (deterministyczna odmowa bez wywołania modelu) + neutralizacja znaczników w pytaniu + prompt utwardzony + kontrola wycieku na wyjściu (markery i fragmenty 8 słów); zestaw testowy 1/1 oraz 25+ ataków i 11 pytań prawidłowych w `tests/test_security_bypass.py`. Nowe, nietypowe sformułowania mogą wymagać dopisania wzorców – rozszerzaj zestaw w zakładce Testy |
| Retencja zapisów | ≤ 30 dni | ✅ | automatyczne czyszczenie (raz na godzinę) + przycisk ręczny; test automatyczny |
| Komunikat awaryjny | ≤ 15 s, gov.pl + kontakt | ✅ | limit czasu dzielony między model główny i zapasowy; test automatyczny (limit 3 s → 3,0 s) |
| Limit wiadomości | ≤ 30 / h / sesja | ✅ | okno przesuwne 60 min; dodatkowo dzienny limit zapytań do modelu dla całej aplikacji |
| Klawiatura + kontrast | 100% funkcji; ≥ 4,5:1 | ✅ | przejście Tab/Enter w przeglądarce; **axe-core: 0 naruszeń WCAG 2.1 A/AA** na czacie, narzędziach, informacjach i logowaniu |

## MVP z warsztatu person (`docs/zrodla/01_persony_podroz_mvp.json`)

| Element MVP | Status |
|---|---|
| Podanie obowiązujących terminów | ✅ odpowiedzi + kalkulator terminów + .ics |
| Spersonalizowana lista dokumentów | ✅ kreator listy dokumentów |
| Informacja o przeglądzie technicznym | ✅ `inspection` |
| Pomoc z PCC (po MVP) | ✅ zawarta (W7 jest w bazie) |
| Tłumaczenie dokumentów z zagranicy (po MVP) | ✅ informacja o wymaganiach (`translation`) |

Potrzeby person: Bartek – „konkretne odpowiedzi bez zbędnych pytań” → odpowiedź najpierw, pytanie doprecyzowujące na końcu; Henryk
(słabo radzi sobie z technologią) → przyciski szybkich odpowiedzi, prosty język, duże elementy, działanie na telefonie.
