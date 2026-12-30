"""Real PostgreSQL integration tests for Phase 1C auth, sessions, CSRF, RBAC, and employees."""

from __future__ import annotations

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from app.cli.bootstrap_admin import bootstrap_first_admin
from app.core.config import Settings
from app.core.security import hash_password, verify_password
from app.db.base import utc_now
from app.db.session import build_engine, build_session_factory
from app.main import create_app
from app.models import (
    AuditLog,
    Organization,
    OrganizationMembership,
    Role,
    RoleAssignment,
    User,
    UserSession,
)
from app.services.auth_service import AuthError
from app.services.employee_service import set_membership_active
from fastapi.testclient import TestClient
from sqlalchemy import select, text


def _test_db_url() -> str:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not configured.")
    return url


def _make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "environment": "test",
        "database_url": _test_db_url(),
        "login_max_attempts": 3,
        "login_lockout_minutes": 15,
        "session_cookie_secure": False,
        "cors_origins": "http://localhost:5173",
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def _uid() -> str:
    return uuid.uuid4().hex[:8]


def _csrf(client: TestClient) -> dict[str, str]:
    token = client.cookies.get("traceroot_csrf", "")
    return {"X-CSRF-Token": token} if token else {}


@pytest.fixture(autouse=True)
def _reset_rate_limit_table() -> None:
    """Clear rate-limit rows in disposable traceroot_test before each test."""
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        return
    engine = build_engine(Settings(environment="test", database_url=url))
    try:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM login_attempts"))
    finally:
        engine.dispose()


@pytest.mark.integration
def test_password_hashing_and_verification() -> None:
    pw = "StrongFactoryPass!9"
    hashed = hash_password(pw)
    assert hashed.startswith("$argon2id$")
    assert hashed != pw
    assert verify_password(pw, hashed) is True
    assert verify_password("wrong-password", hashed) is False
    assert verify_password(pw, None) is False


@pytest.mark.integration
def test_production_rejects_insecure_cookies() -> None:
    settings = _make_settings(environment="production", session_cookie_secure=False)
    with pytest.raises(ValueError, match="SESSION_COOKIE_SECURE"):
        create_app(settings)


@pytest.mark.integration
def test_bootstrap_admin_and_duplicate_rejection() -> None:
    s = _make_settings()
    engine = build_engine(s)
    sf = build_session_factory(engine)
    tag = _uid()
    email = f"admin-{tag}@factory.in"
    code = f"FAC-{tag.upper()}"
    try:
        with sf() as db:
            org, user = bootstrap_first_admin(
                db,
                factory_name=f"Factory {tag}",
                factory_code=code,
                admin_full_name="Test Admin",
                admin_email=email,
                password="AdminStrongPassword!1",
            )
            assert org.code == code
            assert user.email == email

            with pytest.raises(ValueError, match="already exists"):
                bootstrap_first_admin(
                    db,
                    factory_name="Dup",
                    factory_code=code,
                    admin_full_name="Dup",
                    admin_email=f"other-{tag}@factory.in",
                    password="AdminStrongPassword!1",
                )
            with pytest.raises(ValueError, match="already exists"):
                bootstrap_first_admin(
                    db,
                    factory_name="Dup Org",
                    factory_code=f"FAC2-{tag.upper()}",
                    admin_full_name="Dup",
                    admin_email=email,
                    password="AdminStrongPassword!1",
                )
    finally:
        engine.dispose()


