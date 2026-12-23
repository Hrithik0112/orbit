import hashlib
import secrets
from collections.abc import Sequence
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from orbit.db.contacts import ImportReport, import_contacts
from orbit.db.demo import seed_demo
from orbit.db.models import (
    AuditEvent,
    Campaign,
    Claim,
    Contact,
    LocalUser,
    Membership,
    Persona,
    Product,
    Record,
    ScopedRecord,
    Workspace,
)
from orbit.db.session import get_session
from orbit.review.state import lock_workspace
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.schemas import (
    AuditResponse,
    CampaignInput,
    CampaignResponse,
    ClaimInput,
    ClaimResponse,
    Collection,
    ContactImport,
    ContactResponse,
    ContextInput,
    ContextResponse,
    WorkspaceCreate,
    WorkspaceCreated,
    WorkspaceEdit,
    WorkspaceResponse,
)

router = APIRouter(prefix="/api/v1")
Db = Annotated[Session, Depends(get_session)]
Bearer = Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]
Kind = Literal["products", "personas", "claims"]
CONTEXT: dict[Kind, type[ScopedRecord]] = {
    "products": Product,
    "personas": Persona,
    "claims": Claim,
}


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def owner(credentials: Bearer, db: Db) -> Membership:
    if credentials is None or len(credentials.credentials) != 43:
        raise HTTPException(401, "Enter a valid workspace access key.")
    membership = db.scalar(
        select(Membership).where(
            Membership.token_digest == digest(credentials.credentials), Membership.role == "owner"
        )
    )
    if membership is None:
        raise HTTPException(401, "Enter a valid workspace access key.")
    return membership


Owner = Annotated[Membership, Depends(owner)]


def scoped_owner(workspace_id: UUID, member: Owner) -> Membership:
    if workspace_id != member.workspace_id:
        raise HTTPException(404, "Workspace not found.")
    return member


Scope = Annotated[Membership, Depends(scoped_owner)]


def audit(
    db: Session,
    request: Request,
    member: Membership,
    action: str,
    resource: UUID,
    version: int | None = None,
    result: str = "success",
) -> None:
    db.add(
        AuditEvent(
            workspace_id=member.workspace_id,
            actor_id=member.user_id,
            action=action,
            resource_id=resource,
            version=version,
            trace_id=request.state.trace_id,
            result=result,
        )
    )


def data(record: Record) -> dict[str, Any]:
    # These objects are public workspace records. Memberships and users are never passed here.
    return {key: value for key, value in vars(record).items() if not key.startswith("_")}


