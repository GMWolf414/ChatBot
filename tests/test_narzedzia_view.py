"""Widok „Terminy i dokumenty”: pobranie wypełnionej listy i termin wyrejestrowania (Streamlit AppTest + funkcje narzędzi)."""
from datetime import date, timedelta
from pathlib import Path

import pytest

from chatbot import tools


def test_checklist_txt_reflects_user_ticks_and_notes():
    groups = [("Dokumenty", [("wniosek o rejestrację", True), ("tablice rejestracyjne", False)]), ("Terminy", [("30 dni", True)])]
    txt = tools.checklist_txt("Lista", groups, "zadzwonić w poniedziałek", "Źródła: gov.pl", when=date(2026, 3, 1))
    assert "[x] wniosek o rejestrację" in txt and "[ ] tablice rejestracyjne" in txt and "wykonano 2 z 3" in txt
    assert "Notatki:\nzadzwonić w poniedziałek" in txt and txt.rstrip().endswith("Źródła: gov.pl")


def test_checklist_html_escapes_everything():
    html = tools.checklist_html("T<script>", [("G<b>", [("<img src=x onerror=alert(1)>", True)])], "<script>x</script>")
    assert "<script>" not in html.replace("<style>", "") and "<img" not in html and "&lt;img" in html and "&#10003;" in html


def test_deregistration_deadline_is_30_days_from_sale_90_for_business():
    sale = date(2026, 12, 1)
    d = tools.deregistration_deadline(sale)
    assert d.last_day == sale + timedelta(days=30) and d.days_total == 30 and "wyrejestrowanie" in d.name.lower()
    assert tools.deregistration_deadline(sale, business=True).last_day == sale + timedelta(days=90)


@pytest.fixture()
def app(tmp_path, monkeypatch):
    """Widok uruchamiany na tymczasowej bazie (nie dotyka data/chatbot.db)."""
    from chatbot import services
    from chatbot.pipeline import Pipeline
    from chatbot.storage import Storage

    st_ = Storage(tmp_path / "view.db")
    pl = Pipeline(st_, llm_factory=lambda: None)
    monkeypatch.setattr(services, "get_storage", lambda: st_)
    monkeypatch.setattr(services, "get_pipeline", lambda: pl)
    from streamlit.testing.v1 import AppTest
    return AppTest.from_file(str(Path(__file__).resolve().parent.parent / "views" / "narzedzia.py"), default_timeout=30)


def test_view_runs_and_deregistration_option_works(app):
    at = app.run()
    assert not at.exception
    radio = next(r for r in at.radio if r.key == "d_kind")
    assert "Wyrejestrowanie auta (sprzedaż / zbycie)" in radio.options
    at = radio.set_value("Wyrejestrowanie auta (sprzedaż / zbycie)").run()
    assert not at.exception
    texts = " ".join(m.value for m in at.markdown)
    assert "Zawiadomienie o zbyciu pojazdu (wyrejestrowanie)" in texts and "Wniosek o rejestrację pojazdu" not in texts
    at = next(r for r in at.radio if r.key == "d_kind").set_value("Oba terminy").run()
    texts = " ".join(m.value for m in at.markdown)
    assert "Zawiadomienie o zbyciu pojazdu (wyrejestrowanie)" in texts and "Wniosek o rejestrację pojazdu" in texts


def test_view_checklist_progress_follows_ticks(app):
    at = app.run()
    boxes = [c for c in at.checkbox if c.key.startswith("chk_")]
    assert boxes and not at.exception
    boxes[0].check()
    at = at.run()
    assert not at.exception


def _chat_app(tmp_path, monkeypatch, debug: bool):
    from chatbot import services
    from chatbot.pipeline import Pipeline
    from chatbot.storage import Storage
    from streamlit.testing.v1 import AppTest

    st_ = Storage(tmp_path / "chat.db")
    pl = Pipeline(st_, llm_factory=lambda: None)
    monkeypatch.setattr(services, "get_storage", lambda: st_)
    monkeypatch.setattr(services, "get_pipeline", lambda: pl)
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "views" / "chat.py"), default_timeout=30)
    if debug:
        at.query_params["debug"] = "1"
    return at


def test_chat_view_shows_debug_line_only_with_debug_param(tmp_path, monkeypatch):
    at = _chat_app(tmp_path, monkeypatch, debug=True).run()
    at.chat_input[0].set_value("Ile mam czasu na rejestrację auta?").run()
    assert not at.exception
    assert any("[debug] trasa=" in c.value and "wersja=" in c.value for c in at.caption)
    at2 = _chat_app(tmp_path, monkeypatch, debug=False).run()
    at2.chat_input[0].set_value("Ile mam czasu na rejestrację auta?").run()
    assert not at2.exception and not any("[debug]" in c.value for c in at2.caption)
