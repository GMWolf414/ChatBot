"""Klient OpenRouter (API zgodne z OpenAI): strumieniowanie odpowiedzi, limit czasu, model zapasowy, embeddingi.

Klucz API pochodzi wyłącznie z .env / zmiennych środowiskowych albo ze st.secrets (patrz config.openrouter_api_key).
Modele wskazuje się nazwą w formacie `dostawca/model`, np. `nvidia/nemotron-3-ultra-550b-a55b`, `openai/gpt-4o-mini`, `anthropic/claude-haiku-4.5`.

Wymagania pozafunkcjonalne realizowane tutaj:
  * pierwsze słowa odpowiedzi widoczne szybko → odpowiedź jest strumieniowana (SSE, `stream: true`),
  * limit oczekiwania na model (domyślnie 15 s) → LLMError("timeout") → komunikat awaryjny w pipeline,
  * odporność na przeciążenie: ponowienie, a potem model zapasowy (ustawienie „Model zapasowy”),
  * rozumowanie modelu (Nemotron i inne modele „myślące”) jest wyłączane, a gdy model tego nie dopuszcza – ograniczane do niskiego;
    gdy i to zostanie odrzucone – zapytanie idzie bez parametru `reasoning`. Udany wariant jest zapamiętywany per model.
"""
from __future__ import annotations

import json
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Iterator

import requests

from .config import openrouter_api_key, openrouter_base_url

APP_TITLE = "Asystent rejestracji samochodu"
# Warianty parametru `reasoning` (OpenRouter) w kolejności prób; model „myślący” bez nich zużywa limit tokenów i czas na rozumowanie.
REASONING_VARIANTS: list[tuple[str, dict]] = [
    ("wyłączone", {"reasoning": {"enabled": False}}),
    ("niskie", {"reasoning": {"effort": "low"}}),
    ("domyślne", {}),
]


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
    reasoning: str = ""
    errors: list[str] = field(default_factory=list)


def _error_message(payload) -> str:
    """Wyciąga czytelny opis z odpowiedzi błędu OpenRouter: {"error": {"code": 402, "message": "…", "metadata": {…}}}."""
    err = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(err, dict):
        msg = str(err.get("message") or "")
        meta = err.get("metadata")
        if isinstance(meta, dict):
            raw = meta.get("raw")
            if raw:
                msg += f" ({str(raw)[:160]})"
            if meta.get("reasons"):
                msg += f" [moderacja: {', '.join(map(str, meta['reasons']))}]"
            if meta.get("provider_name"):
                msg += f" [dostawca: {meta['provider_name']}]"
        return msg
    if isinstance(err, str):
        return err
    return ""


def _classify(code: int | None, message: str) -> LLMError:
    low = message.lower()
    msg = (message or f"HTTP {code}")[:300]
    if code == 408 or "timed out" in low or "timeout" in low:
        return LLMError("timeout", msg)
    if code in (401, 403) and ("moderation" in low or "flagged" in low):
        return LLMError("blocked", msg)
    if code in (401, 403):
        return LLMError("auth", msg)
    if code in (402, 429):                    # 402 = brak środków na koncie OpenRouter, 429 = limit zapytań
        return LLMError("quota", msg)
    if code is not None and code >= 500 or "overloaded" in low or "unavailable" in low or "no available provider" in low:
        return LLMError("server", msg)
    if code in (400, 404, 422):
        return LLMError("bad_request", msg)
    return LLMError("unknown", msg)


def _http_error(resp) -> LLMError:
    try:
        payload = resp.json()
    except Exception:  # noqa: BLE001
        payload = None
    msg = _error_message(payload) or (resp.text or "")[:200]
    return _classify(resp.status_code, msg)


class _ThinkFilter:
    """Wycina z treści odpowiedzi bloki rozumowania `<think>…</think>` (część modeli, np. Nemotron u niektórych dostawców, wpisuje je do `content`).
    Działa na strumieniu: niepełny znacznik na końcu fragmentu jest wstrzymywany do następnego."""

    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self):
        self.inside = False
        self.buf = ""

    def feed(self, chunk: str) -> str:
        self.buf += chunk
        out = ""
        while self.buf:
            tag = self.CLOSE if self.inside else self.OPEN
            i = self.buf.find(tag)
            if i >= 0:
                if not self.inside:
                    out += self.buf[:i]
                self.buf = self.buf[i + len(tag):]
                self.inside = not self.inside
                continue
            keep = next((k for k in range(min(len(tag) - 1, len(self.buf)), 0, -1) if tag.startswith(self.buf[-k:])), 0)   # możliwy początek znacznika
            if not self.inside:
                out += self.buf[:len(self.buf) - keep]
            self.buf = self.buf[len(self.buf) - keep:]
            break
        return out

    def flush(self) -> str:
        out = "" if self.inside else self.buf
        self.buf = ""
        return out


