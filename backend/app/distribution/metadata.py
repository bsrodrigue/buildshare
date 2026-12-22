from dataclasses import dataclass


@dataclass
class AndroidMetadata:
    package_name: str
    version_code: int
    version_name: str
    app_label: str
    signature_hash: str | None
    is_debuggable: bool
    architecture: str
    file_hash: str
    file_size: int
