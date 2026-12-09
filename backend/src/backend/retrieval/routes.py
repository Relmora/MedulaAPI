from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from backend.auth.dependencies import get_current_user
from backend.auth.sessions import require_trusted_origin
from backend.database import get_db_session
from backend.models import User
from backend.retrieval import service
from backend.retrieval.schemas import (
    ContextRequest,
    ContextResponse,
    SearchRequest,
    SearchResponse,
)

router = APIRouter(
    prefix="/workspaces/{workspace_id}/knowledge-bases/{knowledge_base_id}",
    tags=["Retrieval"],
)


@router.post(
    "/search",
    response_model=SearchResponse,
    dependencies=[Depends(require_trusted_origin)],
)
def search(
    workspace_id: UUID,
    knowledge_base_id: UUID,
    payload: SearchRequest,
    response: Response,
    db: Annotated[Session, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> SearchResponse:
    """Search READY documents using lexical, dense, or hybrid ranking, with chunk citations."""
    response.headers["Cache-Control"] = "no-store"
    return service.search(db, user, workspace_id, knowledge_base_id, payload)


@router.post(
    "/context",
    response_model=ContextResponse,
    dependencies=[Depends(require_trusted_origin)],
)
def get_context(
    workspace_id: UUID,
    knowledge_base_id: UUID,
    payload: ContextRequest,
    response: Response,
    db: Annotated[Session, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> ContextResponse:
    """Return bounded passages and one-hop graph facts with chunk evidence."""
    response.headers["Cache-Control"] = "no-store"
    return service.retrieve_context(db, user, workspace_id, knowledge_base_id, payload)