@pytest.mark.integration
def test_full_auth_csrf_session_employee_and_rbac_flow() -> None:
    s = _make_settings()
    app = create_app(s)
    engine = build_engine(s)
    sf = build_session_factory(engine)
    tag = _uid()
    admin_email = f"fa-{tag}@factory.in"
    admin_pw = "AdminFactoryPass!2026"
    code_a = f"PLANTA-{tag.upper()}"
    code_b = f"PLANTB-{tag.upper()}"

    with sf() as db:
        org_a, _ = bootstrap_first_admin(
            db,
            factory_name=f"Plant A {tag}",
            factory_code=code_a,
            admin_full_name="Admin A",
            admin_email=admin_email,
            password=admin_pw,
        )
        org_b, admin_b = bootstrap_first_admin(
            db,
            factory_name=f"Plant B {tag}",
            factory_code=code_b,
            admin_full_name="Admin B",
            admin_email=f"fb-{tag}@factory.in",
            password=admin_pw,
        )
        org_a_id, org_b_id, admin_b_id = org_a.id, org_b.id, admin_b.id

    try:
        with TestClient(app) as client:
            # 1. Invalid login returns generic error
            bad = client.post(
                "/api/v1/auth/login",
                json={"email": admin_email, "password": "wrong-password"},
            )
            assert bad.status_code == 401
            assert bad.json()["error"]["message"] == "Invalid email or password."

            # 2. Valid login sets HttpOnly session cookie + readable CSRF cookie
            ok = client.post(
                "/api/v1/auth/login",
                json={"email": admin_email.upper(), "password": admin_pw},
            )
            assert ok.status_code == 200
            set_cookie_header = ok.headers.get("set-cookie", "").lower()
            assert "httponly" in set_cookie_header
            assert "samesite=lax" in set_cookie_header
            assert "traceroot_session=" in set_cookie_header
            assert "traceroot_csrf=" in set_cookie_header
            # Never leak password hash or raw tokens in JSON response body
            assert "password" not in ok.text.lower()
            assert "$argon2id$" not in ok.text
            assert client.cookies["traceroot_session"] not in ok.text
            assert ok.json()["active_organization"]["org_code"] == code_a

            # 3. Raw DB session stores SHA-256 hash only
            with sf() as db:
                stored = db.scalars(
                    select(UserSession).order_by(UserSession.created_at.desc())
                ).first()
                assert stored is not None
                assert stored.token_hash != client.cookies["traceroot_session"]
                assert len(stored.token_hash) == 64

            # 4. CSRF enforced on mutation
            no_csrf = client.post(
                "/api/v1/auth/switch-organization",
                json={"org_id": str(org_b_id)},
            )
            assert no_csrf.status_code == 403
            assert no_csrf.json()["error"]["code"] == "CSRF_INVALID"

            # 5. Cross-org switch rejected
            bad_switch = client.post(
                "/api/v1/auth/switch-organization",
                json={"org_id": str(org_b_id)},
                headers=_csrf(client),
            )
            assert bad_switch.status_code == 403

            # 6. Invite new employee (viewer) & activate offline
            emp_email = f"viewer-{tag}@factory.in"
            inv_res = client.post(
                "/api/v1/employees/invitations",
                json={
                    "email": emp_email,
                    "full_name": "Shop Viewer",
                    "role_codes": ["VIEWER"],
                    "employee_code": "EMP-01",
                },
                headers=_csrf(client),
            )
            assert inv_res.status_code == 201
            inv_token = inv_res.json()["activation_token"]
            assert "existing_global_account" not in inv_res.json()

            # Accept invitation with new password
            acc = client.post(
                "/api/v1/auth/accept-invitation",
                json={"token": inv_token, "password": "ViewerPassword!2026"},
            )
            assert acc.status_code == 200

            # Invite same global user into Org B using Admin B -> must NOT overwrite password!
            with TestClient(app) as client_b:
                lb = client_b.post(
                    "/api/v1/auth/login",
                    json={"email": f"fb-{tag}@factory.in", "password": admin_pw},
                )
                assert lb.status_code == 200
                inv_b = client_b.post(
                    "/api/v1/employees/invitations",
                    json={
                        "email": emp_email,
                        "full_name": "Shop Viewer",
                        "role_codes": ["PRODUCTION_MANAGER"],
                    },
                    headers=_csrf(client_b),
                )
                assert inv_b.status_code == 201
                assert "existing_global_account" not in inv_b.json()
                tok_b = inv_b.json()["activation_token"]

                # Wrong password must fail acceptance
                bad_acc = client_b.post(
                    "/api/v1/auth/accept-invitation",
                    json={"token": tok_b, "password": "WrongExistingPassword!"},
                )
                assert bad_acc.status_code == 401
                # Existing password succeeds
                ok_acc = client_b.post(
                    "/api/v1/auth/accept-invitation",
                    json={"token": tok_b, "password": "ViewerPassword!2026"},
                )
                assert ok_acc.status_code == 200

            # 7. Multi-org user switches between Org A (VIEWER) & Org B (PRODUCTION_MANAGER)
            with TestClient(app) as client_emp:
                le = client_emp.post(
                    "/api/v1/auth/login",
                    json={"email": emp_email, "password": "ViewerPassword!2026"},
                )
                assert le.status_code == 200
                assert le.json()["active_organization"] is None
                assert len(le.json()["available_organizations"]) == 2

                # Pick Org A (VIEWER)
                sa = client_emp.post(
                    "/api/v1/auth/switch-organization",
                    json={"org_id": str(org_a_id)},
                    headers=_csrf(client_emp),
                )
                assert sa.status_code == 200
                assert sa.json()["role_codes"] == ["VIEWER"]
                # VIEWER cannot list employees or assign roles
                assert client_emp.get("/api/v1/employees").status_code == 403

                # Switch to Org B (PRODUCTION_MANAGER)
                sb = client_emp.post(
                    "/api/v1/auth/switch-organization",
                    json={"org_id": str(org_b_id)},
                    headers=_csrf(client_emp),
                )
                assert sb.status_code == 200
                assert sb.json()["role_codes"] == ["PRODUCTION_MANAGER"]
                # PRODUCTION_MANAGER can read employees but CANNOT assign roles
                assert client_emp.get("/api/v1/employees").status_code == 200
                denied_role = client_emp.post(
                    f"/api/v1/employees/{sb.json()['active_organization']['membership_id']}/roles",
                    json={"role_code": "FACTORY_ADMIN"},
                    headers=_csrf(client_emp),
                )
                assert denied_role.status_code == 403

                # Password change rotates current session and revokes other sessions
                cp = client_emp.post(
                    "/api/v1/auth/change-password",
                    json={
                        "current_password": "ViewerPassword!2026",
                        "new_password": "NewViewerPassword!2027",
                    },
                    headers=_csrf(client_emp),
                )
                assert cp.status_code == 200
                assert client_emp.get("/api/v1/auth/me").status_code == 200

            # 8. Last admin protection (deactivate & remove role blocked)
            emps = client.get("/api/v1/employees").json()["items"]
            admin_mem_id = next(e["membership_id"] for e in emps if e["email"] == admin_email)
            deact = client.post(
                f"/api/v1/employees/{admin_mem_id}/deactivate",
                headers=_csrf(client),
            )
            assert deact.status_code == 409
            assert deact.json()["error"]["code"] == "LAST_ADMIN_PROTECTED"

            rem_role = client.delete(
                f"/api/v1/employees/{admin_mem_id}/roles/FACTORY_ADMIN",
                headers=_csrf(client),
            )
            assert rem_role.status_code == 409

            # 9. Audit logs contain zero secrets
            with sf() as db:
                logs = db.scalars(select(AuditLog)).all()
                assert len(logs) > 0
                for row in logs:
                    blob = f"{row.before_state} {row.after_state}".lower()
                    assert admin_pw.lower() not in blob
                    assert inv_token.lower() not in blob
                    assert "$argon2id$" not in blob

            # 10. Logout & logout-all revoke sessions
            sessions_res = client.get("/api/v1/auth/sessions")
            assert sessions_res.status_code == 200
            assert len(sessions_res.json()) >= 1
            lo = client.post("/api/v1/auth/logout", headers=_csrf(client))
            assert lo.status_code == 200
            assert client.get("/api/v1/auth/me").status_code == 401

        # 11. Inactive account & inactive org rejection + session expiration
        with sf() as db:
            u_b = db.get(User, admin_b_id)
            assert u_b is not None
            u_b.is_active = False
            db.commit()
        with TestClient(app) as c_dis:
            r_dis = c_dis.post(
                "/api/v1/auth/login",
                json={"email": f"fb-{tag}@factory.in", "password": admin_pw},
            )
            assert r_dis.status_code == 403
        with sf() as db:
            u_b = db.get(User, admin_b_id)
            assert u_b is not None
            u_b.is_active = True
            o_b = db.get(Organization, org_b_id)
            assert o_b is not None
            o_b.is_active = False
            db.commit()
        with TestClient(app) as c_org:
            r_org = c_org.post(
                "/api/v1/auth/login",
                json={"email": f"fb-{tag}@factory.in", "password": admin_pw},
            )
            assert r_org.status_code == 403

        # 12. Session expiry enforcement
        with TestClient(app) as c_exp:
            assert (
                c_exp.post(
                    "/api/v1/auth/login",
                    json={"email": admin_email, "password": admin_pw},
                ).status_code
                == 200
            )
            with sf() as db:
                import hashlib

                exp_hash = hashlib.sha256(
                    c_exp.cookies["traceroot_session"].encode("utf-8")
                ).hexdigest()
                past = utc_now() - timedelta(minutes=5)
                db.execute(
                    text(
                        "UPDATE user_sessions "
                        "SET created_at = :c, last_seen_at = :c, idle_expires_at = :p "
                        "WHERE token_hash = :th"
                    ),
                    {"c": past - timedelta(minutes=60), "p": past, "th": exp_hash},
                )
                db.commit()
            assert c_exp.get("/api/v1/auth/me").status_code == 401
    finally:
        engine.dispose()


