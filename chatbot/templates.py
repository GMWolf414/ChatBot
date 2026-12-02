"""Silnik szablonów odpowiedzi (NLG): renderowanie, źródła, kontrola aktualności.

Szablon jest używany tylko wtedy, gdy: jest włączony, powiązane fakty istnieją, są zatwierdzone,
nie zmieniły się od zatwierdzenia szablonu i (przy polityce „block”) nie wygasły.
W przeciwnym razie `render` zwraca None, a pytanie obsługuje ścieżka RAG + model (ADR-001).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .config import Runtime
from .knowledge import Fact, KnowledgeBase
from .seed_templates import ZAKRES
from .storage import Storage, text_hash


class _Safe(dict):
    def __missing__(self, key):  # brakująca zmienna zostaje w tekście zamiast powodować wyjątek
        return "{" + key + "}"


@dataclass
class Rendered:
    key: str
    text: str
    facts: list[Fact] = field(default_factory=list)


class TemplateEngine:
    def __init__(self, storage: Storage, kb: KnowledgeBase):
        self.storage = storage
        self.kb = kb

    def render(self, key: str, rt: Runtime, version: str = "A", **vars) -> Rendered | None:
        t = self.storage.get_template(key)
        if not t or not t["enabled"]:
            return None
        policy = rt["expired_policy"]
        facts: list[Fact] = []
        for fid in t["facts"]:
            f = self.kb.get(fid, policy)
            raw = self.storage.get_fact(fid)
            if f is None or raw is None or t["fact_hashes"].get(fid) != text_hash(raw["content"]):
                return None  # fakt nieaktualny / niezatwierdzony / zmieniony po zatwierdzeniu szablonu
            facts.append(f)
        body = (t["text_b"] if version == "B" and t["text_b"] else t["text_a"])
        ctx = _Safe(
            kontakt=rt.contact, url_urzad=rt["official_url"], zakres=ZAKRES, org=rt["org_name"],
            zrodlo=self.kb.source_line(facts), pcc_linia="", ocena_terminu="", ocena_stres="", pcc_stres="",
            korekta="", pcc_wstep="", opis="", typy="", limit="", minuty="", temat="", tresc="",
        )
        ctx.update({k: v for k, v in vars.items() if v is not None})
        text = body.format_map(ctx)
        expired = [f for f in facts if f.expired]
        if expired:
            text += ("\n\nUwaga: data ważności informacji minęła ("
                     + ", ".join(f"{f.id}: {f.valid_str()}" for f in expired)
                     + ") — zweryfikuj odpowiedź w oficjalnym źródle.")
        return Rendered(key=key, text=text.strip(), facts=facts)
