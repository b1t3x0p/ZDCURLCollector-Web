"""
Legacy root entrypoint shim — delegates to app.main:app.
Preferred startup: python run.py (or uvicorn app.main:app)
"""

from app.main import app

__all__ = ["app"]
