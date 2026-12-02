"""Wspólne fixtury testów: izolowana baza SQLite, brak prawdziwego klucza API, fałszywy serwer Gemini."""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

os.environ["CHATBOT_NO_DOTENV"] = "1"   # testy są hermetyczne: prawdziwy plik .env (klucz, hasło, kontakt) ich nie dotyczy
for _k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_BASE_URL", "ADMIN_PASSWORD", "ADMIN_PASSWORD_HASH"):
    os.environ.pop(_k, None)


@pytest.fixture()
def storage(tmp_path):
    from chatbot.storage import Storage

    return Storage(tmp_path / "test.db")


@pytest.fixture()
def pipeline(storage):
    """Pipeline bez modelu (brak klucza API)."""
    from chatbot.pipeline import Pipeline

    return Pipeline(storage, llm_factory=lambda: None)


@pytest.fixture(scope="session")
def fake_gemini():
    import fake_gemini as fg

    srv = fg.start()
    yield srv
    srv.shutdown()


@pytest.fixture()
def llm_pipeline(storage, fake_gemini, monkeypatch):
    """Pipeline z prawdziwym SDK google-genai skierowanym na lokalny, fałszywy serwer Gemini."""
    from chatbot import llm
    from chatbot.pipeline import Pipeline

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_BASE_URL", fake_gemini.url)
    llm._clients.clear()
    fake_gemini.requests.clear()
    storage.set_setting("response_mode", "llm")
    yield Pipeline(storage)
    llm._clients.clear()


def ask(pipeline, text, session=None):
    """Zwraca (Reply, lista zdarzeń, sesja)."""
    s = session or pipeline.new_session()
    events = list(pipeline.run(s, text))
    final = [e[1] for e in events if e[0] == "final"]
    return (final[0] if final else None), events, s
