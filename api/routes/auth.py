"""Rutas de autenticación de usuario (register, login, sesiones, perfil)."""

from __future__ import annotations

import base64
import binascii
import hmac
import os
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from api.dependencies import (
    client_ip,
    client_user_agent,
    current_user,
    get_ctx,
    require_role,
)
from api.sso_cookie import (
    SSO_COOKIE_NAME,
    clear_sso_cookie,
    maybe_slide_sso_cookie,
    read_sso_session,
    set_sso_cookie,
)
from api.schemas import (
    AdminCreateUserRequest,
    AdminEntityCreate,
    AdminEntityInfo,
    AdminEntityUpdate,
    AdminManagerRequest,
    AdminMembershipCreate,
    AdminRepresentativeRequest,
    AdminUpdateUserRequest,
    ChangeEmailRequest,
    ChangePasswordRequest,
    ConfirmChangeEmailRequest,
    DecideEntityRequest,
    EntityListItem,
    EntityRequestInfo,
    LegalCurrentResponse,
    LoginRequest,
    LoginResponse,
    NewsPreferencesRequest,
    NotifyRecognitionRequest,
    OnboardingRequest,
    PublicConsentRequest,
    RefreshRequest,
    RegisterRequest,
    RegisterResponse,
    ResendVerificationRequest,
    SessionInfo,
    UpdateMeRequest,
    UpdateMyEntityRequest,
    UpdatePhoneRequest,
    UserAvatarRequest,
    UserMeResponse,
    VerifyEmailRequest,
)
from application.context import AuthContext
from application.use_cases.admin_entities import (
    admin_add_manager,
    admin_add_membership,
    admin_create_entity,
    admin_decide_membership,
    admin_delete_membership,
    admin_entity_infos,
    admin_remove_manager,
    admin_set_representative,
    admin_update_entity,
)
from application.use_cases.admin_users import (
    AdminCreateUserUseCase,
    AdminDeleteUserUseCase,
    AdminGetUserUseCase,
    AdminListUsersUseCase,
    AdminUpdateUserUseCase,
    SetPublicConsentUseCase,
    UpdateNewsPreferencesUseCase,
)
from application.use_cases.delete_account import DeleteAccountUseCase
from application.use_cases.entities import (
    DecideEntityRequestUseCase,
    ListEntitiesUseCase,
    ListMyEntityRequestsUseCase,
    UpdateMyEntityUseCase,
)
from application.use_cases.login import LoginUseCase
from application.use_cases.me import (
    ChangeEmailUseCase,
    ChangePasswordUseCase,
    ConfirmChangeEmailUseCase,
    GetMeUseCase,
    UpdateMyPhoneUseCase,
)
from application.use_cases.notify_recognition import NotifyRecognitionUseCase
from application.use_cases.onboarding import (
    CompleteOnboardingUseCase,
    GetLegalCurrentUseCase,
)
from application.use_cases.refresh import RefreshUseCase
from application.use_cases.register import RegisterUseCase
from application.use_cases.sessions import (
    ListSessionsUseCase,
    LogoutAllUseCase,
    LogoutUseCase,
    RevokeSessionUseCase,
)
from application.use_cases.verify_email import (
    ResendVerificationUseCase,
    VerifyEmailUseCase,
)
from domain.exceptions import UnauthorizedError

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/return-to/validate")
async def validate_return_to(
    return_to: str,
    ctx: AuthContext = Depends(get_ctx),
) -> dict[str, bool]:
    from domain.return_urls import is_allowed_return_url

    return {"allowed": is_allowed_return_url(return_to, ctx.settings.allowed_return_origins)}


