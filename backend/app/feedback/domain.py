from typing import Protocol

from app.libs.errors import AppError, ErrorCode


class BugReport(Protocol):
    status: str


class BugReportFlow:
    def __init__(self, bug: BugReport) -> None:
        self.bug = bug

    def publish(self) -> None:
        if self.bug.status != "DRAFT":
            raise AppError("Only DRAFT bugs can be published.", ErrorCode.VALIDATION_ERROR)
        self.bug.status = "OPENED"

    def resolve(self) -> None:
        if self.bug.status not in ("OPENED", "REOPENED"):
            raise AppError(
                "Only OPENED or REOPENED bugs can be resolved.", ErrorCode.VALIDATION_ERROR
            )
        self.bug.status = "RESOLVED"

    def reopen(self) -> None:
        if self.bug.status != "RESOLVED":
            raise AppError("Only RESOLVED bugs can be reopened.", ErrorCode.VALIDATION_ERROR)
        self.bug.status = "REOPENED"
