#!/usr/bin/env bash
# Download the official MinIO server binary for Linux, macOS, or Windows (Git Bash/MSYS).
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

OS="$(uname -s || true)"
ARCH="$(uname -m || true)"
URL=""
TARGET=""

case "$OS" in
  Linux*)
    case "$ARCH" in
      x86_64|amd64) URL="https://dl.min.io/server/minio/release/linux-amd64/minio" ;;
      aarch64|arm64) URL="https://dl.min.io/server/minio/release/linux-arm64/minio" ;;
      *)
        echo "Unsupported Linux architecture: $ARCH"
        exit 1
        ;;
    esac
    TARGET="./minio"
    ;;
  Darwin*)
    case "$ARCH" in
      x86_64|amd64) URL="https://dl.min.io/server/minio/release/darwin-amd64/minio" ;;
      arm64) URL="https://dl.min.io/server/minio/release/darwin-arm64/minio" ;;
      *)
        echo "Unsupported macOS architecture: $ARCH"
        exit 1
        ;;
    esac
    TARGET="./minio"
    ;;
  MINGW*|MSYS*|CYGWIN*)
    case "$ARCH" in
      x86_64|amd64) URL="https://dl.min.io/server/minio/release/windows-amd64/minio.exe" ;;
      *)
        echo "Unsupported Windows shell architecture: $ARCH"
        exit 1
        ;;
    esac
    TARGET="./minio.exe"
    ;;
  *)
    echo "Unsupported OS: $OS"
    echo "If you are on native Windows cmd.exe, download minio.exe manually from:"
    echo "https://dl.min.io/server/minio/release/windows-amd64/minio.exe"
    exit 1
    ;;
esac

echo "Detected OS=$OS ARCH=$ARCH"
echo "Downloading:"
echo "  $URL"
echo "  -> $TARGET"

if command -v curl >/dev/null 2>&1; then
  curl -fsSL "$URL" -o "$TARGET"
elif command -v wget >/dev/null 2>&1; then
  wget -qO "$TARGET" "$URL"
else
  echo "Neither curl nor wget is available. Install one of them and retry."
  exit 1
fi

if [[ "$TARGET" == "./minio" ]]; then
  chmod +x "$TARGET"
fi

echo
echo "✅ MinIO downloaded to: $ROOT_DIR/$TARGET"
echo
echo "Next steps:"
echo "  1) Start the server:"
echo "       Linux/macOS : ./scripts/start_minio.sh"
echo "       Windows     : scripts\\start_minio.bat  (after renaming/copying binary if needed)"
echo "  2) Default credentials: minioadmin / minioadmin"
echo "  3) API endpoint: http://localhost:9000"
