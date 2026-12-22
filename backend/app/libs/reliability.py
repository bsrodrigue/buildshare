from botocore.exceptions import (
    ClientError,
    HTTPClientError,
)
from botocore.exceptions import (
    ConnectionError as StorageConnectionError,
)
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeout

from app.libs.errors import AppError, ErrorCode


class RetryableError(AppError):
    def __init__(self, message: str = "Temporary service failure. Please retry.") -> None:
        super().__init__(message, ErrorCode.UNAVAILABLE)


def transient(exc: Exception) -> bool:
    if isinstance(exc, DBAPIError):
        return bool(
            exc.connection_invalidated
            or getattr(exc.orig, "sqlstate", None) in {"40001", "40P01", "55P03", "08006", "08001"}
            or getattr(exc.orig, "sqlite_errorcode", None) in {5, 6, 517}
        )
    if isinstance(exc, ClientError):
        return exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") in (
            408,
            429,
            500,
            502,
            503,
            504,
        )
    return isinstance(
        exc,
        (
            RetryableError,
            TimeoutError,
            ConnectionError,
            PoolTimeout,
            StorageConnectionError,
            HTTPClientError,
        ),
    )
