"""Phase 1E.3 QR/Data Matrix lifecycle, label templates, public verification & export history.

Revision ID: 0009_qr_labels_and_verification
Revises: 0008_genealogy_integrity
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009_qr_labels_and_verification"
down_revision: str | None = "0008_genealogy_integrity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Extend qr_identifiers
    op.add_column(
        "qr_identifiers",
        sa.Column("payload_mode", sa.String(24), nullable=False, server_default="INTERNAL"),
    )
    op.add_column(
        "qr_identifiers",
        sa.Column("label_revision", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column("qr_identifiers", sa.Column("human_code", sa.String(64), nullable=True))
    op.add_column(
        "qr_identifiers", sa.Column("created_by_user_id", sa.Uuid(as_uuid=True), nullable=True)
    )
    op.add_column(
        "qr_identifiers",
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "qr_identifiers", sa.Column("published_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "qr_identifiers", sa.Column("published_by_user_id", sa.Uuid(as_uuid=True), nullable=True)
    )
    op.add_column(
        "qr_identifiers", sa.Column("public_display_name", sa.String(200), nullable=True)
    )
    op.add_column("qr_identifiers", sa.Column("public_notes", sa.Text(), nullable=True))
    op.create_foreign_key(
        "fk_qr_identifiers_created_by_user_id_users",
        "qr_identifiers",
        "users",
        ["created_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_qr_identifiers_published_by_user_id_users",
        "qr_identifiers",
        "users",
        ["published_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "payload_mode_valid",
        "qr_identifiers",
        "payload_mode IN ('INTERNAL', 'PUBLIC_URL', 'LEGACY')",
    )
    op.create_check_constraint(
        "label_revision_positive", "qr_identifiers", "label_revision >= 1"
    )

    # 2. Extend qr_scan_events (allow NULL qr_identifier_id for unknown scan audit events)
    op.alter_column("qr_scan_events", "qr_identifier_id", nullable=True)
    op.add_column(
        "qr_scan_events",
        sa.Column("scan_result", sa.String(24), nullable=False, server_default="VALID"),
    )
    op.add_column("qr_scan_events", sa.Column("raw_identifier_hash", sa.String(64), nullable=True))
    op.add_column(
        "qr_scan_events",
        sa.Column(
            "is_anomaly_flagged", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )
    op.add_column("qr_scan_events", sa.Column("review_notes", sa.Text(), nullable=True))

    # 3. label_templates
    op.create_table(
        "label_templates",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("org_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("template_category", sa.String(40), nullable=False, server_default="SHEET"),
        sa.Column("code_format", sa.String(24), nullable=False, server_default="QR"),
        sa.Column("width_mm", sa.Numeric(8, 2), nullable=False),
        sa.Column("height_mm", sa.Numeric(8, 2), nullable=False),
        sa.Column("symbol_size_mm", sa.Numeric(8, 2), nullable=False),
        sa.Column("margin_mm", sa.Numeric(8, 2), nullable=False, server_default="2.0"),
        sa.Column("font_size_pt", sa.Numeric(6, 2), nullable=False, server_default="8.0"),
        sa.Column("alignment", sa.String(16), nullable=False, server_default="LEFT"),
        sa.Column("orientation", sa.String(16), nullable=False, server_default="LANDSCAPE"),
        sa.Column("show_border", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "fields", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("org_id", "code", name="uq_label_templates_org_code"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("width_mm > 0 AND height_mm > 0", name="dims_positive"),
        sa.CheckConstraint("symbol_size_mm > 0", name="symbol_size_positive"),
        sa.CheckConstraint("code_format IN ('QR', 'DATA_MATRIX')", name="code_format_valid"),
        sa.CheckConstraint(
            "orientation IN ('LANDSCAPE', 'PORTRAIT')", name="orientation_valid"
        ),
        sa.CheckConstraint("font_size_pt > 0", name="font_size_positive"),
    )

    # 4. identifier_export_events (append-only)
    op.create_table(
        "identifier_export_events",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("org_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("qr_identifier_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("export_type", sa.String(40), nullable=False),
        sa.Column("export_format", sa.String(16), nullable=False),
        sa.Column("artwork_status", sa.String(32), nullable=False, server_default="GENERATED"),
        sa.Column("checksum_sha256", sa.String(64), nullable=True),
        sa.Column("label_revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("copy_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("actor_user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("metadata_json", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["org_id", "qr_identifier_id"],
            ["qr_identifiers.org_id", "qr_identifiers.id"],
            ondelete="RESTRICT",
            name="fk_id_exports_org_qr",
        ),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("copy_count >= 1", name="copy_count_positive"),
        sa.CheckConstraint(
            "artwork_status IN ("
            "'GENERATED', 'DIGITALLY_DECODED', 'PHYSICALLY_MARKED', 'PHYSICALLY_VERIFIED'"
            ")",
            name="artwork_status_valid",
        ),
    )
    op.create_index("ix_id_exports_org_qr", "identifier_export_events", ["org_id", "qr_identifier_id"])

    # Replacement-cycle prevention trigger on qr_identifiers
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_qr_replacement_cycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            found_cycle boolean;
        BEGIN
            IF NEW.replaced_by_id IS NULL THEN
                RETURN NEW;
            END IF;
            IF NEW.replaced_by_id = NEW.id THEN
                RAISE EXCEPTION 'Self-replacing identifier is prohibited'
                    USING ERRCODE = '23514';
            END IF;
            PERFORM pg_advisory_xact_lock(hashtextextended(NEW.org_id::text, 9009));
            WITH RECURSIVE chain(qid, depth, path) AS (
                SELECT q.replaced_by_id, 1, ARRAY[NEW.replaced_by_id]
                FROM qr_identifiers q
                WHERE q.org_id = NEW.org_id AND q.id = NEW.replaced_by_id AND q.replaced_by_id IS NOT NULL
                UNION ALL
                SELECT q.replaced_by_id, c.depth + 1, c.path || q.replaced_by_id
                FROM qr_identifiers q
                JOIN chain c ON q.id = c.qid
                WHERE q.org_id = NEW.org_id
                  AND q.replaced_by_id IS NOT NULL
                  AND c.depth < 32
                  AND NOT (q.replaced_by_id = ANY(c.path))
            )
            SELECT EXISTS (SELECT 1 FROM chain WHERE qid = NEW.id) INTO found_cycle;
            IF found_cycle THEN
                RAISE EXCEPTION 'Circular identifier replacement chain is prohibited'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_qr_prevent_replacement_cycle
        BEFORE INSERT OR UPDATE OF replaced_by_id ON qr_identifiers
        FOR EACH ROW
        EXECUTE FUNCTION prevent_qr_replacement_cycle();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_qr_prevent_replacement_cycle ON qr_identifiers")
    op.execute("DROP FUNCTION IF EXISTS prevent_qr_replacement_cycle()")
    op.drop_index("ix_id_exports_org_qr", table_name="identifier_export_events")
    op.drop_table("identifier_export_events")
    op.drop_table("label_templates")
    op.drop_column("qr_scan_events", "review_notes")
    op.drop_column("qr_scan_events", "is_anomaly_flagged")
    op.drop_column("qr_scan_events", "raw_identifier_hash")
    op.drop_column("qr_scan_events", "scan_result")
    op.alter_column("qr_scan_events", "qr_identifier_id", nullable=False)
    op.drop_constraint("label_revision_positive", "qr_identifiers", type_="check")
    op.drop_constraint("payload_mode_valid", "qr_identifiers", type_="check")
    op.drop_constraint("fk_qr_identifiers_published_by_user_id_users", "qr_identifiers", type_="foreignkey")
    op.drop_constraint("fk_qr_identifiers_created_by_user_id_users", "qr_identifiers", type_="foreignkey")
    op.drop_column("qr_identifiers", "public_notes")
    op.drop_column("qr_identifiers", "public_display_name")
    op.drop_column("qr_identifiers", "published_by_user_id")
    op.drop_column("qr_identifiers", "published_at")
    op.drop_column("qr_identifiers", "is_published")
    op.drop_column("qr_identifiers", "created_by_user_id")
    op.drop_column("qr_identifiers", "human_code")
    op.drop_column("qr_identifiers", "label_revision")
    op.drop_column("qr_identifiers", "payload_mode")
