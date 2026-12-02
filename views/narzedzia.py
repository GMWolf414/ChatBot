"""Terminy i dokumenty: kreator listy dokumentów, kalkulator terminów (+ plik .ics), kalkulator PCC-3.

Narzędzia nie wywołują modelu i nie zbierają danych osobowych – wszystko liczy się w przeglądarce użytkownika / sesji.
Treść list pochodzi z tych samych szablonów co odpowiedzi czatu (jedno źródło prawdy: baza wiedzy W1–W7).
"""
from __future__ import annotations

from datetime import date

import streamlit as st

from chatbot import tools
from chatbot.nlp import fmt_pln
from chatbot.services import get_pipeline, get_storage

pl = get_pipeline()
storage = get_storage()
rt = pl.runtime()

st.title("Terminy i dokumenty")
st.caption("Narzędzia pomocnicze – nie zbierają danych osobowych. Ostateczne wymagania potwierdza wydział komunikacji.")

stale = storage.stale_tools()
if stale:
    st.warning("Treść bazy wiedzy została zmieniona po ostatnim zatwierdzeniu narzędzi (" + "; ".join(stale) +
               "). Wyniki mogą być nieaktualne – poproś administratora o weryfikację.", icon=":material/warning:")

tab_list, tab_dates, tab_pcc = st.tabs(["Lista dokumentów", "Kalkulator terminów", "Kalkulator PCC-3"])


def _bullets(key: str) -> list[str]:
    r = pl.engine.render(key, rt, "A")
    return tools.bullets(r.text) if r else []


# ------------------------------------------------------------------ kreator listy dokumentów
with tab_list:
    st.subheader("Spersonalizowana lista dokumentów")
    origin = st.radio("Skąd jest auto?", ["Kupione w Polsce", "Sprowadzone z UE", "Sprowadzone spoza UE"], key="k_origin")
    seller = None
    if origin == "Kupione w Polsce":
        seller = st.radio("Od kogo kupiono auto?", ["Od osoby prywatnej", "Od firmy (faktura VAT lub VAT-marża)"], key="k_seller")
    who = st.radio("Kto złoży wniosek w urzędzie?", ["Osobiście", "Przez pełnomocnika"], key="k_who", horizontal=True)
    plates = None
    if origin == "Kupione w Polsce":
        plates = st.radio("Tablice rejestracyjne", ["Zachowam dotychczasowe polskie tablice", "Wymienię na standardowe",
                                                    "Chcę tablice indywidualne"], key="k_plates")

    base = _bullets("documents.pl")
    items: list[tuple[str, list[str]]] = []
    if not base:
        st.error("Szablon listy dokumentów jest nieaktualny lub wyłączony – skontaktuj się z administratorem.")
    else:
        if origin == "Kupione w Polsce":
            items.append(("Dokumenty do rejestracji (auto kupione w Polsce)", base))
        else:
            extra = _bullets("documents.ue" if origin == "Sprowadzone z UE" else "documents.non_ue")
            items.append(("Podstawowe dokumenty rejestracyjne", [b for b in base if "tablice" not in b and "dotychczasowy dowód" not in b]))
            items.append(("Dodatkowo przy aucie sprowadzonym z zagranicy", extra))
        if who == "Przez pełnomocnika":
            items.append(("Pełnomocnik", ["pisemne pełnomocnictwo", "opłata skarbowa 17 zł (zwolnieni: małżonek, rodzice, dziadkowie, dzieci, wnuki, rodzeństwo)"]))
        if seller and seller.startswith("Od osoby"):
            items.append(("Podatek PCC (zakup od osoby prywatnej, wartość powyżej 1000 zł)",
                          ["deklaracja PCC-3 (np. przez e-Urząd Skarbowy) – w ciągu 14 dni od zawarcia umowy",
                           "wpłata 2% wartości rynkowej pojazdu na mikrorachunek podatkowy"]))
        elif seller:
            items.append(("Podatek PCC", ["przy zakupie od firmy na fakturę VAT lub VAT-marża PCC nie obowiązuje"]))
        if plates:
            cost = {"Zachowam": "66,50 zł", "Wymienię": "160 zł", "Chcę tab": "1080 zł"}[plates[:8]]
            items.append(("Opłata za rejestrację", [f"{cost} (tablice: {plates.lower()})"]))
        else:
            items.append(("Opłata za rejestrację", ["opłaty dla auta sprowadzonego z zagranicy nie ma w zatwierdzonej bazie wiedzy – potwierdź w wydziale komunikacji"]))
        items.append(("Terminy", [f"wniosek o rejestrację: {tools.REG_DAYS} dni od zakupu / sprowadzenia (90 dni dla przedsiębiorców prowadzących obrót pojazdami)"]))

        out_lines = [f"Lista dokumentów – {origin.lower()}", ""]
        for gi, (title, entries) in enumerate(items):
            st.markdown(f"**{title}**")
            out_lines.append(title)
            for ei, entry in enumerate(entries):
                st.checkbox(entry, key=f"chk_{gi}_{ei}_{origin}_{who}_{seller}_{plates}")
                out_lines.append(f"[ ] {entry}")
            out_lines.append("")
        out_lines.append("Źródła: gov.pl, podatki.gov.pl, PUESC. Ostateczne wymagania potwierdza wydział komunikacji.")
        st.download_button("Pobierz listę do wydrukowania (.txt)", "\n".join(out_lines), file_name="lista-dokumentow.txt",
                           icon=":material/download:")