class OpenRouterClient:
    def __init__(self, api_key: str, base_url: str = ""):
        self.api_key = api_key
        self.base_url = (base_url or "https://openrouter.ai/api/v1").rstrip("/")
        self._reasoning_ok: dict[str, int] = {}   # model -> indeks działającego wariantu rozumowania (REASONING_VARIANTS)
        self.session = requests.Session()

    @property
    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json", "X-Title": APP_TITLE}

    @staticmethod
    def _messages(system: str, contents: list[dict]) -> list[dict]:
        msgs = [{"role": "system", "content": system}] if system else []
        for c in contents:
            msgs.append({"role": "assistant" if c["role"] in ("model", "assistant") else "user", "content": c["text"]})
        return msgs

    # ------------------------------------------------------------------ strumieniowanie
    def stream(self, model: str, system: str, contents: list[dict], temperature: float, max_tokens: int,
               timeout_s: float = 15, fallback_model: str = "", info: StreamInfo | None = None) -> Iterator[str]:
        info = info if info is not None else StreamInfo()
        models = [model] + ([fallback_model] if fallback_model and fallback_model != model else [])
        started = False
        last: LLMError | None = None
        deadline = time.time() + max(timeout_s * 3, 45)       # twardy limit całego strumienia
        first_deadline = time.time() + timeout_s              # NFR: odpowiedź modelu (lub komunikat awaryjny) w ≤ timeout_s
        for m in models:
            for attempt in range(2):
                try:
                    for chunk in self._stream_reasoning(m, system, contents, temperature, max_tokens, timeout_s, info, deadline, first_deadline):
                        started = True
                        yield chunk
                    return
                except LLMError as e:
                    info.errors.append(f"{m}: {e.kind}")
                    last = e
                    if started or e.kind in ("auth", "no_key", "blocked"):
                        raise
                    if e.kind in ("quota", "server") and attempt == 0 and time.time() + 1 < first_deadline:
                        time.sleep(0.8)
                        continue
                    break  # następny model (zapasowy)
        raise last or LLMError("unknown", "brak odpowiedzi")

    def _stream_reasoning(self, model, system, contents, temperature, max_tokens, timeout_s, info, deadline, first_deadline):
        """Kolejno: rozumowanie wyłączone → niskie → parametr pominięty. Przejście dalej tylko, gdy model odrzucił parametr (400 z „reason…”)."""
        start = self._reasoning_ok.get(model, 0)
        for i in range(start, len(REASONING_VARIANTS)):
            label, extra = REASONING_VARIANTS[i]
            yielded = False
            try:
                for chunk in self._stream_once(model, system, contents, temperature, max_tokens, timeout_s, info, extra, deadline, first_deadline):
                    yielded = True
                    yield chunk
                self._reasoning_ok[model] = i
                info.reasoning = label
                return
            except LLMError as e:
                if not yielded and extra and e.kind == "bad_request" and "reason" in e.message.lower() and i + 1 < len(REASONING_VARIANTS):
                    continue
                raise

    def _stream_once(self, model, system, contents, temperature, max_tokens, timeout_s, info, extra, deadline, first_deadline):
        q: queue.Queue = queue.Queue()
        stop = threading.Event()
        body: dict = {"model": model, "messages": self._messages(system, contents), "stream": True,
                      "temperature": temperature, "max_tokens": max_tokens}
        body.update(extra)
        holder: dict = {}

        def worker():
            try:
                resp = self.session.post(f"{self.base_url}/chat/completions", headers=self._headers, json=body, stream=True,
                                         timeout=(min(timeout_s, 10), max(timeout_s, 30)))
                holder["resp"] = resp
                if resp.status_code != 200:
                    q.put(("error", _http_error(resp)))
                    return
                resp.encoding = "utf-8"
                for raw in resp.iter_lines(decode_unicode=True):
                    if stop.is_set():
                        break
                    if not raw or raw.startswith(":"):          # puste linie i komentarze (": OPENROUTER PROCESSING") – podtrzymanie połączenia
                        continue
                    if not raw.startswith("data:"):
                        continue
                    data = raw[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except ValueError:
                        continue
                    q.put(("chunk", obj))
                q.put(("done", None))
            except requests.Timeout as e:
                q.put(("error", LLMError("timeout", str(e)[:200])))
            except requests.RequestException as e:
                q.put(("error", LLMError("server", f"{type(e).__name__}: {str(e)[:160]}")))
            except Exception as e:  # noqa: BLE001
                q.put(("error", LLMError("unknown", f"{type(e).__name__}: {str(e)[:160]}")))

        threading.Thread(target=worker, daemon=True).start()
        got_text = False
        think = _ThinkFilter()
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
                    raise payload
                if kind == "done":
                    break
                obj = payload
                if obj.get("error"):                              # błąd w trakcie strumienia (HTTP 200 + zdarzenie error)
                    err = obj["error"]
                    code = err.get("code") if isinstance(err, dict) else None
                    raise _classify(code if isinstance(code, int) else None, _error_message(obj))
                info.model = obj.get("model") or model
                usage = obj.get("usage")
                if isinstance(usage, dict):
                    info.prompt_tokens = usage.get("prompt_tokens", info.prompt_tokens)
                    info.output_tokens = usage.get("completion_tokens", info.output_tokens)
                for ch in obj.get("choices") or []:
                    if ch.get("finish_reason"):
                        info.finish_reason = str(ch["finish_reason"])
                    delta = ch.get("delta") or {}
                    text = think.feed(delta.get("content") or "")
                    if text:
                        got_text = True
                        yield text
            tail = think.flush()
            if tail:
                got_text = True
                yield tail
            if not got_text:
                fr = info.finish_reason
                if fr == "content_filter":
                    raise LLMError("blocked", fr)
                raise LLMError("empty", f"model nie zwrócił tekstu (finish_reason={fr or '?'})")
        finally:
            stop.set()
            resp = holder.get("resp")
            if resp is not None:
                try:
                    resp.close()
                except Exception:  # noqa: BLE001
                    pass

    # ------------------------------------------------------------------ embeddingi
    def embed(self, texts: list[str], task_type: str, model: str, timeout_s: float = 8, dims: int = 0) -> list[list[float]]:
        """`task_type` zachowano dla zgodności wywołań – OpenRouter go nie używa."""
        try:
            resp = self.session.post(f"{self.base_url}/embeddings", headers=self._headers, timeout=timeout_s,
                                     json={"model": model, "input": texts, "encoding_format": "float"})
        except requests.Timeout:
            raise LLMError("timeout", "embeddingi: przekroczono limit czasu") from None
        except requests.RequestException as e:
            raise LLMError("server", f"{type(e).__name__}: {str(e)[:160]}") from None
        if resp.status_code != 200:
            raise _http_error(resp)
        try:
            payload = resp.json()
        except ValueError:
            raise LLMError("unknown", "embeddingi: odpowiedź nie jest JSON-em") from None
        if payload.get("error"):
            raise _classify(None, _error_message(payload))
        rows = sorted(payload.get("data") or [], key=lambda r: r.get("index", 0))
        vecs = [list(map(float, r["embedding"])) for r in rows if r.get("embedding")]
        if len(vecs) != len(texts):
            raise LLMError("empty", f"embeddingi: oczekiwano {len(texts)} wektorów, otrzymano {len(vecs)}")
        return vecs

    # ------------------------------------------------------------------ test połączenia
    def ping(self, model: str, timeout_s: float = 15) -> tuple[bool, int, str]:
        t0 = time.time()
        info = StreamInfo()
        try:
            text = "".join(self.stream(model, "Odpowiadaj jednym słowem.", [{"role": "user", "text": "Napisz: OK"}],
                                       0.0, 16, timeout_s=timeout_s, info=info))
            return True, int((time.time() - t0) * 1000), f"odpowiedź: „{text.strip()[:40]}”, model: {info.model}, rozumowanie: {info.reasoning}"
        except LLMError as e:
            return False, int((time.time() - t0) * 1000), f"{e.kind}: {e.message}"


_clients: dict[tuple, OpenRouterClient] = {}
_lock = threading.Lock()


def get_client() -> OpenRouterClient | None:
    """Zwraca klienta OpenRouter albo None, gdy nie ustawiono klucza API (ani w .env, ani w sekretach Streamlit)."""
    key = openrouter_api_key()
    if not key:
        return None
    base = openrouter_base_url()
    with _lock:
        c = _clients.get((key, base))
        if c is None:
            c = OpenRouterClient(key, base)
            _clients[(key, base)] = c
        return c
