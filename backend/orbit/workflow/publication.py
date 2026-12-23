from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from orbit.db.models import WorkflowPublication, WorkflowVersion
from orbit.workflow.graph import Graph


def current_graph(
    db: Session,
    workspace_id: UUID,
    campaign_id: UUID,
) -> tuple[WorkflowPublication, WorkflowVersion] | None:
    row = db.execute(
        select(WorkflowPublication, WorkflowVersion)
        .join(
            WorkflowVersion,
            WorkflowVersion.id == WorkflowPublication.workflow_version_id,
        )
        .where(
            WorkflowPublication.workspace_id == workspace_id,
            WorkflowVersion.workspace_id == workspace_id,
            WorkflowPublication.campaign_id == campaign_id,
        )
        .order_by(WorkflowPublication.number.desc())
        .limit(1)
    ).one_or_none()
    return (row[0], row[1]) if row else None


def validate_publish(graph: Graph) -> None:
    """Allow reordering the fixed actions while preserving landing and conversion semantics."""
    if {node.key for node in graph.nodes} != {
        "approval",
        "landing",
        "ads",
        "wait",
        "email",
        "converted",
        "crm",
        "end",
    }:
        raise ValueError("The local trial workflow requires all eight action nodes.")
    if graph.node("converted").next != "crm" or graph.node("converted").otherwise != "end":
        raise ValueError("Send signups to CRM and timeouts to Finish.")
    if graph.node("crm").next != "end":
        raise ValueError("CRM must lead to Finish.")
    path = []
    key = graph.node("approval").next
    while key is not None and key != "converted":
        path.append(key)
        key = graph.node(key).next
    if key != "converted" or set(path) != {"landing", "ads", "wait", "email"}:
        raise ValueError("Run landing, ads, wait, and email before the conversion decision.")
    if path.index("landing") > path.index("email"):
        raise ValueError("Publish the landing page before emailing its link.")
