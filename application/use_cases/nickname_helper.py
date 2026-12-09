"""Generación de nickname único comprobando disponibilidad en el repositorio."""

from __future__ import annotations

import uuid

from domain.ports.user_repository import UserRepository
from domain.services.nickname import candidate_nicknames, normalize


async def generate_unique_nickname(
    users: UserRepository,
    *,
    name: str | None,
    exclude_user_id: uuid.UUID | None = None,
) -> tuple[str, str]:
    """Devuelve `(nickname, nickname_norm)` garantizando que no exista en BD."""
    for candidate in candidate_nicknames(name):
        norm = normalize(candidate)
        if not await users.nickname_norm_exists(norm, exclude_user_id=exclude_user_id):
            return candidate, norm
    raise RuntimeError("No se pudo generar un nickname único disponible")
