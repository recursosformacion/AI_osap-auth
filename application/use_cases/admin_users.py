"""Casos de uso de administración de usuarios (solo rol admin)."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from application.audit import audit
from application.context import AuthContext
from application.identity_emails import nickname_assigned_email
from application.use_cases.nickname_helper import generate_unique_nickname
from application.use_cases.entity_helpers import membership_infos
from domain.entities.user import ALL_ROLES, User, UserStatus
from domain.exceptions import EmailTakenError, NicknameTakenError, UserNotFoundError
from domain.services.email_utils import normalize_email, validate_password
from domain.services.nickname import validate as validate_nickname
from domain.services.phone import normalize as normalize_phone

logger = logging.getLogger(__name__)


async def public_user(ctx: AuthContext, user: User) -> dict[str, Any]:
    email = ctx.email_protector.decrypt(user.email_cipher) if user.email_cipher else ""
    return {
        "user_id": str(user.id),
        "email": email,
        "name": user.name,
        "nickname": user.nickname,
        "phone": user.phone,
        "roles": user.roles,
        "email_verified": user.email_verified,
        "status": user.status.value,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "nickname_public_consent": user.nickname_public_consent,
        "news_opt_in": user.news_opt_in,
        "news_language": user.news_language,
        "news_languages": user.news_languages,
        "news_topics": user.news_topics,
        "memberships": await membership_infos(ctx, user),
    }


def _validate_roles(roles: list[str]) -> list[str]:
    roles = list(dict.fromkeys(roles))
    invalid = [r for r in roles if r not in ALL_ROLES]
    if invalid:
        raise ValueError(f"roles inválidos: {invalid}")
    return roles or ["user"]


class AdminListUsersUseCase:
    def __init__(self, ctx: AuthContext) -> None:
        self._ctx = ctx

    async def execute(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for user in await self._ctx.users.list_all():
            if user.status != UserStatus.DELETED:
                result.append(await public_user(self._ctx, user))
        return result


class AdminGetUserUseCase:
    def __init__(self, ctx: AuthContext) -> None:
        self._ctx = ctx

    async def execute(self, user_id: uuid.UUID) -> dict[str, Any]:
        user = await self._ctx.users.get_by_id(user_id)
        if user is None or user.status == UserStatus.DELETED:
            raise UserNotFoundError("usuario no encontrado")
        return await public_user(self._ctx, user)


class AdminCreateUserUseCase:
    def __init__(self, ctx: AuthContext) -> None:
        self._ctx = ctx

    async def execute(
        self, *, email: str, password: str, roles: list[str],
        actor: str, ip: str | None, user_agent: str | None,
        name: str | None = None,
    ) -> dict[str, Any]:
        validate_password(password)
        normalized = normalize_email(email)
        lookup = self._ctx.email_protector.lookup(normalized)
        if await self._ctx.users.exists(lookup):
            raise EmailTakenError("el email ya está en uso")

        roles = _validate_roles(roles)
        user = User(
            id=uuid.uuid4(),
            email_lookup=lookup,
            email_cipher=self._ctx.email_protector.encrypt(normalized),
            password_hash=self._ctx.password_hasher.hash(password),
            status=UserStatus.ACTIVE,
            roles=roles,
            key_version=self._ctx.settings.key_version,
            name=(name or "").strip() or None,
            email_verified_at=datetime.now(UTC),
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        await self._ctx.users.save(user)
        await audit(
            self._ctx, event_type="user.admin.created", actor=actor,
            subject=str(user.id), ip=ip, user_agent=user_agent, outcome="success",
            context={"roles": roles},
        )
        return await public_user(self._ctx, user)


class AdminUpdateUserUseCase:
    def __init__(self, ctx: AuthContext) -> None:
        self._ctx = ctx

    async def execute(
        self, *, user_id: uuid.UUID, name: str | None, roles: list[str] | None,
        status: str | None, actor: str, ip: str | None, user_agent: str | None,
        nickname: str | None = None, phone: str | None = None,
        news_opt_in: bool | None = None, news_language: str | None = None,
        news_languages: list[str] | None = None, news_topics: list[str] | None = None,
        auto_generate_nickname_if_missing: bool = False,
    ) -> dict[str, Any]:
        user = await self._ctx.users.get_by_id(user_id)
        if user is None or user.status == UserStatus.DELETED:
            raise UserNotFoundError("usuario no encontrado")

        previous_nickname = user.nickname
        if name is not None:
            user.name = name.strip() or None
        if phone is not None:
            cleaned_phone = phone.strip()
            user.phone = normalize_phone(cleaned_phone) if cleaned_phone else None
        if news_opt_in is not None:
            user.news_opt_in = bool(news_opt_in)
        if news_languages is not None:
            normalized = [
                str(language).strip().lower() for language in news_languages
                if str(language).strip()
            ][:7]
            user.news_languages = normalized or [user.news_language]
            user.news_language = user.news_languages[0]
        elif news_language is not None:
            user.news_language = news_language.strip().lower() or "es"
            user.news_languages = [user.news_language]
        if news_topics is not None:
            user.news_topics = [
                str(topic).strip() for topic in (news_topics or []) if str(topic).strip()
            ][:20]
        if nickname is not None:
            cleaned = nickname.strip()
            if not cleaned:
                if auto_generate_nickname_if_missing:
                    if not user.nickname:
                        generated, norm = await generate_unique_nickname(
                            self._ctx.users, name=user.name, exclude_user_id=user.id
                        )
                        user.nickname = generated
                        user.nickname_norm = norm
                else:
                    user.nickname = None
                    user.nickname_norm = None
            else:
                norm = validate_nickname(cleaned)
                if await self._ctx.users.nickname_norm_exists(norm, exclude_user_id=user.id):
                    raise NicknameTakenError("nickname no disponible")
                user.nickname = cleaned
                user.nickname_norm = norm
        elif auto_generate_nickname_if_missing and not user.nickname:
            generated, norm = await generate_unique_nickname(
                self._ctx.users, name=user.name, exclude_user_id=user.id
            )
            user.nickname = generated
            user.nickname_norm = norm
        if roles is not None:
            user.roles = _validate_roles(roles)
        if status is not None:
            user.status = UserStatus(status)
        user.touch()
        await self._ctx.users.save(user)
        if user.status in (UserStatus.DISABLED, UserStatus.DELETED):
            # Deshabilitar (o borrar lógicamente) debe cortar las sesiones activas.
            await self._ctx.sessions.revoke_all_for_user(user.id)
        await audit(
            self._ctx, event_type="role.changed", actor=actor,
            subject=str(user.id), ip=ip, user_agent=user_agent, outcome="success",
            context={"roles": user.roles, "status": user.status.value, "nickname": user.nickname},
        )
        if nickname is not None and user.nickname and user.nickname != previous_nickname:
            self._send_nickname_email(user, user.nickname)
        return await public_user(self._ctx, user)

    def _send_nickname_email(self, user: User, nickname: str) -> None:
        """Avisa al usuario de que le han nombrado; un fallo de correo no rompe el update."""
        email = self._ctx.email_protector.decrypt(user.email_cipher) if user.email_cipher else ""
        if not email:
            logger.warning("nombramiento: usuario %s sin email; no se envía aviso", user.id)
            return
        try:
            self._ctx.email_sender.send(
                nickname_assigned_email(
                    to=email,
                    nickname=nickname,
                )
            )
        except Exception as exc:  # noqa: BLE001 — el correo no debe impedir el update
            logger.warning("no se pudo enviar el email de nombramiento a %s: %s", user.id, exc)


class SetPublicConsentUseCase:
    """Autorización de cuenta para publicar el nickname (no por reconocimiento).

    La gestiona el propio usuario o un admin; queda **auditada por separado**.
    """

    def __init__(self, ctx: AuthContext) -> None:
        self._ctx = ctx

    async def execute(
        self, *, user_id: uuid.UUID, value: bool, actor: str, admin: bool,
        ip: str | None, user_agent: str | None,
    ) -> dict[str, Any]:
        user = await self._ctx.users.get_by_id(user_id)
        if user is None or user.status == UserStatus.DELETED:
            raise UserNotFoundError("usuario no encontrado")
        user.nickname_public_consent = bool(value)
        user.nickname_public_consent_at = datetime.now(UTC) if value else None
        user.touch()
        await self._ctx.users.save(user)
        await audit(
            self._ctx, event_type="user.public_consent.changed", actor=actor,
            subject=str(user.id), ip=ip, user_agent=user_agent, outcome="success",
            context={"value": bool(value), "by": "admin" if admin else "user"},
        )
        return await public_user(self._ctx, user)


class AdminDeleteUserUseCase:
    def __init__(self, ctx: AuthContext) -> None:
        self._ctx = ctx

    async def execute(
        self, *, user_id: uuid.UUID, actor: str, ip: str | None, user_agent: str | None
    ) -> None:
        user = await self._ctx.users.get_by_id(user_id)
        if user is None:
            return
        await self._ctx.sessions.revoke_all_for_user(user.id)
        await self._ctx.provider_accounts.delete_for_user(user.id)
        user.status = UserStatus.DELETED
        user.email_verified_at = None
        user.email_cipher = b""
        user.email_lookup = f"deleted-{user.id}"
        user.password_hash = ""
        user.touch()
        await self._ctx.users.save(user)
        deleted_at = datetime.now(UTC).isoformat()
        await audit(
            self._ctx, event_type="user.deleted", actor=actor,
            subject=str(user.id), ip=ip, user_agent=user_agent, outcome="success",
            context={"deleted_at": deleted_at},
        )
        await self._ctx.events.publish_user_deleted(user.id, deleted_at)


class UpdateNewsPreferencesUseCase:
    """Preferencias de noticias del propio usuario."""

    def __init__(self, ctx: AuthContext) -> None:
        self._ctx = ctx

    async def execute(
        self, *, user_id: uuid.UUID, news_opt_in: bool, news_language: str,
        news_languages: list[str] | None = None, news_topics: list[str] | None = None,
        ip: str | None, user_agent: str | None,
    ) -> dict[str, Any]:
        user = await self._ctx.users.get_by_id(user_id)
        if user is None or user.status == UserStatus.DELETED:
            raise UserNotFoundError("usuario no encontrado")
        user.news_opt_in = bool(news_opt_in)
        user.news_language = (news_language or "es").strip().lower()[:8]
        normalized_languages = [
            str(language).strip().lower() for language in (news_languages or [])
            if str(language).strip()
        ][:7]
        user.news_languages = normalized_languages or [user.news_language]
        user.news_language = user.news_languages[0]
        user.news_topics = [
            str(topic).strip() for topic in (news_topics or []) if str(topic).strip()
        ][:20]
        user.touch()
        await self._ctx.users.save(user)
        await audit(
            self._ctx, event_type="news.preferences_updated", actor=str(user.id),
            subject=str(user.id), ip=ip, user_agent=user_agent, outcome="success",
            context={"opt_in": user.news_opt_in, "language": user.news_language,
                     "topics": user.news_topics},
        )
        return await public_user(self._ctx, user)
