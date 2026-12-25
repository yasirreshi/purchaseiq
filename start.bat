@echo off
rem Starts PurchaseIQ on Windows. The first start also creates the Python environment, which takes a minute.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  py -3 -m venv .venv || python -m venv .venv || goto :failed
)
if not exist .venv\installed.txt (
  .venv\Scripts\python -m ensurepip -q
  .venv\Scripts\python -m pip install -q -r requirements.txt || goto :failed
  echo done > .venv\installed.txt
)
if not exist .env (
  copy .env.example .env > nul
  echo Put your free Gemini key into the file that opens now, save it, close it, and this window goes on.
  echo A key is made in a minute at https://aistudio.google.com/apikey
  notepad .env
)
.venv\Scripts\python run.py
pause
exit /b
:failed
echo Something went wrong. PurchaseIQ needs Python 3.11 or newer: https://www.python.org/downloads/
pause
