"""Wspólne fixtury testów: izolowana baza SQLite, brak prawdziwego klucza API, fałszywy serwer OpenRouter."""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

os.environ["CHATBOT_NO_DOTENV"] = "1"   # testy są hermetyczne: prawdziwy plik .env (klucz, hasło, kontakt) ich nie dotyczy
for _k in ("OPENROUTER_API_KEY", "OPENROUTER_BASE_URL", "OPENROUTER_MODEL", "OPENROUTER_FALLBACK_MODEL", "ADMIN_PASSWORD", "ADMIN_PASSWORD_HASH"):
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
def fake_llm():
    import fake_openrouter as fg

    srv = fg.start()
    yield srv
    srv.shutdown()


@pytest.fixture()
def llm_pipeline(storage, fake_llm, monkeypatch):
    """Pipeline z prawdziwym klientem OpenRouter skierowanym na lokalny, fałszywy serwer."""
    from chatbot import llm
    from chatbot.pipeline import Pipeline

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("OPENROUTER_BASE_URL", fake_llm.url)
    llm._clients.clear()
    fake_llm.requests.clear()
    storage.set_setting("response_mode", "llm")
    yield Pipeline(storage)
    llm._clients.clear()


def ask(pipeline, text, session=None):
    """Zwraca (Reply, lista zdarzeń, sesja)."""
    s = session or pipeline.new_session()
    events = list(pipeline.run(s, text))
    final = [e[1] for e in events if e[0] == "final"]
    return (final[0] if final else None), events, s
