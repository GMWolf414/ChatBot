@echo off
REM Uruchomienie asystenta (Windows): dwuklik lub run.bat
cd /d "%~dp0"
if not exist ".venv" (
  echo ^>^> Tworze srodowisko wirtualne i instaluje zaleznosci...
  python -m venv .venv
  .venv\Scripts\python -m pip install --quiet --upgrade pip
  .venv\Scripts\pip install --quiet -r requirements.txt
)
if not exist ".env" (
  copy .env.example .env >nul
  echo ^>^> Utworzono plik .env z szablonu. Uzupelnij OPENROUTER_API_KEY oraz haslo administratora i uruchom ponownie.
  pause
  exit /b
)
.venv\Scripts\streamlit run app.py
