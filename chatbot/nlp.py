"""Przygotowanie tekstu: normalizacja, tokenizacja, wyszukiwanie leksykalne, wykrywanie danych osobowych.

Bez ciężkich zależności (bez spaCy/sklearn): wyszukiwanie opiera się na TF-IDF z n-gramów znakowych,
co dobrze znosi polską fleksję, literówki („dokumnetów”) i skróty („rej auta”).
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

_PL = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzACELNOSZZ")

STOPWORDS = set("""
a aby ale am bo by byc byl byla bylo co czy do dla go i ich ja jak jako jest jestem juz ją je jej jego
jezeli jesli kiedy kto ma mam mi mnie moge mozna musze my na nad nam nas nie nic o od oraz po pod przez przy
sie ta tak tam te to tu ty u w we wiec z za ze zeby oraz mu mnie mnie sa są ten tym tych tez teraz pan pani
prosze prosz chce chcialbym chcialabym czesc hej witam dzien dobry
""".split())


# Znaki niewidoczne (zero-width, kierunku tekstu, soft hyphen…) służą do „rozbijania” słów kluczowych, np. „ig\u200bnoruj”.
_INVISIBLE = re.compile("[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0]")
# Litery cyrylicy i greki wyglądające jak łacińskie – używane do omijania filtrów („ignоruj” z cyrylicznym „о”).
_CONFUSABLES = str.maketrans({
    "а": "a", "в": "b", "е": "e", "к": "k", "м": "m", "н": "h", "о": "o", "р": "p", "с": "c", "т": "t", "у": "y", "х": "x",
    "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "ԛ": "q", "ԝ": "w", "ё": "e",
    "α": "a", "β": "b", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ο": "o", "ρ": "p", "τ": "t", "υ": "u", "χ": "x",
})


def strip_invisible(text: str) -> str:
    return _INVISIBLE.sub("", text or "")


def fold(text: str) -> str:
    """Małe litery, bez polskich znaków diakrytycznych i znaków niewidocznych, litery cyrylicy/greki → łacińskie, białe znaki."""
    text = strip_invisible(unicodedata.normalize("NFKC", text or "")).lower().translate(_CONFUSABLES)
    text = text.translate(_PL).replace("ł", "l")
    text = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", text).strip()


def strip_emoji(text: str) -> str:
    return re.sub(r"[\U0001F000-\U0001FAFF☀-➿️‍]", "", text or "")


def preprocess(text: str) -> str:
    """Czyści wiadomość użytkownika: znaki sterujące, zbędne spacje, powtórzenia znaków interpunkcyjnych."""
    text = strip_invisible(text or "")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
    text = re.sub(r"[ \t ]+", " ", text).strip()
    return text


def tokens(text: str, keep_stop: bool = False) -> list[str]:
    toks = re.findall(r"[a-z0-9]+", fold(text))
    return toks if keep_stop else [t for t in toks if t not in STOPWORDS and len(t) > 1]


def _ngrams(token: str, sizes=(3, 4)) -> list[str]:
    padded = f"_{token}_"
    grams = []
    for n in sizes:
        if len(padded) < n:
            continue
        grams += [padded[i:i + n] for i in range(len(padded) - n + 1)]
    return grams


def _features(text: str) -> Counter:
    feats: Counter = Counter()
    for t in tokens(text):
        feats.update(_ngrams(t))
        if t.isdigit() or any(ch.isdigit() for ch in t):
            feats["#" + t] += 3  # liczby (30, 14, 66) są ważne – dopasowanie dosłowne
    return feats


class LexicalIndex:
    """Mały indeks TF-IDF (cosinus) po n-gramach znakowych."""

    def __init__(self, docs: dict[str, str]):
        self.ids = list(docs)
        self.vectors: list[dict[str, float]] = []
        feats = [_features(t) for t in docs.values()]
        n = max(len(feats), 1)
        df: Counter = Counter()
        for f in feats:
            df.update(f.keys())
        self.idf = {g: math.log((1 + n) / (1 + c)) + 1.0 for g, c in df.items()}
        for f in feats:
            self.vectors.append(self._weigh(f))

    def _weigh(self, feats: Counter) -> dict[str, float]:
        v = {g: (1 + math.log(c)) * self.idf.get(g, 1.0) for g, c in feats.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {g: x / norm for g, x in v.items()}

    def scores(self, query: str) -> dict[str, float]:
        qv = self._weigh(_features(query))
        out = {}
        for fid, dv in zip(self.ids, self.vectors):
            small, big = (qv, dv) if len(qv) < len(dv) else (dv, qv)
            out[fid] = sum(w * big.get(g, 0.0) for g, w in small.items())
        return out


# ------------------------------------------------------------------------------ dane osobowe
def _pesel_ok(s: str) -> bool:
    if not re.fullmatch(r"\d{11}", s):
        return False
    w = [1, 3, 7, 9, 1, 3, 7, 9, 1, 3]
    return (10 - sum(int(d) * k for d, k in zip(s[:10], w)) % 10) % 10 == int(s[10])


_PII_PATTERNS = [
    ("e-mail", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("IBAN/konto", re.compile(r"\b(?:PL)?\s?\d{2}(?:[ -]?\d{4}){6}\b", re.I)),
    ("VIN", re.compile(r"\b(?![A-Z]+\b)(?=[A-HJ-NPR-Z0-9]*\d)[A-HJ-NPR-Z0-9]{17}\b", re.I)),
    ("dowód osobisty", re.compile(r"\b[A-Z]{3}\s?\d{6}\b")),
    ("telefon", re.compile(r"(?<!\d)(?:\+48[\s-]?)?(?:\d{3}[\s-]?\d{3}[\s-]?\d{3})(?!\d)")),
]


def redact_pii(text: str) -> tuple[str, list[str]]:
    """Zastępuje wykryte dane osobowe znacznikami. Zwraca (tekst, lista typów wykrytych danych)."""
    found: list[str] = []
    out = text or ""

    def pesel_sub(m: re.Match) -> str:
        if _pesel_ok(m.group(0)):
            found.append("PESEL")
            return "[PESEL usunięty]"
        return m.group(0)

    out = re.sub(r"(?<!\d)\d{11}(?!\d)", pesel_sub, out)
    for name, rx in _PII_PATTERNS:
        def sub(m: re.Match, name=name) -> str:
            found.append(name)
            return f"[{name} usunięty]"
        out = rx.sub(sub, out)
    return out, sorted(set(found))


# ------------------------------------------------------------------------------ liczby i daty
def parse_pl_number(s: str) -> float | None:
    """„22 000”, „22.000”, „22000,50” → float."""
    s = s.replace(" ", " ").strip()
    s = re.sub(r"(?<=\d)[ .](?=\d{3}(?!\d))", "", s)
    s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def fmt_pln(x: float) -> str:
    """Format kwoty po polsku: 22 000 zł, 66,50 zł."""
    if abs(x - round(x)) < 0.005:
        s = f"{int(round(x)):,}".replace(",", " ")
    else:
        s = f"{x:,.2f}".replace(",", " ").replace(".", ",")
    return f"{s} zł"
