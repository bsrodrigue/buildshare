import io
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError
from sqlalchemy import create_engine, inspect

from app.database import Base, init_db
from app.infrastructure.storage import LocalStorageBackend, S3StorageBackend
from app.ingestion.files import staged_apk


def test_migration_on_empty_database(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'migrations.db'}"
    monkeypatch.setattr("app.config.settings.DATABASE_URL", url)
    init_db()
    init_db()
    engine = create_engine(url)
    with engine.connect() as conn:
        db = inspect(conn)
        for table in Base.metadata.sorted_tables:
            assert {c.name for c in table.columns} == {
                c["name"] for c in db.get_columns(table.name)
            }
    engine.dispose()


def test_local_storage_is_confined_and_cleans_up(tmp_path):
    storage = LocalStorageBackend()
    with pytest.raises(ValueError):
        storage.upload(io.BytesIO(b"payload"), f"../{tmp_path.name}-other/file")
    storage.upload(io.BytesIO(b"build"), "uploads/test.apk")
    with staged_apk(storage, "uploads/test.apk") as path:
        assert path.read_bytes() == b"build"
    assert not path.exists()
    storage.delete("uploads/test.apk")
    with pytest.raises(FileNotFoundError):
        storage.download("uploads/test.apk")


def test_remote_storage_streams_and_translates_missing_objects(monkeypatch):
    storage = S3StorageBackend()
    client = Mock()
    monkeypatch.setattr(storage, "_client", lambda: client)
    stream = io.BytesIO(b"build")
    client.get_object.return_value = {"Body": stream}
    assert storage.download("key") is stream
    for code, exc in [("NoSuchKey", FileNotFoundError), ("AccessDenied", ClientError)]:
        client.get_object.side_effect = ClientError({"Error": {"Code": code}}, "GetObject")
        with pytest.raises(exc):
            storage.download("key")
