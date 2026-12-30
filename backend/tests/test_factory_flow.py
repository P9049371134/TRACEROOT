"""Exercise the complete training scenario inside a dedicated test factory."""

import os
import uuid
from pathlib import Path

import pytest
from app.cli import extend_sample_assembly as assembly
from app.cli.bootstrap_admin import bootstrap_first_admin
from app.cli.extend_sample_cutting import run_extension
from app.cli.populate_sample_factory import populate_org
from app.models.master_data import StorageLocation
from app.models.material import MaterialItem
from app.models.product import Product
from app.services.production_flow import production_flow
from app.services.reconciliation_service import run_reconciliation
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session


@pytest.mark.integration
def test_training_factory_chain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires isolated test database")
    monkeypatch.chdir(tmp_path)
    code = "FLOW-" + uuid.uuid4().hex[:8].upper()
    engine = create_engine(url)
    with Session(engine) as db:
        org, admin = bootstrap_first_admin(
            db,
            factory_name="Flow test",
            factory_code=code,
            admin_full_name="Training Admin",
            admin_email=f"{code}@example.com",
            password=uuid.uuid4().hex + "A1!",
        )
        org_id, admin_id = org.id, admin.id
        db.commit()
        populate_org(
            db,
            org_code=code,
            seed=20261229,
            apply=True,
            storage_root=str(tmp_path),
            max_doc_bytes=15 * 1024 * 1024,
        )
        run_extension(db, code, True)

    def fail_install(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Simulated install failure")

    with monkeypatch.context() as patch:
        patch.setattr(assembly, "install_component", fail_install)
        with pytest.raises(RuntimeError, match="Simulated install failure"):
            assembly.run(apply=True, db_url=url, target_org_code=code)
    with Session(engine) as db:
        assert db.scalar(select(Product.id).where(Product.org_id == org_id)) is None
    for _ in range(2):
        assembly.run(apply=True, db_url=url, target_org_code=code)
    with Session(engine) as db:

        def find(term: str) -> list:
            return production_flow(db, org_id, term, "sample", 1)["items"]

        assert len(find("PRD-I-000001")) == 3
        assert {r["serial"] for r in find("HT-RCL-1E4B") if r["serial"]} == {
            "PRD-I-000003",
            "PRD-I-000004",
        }
        assert {r["assignment"] for r in find("PRD-I-000002")} == {"REMOVED", "INSTALLED"}
        assert any(r["recut"] for r in find("MAT-000165"))
        assert not production_flow(db, org_id, "", "operational", 1)["items"]
        assert run_reconciliation(db, org_id=org_id, can_read_financial=False).is_balanced
        for row in find("PRD-I-000001"):
            m = db.get(MaterialItem, row["item_id"])
            assert m is not None
            loc = db.get(StorageLocation, m.storage_location_id)
            assert loc is not None and loc.code == "RACK-FG"
        assert set(
            db.scalars(
                select(assembly.MaterialBatch.received_by_user_id).where(
                    assembly.MaterialBatch.org_id == org_id
                )
            )
        ) == {admin_id}
    engine.dispose()
