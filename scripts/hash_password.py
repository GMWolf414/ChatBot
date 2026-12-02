"""Generuje skrót hasła administratora (PBKDF2-SHA256) do pliku .env.

Użycie:  python scripts/hash_password.py
Wynik wklej do .env jako ADMIN_PASSWORD_HASH=... (a linię ADMIN_PASSWORD usuń).
"""
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chatbot.auth import make_hash  # noqa: E402


def main() -> None:
    pw = getpass.getpass("Nowe hasło administratora: ")
    if len(pw) < 10:
        print("Hasło powinno mieć co najmniej 10 znaków.")
        sys.exit(1)
    if getpass.getpass("Powtórz hasło: ") != pw:
        print("Hasła się różnią.")
        sys.exit(1)
    print("\nWklej do pliku .env:\n")
    print(f"ADMIN_PASSWORD_HASH={make_hash(pw)}")


if __name__ == "__main__":
    main()
