"""Tests for seed_commercial_scenario.py connectivity, idempotency, verification and rollback."""

from __future__ import annotations

import os
import tempfile
import uuid

import pytest
from app.cli.bootstrap_admin import bootstrap_first_admin
from app.cli.seed_commercial_scenario import seed_commercial, verify_commercial
from app.core.config import Settings
from app.db.session import build_engine, build_session_factory
from app.models.organization import Organization
from app.models.production import JobCard, SalesOrder
from sqlalchemy import func, select


def _test_db_url() -> str:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not configured.")
    return url


@pytest.mark.integration
def test_seed_commercial_connectivity_idempotency_and_rollback() -> None:
    suffix = uuid.uuid4().hex[:8]
    org_code = f"SC-{suffix.upper()}"
    tmp_docs = tempfile.mkdtemp(prefix="tr_seed_comm_")
    settings = Settings(
        environment="test",
        database_url=_test_db_url(),
        session_cookie_secure=False,
        document_storage_path=tmp_docs,
    )
    eng = build_engine(settings)
    sf = build_session_factory(eng)
    try:
        with sf() as db:
            bootstrap_first_admin(
                db,
                factory_name=f"SeedComm {suffix}",
                factory_code=org_code,
                admin_full_name="Seed Admin",
                admin_email=f"seed.{suffix}@traceroot.test",
                password="StrongFactory!99",
            )
            org = db.scalar(select(Organization).where(Organization.code == org_code))
            assert org is not None
            org_id = org.id

        # 1. Dry-run MUST NOT persist any rows
        with sf() as db:
            dry = seed_commercial(db, org_code=org_code, apply=False, verify_only=False, storage_path=tmp_docs)
            assert dry["quotations"] == 10
            assert dry["sales_orders"] == 8
            assert dry["flagship_seeded"] == 1
            assert int(db.scalar(select(func.count(SalesOrder.id)).where(SalesOrder.org_id == org_id)) or 0) == 0

        # 2. Apply creates connected graph + genuine flagship chain with zero verification issues
        with sf() as db:
            applied = seed_commercial(db, org_code=org_code, apply=True, verify_only=False, storage_path=tmp_docs)
            assert applied["drawings"] == 10
            assert applied["enquiries"] == 10
            assert applied["quotations"] == 10
            assert applied["sales_orders"] == 8
            assert applied["production_orders"] == 10
            assert applied["job_cards"] == 15
            assert applied["flagship_seeded"] == 1

            rep = verify_commercial(db, org_id=org_id)
            assert rep["healthy"] is True, rep["issues"]
            assert rep["issues"] == []
            assert rep["stock_conservation_violations"] == 0
            assert rep["counts"]["dispatch_fulfillments"] == 1
            ft = rep["flagship_reverse_trace"]
            assert ft is not None and ft["connected"] is True
            assert ft["heat_number"] == "HT-FLG-304R"
            assert ft["supplier_code"] == "SUP-D01"

        # 3. Repeat execution is 100% idempotent (0 new rows created)
        with sf() as db:
            repeat = seed_commercial(db, org_code=org_code, apply=True, verify_only=False, storage_path=tmp_docs)
            assert all(v == 0 for v in repeat.values()), repeat

        # 4. Rollback safety: uncommitted corruption leaves DB clean
        with sf() as db:
            jc = db.scalar(select(JobCard).where(JobCard.org_id == org_id, JobCard.code == "JC-D001"))
            assert jc is not None
            jc.machine_profile_id = None
            db.flush()
            bad_rep = verify_commercial(db, org_id=org_id)
            assert bad_rep["healthy"] is False
            assert any("missing machine_profile_id" in i for i in bad_rep["issues"])
            db.rollback()

        with sf() as db:
            post_rb = verify_commercial(db, org_id=org_id)
            assert post_rb["healthy"] is True, post_rb["issues"]

        # 5. Interrupted execution recovery: partial SO-FLG-001 WITHOUT cutting/dispatch MUST recover!
        suf2 = uuid.uuid4().hex[:8]
        org_code2 = f"SR-{suf2.upper()}"
        with sf() as db:
            from app.models.party import Customer

            bootstrap_first_admin(
                db, factory_name=f"SeedRec {suf2}", factory_code=org_code2,
                admin_full_name="Rec Admin", admin_email=f"rec.{suf2}@traceroot.test",
                password="StrongFactory!99",
            )
            org2 = db.scalar(select(Organization).where(Organization.code == org_code2))
            assert org2 is not None
            cust = Customer(org_id=org2.id, code="CUS-D01", company_name="Interrupted Client", is_active=True)
            db.add(cust)
            db.flush()
            # Simulate crash right after inserting SO-FLG-001 (no cutting, no assembly, no dispatch!)
            db.add(SalesOrder(
                org_id=org2.id, code="SO-FLG-001", customer_id=cust.id,
                status="CONFIRMED", total_amount_inr=100, is_demo=True,
                lines_json=[{"line_index": 0, "description": "Partial", "quantity": "1", "unit": "pcs"}],
            ))
            db.commit()
            assert verify_commercial(db, org_id=org2.id)["healthy"] is False

        with sf() as db:
            recovered = seed_commercial(db, org_code=org_code2, apply=True, verify_only=False, storage_path=tmp_docs)
            assert recovered["flagship_seeded"] == 1
            rep2 = verify_commercial(db, org_id=org2.id)
            assert rep2["healthy"] is True, rep2["issues"]
            assert rep2["flagship_reverse_trace"]["connected"] is True
            # Repeat after recovery creates zero duplicates
            rep_run = seed_commercial(db, org_code=org_code2, apply=True, verify_only=False, storage_path=tmp_docs)
            assert all(v == 0 for v in rep_run.values()), rep_run
    finally:
        eng.dispose()
