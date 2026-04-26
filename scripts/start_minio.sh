#!/usr/bin/env bash
# Start a local MinIO server using a filesystem-backed data directory.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA_DIR="${MINIO_DATA_DIR:-$ROOT_DIR/minio-data}"
BIN="${MINIO_BIN:-$ROOT_DIR/minio}"

mkdir -p "$DATA_DIR"

if [[ ! -x "$BIN" ]]; then
  echo "MinIO binary not found or not executable at: $BIN"
  echo "Run scripts/download_minio.sh first or set MINIO_BIN to your binary path."
  exit 1
fi

echo "Starting MinIO (default API: http://127.0.0.1:9000)"
echo "Data directory: $DATA_DIR"
exec "$BIN" server "$DATA_DIR"
