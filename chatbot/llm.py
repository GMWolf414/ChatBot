"""Klient Gemini (SDK `google-genai`): strumieniowanie odpowiedzi, limit czasu, model zapasowy, embeddingi.

Klucz API pochodzi wyłącznie z .env / zmiennych środowiskowych albo ze st.secrets (patrz config.gemini_api_key).

Wymagania pozafunkcjonalne realizowane tutaj:
  * pierwsze słowa odpowiedzi widoczne szybko → odpowiedź jest strumieniowana (generate_content_stream),
  * limit oczekiwania na model (domyślnie 15 s) → LLMError("timeout") → komunikat awaryjny w pipeline,
  * odporność na różnice między modelami: konfiguracja „myślenia” (thinking_budget / thinking_level) jest próbowana
    i – gdy API ją odrzuci – automatycznie pomijana, a udany wariant zapamiętywany per model.
"""
from __future__ import annotations

import queue
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Iterator

from .config import gemini_api_key, gemini_api_version, gemini_base_url


class LLMError(Exception):
    """kind: no_key | timeout | quota | auth | blocked | server | bad_request | empty | unknown"""

    def __init__(self, kind: str, message: str = ""):
        super().__init__(f"{kind}: {message}")
        self.kind = kind
        self.message = message


@dataclass
class StreamInfo:
    model: str = ""
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    finish_reason: str = ""
    thinking_variant: str = ""
    errors: list[str] = field(default_factory=list)


def _classify(exc: Exception) -> LLMError:
    if isinstance(exc, LLMError):
        return exc
    name = type(exc).__name__
    msg = str(exc)
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    low = msg.lower()
    if "timeout" in name.lower() or "timed out" in low or "timeout" in low:
        return LLMError("timeout", msg[:200])
    if code in (401, 403) or "api key" in low and ("invalid" in low or "not valid" in low) or "permission_denied" in low:
        return LLMError("auth", msg[:200])
    if code == 429 or "resource_exhausted" in low or "quota" in low:
        return LLMError("quota", msg[:200])
    if code in (500, 502, 503, 504) or "unavailable" in low or "overloaded" in low:
        return LLMError("server", msg[:200])
    if code in (400, 404) or "invalid_argument" in low or "not_found" in low:
        return LLMError("bad_request", msg[:300])
    return LLMError("unknown", f"{name}: {msg[:200]}")


