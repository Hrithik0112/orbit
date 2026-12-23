from typing import Annotated
from uuid import UUID

from fastapi import APIRouter
from orbit.db.models import Product
from orbit.retrieval.search import Evidence, Method, retrieve
from orbit.review.state import lock_workspace
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from apps.api.workspace import Db, Scope, scoped_record

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}")


class SearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=500)]
    product_id: UUID | None = None
    method: Method = "hybrid"
    limit: Annotated[int, Field(ge=1, le=20)] = 8


@router.post("/retrieve")
def search(payload: SearchInput, db: Db, member: Scope) -> list[Evidence]:
    lock_workspace(db, member.workspace_id)
    if payload.product_id is not None:
        scoped_record(db, Product, member, payload.product_id)
    results = retrieve(
        db,
        member.workspace_id,
        payload.query,
        product_id=payload.product_id,
        method=payload.method,
        limit=payload.limit,
    )
    db.commit()
    return results
