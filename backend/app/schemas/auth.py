"""Pydantic schemas for authentication, sessions, organizations, and employees."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=256)


class OrgSummaryDTO(BaseModel):
    org_id: uuid.UUID
    org_code: str
    org_name: str
    membership_id: uuid.UUID
    role_codes: list[str]
    permissions: list[str]
    is_active: bool
    timezone: str = "Asia/Kolkata"


class UserProfileDTO(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    phone: str | None = None
    account_status: str


class AuthMeResponse(BaseModel):
    user: UserProfileDTO
    active_organization: OrgSummaryDTO | None = None
    available_organizations: list[OrgSummaryDTO]
    role_codes: list[str]
    permissions: list[str]
    session_id: uuid.UUID
    factory_today: str = ""


class SwitchOrgRequest(BaseModel):
    org_id: uuid.UUID


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=256)
    new_password: str = Field(..., min_length=8, max_length=256)


class SessionInfoDTO(BaseModel):
    id: uuid.UUID
    active_org_id: uuid.UUID | None = None
    created_at: str
    last_seen_at: str
    idle_expires_at: str
    absolute_expires_at: str
    user_agent: str | None = None
    ip_address: str | None = None
    is_current: bool


class RoleDTO(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    description: str | None = None
    permissions: list[str]


class EmployeeSummaryDTO(BaseModel):
    membership_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str
    phone: str | None = None
    employee_code: str | None = None
    job_title: str | None = None
    account_status: str
    membership_active: bool
    role_codes: list[str]
    permissions: list[str]
    last_login_at: str | None = None
    created_at: str


class EmployeeListResponse(BaseModel):
    items: list[EmployeeSummaryDTO]
    total: int
    page: int
    page_size: int


class CreateInvitationRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    full_name: str = Field(..., min_length=1, max_length=200)
    role_codes: list[str] = Field(..., min_length=1)
    employee_code: str | None = Field(default=None, max_length=64)
    job_title: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)


class InvitationCreatedResponse(BaseModel):
    invitation_id: uuid.UUID
    email: str
    full_name: str
    expires_at: str
    # Returned ONCE so the admin can share offline; only its SHA-256 hash is stored.
    activation_token: str


class InvitationSummaryDTO(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    employee_code: str | None = None
    job_title: str | None = None
    status: str
    expires_at: str
    accepted_at: str | None = None
    created_at: str


class AcceptInvitationRequest(BaseModel):
    token: str = Field(..., min_length=16, max_length=256)
    password: str = Field(..., min_length=1, max_length=256)


class UpdateEmployeeRequest(BaseModel):
    employee_code: str | None = Field(default=None, max_length=64)
    job_title: str | None = Field(default=None, max_length=120)


class RoleChangeRequest(BaseModel):
    role_code: str = Field(..., min_length=1, max_length=64)
