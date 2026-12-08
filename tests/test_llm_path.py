"""Ścieżka RAG + model: prawdziwy klient OpenRouter rozmawia z lokalnym, fałszywym serwerem (tests/fake_openrouter.py)."""
import time

from chatbot.llm import LLMError, get_client
from conftest import ask


def test_streaming_answer_with_sources(llm_pipeline, fake_llm):
    rep, events, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta?")
    chunks = [e for e in events if e[0] == "chunk"]
    assert rep.route == "llm" and len(chunks) >= 3                       # odpowiedź przyszła strumieniem
    assert "30 dni" in rep.text and rep.text.rstrip().endswith(".") and "Źródło:" in rep.text
    assert rep.sources and rep.t_first_ms is not None and rep.t_first_ms < 3000   # NFR: pierwsze słowa ≤ 3 s
    stream_reqs = [r for r in fake_llm.requests if r["path"].endswith("/chat/completions")]
    body = stream_reqs[-1]["body"]
    system = body["messages"][0]["content"]
    assert body["messages"][0]["role"] == "system" and body["stream"] is True
    assert "Zatwierdzone informacje" in system and "[W4]" in system and "Dzisiejsza data" in system
    assert "<pytanie_uzytkownika>Ile mam czasu na rejestrację auta?</pytanie_uzytkownika>" in body["messages"][-1]["content"]
    assert body["temperature"] == 0.2           # parametry wersji A promptu
    assert body["max_tokens"] >= 450 and body["model"] == "nvidia/nemotron-3-ultra-550b-a55b"


def test_api_key_never_leaves_in_body_or_logs(llm_pipeline, fake_llm):
    ask(llm_pipeline, "Ile mam czasu na rejestrację auta?")
    r = fake_llm.requests[-1]
    assert "test-key" not in str(r["body"])
    assert r["headers"].get("authorization") == "Bearer test-key"      # klucz tylko w nagłówku


def test_history_and_slots_are_sent_to_model(llm_pipeline, fake_llm):
    rep1, _, s = ask(llm_pipeline, "Sprowadziłem auto z Niemiec, co z akcyzą?")
    rep2, _, s = ask(llm_pipeline, "A ile mam czasu?", s)
    body = [r for r in fake_llm.requests if r["path"].endswith("/chat/completions")][-1]["body"]
    roles = [c["role"] for c in body["messages"]]
    assert roles == ["system", "user", "assistant", "user"]
    assert "Znane z rozmowy: auto sprowadzone z UE" in body["messages"][0]["content"]


def test_output_guard_blocks_invented_amounts(llm_pipeline):
    rep, events, _ = ask(llm_pipeline, "Opłata za rejestrację __HALLUC__")
    assert rep.route == "fallback" and any("output_guard" in f for f in rep.flags)      # baza → tryb ogólny → nadal kwota → komunikat techniczny
    assert "250" not in rep.text and any(e[0] == "replace" for e in events)       # tekst z modelu został zastąpiony


def test_output_guard_blocks_prompt_leak(llm_pipeline):
    rep, _, _ = ask(llm_pipeline, "Co z akcyzą? __LEAK__")
    assert rep.route == "fallback" and "Rola i zadanie" not in rep.text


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
    storage.set_setting("fallback_model", "vendor/fallback-model")
    rep, _, _ = ask(llm_pipeline, "Termin rejestracji __503__")
    assert rep.route == "llm" and rep.model == "vendor/fallback-model"


def test_timeout_triggers_fallback_within_budget(llm_pipeline, storage):
    storage.set_setting("llm_timeout_s", 3)
    storage.set_setting("fallback_model", "vendor/fallback-model")        # łączny czas oczekiwania nadal ≤ limitu (NFR ≤ 15 s)
    t0 = time.time()
    rep, _, _ = ask(llm_pipeline, "Termin rejestracji __TIMEOUT__")
    assert rep.route == "fallback" and "llm:timeout" in rep.flags
    assert time.time() - t0 < 4.5


