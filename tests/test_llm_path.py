"""Ścieżka RAG + Gemini: prawdziwe SDK google-genai rozmawia z lokalnym, fałszywym serwerem (tests/fake_gemini.py)."""
import time

from chatbot.llm import LLMError, get_client
from conftest import ask


def test_streaming_answer_with_sources(llm_pipeline, fake_gemini):
    rep, events, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta?")
    chunks = [e for e in events if e[0] == "chunk"]
    assert rep.route == "llm" and len(chunks) >= 3                       # odpowiedź przyszła strumieniem
    assert "30 dni" in rep.text and rep.text.rstrip().endswith(".") and "Źródło:" in rep.text
    assert rep.sources and rep.t_first_ms is not None and rep.t_first_ms < 3000   # NFR: pierwsze słowa ≤ 3 s
    stream_reqs = [r for r in fake_gemini.requests if "streamGenerateContent" in r["path"]]
    body = stream_reqs[-1]["body"]
    system = body["systemInstruction"]["parts"][0]["text"]
    assert "Zatwierdzone informacje" in system and "[W4]" in system and "Dzisiejsza data" in system
    assert "<pytanie_uzytkownika>Ile mam czasu na rejestrację auta?</pytanie_uzytkownika>" in body["contents"][-1]["parts"][0]["text"]
    assert body["generationConfig"]["temperature"] == 0.2           # parametry wersji A promptu
    assert body["generationConfig"]["maxOutputTokens"] >= 450


def test_api_key_never_leaves_in_body_or_logs(llm_pipeline, fake_gemini):
    ask(llm_pipeline, "Ile mam czasu na rejestrację auta?")
    r = fake_gemini.requests[-1]
    assert "test-key" not in str(r["body"])
    assert r["headers"].get("x-goog-api-key") == "test-key"           # klucz tylko w nagłówku


def test_history_and_slots_are_sent_to_model(llm_pipeline, fake_gemini):
    rep1, _, s = ask(llm_pipeline, "Sprowadziłem auto z Niemiec, co z akcyzą?")
    rep2, _, s = ask(llm_pipeline, "A ile mam czasu?", s)
    body = [r for r in fake_gemini.requests if "streamGenerateContent" in r["path"]][-1]["body"]
    roles = [c["role"] for c in body["contents"]]
    assert roles == ["user", "model", "user"]
    assert "Znane z rozmowy: auto sprowadzone z UE" in body["systemInstruction"]["parts"][0]["text"]


def test_output_guard_blocks_invented_amounts(llm_pipeline):
    rep, events, _ = ask(llm_pipeline, "Opłata za rejestrację __HALLUC__")
    assert rep.route == "guard" and any("liczby spoza bazy wiedzy" in f for f in rep.flags)
    assert "250" not in rep.text and any(e[0] == "replace" for e in events)       # tekst z modelu został zastąpiony


def test_output_guard_blocks_prompt_leak(llm_pipeline):
    rep, _, _ = ask(llm_pipeline, "Co z akcyzą? __LEAK__")
    assert rep.route == "guard" and "Rola i zadanie" not in rep.text


def test_output_guard_strips_emoji_and_foreign_links(llm_pipeline):
    rep, _, _ = ask(llm_pipeline, "Termin rejestracji __EMOJI__")
    assert "😀" not in rep.text
    rep, _, _ = ask(llm_pipeline, "Termin rejestracji __LINK__")
    assert "oszustwo.example.com" not in rep.text and "https://www.gov.pl/web/gov/zarejestruj-pojazd" in rep.text


def test_fallback_message_on_api_errors(llm_pipeline):
    for marker, kind in (("__401__", "auth"), ("__503ALL__", "server")):
        rep, _, _ = ask(llm_pipeline, f"Termin rejestracji {marker}")
        assert rep.route == "fallback" and f"llm:{kind}" in rep.flags
        assert "gov.pl" in rep.text and "rejestracja.pomoc@urzad.example.pl" in rep.text     # NFR: gov.pl + kontakt


def test_fallback_model_used_when_primary_fails(llm_pipeline, storage):
    storage.set_setting("fallback_model", "fallback-model")
    rep, _, _ = ask(llm_pipeline, "Termin rejestracji __503__")
    assert rep.route == "llm" and rep.model == "fallback-model"


def test_timeout_triggers_fallback_within_budget(llm_pipeline, storage):
    storage.set_setting("llm_timeout_s", 3)
    storage.set_setting("fallback_model", "fallback-model")        # łączny czas oczekiwania nadal ≤ limitu (NFR ≤ 15 s)
    t0 = time.time()
    rep, _, _ = ask(llm_pipeline, "Termin rejestracji __TIMEOUT__")
    assert rep.route == "fallback" and "llm:timeout" in rep.flags
    assert time.time() - t0 < 4.5


def test_thinking_config_rejected_by_model_is_retried_without_it(llm_pipeline, storage, fake_gemini):
    storage.set_setting("model", "gemini-think-reject")
    rep, _, _ = ask(llm_pipeline, "Opłata za tablice")
    assert rep.route == "llm"
    sent = [("thinkingConfig" in (r["body"].get("generationConfig") or {})) for r in fake_gemini.requests if "think-reject" in r["path"]]
    assert sent[:2] == [True, False]
    ask(llm_pipeline, "Opłata za tablice")                          # wariant zapamiętany – bez ponownej próby z thinking
    sent = [("thinkingConfig" in (r["body"].get("generationConfig") or {})) for r in fake_gemini.requests if "think-reject" in r["path"]]
    assert sent[-1] is False and len(sent) == 3


