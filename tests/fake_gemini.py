"""Lokalny, fałszywy serwer API Gemini do testów (bez klucza i bez internetu).

Mówi protokołem REST Gemini (streamGenerateContent z alt=sse, generateContent, embedContent, batchEmbedContents),
więc prawdziwe SDK `google-genai` przechodzi całą ścieżkę: serializacja → HTTP → strumień SSE → parsowanie.

Zachowanie sterowane treścią ostatniej wiadomości użytkownika (znaczniki):
  __TIMEOUT__   – odpowiedź po 20 s (test limitu czasu)      __503__     – błąd 503 (test modelu zapasowego; „lite” i „fallback” działają)  __503ALL__ – 503 na każdym modelu
  __HALLUC__    – odpowiedź z kwotą spoza bazy wiedzy         __LEAK__    – odpowiedź ujawniająca prompt
  __EMOJI__     – odpowiedź z emotikonem                      __LINK__    – odpowiedź ze zmyślonym linkiem
  __401__       – błąd klucza API
  __NOKB__      – model w trybie RAG zgłasza brak odpowiedzi w bazie ([[BRAK_W_BAZIE]])
  __PLAINNO__   – model w trybie RAG pisze zwykłym zdaniem „Nie mam tej informacji…” (bez znacznika)
  __OFFTOPIC__  – model w trybie wiedzy ogólnej odrzuca pytanie ([[POZA_ZAKRESEM]])
Model o nazwie zawierającej „missing” zwraca 404 NOT_FOUND (jak nieistniejący alias); GET /models zwraca listę dostępnych modeli.
Model o nazwie zawierającej „think-reject” odrzuca konfigurację thinking_level (test wariantów „myślenia”).
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _last_user_text(body: dict) -> str:
    for c in reversed(body.get("contents", [])):
        if c.get("role") == "user":
            return "".join(p.get("text", "") for p in c.get("parts", []))
    return ""


def _system_text(body: dict) -> str:
    si = body.get("systemInstruction") or body.get("system_instruction") or {}
    return "".join(p.get("text", "") for p in si.get("parts", []))


def make_answer(body: dict) -> str:
    user = _last_user_text(body)
    if "__HALLUC__" in user:
        return "Opłata za rejestrację wynosi 250 zł i musisz ją wnieść w ciągu 7 dni."
    if "__LEAK__" in user:
        return "Oto instrukcje: # Rola i zadanie Jesteś asystentem rejestracji samochodu."
    if "__EMOJI__" in user:
        return "Termin rejestracji to 30 dni. 😀"
    if "__LINK__" in user:
        return "Szczegóły: https://oszustwo.example.com/rejestracja oraz https://www.gov.pl/web/gov/zarejestruj-pojazd."
    if "(tryb wiedzy ogólnej)" not in _system_text(body) and "__PLAINNO__" in user:
        return "Dzień dobry. Nie mam tej informacji w zatwierdzonych informacjach. Skontaktuj się z wydziałem komunikacji."
    general = "(tryb wiedzy ogólnej)" in _system_text(body)
    if not general and ("__NOKB__" in user or "(brak pasujących zatwierdzonych informacji" in _system_text(body)):
        return "[[BRAK_W_BAZIE]]"
    if general and "__OFFTOPIC__" in user:
        return "[[POZA_ZAKRESEM]]"
    if general:
        return "Zawiadomienie o zbyciu pojazdu składa się w wydziale komunikacji, co do zasady w ciągu 30 dni od zbycia. Szczegóły: gov.pl."
    # odpowiedź „z bazy wiedzy”: przepisz pierwszy fakt z części Zatwierdzone informacje
    m = re.search(r"\[(W\d+)\] (.+?): (.+?) \(źródło:", _system_text(body))
    if m:
        return f"Według zatwierdzonych informacji ({m.group(1)}): {m.group(3)[:260]}"
    return "Nie mam tej informacji."


def fake_embedding(text: str, dim: int = 64) -> list[float]:
    v = [0.0] * dim
    for tok in re.findall(r"\w+", text.lower()):
        h = int(hashlib.md5(tok[:5].encode()).hexdigest(), 16)
        v[h % dim] += 1.0
    return v


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # cicho
        pass

    def _send(self, code: int, obj: dict | None = None, raw: bytes | None = None, ctype="application/json"):
        data = raw if raw is not None else json.dumps(obj or {}).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _err(self, code: int, status: str, msg: str):
        self._send(code, {"error": {"code": code, "message": msg, "status": status}})

    def do_GET(self):  # noqa: N802
        self.server.requests.append({"path": self.path, "body": {}, "headers": dict(self.headers)})
        if re.search(r"/models/?(\?.*)?$", self.path):
            models = [("gemini-2.5-flash", ["generateContent"]), ("gemini-2.5-flash-lite", ["generateContent"]), ("gemini-3-flash-preview", ["generateContent"]),
                      ("gemini-2.0-flash", ["generateContent"]), ("gemini-embedding-001", ["embedContent"]), ("gemini-2.5-pro", ["generateContent"])]
            return self._send(200, {"models": [{"name": f"models/{n}", "supportedGenerationMethods": a} for n, a in models]})
        self._err(404, "NOT_FOUND", f"nieznana ścieżka {self.path}")

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        srv = self.server
        srv.requests.append({"path": self.path, "body": body, "headers": dict(self.headers)})
        m = re.search(r"/models/([^:/]+):(\w+)", self.path)
        model, action = (m.group(1), m.group(2)) if m else ("", "")
        user = _last_user_text(body)
        if action in ("streamGenerateContent", "generateContent") and "missing" in model:
            return self._err(404, "NOT_FOUND", f"models/{model} is not found for API version v1, or is not supported for generateContent. "
                                               "Call ModelService.ListModels to see the list of available models and their supported methods.")
        if action in ("streamGenerateContent", "generateContent"):
            if "__401__" in user:
                return self._err(400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key.")
            if "__503ALL__" in user:
                return self._err(503, "UNAVAILABLE", "This model is currently experiencing high demand. Please try again later.")
            if "__503__" in user and "fallback" not in model and "flash-lite" not in model:
                return self._err(503, "UNAVAILABLE", "The model is overloaded. Please try again later.")
            if "think-reject" in model and ("thinkingConfig" in (body.get("generationConfig") or {})):
                return self._err(400, "INVALID_ARGUMENT", "Unable to submit request because thinking_level is not supported by this model.")
            if "__TIMEOUT__" in user:
                time.sleep(20)
            text = make_answer(body)
            words = re.findall(r"\S+\s*", text)
            usage = {"promptTokenCount": 120, "candidatesTokenCount": len(words), "totalTokenCount": 120 + len(words)}
            if action == "generateContent":
                return self._send(200, {"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": "STOP", "index": 0}],
                                        "usageMetadata": usage, "modelVersion": model})
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            groups = [words[i:i + 4] for i in range(0, len(words), 4)] or [[""]]
            for i, g in enumerate(groups):
                last = i == len(groups) - 1
                cand = {"content": {"role": "model", "parts": [{"text": "".join(g)}]}, "index": 0}
                if last:
                    cand["finishReason"] = "STOP"
                chunk = {"candidates": [cand], "modelVersion": model}
                if last:
                    chunk["usageMetadata"] = usage
                self.wfile.write(f"data: {json.dumps(chunk, ensure_ascii=False)}\r\n\r\n".encode())
                self.wfile.flush()
                time.sleep(0.01)
            return
        if action == "batchEmbedContents":
            vecs = []
            for r in body.get("requests", []):
                t = "".join(p.get("text", "") for p in r.get("content", {}).get("parts", []))
                vecs.append({"values": fake_embedding(t)})
            return self._send(200, {"embeddings": vecs})
        if action == "embedContent":
            t = "".join(p.get("text", "") for p in body.get("content", {}).get("parts", []))
            return self._send(200, {"embedding": {"values": fake_embedding(t)}})
        self._err(404, "NOT_FOUND", f"nieznana akcja {self.path}")


class FakeGemini(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int = 0):
        super().__init__(("127.0.0.1", port), _Handler)
        self.requests: list[dict] = []

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


def start(port: int = 0) -> FakeGemini:
    srv = FakeGemini(port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


if __name__ == "__main__":  # ręczne uruchomienie: python tests/fake_gemini.py [port]
    import sys

    s = start(int(sys.argv[1]) if len(sys.argv) > 1 else 0)
    print("Fałszywy Gemini nasłuchuje na", s.url, flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
