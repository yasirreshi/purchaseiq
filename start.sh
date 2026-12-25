#!/bin/sh
# Starts PurchaseIQ on macOS and Linux. The first start also creates the Python environment, which takes a minute.
cd "$(dirname "$0")" || exit 1
if [ ! -f .venv/installed.txt ]; then
  { python3 -m venv .venv && .venv/bin/python -m pip install -q -r requirements.txt; } || { echo "PurchaseIQ needs Python 3.11 or newer."; exit 1; }
  echo done > .venv/installed.txt
fi
if [ ! -f .env ]; then
  cp .env.example .env
  echo "Put your free Gemini key (https://aistudio.google.com/apikey) into the file .env and start again."
  exit 1
fi
exec .venv/bin/python run.py
