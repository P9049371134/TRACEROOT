import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState, type FormEvent } from 'react';
import {
  assignEmployeeRoleRequest,
  fetchEmployees,
  fetchInvitations,
  fetchRoles,
  inviteEmployeeRequest,
  removeEmployeeRoleRequest,
  revokeInvitationRequest,
  setEmployeeActiveRequest,
} from '../api/auth';
import { ApiClientError } from '../api/client';
import { PaginationBar } from '../components/PaginationBar';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type { InvitationCreatedResponse } from '../types/auth';

export function EmployeesPage() {
  const { auth, hasPermission } = useAuth();
  const queryClient = useQueryClient();
  const orgId = auth?.active_organization?.org_id ?? 'none';

  const [page, setPage] = useState(1);
  const [showInvite, setShowInvite] = useState(false);
  const [invEmail, setInvEmail] = useState('');
  const [invName, setInvName] = useState('');
  const [invCode, setInvCode] = useState('');
  const [invTitle, setInvTitle] = useState('');
  const [invRoles, setInvRoles] = useState<string[]>(['VIEWER']);
  const [createdInvite, setCreatedInvite] = useState<InvitationCreatedResponse | null>(null);
  const [inviting, setInviting] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const employeesQuery = useQuery({
    queryKey: ['employees', orgId, page],
    queryFn: () => fetchEmployees(page, 25),
  });

  const rolesQuery = useQuery({
    queryKey: ['roles', orgId],
    queryFn: fetchRoles,
  });

  const invitationsQuery = useQuery({
    queryKey: ['invitations', orgId],
    queryFn: fetchInvitations,
  });

  const revokeInvMutation = useMutation({
    mutationFn: revokeInvitationRequest,
    onSuccess: async () => {
      setError(null);
      setMsg('Invitation revoked.');
      await queryClient.invalidateQueries({ queryKey: ['invitations', orgId] });
    },
    onError: (err) => {
      setMsg(null);
      setError(err instanceof ApiClientError ? err.message : 'Revoke failed.');
    },
  });

  const invalidate = async () => {
    await queryClient.invalidateQueries({ queryKey: ['employees', orgId] });
  };

  const toggleActiveMutation = useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) =>
      setEmployeeActiveRequest(id, active),
    onSuccess: async (_d, vars) => {
      setError(null);
      setMsg(vars.active ? 'Employee activated.' : 'Employee deactivated.');
      await invalidate();
    },
    onError: (err) => {
      setMsg(null);
      setError(err instanceof ApiClientError ? err.message : 'Action failed.');
    },
  });

  const assignRoleMutation = useMutation({
    mutationFn: ({ id, roleCode }: { id: string; roleCode: string }) =>
      assignEmployeeRoleRequest(id, roleCode),
    onSuccess: async () => {
      setError(null);
      setMsg('Role assigned.');
      await invalidate();
    },
    onError: (err) => {
      setMsg(null);
      setError(err instanceof ApiClientError ? err.message : 'Role update failed.');
    },
  });

  const removeRoleMutation = useMutation({
    mutationFn: ({ id, roleCode }: { id: string; roleCode: string }) =>
      removeEmployeeRoleRequest(id, roleCode),
    onSuccess: async () => {
      setError(null);
      setMsg('Role removed.');
      await invalidate();
    },
    onError: (err) => {
      setMsg(null);
      setError(err instanceof ApiClientError ? err.message : 'Role removal failed.');
    },
  });

  const handleInvite = async (ev: FormEvent) => {
    ev.preventDefault();
    if (inviting) return;
    if (invRoles.length === 0) {
      setError('Select at least one initial role.');
      return;
    }
    setError(null);
    setMsg(null);
    setInviting(true);
    try {
      const res = await inviteEmployeeRequest({
        email: invEmail.trim(),
        full_name: invName.trim(),
        role_codes: invRoles,
        employee_code: invCode.trim() || undefined,
        job_title: invTitle.trim() || undefined,
      });
      setCreatedInvite(res);
      setInvEmail('');
      setInvName('');
      setInvCode('');
      setInvTitle('');
      setInvRoles(['VIEWER']);
      await queryClient.invalidateQueries({ queryKey: ['invitations', orgId] });
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : 'Could not create invitation.');
    } finally {
      setInviting(false);
    }
  };

  const canCreate = hasPermission('employees.create');
  const canManage = hasPermission('employees.manage');
  const canAssign = hasPermission('employees.assign_roles');

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy">Employees &amp; Access</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Factory-scoped personnel, memberships, and role-based access control.
          </p>
        </div>
        {canCreate && (
          <button
            type="button"
            onClick={() => {
              setShowInvite((v) => !v);
              setCreatedInvite(null);
              setError(null);
            }}
            className="rounded bg-navy px-4 py-2 text-sm font-semibold text-white hover:bg-navy-hover"
          >
            {showInvite ? 'Close onboarding' : '+ Onboard employee'}
          </button>
        )}
      </div>

      {msg && (
        <div className="rounded border border-status-ok/40 bg-[#def5e7] px-4 py-2.5 text-xs text-[#14693a]">
          {msg}
        </div>
      )}
      {error && (
        <div role="alert" className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2.5 text-xs text-[#8f1d1d]">
          {error}
        </div>
      )}
      {rolesQuery.isError && (
        <div role="alert" className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2.5 text-xs text-[#8f1d1d]">
          Unable to load factory roles.
        </div>
      )}
      {invitationsQuery.isError && (
        <div role="alert" className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2.5 text-xs text-[#8f1d1d]">
          Unable to load employee invitations.
        </div>
      )}

      {showInvite && (
        <section className="rounded-md border border-steel-line bg-white p-5">
          <h2 className="text-sm font-semibold text-navy">
            Create offline one-time invitation
          </h2>
          {createdInvite ? (
            <div className="mt-3 space-y-3">
              <div className="rounded border border-status-ok/40 bg-[#def5e7] p-3 text-xs text-[#14693a]">
                Invitation created for <strong>{createdInvite.email}</strong>. Existing accounts must confirm with their current password.
                <div className="mt-2 font-semibold">
                  One-time activation token (shown ONCE — share securely offline):
                </div>
                <code className="mt-1 block break-all rounded bg-white p-2 font-mono text-xs text-navy">
                  {createdInvite.activation_token}
                </code>
              </div>
              <button
                type="button"
                onClick={() => setCreatedInvite(null)}
                className="rounded border border-steel-strong px-3 py-1.5 text-xs font-semibold hover:bg-steel"
              >
                Create another invitation
              </button>
            </div>
          ) : (
            <form onSubmit={(e) => void handleInvite(e)} className="mt-3 grid gap-3 sm:grid-cols-2">
              <label className="text-xs font-semibold text-[#3a4558]">
                Full name *
                <input
                  required
                  value={invName}
                  onChange={(e) => setInvName(e.target.value)}
                  className="mt-1 w-full rounded border border-steel-strong px-3 py-1.5 text-sm font-normal"
                />
              </label>
              <label className="text-xs font-semibold text-[#3a4558]">
                Work email *
                <input
                  type="email"
                  required
                  value={invEmail}
                  onChange={(e) => setInvEmail(e.target.value)}
                  className="mt-1 w-full rounded border border-steel-strong px-3 py-1.5 text-sm font-normal"
                />
              </label>
              <label className="text-xs font-semibold text-[#3a4558]">
                Employee code
                <input
                  value={invCode}
                  onChange={(e) => setInvCode(e.target.value)}
                  className="mt-1 w-full rounded border border-steel-strong px-3 py-1.5 text-sm font-normal"
                />
              </label>
              <label className="text-xs font-semibold text-[#3a4558]">
                Job title
                <input
                  value={invTitle}
                  onChange={(e) => setInvTitle(e.target.value)}
                  className="mt-1 w-full rounded border border-steel-strong px-3 py-1.5 text-sm font-normal"
                />
              </label>
              <div className="sm:col-span-2">
                <span className="block text-xs font-semibold text-[#3a4558]">Initial roles *</span>
                <div className="mt-1.5 flex flex-wrap gap-2">
                  {(rolesQuery.data ?? []).map((r) => {
                    const checked = invRoles.includes(r.code);
                    return (
                      <label
                        key={r.code}
                        className="flex cursor-pointer items-center gap-1.5 rounded border border-steel-line px-2.5 py-1 text-xs"
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() =>
                            setInvRoles((prev) =>
                              checked ? prev.filter((c) => c !== r.code) : [...prev, r.code],
                            )
                          }
                        />
                        {r.name}
                      </label>
                    );
                  })}
                </div>
              </div>
              <div className="sm:col-span-2">
                <button
                  type="submit"
                  disabled={inviting || invRoles.length === 0}
                  className="rounded bg-[#059669] px-4 py-2 text-sm font-semibold text-white hover:bg-[#047857] disabled:opacity-50"
                >
                  {inviting ? 'Generating…' : 'Generate activation token'}
                </button>
              </div>
            </form>
          )}
        </section>
      )}

      <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
        {employeesQuery.isLoading ? (
          <p className="p-4 text-sm text-ink-muted">Loading employees…</p>
        ) : employeesQuery.isError ? (
          <p className="p-4 text-sm text-status-err">Unable to load employee list.</p>
        ) : (
          <table className="w-full border-collapse text-left text-sm">
            <thead>
              <tr className="border-b border-steel-line bg-steel text-xs uppercase tracking-wide text-[#3a4558]">
                <th className="px-4 py-2.5">Employee</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Roles</th>
                <th className="px-4 py-2.5">Permissions</th>
                {(canManage || canAssign) && <th className="px-4 py-2.5 text-right">Actions</th>}
              </tr>
            </thead>
            <tbody>
              {(employeesQuery.data?.items ?? []).map((emp) => (
                <tr key={emp.membership_id} className="border-b border-steel-bg align-top">
                  <td className="px-4 py-3">
                    <div className="font-semibold text-navy">{emp.full_name}</div>
                    <div className="text-xs text-ink-muted">{emp.email}</div>
                    {(emp.employee_code || emp.job_title) && (
                      <div className="mt-0.5 text-[11px] text-ink-muted">
                        {[emp.employee_code, emp.job_title].filter(Boolean).join(' · ')}
                      </div>
                    )}
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge tone={emp.membership_active ? 'ok' : 'err'}>
                      {emp.membership_active ? 'Active' : 'Inactive'}
                    </StatusBadge>
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex flex-wrap gap-1.5">
                      {emp.role_codes.map((rc) => (
                        <span
                          key={rc}
                          className="inline-flex items-center gap-1 rounded-full bg-steel px-2 py-0.5 text-[11px] font-semibold text-[#3a4558]"
                        >
                          {rc}
                          {canAssign && (
                            <button
                              type="button"
                              disabled={removeRoleMutation.isPending || assignRoleMutation.isPending}
                              aria-label={`Remove ${rc} from ${emp.full_name}`}
                              onClick={() =>
                                removeRoleMutation.mutate({
                                  id: emp.membership_id,
                                  roleCode: rc,
                                })
                              }
                              className="ml-0.5 text-status-err hover:font-bold disabled:opacity-40"
                            >
                              ×
                            </button>
                          )}
                        </span>
                      ))}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-xs text-ink-muted">
                    {emp.permissions.length} granted
                  </td>
                  {(canManage || canAssign) && (
                    <td className="px-4 py-3 text-right">
                      <div className="flex flex-wrap justify-end gap-2">
                        {canAssign && (
                          <select
                            aria-label={`Add role to ${emp.full_name}`}
                            defaultValue=""
                            disabled={assignRoleMutation.isPending || removeRoleMutation.isPending}
                            onChange={(e) => {
                              if (e.target.value) {
                                assignRoleMutation.mutate({
                                  id: emp.membership_id,
                                  roleCode: e.target.value,
                                });
                                e.target.value = '';
                              }
                            }}
                            className="rounded border border-steel-strong bg-white px-2 py-1 text-xs disabled:opacity-50"
                          >
                            <option value="">+ Add role</option>
                            {(rolesQuery.data ?? [])
                              .filter((r) => !emp.role_codes.includes(r.code))
                              .map((r) => (
                                <option key={r.code} value={r.code}>
                                  {r.name}
                                </option>
                              ))}
                          </select>
                        )}
                        {canManage && (
                          <button
                            type="button"
                            disabled={toggleActiveMutation.isPending}
                            onClick={() =>
                              toggleActiveMutation.mutate({
                                id: emp.membership_id,
                                active: !emp.membership_active,
                              })
                            }
                            className="rounded border border-steel-strong px-2.5 py-1 text-xs font-semibold hover:bg-steel disabled:opacity-50"
                          >
                            {emp.membership_active ? 'Deactivate' : 'Activate'}
                          </button>
                        )}
                      </div>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {employeesQuery.data && employeesQuery.data.total > 0 && (
          <PaginationBar
            page={page}
            pageSize={25}
            total={employeesQuery.data.total}
            onPageChange={setPage}
            disabled={employeesQuery.isFetching}
          />
        )}
      </div>

      {(invitationsQuery.data ?? []).length > 0 && (
        <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
          <h2 className="border-b border-steel-line px-4 py-3 text-sm font-semibold text-navy">
            Employee Invitations
          </h2>
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                <th className="px-4 py-2">Employee</th>
                <th className="px-4 py-2">Status</th>
                {canManage && <th className="px-4 py-2 text-right">Action</th>}
              </tr>
            </thead>
            <tbody>
              {(invitationsQuery.data ?? []).map((inv) => (
                <tr key={inv.id} className="border-b border-steel-bg">
                  <td className="px-4 py-2">
                    <div className="font-semibold text-navy">{inv.full_name}</div>
                    <div className="text-ink-muted">{inv.email}</div>
                  </td>
                  <td className="px-4 py-2">
                    <StatusBadge tone={inv.status === 'PENDING' ? 'warn' : inv.status === 'ACCEPTED' ? 'ok' : 'neutral'}>
                      {inv.status}
                    </StatusBadge>
                  </td>
                  {canManage && (
                    <td className="px-4 py-2 text-right">
                      {inv.status === 'PENDING' && (
                        <button
                          type="button"
                          disabled={revokeInvMutation.isPending}
                          onClick={() => revokeInvMutation.mutate(inv.id)}
                          className="rounded border border-steel-strong px-2.5 py-1 text-xs font-semibold hover:bg-steel disabled:opacity-50"
                        >
                          Revoke
                        </button>
                      )}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