def test_reasoning_is_disabled_by_default(llm_pipeline, fake_llm):
    rep, _, _ = ask(llm_pipeline, "Opłata za tablice")
    assert rep.route == "llm" and fake_llm.requests[-1]["body"]["reasoning"] == {"enabled": False}


def _reasoning_sent(fake, model):
    return [r["body"].get("reasoning") for r in fake.requests if r["body"].get("model") == model]


def test_reasoning_variants_degrade_step_by_step_and_are_remembered(llm_pipeline, storage, fake_llm):
    # model nie pozwala wyłączyć rozumowania → niskie
    storage.set_setting("model", "vendor/reasoning-nodisable")
    rep, _, _ = ask(llm_pipeline, "Opłata za tablice")
    assert rep.route == "llm"
    assert _reasoning_sent(fake_llm, "vendor/reasoning-nodisable")[:2] == [{"enabled": False}, {"effort": "low"}]
    ask(llm_pipeline, "Opłata za tablice")                          # wariant zapamiętany – bez ponownej próby z wyłączeniem
    assert _reasoning_sent(fake_llm, "vendor/reasoning-nodisable")[-1] == {"effort": "low"} and len(_reasoning_sent(fake_llm, "vendor/reasoning-nodisable")) == 3
    # model nie przyjmuje parametru w ogóle → zapytanie bez niego
    storage.set_setting("model", "vendor/reasoning-reject")
    rep, _, _ = ask(llm_pipeline, "Opłata za tablice")
    assert rep.route == "llm"
    assert _reasoning_sent(fake_llm, "vendor/reasoning-reject") == [{"enabled": False}, {"effort": "low"}, None]


def test_daily_cap_degrades_to_no_model(llm_pipeline, storage):
    storage.set_setting("global_daily_llm_limit", 1)
    assert ask(llm_pipeline, "Ile mam czasu na rejestrację auta?")[0].route == "llm"
    rep, _, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta?")
    assert rep.route != "llm" and "daily_cap" in rep.flags


def test_hybrid_mode_uses_templates_for_known_intents_and_model_for_multi(llm_pipeline, storage, fake_llm):
    storage.set_setting("response_mode", "hybrid")
    fake_llm.requests.clear()
    rep, _, _ = ask(llm_pipeline, "Ile kosztuje rejestracja?")
    assert rep.route == "template" and not [r for r in fake_llm.requests if r["path"].endswith("/chat/completions")]
    rep, _, _ = ask(llm_pipeline, "Sprowadziłem samochód z Niemiec. Jakie dodatkowe dokumenty są potrzebne i co z akcyzą?")
    assert rep.route == "llm"


def test_simplify_request_goes_to_model_with_history(llm_pipeline, storage, fake_llm):
    storage.set_setting("response_mode", "hybrid")
    _, _, s = ask(llm_pipeline, "Jakie dokumenty do auta kupionego w Polsce?")
    rep, _, _ = ask(llm_pipeline, "Wyjaśnij prościej", s)
    assert rep.route == "llm" and rep.intent == "simplify"


def test_embeddings_hybrid_retrieval_and_circuit_breaker(llm_pipeline, storage, fake_llm):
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
    ok, ms, detail = get_client().ping("nvidia/nemotron-3-ultra-550b-a55b")
    assert ok and ms >= 0 and "model" in detail


def test_requests_go_to_openrouter_api_paths(llm_pipeline, fake_llm):
    ask(llm_pipeline, "Ile mam czasu na rejestrację auta?")
    assert fake_llm.requests and all(r["path"].startswith("/api/v1/") for r in fake_llm.requests)


def test_missing_model_uses_fallback_model(llm_pipeline, storage):
    storage.set_setting("model", "vendor/model-missing")
    storage.set_setting("fallback_model", "vendor/fallback-model")
    rep, _, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta?")
    assert rep.route == "llm" and rep.model == "vendor/fallback-model"


