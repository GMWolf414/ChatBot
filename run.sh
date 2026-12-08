#!/usr/bin/env bash
# Uruchomienie asystenta (Linux / macOS): ./run.sh
set -e
cd "$(dirname "$0")"
if [ ! -d ".venv" ]; then
  echo ">> Tworzę środowisko wirtualne i instaluję zależności…"
  python3 -m venv .venv
  .venv/bin/pip install --quiet --upgrade pip
  .venv/bin/pip install --quiet -r requirements.txt
fi
if [ ! -f ".env" ]; then
  cp .env.example .env
  echo ">> Utworzono plik .env z szablonu. Uzupełnij OPENROUTER_API_KEY oraz hasło administratora i uruchom ponownie."
fi
exec .venv/bin/streamlit run app.py
