from html import escape
from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from orbit.agents.contracts import AssetContent
from orbit.config import get_settings
from orbit.db.models import AssetVersion, RunRecipient, WorkflowEvent, WorkflowRun
from orbit.review.service import ReviewBlocked
from orbit.workflow.engine import lock_run, require_execution
from orbit.workflow.state import STOPPED, event, notify, now, step_for, utc
from sqlalchemy import select

from apps.api.workspace import Db

router = APIRouter()
PAGE_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
}


def published_trial(db: Db, token: UUID) -> tuple[RunRecipient, WorkflowRun]:
    if not get_settings().simulation_mode:
        raise HTTPException(404, "Trial page not found.")
    recipient = db.scalar(
        select(RunRecipient).where(
            RunRecipient.landing_token == token,
            RunRecipient.landing_published.is_(True),
        )
    )
    if recipient is None:
        raise HTTPException(404, "Trial page not found.")
    locked = lock_run(db, recipient.run_id, recipient.workspace_id)
    if locked is None or locked.run.status in {"FAILED", "CANCELLED"}:
        raise HTTPException(404, "Trial page not found.")
    try:
        require_execution(db, locked, get_settings())
    except ReviewBlocked as exc:
        raise HTTPException(404, "Trial page not found.") from exc
    run = locked.run
    db.refresh(recipient)
    return recipient, run


@router.get("/trial/{token}", response_class=HTMLResponse)
def view_trial(token: UUID, db: Db) -> HTMLResponse:
    recipient, run = published_trial(db, token)
    row = db.scalar(
        select(AssetVersion).where(
            AssetVersion.id == recipient.landing_version_id,
            AssetVersion.workspace_id == run.workspace_id,
        )
    )
    if row is None:
        raise HTTPException(404, "Trial page not found.")
    content = AssetContent.model_validate(row.content)
    for kind in ("landing.clicked", "landing.visited"):
        key = f"{kind}:{recipient.id}"
        exists = db.scalar(
            select(WorkflowEvent.id).where(
                WorkflowEvent.run_id == run.id,
                WorkflowEvent.workspace_id == run.workspace_id,
                WorkflowEvent.source_key == key,
            )
        )
        if exists is None:
            event(
                db,
                run,
                kind,
                "A local test landing link was opened.",
                recipient=recipient,
                source_key=key,
            )
    action = (
        "<p role='status'>Test signup recorded.</p>"
        if recipient.converted_at
        else (
            f"<form method='post' action='/trial/{token}/signup'>"
            f"<button>{escape(content.cta)}</button></form>"
        )
    )
    db.commit()
    return HTMLResponse(
        f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Orbit test trial</title>
    <style>body{{font:1rem/1.6 system-ui;color:#183327;background:#f5f7f7;margin:0}}
    main{{max-width:40rem;margin:10vh auto;padding:2rem}} h1{{line-height:1.2}}
    button{{font:inherit;background:#245b47;color:white;border:0;
      padding:.75rem 1rem;border-radius:.5rem}}
    .copy{{white-space:pre-wrap}}</style></head><body><main>
    <p>Orbit · Local simulation</p><h1>{escape(content.headline)}</h1>
    <p class="copy">{escape(content.body)}</p>{action}</main></body></html>""",
        headers=PAGE_HEADERS,
    )


@router.post("/trial/{token}/signup")
def submit_trial(token: UUID, db: Db) -> RedirectResponse:
    recipient, run = published_trial(db, token)
    if recipient.converted_at is None:
        entered = now()
        recipient.converted_at = entered
        event(
            db,
            run,
            "lead.test_converted",
            "A local test signup was recorded.",
            recipient=recipient,
            source_key=f"converted:{recipient.id}",
        )
        condition = step_for(db, run, "converted")
        if (
            run.status not in STOPPED
            and condition.status == "WAITING"
            and condition.deadline_at is not None
            and entered <= utc(condition.deadline_at)
        ):
            notify(db, condition, entered)
    db.commit()
    return RedirectResponse(f"/trial/{token}", status_code=303, headers=PAGE_HEADERS)
