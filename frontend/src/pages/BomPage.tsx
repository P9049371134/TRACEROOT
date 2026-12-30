import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, Copy, Plus, Search, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  approveBom,
  cloneBom,
  createBom,
  fetchBomAvailability,
  fetchBoms,
  fetchProducts,
} from '../api/assembly';
import { fetchGrades } from '../api/inventory';
import { StatusBadge, type BadgeTone } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type { BomAvailabilityResponse, BomItemInput } from '../types/assembly';

function bomTone(status: string): BadgeTone {
  if (status === 'APPROVED') return 'ok';
  if (status === 'SUPERSEDED' || status === 'ARCHIVED') return 'neutral';
  return 'warn';
}

const EMPTY_LINE: BomItemInput = {
  component_name: '',
  component_ref: '',
  required_qty: '1',
  unit: 'pcs',
  material_grade_id: '',
  shape_type: '',
  required_length_mm: '',
  required_width_mm: '',
  required_diameter_mm: '',
  required_thickness_mm: '',
  installation_position: '',
  required_quality: 'PASSED',
  certificate_required: false,
  is_optional: false,
};

function fmtMm(v: string | null | undefined): string {
  if (!v) return '';
  const n = Number(v);
  if (!Number.isFinite(n)) return String(v);
  return Number.isInteger(n) ? String(n) : String(Number(n.toFixed(4)));
}