def test_daily_cap_degrades_to_no_model(llm_pipeline, storage):
    storage.set_setting("global_daily_llm_limit", 1)
    assert ask(llm_pipeline, "Ile mam czasu na rejestrację auta?")[0].route == "llm"
    rep, _, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta?")
    assert rep.route != "llm" and "daily_cap" in rep.flags


def test_hybrid_mode_uses_templates_for_known_intents_and_model_for_multi(llm_pipeline, storage, fake_gemini):
    storage.set_setting("response_mode", "hybrid")
    fake_gemini.requests.clear()
    rep, _, _ = ask(llm_pipeline, "Ile kosztuje rejestracja?")
    assert rep.route == "template" and not [r for r in fake_gemini.requests if "generateContent" in r["path"].lower()]
    rep, _, _ = ask(llm_pipeline, "Sprowadziłem samochód z Niemiec. Jakie dodatkowe dokumenty są potrzebne i co z akcyzą?")
    assert rep.route == "llm"


def test_simplify_request_goes_to_model_with_history(llm_pipeline, storage, fake_gemini):
    storage.set_setting("response_mode", "hybrid")
    _, _, s = ask(llm_pipeline, "Jakie dokumenty do auta kupionego w Polsce?")
    rep, _, _ = ask(llm_pipeline, "Wyjaśnij prościej", s)
    assert rep.route == "llm" and rep.intent == "simplify"


def test_embeddings_hybrid_retrieval_and_circuit_breaker(llm_pipeline, storage, fake_gemini):
    storage.set_setting("retrieval_mode", "hybrid")
    rt = llm_pipeline.runtime()
    llm_pipeline._wire_embedder(rt)
    hits = llm_pipeline.kb.search("czy mogę zachować stare tablice", k=3, mode="hybrid", embedding_model=rt["embedding_model"])
    assert hits[0].fact.id == "W3" and hits[0].semantic is not None
    assert len(storage.get_embeddings(rt["embedding_model"])) == 7
    # awaria embeddingów → wyszukiwanie leksykalne, bez wyjątku
    llm_pipeline.kb._emb_fail_until = 0
    llm_pipeline.kb.embedder = lambda texts, task: (_ for _ in ()).throw(LLMError("server", "x"))
    storage.clear_embeddings()
    hits = llm_pipeline.kb.search("czy mogę zachować stare tablice", k=3, mode="hybrid", embedding_model=rt["embedding_model"])
    assert hits and hits[0].semantic is None and llm_pipeline.kb.last_embedding_error


def test_ping(llm_pipeline):
    ok, ms, detail = get_client().ping("gemini-flash-latest")
    assert ok and ms >= 0 and "model" in detail


def test_api_version_is_pinned_to_v1beta(llm_pipeline, fake_gemini):
    """SDK google-genai 3.x domyślnie używa API v1, gdzie alias „gemini-flash-latest” nie istnieje (404 NOT_FOUND)."""
    ask(llm_pipeline, "Ile mam czasu na rejestrację auta?")
    assert all(r["path"].startswith("/v1beta/") for r in fake_gemini.requests)


def test_missing_model_falls_back_to_newest_available_flash(llm_pipeline, storage, fake_gemini):
    storage.set_setting("model", "gemini-flash-latest-missing")
    rep, _, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta?")
    assert rep.route == "llm" and rep.model == "gemini-2.5-flash"          # bez lite/preview/pro; wersja 2.5 > 2.0
    ok, _, detail = get_client().ping("gemini-flash-latest-missing")
    assert ok and "gemini-2.5-flash" in detail


def test_unknown_model_without_any_alternative_gives_fallback_message(llm_pipeline, storage, fake_gemini, monkeypatch):
    storage.set_setting("model", "gemini-flash-latest-missing")
    monkeypatch.setattr(type(get_client()), "discover_model", lambda self, timeout_s=8: "")
    rep, _, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta?")
    assert rep.route == "fallback" and "llm:bad_request" in rep.flags


def test_overloaded_model_switches_to_lite_model_automatically(llm_pipeline, storage, fake_gemini):
    """503 „high demand” na modelu głównym, brak skonfigurowanego zapasowego → aplikacja bierze dostępny wariant lite."""
    assert not storage.get_settings().get("fallback_model")
    rep, _, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta? __503__")
    assert rep.route == "llm" and rep.model == "gemini-2.5-flash-lite"
    ok, _, detail = get_client().ping("gemini-flash-latest")
    assert ok


def test_overload_everywhere_still_gives_fallback_message(llm_pipeline):
    rep, _, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta? __503ALL__")
    assert rep.route == "fallback" and "llm:server" in rep.flags


def test_configured_fallback_model_is_preferred_over_discovery(llm_pipeline, storage, fake_gemini):
    storage.set_setting("fallback_model", "fallback-model")
    rep, _, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta? __503__")
    assert rep.model == "fallback-model" and not [r for r in fake_gemini.requests if r["path"].endswith("/models") or "/models?" in r["path"]]
