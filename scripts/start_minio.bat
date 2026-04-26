@echo off
setlocal EnableExtensions

REM Start MinIO on Windows using a local data directory (no Docker).

pushd "%~dp0.." >nul

if not defined MINIO_DATA_DIR set "MINIO_DATA_DIR=%CD%\minio-data"
if not defined MINIO_BIN set "MINIO_BIN=%CD%\minio.exe"

if not exist "%MINIO_BIN%" (
  echo MinIO binary not found at "%MINIO_BIN%"
  echo Run scripts\download_minio.sh from Git Bash/WSL or download minio.exe manually.
  popd >nul
  exit /b 1
)

if not exist "%MINIO_DATA_DIR%" mkdir "%MINIO_DATA_DIR%"

echo Starting MinIO console/API...
echo Data directory: %MINIO_DATA_DIR%

"%MINIO_BIN%" server "%MINIO_DATA_DIR%"

popd >nul
