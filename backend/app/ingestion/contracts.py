from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from uuid import UUID

from app.distribution.metadata import AndroidMetadata


@dataclass(kw_only=True)
class AppConflictInfo:
    app_id: int | None = None
    title: str = ""
    app_signature: str | None = None
    tag: str | None = None


@dataclass(kw_only=True)
class AnalysisResult:
    job_id: UUID
    package_name: str
    version_code: int
    version_name: str
    architecture: str
    hash: str
    signature: str | None
    is_debuggable: bool
    file_size: int

    app_id_exists: bool
    signature_matches: bool | None
    existing_app: AppConflictInfo | None = None
    sibling_apps: list[AppConflictInfo]

    version_code_exists: bool
    architecture_exists: bool
    hash_exists: bool

    decisions_needed: list[str]


class ApkParser(Protocol):
    def parse_metadata(self, path: Path) -> AndroidMetadata: ...
