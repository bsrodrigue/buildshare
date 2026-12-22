from app.libs.errors import AppError, ErrorCode


def authorize_removal(self_removal: bool, role: str | None) -> None:
    if self_removal and role == "ADMIN":
        raise AppError("L'administrateur ne peut pas quitter le projet sans nommer un remplaçant.")
    if not self_removal and role != "ADMIN":
        raise AppError(
            "Vous n'avez pas les droits pour révoquer cette adhésion.",
            ErrorCode.AUTH_INSUFFICIENT_PERMISSIONS,
        )
