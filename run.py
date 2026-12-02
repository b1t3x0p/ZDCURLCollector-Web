"""
Simple entry point: python run.py
Starts the FastAPI server with uvicorn, or runs --install-browsers for installer support.
"""

import os
import subprocess
import sys

import uvicorn
from dotenv import load_dotenv

# Load .env before anything else
load_dotenv()

if __name__ == "__main__":
    if "--install-browsers" in sys.argv:
        raise SystemExit(subprocess.call([sys.executable, "-m", "playwright", "install", "chromium"]))

    should_reload = os.getenv("RELOAD", "false").lower() == "true"
    port = int(os.getenv("PORT", "8000"))

    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=port,
        reload=should_reload,
        reload_dirs=["app"] if should_reload else None,
        log_level="info",
    )
