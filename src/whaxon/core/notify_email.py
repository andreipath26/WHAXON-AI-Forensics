"""Email notification adapter (A193) with header-injection and domain-allowlist checks."""
from __future__ import annotations

import re
from dataclasses import dataclass
from email.message import EmailMessage

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


class EmailNotificationError(ValueError):
    """Raised when an email notification violates recipient or header safety."""


@dataclass(frozen=True)
class EmailPolicy:
    sender: str
    allowed_domains: tuple[str, ...] = ()
    require_tls: bool = True


def build_email_message(
    *,
    policy: EmailPolicy,
    recipient: str,
    subject: str,
    body: str,
) -> EmailMessage:
    """Build a safe MIME EmailMessage, rejecting CRLF injection and unallowlisted domains."""
    if not policy.require_tls:
        raise EmailNotificationError("SMTP TLS is required")
    for field_val in (policy.sender, recipient, subject):
        if "\r" in field_val or "\n" in field_val or "\0" in field_val:
            raise EmailNotificationError("header injection characters forbidden")
    if not _EMAIL_RE.fullmatch(policy.sender) or not _EMAIL_RE.fullmatch(recipient):
        raise EmailNotificationError("invalid sender or recipient email address")
    domain = recipient.split("@", 1)[1].lower()
    if policy.allowed_domains and domain not in {d.lower() for d in policy.allowed_domains}:
        raise EmailNotificationError(f"recipient domain {domain!r} not in allowlist")

    msg = EmailMessage()
    msg["From"] = policy.sender
    msg["To"] = recipient
    msg["Subject"] = subject[:200]
    msg.set_content(body)
    return msg
