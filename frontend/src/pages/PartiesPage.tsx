import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState, type FormEvent } from 'react';
import { createParty, fetchParties, updateParty } from '../api/inventory';
import { ApiClientError } from '../api/client';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type { PartyDTO } from '../types/inventory';

interface PartiesPageProps {
  kind: 'suppliers' | 'customers';
  title: string;
  singular: string;
  managePermission: string;
}

export function PartiesPage({ kind, title, singular, managePermission }: PartiesPageProps) {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const queryClient = useQueryClient();
  const canManage = hasPermission(managePermission);

  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [showForm, setShowForm] = useState(false);
  const [editing, setEditing] = useState<PartyDTO | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({
    company_name: '',
    contact_person: '',
    contact_phone: '',
    contact_email: '',
    gstin: '',
    city: '',
    state: '',
    address: '',
  });

  const query = useQuery({
    queryKey: [kind, orgId, search, page],
    queryFn: () => fetchParties(kind, { search, page }),
  });

  const resetForm = () => {
    setEditing(null);
    setForm({
      company_name: '',
      contact_person: '',
      contact_phone: '',
      contact_email: '',
      gstin: '',
      city: '',
      state: '',
      address: '',
    });
    setShowForm(false);
    setError(null);
  };

  const openEdit = (p: PartyDTO) => {
    setEditing(p);
    setForm({
      company_name: p.company_name,
      contact_person: p.contact_person ?? '',
      contact_phone: p.contact_phone ?? '',
      contact_email: p.contact_email ?? '',
      gstin: p.gstin ?? '',
      city: p.city ?? '',
      state: p.state ?? '',
      address: p.address ?? '',
    });
    setShowForm(true);
    setError(null);
  };

  const saveMutation = useMutation({
    mutationFn: async () => {
      const payload: Record<string, unknown> = {
        company_name: form.company_name.trim(),
        contact_person: form.contact_person.trim() || null,
        contact_phone: form.contact_phone.trim() || null,
        contact_email: form.contact_email.trim() || null,
        gstin: form.gstin.trim() || null,
        city: form.city.trim() || null,
        state: form.state.trim() || null,
        address: form.address.trim() || null,
      };
      if (editing) {
        return updateParty(kind, editing.id, { ...payload, version: editing.version });
      }
      return createParty(kind, payload);
    },
    onSuccess: async () => {
      setMsg(editing ? `${singular} updated.` : `${singular} created.`);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: [kind, orgId] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard', orgId] }),
      ]);
      resetForm();
    },
    onError: (err) => {
      setMsg(null);
      setError(err instanceof ApiClientError ? err.message : 'Save failed.');
    },
  });

  const toggleMutation = useMutation({
    mutationFn: (p: PartyDTO) =>
      updateParty(kind, p.id, { version: p.version, is_active: !p.is_active }),
    onSuccess: async (_d, p) => {
      setError(null);
      setMsg(p.is_active ? `${singular} archived.` : `${singular} activated.`);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: [kind, orgId] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard', orgId] }),
      ]);
    },
    onError: (err) => {
      setMsg(null);
      setError(err instanceof ApiClientError ? err.message : 'Update failed.');
    },
  });

  const handleSubmit = (ev: FormEvent) => {
    ev.preventDefault();
    setError(null);
    if (!form.company_name.trim()) {
      setError('Company name is required.');
      return;
    }
    if (form.gstin.trim() && form.gstin.trim().length !== 15) {
      setError('GSTIN must be exactly 15 characters (or leave blank).');
      return;
    }
    saveMutation.mutate();
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy">{title}</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Organization-scoped {title.toLowerCase()} master (archived records retain history).
          </p>
        </div>
        {canManage && (
          <button
            type="button"
            onClick={() => {
              if (showForm) resetForm();
              else setShowForm(true);
            }}
            className="rounded bg-navy px-4 py-2 text-sm font-semibold text-white hover:bg-navy-hover"
          >
            {showForm ? 'Cancel' : `+ Add ${singular}`}
          </button>
        )}
      </div>

      {msg && (
        <div className="rounded border border-[#10b981]/40 bg-[#ecfdf5] px-4 py-2 text-xs text-[#065f46]">
          {msg}
        </div>
      )}
      {error && (
        <div role="alert" className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-xs text-[#8f1d1d]">
          {error}
        </div>
      )}

      {showForm && (
        <form onSubmit={handleSubmit} className="grid gap-3 rounded-md border border-steel-line bg-white p-5 sm:grid-cols-2 lg:grid-cols-3">
          <h2 className="sm:col-span-2 lg:col-span-3 text-sm font-semibold text-navy">
            {editing ? `Edit ${editing.code}` : `New ${singular}`}
          </h2>
          <label className="text-xs font-semibold text-[#3a4558]">
            Company name *
            <input required value={form.company_name} onChange={(e) => setForm({ ...form, company_name: e.target.value })} className="mt-1 w-full rounded border border-steel-strong px-3 py-1.5 text-sm font-normal" />
          </label>
          <label className="text-xs font-semibold text-[#3a4558]">
            Contact person
            <input value={form.contact_person} onChange={(e) => setForm({ ...form, contact_person: e.target.value })} className="mt-1 w-full rounded border border-steel-strong px-3 py-1.5 text-sm font-normal" />
          </label>
          <label className="text-xs font-semibold text-[#3a4558]">
            Phone
            <input value={form.contact_phone} onChange={(e) => setForm({ ...form, contact_phone: e.target.value })} className="mt-1 w-full rounded border border-steel-strong px-3 py-1.5 text-sm font-normal" />
          </label>
          <label className="text-xs font-semibold text-[#3a4558]">
            Email
            <input type="email" value={form.contact_email} onChange={(e) => setForm({ ...form, contact_email: e.target.value })} className="mt-1 w-full rounded border border-steel-strong px-3 py-1.5 text-sm font-normal" />
          </label>
          <label className="text-xs font-semibold text-[#3a4558]">
            GSTIN (optional, 15 chars)
            <input maxLength={15} value={form.gstin} onChange={(e) => setForm({ ...form, gstin: e.target.value.toUpperCase() })} className="mt-1 w-full rounded border border-steel-strong px-3 py-1.5 font-mono text-xs font-normal" />
          </label>
          <label className="text-xs font-semibold text-[#3a4558]">
            City / State
            <div className="mt-1 grid grid-cols-2 gap-2">
              <input placeholder="City" value={form.city} onChange={(e) => setForm({ ...form, city: e.target.value })} className="rounded border border-steel-strong px-2 py-1.5 text-sm font-normal" />
              <input placeholder="State" value={form.state} onChange={(e) => setForm({ ...form, state: e.target.value })} className="rounded border border-steel-strong px-2 py-1.5 text-sm font-normal" />
            </div>
          </label>
          <label className="sm:col-span-2 lg:col-span-3 text-xs font-semibold text-[#3a4558]">
            Address
            <input value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} className="mt-1 w-full rounded border border-steel-strong px-3 py-1.5 text-sm font-normal" />
          </label>
          <div className="sm:col-span-2 lg:col-span-3">
            <button type="submit" disabled={saveMutation.isPending} className="rounded bg-[#059669] px-4 py-2 text-sm font-semibold text-white hover:bg-[#047857] disabled:opacity-60">
              {saveMutation.isPending ? 'Saving…' : editing ? 'Save changes' : `Create ${singular}`}
            </button>
          </div>
        </form>
      )}

      <div className="flex items-center gap-3">
        <input
          placeholder={`Search ${title.toLowerCase()} by code or name…`}
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(1);
          }}
          className="w-full max-w-sm rounded border border-steel-strong bg-white px-3 py-1.5 text-sm"
        />
      </div>

      <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
        {query.isLoading ? (
          <p className="p-4 text-sm text-ink-muted">Loading {title.toLowerCase()}…</p>
        ) : query.isError ? (
          <p role="alert" className="p-4 text-sm text-status-err">Unable to load {title.toLowerCase()}.</p>
        ) : (query.data?.items ?? []).length === 0 ? (
          <p className="p-6 text-sm text-ink-muted">
            No {title.toLowerCase()} registered yet.
            {canManage ? ` Click "+ Add ${singular}" to create your first record.` : ''}
          </p>
        ) : (
          <table className="w-full border-collapse text-left text-sm">
            <thead>
              <tr className="border-b border-steel-line bg-steel text-xs uppercase tracking-wide text-[#3a4558]">
                <th className="px-4 py-2.5">Code</th>
                <th className="px-4 py-2.5">Company</th>
                <th className="px-4 py-2.5">Contact</th>
                <th className="px-4 py-2.5">GSTIN</th>
                <th className="px-4 py-2.5">Location</th>
                <th className="px-4 py-2.5">Status</th>
                {canManage && <th className="px-4 py-2.5 text-right">Actions</th>}
              </tr>
            </thead>
            <tbody>
              {(query.data?.items ?? []).map((p) => (
                <tr key={p.id} className="border-b border-steel-bg">
                  <td className="px-4 py-2.5 font-mono text-xs font-semibold text-navy">{p.code}</td>
                  <td className="px-4 py-2.5 font-medium text-ink">{p.company_name}</td>
                  <td className="px-4 py-2.5 text-xs text-ink-muted">
                    {[p.contact_person, p.contact_phone].filter(Boolean).join(' · ') || '—'}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-xs">{p.gstin ?? '—'}</td>
                  <td className="px-4 py-2.5 text-xs text-ink-muted">
                    {[p.city, p.state].filter(Boolean).join(', ') || '—'}
                  </td>
                  <td className="px-4 py-2.5">
                    <StatusBadge tone={p.is_active ? 'ok' : 'err'}>
                      {p.is_active ? 'Active' : 'Inactive'}
                    </StatusBadge>
                  </td>
                  {canManage && (
                    <td className="px-4 py-2.5 text-right">
                      <div className="flex justify-end gap-2">
                        <button type="button" onClick={() => openEdit(p)} className="rounded border border-steel-strong px-2.5 py-1 text-xs font-semibold hover:bg-steel">
                          Edit
                        </button>
                        <button type="button" disabled={toggleMutation.isPending || saveMutation.isPending} onClick={() => toggleMutation.mutate(p)} className="rounded border border-steel-strong px-2.5 py-1 text-xs font-semibold hover:bg-steel disabled:opacity-50">
                          {p.is_active ? 'Archive' : 'Activate'}
                        </button>
                      </div>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {query.data && query.data.total > 25 && (
        <div className="flex items-center justify-end gap-2 text-xs">
          <button type="button" disabled={page <= 1} onClick={() => setPage((p) => p - 1)} className="rounded border border-steel-strong px-3 py-1 disabled:opacity-50">Previous</button>
          <span>Page {page}</span>
          <button type="button" disabled={page * 25 >= query.data.total} onClick={() => setPage((p) => p + 1)} className="rounded border border-steel-strong px-3 py-1 disabled:opacity-50">Next</button>
        </div>
      )}
    </div>
  );
}