# ------------------------------------------------------------------ kalkulator terminów
with tab_dates:
    st.subheader("Do kiedy muszę zarejestrować auto?")
    c1, c2 = st.columns(2)
    with c1:
        purchase = st.date_input("Data zakupu lub sprowadzenia auta", value=tools.today(), max_value=tools.today(),
                                 format="DD.MM.YYYY", key="d_purchase")
    with c2:
        business = st.checkbox("Jestem przedsiębiorcą prowadzącym obrót pojazdami (termin 90 dni)", key="d_business")
    private = st.checkbox("Kupiono od osoby prywatnej (obowiązuje deklaracja PCC-3)", value=True, key="d_private")

    reg = tools.registration_deadline(purchase, business)
    rows = [reg]
    if private:
        rows.append(tools.pcc_deadline(purchase))
    for d in rows:
        with st.container(border=True):
            st.markdown(f"**{d.name}** — {d.days_total} dni")
            m1, m2, m3 = st.columns(3)
            m1.metric("Ostatni dzień", tools.fmt_date(d.last_day))
            m2.metric("Zostało dni", max(d.left, 0))
            m3.metric("Stan", d.status)
            st.write(d.sentence())
            if d.left < 0:
                st.warning(f"Termin minął. Skontaktuj się z urzędem: {rt.contact}", icon=":material/call:")
    events = [(f"Ostatni dzień: {r.name}", r.last_day, f"{r.name} – termin {r.days_total} dni. Źródło: gov.pl, podatki.gov.pl.") for r in rows]
    st.download_button("Dodaj do kalendarza (.ics, przypomnienie 3 dni wcześniej)", tools.build_ics(events),
                       file_name="terminy-rejestracji.ics", mime="text/calendar", icon=":material/event:")
    st.caption("Plik kalendarza powstaje na bieżąco – asystent nie zapisuje daty zakupu ani żadnych danych kontaktowych.")

# ------------------------------------------------------------------ kalkulator PCC-3
with tab_pcc:
    st.subheader("Ile wynosi PCC-3?")
    seller_pcc = st.radio("Od kogo kupiono auto?", ["Od osoby prywatnej (umowa sprzedaży)", "Od firmy (faktura VAT lub VAT-marża)"], key="p_seller")
    value = st.number_input("Wartość rynkowa pojazdu [zł]", min_value=0.0, value=20000.0, step=500.0, format="%.2f", key="p_value")
    if seller_pcc.startswith("Od firmy"):
        st.success("Przy zakupie od firmy na fakturę VAT lub VAT-marża podatek PCC nie obowiązuje.")
    else:
        r = tools.pcc_tax(value)
        if r["applies"]:
            st.metric("Podatek PCC (2% wartości rynkowej)", fmt_pln(r["tax"]))
            st.markdown(f"Deklarację **PCC-3** złóż w ciągu **{tools.PCC_DAYS} dni** od zawarcia umowy (np. przez e-Urząd Skarbowy), "
                        "a podatek wpłać na mikrorachunek podatkowy.")
        else:
            st.success("Dla wartości do 1000 zł podatek PCC nie obowiązuje (obowiązek dotyczy zakupów powyżej 1000 zł).")
    st.caption("Źródło: podatki.gov.pl i PUESC. Kalkulator nie zastępuje decyzji urzędu skarbowego – podstawą jest wartość rynkowa pojazdu.")
