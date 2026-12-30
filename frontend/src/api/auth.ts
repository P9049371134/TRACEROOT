import { apiRequest } from './client';
import type {
  AuthMeResponse,
  EmployeeListResponse,
  EmployeeSummary,
  InvitationCreatedResponse,
  RoleDTO,
  SessionInfo,
} from '../types/auth';

export async function fetchMe(): Promise<AuthMeResponse> {
  const { data } = await apiRequest<AuthMeResponse>('/auth/me', {
    suppressAuthRedirect: true,
  });
  return data;
}

export async function loginRequest(email: string, password: string): Promise<AuthMeResponse> {
  const { data } = await apiRequest<AuthMeResponse>('/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
    suppressAuthRedirect: true,
  });
  return data;
}

export async function logoutRequest(): Promise<void> {
  await apiRequest('/auth/logout', { method: 'POST' });
}

export async function logoutAllRequest(): Promise<{ revoked_sessions: number }> {
  const { data } = await apiRequest<{ revoked_sessions: number }>('/auth/logout-all', {
    method: 'POST',
  });
  return data;
}

export async function switchOrganizationRequest(orgId: string): Promise<AuthMeResponse> {
  const { data } = await apiRequest<AuthMeResponse>('/auth/switch-organization', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ org_id: orgId }),
  });
  return data;
}

export async function changePasswordRequest(
  currentPassword: string,
  newPassword: string,
): Promise<{ revoked_other_sessions: number }> {
  const { data } = await apiRequest<{ revoked_other_sessions: number }>('/auth/change-password', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      current_password: currentPassword,
      new_password: newPassword,
    }),
  });
  return data;
}

export async function fetchSessions(): Promise<SessionInfo[]> {
  const { data } = await apiRequest<SessionInfo[]>('/auth/sessions');
  return data;
}

export async function revokeSessionRequest(sessionId: string): Promise<void> {
  await apiRequest(`/auth/sessions/${encodeURIComponent(sessionId)}`, {
    method: 'DELETE',
  });
}

export async function acceptInvitationRequest(
  token: string,
  password: string,
): Promise<{ status: string; email: string; organization_code: string; organization_name: string }> {
  const { data } = await apiRequest<{
    status: string;
    email: string;
    organization_code: string;
    organization_name: string;
  }>('/auth/accept-invitation', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token, password }),
    suppressAuthRedirect: true,
  });
  return data;
}

export async function fetchRoles(): Promise<RoleDTO[]> {
  const { data } = await apiRequest<RoleDTO[]>('/employees/roles');
  return data;
}

export async function fetchEmployees(page = 1, pageSize = 25): Promise<EmployeeListResponse> {
  const { data } = await apiRequest<EmployeeListResponse>(
    `/employees?page=${page}&page_size=${pageSize}`,
  );
  return data;
}

export async function inviteEmployeeRequest(payload: {
  email: string;
  full_name: string;
  role_codes: string[];
  employee_code?: string;
  job_title?: string;
  notes?: string;
}): Promise<InvitationCreatedResponse> {
  const { data } = await apiRequest<InvitationCreatedResponse>('/employees/invitations', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export async function setEmployeeActiveRequest(
  membershipId: string,
  active: boolean,
): Promise<EmployeeSummary> {
  const action = active ? 'activate' : 'deactivate';
  const { data } = await apiRequest<EmployeeSummary>(
    `/employees/${encodeURIComponent(membershipId)}/${action}`,
    { method: 'POST' },
  );
  return data;
}

export async function assignEmployeeRoleRequest(
  membershipId: string,
  roleCode: string,
): Promise<EmployeeSummary> {
  const { data } = await apiRequest<EmployeeSummary>(
    `/employees/${encodeURIComponent(membershipId)}/roles`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ role_code: roleCode }),
    },
  );
  return data;
}

export async function removeEmployeeRoleRequest(
  membershipId: string,
  roleCode: string,
): Promise<EmployeeSummary> {
  const { data } = await apiRequest<EmployeeSummary>(
    `/employees/${encodeURIComponent(membershipId)}/roles/${encodeURIComponent(roleCode)}`,
    { method: 'DELETE' },
  );
  return data;
}

export interface InvitationSummary {
  id: string;
  email: string;
  full_name: string;
  employee_code: string | null;
  job_title: string | null;
  status: string;
  expires_at: string;
  accepted_at: string | null;
  created_at: string;
}

export async function fetchInvitations(): Promise<InvitationSummary[]> {
  const { data } = await apiRequest<InvitationSummary[]>('/employees/invitations');
  return data;
}

export async function revokeInvitationRequest(invitationId: string): Promise<InvitationSummary> {
  const { data } = await apiRequest<InvitationSummary>(
    `/employees/invitations/${encodeURIComponent(invitationId)}/revoke`,
    { method: 'POST' },
  );
  return data;
}

export async function updateEmployeeRequest(
  membershipId: string,
  payload: { employee_code?: string; job_title?: string },
): Promise<EmployeeSummary> {
  const { data } = await apiRequest<EmployeeSummary>(
    `/employees/${encodeURIComponent(membershipId)}`,
    {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  );
  return data;
}
