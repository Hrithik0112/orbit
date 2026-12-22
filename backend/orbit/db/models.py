from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Record:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Workspace(Record, Base):
    __tablename__ = "workspaces"
    name: Mapped[str]
    brand_rules: Mapped[str]


class LocalUser(Record, Base):
    __tablename__ = "local_users"
    name: Mapped[str]


class Membership(Record, Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), index=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("local_users.id"))
    token_digest: Mapped[str] = mapped_column(unique=True)
    role: Mapped[str] = mapped_column(default="owner")


class ScopedRecord(Record):
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), index=True)


class Product(ScopedRecord, Base):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("workspace_id", "id"),)
    name: Mapped[str]
    description: Mapped[str]


class Persona(ScopedRecord, Base):
    __tablename__ = "personas"
    name: Mapped[str]
    description: Mapped[str]


class Claim(ScopedRecord, Base):
    __tablename__ = "approved_claims"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "product_id"], ["products.workspace_id", "products.id"]
        ),
    )
    product_id: Mapped[UUID] = mapped_column(index=True)
    statement: Mapped[str]
    source: Mapped[str]
    active: Mapped[bool]
    revision: Mapped[int] = mapped_column(default=1)


class Contact(ScopedRecord, Base):
    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("workspace_id", "email"),)
    name: Mapped[str]
    email: Mapped[str]
    segment: Mapped[str]
    synthetic: Mapped[bool] = mapped_column(default=True)


class Campaign(ScopedRecord, Base):
    __tablename__ = "campaigns"
    name: Mapped[str]
    objective: Mapped[str]
    budget_cents: Mapped[int]
    status: Mapped[str] = mapped_column(default="DRAFT", index=True)


class AuditEvent(ScopedRecord, Base):
    __tablename__ = "audit_events"
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("local_users.id"))
    action: Mapped[str]
    resource_id: Mapped[UUID]
    version: Mapped[int | None]
    trace_id: Mapped[str]
    result: Mapped[str] = mapped_column(default="success")
