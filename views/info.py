"""O asystencie: zakres, ograniczenia, prywatność, źródła informacji (US_030), dostępność."""
from __future__ import annotations

import streamlit as st

from chatbot.services import get_pipeline, get_storage
from chatbot.version import get_version

pl = get_pipeline()
storage = get_storage()
rt = pl.runtime()

st.title("O asystencie i prywatność")

st.header("Do czego służy")
st.markdown(
    """
Asystent pomaga w formalnościach po zakupie auta: **dokumenty do rejestracji, opłaty i tablice, terminy, właściwy urząd,
rejestracja przez pełnomocnika, odbiór dowodu rejestracyjnego oraz podatek PCC-3 i akcyza** (auto kupione w Polsce albo
sprowadzone z UE lub spoza UE).

**Nie zajmuje się:** wyceną pojazdów, doradztwem prawnym w sporach ze sprzedawcą, polisami OC ani składaniem wniosków
i opłat w Twoim imieniu. Nie ma podglądu do kalendarza wizyt ani do statusu Twojej sprawy.
"""
)
st.info("To program oparty na sztucznej inteligencji, a nie urzędnik. Odpowiedzi opierają się na zatwierdzonej bazie wiedzy "
        "z podaniem źródła. Gdy w bazie nie ma odpowiedzi, a pytanie dotyczy formalności związanych z pojazdem, asystent może skorzystać "
        "z wiedzy ogólnej modelu językowego — taka odpowiedź jest wyraźnie oznaczona jako spoza bazy wiedzy i nie zawiera kwot ani stawek. "
        "Na pytania niezwiązane z tematem asystent odpowiada, że nie ma na ten temat informacji, i podaje kontakt do urzędu.",
        icon=":material/smart_toy:")

st.header("Prywatność")
st.markdown(
    f"""
- Czat **nie wymaga logowania** i nie ma pól na VIN, PESEL, numer dowodu ani adres. Nie podawaj tych danych w treści pytań –
  jeśli się pojawią, są automatycznie usuwane z zapisu.
- Zapisy rozmów (służące poprawie jakości) są **automatycznie usuwane po {rt['retention_days']} dniach**.
- Statystyki najczęstszych tematów są zagregowane i nie zawierają treści rozmów.
- Rozmowa wygasa po {rt['session_idle_min']} minutach bez aktywności (najwyżej {rt['session_max_hours']} godz.). Po wygaśnięciu nic nie jest przenoszone
  do nowej rozmowy.
- Pytania są przetwarzane przez zewnętrznego dostawcę modelu językowego (OpenRouter, który przekazuje je wybranemu modelowi) – w treści pytań nie podawaj danych osobowych.
"""
)

st.header("Skąd asystent czerpie informacje")
facts = pl.kb.facts(usable_only=False)
sources = storage.list_sources()
rows = []
for s in sources:
    link = s["link"] or ""
    rows.append({"Źródło": s["title"], "Właściciel": s["owner"], "Link": link.split(" oraz ")[0] if "http" in link else link,
                 "Ważne do": ".".join(reversed(s["valid_to"].split("-"))) if s["valid_to"] else ""})
if rows:
    st.dataframe(rows, hide_index=True, width="stretch",
                 column_config={"Link": st.column_config.LinkColumn("Link")})
with st.expander("Zatwierdzone informacje (baza wiedzy)"):
    for f in facts:
        if f.status != "approved":
            continue
        st.markdown(f"**{f.id} – {f.topic}**  \n{f.content}  \n*Ważne do: {f.valid_str()}*")

st.header("Dostępność")
st.markdown("Wszystkie elementy czatu (pole pytania, przyciski, lista odpowiedzi) obsłużysz samą klawiaturą (Tab, Enter, Spacja). "
            "Interfejs używa jasnego motywu o wysokim kontraście tekstu.")

st.caption(f"Wersja aplikacji: {get_version()}")

st.header("Kontakt")
st.write(f"{rt['org_name']}: {rt.contact}. Informacje urzędowe: {rt['official_url']}")
