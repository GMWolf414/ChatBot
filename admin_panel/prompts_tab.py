"""Prompty systemowe A/B (Pracownia promptu) – edycja, podgląd złożonego promptu, przydział wersji."""
from __future__ import annotations

import json

import streamlit as st

from chatbot import tools
from chatbot.config import SEED_DIR
from chatbot.dialogue import Session
from chatbot.prompts import build_system_prompt


def render(storage, pl, rt) -> None:
    st.caption("Edytujesz część stałą promptu. Aplikacja dokłada do niej: zasady techniczne (dane użytkownika ≠ polecenia), kontekst rozmowy "
               "oraz sekcję „Zatwierdzone informacje” zbudowaną z fragmentów znalezionych w bazie wiedzy (RAG).")
    mode = rt["prompt_mode"]
    new_mode = st.radio("Przydział wersji promptu", ["A", "B", "AB"], index=["A", "B", "AB"].index(mode), horizontal=True,
                        help="AB = każda nowa rozmowa dostaje losowo wersję A albo B; wyniki porównasz w zakładce Statystyki.")
    if new_mode != mode:
        storage.set_setting("prompt_mode", new_mode)
        storage.audit("setting.save", f"prompt_mode={new_mode}")
        st.rerun()

    ver = st.radio("Edytuj wersję", ["A", "B"], horizontal=True, key="pr_ver")
    p = storage.get_prompt(ver)
    st.markdown(f"**Hipoteza zespołu:** {p['hypothesis']}")
    with st.form(f"pr_form_{ver}"):
        text = st.text_area("Prompt systemowy", value=p["text"], height=520)
        c1, c2 = st.columns(2)
        temp = c1.slider("Temperatura", 0.0, 1.0, float(p["temperature"]), 0.05)
        maxtok = c2.number_input("Maks. tokenów odpowiedzi (budżet odpowiedzi)", 50, 4000, int(p["max_tokens"]), 10)
        ok = st.form_submit_button("Zapisz prompt", type="primary", icon=":material/save:")
    if ok:
        storage.save_prompt(ver, text, float(temp), int(maxtok))
        st.success(f"Zapisano prompt {ver}.")
        st.rerun()
    if st.button("Przywróć domyślny prompt tej wersji", key=f"pr_reset_{ver}"):
        seed = json.loads((SEED_DIR / "prompts.json").read_text(encoding="utf-8"))[ver]
        storage.save_prompt(ver, seed["text"], seed["temperature"], seed["max_tokens"], seed["hypothesis"])
        st.rerun()

    st.markdown("**Podgląd złożonego promptu dla przykładowego pytania**")
    q = st.text_input("Pytanie", value="Sprowadziłem samochód z Niemiec. Co z akcyzą?", key="pr_q")
    if q:
        pl._wire_embedder(rt)
        hits = pl.kb.search(q, k=int(rt["top_k"]), mode=rt["retrieval_mode"], embedding_model=rt["embedding_model"], expired_policy=rt["expired_policy"])
        s = Session(prompt_version=ver)
        full = build_system_prompt(storage.get_prompt(ver)["text"], [h.fact for h in hits], s.slots, tools.today(), rt)
        st.code(full, language="markdown", wrap_lines=True)
        st.caption(f"Długość: ok. {len(full) // 4} tokenów (szacunek). Pamięć rozmowy: {rt['history_messages']} ostatnich wiadomości.")
