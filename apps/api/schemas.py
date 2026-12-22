from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Description = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WorkspaceCreate(Input):
    name: Name
    owner_name: Name
    demo: bool = False


class WorkspaceEdit(Input):
    name: Name
    brand_rules: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]


class ContextInput(Input):
    name: Name
    description: Description


class ClaimInput(Input):
    product_id: UUID
    statement: Description
    source: Name
    active: bool = True


class CampaignInput(Input):
    name: Name
    objective: Description
    budget_cents: Annotated[int, Field(ge=0, le=100_000_000)] = 0


class ContactImport(Input):
    csv: Annotated[str, StringConstraints(max_length=256_000)]


class Resource(BaseModel):
    id: UUID
    created_at: datetime
    updated_at: datetime


class WorkspaceResponse(Resource):
    name: str
    brand_rules: str


class WorkspaceCreated(BaseModel):
    workspace: WorkspaceResponse
    access_key: str


class ScopedResource(Resource):
    workspace_id: UUID


class ContextResponse(ScopedResource):
    name: str
    description: str


class ClaimResponse(ScopedResource):
    product_id: UUID
    statement: str
    source: str
    active: bool
    revision: int


class ContactResponse(ScopedResource):
    name: str
    email: str
    segment: str
    synthetic: bool


class CampaignResponse(ScopedResource):
    name: str
    objective: str
    budget_cents: int
    status: str


class AuditResponse(ScopedResource):
    actor_id: UUID
    action: str
    resource_id: UUID
    version: int | None
    trace_id: str
    result: str


class Collection[T](BaseModel):
    items: list[T]
    total: int
