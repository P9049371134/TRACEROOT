import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus, Scissors } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  createComponentDesign,
  fetchComponentDesigns,
  fetchDrawings,
} from '../api/engineering';
import { fetchGrades } from '../api/inventory';
import { PaginationBar } from '../components/PaginationBar';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatNumber } from '../utils/format';

export function ComponentLibraryPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();

  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [showCreate, setShowCreate] = useState(false);

  const [name, setName] = useState('');
  const [drawingId, setDrawingId] = useState('');
  const [gradeId, setGradeId] = useState('');
  const [thicknessMm, setThicknessMm] = useState('');
  const [toleranceMm, setToleranceMm] = useState('0.2');
  const [notes, setNotes] = useState('');
  const [err, setErr] = useState<string | null>(null);

  const canManage = hasPermission('drawings.manage');

  const listQ = useQuery({
    queryKey: ['eng-components', orgId, search, page],
    queryFn: () => fetchComponentDesigns({ search, page }),
  });

  const dwgQ = useQuery({
    queryKey: ['eng-drawings-picker', orgId],
    queryFn: () => fetchDrawings({ pageSize: 100 }),
    enabled: showCreate,
  });

  const gradeQ = useQuery({
    queryKey: ['grades-picker', orgId],
    queryFn: () => fetchGrades({ activeOnly: true }),
    enabled: showCreate,
  });

  const createMut = useMutation({
    mutationFn: () => {
      const selectedDwg = (dwgQ.data?.items ?? []).find((d) => d.id === drawingId);
      return createComponentDesign({
        name: name.trim(),
        drawing_id: selectedDwg?.id ?? null,
        drawing_revision_id: selectedDwg?.current_revision_id ?? null,
        material_grade_id: gradeId || null,
        thickness_mm: thicknessMm ? Number(thicknessMm) : null,
        tolerance_mm: toleranceMm ? Number(toleranceMm) : null,
        notes: notes.trim() || null,
      });
    },
    onSuccess: () => {
      setShowCreate(false);
      setName('');
      setDrawingId('');
      setGradeId('');
      setThicknessMm('');
      setNotes('');
      setErr(null);
      void qc.invalidateQueries({ queryKey: ['eng-components'] });
    },
    onError: (e: Error) => setErr(e.message),
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy dark:text-white">Component Design Library</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Reusable engineered part definitions linked to DXF drawings, grades, explicit thickness, and calculated mass.
          </p>
        </div>
        {canManage && (
          <button
            type="button"
            onClick={() => {
              setErr(null);
              setShowCreate((v) => !v);
            }}
            className="inline-flex items-center gap-1.5 rounded bg-navy px-4 py-2 text-xs font-semibold text-white hover:bg-navy-hover"
          >
            <Plus className="h-3.5 w-3.5" /> New Component Design
          </button>
        )}
      </div>

      {showCreate && (
        <section className="rounded-md border border-steel-line bg-white p-4 text-xs dark:border-slate-700 dark:bg-slate-900">
          <h2 className="text-sm font-semibold text-navy dark:text-white">Create Component Design</h2>
          {err && (
            <div role="alert" className="mt-2 rounded border border-red-300 bg-red-50 px-3 py-2 text-red-900">
              {err}
            </div>
          )}
          <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <label className="block">
              <span className="font-semibold">Component Name *</span>
              <input value={name} onChange={(e) => setName(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5" placeholder="e.g. Base Flange Ø120" />
            </label>
            <label className="block">
              <span className="font-semibold">Linked DXF Drawing</span>
              <select value={drawingId} onChange={(e) => setDrawingId(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5">
                <option value="">None (manual shape)</option>
                {(dwgQ.data?.items ?? []).map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.drawing_number} — {d.title}
                  </option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="font-semibold">Material Grade</span>
              <select value={gradeId} onChange={(e) => setGradeId(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5">
                <option value="">Select grade…</option>
                {(gradeQ.data?.items ?? []).map((g) => (
                  <option key={g.id} value={g.id}>
                    {g.grade_name} ({g.density_kg_m3} kg/m³)
                  </option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="font-semibold">Explicit Thickness (mm)</span>
              <input type="number" step="0.1" min="0.1" value={thicknessMm} onChange={(e) => setThicknessMm(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5" placeholder="Required for weight estimate" />
            </label>
            <label className="block">
              <span className="font-semibold">Tolerance (mm)</span>
              <input type="number" step="0.05" min="0" value={toleranceMm} onChange={(e) => setToleranceMm(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5" />
            </label>
            <label className="block">
              <span className="font-semibold">Notes</span>
              <input value={notes} onChange={(e) => setNotes(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5" />
            </label>
          </div>
          <div className="mt-3 flex gap-2">
            <button
              type="button"
              disabled={createMut.isPending || !name.trim()}
              onClick={() => createMut.mutate()}
              className="rounded bg-[#10b981] px-4 py-1.5 font-semibold text-white hover:bg-emerald-600 disabled:opacity-50"
            >
              Save Component
            </button>
            <button type="button" onClick={() => setShowCreate(false)} className="rounded border border-steel-strong px-3 py-1.5 font-semibold text-navy">
              Cancel
            </button>
          </div>
        </section>
      )}

      <div className="rounded-md border border-steel-line bg-white dark:border-slate-700 dark:bg-slate-900">
        <div className="border-b border-steel-bg p-3">
          <input
            placeholder="Search component code or name…"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            className="w-full max-w-xs rounded border border-steel-strong px-2.5 py-1.5 text-xs"
          />
        </div>
        {listQ.isLoading ? (
          <p className="p-4 text-xs text-ink-muted">Loading component library…</p>
        ) : (listQ.data?.items ?? []).length === 0 ? (
          <p className="p-6 text-center text-xs text-ink-muted">
            No component designs saved yet. Link an uploaded DXF drawing to create a reusable component.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                  <th className="px-3 py-2">Code</th>
                  <th className="px-3 py-2">Name</th>
                  <th className="px-3 py-2">Drawing</th>
                  <th className="px-3 py-2">Grade</th>
                  <th className="px-3 py-2">Thickness</th>
                  <th className="px-3 py-2">Net Area</th>
                  <th className="px-3 py-2">Perimeter</th>
                  <th className="px-3 py-2">Est. Weight</th>
                  <th className="px-3 py-2">Action</th>
                </tr>
              </thead>
              <tbody>
                {(listQ.data?.items ?? []).map((c) => (
                  <tr key={c.id} className="border-b border-steel-bg">
                    <td className="px-3 py-2 font-mono font-semibold text-navy">{c.code}</td>
                    <td className="px-3 py-2 font-medium">
                      {c.name} <StatusBadge tone="neutral">{c.shape_type}</StatusBadge>
                    </td>
                    <td className="px-3 py-2 font-mono">{c.drawing_number ?? '—'}</td>
                    <td className="px-3 py-2">{c.material_grade_name ?? '—'}</td>
                    <td className="px-3 py-2 font-mono">{c.thickness_mm ? `${formatNumber(c.thickness_mm)} mm` : '—'}</td>
                    <td className="px-3 py-2 font-mono">{c.net_area_mm2 ? `${formatNumber(c.net_area_mm2)} mm²` : '—'}</td>
                    <td className="px-3 py-2 font-mono">{c.cutting_perimeter_mm ? `${formatNumber(c.cutting_perimeter_mm)} mm` : '—'}</td>
                    <td className="px-3 py-2 font-mono">{c.estimated_weight_kg ? `${formatNumber(c.estimated_weight_kg)} kg` : '—'}</td>
                    <td className="px-3 py-2 flex gap-1.5">
                      <Link
                        to={`/engineering/nesting?componentId=${c.id}`}
                        className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-1 text-[11px] font-semibold text-navy hover:bg-steel-bg"
                      >
                        <Scissors className="h-3 w-3" /> Send to Nesting
                      </Link>
                      <Link
                        to={`/commercial/costing?perimeterMm=${encodeURIComponent(c.cutting_perimeter_mm ?? '')}&qty=1&desc=${encodeURIComponent(c.name)}`}
                        className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-1 text-[11px] font-semibold text-navy hover:bg-steel-bg"
                      >
                        Calculate Cost
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {listQ.data && listQ.data.total > 0 && (
          <PaginationBar
            page={page}
            pageSize={listQ.data.page_size}
            total={listQ.data.total}
            onPageChange={setPage}
          />
        )}
      </div>
    </div>
  );
}

export default ComponentLibraryPage;
