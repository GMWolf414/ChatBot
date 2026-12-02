"""Szablony odpowiedzi (NLG) – edycja, zatwierdzanie, kontrola aktualności względem bazy wiedzy (ADR-001)."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from chatbot.seed_templates import ZAKRES

VARS_HELP = """
`{zrodlo}` – linia „Źródło: …” z powiązanych faktów · `{kontakt}` – kontakt do pracownika · `{url_urzad}` – adres gov.pl ·
`{zakres}` – lista tematów, w których asystent pomaga · `{pcc_linia}`, `{pcc_wstep}` – wyliczenie PCC z kwoty podanej przez użytkownika ·
`{ocena_terminu}`, `{ocena_stres}`, `{pcc_stres}` – wyliczenia terminów · `{korekta}` – sprostowanie przy próbie zmiany roli ·
`{opis}` – zapamiętany rodzaj sprawy · `{typy}` – rodzaje wykrytych danych osobowych · `{limit}`, `{minuty}` – limit wiadomości.
Nieznana zmienna zostaje w tekście bez zmian (szablon się nie psuje).
"""


class _Safe(dict):
    def __missing__(self, k):
        return "{" + k + "}"


def _preview(text: str, rt, facts: list[str], kb) -> str:
    fs = [f for f in kb.facts(True) if f.id in facts]
    ctx = _Safe(kontakt=rt.contact, url_urzad=rt["official_url"], zakres=ZAKRES, zrodlo=kb.source_line(fs),
                pcc_linia=" Przy wartości 22 000 zł podatek wynosi **440 zł**.", pcc_wstep="Tak. ",
                ocena_terminu="\n\nOd zakupu minęło 28 dni, więc do końca terminu 30 dni zostało 2 dni.",
                ocena_stres="Od zakupu minęło 28 dni, więc do końca 30-dniowego terminu zostało **2 dni**.",
                pcc_stres=" (przy 28 dniach od zakupu ten termin został już przekroczony)", korekta="", opis="auto kupione w Polsce",
                typy="PESEL", limit=rt["rate_limit_per_hour"], minuty=12, temat="Przykładowy temat", tresc="Przykładowa treść faktu.")
    return text.format_map(ctx)


def render(storage, pl, rt) -> None:
    st.caption("Szablony obsługują znane intencje (ścieżka bez modelu – szybko, tanio, przewidywalnie). Zapis szablonu = jego zatwierdzenie "
               "względem aktualnej treści powiązanych faktów. Gdy fakt się zmieni, szablon jest wyłączany z użycia (pytanie obsługuje wtedy "
               "ścieżka RAG + model), dopóki go nie zatwierdzisz.")
    stale = {t["key"]: t for t in storage.stale_templates()}
    templates = storage.list_templates()

    rows = []
    for t in templates:
        status = "wyłączony" if not t["enabled"] else (f"NIEAKTUALNY: {'; '.join(stale[t['key']]['stale_reasons'])}" if t["key"] in stale else "aktualny")
        rows.append({"Klucz": t["key"], "Opis": t["title"], "Fakty": ", ".join(t["facts"]) or "—", "Status": status})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

    tools_stale = storage.stale_tools()
    with st.container(border=True):
        st.markdown("**Narzędzia: kreator listy dokumentów i kalkulatory (strona „Terminy i dokumenty”)**")
        if tools_stale:
            st.warning("Fakty użyte w narzędziach zmieniły się: " + "; ".join(tools_stale) + ". Sprawdź liczby w narzędziach (terminy 30/90/14 dni, "
                       "stawka 2%, opłaty) i zatwierdź.", icon=":material/warning:")
        else:
            st.success("Narzędzia są zgodne z aktualną bazą wiedzy.")
        if st.button("Zatwierdź narzędzia względem aktualnych faktów", key="tpl_approve_tools"):
            storage.approve_tools()
            storage.audit("tools.approve", "zatwierdzono narzędzia")
            st.rerun()

    keys = [t["key"] for t in templates]
    key = st.selectbox("Edytuj szablon", keys, key="tpl_choice", format_func=lambda k: f"{k} — {next(t['title'] for t in templates if t['key'] == k)}")
    t = next(x for x in templates if x["key"] == key)
    fact_ids = [f["id"] for f in storage.list_facts()]
    with st.form(f"tpl_form_{key}"):
        title = st.text_input("Opis", value=t["title"])
        text_a = st.text_area("Treść – wersja A (formalna, bezosobowa)", value=t["text_a"], height=260)
        text_b = st.text_area("Treść – wersja B („my”; puste = jak A)", value=t["text_b"], height=160)
        facts = st.multiselect("Powiązane fakty (kontrola aktualności)", fact_ids, default=[f for f in t["facts"] if f in fact_ids])
        enabled = st.checkbox("Szablon włączony", value=bool(t["enabled"]))
        ok = st.form_submit_button("Zapisz i zatwierdź", type="primary", icon=":material/check:")
    if ok:
        if not text_a.strip():
            st.error("Treść wersji A jest wymagana.")
        else:
            storage.save_template(key, title, text_a, text_b, facts, enabled)
            storage.audit("template.save", f"szablon {key}")
            st.success("Zapisano i zatwierdzono szablon.")
            st.rerun()
    if key in stale and st.button("Zatwierdź bez zmian treści (sprawdziłem zgodność z faktami)", key=f"tpl_ok_{key}"):
        storage.save_template(key, t["title"], t["text_a"], t["text_b"], t["facts"], bool(t["enabled"]))
        storage.audit("template.approve", f"szablon {key}")
        st.rerun()
    with st.expander("Podgląd (przykładowe wartości zmiennych)"):
        st.markdown("**Wersja A**")
        st.markdown(_preview(t["text_a"], rt, t["facts"], pl.kb))
        if t["text_b"]:
            st.markdown("**Wersja B**")
            st.markdown(_preview(t["text_b"], rt, t["facts"], pl.kb))
    with st.expander("Dostępne zmienne"):
        st.markdown(VARS_HELP)

    with st.expander("Przywracanie domyślnych szablonów"):
        sure = st.checkbox("Rozumiem, że wszystkie moje zmiany w szablonach zostaną utracone", key="tpl_reset_sure")
        if st.button("Przywróć domyślne szablony", disabled=not sure, key="tpl_reset"):
            storage.reset_templates()
            storage.audit("template.reset", "przywrócono domyślne szablony")
            st.rerun()
