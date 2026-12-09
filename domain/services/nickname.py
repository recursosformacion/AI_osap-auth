"""Reglas del `nickname` (handle único): normalización, formato y reservados.

`nickname` es un handle corto **distinto** de `name` (nombre visible). Se normaliza con
`trim` + NFKC + casefold para unicidad case-insensitive; el formato es ASCII:
`^[a-z][a-z0-9_-]{1,28}[a-z0-9]$` (3–30, empieza por letra, termina en letra/número).
"""

from __future__ import annotations

from collections.abc import Iterator
import re
import secrets
import unicodedata

from domain.exceptions import InvalidNicknameError

_NICKNAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,28}[a-z0-9]$")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_FALLBACK_BASE = "musico"
_MAX_BASE_LEN = 22

# Reservados: no asignables a usuarios (evita colisiones con rutas/roles/servicios).
RESERVED: frozenset[str] = frozenset(
    {
        "admin", "administrator", "root", "system", "support", "help", "api", "auth",
        "www", "web", "app", "osap", "openmusicrepository", "login", "logout", "register",
        "onboarding", "settings", "profile", "me", "user", "users", "account", "billing",
        "legal", "terms", "privacy", "collaborators", "composer", "composers", "works",
    }
)


def normalize(nickname: str) -> str:
    """Forma canónica para comparar/almacenar: `trim` + NFKC + casefold."""
    return unicodedata.normalize("NFKC", nickname.strip()).casefold()


def validate(nickname: str) -> str:
    """Valida y devuelve la forma normalizada. Lanza `InvalidNicknameError` (422) si no vale."""
    norm = normalize(nickname)
    if _NICKNAME_RE.fullmatch(norm) is None:
        raise InvalidNicknameError("nickname inválido")
    if norm in RESERVED:
        raise InvalidNicknameError("nickname reservado")
    return norm


def slug_from_name(name: str | None) -> str:
    """Deriva una base ASCII segura para generar nicknames a partir del nombre."""
    if not name:
        return _FALLBACK_BASE
    decomposed = unicodedata.normalize("NFKD", name.strip())
    ascii_text = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn").lower()
    handle = _NON_ALNUM_RE.sub("_", ascii_text).strip("_")
    # Debe empezar por letra ASCII.
    handle = re.sub(r"^[^a-z]+", "", handle)
    handle = handle[:_MAX_BASE_LEN].rstrip("_-")
    return handle or _FALLBACK_BASE


def candidate_nicknames(name: str | None) -> Iterator[str]:
    """Genera candidatos válidos de nickname a partir del nombre (base y base + número)."""
    base = slug_from_name(name)
    yielded_base = False
    if len(base) >= 3 and base not in RESERVED and _NICKNAME_RE.fullmatch(base) is not None:
        yielded_base = True
        yield base

    start = 2 if yielded_base else 1
    for n in range(start, start + 50):
        candidate = f"{base}{n}"
        if candidate not in RESERVED and _NICKNAME_RE.fullmatch(candidate) is not None:
            yield candidate

    for _ in range(50):
        candidate = f"{base}{secrets.randbelow(9000) + 1000}"
        if candidate not in RESERVED and _NICKNAME_RE.fullmatch(candidate) is not None:
            yield candidate

    for _ in range(20):
        candidate = f"u{secrets.token_hex(4)}"
        if _NICKNAME_RE.fullmatch(candidate) is not None:
            yield candidate