@router.post("/register", response_model=RegisterResponse, status_code=201)
async def register(
    body: RegisterRequest,
    ctx: AuthContext = Depends(get_ctx),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> RegisterResponse:
    result = await RegisterUseCase(ctx).execute(
        email=body.email, password=body.password, name=body.name, ip=ip, user_agent=ua
    )
    # En producción el token se envía por email; solo en dev/test se devuelve para poder
    # probar el flujo (allowlist explícita: cualquier otro entorno no lo expone).
    include_token = ctx.settings.env in ("development", "test")
    return RegisterResponse(
        user_id=result.user_id,
        verification_token=result.verification_token if include_token else None,
        message="Si el email es nuevo, se ha enviado un enlace de verificación.",
    )


@router.post("/verify-email", status_code=200)
async def verify_email(
    body: VerifyEmailRequest,
    ctx: AuthContext = Depends(get_ctx),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> JSONResponse:
    await VerifyEmailUseCase(ctx).execute(token=body.token, ip=ip, user_agent=ua)
    return JSONResponse({"message": "email verificado"})


@router.post("/resend-verification", status_code=200)
async def resend_verification(
    body: ResendVerificationRequest,
    ctx: AuthContext = Depends(get_ctx),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> JSONResponse:
    await ResendVerificationUseCase(ctx).execute(email=body.email, ip=ip, user_agent=ua)
    return JSONResponse({"message": "si procede, se ha reenviado la verificación"})


@router.post("/login", response_model=LoginResponse)
async def login(
    body: LoginRequest,
    response: Response,
    ctx: AuthContext = Depends(get_ctx),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> LoginResponse:
    result = await LoginUseCase(ctx).execute(
        email=body.email,
        password=body.password,
        audience=body.audience,
        ip=ip,
        user_agent=ua,
    )
    claims = ctx.token_provider.verify_access_token(
        result.access_token,
        expected_audience=body.audience or ctx.settings.audience,
    )
    set_sso_cookie(
        response,
        ctx,
        user_id=uuid.UUID(result.user_id),
        session_id=uuid.UUID(str(claims["jti"])),
        roles=list(result.roles),
        email_verified=bool(result.email_verified),
    )
    return LoginResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        user_id=result.user_id,
        roles=result.roles,
        email_verified=result.email_verified,
    )


@router.post("/refresh", response_model=LoginResponse)
async def refresh(
    body: RefreshRequest,
    ctx: AuthContext = Depends(get_ctx),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> LoginResponse:
    result = await RefreshUseCase(ctx).execute(
        refresh_token=body.refresh_token,
        audience=body.audience,
        ip=ip,
        user_agent=ua,
    )
    claims = ctx.token_provider.verify_access_token(
        result.access_token,
        expected_audience=body.audience or ctx.settings.audience,
    )
    user = await ctx.users.get_by_id(uuid.UUID(claims["sub"]))
    if user is None:
        raise UnauthorizedError("usuario no encontrado")
    return LoginResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        user_id=str(user.id),
        roles=user.roles,
        email_verified=user.email_verified,
    )


@router.post("/logout", status_code=200)
async def logout(
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> JSONResponse:
    await LogoutUseCase(ctx).execute(
        session_id=uuid.UUID(user["jti"]),
        user_id=uuid.UUID(user["sub"]),
        ip=ip,
        user_agent=ua,
    )
    res = JSONResponse({"message": "sesión cerrada"})
    clear_sso_cookie(res, ctx)
    return res


@router.post("/logout-all", status_code=200)
async def logout_all(
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> JSONResponse:
    await LogoutAllUseCase(ctx).execute(user_id=uuid.UUID(user["sub"]), ip=ip, user_agent=ua)
    res = JSONResponse({"message": "todas las sesiones cerradas"})
    clear_sso_cookie(res, ctx)
    return res


@router.get("/session", status_code=200)
async def get_sso_session(
    request: Request,
    ctx: AuthContext = Depends(get_ctx),
) -> JSONResponse:
    """Comprueba y renueva (ventana deslizante 4h) la cookie HttpOnly `osap_sso`."""
    found = await read_sso_session(request, ctx)
    if found is None:
        res = JSONResponse({"authenticated": False})
        if request.cookies.get(SSO_COOKIE_NAME):
            clear_sso_cookie(res, ctx)
        return res
    user, claims = found
    me = await GetMeUseCase(ctx).execute(user_id=user.id)
    if me.get("onboarding_required"):
        return JSONResponse({"authenticated": False})
    res = JSONResponse(
        {
            "authenticated": True,
            "user_id": str(user.id),
            "name": me.get("name") or getattr(user, "name", None),
            "email": me.get("email"),
            "roles": list(me.get("roles") or getattr(user, "roles", [])),
        }
    )
    maybe_slide_sso_cookie(res, ctx, user=user, claims=claims)
    return res


@router.post("/sso/logout", status_code=200)
async def sso_logout(
    request: Request,
    ctx: AuthContext = Depends(get_ctx),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> JSONResponse:
    """Cierra la sesión SSO compartida usando la cookie HttpOnly (sin requerir Bearer)."""
    found = await read_sso_session(request, ctx)
    if found is not None:
        user, claims = found
        try:
            await LogoutUseCase(ctx).execute(
                session_id=uuid.UUID(str(claims["jti"])),
                user_id=user.id,
                ip=ip,
                user_agent=ua,
            )
        except Exception:
            pass
    res = JSONResponse({"message": "sesión SSO cerrada"})
    clear_sso_cookie(res, ctx)
    return res


@router.get("/sessions", response_model=list[SessionInfo])
async def list_sessions(
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
) -> list[SessionInfo]:
    rows = await ListSessionsUseCase(ctx).execute(user_id=uuid.UUID(user["sub"]))
    return [SessionInfo(**row) for row in rows]


@router.delete("/sessions/{session_id}", status_code=200)
async def revoke_session(
    session_id: str,
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> JSONResponse:
    await RevokeSessionUseCase(ctx).execute(
        session_id=uuid.UUID(session_id),
        user_id=uuid.UUID(user["sub"]),
        ip=ip,
        user_agent=ua,
    )
    return JSONResponse({"message": "sesión revocada"})


@router.get("/legal/current", response_model=LegalCurrentResponse)
async def legal_current(ctx: AuthContext = Depends(get_ctx)) -> LegalCurrentResponse:
    """Versión legal vigente + rutas de documentos (recurso público, sin sesión)."""
    return LegalCurrentResponse(**GetLegalCurrentUseCase(ctx).execute())


@router.post("/onboarding", response_model=UserMeResponse)
async def complete_onboarding(
    body: OnboardingRequest,
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> UserMeResponse:
    """Nickname (handle único) + aceptación de ToS y Privacidad, en una operación atómica."""
    result = await CompleteOnboardingUseCase(ctx).execute(
        user_id=uuid.UUID(user["sub"]),
        name=body.name,
        nickname=body.nickname,
        terms_version=body.terms_version,
        privacy_version=body.privacy_version,
        entity_id=body.entity_id,
        entity_name=body.entity_name,
        entity_kind=body.entity_kind,
        entity_email=body.entity_email,
        phone=body.phone,
        ip=ip,
        user_agent=ua,
    )
    return UserMeResponse(**result)


@router.get("/me", response_model=UserMeResponse)
async def me(
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
) -> UserMeResponse:
    return UserMeResponse(**await GetMeUseCase(ctx).execute(user_id=uuid.UUID(user["sub"])))


@router.patch("/me/avatar", response_model=UserMeResponse)
async def update_my_avatar(
    body: UserAvatarRequest,
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
) -> UserMeResponse:
    raw = body.data.strip()
    if raw and not raw.startswith("data:image/"):
        raise HTTPException(status_code=400, detail="formato de imagen no válido")
    try:
        b64 = raw.split(",", 1)[1] if "," in raw else ""
        content = base64.b64decode(b64, validate=True) if b64 else b""
    except (ValueError, binascii.Error):
        raise HTTPException(status_code=400, detail="imagen no válida") from None
    if content and len(content) > 2 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="la imagen supera 2 MB")
    await ctx.users.set_avatar(uuid.UUID(user["sub"]), raw or None)
    return UserMeResponse(**await GetMeUseCase(ctx).execute(user_id=uuid.UUID(user["sub"])))


@router.delete("/me/avatar", response_model=UserMeResponse)
async def delete_my_avatar(
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
) -> UserMeResponse:
    await ctx.users.set_avatar(uuid.UUID(user["sub"]), None)
    return UserMeResponse(**await GetMeUseCase(ctx).execute(user_id=uuid.UUID(user["sub"])))


@router.get("/users/{user_id}/avatar")
async def get_user_avatar(
    user_id: uuid.UUID,
    ctx: AuthContext = Depends(get_ctx),
) -> Response:
    data = await ctx.users.get_avatar(user_id)
    if not data or "," not in data:
        return Response(status_code=404)
    header, b64 = data.split(",", 1)
    try:
        content = base64.b64decode(b64, validate=True)
    except (ValueError, binascii.Error):
        return Response(status_code=404)
    media_type = header[5:].split(";", 1)[0] or "image/jpeg"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=300"},
    )


@router.put("/me/news", response_model=UserMeResponse)
async def update_my_news(
    body: NewsPreferencesRequest,
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> UserMeResponse:
    result = await UpdateNewsPreferencesUseCase(ctx).execute(
        user_id=uuid.UUID(user["sub"]), news_opt_in=body.news_opt_in,
        news_language=body.news_language, news_languages=body.news_languages,
        news_topics=body.news_topics,
        ip=ip, user_agent=ua,
    )
    return UserMeResponse(**result)


def _require_internal_token(token: str | None) -> None:
    expected = os.environ.get("OSAP_INTERNAL_SERVICE_TOKEN", "").strip()
    if not expected or not token or not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=403, detail="token interno inválido")


@router.get("/internal/news-subscribers")
async def internal_news_subscribers(
    ctx: AuthContext = Depends(get_ctx),
    x_osap_internal_token: str | None = Header(default=None),
) -> list[dict]:
    """Suscriptores con consentimiento explícito, para el cron de OSAP.

    No expone la lista completa ni permite administración: solo usuarios activos con
    `news_opt_in`. El token es de servicio y no sustituye la sesión del usuario.
    """
    _require_internal_token(x_osap_internal_token)
    users = await AdminListUsersUseCase(ctx).execute()
    return [
        {
            "user_id": user["user_id"],
            "email": user["email"],
            "name": user.get("name"),
            "news_language": user.get("news_language") or "es",
            "news_languages": user.get("news_languages") or [],
            "news_topics": user.get("news_topics") or [],
        }
        for user in users
        if user.get("news_opt_in") and user.get("status") == "active" and user.get("email")
    ]


@router.get("/entities",
    response_model=list[EntityListItem])
async def list_entities(
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
) -> list[EntityListItem]:
    """Entidades dadas de alta, para ofrecerlas en el alta y en la ficha del usuario."""
    return [
        EntityListItem(**row) for row in await ListEntitiesUseCase(ctx).execute()
    ]


@router.put("/me/entity", response_model=UserMeResponse)
async def update_my_entity(
    body: UpdateMyEntityRequest,
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> UserMeResponse:
    """El propio usuario cambia su entidad: representar una nueva, unirse a una o dejarla."""
    result = await UpdateMyEntityUseCase(ctx).execute(
        user_id=uuid.UUID(user["sub"]),
        action=body.action,
        entity_id=body.entity_id,
        entity_name=body.entity_name,
        entity_kind=body.entity_kind,
        entity_email=body.entity_email,
        ip=ip,
        user_agent=ua,
    )
    return UserMeResponse(**result)


@router.get("/me/entity-requests", response_model=list[EntityRequestInfo])
async def list_my_entity_requests(
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
) -> list[EntityRequestInfo]:
    """Solicitudes pendientes de las entidades que gestiona el usuario."""
    rows = await ListMyEntityRequestsUseCase(ctx).execute(manager_id=uuid.UUID(user["sub"]))
    return [EntityRequestInfo(**row) for row in rows]


@router.post("/me/entity-requests/{membership_id}/decision", status_code=200)
async def decide_entity_request(
    membership_id: str,
    body: DecideEntityRequest,
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> JSONResponse:
    """El gestor aprueba o rechaza una solicitud de incorporación (decisión independiente)."""
    result = await DecideEntityRequestUseCase(ctx).execute(
        manager_id=uuid.UUID(user["sub"]),
        membership_id=uuid.UUID(membership_id),
        action=body.action,
        ip=ip,
        user_agent=ua,
    )
    return JSONResponse(result)


@router.put("/me/public-consent", response_model=UserMeResponse)
async def set_my_public_consent(
    body: PublicConsentRequest,
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> UserMeResponse:
    """El propio usuario autoriza (o revoca) publicar su nickname."""
    result = await SetPublicConsentUseCase(ctx).execute(
        user_id=uuid.UUID(user["sub"]),
        value=body.value,
        actor=user["sub"],
        admin=False,
        ip=ip,
        user_agent=ua,
    )
    return UserMeResponse(**result)


@router.patch("/me", response_model=UserMeResponse)
async def update_me(
    body: UpdateMeRequest,
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> UserMeResponse:
    """Actualiza el NOMBRE y el NICKNAME del propio usuario (no permite tocar roles ni estado)."""
    result = await AdminUpdateUserUseCase(ctx).execute(
        user_id=uuid.UUID(user["sub"]),
        name=body.name,
        nickname=body.nickname,
        roles=None,
        status=None,
        actor=user["sub"],
        ip=ip,
        user_agent=ua,
        auto_generate_nickname_if_missing=True,
    )
    return UserMeResponse(**result)


@router.put("/me/phone", response_model=UserMeResponse)
async def update_my_phone(
    body: UpdatePhoneRequest,
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> UserMeResponse:
    """Añade, cambia o borra el teléfono voluntario del propio usuario (WhatsApp)."""
    result = await UpdateMyPhoneUseCase(ctx).execute(
        user_id=uuid.UUID(user["sub"]),
        phone=body.phone,
        ip=ip,
        user_agent=ua,
    )
    return UserMeResponse(**result)


@router.post("/me/password", status_code=200)
async def change_password(
    body: ChangePasswordRequest,
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> JSONResponse:
    await ChangePasswordUseCase(ctx).execute(
        user_id=uuid.UUID(user["sub"]),
        current_password=body.current_password,
        new_password=body.new_password,
        ip=ip,
        user_agent=ua,
    )
    return JSONResponse({"message": "contraseña actualizada"})


@router.post("/me/email", status_code=200)
async def change_email(
    body: ChangeEmailRequest,
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> JSONResponse:
    await ChangeEmailUseCase(ctx).execute(
        user_id=uuid.UUID(user["sub"]), new_email=body.email, ip=ip, user_agent=ua
    )
    return JSONResponse({"message": "se ha solicitado el cambio de email"})


@router.post("/change-email/confirm", status_code=200)
async def confirm_change_email(
    body: ConfirmChangeEmailRequest,
    ctx: AuthContext = Depends(get_ctx),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> JSONResponse:
    await ConfirmChangeEmailUseCase(ctx).execute(token=body.token, ip=ip, user_agent=ua)
    return JSONResponse({"message": "cambio de email confirmado"})


@router.delete("/me", status_code=200)
async def delete_account(
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(current_user),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> JSONResponse:
    await DeleteAccountUseCase(ctx).execute(user_id=uuid.UUID(user["sub"]), ip=ip, user_agent=ua)
    return JSONResponse({"message": "cuenta eliminada"})


@router.get("/admin/users", response_model=list[UserMeResponse])
async def admin_list_users(
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(require_role("admin")),
) -> list[UserMeResponse]:
    return [UserMeResponse(**r) for r in await AdminListUsersUseCase(ctx).execute()]


@router.get("/admin/users/{user_id}", response_model=UserMeResponse)
async def admin_get_user(
    user_id: str,
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(require_role("admin")),
) -> UserMeResponse:
    result = await AdminGetUserUseCase(ctx).execute(user_id=uuid.UUID(user_id))
    return UserMeResponse(**result)


@router.post("/admin/entities", response_model=AdminEntityInfo, status_code=201)
async def admin_create_entity_route(
    body: AdminEntityCreate,
    ctx: AuthContext = Depends(get_ctx),
    admin: dict = Depends(require_role("admin")),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> AdminEntityInfo:
    """Alta de entidad por el admin, con gestor inicial opcional."""
    result = await admin_create_entity(
        ctx,
        name=body.name,
        kind=body.kind,
        email=body.email,
        manager_user_id=body.manager_user_id,
        entity_id=body.entity_id,
        actor=admin["sub"],
        ip=ip,
        user_agent=ua,
    )
    return AdminEntityInfo(**result)


@router.patch("/admin/entities/{entity_id}", response_model=AdminEntityInfo)
async def admin_update_entity_route(
    entity_id: str,
    body: AdminEntityUpdate,
    ctx: AuthContext = Depends(get_ctx),
    admin: dict = Depends(require_role("admin")),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> AdminEntityInfo:
    """Edición de los datos de una entidad."""
    result = await admin_update_entity(
        ctx,
        entity_id=entity_id,
        name=body.name,
        kind=body.kind,
        email=body.email,
        actor=admin["sub"],
        ip=ip,
        user_agent=ua,
    )
    return AdminEntityInfo(**result)


@router.post("/admin/entities/{entity_id}/managers", response_model=AdminEntityInfo)
async def admin_add_entity_manager(
    entity_id: str,
    body: AdminManagerRequest,
    ctx: AuthContext = Depends(get_ctx),
    admin: dict = Depends(require_role("admin")),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> AdminEntityInfo:
    """Añade un gestor a la entidad."""
    result = await admin_add_manager(
        ctx,
        entity_id=entity_id,
        user_id=body.user_id,
        actor=admin["sub"],
        ip=ip,
        user_agent=ua,
    )
    return AdminEntityInfo(**result)


@router.delete(
    "/admin/entities/{entity_id}/managers/{user_id}", response_model=AdminEntityInfo
)
async def admin_remove_entity_manager(
    entity_id: str,
    user_id: str,
    ctx: AuthContext = Depends(get_ctx),
    admin: dict = Depends(require_role("admin")),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> AdminEntityInfo:
    """Quita un gestor; la entidad debe conservar al menos uno."""
    result = await admin_remove_manager(
        ctx,
        entity_id=entity_id,
        user_id=user_id,
        actor=admin["sub"],
        ip=ip,
        user_agent=ua,
    )
    return AdminEntityInfo(**result)


@router.get("/admin/entities", response_model=list[AdminEntityInfo])
async def admin_list_entities(
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(require_role("admin")),
) -> list[AdminEntityInfo]:
    """Entidades y representantes para el selector de administración."""
    return [AdminEntityInfo(**row) for row in await admin_entity_infos(ctx)]


@router.post("/admin/users/{user_id}/memberships", response_model=UserMeResponse)
async def admin_add_user_membership(
    user_id: str,
    body: AdminMembershipCreate,
    ctx: AuthContext = Depends(get_ctx),
    admin: dict = Depends(require_role("admin")),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> UserMeResponse:
    """Añade o cambia la pertenencia de un usuario a una entidad (admin)."""
    result = await admin_add_membership(
        ctx,
        user_id=user_id,
        entity_id=body.entity_id,
        status=body.status,
        representative=body.representative,
        manager=body.manager,
        actor=admin["sub"],
        ip=ip,
        user_agent=ua,
    )
    return UserMeResponse(**result)


@router.post(
    "/admin/users/{user_id}/memberships/{membership_id}/decision",
    response_model=UserMeResponse,
)
async def admin_decide_user_membership(
    user_id: str,
    membership_id: str,
    body: DecideEntityRequest,
    ctx: AuthContext = Depends(get_ctx),
    admin: dict = Depends(require_role("admin")),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> UserMeResponse:
    """El admin aprueba o rechaza una solicitud de incorporación."""
    result = await admin_decide_membership(
        ctx,
        user_id=user_id,
        membership_id=membership_id,
        action=body.action,
        actor=admin["sub"],
        ip=ip,
        user_agent=ua,
    )
    return UserMeResponse(**result)


@router.delete(
    "/admin/users/{user_id}/memberships/{membership_id}", response_model=UserMeResponse
)
async def admin_delete_user_membership(
    user_id: str,
    membership_id: str,
    ctx: AuthContext = Depends(get_ctx),
    admin: dict = Depends(require_role("admin")),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> UserMeResponse:
    """El admin quita una pertenencia (no la del representante vigente)."""
    result = await admin_delete_membership(
        ctx,
        user_id=user_id,
        membership_id=membership_id,
        actor=admin["sub"],
        ip=ip,
        user_agent=ua,
    )
    return UserMeResponse(**result)


@router.post("/admin/entities/{entity_id}/representative", response_model=UserMeResponse)
async def admin_set_entity_representative(
    entity_id: str,
    body: AdminRepresentativeRequest,
    ctx: AuthContext = Depends(get_ctx),
    admin: dict = Depends(require_role("admin")),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> UserMeResponse:
    """Transfiere la representación de una entidad a otro usuario."""
    result = await admin_set_representative(
        ctx,
        entity_id=entity_id,
        user_id=body.user_id,
        actor=admin["sub"],
        ip=ip,
        user_agent=ua,
    )
    return UserMeResponse(**result)


@router.put("/admin/users/{user_id}/public-consent", response_model=UserMeResponse)
async def admin_set_public_consent(
    user_id: str,
    body: PublicConsentRequest,
    ctx: AuthContext = Depends(get_ctx),
    admin: dict = Depends(require_role("admin")),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> UserMeResponse:
    """Un admin activa/desactiva la autorización pública del usuario (operación auditada)."""
    result = await SetPublicConsentUseCase(ctx).execute(
        user_id=uuid.UUID(user_id),
        value=body.value,
        actor=admin["sub"],
        admin=True,
        ip=ip,
        user_agent=ua,
    )
    return UserMeResponse(**result)


@router.post("/admin/users", response_model=UserMeResponse, status_code=201)
async def admin_create_user(
    body: AdminCreateUserRequest,
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(require_role("admin")),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> UserMeResponse:
    result = await AdminCreateUserUseCase(ctx).execute(
        email=body.email, password=body.password, name=body.name, roles=body.roles,
        actor=user["sub"], ip=ip, user_agent=ua,
    )
    return UserMeResponse(**result)


@router.patch("/admin/users/{user_id}", response_model=UserMeResponse)
async def admin_update_user(
    user_id: str,
    body: AdminUpdateUserRequest,
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(require_role("admin")),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> UserMeResponse:
    result = await AdminUpdateUserUseCase(ctx).execute(
        user_id=uuid.UUID(user_id), name=body.name, nickname=body.nickname,
        phone=body.phone, roles=body.roles, status=body.status,
        news_opt_in=body.news_opt_in, news_language=body.news_language,
        news_languages=body.news_languages, news_topics=body.news_topics,
        actor=user["sub"], ip=ip, user_agent=ua,
    )
    return UserMeResponse(**result)


@router.post("/admin/users/{user_id}/recognition-notification", status_code=200)
async def admin_notify_recognition(
    user_id: str,
    body: NotifyRecognitionRequest,
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(require_role("admin")),
) -> JSONResponse:
    await NotifyRecognitionUseCase(ctx).execute(
        user_id=uuid.UUID(user_id),
        recognition_type=body.recognition_type,
        action=body.action,
        project=body.project,
    )
    return JSONResponse(status_code=200, content={"status": "ok"})


@router.delete("/admin/users/{user_id}", status_code=200)
async def admin_delete_user(
    user_id: str,
    ctx: AuthContext = Depends(get_ctx),
    user: dict = Depends(require_role("admin")),
    ip: str | None = Depends(client_ip),
    ua: str | None = Depends(client_user_agent),
) -> JSONResponse:
    await AdminDeleteUserUseCase(ctx).execute(
        user_id=uuid.UUID(user_id), actor=user["sub"], ip=ip, user_agent=ua
    )
    return JSONResponse({"message": "usuario eliminado"})
