"""Ustawienia: stan połączenia z OpenRouter (bez ujawniania klucza), parametry działania, limity, kontakt."""
from __future__ import annotations

import os

import streamlit as st

from chatbot import auth
from chatbot.config import DB_PATH, DEFAULT_SETTINGS, SETTINGS, openrouter_api_key, openrouter_api_key_source, openrouter_base_url, secrets_status
from chatbot.llm import get_client


def render(storage, pl, rt) -> None:
    st.subheader("Połączenie z OpenRouter")
    key_set = bool(openrouter_api_key())
    c1, c2, c3 = st.columns(3)
    c1.metric("Klucz API", f"ustawiony ({openrouter_api_key_source()})" if key_set else "BRAK")
    c2.metric("Model", rt["model"])
    c3.metric("Własny adres API", "tak" if openrouter_base_url() else "nie")
    if not key_set:
        st.warning("Nie znaleziono klucza OPENROUTER_API_KEY – asystent działa w trybie bez modelu (szablony + najbliższa zatwierdzona informacja). "
                   "Wpisz go w pliku `.env` (lokalnie) albo w sekretach Streamlit (Streamlit Cloud: Settings → Secrets, jako `OPENROUTER_API_KEY = \"…\"`) "
                   "i uruchom aplikację ponownie. Klucz utworzysz na https://openrouter.ai/keys.",
                   icon=":material/key_off:")
    with st.expander("Diagnostyka kluczy (pokazuje tylko nazwy, nigdy wartości)", expanded=not key_set):
        d = secrets_status()
        if not d["enabled"]:
            st.write("Odczyt sekretów Streamlit jest wyłączony (tryb testowy).")
        elif d["error"]:
            st.error(f"Sekretów Streamlit nie udało się wczytać: `{d['error']}`", icon=":material/error:")
            st.markdown("Najczęstsze przyczyny: wartość **bez cudzysłowu** (poprawnie: `OPENROUTER_API_KEY = \"wartość\"`), cudzysłowy typograficzne („ ”) "
                        "zamiast prostych (\"), dwie linie sklejone w jedną albo brak pliku (Streamlit Cloud: *Manage app → Settings → Secrets*).")
        else:
            st.write("Sekrety Streamlit: **wczytane**.")
            st.write("Nazwy na najwyższym poziomie: " + (", ".join(f"`{n}`" for n in d["names"]) or "brak"))
            for sec, keys in d["sections"].items():
                st.write(f"Sekcja `[{sec}]`: " + (", ".join(f"`{k}`" for k in keys) or "pusta"))
            if d["found_path"]:
                st.success(f"Klucz OpenRouter znaleziony pod nazwą `{d['found_path']}` (długość {d['found_len']} znaków).")
            else:
                st.warning("W sekretach nie ma klucza OpenRouter. Oczekiwana nazwa: `OPENROUTER_API_KEY` (na najwyższym poziomie pliku, poza sekcjami `[...]`).")
                if d["suspects"]:
                    st.write("Podobne nazwy, których aplikacja nie rozpoznała: " + ", ".join(f"`{n}`" for n in d["suspects"]))
        st.caption("Po zmianie sekretów zrestartuj aplikację (Streamlit Cloud: *Manage app → Reboot app*). Zmienna środowiskowa ma pierwszeństwo przed sekretami.")
    if st.button("Testuj połączenie z OpenRouter", disabled=not key_set, icon=":material/network_check:"):
        with st.spinner("Wysyłam krótkie zapytanie…"):
            ok, ms, detail = get_client().ping(rt["model"], timeout_s=float(rt["llm_timeout_s"]))
        (st.success if ok else st.error)(f"{'Połączono' if ok else 'Błąd'} ({ms} ms): {detail}")
        if not ok and detail.startswith(("server", "quota")):
            st.info("To **nie jest błąd konfiguracji**: klucz i model są poprawne, ale dostawca modelu lub OpenRouter chwilowo odrzuca zapytania (przeciążenie, limit zapytań albo brak środków na koncie). "
                    "Aplikacja próbuje wtedy automatycznie modelu zapasowego (ustawienie „Model zapasowy”); jeśli i on jest przeciążony, "
                    "użytkownik dostaje komunikat awaryjny z kontaktem. Spróbuj ponownie za kilka minut. Przy błędzie quota sprawdź też "
                    "saldo i limity klucza na https://openrouter.ai/credits.", icon=":material/info:")
        elif not ok and detail.startswith("auth"):
            st.info("OpenRouter odrzucił klucz: sprawdź, czy jest aktualny (nie został usunięty) i czy to klucz z https://openrouter.ai/keys.",
                    icon=":material/key:")
        storage.audit("llm.ping", f"{'ok' if ok else 'błąd'}: {detail[:120]}")
    st.caption("Klucz API jest odczytywany wyłącznie z pliku .env / zmiennych środowiskowych albo z sekretów Streamlit i nigdy nie jest zapisywany w bazie ani pokazywany w panelu.")

    st.subheader("Bezpieczeństwo panelu")
    if auth.uses_plaintext():
        st.info("Hasło administratora jest zapisane w .env jawnie (ADMIN_PASSWORD). Zalecane: wygeneruj skrót poleceniem "
                "`python scripts/hash_password.py` i wpisz go jako ADMIN_PASSWORD_HASH (a ADMIN_PASSWORD usuń).", icon=":material/lock:")
    else:
        st.success("Hasło administratora jest przechowywane jako skrót PBKDF2 (ADMIN_PASSWORD_HASH).")
    st.caption(f"Baza danych: `{DB_PATH}` ({os.path.getsize(DB_PATH) / 1024:.0f} KB). Blokada logowania: 5 błędnych prób / 10 min. Sesja panelu wygasa po 20 min bezczynności.")

    st.subheader("Parametry działania")
    groups: dict[str, list] = {}
    for spec in SETTINGS:
        groups.setdefault(spec.group, []).append(spec)
    new_values: dict = {}
    with st.form("settings_form"):
        for group, specs in groups.items():
            st.markdown(f"**{group}**")
            for sp in specs:
                cur = rt[sp.key]
                k = f"set_{sp.key}"
                if sp.kind == "int":
                    new_values[sp.key] = int(st.number_input(sp.label, min_value=int(sp.min) if sp.min is not None else None,
                                                             max_value=int(sp.max) if sp.max is not None else None, value=int(cur), step=1, help=sp.help or None, key=k))
                elif sp.kind == "float":
                    new_values[sp.key] = float(st.number_input(sp.label, value=float(cur), help=sp.help or None, key=k))
                elif sp.kind == "bool":
                    new_values[sp.key] = st.checkbox(sp.label, value=bool(cur), help=sp.help or None, key=k)
                elif sp.kind == "select":
                    opts = list(sp.options)
                    new_values[sp.key] = st.selectbox(sp.label, opts, index=opts.index(cur) if cur in opts else 0, help=sp.help or None, key=k)
                elif sp.kind == "textarea":
                    new_values[sp.key] = st.text_area(sp.label, value=str(cur), help=sp.help or None, key=k)
                else:
                    new_values[sp.key] = st.text_input(sp.label, value=str(cur), help=sp.help or None, key=k)
        ok = st.form_submit_button("Zapisz ustawienia", type="primary", icon=":material/save:")
    if ok:
        changed = []
        for sp in SETTINGS:
            if new_values[sp.key] != rt[sp.key]:
                storage.set_setting(sp.key, new_values[sp.key])
                changed.append(sp.key)
        if changed:
            storage.audit("setting.save", "zmieniono: " + ", ".join(changed))
            st.success("Zapisano: " + ", ".join(changed))
            st.rerun()
        else:
            st.info("Brak zmian.")
    with st.expander("Przywróć wartości domyślne"):
        sure = st.checkbox("Rozumiem – wszystkie ustawienia wrócą do wartości domyślnych", key="set_reset_sure")
        if st.button("Przywróć domyślne ustawienia", disabled=not sure, key="set_reset"):
            for k in DEFAULT_SETTINGS:
                storage.reset_setting(k)
            storage.audit("setting.reset", "przywrócono ustawienia domyślne")
            st.rerun()
