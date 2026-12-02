"""Terminy i dokumenty: kreator listy dokumentów (pobranie wypełnionej listy), kalkulator terminów rejestracji i wyrejestrowania (+ plik .ics), kalkulator PCC-3.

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

        groups: tools.Checklist = []
        for gi, (title, entries) in enumerate(items):
            st.markdown(f"**{title}**")
            marked = []
            for ei, entry in enumerate(entries):
                done = st.checkbox(entry, key=f"chk_{gi}_{ei}_{origin}_{who}_{seller}_{plates}")
                marked.append((entry, done))
            groups.append((title, marked))
        done_n, total_n = tools.checklist_stats(groups)
        st.progress(done_n / total_n if total_n else 0.0, text=f"Wykonano {done_n} z {total_n}")
        notes = st.text_area("Własne notatki (opcjonalnie)", key="k_notes", height=90,
                             help="Notatka trafia wyłącznie do pobieranego pliku. Nie wpisuj danych osobowych (PESEL, VIN, adres).")
        title_txt = f"Lista dokumentów – {origin.lower()}"
        footer = "Źródła: gov.pl, podatki.gov.pl, PUESC. Ostateczne wymagania potwierdza wydział komunikacji."
        d1, d2 = st.columns(2)
        with d1:
            st.download_button("Pobierz wypełnioną listę (.txt)", tools.checklist_txt(title_txt, groups, notes, footer),
                               file_name="lista-dokumentow.txt", mime="text/plain", icon=":material/download:", width="stretch")
        with d2:
            st.download_button("Pobierz do wydruku / PDF (.html)", tools.checklist_html(title_txt, groups, notes, footer),
                               file_name="lista-dokumentow.html", mime="text/html", icon=":material/print:", width="stretch")
        st.caption("Pliki zawierają Twoje odhaczenia i notatki z tej sesji. Plik .html otwórz w przeglądarce i wybierz Drukuj → Zapisz jako PDF.")

# ------------------------------------------------------------------ kalkulator terminów
with tab_dates:
    kind = st.radio("Jaki termin chcesz ustalić?",
                    ["Rejestracja auta (kupno / sprowadzenie)", "Wyrejestrowanie auta (sprzedaż / zbycie)", "Oba terminy"],
                    key="d_kind", horizontal=True)
    want_reg = kind != "Wyrejestrowanie auta (sprzedaż / zbycie)"
    want_dereg = kind != "Rejestracja auta (kupno / sprowadzenie)"
    rows = []
    if want_reg:
        st.subheader("Do kiedy muszę zarejestrować auto?")
        c1, c2 = st.columns(2)
        with c1:
            purchase = st.date_input("Data zakupu lub sprowadzenia auta", value=tools.today(), max_value=tools.today(),
                                     format="DD.MM.YYYY", key="d_purchase")
        with c2:
            business = st.checkbox("Jestem przedsiębiorcą prowadzącym obrót pojazdami (termin 90 dni)", key="d_business")
        private = st.checkbox("Kupiono od osoby prywatnej (obowiązuje deklaracja PCC-3)", value=True, key="d_private")
        rows.append(tools.registration_deadline(purchase, business))
        if private:
            rows.append(tools.pcc_deadline(purchase))
    if want_dereg:
        st.subheader("Do kiedy muszę wyrejestrować sprzedane auto?")
        c1, c2 = st.columns(2)
        with c1:
            sale = st.date_input("Data sprzedaży (zbycia) auta", value=tools.today(), max_value=tools.today(),
                                 format="DD.MM.YYYY", key="d_sale")
        with c2:
            dereg_business = st.checkbox("Sprzedaje przedsiębiorca (termin 90 dni)", key="d_dereg_business")
        rows.append(tools.deregistration_deadline(sale, dereg_business))
        st.caption("Termin dotyczy zawiadomienia wydziału komunikacji o sprzedaży auta (wyrejestrowanie sprzedanego pojazdu) – liczony od dnia "
                   "zbycia. Wyrejestrowanie z innych powodów (demontaż, kradzież, wywóz za granicę) ma osobne zasady. Tego terminu nie ma "
                   "jeszcze w zatwierdzonej bazie wiedzy – potwierdź go w wydziale komunikacji.")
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
