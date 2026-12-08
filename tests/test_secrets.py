"""Klucz API z sekretów Streamlit (st.secrets): nazwa główna, inna wielkość liter, sekcje [tabele], pierwszeństwo zmiennej środowiskowej."""
import pytest
import streamlit as st

from chatbot import config


@pytest.fixture()
def secrets(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_KEY", raising=False)
    monkeypatch.setenv("CHATBOT_TEST_SECRETS", "1")

    def put(d):
        monkeypatch.setattr(st, "secrets", d, raising=False)
    return put


def test_top_level_key(secrets):
    secrets({"OPENROUTER_API_KEY": "abc123"})
    assert config.openrouter_api_key() == "abc123" and config.openrouter_api_key_source() == "Streamlit secrets"


@pytest.mark.parametrize("d", [{"openrouter_api_key": "k1"}, {"OPENROUTER_KEY": "k1"}, {"openrouter": {"api_key": "x", "OPENROUTER_API_KEY": "k1"}},
                               {"general": {"nested": {"OpenRouter_Api_Key": "k1"}}}, {"openrouter": {"api_key": "k1"}}, {"OpenRouter": {"KEY": "k1"}},
                               {"openrouter-api-key": "k1"}, {"OpenRouter API Key": "k1"}])
def test_other_names_case_and_sections(secrets, d):
    secrets(d)
    assert config.openrouter_api_key() == "k1"


def test_placeholder_and_missing(secrets):
    secrets({"OPENROUTER_API_KEY": "twoj_klucz"})
    assert config.openrouter_api_key() == "" and config.openrouter_api_key_source() == ""
    secrets({})
    assert config.openrouter_api_key() == ""


def test_environment_takes_precedence(secrets, monkeypatch):
    secrets({"OPENROUTER_API_KEY": "from-secrets"})
    monkeypatch.setenv("OPENROUTER_API_KEY", "from-env")
    assert config.openrouter_api_key() == "from-env" and config.openrouter_api_key_source() == ".env / zmienna środowiskowa"


def test_hermetic_by_default(monkeypatch):
    monkeypatch.delenv("CHATBOT_TEST_SECRETS", raising=False)
    monkeypatch.setattr(st, "secrets", {"OPENROUTER_API_KEY": "leak"}, raising=False)
    assert config.openrouter_api_key() == ""


def test_generic_key_name_outside_openrouter_section_is_not_accepted(secrets):
    secrets({"stripe": {"api_key": "sk_live_nope"}, "api_key": "nope"})
    assert config.openrouter_api_key() == ""


def test_status_lists_names_but_never_values(secrets):
    secrets({"OPENROUTER_API_KEY": "SECRET-VALUE-123", "ADMIN_PASSWORD": "pw", "openrouter": {"model": "m"}, "stripe_key": "z"})
    d = config.secrets_status()
    assert d["loaded"] and d["found_path"] == "OPENROUTER_API_KEY" and d["found_len"] == len("SECRET-VALUE-123")
    assert "SECRET-VALUE-123" not in str(d) and "pw" not in str(d["names"]) and d["sections"] == {"openrouter": ["model"]}
    assert "stripe_key" in d["suspects"]


def test_status_reports_parse_error_without_path(secrets):
    class Broken:
        def __iter__(self):
            raise Exception("Error parsing secrets file at /home/appuser/.streamlit/secrets.toml: Invalid value (at line 1, column 18)")
    secrets(Broken())
    d = config.secrets_status()
    assert not d["loaded"] and "Invalid value (at line 1, column 18)" in d["error"] and "/home/appuser" not in d["error"]
    assert config.openrouter_api_key() == ""