def test_unknown_model_without_alternative_gives_fallback_message(llm_pipeline, storage):
    storage.set_setting("model", "vendor/model-missing")
    storage.set_setting("fallback_model", "")
    rep, _, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta?")
    assert rep.route == "fallback" and "llm:bad_request" in rep.flags


def test_legacy_gemini_model_names_are_replaced_by_defaults(llm_pipeline, storage, fake_llm):
    """Ustawienia zapisane w panelu z czasów Gemini („gemini-flash-latest”) nie są nazwami OpenRouter (dostawca/model)."""
    storage.set_setting("model", "gemini-flash-latest")
    storage.set_setting("fallback_model", "gemini-2.5-flash-lite")
    storage.set_setting("embedding_model", "gemini-embedding-001")
    rt = llm_pipeline.runtime()
    assert rt["model"] == "nvidia/nemotron-3-ultra-550b-a55b" and rt["fallback_model"] == "nvidia/nemotron-3-ultra-550b-a55b:free"
    assert rt["embedding_model"] == "openai/text-embedding-3-small"
    rep, _, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta?")
    assert rep.route == "llm" and fake_llm.requests[-1]["body"]["model"] == "nvidia/nemotron-3-ultra-550b-a55b"


def test_overloaded_model_switches_to_default_fallback_automatically(llm_pipeline, fake_llm):
    """503 na modelu głównym → domyślny model zapasowy (nvidia/nemotron-3-ultra-550b-a55b:free)."""
    rep, _, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta? __503__")
    assert rep.route == "llm" and rep.model == "nvidia/nemotron-3-ultra-550b-a55b:free"
    ok, _, _ = get_client().ping("nvidia/nemotron-3-ultra-550b-a55b")
    assert ok


def test_overload_everywhere_still_gives_fallback_message(llm_pipeline):
    rep, _, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta? __503ALL__")
    assert rep.route == "fallback" and "llm:server" in rep.flags


def test_no_credits_is_reported_as_quota(llm_pipeline):
    rep, _, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta? __402__")
    assert rep.route == "fallback" and "llm:quota" in rep.flags
    ok, _, detail = get_client().ping("nvidia/nemotron-3-ultra-550b-a55b")
    assert ok


def test_error_event_inside_stream_is_classified(llm_pipeline):
    rep, _, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta? __MIDERR__")
    assert rep.route == "fallback" and "llm:server" in rep.flags


def test_keepalive_comments_are_ignored(llm_pipeline):
    """Serwer wysyła „: OPENROUTER PROCESSING” przed pierwszym fragmentem – nie może trafić do odpowiedzi ani psuć parsowania."""
    rep, _, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta?")
    assert "OPENROUTER" not in rep.text and "30 dni" in rep.text


def test_embeddings_use_openrouter_endpoint(llm_pipeline, fake_llm):
    vecs = get_client().embed(["tablice rejestracyjne", "akcyza"], "RETRIEVAL_DOCUMENT", "openai/text-embedding-3-small")
    assert len(vecs) == 2 and len(vecs[0]) == 64
    r = fake_llm.requests[-1]
    assert r["path"] == "/api/v1/embeddings" and r["body"]["input"] == ["tablice rejestracyjne", "akcyza"]


def test_think_blocks_in_content_are_removed_even_when_split_across_chunks(llm_pipeline):
    rep, events, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta? __THINK__")
    shown = "".join(e[1] for e in events if e[0] == "chunk")
    assert rep.route == "llm" and "think" not in rep.text.lower() and "Użytkownik pyta" not in rep.text and "30 dni" in rep.text
    assert "Użytkownik pyta" not in shown and "<think" not in shown


def test_stray_sentinel_at_the_end_does_not_discard_a_good_answer(llm_pipeline):
    rep, events, _ = ask(llm_pipeline, "Ile mam czasu na rejestrację auta? __STRAY__")
    assert rep.route == "llm" and "30 dni" in rep.text and "[[" not in rep.text
    assert not [e for e in events if e[0] == "chunk" and "[[" in str(e[1])] or any(e[0] == "replace" for e in events)
