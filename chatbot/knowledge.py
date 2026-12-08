"""Baza wiedzy (zatwierdzone informacje W1–W7 + rejestr źródeł) i wyszukiwanie fragmentów.

Wyszukiwanie: leksykalne (TF-IDF z n-gramów znakowych) i/lub semantyczne (embeddingi modelu (OpenRouter) zapisane
w lokalnej bazie wektorowej SQLite). Tryb „hybrid” łączy oba. Przy awarii embeddingów wyszukiwanie
automatycznie wraca do trybu leksykalnego (bezpiecznik 10 min), więc użytkownik nigdy nie widzi błędu.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Callable

import numpy as np

from .nlp import LexicalIndex
from .storage import TZ, Storage, text_hash


@dataclass
class Fact:
    id: str
    topic: str
    content: str
    source: dict | None
    valid_to: date | None
    status: str
    stories: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def expired(self) -> bool:
        return bool(self.valid_to and self.valid_to < datetime.now(TZ).date())

    @property
    def days_left(self) -> int | None:
        return (self.valid_to - datetime.now(TZ).date()).days if self.valid_to else None

    @property
    def short_source(self) -> str:
        if not self.source:
            return ""
        return self.source.get("short") or self.source.get("title", "")

    def valid_str(self) -> str:
        return self.valid_to.strftime("%d.%m.%Y") if self.valid_to else "brak daty"


@dataclass
class Hit:
    fact: Fact
    score: float          # 0..1 względem najlepszego trafienia
    lexical: float        # surowy cosinus leksykalny (do progu „brak informacji”)
    semantic: float | None = None


def _parse_date(s: str | None) -> date | None:
    try:
        return datetime.strptime(s, "%Y-%m-%d").date() if s else None
    except ValueError:
        return None


class KnowledgeBase:
    def __init__(self, storage: Storage, embedder: Callable[[list[str], str], list[list[float]]] | None = None):
        self.storage = storage
        self.embedder = embedder
        self._index: LexicalIndex | None = None
        self._index_sig: tuple | None = None
        self._emb_fail_until = 0.0
        self.last_embedding_error = ""

    # ------------------------------------------------------------------ dostęp do faktów
    def facts(self, usable_only: bool = True, expired_policy: str = "warn") -> list[Fact]:
        sources = {s["id"]: s for s in self.storage.list_sources()}
        out = []
        for r in self.storage.list_facts():
            f = Fact(id=r["id"], topic=r["topic"], content=r["content"], source=sources.get(r["source_id"]),
                     valid_to=_parse_date(r["valid_to"]), status=r["status"], stories=r["stories"] or "")
            if usable_only:
                if f.status != "approved" or f.source is None or f.valid_to is None:
                    continue
                if expired_policy == "block" and f.expired:
                    continue
            out.append(f)
        return out

    def get(self, fact_id: str, expired_policy: str = "warn") -> Fact | None:
        for f in self.facts(True, expired_policy):
            if f.id == fact_id:
                return f
        return None

    # ------------------------------------------------------------------ wyszukiwanie
    def _lex(self, facts: list[Fact]) -> LexicalIndex:
        sig = tuple((f.id, text_hash(f.topic + f.content)) for f in facts)
        if self._index is None or sig != self._index_sig:
            self._index = LexicalIndex({f.id: f"{f.topic}. {f.content}" for f in facts})
            self._index_sig = sig
        return self._index

    def ensure_embeddings(self, model: str, facts: list[Fact] | None = None) -> tuple[int, str]:
        """Liczy brakujące/nieaktualne embeddingi faktów. Zwraca (liczba policzonych, komunikat błędu)."""
        if not self.embedder:
            return 0, "brak klucza API"
        facts = facts if facts is not None else self.facts(True)
        have = self.storage.get_embeddings(model)
        todo = [f for f in facts if have.get(f.id, ("", b""))[0] != text_hash(f.topic + f.content)]
        if not todo:
            return 0, ""
        try:
            vecs = self.embedder([f"{f.topic}. {f.content}" for f in todo], "RETRIEVAL_DOCUMENT")
            for f, v in zip(todo, vecs):
                arr = np.asarray(v, dtype=np.float32)
                arr = arr / (np.linalg.norm(arr) or 1.0)
                self.storage.put_embedding(f.id, model, text_hash(f.topic + f.content), arr.tobytes(), arr.size)
            self.last_embedding_error = ""
            return len(todo), ""
        except Exception as e:  # noqa: BLE001 – każdy błąd API = tryb leksykalny
            self.last_embedding_error = f"{type(e).__name__}: {e}"[:300]
            self._emb_fail_until = time.time() + 600
            return 0, self.last_embedding_error

    def _semantic(self, query: str, facts: list[Fact], model: str) -> dict[str, float] | None:
        if not self.embedder or time.time() < self._emb_fail_until:
            return None
        _, err = self.ensure_embeddings(model, facts)
        if err:
            return None
        have = self.storage.get_embeddings(model)
        try:
            q = np.asarray(self.embedder([query], "RETRIEVAL_QUERY")[0], dtype=np.float32)
        except Exception as e:  # noqa: BLE001
            self.last_embedding_error = f"{type(e).__name__}: {e}"[:300]
            self._emb_fail_until = time.time() + 600
            return None
        q = q / (np.linalg.norm(q) or 1.0)
        out = {}
        for f in facts:
            row = have.get(f.id)
            if row:
                out[f.id] = float(np.dot(q, np.frombuffer(row[1], dtype=np.float32)))
        return out or None

    def search(self, query: str, k: int = 4, mode: str = "auto", embedding_model: str = "openai/text-embedding-3-small",
               expired_policy: str = "warn") -> list[Hit]:
        facts = self.facts(True, expired_policy)
        if not facts or not query.strip():
            return []
        lex = self._lex(facts).scores(query)
        want_sem = mode in ("embeddings", "hybrid") or (mode == "auto" and self.embedder is not None)
        sem = self._semantic(query, facts, embedding_model) if want_sem else None
        lex_max = max(lex.values()) or 1.0
        hits = []
        if sem:
            s_vals = list(sem.values())
            s_min, s_max = min(s_vals), max(s_vals)
            span = (s_max - s_min) or 1.0
        for f in facts:
            ln = lex.get(f.id, 0.0) / lex_max
            if sem and f.id in sem:
                sn = (sem[f.id] - s_min) / span
                combined = sn if mode == "embeddings" else 0.5 * ln + 0.5 * sn
            else:
                combined = ln
            hits.append(Hit(fact=f, score=combined, lexical=lex.get(f.id, 0.0), semantic=sem.get(f.id) if sem else None))
        hits.sort(key=lambda h: h.score, reverse=True)
        top = hits[0].score or 1.0
        return [Hit(h.fact, h.score / top, h.lexical, h.semantic) for h in hits[:k] if h.score > 0]

    # ------------------------------------------------------------------ źródła w odpowiedziach
    @staticmethod
    def source_refs(facts: list[Fact]) -> list[dict]:
        seen, out = set(), []
        for f in facts:
            if not f.source:
                continue
            key = (f.source["id"], f.id)
            if key in seen:
                continue
            seen.add(key)
            out.append({"fact": f.id, "topic": f.topic, "title": f.source["title"], "short": f.short_source,
                        "link": f.source.get("link", ""), "valid_to": f.valid_str(), "expired": f.expired})
        return out

    @staticmethod
    def source_line(facts: list[Fact]) -> str:
        names: list[str] = []
        for f in facts:
            if f.short_source and f.short_source not in names:
                names.append(f.short_source)
        return ("Źródło: " + "; ".join(names) + ".") if names else ""
