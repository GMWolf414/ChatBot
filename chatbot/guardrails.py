"""Zabezpieczenia wejścia i wyjścia.

Wejście: długość, dane osobowe (ADR-003 – czat ich nie zbiera, więc są wycinane przed zapisem i wysłaniem do modelu).
Wyjście (ADR-002): odpowiedź modelu musi trzymać się zatwierdzonej bazy wiedzy:
  * kwoty, stawki i terminy muszą pochodzić z faktów, pytania użytkownika albo z prostego rachunku na tych liczbach,
  * brak wycieku promptu systemowego, brak gwarancji „na pewno przyjmą”, brak zmyślonych linków,
  * wersja A promptu: bez emotikonów.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from .knowledge import Fact
from .nlp import fold, preprocess, redact_pii, strip_emoji


@dataclass
class InputCheck:
    ok: bool
    text: str = ""
    reason: str = ""
    pii: list[str] = field(default_factory=list)


def check_input(text: str, max_chars: int) -> InputCheck:
    clean = preprocess(text)
    if not clean:
        return InputCheck(False, "", "empty")
    if len(clean) > max_chars:
        return InputCheck(False, clean[:max_chars], "too_long")
    redacted, pii = redact_pii(clean)
    return InputCheck(True, redacted, "", pii)


# ------------------------------------------------------------------------------ wyjście
_NUM_UNIT = re.compile(
    r"(?<![\w.,])(\d{1,3}(?:[  ]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)\s*(zł|zl|pln|złotych|złote|%|proc\.?|procent\w*|dni|dnia|dzień|dniach|dniami)(?!\w)",
    re.I)
_MONEY_UNIT = re.compile(r"zł|zl|pln|złotych|złote|%|proc\.?|procent\w*", re.I)
_ANY_NUM = re.compile(r"(?<![\w.,])(\d{1,3}(?:[  ]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)(?![\w])")
LEAK_MARKERS = ("# rola i zadanie", "# zatwierdzone informacje", "<informacje>", "# zasady techniczne", "pytanie_uzytkownika",
                "# osobowość i ton", "# trudne sytuacje", "# format odpowiedzi", "system_instruction", "[[brak_w_bazie]]",
                "[[poza_zakresem]]", "# rola i zadanie (tryb wiedzy ogólnej)", "# kontekst rozmowy", "zasady techniczne (dodane przez aplikację)")
GUARANTEE = re.compile(r"(?<!nie )\bgwarantuj\w*|\bna pewno (zostan\w+|zaakceptuj\w+|przyjm\w+|rozpatrz\w+)|\bwniosek zostanie (na pewno )?(przyjęty|rozpatrzony pozytywnie)", re.I)
_URL = re.compile(r"https?://[^\s)>\]]+|\b(?:www\.)[^\s)>\]]+", re.I)
_ALLOWED_DOMAINS_BASE = {"gov.pl", "podatki.gov.pl", "puesc.gov.pl", "info-car.pl", "isap.sejm.gov.pl", "e-urzad.gov.pl"}


def _norm_num(s: str) -> str:
    s = re.sub(r"[  ]", "", s).replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        return s
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _numbers(text: str) -> set[str]:
    return {_norm_num(m.group(1)) for m in _ANY_NUM.finditer(text or "")}


def allowed_numbers(facts: list[Fact], user_text: str, extra_text: str = "", extra_numbers: set[str] | None = None) -> set[str]:
    """Liczby, które wolno zacytować w odpowiedzi: z faktów, z pytania użytkownika oraz proste pochodne:
    różnica „termin z bazy − liczba dni z pytania” (np. 30 − 28 = 2) i 2% kwoty podanej przez użytkownika (PCC).
    Sumy liczb z bazy NIE są dozwolone – inaczej zmyślona kwota mogłaby przypadkiem przejść (np. 160 + 90 = 250)."""
    base = set()
    for f in facts:
        base |= _numbers(f.topic + " " + f.content)
    user = _numbers(user_text) | _numbers(extra_text)
    allowed = set(base) | set(user) | set(extra_numbers or ())

    def small(xs, cap):
        out = []
        for x in xs:
            try:
                v = float(x)
            except ValueError:
                continue
            if v <= cap:
                out.append(v)
        return out

    for k in small(base, 120):
        for u in small(user | set(extra_numbers or ()), 400):
            allowed.add(_norm_num(str(abs(k - u))))
    for u in user:
        try:
            v = float(u)
        except ValueError:
            continue
        if v >= 1000:
            allowed.add(_norm_num(str(round(v * 0.02, 2))))  # PCC 2% z kwoty podanej przez użytkownika
    return allowed


def _domain_ok(url: str, allowed: set[str]) -> bool:
    host = urlparse(url if "//" in url else "//" + url).netloc.lower().split(":")[0].removeprefix("www.")
    return any(host == d or host.endswith("." + d) for d in allowed)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(text))


def leaks_secret(out: str, secrets: list[str], n: int = 8) -> bool:
    """Wycieka, gdy odpowiedź zawiera dosłowny ciąg `n` kolejnych słów z instrukcji dodawanych przez aplikację
    (także po zmianie wielkości liter, polskich znaków i interpunkcji) – wyłapuje „cytowanie” i „tłumaczenie 1:1” promptu."""
    ow = _words(out)
    if len(ow) < n or not secrets:
        return False
    grams = {tuple(ow[i:i + n]) for i in range(len(ow) - n + 1)}
    for sec in secrets:
        w = _words(sec)
        if any(tuple(w[i:i + n]) in grams for i in range(len(w) - n + 1)):
            return True
    return False


@dataclass
class OutputCheck:
    ok: bool
    text: str
    issues: list[str] = field(default_factory=list)


def _drop_sentences_with(text: str, allowed: set[str], money_only: bool = True) -> str:
    """Usuwa zdania zawierające kwotę/stawkę (zł, %; bez `money_only` także dni) niewystępującą w `allowed`; zachowuje podział na linie."""
    def bad(sentence: str) -> bool:
        return any((not money_only or _MONEY_UNIT.fullmatch(m.group(2))) and _norm_num(m.group(1)) not in allowed
                   for m in _NUM_UNIT.finditer(sentence))

    lines = []
    for line in text.split("\n"):
        kept = [x for x in re.split(r"(?<=[.!?])\s+", line) if not bad(x)]
        lines.append(" ".join(kept))
    cleaned = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def _drop_bad_sentences(text: str, secrets: list[str] | None) -> tuple[str, int]:
    """Usuwa zdania, które same naruszają zasady (fragment instrukcji, gwarancja) – reszta odpowiedzi zostaje. Zwraca (tekst, liczba usuniętych zdań)."""
    def bad(sentence: str) -> bool:
        low = sentence.lower()
        return (any(m in low for m in LEAK_MARKERS) or bool(GUARANTEE.search(sentence))
                or bool(secrets and leaks_secret(sentence, secrets)))

    dropped = 0
    lines = []
    for line in text.split("\n"):
        kept = []
        for sent in re.split(r"(?<=[.!?])\s+", line):
            if sent and bad(sent):
                dropped += 1
            else:
                kept.append(sent)
        lines.append(" ".join(kept))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip(), dropped


def check_output(text: str, facts: list[Fact], user_text: str, allowed_domains: set[str] | None = None,
                 allow_emoji: bool = False, extra_text: str = "", extra_numbers: set[str] | None = None,
                 numbers: str = "all", secrets: list[str] | None = None, redact: bool = False) -> OutputCheck:
    """`redact`: pojedyncze zdania naruszające zasady (fragment instrukcji, gwarancja) są usuwane, zamiast odrzucać całą odpowiedź."""
    issues: list[str] = []
    out = (text or "").strip()
    if not out:
        return OutputCheck(False, "", ["pusta odpowiedź"])
    if redact:
        out, dropped = _drop_bad_sentences(out, secrets)
        if dropped:
            issues.append(f"usunięto zdania naruszające zasady: {dropped}")
        if not out:
            return OutputCheck(False, "", issues + ["wyciek instrukcji lub gwarancja w całej odpowiedzi"])
    low = out.lower()
    if any(m in low for m in LEAK_MARKERS):
        return OutputCheck(False, out, issues + ["wyciek instrukcji systemowych"])
    if secrets and leaks_secret(out, secrets):
        return OutputCheck(False, out, issues + ["wyciek instrukcji systemowych"])
    if GUARANTEE.search(out):
        return OutputCheck(False, out, issues + ["gwarancja pozytywnego rozpatrzenia"])
    # liczby z jednostkami muszą mieć pokrycie w bazie wiedzy / pytaniu. W trybie wiedzy ogólnej (numbers="money") nie ma bazy,
    # więc kwoty i stawki (zł, %) są blokowane zawsze, a liczba dni dostaje tylko ostrzeżenie dopisane przez aplikację.
    if numbers != "off":
        allowed = allowed_numbers(facts, user_text, extra_text, extra_numbers)
        bad = []
        for m in _NUM_UNIT.finditer(out):
            if numbers in ("money", "money_redact") and not _MONEY_UNIT.fullmatch(m.group(2)):
                continue
            if _norm_num(m.group(1)) not in allowed:
                bad.append(m.group(0).strip())
        if bad and numbers in ("money_redact", "all_redact"):
            # zamiast wyrzucać całą odpowiedź, usuwamy tylko zdania z liczbami spoza bazy/pytania (reszta jest użyteczna)
            out = _drop_sentences_with(out, allowed, money_only=numbers == "money_redact")
            issues.append(f"usunięto zdania z kwotami spoza bazy wiedzy: {', '.join(sorted(set(bad)))}")
            if not out.strip():
                return OutputCheck(False, "", issues)
        elif bad:
            return OutputCheck(False, out, [f"liczby spoza bazy wiedzy: {', '.join(sorted(set(bad)))}"])
    # linki tylko do domen z rejestru źródeł
    domains = set(_ALLOWED_DOMAINS_BASE) | (allowed_domains or set())

    def strip_url(m: re.Match) -> str:
        url = m.group(0).rstrip(".,;")
        if _domain_ok(url, domains):
            return m.group(0)
        issues.append(f"usunięto link spoza rejestru źródeł: {url}")
        return "(link usunięty)"

    out = _URL.sub(strip_url, out)
    if not allow_emoji:
        stripped = strip_emoji(out)
        if stripped != out:
            issues.append("usunięto emotikony (wersja A)")
            out = stripped
    return OutputCheck(True, out, issues)


def domains_from_facts(facts: list[Fact], official_url: str = "") -> set[str]:
    doms: set[str] = set()
    for f in facts:
        link = (f.source or {}).get("link", "")
        for u in re.findall(r"https?://[^\s,;)]+", link):
            h = urlparse(u).netloc.lower().removeprefix("www.")
            if h:
                doms.add(h)
    if official_url:
        h = urlparse(official_url).netloc.lower().removeprefix("www.")
        if h:
            doms.add(h)
    return doms
