"""Uwierzytelnianie panelu administratora.

Hasło pochodzi wyłącznie z .env (ADMIN_PASSWORD) lub – zalecane – z jego skrótu PBKDF2 (ADMIN_PASSWORD_HASH,
generowany przez `python scripts/hash_password.py`). Brak hasła = panel wyłączony (nie ma hasła domyślnego).

Zabezpieczenia: porównanie w stałym czasie, blokada po 5 nieudanych próbach w 10 minut (liczona globalnie w bazie,
więc nie da się jej obejść otwierając nową kartę), opóźnienie po błędnej próbie, wygasanie sesji po bezczynności.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time

from .config import admin_password, admin_password_hash
from .storage import Storage

MAX_FAILS = 5
WINDOW_S = 600
SESSION_IDLE_S = 20 * 60


def make_hash(password: str, iterations: int = 240_000) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "pbkdf2_sha256${}${}${}".format(iterations, base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def _verify_hash(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_b64, dk_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(dk, base64.b64decode(dk_b64))
    except Exception:  # noqa: BLE001 – zły format skrótu = brak dostępu
        return False


def is_configured() -> bool:
    return bool(admin_password_hash() or admin_password())


def uses_plaintext() -> bool:
    return bool(admin_password()) and not admin_password_hash()


def verify_password(candidate: str) -> bool:
    h = admin_password_hash()
    if h:
        return _verify_hash(candidate, h)
    pw = admin_password()
    return bool(pw) and hmac.compare_digest(candidate.encode("utf-8"), pw.encode("utf-8"))


def lockout_remaining(storage: Storage) -> int:
    fails, last = storage.recent_failed_attempts(WINDOW_S)
    if fails >= MAX_FAILS:
        return max(0, int(last + WINDOW_S - time.time()))
    return 0


def try_login(storage: Storage, candidate: str) -> tuple[bool, str]:
    if not is_configured():
        return False, "Panel jest wyłączony: ustaw ADMIN_PASSWORD (lub ADMIN_PASSWORD_HASH) w pliku .env i uruchom aplikację ponownie."
    wait = lockout_remaining(storage)
    if wait:
        return False, f"Zbyt wiele nieudanych prób logowania. Spróbuj ponownie za {wait // 60 + 1} min."
    if verify_password(candidate):
        storage.record_auth_attempt(True)
        storage.audit("admin.login", "logowanie udane")
        return True, ""
    storage.record_auth_attempt(False)
    storage.audit("admin.login_failed", "nieudana próba logowania")
    time.sleep(1.0)  # spowalnia zgadywanie hasła
    return False, "Nieprawidłowe hasło."
