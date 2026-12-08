"""Konfiguracja: zmienne z pliku .env + ustawienia edytowalne w panelu administratora.

Sekrety (klucz OpenRouter, hasło administratora) są czytane WYŁĄCZNIE ze zmiennych środowiskowych
(plik .env, ignorowany w .gitignore) lub ze st.secrets – nigdy z bazy ani z kodu.
Pozostałe ustawienia mają wartości domyślne poniżej i mogą być zmieniane w panelu (zapis w SQLite).
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
if not os.getenv("CHATBOT_NO_DOTENV"):  # testy ustawiają tę flagę, żeby prawdziwy .env nie wpływał na wyniki
    load_dotenv(BASE_DIR / ".env", override=False)

SEED_DIR = BASE_DIR / "data" / "seed"
DATA_DIR = Path(os.getenv("CHATBOT_DATA_DIR") or (BASE_DIR / "data"))
DB_PATH = DATA_DIR / "chatbot.db"
TIMEZONE = "Europe/Warsaw"

# wartości, które użytkownik mógł zostawić z szablonu .env.example
_PLACEHOLDERS = {"", "twoj_klucz", "twój_klucz", "your_key", "your_api_key", "wpisz_klucz", "changeme", "zmien_mnie"}


# Dodatkowe nazwy, pod którymi sekret może leżeć w st.secrets. Nazwy porównujemy „luźno” (bez wielkości liter i znaków innych niż litery/cyfry:
# OPENROUTER_API_KEY = openrouter-api-key = OpenRouter API Key), także wewnątrz sekcji [tabel].
_SECRET_ALIASES = {
    "OPENROUTER_API_KEY": ("OPENROUTER_API_KEY", "OPENROUTER_KEY", "OPEN_ROUTER_API_KEY", "OPENROUTER_TOKEN"),
}
# Klucz o ogólnej nazwie (api_key, key, token) jest akceptowany, gdy leży w sekcji o nazwie zawierającej openrouter: [openrouter] api_key = "…"
_SECTION_RULES = {"OPENROUTER_API_KEY": (("openrouter",), ("apikey", "key", "token"))}


def _norm(name) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _locate(node, name: str, depth: int = 0, path: str = "", in_section: bool = False) -> tuple[str, str]:
    """Szuka sekretu `name` w (zagnieżdżonym do 2 poziomów) słowniku sekretów Streamlit. Zwraca (ścieżka, wartość) albo ("", "")."""
    try:
        items = list(node.items())
    except Exception:
        return "", ""
    wanted = {_norm(n) for n in _SECRET_ALIASES.get(name, (name,))}
    hints, generic = _SECTION_RULES.get(name, ((), ()))
    scalars = [(k, v) for k, v in items if not hasattr(v, "items") and str(v).strip()]
    for accept in (wanted, generic if in_section else ()):      # dokładna nazwa ma pierwszeństwo przed nazwą ogólną w sekcji [openrouter]
        for k, v in scalars:
            if _norm(k) in accept:
                return (f"{path}.{k}" if path else str(k)), str(v)
    if depth < 2:
        for k, v in items:
            if hasattr(v, "items"):
                hit = _locate(v, name, depth + 1, f"{path}.{k}" if path else str(k), in_section or any(h in _norm(k) for h in hints))
                if hit[1]:
                    return hit
    return "", ""


def _secrets_enabled() -> bool:
    # testy są hermetyczne: prawdziwe sekrety Streamlit (~/.streamlit/secrets.toml) ich nie dotyczą
    return not (os.getenv("CHATBOT_NO_DOTENV") and not os.getenv("CHATBOT_TEST_SECRETS"))


def _streamlit_secret(name: str) -> str:
    if not _secrets_enabled():
        return ""
    try:  # st.secrets rzuca wyjątek, gdy nie ma pliku secrets.toml lub jest uszkodzony
        import streamlit as st

        return _locate(st.secrets, name)[1]
    except Exception:
        return ""


def secrets_status(name: str = "OPENROUTER_API_KEY") -> dict:
    """Diagnostyka sekretów Streamlit dla panelu: czy plik się wczytał, jakie NAZWY kluczy widzi aplikacja i czy znalazła `name`.
    Nigdy nie zwraca wartości (tylko długość znalezionego klucza)."""
    out = {"enabled": _secrets_enabled(), "loaded": False, "error": "", "names": [], "sections": {}, "found_path": "", "found_len": 0, "suspects": []}
    if not out["enabled"]:
        return out
    try:
        import streamlit as st

        sec = st.secrets
        for k in list(sec):
            v = sec[k]
            if hasattr(v, "items"):
                out["sections"][str(k)] = [str(x) for x in v.keys()]
            else:
                out["names"].append(str(k))
        out["loaded"] = True
        out["found_path"], val = _locate(sec, name)
        out["found_len"] = len(val.strip().strip('"').strip("'"))
        flat = out["names"] + [f"{s}.{x}" for s, xs in out["sections"].items() for x in xs]
        out["suspects"] = [x for x in flat if x != out["found_path"] and re.search(r"openrouter|api|key|klucz", x, re.I)]
    except Exception as e:  # noqa: BLE001
        msg = re.sub(r"secrets file at \S+?:", "secrets file:", str(e))
        out["error"] = msg[:240]
    return out


def get_secret(name: str, default: str = "") -> str:
    """Zwraca sekret: ze zmiennej środowiskowej / pliku .env, a gdy jej brak – ze st.secrets (np. Streamlit Community Cloud)."""
    value = os.getenv(name) or _streamlit_secret(name)
    value = (value or "").strip().strip('"').strip("'")
    if value.lower() in _PLACEHOLDERS:
        return default
    return value


def secret_source(name: str) -> str:
    """Skąd pochodzi sekret: „.env / zmienna środowiskowa”, „Streamlit secrets” albo „” (brak). Nigdy nie zwraca wartości."""
    names = _SECRET_ALIASES.get(name, (name,))
    if any(get_secret_env(n) for n in names):
        return ".env / zmienna środowiskowa"
    return "Streamlit secrets" if _streamlit_secret(name).strip().strip('"').strip("'").lower() not in _PLACEHOLDERS else ""


def get_secret_env(name: str) -> str:
    v = (os.getenv(name) or "").strip().strip('"').strip("'")
    return "" if v.lower() in _PLACEHOLDERS else v


def openrouter_api_key() -> str:
    return get_secret("OPENROUTER_API_KEY")


def openrouter_api_key_source() -> str:
    return secret_source("OPENROUTER_API_KEY")


def openrouter_base_url() -> str:
    """Opcjonalny własny adres API (np. serwer pośredniczący lub testowy). Domyślnie https://openrouter.ai/api/v1."""
    return get_secret("OPENROUTER_BASE_URL")


