"""Baza wiedzy: fakty (W1–W7…), rejestr źródeł, import dokumentów, indeks wyszukiwania, kopia zapasowa (US_028)."""
from __future__ import annotations

import json
from datetime import date, datetime

import pandas as pd
import streamlit as st

from chatbot.chunking import chunk_text, clean_text
from chatbot.storage import text_hash

from . import fmt_ts

STATUS_LABELS = {"approved": "zatwierdzony", "review": "do weryfikacji", "archived": "zarchiwizowany"}


def _flash() -> None:
    msg = st.session_state.pop("kb_msg", None)
    if msg:
        (st.warning if msg[0] == "warn" else st.success)(msg[1])


def _expiry_label(f: dict) -> str:
    try:
        d = datetime.strptime(f["valid_to"], "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return "brak daty"
    left = (d - date.today()).days
    return f"PRZETERMINOWANY ({-left} dni temu)" if left < 0 else (f"wygasa za {left} dni" if left <= 30 else f"{left} dni")


def render(storage, pl, rt) -> None:
    _flash()
    t_facts, t_src, t_import, t_index, t_backup = st.tabs(["Fakty", "Źródła", "Import dokumentu", "Wyszukiwanie i indeks", "Kopia zapasowa"])
    sources = {s["id"]: s for s in storage.list_sources()}

    # ------------------------------------------------------------------ fakty
    with t_facts:
        st.caption("Asystent odpowiada WYŁĄCZNIE na podstawie faktów o statusie „zatwierdzony”, z podanym źródłem i datą ważności (ADR-002). "
                   "Brak źródła lub daty ważności = status „do weryfikacji” (nie jest używany w odpowiedziach).")
        facts = storage.list_facts()
        st.dataframe(pd.DataFrame([{
            "ID": f["id"], "Temat": f["topic"], "Status": STATUS_LABELS.get(f["status"], f["status"]),
            "Ważne do": f["valid_to"], "Termin": _expiry_label(f),
            "Źródło": (sources.get(f["source_id"]) or {}).get("short") or "—", "Historyjki": f["stories"]} for f in facts]),
            hide_index=True, width="stretch")

        options = ["➕ Nowy fakt"] + [f"{f['id']} – {f['topic']}" for f in facts]
        choice = st.selectbox("Edytuj fakt", options, key="kb_fact_choice")
        cur = None if choice == options[0] else storage.get_fact(choice.split(" – ")[0])
        with st.form("fact_form", clear_on_submit=False):
            topic = st.text_input("Temat", value=cur["topic"] if cur else "")
            content = st.text_area("Treść (kwoty i terminy przepisuj dokładnie ze źródła)", value=cur["content"] if cur else "", height=190)
            c1, c2, c3 = st.columns(3)
            src_ids = list(sources) or [0]
            src_idx = src_ids.index(cur["source_id"]) if cur and cur["source_id"] in src_ids else 0
            source_id = c1.selectbox("Źródło", src_ids, index=src_idx, format_func=lambda i: (sources.get(i) or {}).get("short") or (sources.get(i) or {}).get("title", "—"))
            try:
                vt = datetime.strptime(cur["valid_to"], "%Y-%m-%d").date() if cur and cur["valid_to"] else date(date.today().year, 12, 31)
            except ValueError:
                vt = date(date.today().year, 12, 31)
            valid_to = c2.date_input("Ważne do", value=vt, format="DD.MM.YYYY")
            status = c3.selectbox("Status", ["approved", "review"], index=0 if not cur or cur["status"] == "approved" else 1,
                                  format_func=lambda s: STATUS_LABELS[s])
            stories = st.text_input("Powiązane historyjki użytkownika", value=cur["stories"] if cur else "", placeholder="np. US_001, US_002")
            saved = st.form_submit_button("Zapisz fakt", type="primary", icon=":material/save:")
        if saved:
            try:
                res = storage.save_fact({"id": cur["id"] if cur else None, "topic": topic, "content": content,
                                         "source_id": source_id or None, "valid_to": valid_to.isoformat(),
                                         "status": status, "stories": stories}, actor="admin")
                msg = f"Zapisano fakt {res['id']}."
                stale = [t["key"] for t in storage.stale_templates()]
                if stale:
                    msg += f" Szablony do przeglądu (zakładka Szablony): {', '.join(stale)}."
                st.session_state["kb_msg"] = ("warn" if res["warnings"] else "ok", msg + " " + " ".join(res["warnings"]))
                st.rerun()
            except ValueError as e:
                st.error(str(e))
        if cur:
            c1, c2 = st.columns([1, 3])
            if c1.button("Archiwizuj fakt", icon=":material/archive:", key="kb_archive"):
                storage.archive_fact(cur["id"])
                st.session_state["kb_msg"] = ("ok", f"Zarchiwizowano {cur['id']} – nie jest już używany w odpowiedziach.")
                st.rerun()
            with st.expander("Historia zmian"):
                hist = storage.fact_history(cur["id"])
                for h in hist:
                    cc1, cc2 = st.columns([4, 1])
                    cc1.markdown(f"**{fmt_ts(h['changed_at'])}** · {h['changed_by']} · {STATUS_LABELS.get(h['status'], h['status'])} · ważne do {h['valid_to']}  \n{h['content'][:240]}{'…' if len(h['content']) > 240 else ''}")
                    if cc2.button("Przywróć", key=f"restore_{h['id']}"):
                        storage.save_fact({"id": cur["id"], "topic": h["topic"], "content": h["content"], "source_id": h["source_id"],
                                           "valid_to": h["valid_to"], "status": h["status"], "stories": h["stories"]}, actor="admin (przywrócenie)")
                        st.session_state["kb_msg"] = ("ok", f"Przywrócono wersję z {fmt_ts(h['changed_at'])}.")
                        st.rerun()

    # ------------------------------------------------------------------ źródła
    with t_src:
        st.caption("Rejestr źródeł: tytuł, link, właściciel, prawa do użycia, dane osobowe, data ważności, osoba odpowiedzialna.")
        st.dataframe(pd.DataFrame([{k: s[k] for k in ("id", "title", "short", "link", "owner", "valid_to", "responsible")} for s in sources.values()]),
                     hide_index=True, width="stretch")
        opts = ["➕ Nowe źródło"] + [f"{s['id']} – {s['short'] or s['title']}" for s in sources.values()]
        ch = st.selectbox("Edytuj źródło", opts, key="kb_src_choice")
        cs = None if ch == opts[0] else sources[int(ch.split(" – ")[0])]
        with st.form("src_form"):
            title = st.text_input("Tytuł", value=cs["title"] if cs else "")
            short = st.text_input("Nazwa skrócona (pokazywana w „Źródło: …”)", value=cs["short"] if cs else "")
            link = st.text_input("Link (https://…)", value=cs["link"] if cs else "")
            c1, c2 = st.columns(2)
            owner = c1.text_input("Właściciel źródła", value=cs["owner"] if cs else "")
            responsible = c2.text_input("Odpowiedzialny za aktualizację", value=cs["responsible"] if cs else "")
            c3, c4, c5 = st.columns(3)
            rights = c3.text_input("Prawa do użycia", value=cs["rights"] if cs else "urzędowy")
            personal = c4.selectbox("Dane osobowe", ["nie", "tak"], index=0 if not cs or cs["personal_data"] == "nie" else 1)
            vto = c5.text_input("Ważne do (RRRR-MM-DD)", value=cs["valid_to"] if cs else "")
            notes = st.text_area("Uwagi", value=cs["notes"] if cs else "", height=80)
            ok = st.form_submit_button("Zapisz źródło", type="primary", icon=":material/save:")
        if ok:
            if not title.strip():
                st.error("Tytuł jest wymagany.")
            else:
                storage.save_source({"id": cs["id"] if cs else None, "title": title, "short": short, "link": link, "owner": owner,
                                     "rights": rights, "personal_data": personal, "valid_to": vto, "responsible": responsible, "notes": notes})
                st.session_state["kb_msg"] = ("ok", "Zapisano źródło.")
                st.rerun()
        if cs and st.button("Usuń źródło", icon=":material/delete:", key="kb_src_del"):
            if storage.delete_source(cs["id"]):
                st.session_state["kb_msg"] = ("ok", "Usunięto źródło.")
            else:
                st.session_state["kb_msg"] = ("warn", "Nie można usunąć – źródło jest używane przez aktywne fakty.")
            st.rerun()

    # ------------------------------------------------------------------ import dokumentu
    with t_import:
        st.caption("Wklej tekst lub wczytaj plik .txt/.md. Dokument zostanie oczyszczony i podzielony na fragmenty – to PROPOZYCJE faktów "
                   "(status „do weryfikacji”), które trzeba przejrzeć, uzupełnić i zatwierdzić w zakładce Fakty.")
        up = st.file_uploader("Plik tekstowy", type=["txt", "md"], key="kb_upload")
        raw = st.text_area("…lub wklej tekst", height=160, key="kb_import_text")
        text = up.getvalue().decode("utf-8", errors="replace") if up else raw
        c1, c2, c3 = st.columns(3)
        mode = c1.selectbox("Tryb dzielenia", ["akapity", "zdania", "okno"], key="kb_mode")
        size = c2.number_input("Rozmiar [słowa]", 5, 400, 40, key="kb_size")
        overlap = c3.number_input("Nakładka [słowa]", 0, 100, 8, key="kb_overlap")
        o1, o2, o3, o4 = st.columns(4)
        cl = clean_text(text or "", o1.checkbox("puste linie", True), o2.checkbox("spacje", True),
                        o3.checkbox("numery stron", True), o4.checkbox("dzielenie wyrazów", True))
        chunks = chunk_text(cl, mode, int(size), int(overlap)) if cl.strip() else []
        st.write(f"Fragmentów: **{len(chunks)}**")
        for i, c in enumerate(chunks[:30], 1):
            st.markdown(f"`{i}.` {c}")
        if chunks:
            s1, s2 = st.columns(2)
            src = s1.selectbox("Źródło dla nowych faktów", list(sources) or [0], key="kb_imp_src",
                               format_func=lambda i: (sources.get(i) or {}).get("short") or "—")
            vt = s2.date_input("Ważne do", value=date(date.today().year, 12, 31), format="DD.MM.YYYY", key="kb_imp_vt")
            if st.button(f"Dodaj {len(chunks)} fragmentów jako fakty „do weryfikacji”", type="primary", key="kb_imp_go"):
                for c in chunks:
                    storage.save_fact({"topic": " ".join(c.split()[:8]) + "…", "content": c, "source_id": src or None,
                                       "valid_to": vt.isoformat(), "status": "review", "stories": ""}, actor="admin (import)")
                st.session_state["kb_msg"] = ("ok", f"Dodano {len(chunks)} faktów ze statusem „do weryfikacji”.")
                st.rerun()

    # ------------------------------------------------------------------ indeks i wyszukiwanie
    with t_index:
        has_key = pl.llm_factory() is not None
        have = storage.get_embeddings(rt["embedding_model"])
        usable = pl.kb.facts(True, rt["expired_policy"])
        fresh = sum(1 for f in usable if have.get(f.id, ("",))[0] == text_hash(f.topic + f.content))
        c1, c2, c3 = st.columns(3)
        c1.metric("Fakty w indeksie leksykalnym", len(usable))
        c2.metric("Fakty z aktualnym embeddingiem", f"{fresh}/{len(usable)}")
        c3.metric("Tryb wyszukiwania", rt["retrieval_mode"])
        if pl.kb.last_embedding_error:
            st.warning(f"Ostatni błąd embeddingów (wyszukiwanie przeszło na tryb leksykalny): {pl.kb.last_embedding_error}")
        if st.button("Przebuduj indeks wektorowy", disabled=not has_key, icon=":material/refresh:",
                     help=None if has_key else "Wymaga klucza OPENROUTER_API_KEY w .env"):
            storage.clear_embeddings()
            pl._wire_embedder(rt)
            pl.kb._emb_fail_until = 0
            n, err = pl.kb.ensure_embeddings(rt["embedding_model"])
            (st.error if err else st.success)(err or f"Policzono embeddingi: {n}.")
        st.markdown("**Test wyszukiwania**")
        q = st.text_input("Pytanie testowe", placeholder="np. czy mogę zostawić stare tablice?", key="kb_q")
        if q:
            pl._wire_embedder(rt)
            hits = pl.kb.search(q, k=int(rt["top_k"]), mode=rt["retrieval_mode"], embedding_model=rt["embedding_model"],
                                expired_policy=rt["expired_policy"])
            st.dataframe(pd.DataFrame([{"ID": h.fact.id, "Temat": h.fact.topic, "Wynik": round(h.score, 2), "Leksykalny": round(h.lexical, 2),
                                        "Semantyczny": round(h.semantic, 2) if h.semantic is not None else None} for h in hits]),
                         hide_index=True, width="stretch")

    # ------------------------------------------------------------------ kopia zapasowa
    with t_backup:
        st.download_button("Pobierz bazę wiedzy (JSON)", json.dumps(storage.export_kb(), ensure_ascii=False, indent=2),
                           file_name="baza_wiedzy.json", mime="application/json", icon=":material/download:")
        st.caption("Plik ma ten sam format co data/seed/knowledge_base.json – można go zatwierdzić w repozytorium jako nowy punkt wyjścia.")
        up = st.file_uploader("Wczytaj bazę wiedzy z pliku JSON", type=["json"], key="kb_restore")
        replace = st.checkbox("Zastąp całą bazę (inaczej: dopisz/zaktualizuj po ID)", key="kb_restore_replace")
        if up and st.button("Wczytaj", key="kb_restore_go"):
            try:
                data = json.loads(up.getvalue().decode("utf-8"))
                n = storage.import_kb(data, actor="admin (import JSON)", replace=replace)
                st.session_state["kb_msg"] = ("ok", f"Wczytano faktów: {n}.")
                st.rerun()
            except Exception as e:  # noqa: BLE001
                st.error(f"Nieprawidłowy plik: {e}")
