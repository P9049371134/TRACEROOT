import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState, type FormEvent } from 'react';
import { createGrade, fetchGrades, updateGrade } from '../api/inventory';
import { ApiClientError } from '../api/client';
import { PaginationBar } from '../components/PaginationBar';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type { MaterialGradeDTO } from '../types/inventory';

const FAMILIES = [
  'MILD_STEEL',
  'CARBON_STEEL',
  'STAINLESS_STEEL',
  'ALLOY_STEEL',
  'ALUMINIUM',
  'COPPER',
  'BRASS',
  'OTHER',
];

export function MaterialGradesPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const queryClient = useQueryClient();
  const canManage = hasPermission('grades.manage');

  const [search, setSearch] = useState('');
  const [familyFilter, setFamilyFilter] = useState('');
  const [page, setPage] = useState(1);
  const [showForm, setShowForm] = useState(false);
  const [editing, setEditing] = useState<MaterialGradeDTO | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({
    material_family: 'MILD_STEEL',
    grade_name: '',
    specification_standard: '',
    density_kg_m3: '7850',
    density_source: '',
    description: '',
  });

  const query = useQuery({
    queryKey: ['grades', orgId, search, familyFilter, page],
    queryFn: () => fetchGrades({ search, family: familyFilter, page }),
  });

  const reset = () => {
    setEditing(null);
    setShowForm(false);
    setError(null);
    setForm({
      material_family: 'MILD_STEEL',
      grade_name: '',
      specification_standard: '',
      density_kg_m3: '7850',
      density_source: '',
      description: '',
    });
  };

  const saveMutation = useMutation({
    mutationFn: () => {
      const payload = {
        material_family: form.material_family,
        grade_name: form.grade_name.trim(),
        specification_standard: form.specification_standard.trim() || null,
        density_kg_m3: form.density_kg_m3,
        density_source: form.density_source.trim() || null,
        description: form.description.trim() || null,
      };
      return editing
        ? updateGrade(editing.id, { ...payload, version: editing.version })
        : createGrade(payload);
    },
    onSuccess: async () => {
      setMsg(editing ? 'Material grade updated.' : 'Material grade created.');
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['grades', orgId] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard', orgId] }),
      ]);
      reset();
    },
    onError: (err) => {
      setMsg(null);
      setError(err instanceof ApiClientError ? err.message : 'Save failed.');
    },
  });

  const toggleMutation = useMutation({
    mutationFn: (g: MaterialGradeDTO) =>
      updateGrade(g.id, { version: g.version, is_active: !g.is_active }),
    onSuccess: async (_d, g) => {
      setError(null);
      setMsg(g.is_active ? 'Material grade archived.' : 'Material grade activated.');
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['grades', orgId] }),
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
    if (Number(form.density_kg_m3) <= 0 || Number.isNaN(Number(form.density_kg_m3))) {
      setError('Density (kg/m³) must be a positive number.');
      return;
    }
    saveMutation.mutate();
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy">Material Grades</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Configure densities in kg/m³. Existing items retain historical density snapshots.
          </p>
        </div>
        {canManage && (
          <button
            type="button"
            onClick={() => (showForm ? reset() : setShowForm(true))}
            className="rounded bg-navy px-4 py-2 text-sm font-semibold text-white hover:bg-navy-hover"
          >
            {showForm ? 'Cancel' : '+ Add grade'}
          </button>
        )}
        {query.data && query.data.total > 0 && (
          <PaginationBar
            page={page}
            pageSize={query.data.page_size}
            total={query.data.total}
            onPageChange={setPage}
            disabled={query.isFetching}
          />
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
            {editing ? `Edit ${editing.code}` : 'New Material Grade'}
          </h2>
          <label className="text-xs font-semibold text-[#3a4558]">
            Material family *
            <select value={form.material_family} onChange={(e) => setForm({ ...form, material_family: e.target.value })} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm font-normal">
              {FAMILIES.map((f) => <option key={f} value={f}>{f.replace('_', ' ')}</option>)}
            </select>
          </label>
          <label className="text-xs font-semibold text-[#3a4558]">
            Grade name *
            <input required placeholder="e.g. IS 2062 E250 / SS 304" value={form.grade_name} onChange={(e) => setForm({ ...form, grade_name: e.target.value })} className="mt-1 w-full rounded border border-steel-strong px-3 py-1.5 text-sm font-normal" />
          </label>
          <label className="text-xs font-semibold text-[#3a4558]">
            Density (kg/m³) *
            <input required type="number" step="0.001" min="0.001" value={form.density_kg_m3} onChange={(e) => setForm({ ...form, density_kg_m3: e.target.value })} className="mt-1 w-full rounded border border-steel-strong px-3 py-1.5 text-sm font-normal" />
          </label>
          <label className="text-xs font-semibold text-[#3a4558]">
            Specification standard
            <input placeholder="e.g. IS 2062:2011 / ASTM A240" value={form.specification_standard} onChange={(e) => setForm({ ...form, specification_standard: e.target.value })} className="mt-1 w-full rounded border border-steel-strong px-3 py-1.5 text-sm font-normal" />
          </label>
          <label className="sm:col-span-2 text-xs font-semibold text-[#3a4558]">
            Reference source
            <input placeholder="e.g. Supplier datasheet / IS standard / Factory table" value={form.density_source} onChange={(e) => setForm({ ...form, density_source: e.target.value })} className="mt-1 w-full rounded border border-steel-strong px-3 py-1.5 text-sm font-normal" />
          </label>
          <div className="sm:col-span-2 lg:col-span-3">
            <button type="submit" disabled={saveMutation.isPending} className="rounded bg-[#059669] px-4 py-2 text-sm font-semibold text-white hover:bg-[#047857]">
              {editing ? 'Save changes' : 'Create grade'}
            </button>
          </div>
        </form>
      )}

      <div className="flex flex-wrap gap-3">
        <input placeholder="Search grade code, name or standard…" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} className="w-full max-w-xs rounded border border-steel-strong bg-white px-3 py-1.5 text-sm" />
        <select value={familyFilter} onChange={(e) => { setFamilyFilter(e.target.value); setPage(1); }} className="rounded border border-steel-strong bg-white px-3 py-1.5 text-sm">
          <option value="">All families</option>
          {FAMILIES.map((f) => <option key={f} value={f}>{f.replace('_', ' ')}</option>)}
        </select>
      </div>

      <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
        {query.isLoading ? (
          <p className="p-4 text-sm text-ink-muted">Loading grades…</p>
        ) : query.isError ? (
          <p role="alert" className="p-4 text-sm text-status-err">Unable to load material grades.</p>
        ) : (query.data?.items ?? []).length === 0 ? (
          <p className="p-6 text-sm text-ink-muted">No material grades configured yet.</p>
        ) : (
          <table className="w-full border-collapse text-left text-sm">
            <thead>
              <tr className="border-b border-steel-line bg-steel text-xs uppercase tracking-wide text-[#3a4558]">
                <th className="px-4 py-2.5">Code</th>
                <th className="px-4 py-2.5">Grade</th>
                <th className="px-4 py-2.5">Family</th>
                <th className="px-4 py-2.5">Standard</th>
                <th className="px-4 py-2.5">Density (kg/m³)</th>
                <th className="px-4 py-2.5">Status</th>
                {canManage && <th className="px-4 py-2.5 text-right">Actions</th>}
              </tr>
            </thead>
            <tbody>
              {(query.data?.items ?? []).map((g) => (
                <tr key={g.id} className="border-b border-steel-bg">
                  <td className="px-4 py-2.5 font-mono text-xs font-semibold text-navy">{g.code}</td>
                  <td className="px-4 py-2.5 font-medium">{g.grade_name}</td>
                  <td className="px-4 py-2.5 text-xs text-ink-muted">{g.material_family.replace('_', ' ')}</td>
                  <td className="px-4 py-2.5 text-xs">{g.specification_standard ?? '—'}</td>
                  <td className="px-4 py-2.5 font-mono text-xs">{g.density_kg_m3}</td>
                  <td className="px-4 py-2.5"><StatusBadge tone={g.is_active ? 'ok' : 'err'}>{g.is_active ? 'Active' : 'Inactive'}</StatusBadge></td>
                  {canManage && (
                    <td className="px-4 py-2.5 text-right">
                      <div className="flex justify-end gap-2">
                        <button type="button" onClick={() => { setEditing(g); setForm({ material_family: g.material_family, grade_name: g.grade_name, specification_standard: g.specification_standard ?? '', density_kg_m3: g.density_kg_m3, density_source: g.density_source ?? '', description: g.description ?? '' }); setShowForm(true); }} className="rounded border border-steel-strong px-2.5 py-1 text-xs font-semibold hover:bg-steel">Edit</button>
                        <button type="button" disabled={toggleMutation.isPending || saveMutation.isPending} onClick={() => toggleMutation.mutate(g)} className="rounded border border-steel-strong px-2.5 py-1 text-xs font-semibold hover:bg-steel disabled:opacity-50">{g.is_active ? 'Archive' : 'Activate'}</button>
                      </div>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {query.data && query.data.total > 0 && (
          <PaginationBar
            page={page}
            pageSize={query.data.page_size}
            total={query.data.total}
            onPageChange={setPage}
            disabled={query.isFetching}
          />
        )}
      </div>
    </div>
  );
}
