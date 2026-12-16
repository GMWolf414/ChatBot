"""Czat z asystentem (kanał: Streamlit)."""
from __future__ import annotations

import logging
import sys

import streamlit as st

from chatbot.services import get_pipeline, get_storage
from chatbot.version import get_version

log = logging.getLogger("chatbot.ui")
pl = get_pipeline()
storage = get_storage()
rt = pl.runtime()

DEBUG = st.query_params.get("debug") == "1"      # ?debug=1 – pod odpowiedzią pokazuje trasę, flagi kontroli i wersję (diagnostyka wdrożenia)

ORIGIN_CHIPS = ["Auto kupione w Polsce", "Auto sprowadzone z UE", "Auto sprowadzone spoza UE"]


def _reset(reason: str, notice: str | None = None) -> None:
    old = st.session_state.get("session")
    if old is not None and old.logged:
        storage.end_conversation(old.id, reason)
    s = pl.new_session()
    st.session_state.session = s
    if notice:
        st.session_state.ui = [{"role": "assistant", "text": notice, "quick": ORIGIN_CHIPS[:], "route": "system"}]
    else:
        w = pl.welcome(s)
        st.session_state.ui = [{"role": "assistant", "text": w.text, "quick": w.quick_replies, "route": "system"}]


def _queue(label: str) -> None:
    st.session_state.queued = label


def _on_feedback(msg_id: int, key: str) -> None:
    val = st.session_state.get(key)
    if val is not None:
        storage.add_feedback(msg_id, st.session_state.session.id, 1 if val == 1 else -1)


def _transcript() -> str:
    lines = ["Rozmowa z Asystentem rejestracji samochodu", "=" * 44, ""]
    for m in st.session_state.ui:
        who = "Ty" if m["role"] == "user" else "Asystent"
        lines += [f"{who}:", m["text"], ""]
    lines.append("Informacje mają charakter pomocniczy – ostateczne wymagania potwierdza wydział komunikacji.")
    return "\n".join(lines)


if "session" not in st.session_state:
    _reset("init")
session = st.session_state.session
ui = st.session_state.ui

# ------------------------------------------------------------------ pasek boczny
with st.sidebar:
    st.subheader("Rozmowa")
    if st.button("Nowa rozmowa", icon=":material/restart_alt:", width="stretch"):
        _reset("user_reset")
        st.rerun()
    st.download_button("Pobierz zapis rozmowy", data=_transcript(), file_name="rozmowa-rejestracja-auta.txt",
                       icon=":material/download:", width="stretch")
    st.markdown("**Kontakt z pracownikiem**")
    st.write(rt.contact)
    st.caption(f"Czat nie zbiera danych osobowych. Zapisy rozmów są automatycznie usuwane po {rt['retention_days']} dniach. "
               f"Rozmowa wygasa po {rt['session_idle_min']} min bez aktywności.")

# ------------------------------------------------------------------ nagłówek
st.title("Asystent rejestracji samochodu")
st.info("Rozmawiasz z programem opartym na sztucznej inteligencji (AI), a nie z urzędnikiem. "
        "Nie podawaj numeru VIN, PESEL ani innych danych osobowych.", icon=":material/smart_toy:")

# ------------------------------------------------------------------ historia rozmowy
for m in ui:
    with st.chat_message(m["role"], avatar=None):
        if m.get("notice"):
            st.info(m["notice"], icon=":material/shield:")
        st.markdown(m["text"])
        if DEBUG and m.get("debug"):
            st.caption(m["debug"])
        if m["role"] == "assistant" and m.get("sources"):
            with st.expander("Źródła tej odpowiedzi"):
                for src in m["sources"]:
                    label = src["short"] or src["title"]
                    link = src["link"].split(" oraz ")[0].strip()
                    name = f"[{label}]({link})" if link.startswith("http") else label
                    old = " — **uwaga: data ważności minęła**" if src.get("expired") else ""
                    st.markdown(f"- **{src['fact']}** · {src['topic']} — {name}, ważne do {src['valid_to']}{old}")
        if m["role"] == "assistant" and m.get("msg_id"):
            key = f"fb_{m['msg_id']}"
            st.feedback("thumbs", key=key, on_change=_on_feedback, args=(m["msg_id"], key))

last = ui[-1]
if last["role"] == "assistant" and last.get("quick"):
    st.caption("Szybkie odpowiedzi:")
    cols = st.columns(2)
    for j, label in enumerate(last["quick"]):
        with cols[j % 2]:
            st.button(label, key=f"chip_{len(ui)}_{j}", on_click=_queue, args=(label,), width="stretch")

# ------------------------------------------------------------------ nowa wiadomość
prompt = st.chat_input("Napisz pytanie o rejestrację auta…", max_chars=int(rt["max_input_chars"]))
if not prompt:
    prompt = st.session_state.pop("queued", None)

if prompt:
    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        placeholder = st.empty()
        placeholder.markdown("*Asystent pisze…*")
        acc, reply, expired_msg = "", None, None
        try:
            for kind, payload in pl.run(session, prompt):
                if kind == "chunk":
                    acc += payload  # type: ignore[operator]
                    placeholder.markdown(acc + " ▌")
                elif kind == "replace":
                    acc = payload  # type: ignore[assignment]
                    placeholder.markdown(acc)
                elif kind == "expired":
                    expired_msg = payload
                elif kind == "final":
                    reply = payload
        except Exception:  # noqa: BLE001 – użytkownik nigdy nie widzi śladu stosu
            log.exception("Błąd obsługi wiadomości")
            storage.bump("event", "app_error")
            err = sys.exc_info()[1]
            acc = (f"W tej chwili nie można przygotować odpowiedzi. Informacje o rejestracji pojazdu znajdziesz na stronie "
                   f"{rt['official_url']}, a z pracownikiem wydziału komunikacji skontaktujesz się: {rt.contact}.")
            placeholder.markdown(acc)
            ui.append({"role": "user", "text": prompt})
            ui.append({"role": "assistant", "text": acc, "route": "error", "quick": ["Kontakt z pracownikiem"],
                       "debug": f"[debug] wyjątek={type(err).__name__}: {str(err)[:200]} · wersja={get_version()}"})
            st.stop()
        if expired_msg is not None:
            _reset("expired", str(expired_msg))
            st.rerun()
        placeholder.markdown(acc)
    if reply is not None:
        ui.append({"role": "user", "text": reply.user_text or prompt})
        ui.append({"role": "assistant", "text": reply.text, "sources": reply.sources, "quick": reply.quick_replies,
                   "msg_id": reply.msg_id, "notice": reply.notice, "route": reply.route,
                   "debug": f"[debug] trasa={reply.route} · flagi={reply.flags} · model={reply.model} · wersja={get_version()}"})
    st.rerun()
