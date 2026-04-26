"""
Bronze-layer ingestion orchestration for OpenWeather → MinIO.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from tabulate import tabulate

from config import config
from src.api_client import WeatherAPIClient
from src.minio_client import MinIOClient
from src.scheduler import run_blocking_scheduler

logger = logging.getLogger(__name__)


def _format_size(num_bytes: int) -> str:
    """Return a short human-readable size string."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    kb = num_bytes / 1024.0
    if kb < 1024:
        return f"{kb:.1f} KB"
    return f"{kb / 1024.0:.1f} MB"


@dataclass
class CityIngestionResult:
    """Structured result for a single city's ingestion attempt."""

    city: str
    status: str
    file_path: str
    timestamp: str
    data_size: str
    error: Optional[str] = None


class DataIngestionPipeline:
    """
    Coordinate API retrieval, metadata wrapping, and object storage uploads.

    Designed for partial failure: one city's error does not stop the others.
    """

    def __init__(
        self,
        api_client: Optional[WeatherAPIClient] = None,
        storage_client: Optional[MinIOClient] = None,
    ) -> None:
        """
        Initialize collaborators (defaults use ``config`` module values).

        Args:
            api_client: Optional custom ``WeatherAPIClient``.
            storage_client: Optional custom ``MinIOClient``.
        """
        self._api: WeatherAPIClient = api_client or WeatherAPIClient()
        self._storage: MinIOClient = storage_client or MinIOClient()

    def _build_document(self, city: str, raw: dict[str, Any]) -> dict[str, Any]:
        """Wrap raw OpenWeather JSON with ingestion metadata."""
        ingested_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        return {
            "ingestion_metadata": {
                "ingested_at": ingested_at,
                "city_requested": city,
                "api_source": "openweathermap.org",
                "pipeline_version": config.PIPELINE_VERSION,
            },
            "raw_data": raw,
        }

    def run_once(self) -> dict[str, Any]:
        """
        Execute a single end-to-end ingestion pass for all configured cities.

        Returns:
            Dictionary with ``results`` (list of row dicts) and ``summary`` stats.
        """
        started = time.perf_counter()
        now = datetime.now(timezone.utc)
        rows: list[CityIngestionResult] = []

        # Prime S3 vs local fallback on this client (CLI may have tested another instance).
        self._storage.connect()

        for city in config.CITIES:
            raw = self._api.fetch_weather(city)
            if raw is None:
                rows.append(
                    CityIngestionResult(
                        city=city,
                        status="failed",
                        file_path="",
                        timestamp=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        data_size="0 B",
                        error="no data (see logs)",
                    )
                )
                continue

            payload = self._build_document(city, raw)
            try:
                location = self._storage.upload_json(payload, city, now)
            except OSError as exc:
                logger.exception("Unexpected filesystem error for %s: %s", city, exc)
                rows.append(
                    CityIngestionResult(
                        city=city,
                        status="failed",
                        file_path="",
                        timestamp=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        data_size="0 B",
                        error=str(exc),
                    )
                )
                continue

            serialized = len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            rows.append(
                CityIngestionResult(
                    city=city,
                    status="success",
                    file_path=location,
                    timestamp=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    data_size=_format_size(serialized),
                )
            )

        duration = time.perf_counter() - started
        success_count = sum(1 for r in rows if r.status == "success")
        failed_count = len(rows) - success_count

        report = {
            "results": [r.__dict__ for r in rows],
            "summary": {
                "total_cities": len(rows),
                "success": success_count,
                "failed": failed_count,
                "duration_seconds": round(duration, 2),
            },
        }

        self._log_summary_table(rows, duration)
        logger.info(
            "Ingestion summary - total=%s success=%s failed=%s duration=%.2fs",
            len(rows),
            success_count,
            failed_count,
            duration,
        )
        return report

    def _log_summary_table(self, rows: list[CityIngestionResult], duration: float) -> None:
        """Emit a tabulated summary to the log stream after each run."""
        table = tabulate(
            [
                [r.city, r.status, r.file_path or "-", r.data_size, r.error or ""]
                for r in rows
            ],
            headers=["City", "Status", "Path", "Size", "Notes"],
            tablefmt="github",
        )
        success = sum(1 for r in rows if r.status == "success")
        failed = len(rows) - success
        logger.info(
            "Ingestion detail table:\n%s\nDuration: %.2fs | Success: %s | Failed: %s",
            table,
            duration,
            success,
            failed,
        )

    def run_scheduled(self, interval_minutes: int) -> None:
        """
        Loop indefinitely, executing ``run_once`` on a fixed cadence.

        Args:
            interval_minutes: Minutes between ingestion cycles (see ``schedule``).
        """
        minutes = interval_minutes if interval_minutes > 0 else config.COLLECTION_INTERVAL_MINUTES

        def _job() -> None:
            logger.info("Scheduled ingestion tick started.")
            self.run_once()

        logger.info("Starting scheduled ingestion every %s minute(s).", minutes)
        _job()  # immediate first run
        run_blocking_scheduler(_job, minutes)