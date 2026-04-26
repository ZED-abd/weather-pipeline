"""
Central configuration for the weather ingestion pipeline.

Values can be overridden via environment variables (see ``load_config``)
or a ``.env`` file in the project root (loaded by ``python-dotenv``).
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# Project root: parent of the ``config`` package directory
PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent

# Load .env from project root if present
load_dotenv(PROJECT_ROOT / ".env")

# --- OpenWeather ---
OPENWEATHER_API_KEY: str = os.getenv("OPENWEATHER_API_KEY", "YOUR_API_KEY_HERE")
OPENWEATHER_BASE_URL: str = "https://api.openweathermap.org/data/2.5/weather"

# Moroccan cities (country code improves disambiguation for the API)
CITIES: list[str] = ["Marrakech", "Tanger", "Dakhla", "Essaouira"]
DEFAULT_COUNTRY_CODE: str = "MA"

# --- MinIO / S3 ---
MINIO_ENDPOINT: str = os.getenv("MINIO_ENDPOINT", "http://localhost:9000")
MINIO_ACCESS_KEY: str = os.getenv("MINIO_ACCESS_KEY", "minioadmin")
MINIO_SECRET_KEY: str = os.getenv("MINIO_SECRET_KEY", "minioadmin")
MINIO_BUCKET: str = os.getenv("MINIO_BUCKET", "bronze")
BRONZE_PATH: str = os.getenv("BRONZE_PATH", "weather_raw")

# --- Pipeline ---
LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
COLLECTION_INTERVAL_MINUTES: int = int(os.getenv("COLLECTION_INTERVAL_MINUTES", "60"))

# Local fallback mirrors MinIO key layout under this directory
LOCAL_BRONZE_ROOT: Path = PROJECT_ROOT / "bronze"

# Logging
LOG_DIR: Path = PROJECT_ROOT / "logs"
LOG_FILE: Path = LOG_DIR / "ingestion.log"

PIPELINE_VERSION: str = "1.0"
