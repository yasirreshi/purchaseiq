"""Starts PurchaseIQ on this computer: python run.py"""
import logging
import os
import sys
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

HOST, PORT = "127.0.0.1", 8765  # this computer only; the port is also in extension/sidepanel.js

if __name__ == "__main__":
    load_dotenv(Path(__file__).parent / ".env")
    if not os.getenv("GEMINI_API_KEY"):
        sys.exit("No Gemini key found. Copy .env.example to .env, put your free key from https://aistudio.google.com/apikey into it, and start again.")
    # Windows reports every closed side panel as an error. That is normal here.
    logging.getLogger("asyncio").addFilter(lambda record: not (record.exc_info and isinstance(record.exc_info[1], ConnectionResetError)))
    print(f"PurchaseIQ is running on {HOST}:{PORT}. Open the PurchaseIQ side panel in Chrome. Press Ctrl+C to stop.")
    uvicorn.run("purchaseiq.server:app", host=HOST, port=PORT, log_level="warning")