def page(
    db: Session, model: type[ScopedRecord], member: Membership, limit: int, offset: int
) -> dict[str, Any]:
    match = model.workspace_id == member.workspace_id
    rows: Sequence[ScopedRecord] = db.scalars(
        select(model)
        .where(match)
        .order_by(model.created_at.desc(), model.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return {
        "items": [data(row) for row in rows],
        "total": db.scalar(select(func.count()).select_from(model).where(match)),
    }


def scoped_record[T: ScopedRecord](
    db: Session, model: type[T], member: Membership, resource_id: UUID, *, lock: bool = False
) -> T:
    query = select(model).where(model.workspace_id == member.workspace_id, model.id == resource_id)
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise HTTPException(404, "Record not found.")
    return row


@router.post("/workspaces", status_code=201, response_model=WorkspaceCreated)
def create_workspace(payload: WorkspaceCreate, request: Request, db: Db) -> dict[str, Any]:
    workspace = Workspace(name=payload.name, brand_rules="")
    user = LocalUser(name=payload.owner_name)
    db.add_all([workspace, user])
    db.flush()
    key = secrets.token_urlsafe(32)
    member = Membership(workspace_id=workspace.id, user_id=user.id, token_digest=digest(key))
    db.add(member)
    audit(db, request, member, "workspace.created", workspace.id)
    if payload.demo:
        seed_demo(db, workspace)
        audit(db, request, member, "workspace.demo_seeded", workspace.id)
    db.commit()
    db.refresh(workspace)
    return {"workspace": data(workspace), "access_key": key}


@router.get("/workspaces/current", response_model=WorkspaceResponse)
def current_workspace(db: Db, member: Owner) -> dict[str, Any]:
    workspace = db.get(Workspace, member.workspace_id)
    assert workspace is not None
    return data(workspace)


@router.patch("/workspaces/{workspace_id}", response_model=WorkspaceResponse)
def edit_workspace(
    payload: WorkspaceEdit,
    request: Request,
    db: Db,
    member: Scope,
) -> dict[str, Any]:
    workspace = lock_workspace(db, member.workspace_id)
    workspace.name = payload.name
    if workspace.brand_rules != payload.brand_rules:
        workspace.policy_revision += 1
        workspace.brand_rules = payload.brand_rules
    audit(db, request, member, "workspace.updated", workspace.id)
    db.commit()
    db.refresh(workspace)
    return data(workspace)


@router.get("/workspaces/{workspace_id}/contacts", response_model=Collection[ContactResponse])
def contacts(db: Db, member: Scope, limit: Limit = 25, offset: Offset = 0) -> dict[str, Any]:
    return page(db, Contact, member, limit, offset)


@router.post("/workspaces/{workspace_id}/contacts/import")
def upload_contacts(
    payload: ContactImport, request: Request, db: Db, member: Scope
) -> ImportReport:
    workspace = db.get(Workspace, member.workspace_id)
    assert workspace is not None
    try:
        report = import_contacts(db, workspace, payload.csv)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    result = (
        "partial"
        if report.errors and report.imported
        else "rejected"
        if report.errors
        else "success"
    )
    audit(db, request, member, "contacts.imported", workspace.id, result=result)
    db.commit()
    return report


@router.get("/workspaces/{workspace_id}/audit", response_model=Collection[AuditResponse])
def audit_events(db: Db, member: Scope, limit: Limit = 25, offset: Offset = 0) -> dict[str, Any]:
    return page(db, AuditEvent, member, limit, offset)


@router.get("/workspaces/{workspace_id}/campaigns", response_model=Collection[CampaignResponse])
def campaigns(db: Db, member: Scope, limit: Limit = 25, offset: Offset = 0) -> dict[str, Any]:
    return page(db, Campaign, member, limit, offset)


@router.post(
    "/workspaces/{workspace_id}/campaigns", status_code=201, response_model=CampaignResponse
)
def create_campaign(
    payload: CampaignInput, request: Request, db: Db, member: Scope
) -> dict[str, Any]:
    campaign = Campaign(workspace_id=member.workspace_id, **payload.model_dump())
    db.add(campaign)
    db.flush()
    audit(db, request, member, "campaign.created", campaign.id)
    db.commit()
    db.refresh(campaign)
    return data(campaign)


@router.get("/workspaces/{workspace_id}/campaigns/{campaign_id}", response_model=CampaignResponse)
def campaign_detail(campaign_id: UUID, db: Db, member: Scope) -> dict[str, Any]:
    return data(scoped_record(db, Campaign, member, campaign_id))


@router.get(
    "/workspaces/{workspace_id}/context/{kind}",
    response_model=Collection[ContextResponse | ClaimResponse],
)
def context_list(
    kind: Kind, db: Db, member: Scope, limit: Limit = 25, offset: Offset = 0
) -> dict[str, Any]:
    return page(db, CONTEXT[kind], member, limit, offset)


class ProductContext(ContextResponse):
    claims: Collection[ClaimResponse]


@router.get(
    "/workspaces/{workspace_id}/context/products/{product_id}", response_model=ProductContext
)
def product_context(
    product_id: UUID, db: Db, member: Scope, limit: Limit = 25, offset: Offset = 0
) -> dict[str, Any]:
    product = scoped_record(db, Product, member, product_id)
    scope = (
        Claim.workspace_id == member.workspace_id,
        Claim.product_id == product.id,
        Claim.active.is_(True),
    )
    claims = db.scalars(
        select(Claim)
        .where(*scope)
        .order_by(Claim.created_at.desc(), Claim.id)
        .limit(limit)
        .offset(offset)
    )
    return {
        **data(product),
        "claims": {
            "items": [data(claim) for claim in claims],
            "total": db.scalar(select(func.count()).select_from(Claim).where(*scope)),
        },
    }


def context_values(
    kind: Kind,
    payload: ContextInput | ClaimInput,
    db: Session,
    member: Membership,
) -> dict[str, Any]:
    if kind == "claims" and isinstance(payload, ClaimInput):
        # Lock the parent so claim creation and product deletion cannot race.
        scoped_record(db, Product, member, payload.product_id, lock=True)
    elif kind == "claims" or not isinstance(payload, ContextInput):
        raise HTTPException(422, "The supplied fields do not match this context type.")
    return payload.model_dump()


@router.post(
    "/workspaces/{workspace_id}/context/{kind}",
    status_code=201,
    response_model=ContextResponse | ClaimResponse,
)
def create_context(
    kind: Kind,
    payload: ContextInput | ClaimInput,
    request: Request,
    db: Db,
    member: Scope,
) -> dict[str, Any]:
    lock_workspace(db, member.workspace_id)
    values = context_values(kind, payload, db, member)
    record: ScopedRecord
    if kind == "products":
        record = Product(workspace_id=member.workspace_id, **values)
    elif kind == "personas":
        record = Persona(workspace_id=member.workspace_id, **values)
    else:
        record = Claim(workspace_id=member.workspace_id, **values)
    db.add(record)
    db.flush()
    audit(db, request, member, f"{kind}.created", record.id, getattr(record, "revision", None))
    db.commit()
    db.refresh(record)
    return data(record)


@router.patch(
    "/workspaces/{workspace_id}/context/{kind}/{record_id}",
    response_model=ContextResponse | ClaimResponse,
)
def edit_context(
    kind: Kind,
    record_id: UUID,
    payload: ContextInput | ClaimInput,
    request: Request,
    db: Db,
    member: Scope,
) -> dict[str, Any]:
    lock_workspace(db, member.workspace_id)
    values = context_values(kind, payload, db, member)
    record = scoped_record(db, CONTEXT[kind], member, record_id, lock=True)
    changed = any(getattr(record, key) != value for key, value in values.items())
    if changed:
        for key, value in values.items():
            setattr(record, key, value)
        if isinstance(record, Claim):
            record.revision += 1
        audit(db, request, member, f"{kind}.updated", record.id, getattr(record, "revision", None))
        db.commit()
        db.refresh(record)
    return data(record)


@router.delete("/workspaces/{workspace_id}/context/{kind}/{record_id}", status_code=204)
def delete_context(kind: Kind, record_id: UUID, request: Request, db: Db, member: Scope) -> None:
    lock_workspace(db, member.workspace_id)
    record = scoped_record(db, CONTEXT[kind], member, record_id, lock=True)
    if isinstance(record, Product) and db.scalar(
        select(Claim.id)
        .where(Claim.workspace_id == member.workspace_id, Claim.product_id == record.id)
        .limit(1)
    ):
        raise HTTPException(409, "Remove this product’s claims before deleting it.")
    audit(db, request, member, f"{kind}.deleted", record.id, getattr(record, "revision", None))
    db.delete(record)
    db.commit()
