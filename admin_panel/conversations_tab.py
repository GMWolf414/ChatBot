"""Zapisy rozmów (zanonimizowane z danych osobowych), retencja, eksport, dziennik zmian."""
from __future__ import annotations

import io

import pandas as pd
import streamlit as st

from . import fmt_ts


def render(storage, pl, rt) -> None:
    days = int(rt["retention_days"])
    st.caption(f"Zapisy rozmów są usuwane automatycznie po {days} dniach (RODO art. 5 ust. 1 lit. e). Dane osobowe wykryte w wiadomościach "
               "(PESEL, VIN, e-mail, telefon…) są usuwane PRZED zapisem. Zagregowane statystyki (bez treści) pozostają.")
    convs = storage.list_conversations(300)
    n_msgs = storage.q1("SELECT COUNT(*) c FROM messages")["c"]
    c1, c2, c3 = st.columns(3)
    c1.metric("Rozmowy w bazie", len(convs))
    c2.metric("Wiadomości w bazie", n_msgs)
    oldest = min((c["started_at"] for c in convs), default=None)
    c3.metric("Najstarsza rozmowa", fmt_ts(oldest) or "—")

    if convs:
        st.dataframe(pd.DataFrame([{
            "ID": c["id"][:8], "Start": fmt_ts(c["started_at"]), "Wiadomości": c["n_messages"], "Prompt": c["prompt_version"],
            "Sprawa": c["origin"] or "—", "Zakończenie": c["end_reason"] or "w toku"} for c in convs]), hide_index=True, width="stretch")
        pick = st.selectbox("Podgląd rozmowy", convs, format_func=lambda c: f"{fmt_ts(c['started_at'])} · {c['id'][:8]} · {c['n_messages']} wiad.", key="cv_pick")
        for m in storage.conversation_messages(pick["id"]):
            with st.chat_message("user" if m["role"] == "user" else "assistant"):
                st.markdown(m["text"])
                if m["role"] == "assistant":
                    fb = storage.q1("SELECT rating FROM feedback WHERE message_id=?", (m["id"],))
                    st.caption(f"trasa: {m['route']} · intencja: {m['intent']} · {m['t_total_ms'] or 0} ms"
                               + (f" · ocena: {'👍' if fb and fb['rating'] == 1 else '👎'}" if fb else ""))
        if st.button("Usuń tę rozmowę", icon=":material/delete:", key="cv_del"):
            storage.delete_conversation(pick["id"])
            storage.audit("conversation.delete", pick["id"][:8])
            st.rerun()
        rows = storage.q("SELECT c.id conv, c.started_at, c.prompt_version, m.ts, m.role, m.text, m.route, m.intent FROM messages m JOIN conversations c ON c.id=m.conv_id ORDER BY m.id")
        buf = io.StringIO()
        pd.DataFrame([dict(r) for r in rows]).to_csv(buf, index=False)
        st.download_button("Eksport rozmów (CSV)", buf.getvalue().encode("utf-8-sig"), file_name="rozmowy.csv", mime="text/csv", icon=":material/download:")
    else:
        st.info("Brak zapisanych rozmów.")

    with st.expander("Retencja i usuwanie"):
        if st.button(f"Usuń teraz rozmowy starsze niż {days} dni", key="cv_purge"):
            n = storage.purge_older_than(days)
            storage.audit("retention.purge", f"ręcznie: usunięto {n} rozmów")
            st.success(f"Usunięto rozmów: {n}.")
        sure = st.checkbox("Rozumiem – usunięcie WSZYSTKICH rozmów jest nieodwracalne", key="cv_all_sure")
        if st.button("Usuń wszystkie rozmowy", disabled=not sure, key="cv_all"):
            storage.purge_all_conversations()
            storage.audit("conversation.delete_all", "usunięto wszystkie rozmowy")
            st.rerun()

    st.markdown("**Dziennik zmian i zdarzeń administracyjnych**")
    aud = storage.list_audit(200)
    if aud:
        st.dataframe(pd.DataFrame([{"Kiedy": fmt_ts(a["ts"]), "Akcja": a["action"], "Szczegóły": a["detail"]} for a in aud]), hide_index=True, width="stretch")
