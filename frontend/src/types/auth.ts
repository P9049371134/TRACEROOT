export interface UserProfile {
  id: string;
  email: string;
  full_name: string;
  phone: string | null;
  account_status: string;
}

export interface OrgSummary {
  org_id: string;
  org_code: string;
  org_name: string;
  membership_id: string;
  role_codes: string[];
  permissions: string[];
  is_active: boolean;
  timezone?: string;
}

export interface AuthMeResponse {
  user: UserProfile;
  active_organization: OrgSummary | null;
  available_organizations: OrgSummary[];
  role_codes: string[];
  permissions: string[];
  session_id: string;
  factory_today?: string;
}

export interface SessionInfo {
  id: string;
  active_org_id: string | null;
  created_at: string;
  last_seen_at: string;
  idle_expires_at: string;
  absolute_expires_at: string;
  user_agent: string | null;
  ip_address: string | null;
  is_current: boolean;
}

export interface RoleDTO {
  id: string;
  code: string;
  name: string;
  description: string | null;
  permissions: string[];
}

export interface EmployeeSummary {
  membership_id: string;
  user_id: string;
  email: string;
  full_name: string;
  phone: string | null;
  employee_code: string | null;
  job_title: string | null;
  account_status: string;
  membership_active: boolean;
  role_codes: string[];
  permissions: string[];
  last_login_at: string | null;
  created_at: string;
}

export interface EmployeeListResponse {
  items: EmployeeSummary[];
  total: number;
  page: number;
  page_size: number;
}

export interface InvitationCreatedResponse {
  invitation_id: string;
  email: string;
  full_name: string;
  expires_at: string;
  activation_token: string;
}
