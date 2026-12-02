from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_workspace_id
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.services.cost_guard import get_usage_summary, list_available_models

router = APIRouter(prefix="/api", tags=["usage"])


@router.get("/models")
def get_models() -> dict[str, object]:
    """Lista os modelos Gemini disponíveis com preços de referência."""
    return {"models": list_available_models()}


@router.get("/usage/summary")
async def usage_summary(
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Retorna o gasto diário/total do workspace e a quebra por bot."""
    return await get_usage_summary(db, settings, workspace_id)