export function BomPage() {
  const [sp] = useSearchParams();
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();

  const canApprove = hasPermission('bom.approve');
  const canManage = hasPermission('bom.manage');
  const canReadGrades = hasPermission('grades.read');
  const canReadProducts = hasPermission('products.read');
  const productIdFilter = sp.get('productId') ?? undefined;

  const [sampleFilter, setSampleFilter] = useState<'all' | 'sample' | 'operational'>('all');
  const [targetQty, setTargetQty] = useState(1);
  const [availResult, setAvailResult] = useState<BomAvailabilityResponse | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [newProductId, setNewProductId] = useState(productIdFilter ?? '');
  const [newLabel, setNewLabel] = useState('Rev 1');
  const [newNotes, setNewNotes] = useState('');
  const [lines, setLines] = useState<BomItemInput[]>([{ ...EMPTY_LINE }]);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const bomsQ = useQuery({
    queryKey: ['boms', orgId, productIdFilter, sampleFilter],
    queryFn: () => fetchBoms({ productId: productIdFilter, sampleFilter }),
  });
  const prodsQ = useQuery({
    queryKey: ['products', orgId, 'bom-picker'],
    queryFn: () => fetchProducts({ includeArchived: false }),
    enabled: showCreate && canReadProducts,
  });
  const gradesQ = useQuery({
    queryKey: ['grades', orgId, 'bom-picker'],
    queryFn: () => fetchGrades({ activeOnly: true }),
    enabled: showCreate && canReadGrades,
  });

  const createMut = useMutation({
    mutationFn: () => {
      const cleaned: BomItemInput[] = lines
        .filter((l) => l.component_name.trim().length > 0)
        .map((l) => ({
          component_name: l.component_name.trim(),
          component_ref: l.component_ref?.trim() || undefined,
          required_qty: l.required_qty.trim() || '1',
          unit: l.unit.trim() || 'pcs',
          material_grade_id: l.material_grade_id || undefined,
          shape_type: l.shape_type || undefined,
          required_length_mm: l.required_length_mm?.trim() || undefined,
          required_width_mm: l.required_width_mm?.trim() || undefined,
          required_diameter_mm: l.required_diameter_mm?.trim() || undefined,
          required_thickness_mm: l.required_thickness_mm?.trim() || undefined,
          installation_position: l.installation_position?.trim() || undefined,
          required_quality: l.required_quality ?? 'PASSED',
          certificate_required: Boolean(l.certificate_required),
          is_optional: Boolean(l.is_optional),
        }));
      if (!newProductId) return Promise.reject(new Error('Select a product.'));
      if (cleaned.length === 0) {
        return Promise.reject(new Error('Add at least one component line.'));
      }
      return createBom({
        product_id: newProductId,
        revision_label: newLabel.trim() || 'Rev 1',
        notes: newNotes.trim() || undefined,
        items: cleaned,
      });
    },
    onSuccess: (b) => {
      setMsg(`Created draft BOM ${b.code} (${b.revision_label}).`);
      setErr(null);
      setShowCreate(false);
      setNewNotes('');
      setLines([{ ...EMPTY_LINE }]);
      void qc.invalidateQueries({ queryKey: ['boms', orgId] });
      void qc.invalidateQueries({ queryKey: ['products', orgId] });
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'BOM creation failed.'),
  });

  const approveMut = useMutation({
    mutationFn: (id: string) => approveBom(id),
    onSuccess: (b) => {
      setMsg(
        `Approved BOM ${b.code} (${b.revision_label}). Previous approved revision superseded.`,
      );
      setErr(null);
      void qc.invalidateQueries({ queryKey: ['boms', orgId] });
      void qc.invalidateQueries({ queryKey: ['products', orgId] });
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Approval failed.'),
  });

  const cloneMut = useMutation({
    mutationFn: (id: string) => cloneBom(id),
    onSuccess: (b) => {
      setMsg(`Created draft revision ${b.code} (${b.revision_label}) from clone.`);
      setErr(null);
      void qc.invalidateQueries({ queryKey: ['boms', orgId] });
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Clone failed.'),
  });

  const checkAvailMut = useMutation({
    mutationFn: (id: string) => fetchBomAvailability(id, targetQty, false),
    onSuccess: (r) => {
      setAvailResult(r);
      setErr(null);
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Availability check failed.'),
  });

  const updateLine = (idx: number, patch: Partial<BomItemInput>) =>
    setLines((prev) => prev.map((x, i) => (i === idx ? { ...x, ...patch } : x)));

  const boms = bomsQ.data ?? [];
  const busyAny = approveMut.isPending || cloneMut.isPending || checkAvailMut.isPending;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold text-navy">Bill of Materials (BOM)</h1>
          <p className="mt-0.5 text-xs text-ink-muted">
            Versioned BOM revisions with immutable approved baselines, shortage checks, and grade
            strictness.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label className="inline-flex items-center gap-1">
            <span>Check Qty:</span>
            <input
              type="number"
              min={1}
              max={100}
              value={targetQty}
              onChange={(e) => setTargetQty(Math.max(1, Number(e.target.value)))}
              className="w-16 rounded border border-steel-strong px-1.5 py-1 font-mono"
            />
          </label>
          <select
            value={sampleFilter}
            onChange={(e) => setSampleFilter(e.target.value as 'all' | 'sample' | 'operational')}
            className="rounded border border-steel-strong px-2 py-1"
          >
            <option value="all">All records</option>
            <option value="operational">Operational only</option>
            <option value="sample">Sample records</option>
          </select>
          {canManage && (
            <button
              type="button"
              onClick={() => {
                setErr(null);
                setShowCreate((s) => !s);
              }}
              className="inline-flex items-center gap-1 rounded bg-navy px-3 py-1.5 font-semibold text-white hover:bg-navy-hover"
            >
              {!showCreate && <Plus className="h-3.5 w-3.5" />} {showCreate ? 'Cancel' : 'New BOM'}
            </button>
          )}
        </div>
      </div>

      {msg && (
        <div className="rounded border border-emerald-300 bg-emerald-50 p-2 text-xs text-emerald-900">
          {msg}
        </div>
      )}
      {(err || bomsQ.isError) && (
        <div
          role="alert"
          className="rounded border border-red-300 bg-red-50 p-2 text-xs text-red-900"
        >
          {err || (bomsQ.error instanceof Error ? bomsQ.error.message : 'Could not load BOMs.')}
        </div>
      )}

      {showCreate && canManage && (
        <section className="space-y-3 rounded border border-navy/30 bg-white p-4 text-xs">
          <h2 className="text-sm font-bold text-navy">Create Draft BOM Revision</h2>
          <div className="grid gap-3 sm:grid-cols-3">
            <label>
              <span className="font-semibold text-ink">Product *</span>
              <select
                value={newProductId}
                onChange={(e) => setNewProductId(e.target.value)}
                className="mt-1 w-full rounded border border-steel-strong bg-white px-2 py-1.5"
              >
                <option value="">Select product…</option>
                {(prodsQ.data ?? []).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.code} — {p.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span className="font-semibold text-ink">Revision Label *</span>
              <input
                value={newLabel}
                onChange={(e) => setNewLabel(e.target.value)}
                placeholder="Rev 1"
                className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
              />
            </label>
            <label>
              <span className="font-semibold text-ink">Notes (optional)</span>
              <input
                value={newNotes}
                onChange={(e) => setNewNotes(e.target.value)}
                className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
              />
            </label>
          </div>
          {prodsQ.isError && (
            <p className="text-red-700">Could not load products list.</p>
          )}

          <div className="space-y-2">
            <div className="font-semibold text-ink">Component Lines</div>
            {lines.map((l, idx) => (
              <div
                key={idx}
                className="grid gap-2 rounded border border-steel-bg bg-[#f8fafc] p-2 sm:grid-cols-6"
              >
                <input
                  placeholder="Component name *"
                  value={l.component_name}
                  onChange={(e) => updateLine(idx, { component_name: e.target.value })}
                  className="rounded border border-steel-strong bg-white px-2 py-1 sm:col-span-2"
                />
                <input
                  placeholder="Ref / Drawing"
                  value={l.component_ref ?? ''}
                  onChange={(e) => updateLine(idx, { component_ref: e.target.value })}
                  className="rounded border border-steel-strong bg-white px-2 py-1 font-mono"
                />
                <div className="flex gap-1">
                  <input
                    type="number"
                    step="any"
                    min="0.001"
                    placeholder="Qty"
                    value={l.required_qty}
                    onChange={(e) => updateLine(idx, { required_qty: e.target.value })}
                    className="w-16 rounded border border-steel-strong bg-white px-1.5 py-1 font-mono"
                  />
                  <input
                    placeholder="Unit"
                    value={l.unit}
                    onChange={(e) => updateLine(idx, { unit: e.target.value })}
                    className="w-14 rounded border border-steel-strong bg-white px-1.5 py-1"
                  />
                </div>
                <select
                  value={l.material_grade_id ?? ''}
                  onChange={(e) => updateLine(idx, { material_grade_id: e.target.value })}
                  className="rounded border border-steel-strong bg-white px-2 py-1"
                >
                  <option value="">Any grade</option>
                  {(gradesQ.data?.items ?? []).map((g) => (
                    <option key={g.id} value={g.id}>
                      {g.grade_name}
                    </option>
                  ))}
                </select>
                <div className="flex items-center gap-1">
                  <select
                    value={l.shape_type ?? ''}
                    onChange={(e) => updateLine(idx, { shape_type: e.target.value })}
                    className="flex-1 rounded border border-steel-strong bg-white px-1.5 py-1"
                  >
                    <option value="">Any shape</option>
                    <option value="RECTANGLE">Rectangle</option>
                    <option value="SQUARE">Square</option>
                    <option value="CIRCLE">Circle</option>
                    <option value="RING">Ring</option>
                    <option value="TRIANGLE">Triangle</option>
                  </select>
                  {lines.length > 1 && (
                    <button
                      type="button"
                      aria-label={`Remove line ${idx + 1}`}
                      onClick={() => setLines((p) => p.filter((_, i) => i !== idx))}
                      className="rounded border border-steel-line bg-white p-1 text-red-700 hover:bg-red-50"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
                <input
                  placeholder="Position (e.g. Base Deck)"
                  value={l.installation_position ?? ''}
                  onChange={(e) => updateLine(idx, { installation_position: e.target.value })}
                  className="rounded border border-steel-strong bg-white px-2 py-1 sm:col-span-2"
                />
                <input
                  type="number"
                  step="any"
                  min="0"
                  placeholder="Thickness mm"
                  value={l.required_thickness_mm ?? ''}
                  onChange={(e) => updateLine(idx, { required_thickness_mm: e.target.value })}
                  className="rounded border border-steel-strong bg-white px-2 py-1 font-mono"
                />
                <label className="inline-flex items-center gap-1">
                  <input
                    type="checkbox"
                    checked={Boolean(l.certificate_required)}
                    onChange={(e) => updateLine(idx, { certificate_required: e.target.checked })}
                  />
                  MTC req.
                </label>
                <label className="inline-flex items-center gap-1">
                  <input
                    type="checkbox"
                    checked={Boolean(l.is_optional)}
                    onChange={(e) => updateLine(idx, { is_optional: e.target.checked })}
                  />
                  Optional
                </label>
                <select
                  value={l.required_quality ?? 'PASSED'}
                  onChange={(e) =>
                    updateLine(idx, {
                      required_quality: e.target.value as 'PENDING' | 'PASSED' | 'CONDITIONAL',
                    })
                  }
                  className="rounded border border-steel-strong bg-white px-1.5 py-1"
                >
                  <option value="PASSED">QC: PASSED</option>
                  <option value="CONDITIONAL">QC: CONDITIONAL</option>
                  <option value="PENDING">QC: PENDING</option>
                </select>
              </div>
            ))}
            <button
              type="button"
              onClick={() => setLines((p) => [...p, { ...EMPTY_LINE }])}
              className="text-xs font-semibold text-accent hover:underline"
            >
              + Add component line
            </button>
          </div>

          <div className="flex gap-2">
            <button
              type="button"
              disabled={createMut.isPending || !newProductId}
              onClick={() => createMut.mutate()}
              className="rounded bg-navy px-4 py-1.5 font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
            >
              {createMut.isPending ? 'Saving…' : 'Create Draft BOM'}
            </button>
            <button
              type="button"
              onClick={() => setShowCreate(false)}
              className="rounded border border-steel-strong bg-white px-3 py-1.5"
            >
              Cancel
            </button>
          </div>
        </section>
      )}

      {availResult && (
        <section className="rounded border border-steel-strong bg-white p-3 text-xs">
          <div className="flex items-center justify-between">
            <h2 className="font-bold text-navy">
              Availability Check — {availResult.bom_code} ({availResult.product_code}) ×{' '}
              {availResult.target_quantity}
            </h2>
            <div className="flex items-center gap-2">
              <StatusBadge tone={availResult.all_required_available ? 'ok' : 'err'}>
                {availResult.all_required_available
                  ? 'ALL REQUIRED AVAILABLE'
                  : `${availResult.shortage_line_count} SHORTAGE(S)`}
              </StatusBadge>
              <button
                type="button"
                onClick={() => setAvailResult(null)}
                className="text-ink-muted underline"
              >
                Close
              </button>
            </div>
          </div>
          <div className="mt-2 overflow-x-auto">
            <table className="min-w-full divide-y divide-steel-line text-left text-[11px]">
              <thead className="bg-steel/40 uppercase text-ink-muted">
                <tr>
                  <th className="px-2 py-1.5">Line</th>
                  <th className="px-2 py-1.5">Component</th>
                  <th className="px-2 py-1.5">Grade</th>
                  <th className="px-2 py-1.5">Required</th>
                  <th className="px-2 py-1.5">Matching Avail.</th>
                  <th className="px-2 py-1.5">Shortage</th>
                  <th className="px-2 py-1.5">Notes</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-steel-line">
                {availResult.lines.map((l) => (
                  <tr key={l.bom_item_id}>
                    <td className="px-2 py-1.5 font-mono">{l.line_number}</td>
                    <td className="px-2 py-1.5 font-semibold">{l.component_name}</td>
                    <td className="px-2 py-1.5">
                      {l.material_grade_name ?? l.sub_product_code ?? 'Any'}
                    </td>
                    <td className="px-2 py-1.5 font-mono">
                      {l.total_required_qty} {l.unit}
                    </td>
                    <td className="px-2 py-1.5 font-mono">
                      {l.available_matching_qty} {l.unit}
                    </td>
                    <td
                      className={`px-2 py-1.5 font-mono font-bold ${
                        Number(l.shortage_qty) > 0 ? 'text-red-700' : 'text-emerald-700'
                      }`}
                    >
                      {l.shortage_qty} {l.unit}
                    </td>
                    <td className="px-2 py-1.5 text-ink-muted">
                      {l.block_reasons.join(' ') || 'OK'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <div className="space-y-3">
        {boms.length === 0 ? (
          <div className="rounded border border-steel-line bg-white p-6 text-center text-xs text-ink-muted">
            {bomsQ.isLoading ? 'Loading BOM revisions…' : 'No BOM revisions found.'}
          </div>
        ) : (
          boms.map((b) => (
            <section key={b.id} className="rounded border border-steel-line bg-white p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-mono text-sm font-bold text-navy">{b.code}</span>
                  <span className="ml-2 text-xs font-semibold text-ink">{b.revision_label}</span>
                  <span className="ml-2 text-xs text-ink-muted">
                    — {b.product_code} {b.product_name}
                  </span>
                  {b.is_demo && (
                    <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-[9px] font-bold text-amber-800">
                      SAMPLE
                    </span>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <StatusBadge tone={bomTone(b.status)}>{b.status}</StatusBadge>
                  <button
                    type="button"
                    disabled={busyAny}
                    onClick={() => checkAvailMut.mutate(b.id)}
                    className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-1 hover:bg-steel disabled:opacity-50"
                  >
                    <Search className="h-3 w-3" /> Check Availability
                  </button>
                  {canManage && (
                    <button
                      type="button"
                      disabled={busyAny}
                      onClick={() => cloneMut.mutate(b.id)}
                      className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-1 hover:bg-steel disabled:opacity-50"
                    >
                      <Copy className="h-3 w-3" /> New Rev
                    </button>
                  )}
                  {canApprove && (b.status === 'DRAFT' || b.status === 'IN_REVIEW') && (
                    <button
                      type="button"
                      disabled={busyAny}
                      onClick={() => approveMut.mutate(b.id)}
                      className="inline-flex items-center gap-1 rounded bg-emerald-700 px-2.5 py-1 font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
                    >
                      <CheckCircle2 className="h-3 w-3" /> Approve
                    </button>
                  )}
                </div>
              </div>
              <div className="mt-2 overflow-x-auto">
                <table className="min-w-full divide-y divide-steel-line text-left text-[11px]">
                  <thead className="bg-steel/40 text-ink-muted">
                    <tr>
                      <th className="px-2 py-1">#</th>
                      <th className="px-2 py-1">Component</th>
                      <th className="px-2 py-1">Ref</th>
                      <th className="px-2 py-1">Qty</th>
                      <th className="px-2 py-1">Required Grade</th>
                      <th className="px-2 py-1">Shape / Dim</th>
                      <th className="px-2 py-1">Position</th>
                      <th className="px-2 py-1">QC / Cert</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-steel-line">
                    {b.items.map((it) => (
                      <tr key={it.id}>
                        <td className="px-2 py-1 font-mono">{it.line_number}</td>
                        <td className="px-2 py-1 font-semibold text-navy">
                          {it.component_name}
                          {it.is_optional && (
                            <span className="ml-1 text-[10px] text-ink-muted">(opt)</span>
                          )}
                        </td>
                        <td className="px-2 py-1 font-mono">{it.component_ref ?? '—'}</td>
                        <td className="px-2 py-1 font-mono">
                          {it.required_qty} {it.unit}
                        </td>
                        <td className="px-2 py-1">
                          {it.material_grade_name ?? it.sub_product_code ?? '—'}
                        </td>
                        <td className="px-2 py-1 font-mono">
                          {it.shape_type ?? '—'}
                          {it.required_length_mm
                            ? ` ${fmtMm(it.required_length_mm)}×${fmtMm(it.required_width_mm)}`
                            : ''}
                          {it.required_diameter_mm ? ` Ø${fmtMm(it.required_diameter_mm)}` : ''}
                          {it.required_thickness_mm ? ` t=${fmtMm(it.required_thickness_mm)}` : ''}
                        </td>
                        <td className="px-2 py-1">{it.installation_position ?? '—'}</td>
                        <td className="px-2 py-1">
                          {it.required_quality}
                          {it.certificate_required ? ' · MTC' : ''}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ))
        )}
      </div>
    </div>
  );
}
