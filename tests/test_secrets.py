"""Klucz API z sekretów Streamlit (st.secrets): nazwa główna, inna wielkość liter, sekcje [tabele], pierwszeństwo zmiennej środowiskowej."""
import pytest
import streamlit as st

from chatbot import config


@pytest.fixture()
def secrets(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("CHATBOT_TEST_SECRETS", "1")

    def put(d):
        monkeypatch.setattr(st, "secrets", d, raising=False)
    return put


def test_top_level_key(secrets):
    secrets({"GEMINI_API_KEY": "abc123"})
    assert config.gemini_api_key() == "abc123" and config.gemini_api_key_source() == "Streamlit secrets"


@pytest.mark.parametrize("d", [{"gemini_api_key": "k1"}, {"GOOGLE_API_KEY": "k1"}, {"gemini": {"api_key": "x", "GEMINI_API_KEY": "k1"}},
                               {"general": {"nested": {"Gemini_Api_Key": "k1"}}}])
def test_other_names_case_and_sections(secrets, d):
    secrets(d)
    assert config.gemini_api_key() == "k1"


def test_placeholder_and_missing(secrets):
    secrets({"GEMINI_API_KEY": "twoj_klucz"})
    assert config.gemini_api_key() == "" and config.gemini_api_key_source() == ""
    secrets({})
    assert config.gemini_api_key() == ""


def test_environment_takes_precedence(secrets, monkeypatch):
    secrets({"GEMINI_API_KEY": "from-secrets"})
    monkeypatch.setenv("GEMINI_API_KEY", "from-env")
    assert config.gemini_api_key() == "from-env" and config.gemini_api_key_source() == ".env / zmienna środowiskowa"


def test_hermetic_by_default(monkeypatch):
    monkeypatch.delenv("CHATBOT_TEST_SECRETS", raising=False)
    monkeypatch.setattr(st, "secrets", {"GEMINI_API_KEY": "leak"}, raising=False)
    assert config.gemini_api_key() == ""
