from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from app.distribution.metadata import AndroidMetadata
from app.ingestion.contracts import ApkParser
from app.libs.errors import AppError, ErrorCode
from app.libs.storage import StorageBackend


@contextmanager
def staged_apk(storage: StorageBackend, key: str) -> Iterator[Path]:
    with TemporaryDirectory() as folder:
        path = Path(folder) / "build.apk"
        try:
            storage.download_file(key, str(path))
        except FileNotFoundError as exc:
            raise AppError(
                "Upload missing. Select the APK again.", ErrorCode.RESOURCE_NOT_FOUND
            ) from exc
        yield path


def read_apk(parser: ApkParser, path: Path) -> AndroidMetadata:
    try:
        return parser.parse_metadata(path)
    except ValueError as exc:
        raise AppError(
            "Cannot read the APK. Check the archive, manifest and signing certificate.",
            ErrorCode.INVALID_BINARY_FORMAT,
        ) from exc