def admin_password() -> str:
    return get_secret("ADMIN_PASSWORD")


def admin_password_hash() -> str:
    return get_secret("ADMIN_PASSWORD_HASH")


# --------------------------------------------------------------------------------------
# Ustawienia edytowalne w panelu administratora
# --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class SettingSpec:
    key: str
    default: Any
    label: str
    help: str = ""
    kind: str = "text"  # text | int | float | bool | select | textarea
    options: tuple = ()
    min: float | None = None
    max: float | None = None
    group: str = "Ogólne"


DEFAULT_MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
DEFAULT_FALLBACK_MODEL = "nvidia/nemotron-3-ultra-550b-a55b:free"
DEFAULT_EMBEDDING_MODEL = "openai/text-embedding-3-small"

SETTINGS: list[SettingSpec] = [
    # --- model językowy
    SettingSpec("model", get_secret("OPENROUTER_MODEL", DEFAULT_MODEL), "Model (OpenRouter)",
                "Nazwa w formacie dostawca/model, np. nvidia/nemotron-3-ultra-550b-a55b, openai/gpt-4o-mini, anthropic/claude-haiku-4.5 "
                "(lista: openrouter.ai/models). Domyślnie z OPENROUTER_MODEL w .env.",
                group="Model językowy"),
    SettingSpec("fallback_model", get_secret("OPENROUTER_FALLBACK_MODEL", DEFAULT_FALLBACK_MODEL), "Model zapasowy",
                "Używany, gdy model główny zwróci błąd (np. przeciążenie). Najlepiej od innego dostawcy. Puste = brak.", group="Model językowy"),
    SettingSpec("embedding_model", get_secret("OPENROUTER_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL), "Model embeddingów",
                "Do wyszukiwania semantycznego. Gdy niedostępny, wyszukiwanie przechodzi na tryb leksykalny.",
                group="Model językowy"),
    SettingSpec("llm_timeout_s", 15, "Limit czasu odpowiedzi modelu [s]",
                "Po tym czasie bez odpowiedzi pokazywany jest komunikat awaryjny (NFR: ≤ 15 s).", "int", min=3, max=60,
                group="Model językowy"),
    SettingSpec("thinking_headroom", 1024, "Zapas tokenów na „myślenie” modelu",
                "Doliczany do limitu tokenów odpowiedzi, bo część modeli zużywa limit na rozumowanie (gdy nie da się go wyłączyć).",
                "int", min=0, max=8192, group="Model językowy"),
    # --- tryb działania
    SettingSpec("response_mode", "hybrid", "Tryb odpowiedzi",
                "hybrid = szablony dla znanych intencji + RAG z modelem dla reszty (ADR-001); "
                "llm = zawsze RAG z modelem; templates = tylko szablony (bez kosztów API).",
                "select", ("hybrid", "llm", "templates"), group="Tryb działania"),
    SettingSpec("general_llm_fallback", True, "Wiedza ogólna modelu przy braku odpowiedzi w bazie",
                "Gdy w zatwierdzonej bazie nie ma odpowiedzi, a pytanie dotyczy rejestracji/formalności pojazdu, asystent pyta model "
                "i oznacza odpowiedź jako spoza bazy wiedzy (bez kwot i stawek). Pytania spoza tematu dostają komunikat „brak informacji”. "
                "Wyłącz, aby odpowiadać wyłącznie z bazy.", "bool", group="Tryb działania"),
    SettingSpec("prompt_mode", "A", "Wersja promptu systemowego",
                "A / B albo AB = losowo przydzielana wersja na rozmowę (test A/B, wyniki w zakładce Prompty).",
                "select", ("A", "B", "AB"), group="Tryb działania"),
    SettingSpec("retrieval_mode", "auto", "Wyszukiwanie w bazie wiedzy",
                "auto = hybrydowe (leksykalne + embeddingi) gdy jest klucz API, inaczej leksykalne.",
                "select", ("auto", "lexical", "embeddings", "hybrid"), group="Tryb działania"),
    SettingSpec("top_k", 4, "Liczba fragmentów przekazywanych modelowi", "", "int", min=1, max=10, group="Tryb działania"),
    SettingSpec("expired_policy", "warn", "Informacje po dacie ważności",
                "warn = używaj, ale ostrzegaj o konieczności weryfikacji; block = nie używaj przeterminowanych.",
                "select", ("warn", "block"), group="Tryb działania"),
    # --- sesja i limity
    SettingSpec("session_idle_min", 30, "Wygaśnięcie sesji po bezczynności [min]", "", "int", min=1, max=240,
                group="Sesja i limity"),
    SettingSpec("session_max_hours", 4, "Maksymalny czas trwania sesji [godz.]", "", "int", min=1, max=24,
                group="Sesja i limity"),
    SettingSpec("history_messages", 20, "Liczba ostatnich wiadomości przekazywanych modelowi", "", "int", min=2, max=80,
                group="Sesja i limity"),
    SettingSpec("rate_limit_per_hour", 30, "Limit wiadomości na sesję w ciągu godziny", "NFR: najwyżej 30.", "int",
                min=1, max=500, group="Sesja i limity"),
    SettingSpec("global_daily_llm_limit", 3000, "Dzienny limit zapytań do modelu (cała aplikacja)",
                "Zabezpiecza budżet API. 0 = bez limitu.", "int", min=0, max=1_000_000, group="Sesja i limity"),
    SettingSpec("max_input_chars", 1000, "Maksymalna długość wiadomości [znaki]", "", "int", min=50, max=4000,
                group="Sesja i limity"),
    SettingSpec("retention_days", 30, "Retencja zapisów rozmów [dni]", "Po tym czasie rozmowy są usuwane automatycznie.",
                "int", min=1, max=365, group="Sesja i limity"),
    # --- organizacja i kontakt
    SettingSpec("org_name", "Wydział Komunikacji / Punkt Informacyjny Rejestracji Pojazdów", "Nazwa organizacji",
                group="Organizacja i kontakt"),
    SettingSpec("contact_email", get_secret("CONTACT_EMAIL", "rejestracja.pomoc@urzad.example.pl"),
                "E-mail do pracownika", group="Organizacja i kontakt"),
    SettingSpec("contact_phone", get_secret("CONTACT_PHONE"), "Telefon infolinii",
                "Puste = wyświetlane jest tylko „infolinia wydziału komunikacji”.", group="Organizacja i kontakt"),
    SettingSpec("official_url", "https://www.gov.pl/web/gov/zarejestruj-pojazd", "Oficjalny adres informacyjny (gov.pl)",
                group="Organizacja i kontakt"),
    SettingSpec("session_expired_message",
                "Twoja rozmowa wygasła po 30 minutach bez aktywności. Zacznij nową rozmowę i napisz ponownie, "
                "czy auto kupiono w Polsce, czy sprowadzono z zagranicy. Nie podawaj numeru VIN ani numeru PESEL.",
                "Komunikat o wygaśnięciu sesji", "", "textarea", group="Organizacja i kontakt"),
]

DEFAULT_SETTINGS: dict[str, Any] = {s.key: s.default for s in SETTINGS}
SETTINGS_BY_KEY: dict[str, SettingSpec] = {s.key: s for s in SETTINGS}


_MODEL_KEYS = ('model', 'fallback_model', 'embedding_model')


@dataclass
class Runtime:
    """Migawka ustawień (domyślne + nadpisane w panelu) przekazywana do modułów."""

    values: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_SETTINGS))

    def __getitem__(self, key: str) -> Any:
        return self.get(key)

    def get(self, key: str, default: Any = None) -> Any:
        value = self.values.get(key, DEFAULT_SETTINGS.get(key, default))
        # ustawienie zapisane w panelu w czasach Gemini (np. „gemini-flash-latest”) nie jest nazwą OpenRouter (dostawca/model) → wartość domyślna
        if key in _MODEL_KEYS and isinstance(value, str) and value.strip() and "/" not in value:
            return DEFAULT_SETTINGS.get(key, default)
        return value

    @property
    def contact(self) -> str:
        parts = [self["contact_email"]] if self["contact_email"] else []
        if self["contact_phone"]:
            parts.append(f"tel. {self['contact_phone']}")
        else:
            parts.append("infolinia wydziału komunikacji")
        return " lub ".join(parts)
