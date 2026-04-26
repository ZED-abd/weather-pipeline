"""
CLI entry point for the Bronze-layer weather ingestion pipeline.
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

import colorlog
from botocore.exceptions import BotoCoreError, ClientError

from config import config
from src.api_client import WeatherAPIClient
from src.ingestion import DataIngestionPipeline
from src.minio_client import MinIOClient


def setup_logging() -> None:
    """
    Configure root logging for console (color) and rotating-style file output.

    Format::

        [TIMESTAMP] [LEVEL] [MODULE] message
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass

    log_dir: Path = config.LOG_DIR
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file: Path = config.LOG_FILE.resolve()

    root = logging.getLogger()
    root.setLevel(getattr(logging, config.LOG_LEVEL.upper(), logging.INFO))

    fmt = "[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s"
    datefmt = "%Y-%m-%d %H:%M:%S"

    console = colorlog.StreamHandler(sys.stdout)
    console.setFormatter(
        colorlog.ColoredFormatter(
            "%(log_color)s" + fmt + "%(reset)s",
            datefmt=datefmt,
            log_colors={
                "DEBUG": "cyan",
                "INFO": "green",
                "WARNING": "yellow",
                "ERROR": "red",
                "CRITICAL": "bold_red",
            },
        )
    )

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter(fmt, datefmt=datefmt))

    root.handlers.clear()
    root.addHandler(console)
    root.addHandler(file_handler)


def _now_clock() -> str:
    """Return a short local time label for banners."""
    return datetime.now().strftime("%H:%M:%S")


def print_banner() -> None:
    """Print the ASCII banner used across CLI modes."""
    print("=" * 60)
    print("🌤  Weather Data Ingestion Pipeline - Bronze Layer")
    print("=" * 60)


def test_openweather() -> bool:
    """Exercise the OpenWeather client and report success."""
    client = WeatherAPIClient()
    ok = client.test_connection()
    label = "OpenWeather API"
    if ok:
        print(f"  ✅ {label}: Connected")
    else:
        print(f"  ❌ {label}: Failed (see logs)")
    return ok


def test_minio() -> bool:
    """Ping MinIO and ensure the bucket exists or can be created."""
    storage = MinIOClient()
    reachable = storage.connect()
    if reachable:
        try:
            storage.create_bucket_if_not_exists(config.MINIO_BUCKET)
            head_ok = storage.connect()
        except (ClientError, BotoCoreError, OSError) as exc:
            logging.getLogger(__name__).error("MinIO setup error: %s", exc)
            head_ok = False
        if head_ok:
            print(
                f"  ✅ MinIO: Connected (bucket '{config.MINIO_BUCKET}' ready)"
            )
            return True

    print("  ⚠️  MinIO: Not reachable - uploads will use ./bronze fallback")
    return False


def cmd_setup() -> int:
    """Create bucket, verify API credentials, and print readiness."""
    print_banner()
    print(f"[{_now_clock()}] Running setup checks...\n")
    api_ok = test_openweather()
    minio_ok = test_minio()
    if api_ok and minio_ok:
        print("\n✅ Environment looks ready for ingestion.")
        return 0
    if api_ok and not minio_ok:
        print("\n⚠️  API OK but MinIO offline - local bronze fallback will be used.")
        return 0
    return 1


def cmd_run_once() -> int:
    """Collect one snapshot for all cities."""
    print_banner()
    print(f"[{_now_clock()}] Testing connections...\n")
    api_ok = test_openweather()
    minio_ok = test_minio()

    if not api_ok:
        print("\n❌ Aborting - fix OpenWeather credentials before ingesting.")
        return 1

    print(f"\n[{_now_clock()}] Starting data collection for {len(config.CITIES)} cities...\n")

    pipeline = DataIngestionPipeline()
    report = pipeline.run_once()
    summary = report["summary"]

    for row in report["results"]:
        city = row["city"]
        status_icon = "✅" if row["status"] == "success" else "❌"
        path = row["file_path"] or "(no path)"
        size = row["data_size"]
        if path.startswith("s3://"):
            inner = path.replace(f"s3://{config.MINIO_BUCKET}/", "")
            rel = f"{config.MINIO_BUCKET}/{inner}"
        elif path.startswith("local:"):
            rel = path.replace("local:", "", 1)
        else:
            rel = path
        print(f"  {status_icon} {city:<10} → {rel}  ({size})")

    print("\n" + "=" * 60)
    print("📊 Ingestion Summary")
    print(f"  Total cities : {summary['total_cities']}")
    print(f"  Success      : {summary['success']}")
    print(f"  Failed       : {summary['failed']}")
    print(f"  Duration     : {summary['duration_seconds']}s")
    if not minio_ok:
        print("  Storage note : MinIO fallback - files under ./bronze")
    print("=" * 60)
    return 0 if summary["failed"] == 0 else 2


def cmd_schedule() -> int:
    """Run ingestion forever on the configured interval."""
    print_banner()
    if not test_openweather():
        return 1
    test_minio()
    pipeline = DataIngestionPipeline()
    pipeline.run_scheduled(config.COLLECTION_INTERVAL_MINUTES)
    return 0


def cmd_list_files() -> int:
    """List stored objects (MinIO or local mirror)."""
    print_banner()
    storage = MinIOClient()
    reachable = storage.connect()
    if reachable:
        storage.create_bucket_if_not_exists(config.MINIO_BUCKET)
    prefix = f"{Path(config.BRONZE_PATH).as_posix()}/"
    keys = storage.list_files(prefix=prefix)
    if not keys:
        print(f"No files found under prefix {prefix!r}.")
        return 0
    for key in keys:
        print(key)
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Moroccan cities weather -> MinIO bronze landing zone.",
    )
    parser.add_argument(
        "--run-once",
        action="store_true",
        help="Collect data once and exit (default when no flags are passed).",
    )
    parser.add_argument(
        "--schedule",
        action="store_true",
        help="Run ingestion every COLLECTION_INTERVAL_MINUTES (see config).",
    )
    parser.add_argument(
        "--list-files",
        action="store_true",
        help="List JSON files stored in MinIO (or local fallback).",
    )
    parser.add_argument(
        "--test-api",
        action="store_true",
        help="Verify OpenWeather credentials with a sample request.",
    )
    parser.add_argument(
        "--test-minio",
        action="store_true",
        help="Verify MinIO connectivity and bucket access.",
    )
    parser.add_argument(
        "--setup",
        action="store_true",
        help="Create bucket (if needed) and validate dependencies.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Dispatch CLI subcommands."""
    setup_logging()
    parser = build_parser()
    args = parser.parse_args(argv)

    selected = sum(
        1
        for flag in (
            args.run_once,
            args.schedule,
            args.list_files,
            args.test_api,
            args.test_minio,
            args.setup,
        )
        if flag
    )

    if selected == 0:
        args.run_once = True

    if args.setup:
        return cmd_setup()
    if args.test_api:
        print_banner()
        return 0 if test_openweather() else 1
    if args.test_minio:
        print_banner()
        return 0 if test_minio() else 1
    if args.list_files:
        return cmd_list_files()
    if args.schedule:
        return cmd_schedule()
    if args.run_once:
        return cmd_run_once()

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
