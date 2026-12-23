"""All channel effects are local. Fake actions are stored transactionally by the runner."""

import re
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Literal
from uuid import UUID

from orbit.config import Settings
from orbit.review.policy import canonical_hash

Delivery = Literal["SUCCEEDED", "TRANSIENT", "FAILED", "UNCERTAIN"]
LOCAL_DOMAIN = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*")
LOCAL_PART = re.compile(r"[a-z0-9_+%-]+(?:\.[a-z0-9_+%-]+)*")


@dataclass(frozen=True)
class Mail:
    to: str
    subject: str
    body: str
    cta: str
    landing_token: UUID
    message_id: str


@dataclass(frozen=True)
class MailResult:
    status: Delivery
    detail: str


def test_recipient(email: str) -> bool:
    local, sep, domain = email.rpartition("@")
    return bool(
        sep
        and len(email) <= 254
        and LOCAL_PART.fullmatch(local)
        and LOCAL_DOMAIN.fullmatch(domain)
        and (
            domain in {"example.com", "example.net", "example.org"}
            or domain.endswith((".example", ".test", ".invalid"))
        )
    )


def message_id(key: str) -> str:
    return f"<{canonical_hash(key)}@orbit.invalid>"


def trial_url(token: UUID, port: int = 8000) -> str:
    return f"http://127.0.0.1:{port}/trial/{token}"


def send_mail(settings: Settings, mail: Mail) -> MailResult:
    if not (
        settings.simulation_mode
        and settings.smtp_host in {"mailpit", "127.0.0.1", "localhost"}
        and settings.smtp_port == 1025
        and test_recipient(mail.to)
    ):
        return MailResult("FAILED", "Mail destination is outside the local simulation policy.")
    msg = EmailMessage()
    msg["From"] = "Orbit simulation <campaign@orbit.invalid>"
    msg["To"] = mail.to
    msg["Subject"] = " ".join(mail.subject.split())
    msg["Message-ID"] = mail.message_id
    msg.set_content(
        f"{mail.body}\n\n{mail.cta}: {trial_url(mail.landing_token, settings.public_api_port)}"
    )
    try:
        client = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=3)
    except (OSError, smtplib.SMTPException):
        return MailResult("TRANSIENT", "The local SMTP sink was unavailable before sending.")
    try:
        client.send_message(msg, from_addr="campaign@orbit.invalid", to_addrs=[mail.to])
    except (smtplib.SMTPSenderRefused, smtplib.SMTPDataError) as exc:
        if 400 <= exc.smtp_code < 500:
            return MailResult("TRANSIENT", "Mailpit explicitly deferred the message.")
        return MailResult("FAILED", "Mailpit explicitly rejected the message.")
    except smtplib.SMTPRecipientsRefused as exc:
        if exc.recipients and all(400 <= code < 500 for code, _ in exc.recipients.values()):
            return MailResult("TRANSIENT", "Mailpit explicitly deferred the recipient.")
        return MailResult("FAILED", "Mailpit explicitly rejected the recipient.")
    except (OSError, smtplib.SMTPException):
        return MailResult(
            "UNCERTAIN", "Mailpit may have accepted the message before the connection failed."
        )
    finally:
        client.close()
    return MailResult("SUCCEEDED", "Mailpit accepted the local test message.")
