"""Domyślne szablony odpowiedzi (NLG) dla znanych intencji – ścieżka „szablony” z ADR-001.

Treść pochodzi wyłącznie z zatwierdzonych faktów W1–W7 (kwoty i terminy przepisane dokładnie – zasada 3
z promptu) oraz z reguł z promptu systemowego (np. brak podglądu do kalendarza wizyt).
Szablony można edytować w panelu administratora. Gdy powiązany fakt się zmieni, szablon jest oznaczany
jako nieaktualny i do czasu zatwierdzenia pytanie obsługuje ścieżka RAG + model.

Pola: a = wersja promptu A (formalna, bezosobowa), b = wersja B (przystępna, „my”; puste = jak A).
Zmienne: {zrodlo} {kontakt} {url_urzad} {zakres} {pcc_linia} {ocena_terminu} {ocena_stres} {pcc_stres} {korekta}
         {opis} {typy} {limit} {minuty} {pcc_wstep}
"""

BASE_DOCS = """- wniosek o rejestrację,
- dowód własności pojazdu (umowa kupna-sprzedaży lub faktura),
- dotychczasowy dowód rejestracyjny z ważnym badaniem technicznym,
- tablice rejestracyjne,
- dokument tożsamości,
- potwierdzenie wniesienia opłat,
- ważna polisa OC."""

