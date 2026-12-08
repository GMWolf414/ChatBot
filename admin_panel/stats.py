"""Statystyki: ruch, najczęstsze tematy (US_029), rozliczenie NFR, test A/B promptów, pytania bez odpowiedzi."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import streamlit as st

from . import fmt_ts

ROUTE_LABELS = {"template": "szablon", "llm": "model (RAG)", "llm_general": "model (wiedza ogólna)", "no_info": "brak informacji", "fallback": "komunikat awaryjny",
                "guard": "zabezpieczenia", "system": "systemowe"}


def _pct(vals: list[float], p: float) -> float | None:
    return float(np.percentile(vals, p)) if vals else None


def render(storage, pl, rt) -> None:
    since = (date.today() - timedelta(days=29)).isoformat()

    # ---- ostrzeżenia operacyjne (fakty z tą samą datą ważności są grupowane)
    alerts = []
    by_date: dict[str, list] = {}
    for f in pl.kb.facts(usable_only=False):
        if f.status == "approved" and f.days_left is not None and f.days_left <= 30:
            by_date.setdefault(f.valid_str(), []).append(f)
    for vdate, fs in by_date.items():
        ids = ", ".join(f.id for f in fs)
        left = fs[0].days_left
        alerts.append(f"Fakty **{ids}**: " + (f"data ważności minęła {-left} dni temu ({vdate})." if left < 0
                                              else f"wygasają za {left} dni ({vdate}). Zaktualizuj bazę wiedzy (zakładka Baza wiedzy)."))
    for t in storage.stale_templates():
        alerts.append(f"Szablon **{t['key']}** jest nieaktualny: {', '.join(t['stale_reasons'])}.")
    if storage.stale_tools():
        alerts.append("Narzędzia (kreator, kalkulatory) wymagają zatwierdzenia po zmianie faktów: " + "; ".join(storage.stale_tools()) + ".")
    if alerts:
        st.warning("**Wymagają uwagi:**\n\n" + "\n".join(f"- {a}" for a in alerts), icon=":material/warning:")

    events: dict[str, int] = {}
    for r in storage.stats("event", since):
        events[r["key"]] = events.get(r["key"], 0) + r["n"]
    routes: dict[str, int] = {}
    for r in storage.stats("route", since):
        routes[r["key"]] = routes.get(r["key"], 0) + r["n"]
    total_answers = sum(routes.values())

    unans = events.get("unanswered", 0)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Rozmowy", events.get("conversation_started", 0), help="Liczba rozmów w ostatnich 30 dniach.")
    c2.metric("Odpowiedzi", total_answers, help="Liczba odpowiedzi asystenta w ostatnich 30 dniach.")
    c3.metric("Bez odpowiedzi", f"{unans}" + (f" ({unans / total_answers:.0%})" if total_answers else ""),
              help="Odpowiedzi „nie mam tej informacji” i komunikaty awaryjne – kandydaci do rozbudowy bazy wiedzy.")
    cap = rt["global_daily_llm_limit"]
    c4.metric("Zapytania do modelu", f"{storage.stat_today('event', 'llm_call')}" + (f" / {cap}" if cap else ""),
              help="Dzisiejsze zapytania do modelu względem dziennego limitu (Ustawienia).")

    c5, c6, c7, c8 = st.columns(4)
    c5.metric("Zmiana roli", events.get("injection_blocked", 0), help="Zablokowane próby zmiany roli lub wycieku promptu.")
    c6.metric("Blokady odpowiedzi", events.get("output_guard_blocked", 0),
              help="Odpowiedzi modelu odrzucone przez zabezpieczenia wyjścia (liczby spoza bazy wiedzy, wyciek promptu, gwarancje).")
    c7.metric("Błędy modelu", sum(v for k, v in events.items() if k.startswith("llm_error_")), help="Timeouty, przeciążenie, błędy klucza API.")
    c8.metric("Dane osobowe", events.get("pii_redacted", 0), help="Wiadomości, z których automatycznie usunięto dane osobowe.")

    # ---- wykresy
    left, right = st.columns(2)
    with left:
        st.markdown("**Rozmowy dziennie**")
        rows = [r for r in storage.stats("event", since) if r["key"] == "conversation_started"]
        if rows:
            st.bar_chart(pd.DataFrame(rows).set_index("day")["n"], height=220)
        else:
            st.caption("Brak danych.")
    with right:
        st.markdown("**Skąd pochodzą odpowiedzi**")
        if routes:
            st.bar_chart(pd.Series({ROUTE_LABELS.get(k, k): v for k, v in routes.items()}), height=220)
        else:
            st.caption("Brak danych.")

    st.markdown("**Najczęstsze tematy pytań** (zagregowane, bez treści rozmów – US_029)")
    intents: dict[str, int] = {}
    for r in storage.stats("intent", since):
        intents[r["key"]] = intents.get(r["key"], 0) + r["n"]
    if intents:
        top = pd.Series(intents).sort_values(ascending=False).head(15)
        st.bar_chart(top, horizontal=True, height=max(220, 28 * len(top)))
    else:
        st.caption("Brak danych.")

    # ---- NFR: czasy odpowiedzi
    st.markdown("**Czasy odpowiedzi względem wymagań (NFR)**")
    rows = storage.q("SELECT t_first_ms, t_total_ms FROM messages WHERE route IN ('llm','llm_general') AND t_first_ms IS NOT NULL")
    first = [r["t_first_ms"] / 1000 for r in rows]
    total = [r["t_total_ms"] / 1000 for r in rows if r["t_total_ms"] is not None]
    spec = [("Pierwsze słowa odpowiedzi – P95", _pct(first, 95), 3.0),
            ("Pełna odpowiedź – P95", _pct(total, 95), 10.0),
            ("Pełna odpowiedź – P99", _pct(total, 99), 20.0)]
    tbl = []
    for name, val, target in spec:
        tbl.append({"Wymaganie": name, "Cel": f"≤ {target:g} s", "Zmierzone": f"{val:.2f} s" if val is not None else "brak danych",
                    "Wynik": ("spełnione" if val <= target else "NIESPEŁNIONE") if val is not None else "–"})
    st.dataframe(pd.DataFrame(tbl), hide_index=True, width="stretch")
    st.caption(f"Próba: {len(first)} odpowiedzi modelu z ostatnich {rt['retention_days']} dni (zapisy starsze są usuwane). "
               "Odpowiedzi z szablonów są natychmiastowe i nie wchodzą do pomiaru.")

    # ---- A/B
    st.markdown("**Porównanie wersji promptu (test A/B)**")
    ab = storage.q(
        """SELECT m.prompt_version v, COUNT(*) n, AVG(m.t_total_ms) lat,
                  SUM(CASE WHEN m.route IN ('no_info','fallback') THEN 1 ELSE 0 END) unans,
                  SUM(CASE WHEN f.rating=1 THEN 1 ELSE 0 END) up, SUM(CASE WHEN f.rating=-1 THEN 1 ELSE 0 END) down
           FROM messages m LEFT JOIN feedback f ON f.message_id=m.id
           WHERE m.role='assistant' AND m.prompt_version!='' GROUP BY m.prompt_version ORDER BY m.prompt_version""")
    if ab:
        st.dataframe(pd.DataFrame([{
            "Wersja": r["v"], "Odpowiedzi": r["n"], "Śr. czas [ms]": int(r["lat"] or 0), "Bez odpowiedzi": r["unans"],
            "👍": r["up"], "👎": r["down"],
            "Zadowolenie": f"{r['up'] / (r['up'] + r['down']):.0%}" if (r["up"] + r["down"]) else "–"} for r in ab]),
            hide_index=True, width="stretch")
    else:
        st.caption("Brak danych. Ustaw „Wersja promptu systemowego” = AB w zakładce Ustawienia, aby losować wersję na rozmowę.")

    # ---- pytania bez odpowiedzi
    st.markdown("**Pytania, na które asystent nie znał odpowiedzi** (kandydaci do rozbudowy bazy wiedzy)")
    unanswered = storage.q("SELECT id, conv_id, ts, route FROM messages WHERE role='assistant' AND route IN ('no_info','fallback') ORDER BY id DESC LIMIT 100")
    data = []
    for a in unanswered:
        u = storage.q1("SELECT text FROM messages WHERE conv_id=? AND role='user' AND id<? ORDER BY id DESC LIMIT 1", (a["conv_id"], a["id"]))
        if u:
            data.append({"Kiedy": fmt_ts(a["ts"]), "Pytanie (dane osobowe usunięte)": u["text"], "Powód": ROUTE_LABELS.get(a["route"], a["route"])})
    if data:
        st.dataframe(pd.DataFrame(data), hide_index=True, width="stretch")
    else:
        st.caption("Brak.")
