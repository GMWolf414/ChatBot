"""Współdzielone usługi aplikacji Streamlit (jedna instancja na proces)."""
from __future__ import annotations

import threading
import time

import streamlit as st

from .pipeline import Pipeline
from .storage import Storage

_maint_lock = threading.Lock()
_last_maintenance = 0.0


@st.cache_resource(show_spinner=False)
def get_storage() -> Storage:
    return Storage()


@st.cache_resource(show_spinner=False)
def get_pipeline() -> Pipeline:
    return Pipeline(get_storage())


def run_maintenance() -> None:
    """Retencja: usuwa zapisy rozmów starsze niż `retention_days` (co najwyżej raz na godzinę)."""
    global _last_maintenance
    now = time.time()
    if now - _last_maintenance < 3600:
        return
    with _maint_lock:
        if now - _last_maintenance < 3600:
            return
        _last_maintenance = now
        st_ = get_storage()
        days = int(st_.get_settings()["retention_days"])
        n = st_.purge_older_than(days)
        if n:
            st_.audit("retention.purge", f"usunięto {n} rozmów starszych niż {days} dni")
