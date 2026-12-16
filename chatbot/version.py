"""Wersja wdrożonej aplikacji (skrót commita) – pozwala sprawdzić, czy na serwerze działa najnowszy kod."""
from __future__ import annotations

import subprocess

from .config import BASE_DIR

_cached: str | None = None


def get_version() -> str:
    global _cached
    if _cached is None:
        try:
            _cached = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=BASE_DIR, capture_output=True, text=True,
                                     timeout=3, check=True).stdout.strip() or "nieznana"
        except Exception:  # noqa: BLE001 – brak gita lub katalogu .git
            try:
                head = (BASE_DIR / ".git" / "HEAD").read_text().strip()
                ref = head.split(" ", 1)[1] if head.startswith("ref:") else ""
                _cached = ((BASE_DIR / ".git" / ref).read_text().strip()[:7] if ref else head[:7]) or "nieznana"
            except Exception:  # noqa: BLE001
                _cached = "nieznana"
    return _cached
