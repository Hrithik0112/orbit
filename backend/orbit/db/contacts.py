import csv
import io
import re

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from orbit.db.models import Contact, Workspace

FIELDS = {"name", "email", "segment"}
EMAIL = re.compile(r"[a-z0-9_+%-]+(?:\.[a-z0-9_+%-]+)*@[a-z0-9-]+(?:\.[a-z0-9-]+)+")


class RowError(BaseModel):
    row: int
    message: str


class ImportReport(BaseModel):
    imported: int = 0
    duplicates: int = 0
    errors: list[RowError]


def import_contacts(session: Session, workspace: Workspace, content: str) -> ImportReport:
    report = ImportReport(errors=[])
    candidates: list[Contact] = []
    reader = csv.DictReader(io.StringIO(content.removeprefix("\ufeff"), newline=""), strict=True)
    try:
        if len(reader.fieldnames or []) != len(FIELDS) or set(reader.fieldnames or []) != FIELDS:
            raise ValueError("CSV headers must be name, email, and segment.")
        row_start = reader.line_num + 1
        for count, fields in enumerate(reader, start=1):
            if count > 2000:
                raise ValueError("Import up to 2,000 contact rows at a time.")
            name = (fields.get("name") or "").strip()
            email = (fields.get("email") or "").strip().lower()
            segment = (fields.get("segment") or "").strip()
            domain = email.rsplit("@", 1)[-1]
            if None in fields or not name or not segment or len(name) > 120 or len(segment) > 120:
                message = (
                    "Provide a name and segment of up to 120 characters and exactly three fields."
                )
            elif len(email) > 254 or EMAIL.fullmatch(email) is None:
                message = "Provide a valid email address."
            elif not (
                domain.endswith((".test", ".example", ".invalid"))
                or domain in {"example.com", "example.net", "example.org"}
            ):
                message = (
                    "Use a reserved email domain for synthetic contacts, such as example.test."
                )
            else:
                message = ""
            if message:
                report.errors.append(RowError(row=row_start, message=message))
            else:
                candidates.append(
                    Contact(workspace_id=workspace.id, name=name, email=email, segment=segment)
                )
            row_start = reader.line_num + 1
    except csv.Error as exc:
        raise ValueError(f"Malformed CSV near line {reader.line_num}.") from exc

    # Serialize imports for this workspace so concurrent retries see committed contacts.
    session.execute(select(Workspace.id).where(Workspace.id == workspace.id).with_for_update())
    emails = set(
        session.scalars(
            select(Contact.email).where(
                Contact.workspace_id == workspace.id,
                Contact.email.in_([candidate.email for candidate in candidates]),
            )
        )
    )
    for candidate in candidates:
        if candidate.email in emails:
            report.duplicates += 1
        else:
            emails.add(candidate.email)
            session.add(candidate)
            report.imported += 1
    return report
