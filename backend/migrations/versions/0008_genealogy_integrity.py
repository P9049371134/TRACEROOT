"""Add PostgreSQL advisory-lock cycle-prevention trigger & traceability search indexes.

Revision ID: 0008_genealogy_integrity
Revises: 0007_quality_docs_ncr
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0008_genealogy_integrity"
down_revision: str | None = "0007_quality_docs_ncr"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Transactional DAG cycle prevention serialized per organization via advisory lock.
    # Guarantees concurrent A->B and B->A inserts can NEVER both succeed.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_genealogy_cycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            found_cycle boolean;
        BEGIN
            IF NEW.parent_item_id = NEW.child_item_id THEN
                RAISE EXCEPTION 'Self-referencing material genealogy edge is prohibited'
                    USING ERRCODE = '23514';
            END IF;

            -- Serialize all genealogy edge mutations for this organization in the transaction.
            PERFORM pg_advisory_xact_lock(hashtextextended(NEW.org_id::text, 9008));

            -- Walk descendants of NEW.child_item_id; if NEW.parent_item_id is reachable,
            -- adding NEW.parent_item_id -> NEW.child_item_id creates a cycle.
            WITH RECURSIVE descendants(item_id, depth, path) AS (
                SELECT g.child_item_id, 1, ARRAY[NEW.child_item_id, g.child_item_id]
                FROM material_genealogy g
                WHERE g.org_id = NEW.org_id
                  AND g.parent_item_id = NEW.child_item_id
                  AND (TG_OP = 'INSERT' OR g.id <> NEW.id)
                UNION ALL
                SELECT g.child_item_id, d.depth + 1, d.path || g.child_item_id
                FROM material_genealogy g
                JOIN descendants d ON g.parent_item_id = d.item_id
                WHERE g.org_id = NEW.org_id
                  AND (TG_OP = 'INSERT' OR g.id <> NEW.id)
                  AND d.depth < 64
                  AND NOT (g.child_item_id = ANY(d.path))
            )
            SELECT EXISTS (
                SELECT 1 FROM descendants WHERE item_id = NEW.parent_item_id
            ) INTO found_cycle;

            IF found_cycle THEN
                RAISE EXCEPTION 'Circular material genealogy relationship is prohibited'
                    USING ERRCODE = '23514';
            END IF;

            RETURN NEW;
        END;
        $$;
        """
    )

    op.execute(
        """
        CREATE TRIGGER trg_genealogy_prevent_cycle
        BEFORE INSERT OR UPDATE ON material_genealogy
        FOR EACH ROW
        EXECUTE FUNCTION prevent_genealogy_cycle();
        """
    )

    # Helpful indexes for global traceability search & bounded traversal
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_genealogy_org_op "
        "ON material_genealogy (org_id, cutting_operation_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_batches_org_heat_lower "
        "ON material_batches (org_id, lower(heat_number))"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_items_org_legacy_lower "
        "ON material_items (org_id, lower(legacy_code)) "
        "WHERE legacy_code IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_docs_org_cert_lower "
        "ON documents (org_id, lower(certificate_number)) "
        "WHERE certificate_number IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_docs_org_cert_lower")
    op.execute("DROP INDEX IF EXISTS ix_items_org_legacy_lower")
    op.execute("DROP INDEX IF EXISTS ix_batches_org_heat_lower")
    op.execute("DROP INDEX IF EXISTS ix_genealogy_org_op")
    op.execute("DROP TRIGGER IF EXISTS trg_genealogy_prevent_cycle ON material_genealogy")
    op.execute("DROP FUNCTION IF EXISTS prevent_genealogy_cycle()")
