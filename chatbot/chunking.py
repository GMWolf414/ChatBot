"""Import dokumentów do bazy wiedzy: czyszczenie tekstu i dzielenie na fragmenty.

Parametry domyślne pochodzą z Pracowni pamięci zespołu: tryb „akapity”, rozmiar 40 słów, nakładka 8 słów,
czyszczenie: puste linie, spacje, numery stron, dzielenie wyrazów.
Wynik to PROPOZYCJE faktów – administrator je przegląda, edytuje i zatwierdza (status „do weryfikacji”).
"""
from __future__ import annotations

import re


def clean_text(text: str, empty: bool = True, spaces: bool = True, pages: bool = True, hyphen: bool = True) -> str:
    out = text.replace("\r\n", "\n").replace("\r", "\n")
    if pages:  # „Strona 3”, „- 3 -”, „3 / 12”, samotne numery stron
        out = re.sub(r"(?im)^\s*(strona|str\.?)\s*\d+(\s*(z|/)\s*\d+)?\s*$", "", out)
        out = re.sub(r"(?m)^\s*[-–—]?\s*\d{1,3}\s*[-–—]?\s*$", "", out)
        out = re.sub(r"(?m)^\s*\d{1,3}\s*/\s*\d{1,3}\s*$", "", out)
    if hyphen:  # „rejestra-\ncja” → „rejestracja”
        out = re.sub(r"(\w)-\n(\w)", r"\1\2", out)
    if spaces:
        out = re.sub(r"[ \t ]+", " ", out)
        out = re.sub(r" *\n *", "\n", out)
    if empty:
        out = re.sub(r"\n{3,}", "\n\n", out).strip()
    return out


def _sentences(par: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?;])\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ0-9„\"(])", par) if s.strip()]


def chunk_text(text: str, mode: str = "akapity", size: int = 40, overlap: int = 8) -> list[str]:
    """mode: akapity (akapit = fragment; dłuższe dzielone na zdania do `size` słów z nakładką),
    zdania (zdania łączone do `size` słów), okno (stałe okno `size` słów przesuwane o size-overlap)."""
    size = max(5, int(size))
    overlap = max(0, min(int(overlap), size - 1))
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []

    def pack(units: list[str]) -> list[str]:
        out, cur, cur_n = [], [], 0
        for u in units:
            n = len(u.split())
            if cur and cur_n + n > size:
                out.append(" ".join(cur))
                tail = " ".join(" ".join(cur).split()[-overlap:]) if overlap else ""
                cur, cur_n = ([tail] if tail else []), len(tail.split())
            cur.append(u)
            cur_n += n
        if cur:
            out.append(" ".join(cur))
        return out

    if mode == "okno":
        words = " ".join(paragraphs).split()
        step = max(1, size - overlap)
        for i in range(0, len(words), step):
            chunks.append(" ".join(words[i:i + size]))
            if i + size >= len(words):
                break
    elif mode == "zdania":
        chunks = pack([s for p in paragraphs for s in _sentences(p)])
    else:  # akapity
        for p in paragraphs:
            chunks += [p] if len(p.split()) <= size else pack(_sentences(p))
    return [c.strip() for c in chunks if c.strip()]
