"""Panel administratora – dostęp po haśle z pliku .env."""
from __future__ import annotations

import time

import streamlit as st

from admin_panel import conversations_tab, kb_tab, prompts_tab, settings_tab, stats, templates_tab, tests_tab
from chatbot import auth, config
from chatbot.services import get_pipeline, get_storage

storage = get_storage()
pl = get_pipeline()

# panel potrzebuje szerszego układu niż czat (tabele, formularze)
st.markdown('<style>[data-testid="stMainBlockContainer"]{max-width:1240px}</style>', unsafe_allow_html=True)
st.title("Panel administratora")

if not auth.is_configured():
    st.error("Panel jest wyłączony, bo nie ustawiono hasła administratora (w pliku `.env` ani w sekretach Streamlit).", icon=":material/lock:")
    st.markdown("Skopiuj `.env.example` do `.env` (lub wpisz w sekretach Streamlit) `ADMIN_PASSWORD` (lub bezpieczniej `ADMIN_PASSWORD_HASH` – "
                "`python scripts/hash_password.py`) i uruchom aplikację ponownie.")
    _diag = config.secrets_status()
    if _diag["error"] and not _diag["error"].startswith("No secrets"):
        st.warning("Sekrety Streamlit istnieją, ale **nie udało się ich wczytać** — wartości nie zostały odczytane (hasło i klucz OpenRouter też). "
                   f"Szczegóły: `{_diag['error']}`. Najczęstsza przyczyna: wartość bez cudzysłowu (poprawnie: `NAZWA = \"wartość\"`) "
                   "albo cudzysłowy typograficzne („ ”) z edytora tekstu zamiast prostych (\").", icon=":material/error:")
    st.stop()

now = time.time()
if st.session_state.get("admin_ok") and now > st.session_state.get("admin_until", 0):
    st.session_state.admin_ok = False
    st.info("Sesja administratora wygasła z powodu bezczynności. Zaloguj się ponownie.")

if not st.session_state.get("admin_ok"):
    wait = auth.lockout_remaining(storage)
    if wait:
        st.error(f"Zbyt wiele nieudanych prób logowania. Spróbuj ponownie za {wait // 60 + 1} min.")
        st.stop()
    with st.form("admin_login"):
        pw = st.text_input("Hasło administratora", type="password")
        go = st.form_submit_button("Zaloguj", type="primary", icon=":material/login:")
    if go:
        ok, msg = auth.try_login(storage, pw)
        if ok:
            st.session_state.admin_ok = True
            st.session_state.admin_until = time.time() + auth.SESSION_IDLE_S
            st.rerun()
        else:
            st.error(msg)
    st.stop()

st.session_state.admin_until = now + auth.SESSION_IDLE_S
rt = pl.runtime()

left, right = st.columns([3, 1])
left.caption(f"Zalogowano jako administrator · sesja wygasa po {auth.SESSION_IDLE_S // 60} min bezczynności")
if right.button("Wyloguj", icon=":material/logout:"):
    st.session_state.admin_ok = False
    storage.audit("admin.logout", "wylogowanie")
    st.rerun()

tabs = st.tabs(["Statystyki", "Baza wiedzy", "Szablony", "Prompty", "Ustawienia", "Testy", "Rozmowy i dziennik"])
with tabs[0]:
    stats.render(storage, pl, rt)
with tabs[1]:
    kb_tab.render(storage, pl, rt)
with tabs[2]:
    templates_tab.render(storage, pl, rt)
with tabs[3]:
    prompts_tab.render(storage, pl, rt)
with tabs[4]:
    settings_tab.render(storage, pl, rt)
with tabs[5]:
    tests_tab.render(storage, pl, rt)
with tabs[6]:
    conversations_tab.render(storage, pl, rt)
