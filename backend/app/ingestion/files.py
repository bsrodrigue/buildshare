from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from app.libs.storage import StorageBackend


@contextmanager
def staged_apk(storage: StorageBackend, key: str) -> Iterator[Path]:
    with TemporaryDirectory() as folder:
        path = Path(folder) / "build.apk"
        storage.download_file(key, str(path))
        yield path
