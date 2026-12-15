"""Cookie HttpOnly compartida entre *.openmusicrepository.com (SSO deslizante de 4 horas).

- Nombre: `osap_sso`
- Caducidad por inactividad: 4 horas (14400 s), tanto en Max-Age de la cookie como en el
  claim `exp` del JWT firmado con RS256 (audience `osap-sso`). Se renueva automáticamente
  al detectar actividad (ventana deslizante cada ≥15 min).
- Revocable de inmediato: `read_sso_session` comprueba en BD que la sesión (`jti`) no esté
  revocada y que el usuario siga activo. Al cerrar sesión se revoca en BD y se borra la cookie.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from fastapi import Request, Response

from application.context import AuthContext
from domain.entities.user import User

SSO_COOKIE_NAME = "osap_sso"
SSO_COOKIE_TTL_SECONDS = 4 * 3600  # 4 horas de inactividad (ventana deslizante)
SSO_COOKIE_SLIDE_AFTER_SECONDS = 15 * 60  # Renovar si han pasado >= 15 min
SSO_AUDIENCE = "osap-sso"


def _cookie_domain(ctx: AuthContext) -> str | None:
    host = (urlparse(ctx.settings.public_base_url).hostname or "").lower()
    if host == "openmusicrepository.com" or host.endswith(".openmusicrepository.com"):
        return ".openmusicrepository.com"
    return None


def _cookie_secure(ctx: AuthContext) -> bool:
    return ctx.settings.public_base_url.lower().startswith("https://")


def set_sso_cookie(
    response: Response,
    ctx: AuthContext,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    roles: list[str],
    email_verified: bool,
) -> None:
    token = ctx.token_provider.issue_access_token(
        user_id=user_id,
        session_id=session_id,
        roles=roles,
        email_verified=email_verified,
        scope="sso",
        ttl_seconds=SSO_COOKIE_TTL_SECONDS,
        audience=SSO_AUDIENCE,
    )
    response.set_cookie(
        key=SSO_COOKIE_NAME,
        value=token,
        max_age=SSO_COOKIE_TTL_SECONDS,
        httponly=True,
        secure=_cookie_secure(ctx),
        samesite="lax",
        path="/",
        domain=_cookie_domain(ctx),
    )


def maybe_slide_sso_cookie(
    response: Response,
    ctx: AuthContext,
    *,
    user: User,
    claims: dict[str, Any],
) -> bool:
    """Extiende la cookie `osap_sso` otras 4h si han pasado ≥15 min desde su emisión."""
    try:
        exp = float(claims.get("exp") or 0)
        session_id = uuid.UUID(str(claims["jti"]))
    except Exception:
        return False
    remaining = exp - datetime.now(UTC).timestamp()
    if remaining > SSO_COOKIE_TTL_SECONDS - SSO_COOKIE_SLIDE_AFTER_SECONDS:
        return False
    set_sso_cookie(
        response,
        ctx,
        user_id=user.id,
        session_id=session_id,
        roles=list(user.roles),
        email_verified=bool(user.email_verified),
    )
    return True


def clear_sso_cookie(response: Response, ctx: AuthContext) -> None:
    response.delete_cookie(
        key=SSO_COOKIE_NAME,
        path="/",
        domain=_cookie_domain(ctx),
        secure=_cookie_secure(ctx),
        httponly=True,
        samesite="lax",
    )


async def read_sso_session(request: Request, ctx: AuthContext) -> tuple[User, dict[str, Any]] | None:
    raw = request.cookies.get(SSO_COOKIE_NAME)
    if not raw:
        return None
    try:
        claims = ctx.token_provider.verify_access_token(raw, expected_audience=SSO_AUDIENCE)
        user_id = uuid.UUID(str(claims["sub"]))
        session_id = uuid.UUID(str(claims["jti"]))
    except Exception:
        return None
    session = await ctx.sessions.get_by_id(session_id)
    if session is None or session.revoked_at is not None:
        return None
    now = datetime.now(UTC)
    expires = session.refresh_expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    if expires <= now:
        return None
    user = await ctx.users.get_by_id(user_id)
    if user is None or str(user.status) != "active":
        return None
    return user, claims
