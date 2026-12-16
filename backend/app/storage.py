"""Storage abstraction. Local disk is the default; S3-compatible storage is optional."""
from __future__ import annotations

import gc
import os
import shutil
import stat
import time
from pathlib import Path

from app.core.config import settings


class Storage:
    def __init__(self) -> None:
        self.backend = settings.storage_backend.lower()
        self.root = Path(settings.data_dir)
        settings.ensure_dirs()
        if self.backend == "s3":
            try:
                import boto3  # type: ignore
            except ImportError as exc:  # pragma: no cover - optional dependency
                raise RuntimeError("STORAGE_BACKEND=s3 requires boto3. Install backend/requirements-optional.txt.") from exc
            self._s3 = boto3.client(
                "s3",
                endpoint_url=settings.s3_endpoint_url or None,
                aws_access_key_id=settings.s3_access_key_id or None,
                aws_secret_access_key=settings.s3_secret_access_key or None,
                region_name=settings.s3_region,
            )
            self._bucket = settings.s3_bucket
            if not self._bucket:
                raise RuntimeError("S3_BUCKET must be set when STORAGE_BACKEND=s3")
        else:
            self._s3 = None

    # Keys look like "uploads/<user>/<dataset>/<file>" or "artifacts/<...>".
    def _local_path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        root = self.root.resolve()
        if root not in path.parents and path != root:
            raise ValueError("Invalid storage key")
        return path

    def save_bytes(self, key: str, data: bytes) -> str:
        if self._s3 is not None:  # pragma: no cover - requires S3
            self._s3.put_object(Bucket=self._bucket, Key=key, Body=data)
            return key
        path = self._local_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return key

    def local_copy_path(self, key: str) -> Path:
        """Return a local path for processing. For S3 this downloads to the temp folder."""
        if self._s3 is not None:  # pragma: no cover - requires S3
            target = Path(settings.tmp_dir) / Path(key).name
            target.parent.mkdir(parents=True, exist_ok=True)
            self._s3.download_file(self._bucket, key, str(target))
            return target
        return self._local_path(key)

    def save_directory(self, prefix_key: str, source_dir: str | Path) -> str:
        """Persist a directory of artifacts (Parquet parts)."""
        source = Path(source_dir)
        if self._s3 is not None:  # pragma: no cover - requires S3
            for file in source.rglob("*"):
                if file.is_file():
                    rel = file.relative_to(source).as_posix()
                    self._s3.upload_file(str(file), self._bucket, f"{prefix_key}/{rel}")
            return prefix_key
        target = self._local_path(prefix_key)
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, target)
        return prefix_key

    def save_file(self, key: str, source_file: str | Path) -> str:
        """Persist one local file under a storage key."""
        source = Path(source_file)
        if self._s3 is not None:  # pragma: no cover - requires S3
            self._s3.upload_file(str(source), self._bucket, key)
            return key
        target = self._local_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        return key

    def copy_to_local(self, key: str, target_file: str | Path) -> Path:
        target = Path(target_file)
        target.parent.mkdir(parents=True, exist_ok=True)
        if self._s3 is not None:  # pragma: no cover - requires S3
            self._s3.download_file(self._bucket, key, str(target))
            return target
        shutil.copy2(self._local_path(key), target)
        return target

    def delete_prefix(self, prefix_key: str) -> None:
        if not prefix_key:
            return
        if self._s3 is not None:  # pragma: no cover - requires S3
            paginator = self._s3.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix_key.rstrip("/") + "/"):
                keys = [{"Key": item["Key"]} for item in page.get("Contents", [])]
                if keys:
                    self._s3.delete_objects(Bucket=self._bucket, Delete={"Objects": keys})
            return
        path = self._local_path(prefix_key)
        if path.is_dir():
            # On Windows a file can stay locked until failed parsers are garbage-collected. Collect, retry and clear read-only flags.
            gc.collect()
            for attempt in range(6):
                try:
                    shutil.rmtree(path)
                    return
                except FileNotFoundError:
                    return
                except OSError:
                    def _on_error(func, failed_path, _exc_info):
                        try:
                            os.chmod(failed_path, stat.S_IWRITE)
                            func(failed_path)
                        except OSError:
                            pass

                    shutil.rmtree(path, onerror=_on_error)
                    if not path.exists():
                        return
                    time.sleep(0.08 * (attempt + 1))
        elif path.exists():
            for _ in range(4):
                try:
                    path.unlink(missing_ok=True)
                    return
                except OSError:
                    time.sleep(0.08)
            path.unlink(missing_ok=True)

    def exists(self, key: str) -> bool:
        if not key:
            return False
        if self._s3 is not None:  # pragma: no cover - requires S3
            try:
                self._s3.head_object(Bucket=self._bucket, Key=key)
                return True
            except Exception:
                return False
        return self._local_path(key).exists()


storage = Storage()
