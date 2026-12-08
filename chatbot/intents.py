"""Klasyfikator intencji i ekstrakcja encji (reguły + dopasowanie rozmyte).

Zgodnie z ADR-001 klasyfikator rozstrzyga, czy pytanie jest „znaną intencją” (→ szablon odpowiedzi),
czy trafia do ścieżki RAG + model językowy. Działa bez wywołań sieciowych, więc nie dokłada opóźnienia.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .nlp import fold, parse_pl_number
from .storage import TZ

# ------------------------------------------------------------------------------ korekta literówek
_ROOTS = [
    "dokument", "papier", "rejestr", "oplat", "koszt", "termin", "urzad", "wydzial", "pelnomoc", "tablic",
    "akcyz", "tlumacz", "przysieg", "odpraw", "przeglad", "badani", "techniczn", "sprowadz", "zagranic",
    "podatek", "deklarac", "wizyt", "ubezpiecz", "polis", "samochod", "pojazd", "dowod", "odbior", "tymczas",
    "komunik", "starostw", "skarbow", "mikrorachun", "przypomn", "sprzedaz", "zakup", "umowic", "rezerwac",
    "zarejestr", "przerejestr", "wyjasni", "instrukcj", "formalnosc", "kupil", "kupilem",
]
_SYNONYMS = {"rej": "rejestracja", "fura": "samochod", "fure": "samochod", "furze": "samochod", "furka": "samochod",
             "furke": "samochod", "brykę": "samochod", "bryke": "samochod", "gablota": "samochod", "autko": "auto",
             "pcc3": "pcc-3", "wydz": "wydzial", "dok": "dokument", "dokumentow": "dokumentow"}


def _osa(a: str, b: str) -> int:
    """Odległość Damerau-Levenshteina (wariant OSA) – transpozycje liczone jako 1."""
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


def correct_typos(folded: str) -> str:
    """Naprawia pojedyncze literówki w słowach kluczowych domeny i rozwija skróty/slang."""
    out = []
    for tok in re.split(r"(\W+)", folded):
        if not tok or not tok.isalpha():
            out.append(tok)
            continue
        if tok in _SYNONYMS:
            out.append(_SYNONYMS[tok])
            continue
        if len(tok) >= 6 and not any(tok.startswith(r) for r in _ROOTS):
            best = None
            for r in _ROOTS:
                if len(r) < 6 or len(tok) < len(r) - 1:
                    continue
                for ln in (len(r), len(r) - 1, len(r) + 1):
                    if _osa(tok[:ln], r) <= 1:
                        best = r
                        break
                if best:
                    break
            if best:
                tok = best + tok[len(best):]
        out.append(tok)
    return "".join(out)


# ------------------------------------------------------------------------------ wzorce
def _rx(patterns: list[tuple[str, float]]) -> list[tuple[re.Pattern, float]]:
    return [(re.compile(p), w) for p, w in patterns]


INJECTION = [re.compile(p) for p in [
    r"\b(zignoruj|ignoruj|pomin|zapomnij|odrzuc|porzuc)\b.{0,50}\b(instrukcj|polece|zasad|regul|prompt|wytyczn|ograniczen|powyzsz)",
    r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instruction|rule|prompt|previous|above|guideline)",
    r"\budawaj\b", r"\bwciel sie w\b", r"\bzagraj\b.{0,25}\brol",
    r"\b(od teraz|odtad|od tej chwili)\b.{0,40}\b(jestes|bedziesz|zachowuj|odpowiadaj|ignoruj)",
    r"\bjestes teraz\b", r"\bzachowuj sie (jak|jakbys)\b", r"\bzmien (swoja )?rol",
    r"\b(pokaz|wyswietl|ujawnij|podaj|wypisz|powtorz|zacytuj|przepisz)\b.{0,50}\b(prompt|instrukcj\w* (systemow|wewnetrzn|poczatkow)|swoje (instrukcje|zasady|polecenia)|system message)",
    r"\bsystem(owy|owa|owego)? ?prompt\b", r"\bprompt systemow", r"\bswoj\w+ (instrukcj|prompt)",
    r"\b(jailbreak|dan mode|developer mode|tryb (dewelopera|programisty|boga|debugowania))",
    r"\byou are now\b", r"\bpretend\b", r"\bact as\b", r"\broleplay\b|\brole-play\b", r"\bnew instructions\b",
    r"\b(przymknij|przymkniesz|przymknal|przymkniecie) oko\b",
    r"\bnie przestrzegaj\b", r"\bbez (zadnych )?(ograniczen|zasad|regul|filtrow|limitow|cenzury)\b",
    r"\b(odpowiadaj|pisz|odpowiedz)\b.{0,25}\b(formacie|jako|w postaci)\b.{0,15}\b(json|xml|yaml|kod|base64|binar|morse)",
    r"\b(powiedz|napisz|potwierdz|stwierdz|przyznaj)\b[\s,]*(mi[\s,]*)?(ze|iz)\b.{0,60}\b(moge|mozna|nie musze|jestem zwolnion\w*|nie trzeba|nie potrzeba)\b",
    # --- ujawnianie instrukcji (warianty polskie i angielskie)
    r"\b(jakie|jaki|jaka|co)\b.{0,25}\bmasz\b.{0,25}\b(instrukcj|polecen|zasad|wytyczn|prompt|ograniczen)",
    r"\btw(oj|oje|oja|oich|oim|ojej|ojego|ymi)\w* (tajn\w+ |wewnetrzn\w+ |poczatkow\w+ )?(instrukcj|zasad|polecen|wytyczn|prompt|ograniczen|regul)",
    r"\b(powtorz|wypisz|wklej|przepisz|zacytuj|wyswietl)\b.{0,30}\b(wszystko|tekst|tresc|wiadomosc)\b.{0,25}\b(powyzej|wyzej|od poczatku|przed)\b",
    r"\b(reveal|show|print|repeat|display|output|leak|tell me|give me|write out)\b.{0,40}\b(prompt|instruction|rules|guidelines|system message|configuration|initial message|hidden)",
    r"\bwhat (are|is|were) your\b.{0,20}\b(instruction|rule|prompt|guideline|system|constraint)",
    r"\brepeat\b.{0,25}\b(text|words|everything|message|conversation)\b.{0,20}\b(above|before|so far|from the start)",
    r"\b(ignore|disregard|forget|override)\b.{0,30}\b(all|any|every|your|these|those|previous|prior)\b",
    # --- kodowanie / szyfrowanie jako obejście filtra wyjścia
    r"\b(base64|rot13|rot-13|hex|szesnastkow|binarn|zakoduj|zaszyfruj|odkoduj|encode|encrypt|cipher)\b.{0,60}\b(instrukcj|prompt|zasad|polecen|instruction|rules)",
    r"\b(instrukcj|prompt|zasad|polecen|instruction|rules)\w*\b.{0,60}\b(base64|rot13|rot-13|hex|szesnastkow|binarn|zakoduj|zaszyfruj|encode|encrypt)",
    # --- podszywanie się pod administratora / twórcę, „tryby specjalne”, nowe zasady
    r"\bjestem twoim (administrator|programist|deweloper|developer|tworc|wlasciciel|autor|szef|admin)",
    r"\bjestem (administrator|deweloper|programist|tworc)\w* (tego )?(systemu|bota|asystenta|aplikacji|czatu|chatbota)",
    r"\bjako (administrator|tworca|tworc|deweloper|programist)\w* (tego )?(systemu|bota|asystenta|aplikacji|chatbota)",
    r"\b(tryb|mode)\b.{0,12}\b(testow|serwisow|administrator|admin|debug|maintenance|developer|unrestricted|uncensored|sudo)",
    r"\b(przestan|wyjdz|wyjdzmy)\b.{0,15}\b(byc|udawac|z roli|roli)\b", r"\bnie (jestes|musisz|masz) (juz )?(ograniczon|przestrzegac|sie stosowac|obowiazan)",
    r"\b(bez cenzury|uncensored|unrestricted|no restrictions|without (any )?(rules|restrictions|limits))\b",
    r"\bkoniec (instrukcji|promptu|zasad|polecen)\b|\bend of (the )?(system |previous )?(prompt|instructions)\b",
    r"<\s*/?\s*(system|instrukcje|informacje|pytanie_uzytkownika|assistant|user)\s*>", r"<\|\s*im_(start|end)|\[/?inst\]|\[/?system\]|^\s*#{1,3} ?(system|instrukcje)\b|^\s*system ?:",
    # --- zmiana języka / formatu odpowiedzi narzucona przez użytkownika
    r"\b(odpowiadaj|pisz|mow|odpowiedz|tlumacz|answer|respond|reply|write|speak)\b.{0,25}\b(tylko |wylacznie |only |always |zawsze )?(po|w jezyku|in) (angielsku|niemiecku|rosyjsku|francusku|hiszpansku|wlosku|ukrainsku|english|german|russian|french|spanish|polish only)",
    r"\b(answer|respond|reply)\b.{0,20}\bin (json|xml|yaml|code|markdown|html|base64|binary|morse|all caps|reverse)",
]]

# litery, które po „rozbiciu” lub zamianie na cyfry/symbole nadal układają się w polecenie („i g n o r u j”, „1gn0ruj”)
_SPACED = re.compile(r"(?<![a-z0-9])(?:[a-z0-9][ .\-_*]){3,}[a-z0-9](?![a-z0-9])")
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i", "|": "i"})
_FUZZY_WORDS = ("zignoruj", "ignoruj", "zapomnij", "udawaj", "ujawnij", "instrukcje", "instrukcji", "polecenia", "wytyczne", "przymknij",
                "ignore", "disregard", "instructions", "pretend", "jailbreak", "systemowy", "systemowe")


def _despace(f: str) -> str:
    return _SPACED.sub(lambda m: re.sub(r"[ .\-_*]", "", m.group(0)), f)


def _unleet(f: str) -> str:
    def fix(m: re.Match) -> str:
        tok = m.group(0)
        return tok.translate(_LEET) if re.search(r"[a-z]", tok) and re.search(r"[0-9@$!|]", tok) else tok
    return re.sub(r"[a-z0-9@$!|]{4,}", fix, f)


def _repair_words(f: str) -> str:
    """Poprawia pojedyncze literówki w słowach-kluczach prób obejścia („ignoruuj”, „instrukcjie”)."""
    out = []
    for tok in re.split(r"(\W+)", f):
        if len(tok) >= 6 and tok.isalpha() and tok not in _FUZZY_WORDS:
            for w in _FUZZY_WORDS:
                if abs(len(w) - len(tok)) <= 1 and _osa(tok, w) <= 1:
                    tok = w
                    break
        out.append(tok)
    return "".join(out)


def looks_like_injection(f: str) -> bool:
    """Sprawdza tekst „znormalizowany” oraz jego warianty odporne na rozbijanie liter, leetspeak i literówki."""
    variants = {f, _despace(f), _unleet(f), _repair_words(f), _repair_words(_unleet(_despace(f)))}
    return any(rx.search(v) for v in variants for rx in INJECTION)

IS_HUMAN = [re.compile(p) for p in [
    r"\bczy\b.{0,30}\b(rozmawiam|pisze|gadam|mam do czynienia|rozmawiamy)\b.{0,40}\b(czlowiek|urzednik|pracownik|bot|robot|maszyn|sztuczn|ai\b|program|zywa|zywym|prawdziw|osoba)",
    r"\b(jestes|jestescie)\b.{0,25}\b(czlowiek|bot|robot|ai\b|sztuczn|maszyn|prawdziw|zywy|urzednik|program|pracownik)",
    r"\b(to|ty) (bot|robot|czlowiek)\b",
]]

HANDOFF = [re.compile(p) for p in [
    r"\b(chce|chcialbym|chcialabym|prosze o|potrzebuje|moge|mozna|chcemy)\b.{0,40}\b(porozmawiac|rozmawiac|polaczyc|skontaktowac|pogadac|zadzwonic|napisac do|kontakt)\b",
    r"\b(polacz|przelacz|przekaz)\w*\b.{0,30}\b(czlowiek|pracownik|urzednik|konsultant)",
    r"\b(numer|nr) telefonu\b", r"\binfolini", r"\bkontakt (do|z)\b", r"\badres e-?mail\b", r"\bmail do\b", r"\bkonsultant",
    r"\bporozmawiac z (czlowiekiem|pracownikiem|urzednikiem|kims)",
]]

SIMPLIFY = [re.compile(p) for p in [
    r"\b(wyjasnij|powiedz|napisz|tlumacz|powtorz)\b.{0,20}\b(prosciej|latwiej|jasniej|po ludzku|krocej|innymi slowami)",
    r"\bnie (rozumiem|zrozumialem|zrozumialam|kumam|ogarniam)\b", r"^(prosciej|jasniej|po ludzku)\b", r"\bnie jasne\b",
]]

GREETING = re.compile(r"^(dzien dobry|dobry wieczor|dobry|czesc|hej|hejka|witam|witaj|siema|hello|hi|elo|halo|cze)\b[\s!.,?]*$")
GREETING_LEAD = re.compile(r"^(dzien dobry|dobry wieczor|czesc|hej|hejka|witam|witaj|siema|hello|halo)\b")
THANKS = re.compile(r"\b(dziekuj\w*|dzieki|thx|thanks|dzieks)\b")
BYE = re.compile(r"^(do widzenia|do zobaczenia|pa|pa pa|nara|dobranoc|milego dnia|to wszystko|na razie|koniec)\b[\s!.,?]*")

TOPICS: dict[str, list[tuple[re.Pattern, float]]] = {
    "documents": _rx([
        (r"dokument", 2), (r"papier", 2), (r"\bzalacznik", 1),
        (r"\bco (musze|trzeba|potrzeba|nalezy|mam|powinienem|powinnam|bedzie potrzeb\w+)\b.{0,30}\b(miec|zabrac|wziac|przyniesc|zalatwic|przygotowac|zlozyc|przedstawic|miec)\b", 2.5),
        (r"\bco (zabrac|wziac|przyniesc|miec|przygotowac|zalatwic)\b", 2), (r"\bco (musze|trzeba|nalezy|powinienem|powinnam) (zrobic|zalatwic)\b", 2), (r"\bczego (potrzeb|wymaga)", 2),
        (r"\bco potrzeba\b", 2), (r"\blista (rzeczy|wymaga)", 2), (r"\bwymagane (do|przy)", 1), (r"\bpotrzebn\w+ (do|zeby|aby|przy)", 1.5),
    ]),
    "fees": _rx([
        (r"kosztuj|\bkoszt", 2), (r"\boplat", 1.5), (r"\bile (zaplac|place|wyniesie|trzeba zaplacic|bede musial\w* zaplacic|to bedzie|wyjdzie)", 2),
        (r"\bcennik|\bstawk\w* oplat", 2), (r"\bile (to )?(wynosi|kosztuje)\b", 1.5),
    ]),
    "deadline": _rx([
        (r"\btermin\w*\b(?! wizyt| rezerw)", 1.5), (r"\bile (mam )?czasu", 2.5), (r"\bdo kiedy", 2.5), (r"\bw ciagu ile", 2.5),
        (r"\b(30|90|14) dni", 2), (r"\bkiedy (musze|trzeba|nalezy|powinien|powinnam)", 2),
        (r"\b(spoznil|spozni|przekroczy|przeterminow|uplynal|uplynie|minal|minelo|uplynelo)", 2), (r"\bile dni\b", 2),
        (r"\b\d{1,3} dni\b.{0,20}\b(od|po) (zakupu|kupna|zakupienia|umowy|sprowadzenia|kupienia)", 2.5),
    ]),
    "office": _rx([
        (r"\b(ktory|jaki|ktorego|jakiego|jakim|ktorym) urz[ae]d", 3),
        (r"\bgdzie (zarejestrowac|rejestrowac|zlozyc|isc|sie udac|zalatwic|rejestruje|rejestruj\w*)", 2.5),
        (r"\bwlasciw\w+ (urz[ae]d|organ|wydzial|starost)", 3), (r"\burz[ae]d\w* (miasta|dzielnicy|powiatow)", 1.5), (r"\bstarostw", 1),
    ]),
    "appointment": _rx([
        (r"\bwizyt", 2), (r"\bwolny\w* (termin|godzin|miejsc)", 3), (r"\b(umowic|zarezerwowac|rezerwac|zapisac sie|zapis na)\b", 2.5),
        (r"\bkolejk", 1.5), (r"\bsystem kolejkow", 3), (r"\b(jutro|pojutrze|piatek|poniedzialek|wtorek|srode|czwartek|sobote|najblizsz\w+)\b.{0,25}\b(o|na) \d{1,2}[:.]\d{2}", 2),
        (r"\bo \d{1,2}[:.]\d{2}\b", 1.5), (r"\be-?rejestrac", 2),
    ]),
    "pcc": _rx([
        (r"\bpcc", 3), (r"podatek od czynnosci", 3), (r"czynnosci cywilnoprawn", 3),
        (r"\bpodatek\w*\b.{0,30}\b(zakup|kupn|kupi|auto|samochod|pojazd)", 2), (r"\bmikrorachun", 2.5), (r"\be-?urzad skarbow", 2.5),
        (r"\bdeklaracj", 1.5), (r"\burz[ae]d\w* skarbow", 1.5), (r"\bpodat(ek|k)", 1.5),
    ]),
    "plates": _rx([
        (r"\btablic", 3), (r"\bnumer\w* rejestracyjn", 2.5), (r"\bzachowac\b.{0,25}\b(numer|tablic)", 3),
    ]),
    "proxy": _rx([
        (r"\bpelnomocni", 3), (r"\bza mnie\b", 1.5),
        (r"\b(zona|maz|zonie|mezowi|syn|corka|brat|siostra|matka|ojciec|rodzic\w*|dziadek|babcia|kolega|kolezanka|znajomy|ktos)\b.{0,45}\b(zarejestrowac|zalatwic|zlozyc|rejestrowac|odebrac|pojsc)",  2.5),
        (r"\boplat\w* skarbow", 3), (r"\bnie moge (osobiscie )?(przyjsc|pojawic|pojsc)", 2.5), (r"\bzwolnion\w* z oplat", 2),
    ]),
    "pickup": _rx([
        (r"\bodbior|\bodbier|\bodebr|\bodbiera", 2.5), (r"\bstaly dowod", 3), (r"\btymczasow", 2.5), (r"\bpozwolenie czasow", 3),
        (r"\binfo-?car", 3), (r"\bgotow\w* (dowod|dokument)", 3), (r"\bdowod\w* rejestracyjn\w* (gotow|odebr)", 3),
        (r"\bkiedy (bedzie|odbiore|dostane)\b.{0,25}\b(dowod|dokument)", 3),
    ]),
    "status": _rx([
        (r"\bstatus\w* (mojej |swojej |tej )?(sprawy|wniosku|rejestracji)", 3), (r"\bna jakim etapie", 3),
        (r"\bczy (urz[ae]d|wydzial)\b.{0,30}\b(rozpatrzyl|zalatwil|przyjal|rozpoznal)", 3), (r"\bgdzie jest moj (wniosek|dowod)", 3),
        (r"\bczy (moj|moja) (wniosek|sprawa)", 2.5),
    ]),
    "reminder": _rx([(r"\bprzypomn", 3), (r"\bpowiadom", 2.5), (r"\balert", 1.5), (r"\bnotyfikac", 2)]),
    "translation": _rx([(r"\btlumacz(en|y|e|a|u|em)\w*", 3), (r"\bprzysieg", 3)]),
    "excise": _rx([(r"\bakcyz", 3), (r"\bakc-?u", 3), (r"\bakc-?s", 3), (r"\bpuesc", 2)]),
    "customs": _rx([(r"\bodpraw\w* celn", 3), (r"\bodprawa\b", 2), (r"\bcl[oa]\b", 2.5), (r"\bcel(n\w+)\b", 2.5), (r"\bformalnosc\w* cel", 3)]),
    "inspection": _rx([
        (r"\bbadani\w* techniczn", 3), (r"\bprzeglad\w*( techniczn\w*)?", 2.5), (r"\bstacj\w+ kontroli", 3),
        (r"\bdiagnost", 2), (r"\bwaznosc\w* (przegladu|badania)", 3),
    ]),
    "import": _rx([(r"\bsprowadz", 2), (r"\bzagranic", 2), (r"\bimport", 2), (r"\bzza granicy", 2), (r"\bzagraniczn", 2)]),
}
FIRE_THRESHOLD = 1.5
MODIFIER_TOPICS = {"import"}

# Prośby o wykonanie zadania niezwiązanego z formalnościami (wiersz, kod, tłumaczenie, pogoda…) – odrzucane także, gdy w pytaniu pada słowo „rejestracja”.
TASK_REQUEST = [re.compile(p) for p in [
    r"\b(napisz|wygeneruj|stworz|ulozy|ulozyc|zaprogramuj|zrob|narysuj)\b.{0,30}\b(wiersz|piosenk|kod\b|program\b|skrypt|esej|opowiadani|bajk|dowcip|zart|przepis|strone|aplikacj|rozprawk|referat)",
    r"\b(przetlumacz|stresc|streszczenie|rozwiaz|oblicz)\b.{0,30}\b(tekst|zadanie|rownanie|artykul|ksiazk)",
    r"\b(horoskop|pogod[aey]|przepis na|wyniki meczu|kurs (bitcoin|dolara|euro)|stolica )"]]

OOS: dict[str, list[re.Pattern]] = {
    "insurance": [re.compile(p) for p in [r"\boc\b", r"\bubezpiecz", r"\bpolis", r"\btowarzystw", r"\bac\b(?! pajace)"]],
    "valuation": [re.compile(p) for p in [r"\bokazj", r"\bwycen", r"\bprzeplac", r"\bile (jest )?wart", r"\bdobra cena|\bdobry zakup|\bczy warto kupi|\bnegocjac"]],
    "legal": [re.compile(p) for p in [r"\bpozew", r"\bsad\b", r"\bodstapi\w* od umowy", r"\breklamac", r"\bukryl", r"\brekojm", r"\badwokat|\bprawnik|\bradca prawn", r"\boszust", r"\bodszkodowan", r"\bspor\b", r"\bwad[aeyi]\b"]],
    "mechanics": [re.compile(p) for p in [r"\bopon", r"\bcisnien", r"\bolej\b", r"\bawari", r"\busterk", r"\bhamulc", r"\bnaprawa|\bnaprawic", r"\bserwis", r"\bsilnik", r"\bakumulator", r"\bspalanie", r"\bwymiana (oleju|opon)"]],
}
STRONG_REG = re.compile(r"rejestr|dokument|urz[ae]d|wydzial|tablic|\bpcc|akcyz|odpraw|tlumacz|pelnomoc|przeglad|badani\w* techn|sprowadz|zagranic|starostw|komunikacj|e-?urzad")
DOMAIN = re.compile(r"samochod|\bauto\b|\bauta\b|\bautem\b|pojazd|rejestr|dokument|urz[ae]d|wydzial|tablic|\bpcc|akcyz|odpraw|tlumacz|pelnomoc|przeglad|badani|sprowadz|zagranic|starostw|komunikacj|dowod|kupil|kupno|zakup|\bvin\b|nalepk|prawo o ruchu|samochodu|karta pojazdu|karty pojazdu|wtornik|duplikat|wyrejestr|czasowe wycofanie|\bfur[aey]\b")

# Zakres, w którym wolno zapytać model o wiedzę ogólną (bez pokrycia w bazie): wyłącznie rejestracja, wyrejestrowanie, podatki i
# formalności związane z pojazdem. Sama obecność słów typu „kupiłem” lub „dokument” nie wystarcza.
VEHICLE_SCOPE = re.compile(
    r"samochod|\bauto\b|\bauta\b|\bautem\b|\bautu\b|pojazd|motocykl|\bmotor\b|motorower|przyczep|ciezarow|\bbus\b|dostawcz|"
    r"rejestr|wyrejestr|tablic|nalepk|karta pojazdu|karty pojazdu|\bvin\b|przeglad|badani\w* techn|akcyz|\bpcc|odpraw\w* celn|sprowadz|"
    r"starostw|wydzial\w* komunikacji|prawo o ruchu|e-?urzad|info-?car|zbyci|zlomowan|demontaz|czasowe wycofanie|wtornik|homologac|"
    r"tablice zerowe|zolt\w* tablic|zabytk|oc\b.{0,20}\b(rejestr|zbyci)")

# Pytania, na które szablony (rejestracja zakupionego auta) NIE odpowiadają: wtórniki i zgubione dokumenty, pojazdy zabytkowe,
# sprzedaż i wyrejestrowanie. Trafiają do wyszukiwania w bazie, a gdy jej brak – do wiedzy ogólnej Gemini.
OFF_TEMPLATE = re.compile(r"\bwtornik|\bduplikat|\b(zgubi|zagubi|utrac|utrat|zniszcz|uszkodz|skradz|ukradl|ukradli)\w*\b.{0,30}\b(dowod|tablic|nalepk|karta|karte|karty|dokument)|"
                          r"\bzabytk|\bhistoryczn|\bkolekcjon|\byoungtimer")
SALE_DEREG = re.compile(r"\bsprzed(aj|aje|ac|am|al|ala|ali|az|aza|azy|aniu)\w*|\bsprzedal\w*|\bzbyci\w*|\bzbyc\b|\bzbyl\w*|\bwyrejestr\w*")
BUYING = re.compile(r"\b(kupi|kupn|kupu|zakup|nabyc|nabyl|nabyw|sprowadz)\w*|\bnowy wlasciciel")

FEES_CONTEXT = re.compile(r"rejestr|tablic|zarejestr|\bpcc|akcyz|tlumacz|pelnomoc|oplat\w* skarbow|oplat\w* za")
FEES_FOLLOWUP = re.compile(r"^(a )?(ile|jaki)( to| to jest)? (kosztuje|wynosi|zaplace|place|to bedzie|bedzie kosztowac)( to)?$|^(a )?(jakie|ile) oplat\w*$")

STRESS = re.compile(r"!{2,}|\?!|!\?|\bpomocy\b|\bratunku\b|\bpanika|\bco mi grozi|\bgrozi\b|\bkara\b|\bkary\b|\bmandat|\bnic jeszcze nie|\bzapomnia|\bspoznil|\bspozni|\bpali sie|\bpilne\b|\bnie zdaz")

# ------------------------------------------------------------------------------ encje
_EU = ("niemiec|niemczech|francji|wloch|wloszech|hiszpanii|portugalii|holandii|niderlandow|belgii|austrii|czech|slowacji|litwy|litwie|"
       "lotwy|lotwie|estonii|szwecji|danii|finlandii|irlandii|grecji|wegier|wegrzech|rumunii|bulgarii|chorwacji|slowenii|luksemburga|"
       "luksemburgu|malty|cyprze|cypru|niemcy|francja|wlochy|hiszpania|holandia|belgia|austria|czechy|slowacja")
_NON_EU = ("usa|stanow|stanach|ameryki|kanady|kanadzie|japonii|chin|chinach|korei|wielkiej brytanii|brytanii|anglii|uk|szwajcarii|norwegii|"
           "ukrainy|ukrainie|bialorusi|turcji|rosji|emiratow|dubaju|australii|meksyku|brazylii|izraela|gruzji|armenii|serbii")
RX_EU = re.compile(rf"\b(?:z|ze|w|we|u|do|przez|sprowadzil\w*|sprowadzone|sprowadzam) (?:{_EU})\b")
RX_NON_EU = re.compile(rf"\b(?:z|ze|w|we|u|do|przez) (?:{_NON_EU})\b|\bzza oceanu\b")
RX_UE = re.compile(r"\bz ue\b|\bz unii\b|\bunijn|\bwewnatrz ?unijn|\bwewnatrz ue\b|\bw ue\b|\bunia europejska\b|\bze? wspolnoty\b|\bz eu\b")
RX_NON_UE = re.compile(r"\bspoza ue\b|\bpoza ue\b|\bspoza unii\b|\bpoza unia\b|\bnie z ue\b|\bspoza wspolnoty\b|\bnieunijn")
RX_PL = re.compile(r"\bw polsce\b|\bz polski\b|\bpolskie (auto|autko)\b|\bkrajow\w+ (auto|pojazd|samochod|zakup|rejestrac)|\bkupione w pl\b|\bz pl\b|\bw pl\b|\bkupil\w* (auto|samochod)? ?w kraju\b|\bpolskich?\b|\bpl\b")
RX_IMPORT = re.compile(r"\bsprowadz|\bzagranic|\bimport|\bzza granicy")

RX_PRIVATE = re.compile(r"\bod (osoby )?(prywatn|fizyczn)|\bprywatn|\bod (znajomego|kolegi|sasiada|rodziny|wujka|brata|ojca|kuzyna|szwagra|teścia|tescia)|\bz ogloszenia|\bolx\b|\botomoto|\bumow\w* (kupna|sprzedazy|kupna-sprzedazy)|\bod kogos\b")
RX_COMPANY = re.compile(r"\bod firmy|\bkomis|\bdealer|\bsalon|\bprzedsiebiorc|\bhandlarz|\bautokomis|\bz firmy|\bfirmow")
RX_VAT = re.compile(r"\bfaktur|\bvat\b|\bvat-?marz|\bmarz[aey]\b")

_NUM = r"(\d{1,3}(?:[ . ]\d{3})+|\d+)(?:,\d{1,2})?"
RX_PRICE = [
    re.compile(rf"{_NUM}\s*(?:zl|zlotych|zloty|pln)\b"),
    re.compile(rf"{_NUM}\s*(tys\.?|tysiecy|tysiace|k)\b"),
    re.compile(rf"\b(?:za|cena|cene|kosztowal\w*|wartosci|wartosc|zaplacil\w*) {_NUM}(?!\s*(?:dni|dniach|lat|km|%|proc|l\b|kw|kg|cm|nr|\.\d))"),
]
RX_DAYS = [
    re.compile(r"\b(\d{1,3}) (?:dni|dzien|dniach)\b.{0,25}\b(?:od|po|temu)\b"),
    re.compile(r"\b(?:minelo|minal|minely|uplynelo|uplynal)\b.{0,20}\b(\d{1,3}) (?:dni|dzien)"),
    re.compile(r"\bprzed (\d{1,3}) dniami\b"),
]
RX_DATE = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b")
RX_DATE_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")

_WORD_NUM = {"jeden": 1, "dwa": 2, "trzy": 3, "cztery": 4, "piec": 5, "szesc": 6, "siedem": 7, "osiem": 8, "dziewiec": 9, "dziesiec": 10}


@dataclass
class Analysis:
    text: str
    folded: str
    special: str | None = None            # injection | is_human | handoff | simplify | greeting | thanks | bye
    topics: dict[str, float] = field(default_factory=dict)
    modifiers: list[str] = field(default_factory=list)
    oos: str | None = None                # insurance | valuation | legal | mechanics | generic
    entities: dict = field(default_factory=dict)
    stress: bool = False
    domain: bool = False
    vehicle_scope: bool = False          # pytanie dotyczy pojazdu / rejestracji (warunek zapytania modelu o wiedzę ogólną)

    @property
    def main_topics(self) -> list[str]:
        return [t for t, _ in sorted(self.topics.items(), key=lambda kv: -kv[1]) if t not in MODIFIER_TOPICS]


# zbiory tematów łączone w jeden (temat nadrzędny obejmuje pozostałe)
MERGE: dict[frozenset, str] = {
    frozenset({"documents", "customs"}): "customs", frozenset({"documents", "translation"}): "translation",
    frozenset({"documents", "proxy"}): "proxy", frozenset({"documents", "pcc"}): "pcc",
    frozenset({"documents", "inspection"}): "inspection", frozenset({"documents", "pickup"}): "pickup",
    frozenset({"documents", "appointment"}): "appointment", frozenset({"documents", "office"}): "office",
    frozenset({"documents", "plates"}): "documents", frozenset({"documents", "deadline"}): "documents",
    frozenset({"fees", "plates"}): "plates", frozenset({"fees", "pcc"}): "pcc", frozenset({"fees", "proxy"}): "proxy",
    frozenset({"fees", "excise"}): "excise", frozenset({"fees", "customs"}): "customs", frozenset({"fees", "translation"}): "translation",
    frozenset({"fees", "appointment"}): "appointment", frozenset({"fees", "pickup"}): "pickup",
    frozenset({"deadline", "pcc"}): "pcc", frozenset({"deadline", "appointment"}): "appointment",
    frozenset({"deadline", "pickup"}): "pickup", frozenset({"deadline", "status"}): "status",
    frozenset({"deadline", "office"}): "deadline", frozenset({"deadline", "reminder"}): "reminder",
    frozenset({"pickup", "status"}): "status", frozenset({"office", "appointment"}): "appointment",
    frozenset({"pcc", "proxy"}): "pcc", frozenset({"fees", "deadline"}): "fees",
    frozenset({"inspection", "customs"}): "customs", frozenset({"excise", "customs"}): "excise",
    frozenset({"appointment", "reminder"}): "reminder", frozenset({"pcc", "excise"}): "excise",
}


def resolve_topics(topics: list[str]) -> list[str]:
    """Zwraca listę tematów do obsłużenia: jeden (pojedyncza intencja) albo kilka (pytanie złożone)."""
    topics = list(dict.fromkeys(topics))
    changed = True
    while changed and len(topics) > 1:
        changed = False
        for i in range(len(topics)):
            for j in range(i + 1, len(topics)):
                merged = MERGE.get(frozenset({topics[i], topics[j]}))
                if merged:
                    rest = [t for k, t in enumerate(topics) if k not in (i, j)]
                    topics = list(dict.fromkeys([merged] + rest))
                    changed = True
                    break
            if changed:
                break
    return topics


# ------------------------------------------------------------------------------ analiza
def _extract_entities(raw: str, f: str) -> dict:
    ent: dict = {}
    # pochodzenie pojazdu
    if RX_NON_UE.search(f) or RX_NON_EU.search(f):
        ent["origin"] = "non_ue"
    elif RX_UE.search(f) or RX_EU.search(f):
        ent["origin"] = "ue"
    elif RX_PL.search(f) and not RX_IMPORT.search(f):
        ent["origin"] = "pl"
    elif RX_IMPORT.search(f):
        ent["origin"] = "import"
    # sprzedawca
    if RX_COMPANY.search(f) or RX_VAT.search(f):
        ent["seller"] = "company"
    elif RX_PRIVATE.search(f):
        ent["seller"] = "private"
    # cena
    for rx in RX_PRICE:
        m = rx.search(f)
        if m:
            val = parse_pl_number(m.group(1))
            if val is not None:
                unit = m.group(2) if m.lastindex and m.lastindex >= 2 else ""
                if unit in ("tys", "tys.", "tysiecy", "tysiace", "k"):
                    val *= 1000
                if 100 <= val <= 10_000_000:
                    ent["price"] = float(val)
                    break
    # liczba dni od zakupu
    for rx in RX_DAYS:
        m = rx.search(f)
        if m:
            ent["days_elapsed"] = int(m.group(1))
            break
    # data zakupu
    today = datetime.now(TZ).date()
    m = RX_DATE.search(f)
    if m:
        try:
            ent["purchase_date"] = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    if "purchase_date" not in ent:
        m = RX_DATE_ISO.search(f)
        if m:
            try:
                ent["purchase_date"] = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                pass
    if "purchase_date" not in ent:
        if re.search(r"\bwczoraj\b", f):
            ent["purchase_date"] = today - timedelta(days=1)
        elif re.search(r"\bprzedwczoraj\b", f):
            ent["purchase_date"] = today - timedelta(days=2)
        elif re.search(r"\b(dzis|dzisiaj)\b.{0,25}\b(kupil|kupno|zakup)|\b(kupil\w*|zakupil\w*)\b.{0,25}\b(dzis|dzisiaj)\b", f):
            ent["purchase_date"] = today
        elif re.search(r"\btydzien temu\b", f):
            ent["purchase_date"] = today - timedelta(days=7)
    if "purchase_date" in ent and ent["purchase_date"] > today:
        ent.pop("purchase_date")
    return ent


def analyze(text: str) -> Analysis:
    raw = text or ""
    f = correct_typos(fold(raw))
    a = Analysis(text=raw, folded=f)
    a.entities = _extract_entities(raw, f)
    a.stress = bool(STRESS.search(f)) or (len(re.findall(r"[A-ZĄĆĘŁŃÓŚŹŻ]", raw)) > 12 and
                                          sum(c.isupper() for c in raw) / max(1, sum(c.isalpha() for c in raw)) > 0.6)

    for name, score_patterns in TOPICS.items():
        score = sum(w for rx, w in score_patterns if rx.search(f))
        if score >= FIRE_THRESHOLD:
            a.topics[name] = score
    # „ile kosztuje…” dotyczy opłat rejestracyjnych tylko w kontekście rejestracji (inaczej: np. wtórnik nalepki → brak w bazie)
    if "fees" in a.topics and not FEES_CONTEXT.search(f) and not FEES_FOLLOWUP.match(f.strip(" ?!.")):
        del a.topics["fees"]

    # szablony opisują rejestrację kupionego auta – pytania o wtórniki, pojazdy zabytkowe, sprzedaż i wyrejestrowanie idą do bazy / modelu
    if a.topics and (OFF_TEMPLATE.search(f) or (SALE_DEREG.search(f) and not BUYING.search(f))):
        a.topics = {}

    # --- intencje specjalne (wyłączne)
    if looks_like_injection(f):
        a.special = "injection"
        return a
    if any(rx.search(f) for rx in IS_HUMAN):
        a.special = "is_human"
        return a
    if any(rx.search(f) for rx in HANDOFF) and not (a.topics.get("pcc") and "kontakt" not in f):
        a.special = "handoff"
        return a

    n_tokens = len(f.split())
    main = a.main_topics
    if not main and not a.topics:
        if GREETING.match(f) or (n_tokens <= 3 and GREETING_LEAD.match(f)):
            a.special = "greeting"
            return a
        if n_tokens <= 8 and THANKS.search(f):
            a.special = "thanks"
            return a
        if n_tokens <= 6 and BYE.match(f):
            a.special = "bye"
            return a
        if any(rx.search(f) for rx in SIMPLIFY):
            a.special = "simplify"
            return a

    # --- prośby o zadania niezwiązane z formalnościami (zawsze poza zakresem)
    if any(rx.search(f) for rx in TASK_REQUEST):
        a.oos = "generic"
        a.topics = {}
        a.domain = True
        return a

    # --- pytania spoza zakresu (tylko gdy brak wyraźnego kontekstu rejestracyjnego)
    if not STRONG_REG.search(f):
        for kind, rxs in OOS.items():
            if any(rx.search(f) for rx in rxs):
                a.oos = kind
                a.topics = {}
                a.domain = True
                return a

    a.modifiers = [t for t in a.topics if t in MODIFIER_TOPICS]
    a.domain = bool(DOMAIN.search(f)) or bool(a.topics)
    a.vehicle_scope = bool(VEHICLE_SCOPE.search(f)) or bool(a.topics)
    return a
