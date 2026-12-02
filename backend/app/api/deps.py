from fastapi import Header

from app.core.config import get_settings


def get_workspace_id(
    x_workspace_id: str | None = Header(default=None, alias="X-Workspace-Id"),
) -> str:
    """Resolve o escopo de workspace da requisição (padrão local: 'default')."""
    if x_workspace_id and x_workspace_id.strip():
        return x_workspace_id.strip()[:64]
    return get_settings().default_workspace_id
