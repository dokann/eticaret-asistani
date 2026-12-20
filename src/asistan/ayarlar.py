"""Ortam değişkenlerinden okunan uygulama ayarları."""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJE = Path(__file__).resolve().parents[2]
load_dotenv(PROJE / ".env")

OLLAMA_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
CHAT_MODEL = os.getenv("CHAT_MODEL", "qwen3:4b-instruct")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "qwen3-embedding:0.6b")

POLITIKA_DIR = PROJE / "data" / "politikalar"
VAR_DIR = PROJE / os.getenv("VAR_DIR", "var")
VAR_DIR.mkdir(parents=True, exist_ok=True)

MAGAZA_DB = VAR_DIR / "magaza.db"
HAFIZA_DB = VAR_DIR / "hafiza.db"
INDEKS_DIR = VAR_DIR / "indeks"
