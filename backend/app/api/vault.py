from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_workspace_id
from app.core.config import Settings, get_settings
from app.db.models import VaultSecret
from app.db.session import get_db
from app.schemas.phase5 import VaultSecretCreate, VaultSecretOut
from app.services.vault import build_secret_hint, encrypt_secret

router = APIRouter(prefix="/api/vault", tags=["vault"])


@router.get("/secrets", response_model=list[VaultSecretOut])
async def list_vault_secrets(
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> list[VaultSecret]:
    """Lista os segredos cadastrados no cofre (apenas metadados e dica mascarada — G13)."""
    stmt = (
        select(VaultSecret)
        .where(VaultSecret.workspace_id == workspace_id)
        .order_by(VaultSecret.name.asc())
    )
    return list((await db.execute(stmt)).scalars().all())


@router.post("/secrets", response_model=VaultSecretOut, status_code=status.HTTP_201_CREATED)
async def create_vault_secret(
    payload: VaultSecretCreate,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
    settings: Settings = Depends(get_settings),
) -> VaultSecret:
    name = payload.name.strip()
    existing_stmt = select(VaultSecret).where(
        VaultSecret.workspace_id == workspace_id,
        VaultSecret.name == name,
    )
    if (await db.execute(existing_stmt)).scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Já existe um segredo com o nome '{name}'.",
        )

    secret = VaultSecret(
        workspace_id=workspace_id,
        name=name,
        description=payload.description.strip(),
        encrypted_value=encrypt_secret(payload.value, settings),
        hint=build_secret_hint(payload.value),
    )
    db.add(secret)
    await db.commit()
    await db.refresh(secret)
    return secret


@router.delete("/secrets/{secret_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_vault_secret(
    secret_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> Response:
    stmt = select(VaultSecret).where(
        VaultSecret.id == secret_id,
        VaultSecret.workspace_id == workspace_id,
    )
    secret = (await db.execute(stmt)).scalar_one_or_none()
    if secret is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Segredo não encontrado.")
    await db.delete(secret)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
