from dataclasses import dataclass

from app.libs.errors import AppError


@dataclass(frozen=True)
class Candidates:
    matching: int | None
    siblings: tuple[int, ...]

    @classmethod
    def compare(cls, signatures: dict[int, str | None], incoming: str | None) -> "Candidates":
        matching = next((key for key, value in signatures.items() if value == incoming), None)
        return cls(matching, tuple(key for key in signatures if key != matching))

    @property
    def conflict(self) -> bool:
        return self.matching is None and bool(self.siblings)

    def resolve(self, action: str | None, target: int | None) -> int | None:
        if self.conflict:
            if action == "override" and target in self.siblings:
                return target
            if action == "create_sibling":
                return None
            raise AppError("Choose an application from the same project and package.")
        if action not in (None, "create_app", "create_new_app"):
            raise AppError("Application changed. Analyze the APK again.")
        return self.matching


def has_build(hashes: list[str], file_hash: str) -> bool:
    return file_hash in hashes
