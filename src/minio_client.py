"""
MinIO (S3-compatible) storage client with local bronze fallback.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Optional

import boto3
from botocore.client import BaseClient
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from config import config

logger = logging.getLogger(__name__)

# Short timeouts so unreachable MinIO fails fast (especially for local dry-runs).
_S3_CLIENT_CONFIG = Config(
    connect_timeout=5,
    read_timeout=30,
    retries={"max_attempts": 3, "mode": "standard"},
)


class MinIOClient:
    """
    Upload JSON artifacts to MinIO using boto3, with filesystem fallback.

    When MinIO is unreachable, files are written under ``bronze/`` preserving
    the same logical key layout as object keys in the bucket.
    """

    def __init__(
        self,
        endpoint_url: Optional[str] = None,
        access_key: Optional[str] = None,
        secret_key: Optional[str] = None,
        bucket_name: Optional[str] = None,
        bronze_prefix: Optional[str] = None,
        local_root: Optional[Path] = None,
    ) -> None:
        """
        Initialize storage settings and lazy boto client handle.

        Args:
            endpoint_url: S3 API endpoint (MinIO default ``http://localhost:9000``).
            access_key: Access key id.
            secret_key: Secret access key.
            bucket_name: Target bucket name.
            bronze_prefix: Key prefix segment (e.g. ``weather_raw``).
            local_root: Root directory for fallback writes.
        """
        self._endpoint_url: str = endpoint_url or config.MINIO_ENDPOINT
        self._access_key: str = access_key or config.MINIO_ACCESS_KEY
        self._secret_key: str = secret_key or config.MINIO_SECRET_KEY
        self._bucket: str = bucket_name or config.MINIO_BUCKET
        self._bronze_prefix: str = (bronze_prefix or config.BRONZE_PATH).strip("/")
        self._local_root: Path = local_root or config.LOCAL_BRONZE_ROOT
        self._client: Optional[BaseClient] = None
        self._force_fallback: bool = False

    def _get_client(self) -> BaseClient:
        """Create (or return) a boto3 S3 client configured for MinIO."""
        if self._client is None:
            self._client = boto3.client(
                "s3",
                endpoint_url=self._endpoint_url,
                aws_access_key_id=self._access_key,
                aws_secret_access_key=self._secret_key,
                config=_S3_CLIENT_CONFIG,
            )
        return self._client

    def _key_to_local_path(self, key: str) -> Path:
        """Map an object key to an absolute path under the local bronze root."""
        clean = key.lstrip("/")
        parts = PurePosixPath(clean).parts
        if not parts:
            return self._local_root
        return self._local_root.joinpath(*parts)

    def _list_local_files(self, prefix: str) -> list[str]:
        """List files under ``local_root``, optionally scoped by a POSIX prefix."""
        base = self._local_root.resolve()
        stripped = prefix.strip("/")
        root = base / PurePosixPath(stripped) if stripped else base
        if not root.exists():
            return []
        paths = sorted(
            p
            for p in root.rglob("*")
            if p.is_file() and p.name != ".gitkeep"
        )
        return [p.relative_to(base).as_posix() for p in paths]

    def connect(self) -> bool:
        """
        Verify that MinIO accepts credentials and is reachable.

        Returns:
            ``True`` if the service responds, else ``False``.
        """
        if self._force_fallback:
            logger.warning("MinIO forced to fallback mode - connect() returning False.")
            return False
        try:
            self._get_client().head_bucket(Bucket=self._bucket)
            logger.info("MinIO connection OK - bucket %r exists.", self._bucket)
            return True
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code", "")
            if error_code in {"404", "NoSuchBucket"}:
                logger.info("Bucket %r not found yet - will be created on demand.", self._bucket)
                # Endpoint is up; missing bucket is still "reachable"
                try:
                    self._get_client().list_buckets()
                    return True
                except (ClientError, BotoCoreError) as inner:
                    logger.error("MinIO list_buckets failed: %s", inner)
                    return False
            logger.error("MinIO head_bucket failed: %s", exc)
            return False
        except (BotoCoreError, OSError) as exc:
            logger.error("MinIO not reachable (%s). Using local fallback.", exc)
            self._force_fallback = True
            return False

    def create_bucket_if_not_exists(self, bucket_name: str) -> None:
        """
        Ensure the bucket exists, creating it if necessary.

        Args:
            bucket_name: Bucket to create or validate.
        """
        if self._force_fallback:
            logger.warning(
                "Skipping remote bucket creation for %r - MinIO unreachable.",
                bucket_name,
            )
            return

        client = self._get_client()
        try:
            client.head_bucket(Bucket=bucket_name)
            logger.info("Bucket %r already exists.", bucket_name)
            return
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code", "")
            if error_code not in {"404", "NoSuchBucket", "403"}:
                logger.error("Unexpected error checking bucket %r: %s", bucket_name, exc)
                raise
        try:
            client.create_bucket(Bucket=bucket_name)
            logger.info("Created bucket %r.", bucket_name)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "BucketAlreadyOwnedByYou":
                logger.info("Bucket %r already owned by this account.", bucket_name)
            else:
                logger.error("Failed to create bucket %r: %s", bucket_name, exc)
                raise

    def _build_object_key(self, city: str, timestamp: datetime) -> str:
        """Build the S3 object key for a city/timestamp pair."""
        ts = timestamp.astimezone(timezone.utc)
        date_part = ts.strftime("%Y-%m-%d")
        hour_part = ts.strftime("%H")
        safe_city = city.strip()
        return (
            f"{self._bronze_prefix}/city={safe_city}/date={date_part}/data_{hour_part}h.json"
        )

    def _write_local_fallback(self, key: str, body: bytes) -> str:
        """Persist JSON bytes under the local bronze mirror path."""
        target = self._key_to_local_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
        rel = target.resolve().relative_to(config.PROJECT_ROOT.resolve())
        logger.warning(
            "MinIO unavailable - wrote fallback file to %s",
            rel.as_posix(),
        )
        return f"local:{rel.as_posix()}"

    def upload_json(self, data: dict[str, Any], city: str, timestamp: datetime) -> str:
        """
        Upload a JSON document built by the ingestion layer.

        Args:
            data: Serializable payload (metadata + raw payload).
            city: City label used in the partition path.
            timestamp: Ingestion timestamp used for date/hour partitions.

        Returns:
            A human-readable location string (``s3://`` style or ``local:`` prefix).
        """
        key = self._build_object_key(city, timestamp)
        body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        size_kb = len(body) / 1024.0

        if self._force_fallback:
            local_path = self._write_local_fallback(key, body)
            logger.info(
                "[UPLOAD] %s (%.1f KB) - fallback path %s",
                key,
                size_kb,
                local_path,
            )
            return local_path

        try:
            self._get_client().put_object(
                Bucket=self._bucket,
                Key=key,
                Body=body,
                ContentType="application/json",
            )
            uri = f"s3://{self._bucket}/{key}"
            logger.info(
                "[UPLOAD] %s (%.1f KB) - full path %s",
                key,
                size_kb,
                uri,
            )
            return uri
        except (ClientError, BotoCoreError, OSError) as exc:
            logger.warning("MinIO upload failed (%s) - switching to local fallback.", exc)
            self._force_fallback = True
            local_path = self._write_local_fallback(key, body)
            logger.info(
                "[UPLOAD] %s (%.1f KB) - fallback path %s",
                key,
                size_kb,
                local_path,
            )
            return local_path

    def list_files(self, prefix: str = "") -> list[str]:
        """
        List object keys under an optional prefix (``mc ls`` style output).

        Args:
            prefix: Key prefix filter (no leading slash).

        Returns:
            List of object keys; empty when MinIO is unavailable.
        """
        if self._force_fallback:
            logger.warning("MinIO unavailable - listing local bronze mirror for prefix %r.", prefix)
            return self._list_local_files(prefix)

        keys: list[str] = []
        continuation_token: Optional[str] = None
        client = self._get_client()
        try:
            while True:
                kwargs: dict[str, Any] = {"Bucket": self._bucket, "Prefix": prefix}
                if continuation_token:
                    kwargs["ContinuationToken"] = continuation_token
                resp = client.list_objects_v2(**kwargs)
                for item in resp.get("Contents", []) or []:
                    keys.append(item["Key"])
                if resp.get("IsTruncated"):
                    continuation_token = resp.get("NextContinuationToken")
                else:
                    break
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code", "")
            if error_code in {"NoSuchBucket", "404"}:
                logger.info(
                    "Bucket %r does not exist yet - returning empty list for prefix %r.",
                    self._bucket,
                    prefix,
                )
                return []
            logger.warning("S3 listing failed (%s) - using local bronze mirror.", exc)
            self._force_fallback = True
            return self._list_local_files(prefix)
        except (BotoCoreError, OSError) as exc:
            logger.warning("S3 listing failed (%s) - using local bronze mirror.", exc)
            self._force_fallback = True
            return self._list_local_files(prefix)
        return keys

    def file_exists(self, key: str) -> bool:
        """
        Return whether an object exists in the bucket.

        Args:
            key: Full object key within the bucket.

        Returns:
            ``True`` if the object exists remotely or on local fallback.
        """
        if self._force_fallback:
            path = self._key_to_local_path(key)
            exists = path.is_file()
            logger.debug("file_exists(%r) [local] -> %s", key, exists)
            return exists

        try:
            self._get_client().head_object(Bucket=self._bucket, Key=key)
            return True
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                return False
            logger.error("head_object failed for %r: %s", key, exc)
            return False
        except (BotoCoreError, OSError) as exc:
            logger.warning("head_object network error for %r: %s - checking local mirror.", key, exc)
            self._force_fallback = True
            return self._key_to_local_path(key).is_file()
