"""Asystent rejestracji samochodu – AC Pajace (Streamlit).

Uruchomienie:  streamlit run app.py
Konfiguracja:  plik .env (patrz .env.example) – klucz OpenRouter i hasło administratora.
"""
import streamlit as st

from chatbot.services import run_maintenance

st.set_page_config(
    page_title="Asystent rejestracji samochodu",
    page_icon="🚗",
    layout="centered",
    initial_sidebar_state="auto",
)

run_maintenance()  # retencja zapisów rozmów (domyślnie 30 dni)

# Czytelność i dostępność: większa czcionka, widoczny fokus klawiatury, przyciski na całą szerokość.
st.markdown(
    """
    <style>
      html, body, [class*="st-"] { font-size: 17px; }
      :focus-visible { outline: 3px solid #0B5CAD !important; outline-offset: 2px; }
      div.stButton > button { min-height: 2.8rem; text-align: left; white-space: normal; }
      /* podpisy: Streamlit domyślnie wyszarza je do ~3,2:1 – wymuszamy kontrast ≥ 4,5:1 (WCAG 2.1 AA) */
      [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] * , .stCaption, small { color: #3F4650 !important; opacity: 1 !important; }
    </style>
    """,
    unsafe_allow_html=True,
)

pages = [
    st.Page("views/chat.py", title="Czat z asystentem", icon=":material/chat:", default=True, url_path="czat"),
    st.Page("views/narzedzia.py", title="Terminy i dokumenty", icon=":material/checklist:", url_path="terminy"),
    st.Page("views/info.py", title="O asystencie i prywatność", icon=":material/info:", url_path="info"),
    st.Page("views/admin.py", title="Panel administratora", icon=":material/admin_panel_settings:", url_path="admin"),
]
st.navigation(pages).run()
