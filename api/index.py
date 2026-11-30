"""Vercel serverless WSGI entrypoint for OOPsVerse."""
import os
import sys
from pathlib import Path

ROOT_DIR = str(Path(__file__).resolve().parent.parent)
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app import create_app

env_name = os.getenv("FLASK_ENV") or (
    "production"
    if os.getenv("VERCEL") or os.getenv("VERCEL_ENV") == "production"
    else "development"
)
app = create_app(env_name)