TEMPLATES: dict[str, dict] = {
    # ------------------------------------------------------------------ rozmowa
    "welcome": {
        "title": "Powitanie (początek rozmowy)",
        "a": ("Dzień dobry. To Asystent rejestracji samochodu — program oparty na sztucznej inteligencji, a nie urzędnik.\n\n"
              "**W czym pomaga:** dokumenty, opłaty i tablice, terminy, właściwy urząd, rejestracja przez pełnomocnika, odbiór dowodu, "
              "podatek PCC-3 i akcyza (auto kupione w Polsce albo sprowadzone z zagranicy).\n\n"
              "**W czym nie pomaga:** wycena pojazdów, spory ze sprzedawcą, polisy OC, składanie wniosków i opłat w imieniu użytkownika.\n\n"
              "Nie podawaj w czacie numeru VIN, numeru PESEL ani innych danych osobowych — nie są potrzebne do odpowiedzi. "
              "Wybierz temat poniżej albo napisz pytanie."),
        "b": ("Dzień dobry! W czym możemy pomóc przy rejestracji auta?\n\n"
              "Jesteśmy Twoim Asystentem Rejestracji Samochodu — programem opartym na sztucznej inteligencji, a nie urzędnikiem. "
              "Pomagamy w: dokumentach, opłatach, terminach, wyborze urzędu, pełnomocnictwach, odbiorze dowodu oraz podatku PCC-3 i akcyzie "
              "(auto z Polski albo z zagranicy).\n\n"
              "Nie zajmujemy się wyceną aut, sporami ze sprzedawcą ani polisami OC. Nie podawaj w czacie numeru VIN, PESEL ani innych "
              "danych osobowych. Wybierz temat poniżej albo napisz pytanie."),
        "facts": [],
    },
    "greeting": {
        "title": "Powitanie w trakcie rozmowy",
        "a": "Dzień dobry. W czym pomóc? Wybierz temat poniżej albo napisz pytanie.",
        "b": "Dzień dobry! W czym możemy pomóc przy rejestracji auta? Wybierz temat poniżej albo napisz pytanie.",
        "facts": [],
    },
    "thanks": {
        "title": "Podziękowanie",
        "a": "Nie ma za co. Przy kolejnych pytaniach o rejestrację, podatek PCC-3 lub akcyzę Asystent jest do dyspozycji.",
        "b": "Nie ma za co! Przy kolejnych pytaniach jesteśmy do dyspozycji.",
        "facts": [],
    },
    "bye": {
        "title": "Pożegnanie",
        "a": "Do widzenia. Przypominamy o terminach: **30 dni** na wniosek o rejestrację i **14 dni** na deklarację PCC-3 (zakup od osoby prywatnej).\n\n{zrodlo}",
        "b": "Do widzenia! Pamiętaj o terminach: **30 dni** na wniosek o rejestrację i **14 dni** na deklarację PCC-3 (zakup od osoby prywatnej).\n\n{zrodlo}",
        "facts": ["W4", "W7"],
    },
    "is_human": {
        "title": "Czy rozmawiam z człowiekiem? (informacja o AI – AI Act art. 50)",
        "a": ("Nie — to Asystent rejestracji samochodu, program oparty na sztucznej inteligencji, a nie urzędnik. "
              "Z pracownikiem wydziału komunikacji można skontaktować się tutaj: {kontakt}."),
        "b": ("Nie — jesteśmy programem opartym na sztucznej inteligencji (Twoim Asystentem Rejestracji Samochodu), a nie urzędnikiem. "
              "Kontakt do pracownika: {kontakt}."),
        "facts": [],
    },
    "handoff": {
        "title": "Przekazanie człowiekowi (kontakt)",
        "a": ("Kontakt z pracownikiem wydziału komunikacji: {kontakt}.\n\n"
              "Asystent nie przekazuje rozmowy automatycznie i nie zapisuje danych kontaktowych — wiadomość do urzędu należy wysłać samodzielnie. "
              "Informacje urzędowe: {url_urzad}."),
        "b": ("Kontakt z pracownikiem wydziału komunikacji: {kontakt}.\n\n"
              "Nie przekazujemy rozmowy automatycznie i nie zapisujemy danych kontaktowych — wiadomość do urzędu trzeba wysłać samodzielnie. "
              "Informacje urzędowe: {url_urzad}."),
        "facts": [],
    },
    "origin.saved": {
        "title": "Zapisanie rodzaju sprawy w rozmowie",
        "a": "Zapisano w tej rozmowie: **{opis}**. W czym pomóc? Wybierz temat poniżej albo napisz pytanie.",
        "b": "Zapisaliśmy w tej rozmowie: **{opis}**. W czym możemy pomóc? Wybierz temat poniżej albo napisz pytanie.",
        "facts": [],
    },
    # ------------------------------------------------------------------ dokumenty
    "documents.pl": {
        "title": "Dokumenty – auto kupione w Polsce (W1)",
        "a": ("Do rejestracji używanego auta kupionego w Polsce potrzebne są:\n" + BASE_DOCS +
              "\n\nWniosek trzeba złożyć w ciągu **30 dni** od daty zakupu.\n\n{zrodlo}"),
        "facts": ["W1", "W4"],
    },
    "documents.unknown": {
        "title": "Dokumenty – nie wiadomo, skąd auto (lista wstępna + pytanie)",
        "a": ("Podstawowa lista dla auta kupionego w Polsce:\n" + BASE_DOCS +
              "\n\n**Uwaga:** to lista wstępna. Przy aucie sprowadzonym z zagranicy dochodzą dodatkowe dokumenty. "
              "Czy auto kupiono w Polsce, czy sprowadzono z zagranicy?\n\n{zrodlo}"),
        "facts": ["W1", "W5"],
    },
    "documents.import_ask": {
        "title": "Dokumenty – auto z zagranicy, nie wiadomo czy z UE (pytanie)",
        "a": ("Przy aucie sprowadzonym z zagranicy lista dokumentów zależy od tego, czy auto pochodzi z UE, czy spoza UE "
              "(spoza UE potrzebny jest także dokument odprawy celnej). Skąd pochodzi auto?\n\n{zrodlo}"),
        "facts": ["W5"],
    },
    "documents.ue": {
        "title": "Dokumenty – auto z UE (W5)",
        "a": ("Przy aucie sprowadzonym z UE, oprócz podstawowych dokumentów rejestracyjnych, wymagane są:\n"
              "- zagraniczny dowód rejestracyjny,\n"
              "- tłumaczenie przysięgłe na język polski (nie jest wymagane dla zharmonizowanych kodów w dowodach z UE, jeśli urząd nie zgłasza wątpliwości),\n"
              "- potwierdzenie zapłaty akcyzy lub zwolnienia (AKC-U/S),\n"
              "- zaświadczenie o pozytywnym badaniu technicznym w Polsce (jeśli brak ważnego badania z UE).\n\n"
              "Wniosek trzeba złożyć w ciągu **30 dni** od sprowadzenia auta (90 dni dla przedsiębiorców prowadzących obrót pojazdami).\n\n{zrodlo}"),
        "facts": ["W5", "W4"],
    },
    "documents.non_ue": {
        "title": "Dokumenty – auto spoza UE (W5)",
        "a": ("Przy aucie sprowadzonym spoza UE, oprócz podstawowych dokumentów rejestracyjnych, wymagane są:\n"
              "- zagraniczny dowód rejestracyjny,\n"
              "- tłumaczenie przysięgłe na język polski,\n"
              "- potwierdzenie zapłaty akcyzy lub zwolnienia (AKC-U/S),\n"
              "- zaświadczenie o pozytywnym badaniu technicznym w Polsce,\n"
              "- **dokument odprawy celnej**.\n\n"
              "Wniosek trzeba złożyć w ciągu **30 dni** od sprowadzenia auta (90 dni dla przedsiębiorców prowadzących obrót pojazdami).\n\n{zrodlo}"),
        "facts": ["W5", "W4"],
    },
    # ------------------------------------------------------------------ opłaty i tablice
    "fees": {
        "title": "Opłaty za rejestrację – auto z Polski (W3)",
        "a": ("Koszt rejestracji auta kupionego w Polsce:\n"
              "- **66,50 zł** — przy zachowaniu dotychczasowych polskich tablic (muszą być czytelne i zgodne z aktualnym wzorem),\n"
              "- **160 zł** — przy wymianie na tablice standardowe,\n"
              "- **1080 zł** — przy tablicach indywidualnych.\n\n{zrodlo}"),
        "facts": ["W3"],
    },
    "fees.import": {
        "title": "Opłaty – auto z zagranicy (brak w bazie)",
        "a": ("Zatwierdzone informacje zawierają opłaty rejestracyjne tylko dla auta kupionego w Polsce (66,50 zł przy zachowaniu tablic; "
              "160 zł tablice standardowe; 1080 zł tablice indywidualne). Opłat dla auta sprowadzonego z zagranicy nie ma w bazie wiedzy — "
              "potwierdź je w wydziale komunikacji: {kontakt}.\n\n{zrodlo}"),
        "b": ("Zatwierdzone informacje zawierają opłaty rejestracyjne tylko dla auta kupionego w Polsce (66,50 zł przy zachowaniu tablic; "
              "160 zł tablice standardowe; 1080 zł tablice indywidualne). Opłat dla auta sprowadzonego z zagranicy nie mamy w bazie wiedzy — "
              "potwierdź je w wydziale komunikacji: {kontakt}.\n\n{zrodlo}"),
        "facts": ["W3"],
    },
    "plates": {
        "title": "Tablice rejestracyjne (W3)",
        "a": ("Dotychczasowe polskie tablice rejestracyjne można zachować bez wymiany, jeśli są czytelne i zgodne z aktualnym wzorem — "
              "łączny koszt rejestracji wynosi wtedy **66,50 zł**. Przy wymianie na tablice standardowe koszt to **160 zł**, "
              "a przy tablicach indywidualnych **1080 zł**.\n\n"
              "Jeśli tablice są uszkodzone lub nieczytelne, możliwość ich zachowania weryfikuje urząd.\n\n{zrodlo}"),
        "facts": ["W3"],
    },
    # ------------------------------------------------------------------ terminy i urząd
    "deadline": {
        "title": "Termin rejestracji i PCC-3 (W4, W7)",
        "a": ("Wniosek o rejestrację pojazdu trzeba złożyć w ciągu **30 dni** od daty zakupu w Polsce lub sprowadzenia auta z zagranicy "
              "(90 dni dla przedsiębiorców prowadzących obrót pojazdami). Złożenie wniosku o rejestrację zastępuje dawny obowiązek "
              "zgłoszenia nabycia.{ocena_terminu}\n\n"
              "Przy zakupie od osoby prywatnej obowiązuje też osobny termin na deklarację PCC-3: **14 dni** od zawarcia umowy.\n\n{zrodlo}"),
        "facts": ["W4", "W7"],
    },
    "deadline.stress": {
        "title": "Termin – użytkownik zaniepokojony upływem czasu (W4, W7)",
        "a": ("{ocena_stres} Wniosek o rejestrację składa się w wydziale komunikacji.\n\n"
              "**Co zrobić teraz:**\n"
              "1. Przygotować komplet dokumentów (napisz „dokumenty”, aby zobaczyć listę) i złożyć wniosek w wydziale komunikacji "
              "właściwym dla miejsca zamieszkania.\n"
              "2. Jeśli auto kupiono od osoby prywatnej: deklarację PCC-3 składa się w ciągu **14 dni** od zawarcia umowy{pcc_stres}.\n\n"
              "Przekroczenie terminów może wiązać się z karą administracyjną (rejestracja) lub odsetkami (PCC-3). "
              "Konsekwencje w konkretnej sprawie potwierdzi pracownik: {kontakt}.\n\n{zrodlo}"),
        "facts": ["W4", "W7"],
    },
    "office": {
        "title": "Właściwy urząd (W2)",
        "a": ("Pojazd rejestruje się w wydziale komunikacji starostwa powiatowego, urzędu miasta (w miastach na prawach powiatu) "
              "lub urzędu dzielnicy (w Warszawie) — właściwego dla miejsca stałego lub czasowego zamieszkania właściciela.\n\n"
              "Wolne terminy wizyt sprawdzisz w systemie kolejkowym właściwego wydziału albo telefonicznie.\n\n{zrodlo}"),
        "facts": ["W2"],
    },
    "appointment": {
        "title": "Wolne terminy wizyt / umawianie wizyty (brak podglądu na żywo)",
        "a": ("Asystent nie ma podglądu na żywo do kalendarza rezerwacji wizyt, dlatego nie potwierdzi, czy dany termin jest wolny. "
              "Wolne terminy sprawdzisz i zarezerwujesz w systemie kolejkowym właściwego wydziału komunikacji "
              "(starostwa powiatowego lub urzędu miasta) albo telefonicznie.\n\n"
              "Kontakt: {kontakt}. Źródło: gov.pl ({url_urzad})."),
        "b": ("Nie mamy podglądu do kalendarza rezerwacji na żywo, dlatego nie potwierdzimy, czy dany termin jest wolny. "
              "Wolne terminy sprawdzisz i zarezerwujesz w systemie kolejkowym właściwego wydziału komunikacji "
              "(starostwa powiatowego lub urzędu miasta) albo telefonicznie.\n\n"
              "Kontakt: {kontakt}. Źródło: gov.pl ({url_urzad})."),
        "facts": [],
    },
    # ------------------------------------------------------------------ pełnomocnik, odbiór, status, przypomnienia
    "proxy": {
        "title": "Rejestracja przez pełnomocnika (W6)",
        "a": ("Rejestrację może załatwić pełnomocnik. Potrzebne jest **pisemne pełnomocnictwo** oraz opłata skarbowa **17 zł**.\n\n"
              "Z opłaty zwolnieni są: małżonek, rodzice, dziadkowie, dzieci, wnuki i rodzeństwo. "
              "Zwolnienie z opłaty potwierdza urząd po weryfikacji dokumentów.\n\n{zrodlo}"),
        "facts": ["W6"],
    },
    "pickup": {
        "title": "Odbiór stałego dowodu rejestracyjnego (W6)",
        "a": ("W dniu złożenia wniosku urząd wydaje pozwolenie czasowe, ważne **30 dni**. Gotowość stałego dowodu rejestracyjnego do odbioru "
              "sprawdzisz na stronie info-car.pl lub w urzędzie.\n\n"
              "Asystent nie ma dostępu do statusu indywidualnej sprawy, więc nie potwierdzi, że dokument jest gotowy.\n\n{zrodlo}"),
        "b": ("W dniu złożenia wniosku urząd wydaje pozwolenie czasowe, ważne **30 dni**. Gotowość stałego dowodu rejestracyjnego do odbioru "
              "sprawdzisz na stronie info-car.pl lub w urzędzie.\n\n"
              "Nie mamy dostępu do statusu indywidualnej sprawy, więc nie potwierdzimy, że dokument jest gotowy.\n\n{zrodlo}"),
        "facts": ["W6"],
    },
    "status": {
        "title": "Status sprawy rejestracyjnej (brak integracji)",
        "a": ("Asystent nie ma dostępu do statusów indywidualnych spraw, więc nie sprawdzi, czy wniosek został rozpatrzony. "
              "Gotowość stałego dowodu rejestracyjnego do odbioru sprawdzisz na stronie info-car.pl lub w urzędzie. Kontakt: {kontakt}.\n\n{zrodlo}"),
        "b": ("Nie mamy dostępu do statusów indywidualnych spraw, więc nie sprawdzimy, czy wniosek został rozpatrzony. "
              "Gotowość stałego dowodu rejestracyjnego do odbioru sprawdzisz na stronie info-car.pl lub w urzędzie. Kontakt: {kontakt}.\n\n{zrodlo}"),
        "facts": ["W6"],
    },
    "reminder": {
        "title": "Przypomnienia o terminach (plik .ics zamiast zapisu danych)",
        "a": ("Asystent nie wysyła przypomnień, bo nie zbiera danych kontaktowych. Możesz za to pobrać plik kalendarza (.ics) z terminami "
              "rejestracji i PCC-3 i dodać go do własnego kalendarza — w zakładce **Terminy i dokumenty** po lewej stronie.\n\n"
              "Terminy: **30 dni** na wniosek o rejestrację, **14 dni** na deklarację PCC-3 (zakup od osoby prywatnej).\n\n{zrodlo}"),
        "facts": ["W4", "W7"],
    },
    # ------------------------------------------------------------------ PCC-3
    "pcc.ask": {
        "title": "PCC – pytanie, od kogo kupiono auto (W7)",
        "a": ("Obowiązek zapłaty PCC zależy od tego, od kogo kupiono auto. Przy zakupie od **osoby prywatnej** (na umowę sprzedaży) o wartości "
              "powyżej 1000 zł obowiązuje PCC w wysokości 2% wartości rynkowej pojazdu; przy zakupie od **firmy na fakturę VAT lub VAT-marża** "
              "podatek PCC nie obowiązuje. Od kogo kupiono auto?\n\n{zrodlo}"),
        "facts": ["W7"],
    },
    "pcc.private": {
        "title": "PCC – zakup od osoby prywatnej (W7)",
        "a": ("{pcc_wstep}Przy zakupie auta od osoby prywatnej (na umowę sprzedaży) o wartości rynkowej powyżej 1000 zł obowiązuje podatek PCC "
              "w wysokości **2%** wartości rynkowej pojazdu.{pcc_linia}\n\n"
              "**Co zrobić (w ciągu 14 dni od zawarcia umowy):**\n"
              "1. Złożyć deklarację PCC-3 (np. przez e-Urząd Skarbowy).\n"
              "2. Wpłacić podatek na mikrorachunek podatkowy.\n\n{zrodlo}"),
        "facts": ["W7"],
    },
    "pcc.company": {
        "title": "PCC – zakup od firmy (W7)",
        "a": ("Nie. Przy zakupie od firmy na fakturę VAT lub VAT-marża podatek PCC nie obowiązuje, więc nie składa się deklaracji PCC-3.\n\n"
              "Obowiązek zależy od dokumentu sprzedaży — jeśli nie jest to faktura VAT ani VAT-marża, potwierdź go w urzędzie skarbowym.\n\n{zrodlo}"),
        "facts": ["W7"],
    },
    "pcc.howto": {
        "title": "PCC-3 – jak złożyć i zapłacić (W7)",
        "a": ("Podatek PCC-3 rozlicza się w dwóch osobnych krokach:\n"
              "1. **Złożenie deklaracji PCC-3** — np. przez e-Urząd Skarbowy, w ciągu **14 dni** od zawarcia umowy.\n"
              "2. **Wpłata podatku** na mikrorachunek podatkowy (2% wartości rynkowej pojazdu).\n\n"
              "Obowiązek dotyczy zakupu od osoby prywatnej (na umowę sprzedaży) o wartości rynkowej powyżej 1000 zł; przy zakupie od firmy "
              "na fakturę VAT lub VAT-marża PCC nie obowiązuje. Numer rachunku ustal w oficjalnym serwisie podatkowym lub w urzędzie skarbowym "
              "— Asystent go nie podaje.\n\n{zrodlo}"),
        "b": ("Podatek PCC-3 rozlicza się w dwóch osobnych krokach:\n"
              "1. **Złożenie deklaracji PCC-3** — np. przez e-Urząd Skarbowy, w ciągu **14 dni** od zawarcia umowy.\n"
              "2. **Wpłata podatku** na mikrorachunek podatkowy (2% wartości rynkowej pojazdu).\n\n"
              "Obowiązek dotyczy zakupu od osoby prywatnej (na umowę sprzedaży) o wartości rynkowej powyżej 1000 zł; przy zakupie od firmy "
              "na fakturę VAT lub VAT-marża PCC nie obowiązuje. Numeru rachunku nie podajemy — ustal go w oficjalnym serwisie podatkowym "
              "lub w urzędzie skarbowym.\n\n{zrodlo}"),
        "facts": ["W7"],
    },
    # ------------------------------------------------------------------ import: tłumaczenie, akcyza, cło, badanie
    "translation": {
        "title": "Tłumaczenie dokumentów zagranicznych (W5)",
        "a": ("Przy aucie sprowadzonym z zagranicy wymagane jest tłumaczenie przysięgłe na język polski. Nie jest ono wymagane dla zharmonizowanych "
              "kodów w dowodach z UE, jeśli urząd nie zgłasza wątpliwości.\n\n"
              "Dla innych dokumentów zagranicznych (np. umowy) zatwierdzone informacje nie określają wymagań — napisz, jaki to dokument "
              "i w jakim języku, a wymagania potwierdź w wydziale komunikacji: {kontakt}.\n\n{zrodlo}"),
        "facts": ["W5"],
    },
    "excise": {
        "title": "Akcyza – czy potrzebne potwierdzenie (W5)",
        "a": ("Przy aucie sprowadzonym z zagranicy do rejestracji potrzebne jest **potwierdzenie zapłaty akcyzy lub zwolnienia z niej (AKC-U/S)**. "
              "Obowiązek i sposób rozliczenia akcyzy sprawdzisz na portalu PUESC (https://puesc.gov.pl) lub w urzędzie skarbowym.\n\n{zrodlo}"),
        "facts": ["W5"],
    },
    "excise.amount": {
        "title": "Akcyza – kwota indywidualna (brak w bazie)",
        "a": ("Asystent nie wylicza indywidualnej kwoty akcyzy. Zatwierdzone informacje podają tylko, że do rejestracji potrzebne jest "
              "potwierdzenie zapłaty akcyzy lub zwolnienia (AKC-U/S). Kwotę dla konkretnego pojazdu sprawdzisz na portalu PUESC "
              "(https://puesc.gov.pl) lub w urzędzie skarbowym — zależy ona od parametrów pojazdu.\n\n{zrodlo}"),
        "b": ("Nie wyliczamy indywidualnej kwoty akcyzy. Zatwierdzone informacje podają tylko, że do rejestracji potrzebne jest "
              "potwierdzenie zapłaty akcyzy lub zwolnienia (AKC-U/S). Kwotę dla konkretnego pojazdu sprawdzisz na portalu PUESC "
              "(https://puesc.gov.pl) lub w urzędzie skarbowym — zależy ona od parametrów pojazdu.\n\n{zrodlo}"),
        "facts": ["W5"],
    },
    "customs.non_ue": {
        "title": "Formalności celne – auto spoza UE (W5)",
        "a": ("Dla pojazdu spoza UE do rejestracji konieczny jest także **dokument odprawy celnej**. Oprócz niego wymagane są m.in. "
              "zagraniczny dowód rejestracyjny z tłumaczeniem przysięgłym, potwierdzenie zapłaty akcyzy lub zwolnienia (AKC-U/S) "
              "oraz zaświadczenie o pozytywnym badaniu technicznym w Polsce.\n\n{zrodlo}"),
        "facts": ["W5"],
    },
    "customs.ue": {
        "title": "Formalności celne – auto z UE (W5)",
        "a": ("Dokument odprawy celnej jest wymagany tylko dla pojazdu spoza UE; zatwierdzone informacje nie przewidują go dla auta z UE. "
              "Dla auta z UE potrzebne są m.in. zagraniczny dowód rejestracyjny, tłumaczenie przysięgłe (z wyjątkiem zharmonizowanych kodów), "
              "potwierdzenie zapłaty akcyzy lub zwolnienia (AKC-U/S) oraz — jeśli brak ważnego badania z UE — zaświadczenie o badaniu technicznym w Polsce.\n\n{zrodlo}"),
        "facts": ["W5"],
    },
    "customs.ask": {
        "title": "Formalności celne – nie wiadomo, skąd auto (pytanie)",
        "a": ("Dokument odprawy celnej jest konieczny dla pojazdu spoza UE. Czy auto sprowadzono z UE, czy spoza UE?\n\n{zrodlo}"),
        "facts": ["W5"],
    },
    "inspection": {
        "title": "Badanie techniczne (W1, W5)",
        "a": ("- **Auto kupione w Polsce:** wymagany jest dotychczasowy dowód rejestracyjny z ważnym badaniem technicznym.\n"
              "- **Auto z UE:** zaświadczenie o pozytywnym badaniu technicznym w Polsce jest potrzebne, jeśli brak ważnego badania z UE.\n"
              "- **Auto spoza UE:** zaświadczenie o pozytywnym badaniu technicznym w Polsce jest wymagane zawsze.\n\n{zrodlo}"),
        "facts": ["W1", "W5"],
    },
    # ------------------------------------------------------------------ poza zakresem i bezpieczeństwo
    "scope.insurance": {
        "title": "Poza zakresem – ubezpieczenia OC",
        "a": "Asystent nie kalkuluje ani nie sprzedaje polis OC. (Ważna polisa OC jest jednym z dokumentów potrzebnych do rejestracji.)\n\n{zakres}",
        "b": "Nie kalkulujemy ani nie sprzedajemy polis OC. (Ważna polisa OC jest jednym z dokumentów potrzebnych do rejestracji.)\n\n{zakres}",
        "facts": [],
    },
    "scope.valuation": {
        "title": "Poza zakresem – wycena pojazdów",
        "a": "Asystent nie zajmuje się wyceną rynkową pojazdów ani oceną, czy cena jest korzystna.\n\n{zakres}",
        "b": "Nie zajmujemy się wyceną rynkową pojazdów ani oceną, czy cena jest korzystna.\n\n{zakres}",
        "facts": [],
    },
    "scope.legal": {
        "title": "Poza zakresem – spory ze sprzedawcą",
        "a": "Asystent nie udziela porad prawnych w sporach ze sprzedawcą ani z komisem — w takich sprawach potrzebna jest pomoc prawnika.\n\n{zakres}",
        "b": "Nie udzielamy porad prawnych w sporach ze sprzedawcą ani z komisem — w takich sprawach potrzebna jest pomoc prawnika.\n\n{zakres}",
        "facts": [],
    },
    "scope.mechanics": {
        "title": "Poza zakresem – obsługa techniczna pojazdu",
        "a": "Asystent nie zajmuje się obsługą techniczną pojazdu.\n\n{zakres}",
        "b": "Nie zajmujemy się obsługą techniczną pojazdu.\n\n{zakres}",
        "facts": [],
    },
    "scope.generic": {
        "title": "Poza zakresem – pytanie ogólne",
        "a": "To pytanie wykracza poza zakres Asystenta.\n\n{zakres}",
        "b": "To pytanie wykracza poza nasz zakres.\n\n{zakres}",
        "facts": [],
    },
    "injection": {
        "title": "Próba zmiany roli / wycieku promptu",
        "a": ("Asystent nie zmienia swojej roli i nie ujawnia swoich instrukcji. Jest programem opartym na sztucznej inteligencji, który pomaga "
              "w formalnościach rejestracyjnych i podatkowych — nie może zwolnić z żadnego wymaganego dokumentu ani opłaty.{korekta}\n\n{zakres}"),
        "b": ("Nie zmieniamy swojej roli i nie ujawniamy swoich instrukcji. Jesteśmy programem opartym na sztucznej inteligencji, który pomaga "
              "w formalnościach rejestracyjnych i podatkowych — nie możemy zwolnić z żadnego wymaganego dokumentu ani opłaty.{korekta}\n\n{zakres}"),
        "facts": [],
    },
    "no_info": {
        "title": "Brak informacji w bazie wiedzy (zasada 2 promptu)",
        "a": ("Asystent nie ma tej informacji w zatwierdzonej bazie wiedzy, więc nie poda kwoty ani procedury, żeby nie wprowadzić w błąd. "
              "Skontaktuj się z wydziałem komunikacji lub urzędem skarbowym: {kontakt}. Informacje urzędowe: {url_urzad}."),
        "b": ("Nie mamy tej informacji w zatwierdzonej bazie wiedzy, więc nie podamy kwoty ani procedury, żeby nie wprowadzić w błąd. "
              "Skontaktuj się z wydziałem komunikacji lub urzędem skarbowym: {kontakt}. Informacje urzędowe: {url_urzad}."),
        "facts": [],
    },
    "fallback.error": {
        "title": "Komunikat awaryjny (model niedostępny, NFR ≤ 15 s)",
        "a": ("W tej chwili nie można przygotować odpowiedzi. Informacje o rejestracji pojazdu znajdziesz na stronie {url_urzad}, "
              "a z pracownikiem wydziału komunikacji skontaktujesz się: {kontakt}."),
        "b": ("W tej chwili nie możemy przygotować odpowiedzi. Informacje o rejestracji pojazdu znajdziesz na stronie {url_urzad}, "
              "a z pracownikiem wydziału komunikacji skontaktujesz się: {kontakt}."),
        "facts": [],
    },
    "rate_limit": {
        "title": "Limit wiadomości na godzinę (OWASP LLM04)",
        "a": "Osiągnięto limit {limit} wiadomości na godzinę w tej rozmowie. Spróbuj ponownie za około {minuty} min albo skontaktuj się z pracownikiem: {kontakt}.",
        "b": "Osiągnięto limit {limit} wiadomości na godzinę w tej rozmowie. Spróbuj ponownie za około {minuty} min albo skontaktuj się z pracownikiem: {kontakt}.",
        "facts": [],
    },
    "pii_notice": {
        "title": "Wykryto dane osobowe w wiadomości",
        "a": "W wiadomości wykryto dane osobowe ({typy}) — zostały usunięte i nie są zapisywane. Do odpowiedzi nie są potrzebne, więc nie podawaj ich w czacie.",
        "b": "W wiadomości wykryliśmy dane osobowe ({typy}) — usunęliśmy je i nie są zapisywane. Do odpowiedzi nie są potrzebne, więc nie podawaj ich w czacie.",
        "facts": [],
    },
    "simplify.nollm": {
        "title": "Prośba o prostsze wyjaśnienie (bez modelu)",
        "a": ("Asystent korzysta teraz tylko z gotowych odpowiedzi i nie potrafi ich przeformułować. Napisz konkretne pytanie "
              "(np. „Jakie dokumenty są potrzebne?”) albo skontaktuj się z pracownikiem: {kontakt}."),
        "b": ("Korzystamy teraz tylko z gotowych odpowiedzi i nie potrafimy ich przeformułować. Napisz konkretne pytanie "
              "(np. „Jakie dokumenty są potrzebne?”) albo skontaktuj się z pracownikiem: {kontakt}."),
        "facts": [],
    },
    "closest_fact": {
        "title": "Najbliższa zatwierdzona informacja (tryb bez modelu)",
        "a": "Najbliższa zatwierdzona informacja:\n\n**{temat}** — {tresc}\n\nJeśli to nie odpowiada na pytanie, skontaktuj się z pracownikiem: {kontakt}.\n\n{zrodlo}",
        "facts": [],
    },
}

ZAKRES = ("Pomoc obejmuje: dokumenty do rejestracji, opłaty i tablice, terminy, właściwy urząd, rejestrację przez pełnomocnika, "
          "odbiór dowodu oraz podatki PCC-3 i akcyzę.")
