"""Zakładki panelu administratora (każda: render(storage, pipeline, rt))."""
from __future__ import annotations

from datetime import datetime

from chatbot.storage import TZ


def fmt_ts(ts: float | None) -> str:
    return datetime.fromtimestamp(ts, TZ).strftime("%Y-%m-%d %H:%M") if ts else ""