class GeminiClient:
    def __init__(self, api_key: str, base_url: str = "", api_version: str = ""):
        from google import genai
        from google.genai import types

        self._types = types
        kw: dict = {"timeout": 60_000}
        if base_url:
            kw["base_url"] = base_url
        if api_version:
            kw["api_version"] = api_version
        self.client = genai.Client(api_key=api_key, http_options=types.HttpOptions(**kw))
        self._variant_ok: dict[str, int] = {}  # model -> indeks działającego wariantu „myślenia”
        self._discovered: tuple[float, tuple[list[str], list[str]]] | None = None  # (kiedy, (flash, lite)) – katalog dostępnych modeli

    # ------------------------------------------------------------------ wykrywanie dostępnego modelu
    _SKIP = ("lite", "image", "tts", "live", "audio", "embedding", "preview", "exp", "thinking", "8b", "vision", "robotics", "computer", "learnlm")

    def _catalog(self, timeout_s: float = 8) -> tuple[list[str], list[str]]:
        """(flash, lite): dostępne modele Gemini Flash obsługujące generateContent, od najnowszych. Wynik jest pamiętany godzinę."""
        if self._discovered and time.time() - self._discovered[0] < 3600:
            return self._discovered[1]
        result: dict = {}

        def run():
            try:
                names = []
                for m in self.client.models.list():
                    actions = getattr(m, "supported_actions", None) or []
                    name = (getattr(m, "name", "") or "").removeprefix("models/")
                    if "generateContent" in actions and name.startswith("gemini-") and "flash" in name \
                            and not any(x in name for x in self._SKIP if x != "lite"):
                        names.append(name)
                result["names"] = names
            except Exception as e:  # noqa: BLE001
                result["err"] = e

        th = threading.Thread(target=run, daemon=True)
        th.start()
        th.join(timeout_s)
        names = result.get("names")
        if names is None:                       # błąd lub przekroczony czas: nie zapamiętujemy, spróbujemy przy następnym razie
            return [], []

        def version(n: str) -> tuple:
            m = re.match(r"gemini-(\d+(?:\.\d+)?)", n)
            return (float(m.group(1)) if m else 0.0, -len(n))

        flash = sorted([n for n in names if "lite" not in n], key=version, reverse=True)
        lite = sorted([n for n in names if "lite" in n], key=version, reverse=True)
        self._discovered = (time.time(), (flash, lite))
        return flash, lite

    def discover_model(self, timeout_s: float = 8) -> str:
        """Najnowszy dostępny model Flash (gdy skonfigurowana nazwa nie istnieje)."""
        flash, lite = self._catalog(timeout_s)
        return (flash or lite or [""])[0]

    def discover_fallback(self, exclude: str, timeout_s: float = 8) -> str:
        """Model zapasowy na czas przeciążenia: najpierw lżejsze warianty „lite” (osobna pula), potem starsze Flashe; nigdy `exclude`."""
        flash, lite = self._catalog(timeout_s)
        for name in lite + flash:
            if name != exclude and name != exclude.removeprefix("models/"):
                return name
        return ""

    # ------------------------------------------------------------------ konfiguracja
    def _thinking_variants(self, model: str) -> list:
        t = self._types
        m = model.lower()
        variants: list = []
        if "2.5" in m and "pro" not in m:
            variants.append(("budget=0", t.ThinkingConfig(thinking_budget=0)))
        elif "2.5" not in m and "2.0" not in m and "1.5" not in m:
            variants.append(("level=low", t.ThinkingConfig(thinking_level="LOW")))
        variants.append(("default", None))
        return variants

    def _config(self, system: str, temperature: float, max_tokens: int, thinking) -> object:
        t = self._types
        kw = dict(system_instruction=system, temperature=temperature, max_output_tokens=max_tokens)
        if thinking is not None:
            kw["thinking_config"] = thinking
        return t.GenerateContentConfig(**kw)

    def _contents(self, contents: list[dict]) -> list:
        t = self._types
        return [t.Content(role=c["role"], parts=[t.Part(text=c["text"])]) for c in contents]

    # ------------------------------------------------------------------ strumieniowanie
    def stream(self, model: str, system: str, contents: list[dict], temperature: float, max_tokens: int,
               timeout_s: float = 15, fallback_model: str = "", info: StreamInfo | None = None) -> Iterator[str]:
        info = info if info is not None else StreamInfo()
        models = [model] + ([fallback_model] if fallback_model and fallback_model != model else [])
        started = False
        last: LLMError | None = None
        deadline = time.time() + max(timeout_s * 3, 45)       # twardy limit całego strumienia
        first_deadline = time.time() + timeout_s              # NFR: odpowiedź modelu (lub komunikat awaryjny) w ≤ timeout_s
        discovery_tried = False
        fallback_tried = False
        for m in models:
            for attempt in range(2):
                try:
                    for chunk in self._stream_variants(m, system, contents, temperature, max_tokens, timeout_s, info, deadline, first_deadline):
                        started = True
                        yield chunk
                    return
                except LLMError as e:
                    info.errors.append(f"{m}: {e.kind}")
                    last = e
                    if started or e.kind in ("auth", "no_key", "blocked"):
                        raise
                    if e.kind == "bad_request" and not discovery_tried and "not found" in e.message.lower() and "model" in e.message.lower():
                        discovery_tried = True       # skonfigurowana nazwa modelu nie istnieje → spróbuj najnowszego dostępnego Flasha
                        alt = self.discover_model()
                        if alt and alt not in models:
                            info.errors.append(f"model {m} niedostępny, używam {alt}")
                            models.insert(models.index(m) + 1, alt)
                    if e.kind in ("quota", "server") and attempt == 0 and time.time() + 1 < first_deadline:
                        time.sleep(0.8)
                        continue
                    if e.kind in ("quota", "server") and not fallback_tried and len(models) == 1 and time.time() + 2 < first_deadline:
                        fallback_tried = True        # model przeciążony, a zapasowego nie skonfigurowano → weź inny dostępny model
                        alt = self.discover_fallback(m, timeout_s=max(1.0, min(6.0, first_deadline - time.time() - 1)))
                        if alt:
                            info.errors.append(f"model {m} przeciążony, próbuję {alt}")
                            models.append(alt)
                    break  # następny model (zapasowy)
        raise last or LLMError("unknown", "brak odpowiedzi")

    def _stream_variants(self, model, system, contents, temperature, max_tokens, timeout_s, info, deadline, first_deadline):
        variants = self._thinking_variants(model)
        start = self._variant_ok.get(model, 0)
        for idx in range(start, len(variants)):
            label, thinking = variants[idx]
            yielded = False
            try:
                for chunk in self._stream_once(model, system, contents, temperature, max_tokens, timeout_s, info, thinking, deadline, first_deadline):
                    yielded = True
                    yield chunk
                self._variant_ok[model] = idx
                info.thinking_variant = label
                return
            except LLMError as e:
                # odrzucona konfiguracja „myślenia” → następny wariant (bez niej)
                if not yielded and e.kind == "bad_request" and thinking is not None and idx + 1 < len(variants) \
                        and ("thinking" in e.message.lower() or "thinking" in str(e).lower() or "budget" in e.message.lower()):
                    continue
                raise

    def _stream_once(self, model, system, contents, temperature, max_tokens, timeout_s, info, thinking, deadline, first_deadline):
        q: queue.Queue = queue.Queue()
        stop = threading.Event()
        cfg = self._config(system, temperature, max_tokens, thinking)
        built = self._contents(contents)

        def worker():
            try:
                stream = self.client.models.generate_content_stream(model=model, contents=built, config=cfg)
                for chunk in stream:
                    if stop.is_set():
                        break
                    q.put(("chunk", chunk))
                q.put(("done", None))
            except Exception as e:  # noqa: BLE001
                q.put(("error", e))

        threading.Thread(target=worker, daemon=True).start()
        got_text = False
        try:
            while True:
                limit = (first_deadline if not got_text else deadline) - time.time()
                if limit <= 0:
                    raise LLMError("timeout", f"brak odpowiedzi modelu w limicie {timeout_s:.0f} s")
                wait = min(timeout_s, limit)
                try:
                    kind, payload = q.get(timeout=wait)
                except queue.Empty:
                    raise LLMError("timeout", f"brak odpowiedzi modelu przez {wait:.0f} s") from None
                if kind == "error":
                    raise _classify(payload)
                if kind == "done":
                    break
                chunk = payload
                info.model = model
                um = getattr(chunk, "usage_metadata", None)
                if um is not None:
                    info.prompt_tokens = getattr(um, "prompt_token_count", info.prompt_tokens)
                    info.output_tokens = getattr(um, "candidates_token_count", info.output_tokens)
                cands = getattr(chunk, "candidates", None) or []
                if cands and getattr(cands[0], "finish_reason", None) is not None:
                    info.finish_reason = str(getattr(cands[0].finish_reason, "name", cands[0].finish_reason))
                try:
                    text = chunk.text
                except Exception:  # noqa: BLE001 – np. odpowiedź zablokowana lub bez części tekstowych
                    text = None
                if text:
                    got_text = True
                    yield text
            if not got_text:
                fr = info.finish_reason
                if fr in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"):
                    raise LLMError("blocked", fr)
                raise LLMError("empty", f"model nie zwrócił tekstu (finish_reason={fr or '?'})")
        finally:
            stop.set()

    # ------------------------------------------------------------------ embeddingi
    def embed(self, texts: list[str], task_type: str, model: str, timeout_s: float = 8, dims: int = 768) -> list[list[float]]:
        t = self._types
        result: dict = {}

        def run():
            try:
                try:
                    res = self.client.models.embed_content(
                        model=model, contents=texts, config=t.EmbedContentConfig(task_type=task_type, output_dimensionality=dims))
                except Exception as e1:  # noqa: BLE001 – część modeli nie przyjmuje tych parametrów
                    if _classify(e1).kind != "bad_request":
                        raise
                    res = self.client.models.embed_content(model=model, contents=texts)
                result["vecs"] = [list(e.values) for e in res.embeddings]
            except Exception as e:  # noqa: BLE001
                result["err"] = e

        th = threading.Thread(target=run, daemon=True)
        th.start()
        th.join(timeout_s)
        if th.is_alive():
            raise LLMError("timeout", "embeddingi: przekroczono limit czasu")
        if "err" in result:
            raise _classify(result["err"])
        return result["vecs"]

    # ------------------------------------------------------------------ test połączenia
    def ping(self, model: str, timeout_s: float = 15) -> tuple[bool, int, str]:
        t0 = time.time()
        info = StreamInfo()
        try:
            text = "".join(self.stream(model, "Odpowiadaj jednym słowem.", [{"role": "user", "text": "Napisz: OK"}],
                                       0.0, 16, timeout_s=timeout_s, info=info))
            return True, int((time.time() - t0) * 1000), f"odpowiedź: „{text.strip()[:40]}”, model: {info.model}, wariant: {info.thinking_variant}"
        except LLMError as e:
            return False, int((time.time() - t0) * 1000), f"{e.kind}: {e.message}"


_clients: dict[tuple, GeminiClient] = {}
_lock = threading.Lock()


def get_client() -> GeminiClient | None:
    """Zwraca klienta Gemini albo None, gdy nie ustawiono klucza API (ani w .env, ani w sekretach Streamlit)."""
    key = gemini_api_key()
    if not key:
        return None
    base = gemini_base_url()
    with _lock:
        c = _clients.get((key, base, gemini_api_version()))
        if c is None:
            c = GeminiClient(key, base, gemini_api_version())
            _clients[(key, base, gemini_api_version())] = c
        return c
