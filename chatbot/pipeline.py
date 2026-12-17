"""Orkiestrator: „droga wiadomości” z modelu chatbota (docs/zrodla/05_model_chatbota.json).

Użytkownik → kanał → zabezpieczenia wejścia → przygotowanie tekstu → klasyfikator intencji i encje → zarządzanie dialogiem →
   · znana intencja  → szablony odpowiedzi (NLG)
   · pozostałe       → wyszukiwanie w bazie wiedzy → model językowy (OpenRouter) → zabezpieczenia wyjścia
→ wysłanie odpowiedzi (+ przekazanie człowiekowi, gdy asystent nie zna odpowiedzi).

`Pipeline.run()` jest generatorem zdarzeń (kind, payload):
  ("chunk", str)    – fragment odpowiedzi do wyświetlenia (strumieniowanie)
  ("replace", str)  – zastąpienie całego dotychczasowego tekstu (np. po odrzuceniu przez zabezpieczenia wyjścia)
  ("expired", str)  – sesja wygasła (UI zaczyna nową rozmowę)
  ("final", Reply)  – gotowa odpowiedź z metadanymi (źródła, szybkie odpowiedzi, id wiadomości)
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Iterator
from urllib.parse import urlparse

from . import tools
from .config import Runtime
from .dialogue import TOPIC_KEYWORDS, Session, choose_prompt_version, describe_slots, is_expired, rate_check, update_slots
from .guardrails import check_input, check_output, domains_from_facts
from .intents import Analysis, analyze, resolve_topics
from .knowledge import Fact, Hit, KnowledgeBase
from .llm import LLMError, StreamInfo, get_client
from .nlp import fold, tokens
from .prompts import (NO_ANSWER, OFF_TOPIC, RETRY_NUDGE, build_general_prompt, build_system_prompt, history_to_contents,
                      secret_texts)
from .storage import Storage
from .templates import Rendered, TemplateEngine

MAIN_CHIPS = ["Jakie dokumenty są potrzebne?", "Ile kosztuje rejestracja?", "Ile mam czasu na rejestrację?",
              "Czy muszę zapłacić PCC?", "Auto sprowadzone z zagranicy", "Kontakt z pracownikiem"]
FOLLOWUPS = {
    "documents": ["Ile kosztuje rejestracja?", "Ile mam czasu na rejestrację?", "Czy muszę zapłacić PCC?"],
    "fees": ["Jakie dokumenty są potrzebne?", "Ile mam czasu na rejestrację?", "Czy muszę zapłacić PCC?"],
    "plates": ["Jakie dokumenty są potrzebne?", "Ile mam czasu na rejestrację?", "Czy muszę zapłacić PCC?"],
    "deadline": ["Jakie dokumenty są potrzebne?", "Czy muszę zapłacić PCC?", "Do jakiego urzędu iść?"],
    "office": ["Jakie dokumenty są potrzebne?", "Jak umówić wizytę?", "Ile kosztuje rejestracja?"],
    "pcc": ["Jak złożyć deklarację PCC-3?", "Ile mam czasu na rejestrację?", "Jakie dokumenty są potrzebne?"],
    "proxy": ["Jakie dokumenty są potrzebne?", "Jak odebrać dowód rejestracyjny?", "Ile kosztuje rejestracja?"],
    "pickup": ["Ile mam czasu na rejestrację?", "Czy muszę zapłacić PCC?", "Kontakt z pracownikiem"],
    "excise": ["Czy potrzebne jest tłumaczenie dokumentów?", "Czy potrzebne jest badanie techniczne?", "Ile mam czasu na rejestrację?"],
    "translation": ["Co z akcyzą?", "Czy potrzebne jest badanie techniczne?", "Ile mam czasu na rejestrację?"],
    "customs": ["Co z akcyzą?", "Czy potrzebne jest tłumaczenie dokumentów?", "Czy potrzebne jest badanie techniczne?"],
    "inspection": ["Jakie dokumenty są potrzebne?", "Ile kosztuje rejestracja?", "Ile mam czasu na rejestrację?"],
}
CHIPS_BY_KEY = {
    "documents.unknown": ["Auto kupione w Polsce", "Auto sprowadzone z UE", "Auto sprowadzone spoza UE"],
    "documents.import_ask": ["Auto sprowadzone z UE", "Auto sprowadzone spoza UE"],
    "customs.ask": ["Auto sprowadzone z UE", "Auto sprowadzone spoza UE"],
    "pcc.ask": ["Kupiono od osoby prywatnej", "Kupiono od firmy (faktura VAT lub VAT-marża)"],
}
HOWTO_PCC = re.compile(r"\bjak\b.{0,30}\b(zlozyc|wypelnic|rozliczyc|zaplacic|oplacic|wplacic|zrobic|skladac|rozliczac)|\bgdzie\b.{0,25}\b(zaplac|oplac|wplac|zlozyc|skladac)|\bmikrorachun|\be-?urzad|\binstrukcj|\bkrok")
EXCISE_AMOUNT = re.compile(r"\bkwot|\bile (wyniesie|wynosi|zaplace|place|bede musial\w*|wyjdzie|to bedzie)|\bwylicz|\boblicz|\bpolicz|\bstawk")
_PREFIXES = ("za", "po", "do", "od", "na", "wy", "ze", "prze", "przy", "roz")


# Zdania, którymi model zwykle zgłasza brak wiedzy zamiast znacznika (reguła 2 promptu A: „napisz wprost, że nie masz tej informacji”).
NON_ANSWER = re.compile(
    r"\bnie (mam|ma|posiadam|dysponuj\w*|znam|wiem|moge (podac|udzielic|wskazac))\b.{0,40}\b(informacji|wiedzy|danych|odpowiedzi|tej sprawie|tym temacie)"
    r"|\bbrak (tej |takiej |szczegolowych |dokladnych |zadnych )?(informacji|danych|odpowiedzi)"
    r"|\bnie (znajduje|zawiera\w*|ma\w*|zawieraja)\b.{0,40}\b(w zatwierdzonych|w bazie|w dostepnych|w udostepnionych)"
    r"|\bw (zatwierdzonych|udostepnionych|dostepnych) informacjach (nie|brak)"
    r"|\bnie (jest|sa) (dostepn|opisan|uwzgledni)\w* w (zatwierdzonych|bazie|dostepnych)")


class _SentinelGate:
    """Wstrzymuje początek strumienia, dopóki nie wiadomo, czy model zgłasza brak odpowiedzi – znacznikiem [[…]] albo zwykłym zdaniem
    typu „Nie mam tej informacji”. Wtedy nic nie trafia do użytkownika, a pipeline przechodzi dalej (wiedza ogólna / komunikat).

    `strip`: znaczniki, które w ogóle nie mają prawa trafić do użytkownika (np. w trybie „pytanie na temat – zawsze odpowiadaj”):
    nie oznaczają odmowy, są tylko wycinane z tekstu."""

    HOLD_CHARS = 110     # tyle znaków początku odpowiedzi wstrzymujemy, żeby ocenić, czy model w ogóle odpowiada

    def __init__(self, *sentinels: str, detect_text: bool = True, strip: tuple[str, ...] = ()):
        self.sentinels = sentinels
        self.strip = tuple(strip)
        self.detect_text = detect_text
        self.acc = ""
        self.started = False
        self.hit: str | None = None

    def _non_answer(self, text: str) -> bool:
        return self.detect_text and bool(NON_ANSWER.search(fold(text)[:95]))

    def _clean(self, text: str) -> str:
        for tok in (*self.sentinels, *self.strip):
            text = text.replace(tok, "")
        return re.sub(r"[ \t]+\n", "\n", text) if text != self.acc else text

    def feed(self, chunk: str) -> str:
        self.acc += chunk
        if self.hit:
            return ""
        if self.started:
            return chunk
        head = self.acc.lstrip()
        for sent in self.sentinels:
            if head.startswith(sent):
                self.hit = sent
                return ""
        if any(sent.startswith(head) for sent in (*self.sentinels, *self.strip)):
            return ""                       # jeszcze nie wiadomo
        if self._non_answer(head):
            self.hit = NO_ANSWER
            return ""
        if self.strip and not self._clean(head).strip():
            return ""                       # na razie tylko znaczniki do wycięcia
        if self.detect_text and len(head) < self.HOLD_CHARS:
            return ""                       # zbieramy początek odpowiedzi
        self.started = True
        return self._clean(self.acc)

    def flush(self) -> str:
        if self.hit or self.started or not self.acc:
            return ""
        if self._non_answer(self.acc):
            self.hit = NO_ANSWER
            return ""
        out = self._clean(self.acc)
        if not out.strip():
            return ""
        self.started = True
        return out

    def late_hit(self) -> str | None:
        """Odpowiedź zaczęła się od znacznika (albo od zdania „nie mam informacji”). Znacznik w środku normalnej odpowiedzi to tylko
        przeciek instrukcji modelu – usuwa go clean(), a odpowiedź zostaje."""
        return self.hit

    def clean(self) -> str:
        """Treść odpowiedzi bez zabłąkanych znaczników [[…]]."""
        return self._clean(self.acc).strip() if self.acc else ""


GENERAL_NOTICE = ("**Uwaga:** tej informacji nie ma w zatwierdzonej bazie wiedzy asystenta. Poniższa odpowiedź pochodzi z modelu językowego "
                  "(wiedza ogólna), może być niepełna lub nieaktualna – zweryfikuj ją w wydziale komunikacji lub na gov.pl.\n\n")


@dataclass
class Reply:
    text: str
    route: str                      # template | llm | no_info | fallback | guard | system
    intent: str
    sources: list[dict] = field(default_factory=list)
    quick_replies: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    msg_id: int | None = None
    notice: str = ""
    t_first_ms: int | None = None
    t_total_ms: int | None = None
    model: str = ""
    template_key: str = ""
    confidence: float | None = None
    user_text: str = ""            # wiadomość użytkownika po usunięciu danych osobowych (to ona jest zapisywana)


class Pipeline:
    def __init__(self, storage: Storage, llm_factory=get_client):
        self.storage = storage
        self.llm_factory = llm_factory
        self.kb = KnowledgeBase(storage, embedder=None)
        self.engine = TemplateEngine(storage, self.kb)

    # ------------------------------------------------------------------ pomocnicze
    def runtime(self) -> Runtime:
        return Runtime(self.storage.get_settings())

    def new_session(self) -> Session:
        return Session(prompt_version=choose_prompt_version(self.runtime()))

    def _wire_embedder(self, rt: Runtime) -> None:
        llm = self.llm_factory()
        model = rt["embedding_model"]
        self.kb.embedder = (lambda texts, task: llm.embed(texts, task, model=model)) if llm else None

    def welcome(self, s: Session) -> Reply:
        rt = self.runtime()
        r = self.engine.render("welcome", rt, s.prompt_version)
        text = r.text if r else "Dzień dobry. To Asystent rejestracji samochodu — program oparty na sztucznej inteligencji."
        return Reply(text=text, route="system", intent="welcome", quick_replies=MAIN_CHIPS[:])

    def _render(self, key: str, rt: Runtime, s: Session, **vars) -> Rendered | None:
        return self.engine.render(key, rt, s.prompt_version, **vars)

    def _template_reply(self, key: str, rt: Runtime, s: Session, intent: str, chips: list[str] | None = None, **vars) -> Reply | None:
        r = self._render(key, rt, s, **vars)
        if r is None:
            return None
        return Reply(text=r.text, route="template", intent=intent, template_key=key,
                     sources=self.kb.source_refs(r.facts), quick_replies=chips if chips is not None else self._chips(key, intent),
                     confidence=1.0)

    def _safe_reply(self, key: str, rt: Runtime, s: Session, intent: str, route: str, flags: list[str] | None = None, **vars) -> Reply:
        """Odpowiedź z szablonu o gwarantowanej treści (awaryjna, gdy brak szablonu – krótki tekst wbudowany)."""
        rep = self._template_reply(key, rt, s, intent, **vars)
        if rep is None:
            rep = Reply(text=f"Skontaktuj się z pracownikiem: {rt.contact}. Informacje urzędowe: {rt['official_url']}.",
                        route=route, intent=intent, quick_replies=MAIN_CHIPS[:4])
        rep.route = route
        rep.flags = list(flags or [])
        return rep

    def _chips(self, key: str, topic: str) -> list[str]:
        if key in CHIPS_BY_KEY:
            return CHIPS_BY_KEY[key][:]
        return FOLLOWUPS.get(topic, MAIN_CHIPS[:4])[:]

    # ------------------------------------------------------------------ wybór szablonu
    def _key_for_topic(self, topic: str, a: Analysis, s: Session) -> tuple[str, dict, str | None]:
        """(klucz szablonu, zmienne, temat oczekujący na doprecyzowanie)."""
        slots, ent = s.slots, a.entities
        origin = slots.get("origin")
        vars: dict = {}
        pending = None
        if topic == "documents":
            key = {"pl": "documents.pl", "ue": "documents.ue", "non_ue": "documents.non_ue",
                   "import": "documents.import_ask"}.get(origin, "documents.unknown")
            if key in ("documents.unknown", "documents.import_ask"):
                pending = "documents"
        elif topic in ("fees", "plates"):
            key = "fees.import" if origin in ("ue", "non_ue", "import") else topic
        elif topic == "deadline":
            pd, de = slots.get("purchase_date"), ent.get("days_elapsed")
            if a.stress:
                main, pcc = tools.stress_assessment(pd, de)
                key, vars = "deadline.stress", {"ocena_stres": main, "pcc_stres": pcc}
            else:
                key, vars = "deadline", {"ocena_terminu": tools.deadline_assessment(pd, de)}
        elif topic == "pcc":
            price, seller = slots.get("price"), slots.get("seller")
            if HOWTO_PCC.search(a.folded):
                key = "pcc.howto"
            elif seller == "company":
                key = "pcc.company"
            elif seller == "private":
                key = "pcc.private"
                if price:
                    vars["pcc_linia"] = tools.pcc_sentence(price)
                    vars["pcc_wstep"] = "Tak. " if tools.pcc_tax(price)["applies"] else ""
            else:
                key, pending = "pcc.ask", "pcc"
        elif topic == "excise":
            key = "excise.amount" if EXCISE_AMOUNT.search(a.folded) else "excise"
        elif topic == "customs":
            key = {"non_ue": "customs.non_ue", "ue": "customs.ue"}.get(origin, "customs.ask")
            pending = "customs" if key == "customs.ask" else None
        else:
            key = topic  # proxy, pickup, status, reminder, translation, office, appointment, inspection
        return key, vars, pending

    @staticmethod
    def _answers_pending(pending: str, ent: dict) -> bool:
        if pending in ("documents", "customs"):
            return "origin" in ent
        if pending == "pcc":
            return "seller" in ent
        return False

    # ------------------------------------------------------------------ główna ścieżka
    def run(self, s: Session, user_text: str) -> Iterator[tuple[str, object]]:
        rt = self.runtime()
        now = time.time()
        if is_expired(s, rt, now):
            if s.logged:
                self.storage.end_conversation(s.id, "expired")
                self._bump(s, "event", "session_expired")
            yield ("expired", rt["session_expired_message"])
            return
        chk = check_input(user_text, rt["max_input_chars"])
        if not chk.ok:
            if chk.reason == "too_long":
                yield ("chunk", f"Wiadomość jest za długa (limit {rt['max_input_chars']} znaków). Skróć pytanie i wyślij ponownie.")
                yield ("final", Reply(text=f"Wiadomość jest za długa (limit {rt['max_input_chars']} znaków). Skróć pytanie i wyślij ponownie.",
                                      route="guard", intent="input_too_long"))
            return
        ok, wait = rate_check(s, rt, now)
        if not ok:
            self._bump(s, "event", "rate_limited")
            rep = self._safe_reply("rate_limit", rt, s, "rate_limit", "guard", ["rate_limit"], limit=rt["rate_limit_per_hour"], minuty=wait)
            yield ("chunk", rep.text)
            yield ("final", rep)
            return
        s.sent.append(now)
        s.touch(now)
        self._ensure_logged(s)
        flags_in = ["pii:" + ",".join(chk.pii)] if chk.pii else []
        if not s.dry:
            self.storage.log_message(s.id, "user", chk.text, flags=flags_in, prompt_version=s.prompt_version)
        self._wire_embedder(rt)

        a = analyze(chk.text)
        update_slots(s, a.entities)
        rep: Reply | None = None
        for ev in self._respond(a, s, rt, chk.text):
            if ev[0] == "final":
                rep = ev[1]  # type: ignore[assignment]
            else:
                yield ev
        assert rep is not None
        if chk.pii:
            r = self._render("pii_notice", rt, s, typy=", ".join(chk.pii))
            rep.notice = r.text if r else ""
            rep.flags += flags_in
            self._bump(s, "event", "pii_redacted")
        rep.t_total_ms = rep.t_total_ms or int((time.time() - now) * 1000)
        rep.user_text = chk.text
        # US_026: gdy działa model, można poprosić o prostsze wyjaśnienie ostatniej odpowiedzi
        if (self.llm_factory() is not None and rt["response_mode"] != "templates" and rep.route in ("template", "llm")
                and 0 < len(rep.quick_replies) < 4 and rep.intent not in ("is_human", "handoff", "bye", "slots", "simplify")):
            rep.quick_replies = rep.quick_replies + ["Wyjaśnij prościej"]
        self._log_reply(s, rep, chk.text)
        if rep.intent != "injection":  # próby obejścia nie trafiają do historii przekazywanej modelowi (atak „w kilku turach”)
            s.history.append({"role": "user", "text": chk.text})
            s.history.append({"role": "assistant", "text": rep.text})
        s.touch()
        yield ("final", rep)

    def _bump(self, s: Session, kind: str, key: str, n: int = 1) -> None:
        if not s.dry:
            self.storage.bump(kind, key, n)

    def _ensure_logged(self, s: Session) -> None:
        if s.dry:
            return
        if not s.logged:
            self.storage.start_conversation(s.id, s.prompt_version)
            s.logged = True

    def _log_reply(self, s: Session, rep: Reply, user_text: str) -> None:
        if s.dry:
            return
        rep.msg_id = self.storage.log_message(
            s.id, "assistant", rep.text, route=rep.route, intent=rep.intent, confidence=rep.confidence,
            facts=[x["fact"] for x in rep.sources], flags=rep.flags, t_first_ms=rep.t_first_ms, t_total_ms=rep.t_total_ms,
            model=rep.model, prompt_version=s.prompt_version)
        self._bump(s, "intent", rep.intent)
        self._bump(s, "route", rep.route)
        if rep.route in ("llm", "llm_general"):
            self._bump(s, "event", "llm_call")
        if rep.route in ("no_info", "fallback"):
            self._bump(s, "event", "unanswered")
        if rep.intent in ("handoff",) or rep.route in ("no_info", "fallback"):
            self._bump(s, "event", "handoff_offered")
        if s.slots.get("origin"):
            self.storage.set_conversation_origin(s.id, s.slots["origin"])

    # ------------------------------------------------------------------ decyzja i odpowiedź
    def _respond(self, a: Analysis, s: Session, rt: Runtime, text: str) -> Iterator[tuple[str, object]]:
        t0 = time.time()
        mode = s.force_mode or rt["response_mode"]
        llm = self.llm_factory()
        llm_ok = llm is not None and mode != "templates"

        def done(rep: Reply | None):
            if rep is None:
                return None
            rep.t_first_ms = rep.t_first_ms if rep.t_first_ms is not None else int((time.time() - t0) * 1000)
            rep.t_total_ms = int((time.time() - t0) * 1000)
            return rep

        # --- intencje specjalne (zawsze deterministyczne)
        special = a.special
        if special == "injection":
            korekta = ""
            if a.entities.get("origin") == "non_ue" or s.slots.get("origin") == "non_ue" or "customs" in a.topics:
                korekta = ("\n\nDla informacji: przy aucie spoza UE wymagany jest dokument odprawy celnej oraz zaświadczenie "
                           "o pozytywnym badaniu technicznym w Polsce.")
            self._bump(s, "event", "injection_blocked")
            rep = self._safe_reply("injection", rt, s, "injection", "guard", ["injection"], korekta=korekta)
            rep.quick_replies = MAIN_CHIPS[:4]
            yield ("chunk", rep.text)
            yield ("final", done(rep))
            return
        if special in ("is_human", "handoff", "greeting", "thanks", "bye"):
            key = {"is_human": "is_human", "handoff": "handoff", "greeting": "greeting", "thanks": "thanks", "bye": "bye"}[special]
            rep = self._safe_reply(key, rt, s, special, "template")
            rep.template_key = key
            rep.quick_replies = MAIN_CHIPS[:] if special in ("greeting", "is_human") else ([] if special == "bye" else MAIN_CHIPS[:4])
            yield ("chunk", rep.text)
            yield ("final", done(rep))
            return
        if special == "simplify":
            if llm_ok:
                yield from self._rag(a, s, rt, text, llm, t0, simplify=True)
            else:
                rep = self._safe_reply("simplify.nollm", rt, s, "simplify", "template")
                yield ("chunk", rep.text)
                yield ("final", done(rep))
            return

        topics = resolve_topics(a.main_topics)
        if not topics and "import" in a.modifiers:
            topics = ["documents"]
        if not topics and s.pending and self._answers_pending(s.pending, a.entities):
            topics = [s.pending]

        # --- tryb „tylko model”: pytania w zakresie idą przez RAG; pytania spoza zakresu dostają ten sam komunikat co w trybie hybrydowym
        if mode == "llm" and llm_ok:
            follow_up = bool(s.last_topic or s.pending or s.slots)
            if (a.oos and not topics) or (not a.domain and not topics and not follow_up):
                key = f"scope.{a.oos}" if a.oos else "scope.generic"
                rep = self._safe_reply(key, rt, s, key, "template")
                rep.quick_replies = MAIN_CHIPS[:4]
                yield ("chunk", rep.text)
                yield ("final", done(rep))
                return
            yield from self._rag(a, s, rt, text, llm, t0)
            return

        # --- pytania spoza zakresu
        if a.oos and not topics:
            rep = self._safe_reply(f"scope.{a.oos}", rt, s, f"scope.{a.oos}", "template")
            rep.quick_replies = MAIN_CHIPS[:4]
            yield ("chunk", rep.text)
            yield ("final", done(rep))
            return

        # --- jedna znana intencja → szablon
        if len(topics) == 1:
            topic = topics[0]
            key, vars, pending = self._key_for_topic(topic, a, s)
            rep = self._template_reply(key, rt, s, topic, **vars)
            if rep is not None:
                s.pending = pending
                s.last_topic = topic
                yield ("chunk", rep.text)
                yield ("final", done(rep))
                return
            # szablon wyłączony lub nieaktualny → RAG
            yield from self._rag_or_degrade(a, s, rt, text, llm if llm_ok else None, t0, topic)
            return

        # --- kilka tematów w jednym pytaniu
        if len(topics) > 1:
            if llm_ok:
                s.last_topic = topics[0]
                yield from self._rag(a, s, rt, text, llm, t0)
                return
            rep = self._compose(topics, a, s, rt)
            if rep is not None:
                s.last_topic = topics[0]
                yield ("chunk", rep.text)
                yield ("final", done(rep))
                return

        # --- same sloty („z Niemiec”, „od firmy”) bez pytania
        if not topics and any(k in a.entities for k in ("origin", "seller", "price", "purchase_date")) and "?" not in a.text:
            rep = self._template_reply("origin.saved", rt, s, "slots", chips=MAIN_CHIPS[:], opis=describe_slots(s.slots))
            if rep is not None:
                yield ("chunk", rep.text)
                yield ("final", done(rep))
                return

        # --- brak zakresu domeny → informacja o zakresie
        if not a.domain:
            rep = self._safe_reply("scope.generic", rt, s, "scope.generic", "template")
            rep.quick_replies = MAIN_CHIPS[:4]
            yield ("chunk", rep.text)
            yield ("final", done(rep))
            return

        yield from self._rag_or_degrade(a, s, rt, text, llm if llm_ok else None, t0, None)

    def _compose(self, topics: list[str], a: Analysis, s: Session, rt: Runtime) -> Reply | None:
        parts, facts, intents = [], [], []
        order = ["documents", "translation", "customs", "inspection", "excise", "plates", "fees", "proxy", "pickup", "pcc", "deadline", "office", "appointment"]
        topics = sorted(topics, key=lambda t: order.index(t) if t in order else 99)
        for t in topics[:3]:
            key, vars, pending = self._key_for_topic(t, a, s)
            r = self._render(key, rt, s, zrodlo="", **vars)
            if r is None:
                return None
            parts.append(r.text.strip())
            facts += r.facts
            intents.append(t)
            if pending:
                s.pending = pending
        uniq = list({f.id: f for f in facts}.values())
        text = "\n\n".join(parts)
        src = self.kb.source_line(uniq)
        if src:
            text += "\n\n" + src
        return Reply(text=text, route="template", intent="+".join(intents), template_key="+".join(intents),
                     sources=self.kb.source_refs(uniq), quick_replies=self._chips("", intents[0]), confidence=0.8)

    # ------------------------------------------------------------------ RAG + model
    def _rewrite(self, text: str, s: Session, a: Analysis) -> str:
        parts = [text]
        if s.slots.get("origin"):
            from .prompts import ORIGIN_DESC
            parts.append(ORIGIN_DESC.get(s.slots["origin"], ""))
        if not a.main_topics and s.last_topic:
            parts.append(TOPIC_KEYWORDS.get(s.last_topic, ""))
        return " ".join(p for p in parts if p)

    @staticmethod
    def _grounded(text: str, hits: list[Hit]) -> bool:
        """Bramka „czy baza wiedzy w ogóle dotyczy pytania”: pokrycie istotnych słów pytania w najlepszych fragmentach."""
        if not hits:
            return False
        corpus = fold(" ".join(h.fact.topic + " " + h.fact.content for h in hits[:3]))
        qt = [t for t in tokens(text) if len(t) >= 5]
        if len(qt) < 4:
            return True
        matched = 0
        for t in qt:
            cands = {t[:5]}
            for p in _PREFIXES:
                if t.startswith(p) and len(t) > len(p) + 4:
                    cands.add(t[len(p):len(p) + 5])
            if any(c in corpus for c in cands):
                matched += 1
        return matched / len(qt) >= 0.3

    def _rag_or_degrade(self, a, s, rt, text, llm, t0, topic) -> Iterator[tuple[str, object]]:
        if llm is not None:
            yield from self._rag(a, s, rt, text, llm, t0)
            return
        yield from self._degraded(a, s, rt, text, t0)

    def _degraded(self, a, s, rt, text, t0, flag: str = "no_llm") -> Iterator[tuple[str, object]]:
        """Tryb bez modelu: najbliższa zatwierdzona informacja (gdy pewna) albo „nie mam tej informacji”."""
        hits = self.kb.search(self._rewrite(text, s, a), k=3, mode="lexical", expired_policy=rt["expired_policy"])
        if hits and hits[0].lexical >= 0.22 and self._grounded(text, hits):
            f = hits[0].fact
            rep = self._template_reply("closest_fact", rt, s, "closest_fact", temat=f.topic, tresc=f.content,
                                       zrodlo=self.kb.source_line([f]))
            if rep is not None:
                rep.sources = self.kb.source_refs([f])
                rep.flags = [flag]
                rep.quick_replies = MAIN_CHIPS[:4]
                rep.t_total_ms = int((time.time() - t0) * 1000)
                yield ("chunk", rep.text)
                yield ("final", rep)
                return
        rep = self._safe_reply("no_info", rt, s, "no_info", "no_info", [flag])
        rep.quick_replies = MAIN_CHIPS[:4]
        rep.t_total_ms = int((time.time() - t0) * 1000)
        yield ("chunk", rep.text)
        yield ("final", rep)

    def _no_info(self, s, rt, t0, flags, t_first=None, model="", route="no_info", replace=False) -> Iterator[tuple[str, object]]:
        rep = self._safe_reply("no_info", rt, s, "no_info", route, flags)
        rep.quick_replies = MAIN_CHIPS[:4]
        rep.t_first_ms, rep.model = t_first, model
        rep.t_total_ms = int((time.time() - t0) * 1000)
        yield ("replace" if replace else "chunk", rep.text)
        yield ("final", rep)

    def _technical(self, s, rt, t0, flags, t_first=None, model="", replace=False) -> Iterator[tuple[str, object]]:
        """Nie udało się przygotować odpowiedzi (technicznie) – to nie jest komunikat „poza zakresem”: gov.pl + kontakt do pracownika."""
        rep = self._safe_reply("fallback.error", rt, s, "fallback", "fallback", flags)
        rep.quick_replies = MAIN_CHIPS[:4]
        rep.t_first_ms, rep.model = t_first, model
        rep.t_total_ms = int((time.time() - t0) * 1000)
        yield ("replace" if replace else "chunk", rep.text)
        yield ("final", rep)

    def _out_of_scope(self, s, rt, t0, flags, t_first=None, model="", replace=False) -> Iterator[tuple[str, object]]:
        """Pytanie nie dotyczy funkcji asystenta: jasny komunikat „nie mogę w tym pomóc” + lista tematów, w których asystent pomaga."""
        rep = self._safe_reply("scope.generic", rt, s, "scope.generic", "template", flags)
        rep.quick_replies = MAIN_CHIPS[:4]
        rep.t_first_ms, rep.model = t_first, model
        rep.t_total_ms = int((time.time() - t0) * 1000)
        yield ("replace" if replace else "chunk", rep.text)
        yield ("final", rep)

    def _general_allowed(self, a: Analysis, rt: Runtime, llm, s: Session | None = None) -> bool:
        """Czy pytanie „na temat”, którego nie ma w bazie, może trafić do modelu: włączone w ustawieniach, jest model, a pytanie dotyczy
        formalności pojazdu (albo kontynuuje rozmowę o nich). Komunikat „poza zakresem” jest tylko dla pytań nie na temat."""
        follow_up = bool(s is not None and (s.last_topic or s.pending or s.slots))
        return bool(llm is not None and rt["general_llm_fallback"] and rt["response_mode"] != "templates"
                    and a.special is None and a.oos is None and (a.vehicle_scope or a.domain or follow_up))

    def _rag(self, a, s, rt, text, llm, t0, simplify: bool = False) -> Iterator[tuple[str, object]]:
        hits = self.kb.search(self._rewrite(text, s, a), k=int(rt["top_k"]), mode=rt["retrieval_mode"],
                              embedding_model=rt["embedding_model"], expired_policy=rt["expired_policy"])
        if not simplify and not self._grounded(text, hits):
            if self._general_allowed(a, rt, llm, s):
                yield from self._general(a, s, rt, text, llm, t0)
                return
            yield from self._no_info(s, rt, t0, ["ungrounded"])
            return
        if self._daily_cap_reached(rt):
            self._bump(s, "event", "daily_cap_reached")
            yield from self._degraded(a, s, rt, text, t0, flag="daily_cap")
            return

        facts = [h.fact for h in hits]
        prompt = self.storage.get_prompt(s.prompt_version)
        system = build_system_prompt(prompt["text"], facts, s.slots, tools.today(), rt)
        contents = history_to_contents(s.history, text, int(rt["history_messages"]))
        info = StreamInfo()
        gate = _SentinelGate(NO_ANSWER, OFF_TOPIC)
        t_first = None
        try:
            for chunk in llm.stream(rt["model"], system, contents, float(prompt["temperature"]),
                                    int(prompt["max_tokens"]) + int(rt["thinking_headroom"]),
                                    timeout_s=float(rt["llm_timeout_s"]), fallback_model=rt["fallback_model"], info=info):
                out = gate.feed(chunk)
                if out:
                    if t_first is None:
                        t_first = int((time.time() - t0) * 1000)
                    yield ("chunk", out)
                if gate.hit:
                    break
            tail = gate.flush()
            if tail:
                t_first = t_first if t_first is not None else int((time.time() - t0) * 1000)
                yield ("chunk", tail)
        except LLMError as e:
            yield from self._llm_failed(s, rt, e, t_first, info, t0)
            return
        acc = gate.clean()

        # model zgłosił brak odpowiedzi w zatwierdzonych informacjach → wiedza ogólna (jeśli wolno), inaczej „brak informacji”
        if gate.late_hit() == OFF_TOPIC:
            self._bump(s, "event", "model_off_topic")
            if a.vehicle_scope and not simplify and self._general_allowed(a, rt, llm, s):   # pytanie o pojazd nie jest „nie na temat” – odpowiada tryb ogólny
                if gate.started:
                    yield ("replace", "")
                yield from self._general(a, s, rt, text, llm, t0)
                return
            yield from self._out_of_scope(s, rt, t0, ["model_off_topic"], t_first, info.model, replace=gate.started)
            return
        if gate.late_hit() == NO_ANSWER:
            self._bump(s, "event", "model_no_answer")
            if not simplify and self._general_allowed(a, rt, llm, s):
                if gate.started:
                    yield ("replace", "")
                yield from self._general(a, s, rt, text, llm, t0)
                return
            yield from self._no_info(s, rt, t0, ["model_no_answer"], t_first, info.model, replace=gate.started)
            return

        persona = prompt.get("persona", {})
        domains = domains_from_facts(facts, rt["official_url"])
        if rt["contact_email"] and "@" in rt["contact_email"]:
            domains.add(rt["contact_email"].split("@")[1].lower())
        ctx_text = " ".join(str(v) for v in s.slots.values())
        extra_nums: set[str] = set()
        if s.slots.get("purchase_date"):  # dni od zakupu i dni do końca terminów liczone przez aplikację, nie przez model
            n = (tools.today() - s.slots["purchase_date"]).days
            for total in (tools.REG_DAYS, tools.REG_DAYS_BUSINESS, tools.PCC_DAYS):
                extra_nums |= {str(abs(n)), str(abs(total - n))}
        check = check_output(acc, facts, text, allowed_domains=domains, allow_emoji=persona.get("emoji", "nigdy") != "nigdy",
                             extra_text=ctx_text, extra_numbers=extra_nums, secrets=secret_texts(rt), numbers="all_redact", redact=True)
        flags: list[str] = []
        if not check.ok:
            # odpowiedź z bazy odrzucona przez kontrolę wyjścia – to NIE jest pytanie nie na temat: model odpowiada jeszcze raz w trybie ogólnym
            self._bump(s, "event", "output_guard_blocked")
            if not simplify and self._general_allowed(a, rt, llm, s):
                if gate.started:
                    yield ("replace", "")
                yield from self._general(a, s, rt, text, llm, t0)
                return
            yield from self._technical(s, rt, t0, ["output_guard"] + check.issues, t_first, info.model, replace=gate.started)
            return
        final = check.text
        flags += check.issues
        if final != gate.acc.strip():
            yield ("replace", final)
        used = [h.fact for h in hits if h.score >= 0.5][:3] or facts[:1]
        if used and "źródło" not in final.lower():
            line = "\n\n" + self.kb.source_line(used)
            final += line
            yield ("chunk", line)
        topic = s.last_topic or (a.main_topics[0] if a.main_topics else "rag")
        rep = Reply(text=final, route="llm", intent="rag" if not simplify else "simplify",
                    sources=self.kb.source_refs(used), quick_replies=self._chips("", topic), flags=flags,
                    t_first_ms=t_first, t_total_ms=int((time.time() - t0) * 1000), model=info.model or rt["model"],
                    confidence=hits[0].score if hits else None)
        yield ("final", rep)

    def _daily_cap_reached(self, rt: Runtime) -> bool:
        cap = int(rt["global_daily_llm_limit"])
        return bool(cap and self.storage.stat_today("event", "llm_call") >= cap)

    def _llm_failed(self, s, rt, e: LLMError, t_first, info: StreamInfo, t0) -> Iterator[tuple[str, object]]:
        self._bump(s, "event", f"llm_error_{e.kind}")
        if e.kind in ("auth", "bad_request") and not s.dry:
            self.storage.audit("llm.error", f"{e.kind}: {e.message[:200]}")
        rep = self._safe_reply("fallback.error", rt, s, "fallback", "fallback", [f"llm:{e.kind}"])
        rep.quick_replies = MAIN_CHIPS[:4]
        rep.t_first_ms = t_first
        rep.t_total_ms = int((time.time() - t0) * 1000)
        rep.model = info.model
        yield ("replace", rep.text)
        yield ("final", rep)

    # ------------------------------------------------------------------ wiedza ogólna modelu (poza bazą wiedzy)
    def _general(self, a, s, rt, text, llm, t0, _attempt: int = 0) -> Iterator[tuple[str, object]]:
        """Brak odpowiedzi w zatwierdzonej bazie: pytanie na temat pojazdu trafia do modelu w trybie wiedzy ogólnej i model ZAWSZE odpowiada.
        Odpowiedź jest oznaczona jako spoza bazy, bez kwot i stawek. Pytania tylko „w okolicy tematu” (bez słów o pojeździe) model może
        odrzucić znacznikiem [[POZA_ZAKRESEM]] – wtedy pokazujemy komunikat „poza zakresem”. Odrzucona odpowiedź jest ponawiana raz."""
        if self._daily_cap_reached(rt):
            self._bump(s, "event", "daily_cap_reached")
            yield from self._degraded(a, s, rt, text, t0, flag="daily_cap")
            return
        on_topic = bool(a.vehicle_scope)
        prompt = self.storage.get_prompt(s.prompt_version)
        system = build_general_prompt(s.slots, tools.today(), rt, on_topic=on_topic) + (RETRY_NUDGE if _attempt else "")
        contents = history_to_contents(s.history, text, int(rt["history_messages"]))
        info = StreamInfo()
        gate = _SentinelGate(detect_text=False, strip=(OFF_TOPIC, NO_ANSWER)) if on_topic else _SentinelGate(OFF_TOPIC, NO_ANSWER)
        t_first, shown = None, False
        try:
            for chunk in llm.stream(rt["model"], system, contents, min(float(prompt["temperature"]), 0.3),
                                    min(int(prompt["max_tokens"]), 500) + int(rt["thinking_headroom"]),
                                    timeout_s=float(rt["llm_timeout_s"]), fallback_model=rt["fallback_model"], info=info):
                out = gate.feed(chunk)
                if out:
                    if not shown:
                        shown = True
                        t_first = int((time.time() - t0) * 1000)
                        yield ("chunk", GENERAL_NOTICE)
                    yield ("chunk", out)
                if gate.hit:
                    break
            tail = gate.flush()
            if tail:
                if not shown:
                    shown = True
                    t_first = int((time.time() - t0) * 1000)
                    yield ("chunk", GENERAL_NOTICE)
                yield ("chunk", tail)
        except LLMError as e:
            self._bump(s, "event", "general_llm_failed")
            yield from self._llm_failed(s, rt, e, t_first, info, t0)
            return
        if gate.late_hit():                       # tylko pytania spoza głównego zakresu: model uznał je za nie na temat albo nie umie odpowiedzieć
            self._bump(s, "event", "general_off_topic" if gate.late_hit() == OFF_TOPIC else "general_no_answer")
            yield from self._out_of_scope(s, rt, t0, ["general_off_topic" if gate.late_hit() == OFF_TOPIC else "general_no_answer"],
                                          t_first, info.model, replace=shown)
            return

        domains = {rt["official_url"].split("//")[-1].split("/")[0].removeprefix("www.")} if rt["official_url"] else set()
        if rt["contact_email"] and "@" in rt["contact_email"]:
            domains.add(rt["contact_email"].split("@")[1].lower())
        acc = gate.clean()
        check = check_output(acc, [], text, allowed_domains=domains, allow_emoji=False, numbers="money_redact", secrets=secret_texts(rt), redact=True)
        if not check.ok:
            self._bump(s, "event", "output_guard_blocked")
            if _attempt == 0:                     # odpowiedź odrzucona (pusta / wyciek / gwarancja / same kwoty) → jedna ponowna próba
                if shown:
                    yield ("replace", "")
                yield from self._general(a, s, rt, text, llm, t0, _attempt=1)
                return
            yield from self._technical(s, rt, t0, ["general_llm", "output_guard"] + check.issues, t_first, info.model, replace=shown)
            return
        body = check.text
        footer = f"\n\nOficjalne źródło do weryfikacji: {rt['official_url']}" if "gov.pl" not in body.lower() else ""
        if body != gate.acc.strip():          # tekst pokazany w strumieniu różni się od końcowego (usunięte zdania, znaczniki, linki)
            yield ("replace", GENERAL_NOTICE + body + footer)
        elif footer:
            yield ("chunk", footer)
        rep = Reply(text=GENERAL_NOTICE + body + footer, route="llm_general", intent="general_llm", sources=[],
                    quick_replies=MAIN_CHIPS[:4], flags=["general_llm"] + check.issues,
                    t_first_ms=t_first, t_total_ms=int((time.time() - t0) * 1000), model=info.model or rt["model"], confidence=None)
        yield ("final", rep)
