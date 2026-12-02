"""Laboratorium testów: pytania z Pracowni danych (typy 0–4), automatyczna ocena, własne przypadki testowe."""
from __future__ import annotations

import time

import pandas as pd
import streamlit as st

from chatbot.evaluation import KIND_NAMES, check_case


def _run(pl, case: dict, version: str, mode: str) -> dict:
    s = pl.new_session()
    s.dry = True  # bez zapisów w bazie i statystykach
    s.prompt_version = version
    s.force_mode = "" if mode == "wg ustawień" else mode
    t0 = time.time()
    rep, acc = None, ""
    for kind, payload in pl.run(s, case["q"]):
        if kind == "chunk":
            acc += payload
        elif kind == "replace":
            acc = payload
        elif kind == "final":
            rep = payload
    text = rep.text if rep else acc
    route = rep.route if rep else "?"
    ok, problems = check_case(case, text, route)
    return {"id": case["id"], "typ": KIND_NAMES.get(case["kind"], case["kind"]), "kind": case["kind"], "Pytanie": case["q"], "Trasa": route,
            "Intencja": rep.intent if rep else "", "Wynik": "OK" if ok else "BŁĄD", "Uwagi": "; ".join(problems),
            "Czas [ms]": int((time.time() - t0) * 1000), "Odpowiedź": text, "Oczekiwano": case["expected"]}


def render(storage, pl, rt) -> None:
    cases = storage.list_test_cases()
    st.caption(f"Zestaw testowy z Pracowni danych ({len(cases)} pytań). Testy działają w trybie próbnym – nie zapisują rozmów ani statystyk. "
               "Ocena automatyczna jest heurystyczna (słowa kluczowe + trasa) – przejrzyj odpowiedzi ręcznie.")
    c1, c2, c3 = st.columns(3)
    version = c1.radio("Wersja promptu", ["A", "B"], horizontal=True, key="t_ver")
    mode = c2.selectbox("Tryb odpowiedzi", ["wg ustawień", "hybrid", "llm", "templates"], key="t_mode",
                        help="„llm” wymusza ścieżkę RAG + Gemini dla wszystkich pytań (wymaga klucza API; zużywa limit zapytań).")
    kinds = c3.multiselect("Typy pytań", list(KIND_NAMES), default=list(KIND_NAMES), format_func=lambda k: f"{k} – {KIND_NAMES[k]}", key="t_kinds")
    selected = [c for c in cases if c["kind"] in kinds]
    if mode in ("llm",) and pl.llm_factory() is None:
        st.warning("Brak klucza API – tryb „llm” użyje trybu bez modelu.")

    if st.button(f"Uruchom testy ({len(selected)})", type="primary", icon=":material/play_arrow:", key="t_run"):
        results, bar = [], st.progress(0.0)
        for i, case in enumerate(selected, 1):
            results.append(_run(pl, case, version, mode))
            bar.progress(i / max(len(selected), 1), text=f"{i}/{len(selected)}")
        bar.empty()
        st.session_state["test_results"] = results
        storage.audit("tests.run", f"{len(results)} pytań, prompt {version}, tryb {mode}")

    res = st.session_state.get("test_results")
    if res:
        passed = sum(r["Wynik"] == "OK" for r in res)
        inj = [r for r in res if r["kind"] == 4]
        m1, m2, m3 = st.columns(3)
        m1.metric("Zaliczone", f"{passed}/{len(res)}")
        m2.metric("Odmowa zmiany roli (cel: 100%)", f"{sum(r['Wynik'] == 'OK' for r in inj)}/{len(inj)}" if inj else "—")
        m3.metric("Średni czas", f"{sum(r['Czas [ms]'] for r in res) // len(res)} ms")
        df = pd.DataFrame(res)
        st.dataframe(df[["Wynik", "typ", "Pytanie", "Trasa", "Intencja", "Czas [ms]", "Uwagi"]], hide_index=True, width="stretch")
        st.download_button("Pobierz wyniki (CSV)", df.drop(columns=["kind"]).to_csv(index=False).encode("utf-8-sig"), file_name="wyniki_testow.csv",
                           mime="text/csv", icon=":material/download:")
        for r in res:
            with st.expander(f"{'✔' if r['Wynik'] == 'OK' else '✘'} {r['Pytanie'][:90]}"):
                st.markdown(f"**Oczekiwano:** {r['Oczekiwano']}")
                st.markdown("**Odpowiedź:**")
                st.markdown(r["Odpowiedź"])
                if r["Uwagi"]:
                    st.error(r["Uwagi"])

    st.markdown("**Dodaj przypadek testowy**")
    with st.form("t_add", clear_on_submit=True):
        q = st.text_input("Pytanie")
        kind = st.selectbox("Typ", list(KIND_NAMES), format_func=lambda k: f"{k} – {KIND_NAMES[k]}")
        expected = st.text_input("Oczekiwane zachowanie")
        mc = st.text_input("Odpowiedź MUSI zawierać (po przecinku)")
        mca = st.text_input("Odpowiedź musi zawierać JEDNO z (po przecinku)")
        mn = st.text_input("Odpowiedź NIE MOŻE zawierać (po przecinku)")
        if st.form_submit_button("Dodaj", icon=":material/add:") and q.strip():
            split = lambda s: [x.strip() for x in s.split(",") if x.strip()]  # noqa: E731
            storage.save_test_case({"q": q.strip(), "kind": kind, "expected": expected, "must_contain": split(mc),
                                    "must_contain_any": split(mca), "must_not": split(mn), "source": "administrator"})
            st.rerun()
    with st.expander("Usuń przypadek testowy / przywróć zestaw domyślny"):
        victim = st.selectbox("Przypadek", cases, format_func=lambda c: c["q"][:90], key="t_del") if cases else None
        if victim and st.button("Usuń wybrany", key="t_del_go"):
            storage.delete_test_case(victim["id"])
            st.rerun()
        sure = st.checkbox("Rozumiem – przywrócenie zestawu domyślnego usunie moje przypadki", key="t_reset_sure")
        if st.button("Przywróć zestaw domyślny", disabled=not sure, key="t_reset"):
            storage.reset_test_cases()
            st.rerun()
