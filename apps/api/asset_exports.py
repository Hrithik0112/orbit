from typing import Annotated
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, HTTPException, Path, Response
from orbit.asset_exports import materialize
from orbit.db.models import Asset, AssetVersion
from sqlalchemy import select

from apps.api.generation import revision_response
from apps.api.workspace import Db, Scope, scoped_record

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}")


@router.get(
    "/assets/{asset_id}/versions/{number}/export",
    response_class=Response,
    responses={200: {"content": {"application/json": {}}}},
)
def export_asset(
    asset_id: UUID, number: Annotated[int, Path(ge=1)], db: Db, member: Scope
) -> Response:
    asset = scoped_record(db, Asset, member, asset_id)
    revision = db.scalar(
        select(AssetVersion).where(
            AssetVersion.workspace_id == member.workspace_id,
            AssetVersion.asset_id == asset.id,
            AssetVersion.number == number,
        )
    )
    if revision is None:
        raise HTTPException(404, "Asset revision not found.")
    workspace_id = member.workspace_id
    canonical = revision_response(revision).model_dump_json().encode()
    db.rollback()
    try:
        content = materialize(workspace_id, asset_id, number, canonical)
    except (BotoCoreError, ClientError, OSError, ValueError) as exc:
        raise HTTPException(503, "Asset export is currently unavailable.") from exc
    return Response(
        content,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="orbit-{asset_id}-v{number}.json"',
            "Cache-Control": "private, no-store",
        },
    )
