"""Append-only security & administrative audit log helper with redaction."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models.traceability import AuditLog

_SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "secret",
    "token",
    "hash",
    "cookie",
    "authorization",
    "credential",
    "activation",
)


def _redact(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    if payload is None:
        return None
    sanitized: dict[str, Any] = {}
    for key, value in payload.items():
        lower_key = key.lower()
        if any(frag in lower_key for frag in _SENSITIVE_KEY_FRAGMENTS):
            sanitized[key] = "[REDACTED]"
        elif isinstance(value, dict):
            sanitized[key] = _redact(value)
        else:
            sanitized[key] = value
    return sanitized


def record_audit_event(
    session: Session,
    *,
    action: str,
    entity_type: str,
    org_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
    entity_id: uuid.UUID | None = None,
    request_id: str | None = None,
    before_state: dict[str, Any] | None = None,
    after_state: dict[str, Any] | None = None,
) -> AuditLog:
    """Write a redacted append-only AuditLog entry (never stores secrets)."""
    entry = AuditLog(
        org_id=org_id,
        actor_user_id=actor_user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        request_id=request_id,
        before_state=_redact(before_state),
        after_state=_redact(after_state),
    )
    session.add(entry)
    return entry
