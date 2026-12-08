from datetime import date, timedelta

import pytest

from chatbot import auth, tools
from chatbot.chunking import chunk_text, clean_text


def test_fact_without_source_or_date_goes_to_review(storage):
    res = storage.save_fact({"topic": "Test", "content": "Treść", "source_id": None, "valid_to": "", "status": "approved"})
    assert res["status"] == "review" and res["warnings"]
    from chatbot.knowledge import KnowledgeBase

    assert all(f.id != res["id"] for f in KnowledgeBase(storage).facts())   # niezatwierdzony fakt nie jest używany (US_028)


def test_fact_history_and_archive(storage):
    f = storage.get_fact("W1")
    storage.save_fact({**f, "content": f["content"] + " (zmiana)"}, actor="test")
    hist = storage.fact_history("W1")
    assert len(hist) == 2 and hist[0]["changed_by"] == "test"
    storage.archive_fact("W1")
    assert "W1" not in [x["id"] for x in storage.list_facts()]


def test_source_in_use_cannot_be_deleted(storage):
    assert storage.delete_source(1) is False


def test_retention_purge_keeps_aggregates(storage):
    storage.start_conversation("c1", "A")
    storage.log_message("c1", "user", "stare pytanie")
    storage.bump("intent", "documents")
    storage.ex("UPDATE conversations SET started_at=?", (1.0,))
    storage.ex("UPDATE messages SET ts=?", (1.0,))
    assert storage.purge_older_than(30) == 1
    assert storage.q1("SELECT COUNT(*) c FROM messages")["c"] == 0
    assert storage.stats("intent")          # liczniki zagregowane przetrwały


def test_settings_roundtrip(storage):
    storage.set_setting("top_k", 6)
    assert storage.get_settings()["top_k"] == 6
    storage.reset_setting("top_k")
    assert storage.get_settings()["top_k"] == 4


def test_tools_staleness_flow(storage):
    assert storage.stale_tools() == []
    f = storage.get_fact("W7")
    storage.save_fact({**f, "content": f["content"].replace("2%", "3%")})
    assert any("W7" in x for x in storage.stale_tools())
    storage.approve_tools()
    assert storage.stale_tools() == []


def test_deadlines_and_pcc():
    d = date(2026, 11, 15)
    assert tools.registration_deadline(d).last_day == date(2026, 12, 15)
    assert tools.registration_deadline(d, business=True).last_day == date(2027, 2, 13)
    assert tools.pcc_deadline(d).last_day == date(2026, 11, 29)
    assert tools.pcc_tax(22000) == {"applies": True, "tax": 440.0, "value": 22000}
    assert tools.pcc_tax(1000)["applies"] is False and tools.pcc_tax(1000.01)["applies"] is True
    assert tools.pcc_tax(15000)["tax"] == 300.0


def test_ics_is_valid_rfc5545():
    ics = tools.build_ics([("Ostatni dzień: wniosek, rejestracja", date(2026, 12, 15), "Opis; z średnikiem\ni nową linią")])
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    assert "DTSTART;VALUE=DATE:20261215" in ics and "DTEND;VALUE=DATE:20261216" in ics and "TRIGGER:-P3D" in ics
    assert "\\;" in ics and "\\n" in ics and "\\," in ics
    assert all(len(l.encode()) <= 75 for l in ics.split("\r\n"))


def test_password_hashing_and_verification(monkeypatch, storage):
    h = auth.make_hash("bardzo-tajne-haslo")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", h)
    assert auth.is_configured() and not auth.uses_plaintext()
    assert auth.verify_password("bardzo-tajne-haslo") and not auth.verify_password("zle")
    assert auth.verify_password("") is False


def test_plaintext_password_and_disabled_panel(monkeypatch, storage):
    assert auth.is_configured() is False
    assert auth.try_login(storage, "cokolwiek")[0] is False
    monkeypatch.setenv("ADMIN_PASSWORD", "haslo-jawne-12")
    assert auth.is_configured() and auth.uses_plaintext() and auth.verify_password("haslo-jawne-12")


def test_login_lockout_after_failures(monkeypatch, storage):
    monkeypatch.setenv("ADMIN_PASSWORD", "haslo-jawne-12")
    monkeypatch.setattr(auth.time, "sleep", lambda s: None)
    for _ in range(auth.MAX_FAILS):
        assert auth.try_login(storage, "zle")[0] is False
    ok, msg = auth.try_login(storage, "haslo-jawne-12")   # nawet poprawne hasło jest blokowane
    assert ok is False and "Zbyt wiele" in msg


def test_placeholder_secrets_are_treated_as_unset(monkeypatch):
    from chatbot.config import openrouter_api_key

    monkeypatch.setenv("OPENROUTER_API_KEY", "twoj_klucz")
    assert openrouter_api_key() == ""


def test_chunking():
    text = "Strona 3\n\nRejestra-\ncja pojazdu trwa 30 dni.   Potem jest kara.\n\n\n\n- 4 -\nDrugi akapit."
    cl = clean_text(text)
    assert "Rejestracja" in cl and "Strona" not in cl and "- 4 -" not in cl and "\n\n\n" not in cl
    assert chunk_text(cl, "akapity", 40, 8) == ["Rejestracja pojazdu trwa 30 dni. Potem jest kara.", "Drugi akapit."]
    long = " ".join(f"słowo{i}" for i in range(100))
    chunks = chunk_text(long, "okno", 40, 8)
    assert len(chunks) == 3 and chunks[0].split()[-8:] == chunks[1].split()[:8]
