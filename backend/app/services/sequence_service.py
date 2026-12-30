"""Concurrency-safe organization-scoped identifier sequence allocator.

Uses PostgreSQL INSERT ... ON CONFLICT DO NOTHING followed by SELECT ... FOR UPDATE
so simultaneous requests never allocate duplicate manufacturing codes and first-use
initialization is completely race-free.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.traceability import IdentifierSequence

DEFAULT_PREFIXES: dict[str, tuple[str, int]] = {
    "supplier": ("SUP", 6),
    "customer": ("CUS", 6),
    "grade": ("GRD", 6),
    "warehouse": ("WH", 6),
    "location": ("LOC", 6),
    "batch": ("BAT", 6),
    "material": ("MAT", 6),
    "goods_receipt": ("GRN", 6),
    "reservation": ("RES", 6),
    "issue": ("ISS", 6),
    "return": ("RET", 6),
    "transfer": ("TRF", 6),
    "scrap": ("SCR", 6),
    "reversal": ("REV", 6),
    "inspection": ("INS", 6),
    "quarantine": ("QRN", 6),
    "certificate": ("CERT", 6),
    "ncr": ("NCR", 6),
    "template": ("TPL", 6),
    "identifier": ("IDN", 6),
    "label_template": ("LBL", 6),
    "cutting": ("CUT", 6),
    "remnant": ("REM", 6),
    "component": ("CMP", 6),
    "product": ("PRD", 6),
    "product_instance": ("PRD-I", 6),
    "bom": ("BOM", 6),
    "assembly": ("ASM", 6),
    "assembly_wo": ("AWO", 6),
    "drawing": ("DWG", 6),
    "component_design": ("CMPD", 6),
    "nesting_job": ("NST", 6),
    "machine_profile": ("MCH", 4),
    "material_rate": ("MRT", 4),
    "quotation": ("QTN", 6),
    "enquiry": ("ENQ", 6),
    "sales_order": ("SO", 6),
    "production_order": ("PO", 6),
    "job_card": ("JC", 6),
    "dispatch": ("DSP", 6),
    "feedback": ("FDB", 6),
}


def allocate_codes(
    db: Session,
    *,
    org_id: uuid.UUID,
    entity_key: str,
    count: int = 1,
) -> list[str]:
    """Atomically allocate `count` unique sequential codes inside the caller's transaction."""
    if count < 1:
        raise ValueError("Allocation count must be at least 1.")
    if entity_key not in DEFAULT_PREFIXES:
        raise ValueError(f"Unsupported sequence entity key: {entity_key}")

    prefix, padding = DEFAULT_PREFIXES[entity_key]

    # Race-safe first-use initialization (no-op if sequence already exists).
    init_stmt = (
        pg_insert(IdentifierSequence)
        .values(
            org_id=org_id,
            entity_key=entity_key,
            prefix=prefix,
            next_value=1,
            padding=padding,
        )
        .on_conflict_do_nothing(index_elements=["org_id", "entity_key"])
    )
    db.execute(init_stmt)

    # Exclusive row lock until caller commits/rolls back.
    seq = db.execute(
        select(IdentifierSequence)
        .where(
            IdentifierSequence.org_id == org_id,
            IdentifierSequence.entity_key == entity_key,
        )
        .with_for_update()
    ).scalar_one()

    start = seq.next_value
    seq.next_value = start + count
    db.flush()

    return [f"{seq.prefix}-{str(n).zfill(seq.padding)}" for n in range(start, start + count)]


def allocate_code(db: Session, *, org_id: uuid.UUID, entity_key: str) -> str:
    """Allocate a single unique code for the given organization and entity."""
    return allocate_codes(db, org_id=org_id, entity_key=entity_key, count=1)[0]
