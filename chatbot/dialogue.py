"""Zarządzanie dialogiem i pamięć rozmowy (sloty, wygasanie sesji, limit wiadomości).

Zgodnie z Pracownią pamięci (docs/zrodla/06_pamiec_adr_dokument.json):
  * sesja wygasa po 30 min bezczynności (maks. 4 godziny) i po wygaśnięciu NIC nie jest przenoszone do nowej sesji
    (kierunek, zgoda, numer, wniosek = nie – ADR-003: brak profilu użytkownika),
  * pamięć rozmowy = sloty (rodzaj sprawy) + ostatnie N wiadomości,
  * limit 30 wiadomości na godzinę z jednej sesji (OWASP LLM04).
"""
from __future__ import annotations

import random
import time
import uuid
from dataclasses import dataclass, field

from .config import Runtime

SLOT_KEYS = ("origin", "seller", "price", "purchase_date")

TOPIC_KEYWORDS = {
    "documents": "dokumenty potrzebne do rejestracji", "fees": "opłaty koszt rejestracji tablice", "plates": "tablice opłaty rejestracja",
    "deadline": "termin rejestracji dni", "office": "właściwy urząd wydział komunikacji", "pcc": "podatek PCC-3 deklaracja",
    "proxy": "pełnomocnik pełnomocnictwo opłata skarbowa", "pickup": "stały dowód rejestracyjny pozwolenie czasowe odbiór",
    "translation": "tłumaczenie przysięgłe dokumenty zagraniczne", "excise": "akcyza AKC-U/S sprowadzenie",
    "customs": "odprawa celna spoza UE sprowadzenie", "inspection": "badanie techniczne przegląd",
    "appointment": "wizyta urząd termin", "status": "status sprawy dowód rejestracyjny", "reminder": "terminy przypomnienie",
}


@dataclass
class Session:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started_at: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)
    prompt_version: str = "A"
    slots: dict = field(default_factory=dict)
    pending: str | None = None          # temat czekający na doprecyzowanie (np. „documents” po pytaniu o pochodzenie auta)
    last_topic: str | None = None
    history: list[dict] = field(default_factory=list)   # {"role","text", + metadane UI}
    sent: list[float] = field(default_factory=list)     # znaczniki czasu wiadomości użytkownika
    logged: bool = False                # czy rozmowa została już zapisana w bazie
    dry: bool = False                   # tryb próbny (testy w panelu): bez zapisów i statystyk
    force_mode: str = ""                # wymusza tryb odpowiedzi (llm / hybrid / templates) – tylko testy w panelu

    def touch(self, now: float | None = None) -> None:
        self.last_active = now if now is not None else time.time()


def choose_prompt_version(rt: Runtime) -> str:
    mode = rt["prompt_mode"]
    return random.choice(["A", "B"]) if mode == "AB" else (mode if mode in ("A", "B") else "A")


def is_expired(s: Session, rt: Runtime, now: float | None = None) -> bool:
    now = now if now is not None else time.time()
    return (now - s.last_active > rt["session_idle_min"] * 60) or (now - s.started_at > rt["session_max_hours"] * 3600)


def rate_check(s: Session, rt: Runtime, now: float | None = None) -> tuple[bool, int]:
    """(czy wolno wysłać, ile minut do zwolnienia limitu). Okno przesuwne 60 min."""
    now = now if now is not None else time.time()
    s.sent = [t for t in s.sent if now - t < 3600]
    limit = int(rt["rate_limit_per_hour"])
    if len(s.sent) >= limit:
        wait = int((s.sent[0] + 3600 - now) // 60) + 1
        return False, max(wait, 1)
    return True, 0


def update_slots(s: Session, entities: dict) -> None:
    """Zapamiętuje rodzaj sprawy z ostatniej wiadomości. Nowe pochodzenie auta nadpisuje stare."""
    for k in SLOT_KEYS:
        if k in entities and entities[k] is not None:
            # „import” (nie wiadomo, skąd) nie może nadpisać już ustalonego UE / spoza UE
            if k == "origin" and entities[k] == "import" and s.slots.get("origin") in ("ue", "non_ue"):
                continue
            s.slots[k] = entities[k]


def describe_slots(slots: dict) -> str:
    from .prompts import ORIGIN_DESC, SELLER_DESC

    parts = []
    if slots.get("origin"):
        parts.append(ORIGIN_DESC.get(slots["origin"], ""))
    if slots.get("seller"):
        parts.append(SELLER_DESC.get(slots["seller"], ""))
    return ", ".join(p for p in parts if p) or "rodzaj sprawy"
