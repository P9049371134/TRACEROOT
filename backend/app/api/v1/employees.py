"""Organization-scoped employee management, onboarding, and role assignment APIs."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, get_settings_dep, require_permission
from app.core.audit import record_audit_event
from app.core.config import Settings
from app.models.auth import EmployeeInvitation
from app.models.organization import OrganizationMembership, User
from app.schemas.auth import (
    CreateInvitationRequest,
    EmployeeListResponse,
    EmployeeSummaryDTO,
    InvitationCreatedResponse,
    InvitationSummaryDTO,
    RoleChangeRequest,
    RoleDTO,
    UpdateEmployeeRequest,
)
from app.services.auth_service import AuthError
from app.services.employee_service import (
    assign_role_to_membership,
    create_employee_invitation,
    get_membership_or_404,
    list_roles_with_permissions,
    remove_role_from_membership,
    serialize_employee_summary,
    set_membership_active,
)

router = APIRouter(prefix="/employees", tags=["employees"])


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@router.get("/roles", response_model=list[RoleDTO])
def get_available_roles(
    _ctx: AuthContext = Depends(require_permission("employees.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[RoleDTO]:
    return [RoleDTO(**r) for r in list_roles_with_permissions(db)]


@router.get("", response_model=EmployeeListResponse)
def list_employees(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("employees.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> EmployeeListResponse:
    assert ctx.organization is not None
    org_id = ctx.organization.id

    total = int(
        db.scalar(
            select(func.count(OrganizationMembership.id)).where(
                OrganizationMembership.org_id == org_id
            )
        )
        or 0
    )
    rows = db.execute(
        select(OrganizationMembership, User)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(OrganizationMembership.org_id == org_id)
        .order_by(User.full_name.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    items = [
        EmployeeSummaryDTO(**serialize_employee_summary(db, org_id, mem, usr))
        for mem, usr in rows
    ]
    return EmployeeListResponse(items=items, total=total, page=page, page_size=page_size)


@router.get("/invitations", response_model=list[InvitationSummaryDTO])
def list_invitations(
    ctx: AuthContext = Depends(require_permission("employees.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[InvitationSummaryDTO]:
    assert ctx.organization is not None
    rows = db.scalars(
        select(EmployeeInvitation)
        .where(EmployeeInvitation.org_id == ctx.organization.id)
        .order_by(EmployeeInvitation.created_at.desc())
        .limit(100)
    ).all()
    return [
        InvitationSummaryDTO(
            id=inv.id,
            email=inv.email,
            full_name=inv.full_name,
            employee_code=inv.employee_code,
            job_title=inv.job_title,
            status=inv.status,
            expires_at=inv.expires_at.isoformat(),
            accepted_at=inv.accepted_at.isoformat() if inv.accepted_at else None,
            created_at=inv.created_at.isoformat(),
        )
        for inv in rows
    ]


@router.post("/invitations/{invitation_id}/revoke", response_model=InvitationSummaryDTO)
def revoke_invitation(
    invitation_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("employees.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> InvitationSummaryDTO:
    from app.services.auth_service import AuthError

    assert ctx.organization is not None
    inv = db.scalar(
        select(EmployeeInvitation)
        .where(
            EmployeeInvitation.id == invitation_id,
            EmployeeInvitation.org_id == ctx.organization.id,
        )
        .with_for_update()
    )
    if inv is None:
        raise AuthError(404, "INVITATION_NOT_FOUND", "Invitation not found.")
    if inv.status != "PENDING":
        raise AuthError(
            409, "INVITATION_NOT_PENDING", f"Invitation cannot be revoked (status: {inv.status})."
        )
    inv.status = "REVOKED"
    record_audit_event(
        db,
        action="EMPLOYEE_INVITATION_REVOKED",
        entity_type="employee_invitation",
        org_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        entity_id=inv.id,
        request_id=_request_id(request),
        after_state={"email": inv.email, "status": "REVOKED"},
    )
    db.commit()
    return InvitationSummaryDTO(
        id=inv.id,
        email=inv.email,
        full_name=inv.full_name,
        employee_code=inv.employee_code,
        job_title=inv.job_title,
        status=inv.status,
        expires_at=inv.expires_at.isoformat(),
        accepted_at=inv.accepted_at.isoformat() if inv.accepted_at else None,
        created_at=inv.created_at.isoformat(),
    )


@router.get("/{membership_id}", response_model=EmployeeSummaryDTO)
def get_employee(
    membership_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("employees.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> EmployeeSummaryDTO:
    assert ctx.organization is not None
    mem, usr = get_membership_or_404(db, ctx.organization.id, membership_id)
    return EmployeeSummaryDTO(**serialize_employee_summary(db, ctx.organization.id, mem, usr))


@router.post("/invitations", response_model=InvitationCreatedResponse, status_code=201)
def invite_employee(
    payload: CreateInvitationRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("employees.create")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
) -> InvitationCreatedResponse:
    assert ctx.organization is not None
    if payload.role_codes and "employees.assign_roles" not in ctx.permissions:
        raise AuthError(
            403,
            "FORBIDDEN",
            "Permission employees.assign_roles is required to assign roles on invitation.",
        )
    inv, raw_token, _existed = create_employee_invitation(
        db,
        org_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        email=payload.email,
        full_name=payload.full_name,
        role_codes=payload.role_codes,
        employee_code=payload.employee_code,
        job_title=payload.job_title,
        notes=payload.notes,
        settings=settings,
        request_id=_request_id(request),
    )
    return InvitationCreatedResponse(
        invitation_id=inv.id,
        email=inv.email,
        full_name=inv.full_name,
        expires_at=inv.expires_at.isoformat(),
        activation_token=raw_token,
    )


@router.patch("/{membership_id}", response_model=EmployeeSummaryDTO)
def update_employee(
    membership_id: uuid.UUID,
    payload: UpdateEmployeeRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("employees.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> EmployeeSummaryDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    mem, usr = get_membership_or_404(db, org_id, membership_id)

    before = {"employee_code": mem.employee_code, "job_title": mem.job_title}
    if payload.employee_code is not None:
        mem.employee_code = payload.employee_code.strip() or None
    if payload.job_title is not None:
        mem.job_title = payload.job_title.strip() or None
    after = {"employee_code": mem.employee_code, "job_title": mem.job_title}

    record_audit_event(
        db,
        action="EMPLOYEE_UPDATED",
        entity_type="organization_membership",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=mem.id,
        request_id=_request_id(request),
        before_state=before,
        after_state=after,
    )
    db.commit()
    return EmployeeSummaryDTO(**serialize_employee_summary(db, org_id, mem, usr))


@router.post("/{membership_id}/activate", response_model=EmployeeSummaryDTO)
def activate_employee(
    membership_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("employees.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> EmployeeSummaryDTO:
    assert ctx.organization is not None
    mem, usr = set_membership_active(
        db,
        org_id=ctx.organization.id,
        membership_id=membership_id,
        is_active=True,
        actor_user_id=ctx.user.id,
        request_id=_request_id(request),
    )
    return EmployeeSummaryDTO(**serialize_employee_summary(db, ctx.organization.id, mem, usr))


@router.post("/{membership_id}/deactivate", response_model=EmployeeSummaryDTO)
def deactivate_employee(
    membership_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("employees.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> EmployeeSummaryDTO:
    assert ctx.organization is not None
    mem, usr = set_membership_active(
        db,
        org_id=ctx.organization.id,
        membership_id=membership_id,
        is_active=False,
        actor_user_id=ctx.user.id,
        request_id=_request_id(request),
    )
    return EmployeeSummaryDTO(**serialize_employee_summary(db, ctx.organization.id, mem, usr))


@router.post("/{membership_id}/roles", response_model=EmployeeSummaryDTO)
def assign_role(
    membership_id: uuid.UUID,
    payload: RoleChangeRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("employees.assign_roles")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> EmployeeSummaryDTO:
    assert ctx.organization is not None
    assign_role_to_membership(
        db,
        org_id=ctx.organization.id,
        membership_id=membership_id,
        role_code=payload.role_code.strip().upper(),
        actor_user_id=ctx.user.id,
        request_id=_request_id(request),
    )
    mem, usr = get_membership_or_404(db, ctx.organization.id, membership_id)
    return EmployeeSummaryDTO(**serialize_employee_summary(db, ctx.organization.id, mem, usr))


@router.delete("/{membership_id}/roles/{role_code}", response_model=EmployeeSummaryDTO)
def remove_role(
    membership_id: uuid.UUID,
    role_code: str,
    request: Request,
    ctx: AuthContext = Depends(require_permission("employees.assign_roles")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> EmployeeSummaryDTO:
    assert ctx.organization is not None
    remove_role_from_membership(
        db,
        org_id=ctx.organization.id,
        membership_id=membership_id,
        role_code=role_code.strip().upper(),
        actor_user_id=ctx.user.id,
        request_id=_request_id(request),
    )
    mem, usr = get_membership_or_404(db, ctx.organization.id, membership_id)
    return EmployeeSummaryDTO(**serialize_employee_summary(db, ctx.organization.id, mem, usr))
