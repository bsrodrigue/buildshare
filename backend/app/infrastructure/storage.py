from __future__ import annotations

import logging
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, BinaryIO, cast

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.config import settings
from app.libs.storage import StorageBackend

logger = logging.getLogger(__name__)


class S3StorageBackend:
    def __init__(self) -> None:
        self.access_key_id: str = settings.R2_ACCESS_KEY_ID
        self.secret_access_key: str = settings.R2_SECRET_ACCESS_KEY
        self.bucket_name: str = settings.R2_BUCKET_NAME
        self.endpoint_url: str = settings.R2_ENDPOINT_URL

    def _client(self) -> Any:
        return boto3.client(
            "s3",
            endpoint_url=self.endpoint_url,
            aws_access_key_id=self.access_key_id,
            aws_secret_access_key=self.secret_access_key,
            config=Config(
                signature_version="s3v4",
                connect_timeout=5,
                read_timeout=60,
                retries={"mode": "standard", "total_max_attempts": 3},
            ),
            region_name="auto",
        )

    def presigned_upload_url(self, key: str, expires: int = 3600) -> str:
        client = self._client()
        url = client.generate_presigned_url(
            ClientMethod="put_object",
            Params={"Bucket": self.bucket_name, "Key": key},
            ExpiresIn=expires,
        )
        return str(url)

    def presigned_download_url(self, key: str, expires: int = 3600) -> str:
        client = self._client()
        url = client.generate_presigned_url(
            ClientMethod="get_object",
            Params={"Bucket": self.bucket_name, "Key": key},
            ExpiresIn=expires,
        )
        return str(url)

    def download_file(self, key: str, local_path: str) -> None:
        client = self._client()
        try:
            client.download_file(self.bucket_name, key, local_path)
        except ClientError as exc:
            if exc.response["Error"]["Code"] in {"NoSuchKey", "404"}:
                raise FileNotFoundError(key) from exc
            raise

    def upload(self, fileobj: BinaryIO, key: str) -> str:
        client = self._client()
        client.upload_fileobj(fileobj, self.bucket_name, key)
        return f"{self.endpoint_url}/{self.bucket_name}/{key}"

    def download(self, key: str) -> BinaryIO:
        client = self._client()
        try:
            return cast(BinaryIO, client.get_object(Bucket=self.bucket_name, Key=key)["Body"])
        except ClientError as exc:
            if exc.response["Error"]["Code"] in {"NoSuchKey", "404"}:
                raise FileNotFoundError(key) from exc
            raise

    def delete(self, key: str) -> None:
        client = self._client()
        client.delete_object(Bucket=self.bucket_name, Key=key)


class LocalStorageBackend:
    def __init__(self) -> None:
        self.base_path = Path(settings.STORAGE_LOCAL_PATH)
        self.base_path.mkdir(parents=True, exist_ok=True)

    def _resolve(self, key: str) -> Path:
        full_path = (self.base_path / key).resolve()
        if not full_path.is_relative_to(self.base_path.resolve()):
            raise ValueError(f"Invalid key: {key}")
        return full_path

    def upload(self, fileobj: BinaryIO, key: str) -> str:
        path = self._resolve(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as f:
            temp = Path(f.name)
            try:
                shutil.copyfileobj(fileobj, f)
                f.close()
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
        return str(path)

    def download(self, key: str) -> BinaryIO:
        path = self._resolve(key)
        return path.open("rb")

    def delete(self, key: str) -> None:
        path = self._resolve(key)
        path.unlink(missing_ok=True)

    def presigned_upload_url(self, key: str, expires: int = 3600) -> str | None:
        del key, expires
        return None

    def presigned_download_url(self, key: str, expires: int = 3600) -> str | None:
        del key, expires
        return None

    def download_file(self, key: str, local_path: str) -> None:
        path = self._resolve(key)
        shutil.copy2(path, local_path)


def get_storage_backend() -> StorageBackend:
    backend_type = settings.STORAGE_BACKEND
    if backend_type is None:
        backend_type = "s3" if settings.R2_ENDPOINT_URL else "local"
    if backend_type == "s3":
        if settings.R2_ENDPOINT_URL:
            return S3StorageBackend()
        raise ValueError("S3 storage requires R2_ENDPOINT_URL")
    if backend_type == "local":
        return LocalStorageBackend()
    raise ValueError(f"Unknown storage backend: {backend_type}")