@pytest.mark.integration
def test_login_rate_limiting_persists_in_postgresql() -> None:
    s = _make_settings(login_max_attempts=3)
    app = create_app(s)
    tag = _uid()
    email = f"ratelimit-{tag}@factory.in"
    with TestClient(app) as client:
        for _ in range(3):
            r = client.post(
                "/api/v1/auth/login", json={"email": email, "password": "wrong"}
            )
            assert r.status_code == 401
        locked = client.post(
            "/api/v1/auth/login", json={"email": email, "password": "wrong"}
        )
        assert locked.status_code == 429
        assert locked.json()["error"]["code"] == "TOO_MANY_ATTEMPTS"


@pytest.mark.integration
def test_concurrent_last_admin_deactivation_allows_only_one() -> None:
    s = _make_settings()
    engine = build_engine(s)
    sf = build_session_factory(engine)
    tag = _uid()

    with sf() as db:
        org, admin1 = bootstrap_first_admin(
            db,
            factory_name=f"Race Org {tag}",
            factory_code=f"RACE-{tag.upper()}",
            admin_full_name="Admin 1",
            admin_email=f"r1-{tag}@factory.in",
            password="StrongPassword!1",
        )
        admin2 = User(
            email=f"r2-{tag}@factory.in",
            full_name="Admin 2",
            password_hash=hash_password("StrongPassword!2"),
            account_status="ACTIVE",
            is_active=True,
        )
        db.add(admin2)
        db.flush()
        m1 = db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.org_id == org.id,
                OrganizationMembership.user_id == admin1.id,
            )
        )
        assert m1 is not None
        m2 = OrganizationMembership(org_id=org.id, user_id=admin2.id, is_active=True)
        db.add(m2)
        db.flush()
        fa_role = db.scalar(select(Role).where(Role.code == "FACTORY_ADMIN"))
        assert fa_role is not None
        db.add(
            RoleAssignment(
                org_id=org.id,
                membership_id=m2.id,
                role_id=fa_role.id,
                assigned_by_user_id=admin1.id,
            )
        )
        db.commit()
        org_id, m1_id, m2_id, actor_id = org.id, m1.id, m2.id, admin1.id

    def _deactivate(target_mem_id: uuid.UUID) -> str:
        with sf() as local_db:
            try:
                set_membership_active(
                    local_db,
                    org_id=org_id,
                    membership_id=target_mem_id,
                    is_active=False,
                    actor_user_id=actor_id,
                    request_id="race-test",
                )
                return "DEACTIVATED"
            except AuthError as exc:
                return exc.code

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(_deactivate, [m1_id, m2_id]))
        assert sorted(results) == ["DEACTIVATED", "LAST_ADMIN_PROTECTED"]
    finally:
        engine.dispose()
