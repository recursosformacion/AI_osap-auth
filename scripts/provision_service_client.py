"""Reconcilia un cliente M2M de servicio en osap-auth (dev o producción).

Resumen: lee del entorno el id, secreto, scopes y audiencias del cliente, valida la
base de datos configurada y guarda el estado deseado de forma idempotente. No escribe
nada sin `--apply`; en producción exige además `--allow-production`.

Variables:
    OSAP_SERVICE_CLIENT_ID       UUID del cliente (obligatorio)
    OSAP_SERVICE_CLIENT_SECRET   secreto en claro (obligatorio; se guarda hasheado)
    OSAP_SERVICE_SCOPES          scopes separados por comas (def. auth:read_public_names)
    OSAP_SERVICE_AUDIENCES       audiencias separadas por comas (def. osap-auth)

Uso:
    OSAP_SERVICE_CLIENT_ID=... OSAP_SERVICE_CLIENT_SECRET=... \
        python scripts/provision_service_client.py \
        --apply --confirm-database osap_auth --allow-production
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import uuid

from domain.entities.service_client import ServiceClient
from infrastructure.config import load_settings
from infrastructure.crypto.hmac_hasher import HmacTokenHasher
from infrastructure.db.connection import create_pool
from infrastructure.repositories.sql_service_client_repository import SqlServiceClientRepository


def _csv(name: str, default: str) -> list[str]:
    value = os.environ.get(name, default)
    items = [part.strip() for part in value.split(",") if part.strip()]
    if not items:
        raise RuntimeError(f"{name} no puede estar vacío")
    return items


def build_client(client_id: str, client_secret: str, pepper: str) -> ServiceClient:
    if not pepper:
        raise RuntimeError("Falta OSAP_AUTH_TOKEN_PEPPER")
    try:
        parsed_id = uuid.UUID(client_id)
    except (ValueError, AttributeError) as exc:
        raise RuntimeError("OSAP_SERVICE_CLIENT_ID debe contener un UUID válido") from exc
    if not client_secret or not client_secret.strip():
        raise RuntimeError("OSAP_SERVICE_CLIENT_SECRET es obligatorio")
    return ServiceClient(
        client_id=parsed_id,
        client_secret_hash=HmacTokenHasher(pepper).hash(client_secret),
        scopes=_csv("OSAP_SERVICE_SCOPES", "auth:read_public_names"),
        enabled=True,
        allowed_audiences=_csv("OSAP_SERVICE_AUDIENCES", "osap-auth"),
    )


async def provision(
    client_id: str,
    client_secret: str,
    expected_database: str,
    allow_production: bool,
) -> dict[str, str]:
    settings = load_settings()
    if settings.env.strip().lower() in {"prod", "production"} and not allow_production:
        raise RuntimeError("Bloqueado: usa --allow-production para Auth de producción")
    if settings.database.name != expected_database:
        raise RuntimeError(
            "La BD configurada no coincide con --confirm-database "
            f"(configurada={settings.database.name!r})"
        )
    client = build_client(client_id, client_secret, settings.crypto.token_hmac_pepper)
    pool = await create_pool(
        host=settings.database.host,
        port=settings.database.port,
        user=settings.database.user,
        password=settings.database.password,
        db=settings.database.name,
    )
    try:
        await SqlServiceClientRepository(pool).save(client)
    finally:
        pool.close()
        await pool.wait_closed()
    return {
        "client_id": str(client.client_id),
        "database": settings.database.name,
        "environment": settings.env,
        "scopes": ",".join(client.scopes),
        "audiences": ",".join(client.allowed_audiences),
        "result": "reconciled",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm-database")
    parser.add_argument("--allow-production", action="store_true")
    args = parser.parse_args()
    if not args.apply:
        print("DRY RUN: sin --apply no se conecta ni escribe nada.")
        return
    if not args.confirm_database:
        parser.error("--confirm-database es obligatorio con --apply")
    client_id = os.environ.get("OSAP_SERVICE_CLIENT_ID", "")
    client_secret = os.environ.get("OSAP_SERVICE_CLIENT_SECRET", "")
    result = asyncio.run(
        provision(client_id, client_secret, args.confirm_database, args.allow_production)
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
