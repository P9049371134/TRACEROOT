import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { fetchInventoryItems } from '../api/inventory';
import {
  createQualityInspection,
  fetchDocuments,
  fetchInspectionTemplates,
} from '../api/quality';
import { useAuth } from '../context/AuthContext';
import { factoryTodayDate } from '../utils/factoryDate';

interface CheckRow {
  name: string;
  unit: string;
  expected: string;
  lower_tol: string;
  upper_tol: string;
  measured: string;
  required: boolean;
  inclusive: boolean;
}

function previewStatus(c: CheckRow): { dev: string; status: string } {
  if (!c.measured.trim()) return { dev: '—', status: 'NOT MEASURED' };
  const m = Number(c.measured);
  const exp = c.expected.trim() ? Number(c.expected) : NaN;
  if (Number.isNaN(m)) return { dev: '—', status: 'INVALID' };
  const dev = Number.isNaN(exp) ? '—' : (m - exp).toFixed(4).replace(/\.?0+$/, '');
  const hasMin = !Number.isNaN(exp) && c.lower_tol.trim() !== '';
  const hasMax = !Number.isNaN(exp) && c.upper_tol.trim() !== '';
  if (!hasMin && !hasMax) return { dev, status: 'MANUAL' };
  const minA = hasMin ? exp - Number(c.lower_tol) : -Infinity;
  const maxA = hasMax ? exp + Number(c.upper_tol) : Infinity;
  const ok = c.inclusive ? m >= minA && m <= maxA : m > minA && m < maxA;
  return { dev, status: ok ? 'PASS' : 'FAIL' };
}

export function NewInspectionPage() {
  const [sp] = useSearchParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';

  const canApprove = hasPermission('quality.approve');
  const canReject = hasPermission('quality.reject');
  const canHold = hasPermission('quality.hold') || canReject;

  const [materialItemId, setMaterialItemId] = useState(sp.get('itemId') ?? '');
  const [batchId, setBatchId] = useState(sp.get('batchId') ?? '');
  const [itemSearch, setItemSearch] = useState('');
  const [itemPage, setItemPage] = useState(1);
  const [docSearch, setDocSearch] = useState('');
  const [docPage, setDocPage] = useState(1);
  const [templateId, setTemplateId] = useState('');
  const [insType, setInsType] = useState('INCOMING');
  const [decision, setDecision] = useState(canHold ? 'ON_HOLD' : 'CONDITIONAL');
  const [insDate, setInsDate] = useState(
    factoryTodayDate(auth?.active_organization?.timezone, auth?.factory_today),
  );
  const [remarks, setRemarks] = useState('');
  const [carRef, setCarRef] = useState('');
  const [selectedDocs, setSelectedDocs] = useState<string[]>([]);
  const [checks, setChecks] = useState<CheckRow[]>([
    { name: 'Thickness', unit: 'mm', expected: '', lower_tol: '', upper_tol: '', measured: '', required: true, inclusive: true },
  ]);
  const [err, setErr] = useState<string | null>(null);

  const invQ = useQuery({
    queryKey: ['inventory', orgId, 'inspect-picker', itemSearch, itemPage],
    queryFn: () => fetchInventoryItems({ search: itemSearch || undefined, page: itemPage }),
  });
  const tplQ = useQuery({
    queryKey: ['quality-templates', orgId, true],
    queryFn: () => fetchInspectionTemplates(true),
  });
  const docsQ = useQuery({
    queryKey: ['documents', orgId, 'picker', docSearch, docPage],
    queryFn: () => fetchDocuments({ search: docSearch || undefined, page: docPage }),
  });

  const applyTemplate = (id: string) => {
    setTemplateId(id);
    const tpl = (tplQ.data ?? []).find((t) => t.id === id);
    if (!tpl) return;
    setInsType(tpl.inspection_type);
    setChecks(
      tpl.criteria.map((c) => ({
        name: c.name,
        unit: c.unit,
        expected: c.expected ?? '',
        lower_tol: c.lower_tol ?? '',
        upper_tol: c.upper_tol ?? '',
        measured: '',
        required: c.required,
        inclusive: c.inclusive,
      })),
    );
  };

  const mut = useMutation({
    mutationFn: () =>
      createQualityInspection({
        material_item_id: materialItemId || undefined,
        batch_id: !materialItemId && batchId ? batchId : undefined,
        template_id: templateId || undefined,
        inspection_type: insType,
        decision,
        inspection_date: insDate,
        checks: checks
          .filter((c) => c.name.trim() && c.unit.trim())
          .map((c) => ({
            name: c.name.trim(),
            unit: c.unit.trim(),
            expected: c.expected.trim() || null,
            lower_tol: c.lower_tol.trim() || null,
            upper_tol: c.upper_tol.trim() || null,
            measured: c.measured.trim() || null,
            required: c.required,
            inclusive: c.inclusive,
          })),
        remarks: remarks.trim() || undefined,
        corrective_action_ref: carRef.trim() || undefined,
        document_ids: selectedDocs,
      }),
    onSuccess: async () => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['quality-dashboard', orgId] }),
        qc.invalidateQueries({ queryKey: ['quality-pending', orgId] }),
        qc.invalidateQueries({ queryKey: ['inspections', orgId] }),
        qc.invalidateQueries({ queryKey: ['inventory', orgId] }),
        qc.invalidateQueries({ queryKey: ['reconciliation', orgId] }),
        qc.invalidateQueries({ queryKey: ['production-flow', orgId] }),
        qc.invalidateQueries({ queryKey: ['remnants', orgId] }),
        qc.invalidateQueries({ queryKey: ['eligible-cut-items', orgId] }),
        qc.invalidateQueries({ queryKey: ['dashboard', orgId] }),
      ]);
      navigate('/inspections');
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Failed to save inspection.'),
  });

  const updateRow = (idx: number, patch: Partial<CheckRow>) => {
    setChecks((prev) => prev.map((r, i) => (i === idx ? { ...r, ...patch } : r)));
  };

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-navy">New Quality Inspection</h1>
        <p className="mt-0.5 text-sm text-ink-muted">
          Record append-only dimensional checks, attach supporting documents, and enter your final disposition decision.
        </p>
      </div>

      {err && <div role="alert" className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-sm text-[#8f1d1d]">{err}</div>}
      {(invQ.isError || tplQ.isError || docsQ.isError) && (
        <div role="alert" className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-xs text-[#8f1d1d]">
          Unable to load one or more pickers ({[invQ.isError && 'materials', tplQ.isError && 'templates', docsQ.isError && 'documents'].filter(Boolean).join(', ')}).
        </div>
      )}
      {batchId && !materialItemId && (
        <div className="flex items-center justify-between rounded border border-blue-200 bg-blue-50 px-4 py-2 text-xs text-blue-950">
          <span>Target: Batch ID <code className="font-mono font-semibold">{batchId}</code> (leave Material Item blank for batch-level inspection).</span>
          <button type="button" onClick={() => setBatchId('')} className="underline">Clear batch</button>
        </div>
      )}

      <div className="space-y-4 rounded-md border border-steel-line bg-white p-5">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <input
            type="search"
            placeholder="Search material item code, heat, or grade…"
            value={itemSearch}
            onChange={(e) => {
              setItemSearch(e.target.value);
              setItemPage(1);
            }}
            className="min-w-[220px] flex-1 rounded border border-steel-strong px-2.5 py-1.5"
          />
          <button type="button" disabled={itemPage <= 1} onClick={() => setItemPage((p) => p - 1)} className="rounded border border-steel-strong px-2 py-1 disabled:opacity-40">Prev</button>
          <span className="text-ink-muted">{invQ.data ? `Pg ${itemPage} · ${invQ.data.total} items` : 'Loading…'}</span>
          <button type="button" disabled={!invQ.data || itemPage * invQ.data.page_size >= invQ.data.total} onClick={() => setItemPage((p) => p + 1)} className="rounded border border-steel-strong px-2 py-1 disabled:opacity-40">Next</button>
        </div>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <label className="text-xs">
            <span className="font-semibold text-ink">Material Item {batchId ? '(optional)' : '*'}</span>
            <select
              value={materialItemId}
              onChange={(e) => setMaterialItemId(e.target.value)}
              className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
            >
              <option value="">Select material…</option>
              {(invQ.data?.items ?? []).map((item) => (
                <option key={item.id} value={item.id}>
                  {item.code} — {item.grade_name} ({item.quality_disposition})
                </option>
              ))}
            </select>
          </label>

          <label className="text-xs">
            <span className="font-semibold text-ink">Inspection Template</span>
            <select
              value={templateId}
              onChange={(e) => applyTemplate(e.target.value)}
              className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
            >
              <option value="">Manual (no template)</option>
              {(tplQ.data ?? []).map((t) => (
                <option key={t.id} value={t.id}>
                  {t.code} v{t.version_num} — {t.name}
                </option>
              ))}
            </select>
          </label>

          <label className="text-xs">
            <span className="font-semibold text-ink">Inspection Type</span>
            <select
              value={insType}
              onChange={(e) => setInsType(e.target.value)}
              className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
            >
              <option value="INCOMING">Incoming</option>
              <option value="DIMENSIONAL">Dimensional</option>
              <option value="VISUAL">Visual</option>
              <option value="MATERIAL_VERIFICATION">Material Verification</option>
              <option value="CERTIFICATE_VERIFICATION">Certificate Verification</option>
              <option value="REINSPECTION">Reinspection</option>
              <option value="FINAL_INSPECTION">Final Inspection</option>
            </select>
          </label>

          <label className="text-xs">
            <span className="font-semibold text-ink">Inspection Date</span>
            <input
              type="date"
              value={insDate}
              onChange={(e) => setInsDate(e.target.value)}
              className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm"
            />
          </label>
        </div>

        <div className="space-y-2 border-t border-steel-bg pt-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-navy">Dimensional &amp; Measurement Checks</h2>
            <button
              type="button"
              onClick={() =>
                setChecks((prev) => [
                  ...prev,
                  { name: '', unit: 'mm', expected: '', lower_tol: '', upper_tol: '', measured: '', required: true, inclusive: true },
                ])
              }
              className="text-xs font-semibold text-accent hover:underline"
            >
              + Add check
            </button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-steel-line bg-steel text-[#3a4558]">
                  <th className="px-2 py-1.5">Parameter</th>
                  <th className="px-2 py-1.5">Unit</th>
                  <th className="px-2 py-1.5">Expected</th>
                  <th className="px-2 py-1.5">-Tol</th>
                  <th className="px-2 py-1.5">+Tol</th>
                  <th className="px-2 py-1.5">Measured</th>
                  <th className="px-2 py-1.5">Deviation</th>
                  <th className="px-2 py-1.5">Eval</th>
                  <th className="px-2 py-1.5"></th>
                </tr>
              </thead>
              <tbody>
                {checks.map((c, idx) => {
                  const pv = previewStatus(c);
                  return (
                    <tr key={idx} className="border-b border-steel-bg">
                      <td className="px-1 py-1">
                        <input value={c.name} onChange={(e) => updateRow(idx, { name: e.target.value })} className="w-32 rounded border border-steel-strong px-2 py-1" />
                      </td>
                      <td className="px-1 py-1">
                        <input value={c.unit} onChange={(e) => updateRow(idx, { unit: e.target.value })} className="w-14 rounded border border-steel-strong px-2 py-1" />
                      </td>
                      <td className="px-1 py-1">
                        <input value={c.expected} onChange={(e) => updateRow(idx, { expected: e.target.value })} className="w-20 rounded border border-steel-strong px-2 py-1 font-mono" />
                      </td>
                      <td className="px-1 py-1">
                        <input value={c.lower_tol} onChange={(e) => updateRow(idx, { lower_tol: e.target.value })} className="w-16 rounded border border-steel-strong px-2 py-1 font-mono" />
                      </td>
                      <td className="px-1 py-1">
                        <input value={c.upper_tol} onChange={(e) => updateRow(idx, { upper_tol: e.target.value })} className="w-16 rounded border border-steel-strong px-2 py-1 font-mono" />
                      </td>
                      <td className="px-1 py-1">
                        <input value={c.measured} onChange={(e) => updateRow(idx, { measured: e.target.value })} className="w-20 rounded border border-steel-strong px-2 py-1 font-mono" />
                      </td>
                      <td className="px-2 py-1 font-mono">{pv.dev}</td>
                      <td className={`px-2 py-1 font-semibold ${pv.status === 'PASS' ? 'text-[#065f46]' : pv.status === 'FAIL' ? 'text-[#8f1d1d]' : 'text-ink-muted'}`}>
                        {pv.status}
                      </td>
                      <td className="px-1 py-1 text-right">
                        {checks.length > 1 && (
                          <button
                            type="button"
                            onClick={() => setChecks((prev) => prev.filter((_, i) => i !== idx))}
                            className="text-status-err hover:underline"
                          >
                            Remove
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="text-[11px] text-ink-muted">
            Preview uses authoritative backend Decimal evaluation on submit. Automatic evaluation never replaces inspector approval.
          </p>
        </div>

        <div className="grid gap-4 border-t border-steel-bg pt-4 sm:grid-cols-2">
          <label className="text-xs">
            <span className="font-semibold text-ink">Inspector Final Decision *</span>
            <select
              value={decision}
              onChange={(e) => setDecision(e.target.value)}
              className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
            >
              {canApprove && <option value="PASS">PASS (Approve for Production)</option>}
              <option value="CONDITIONAL">CONDITIONAL (Blocked until reviewed)</option>
              {canHold && <option value="ON_HOLD">ON HOLD</option>}
              {canReject && <option value="FAIL">FAIL</option>}
              {canReject && <option value="REJECT">REJECT</option>}
            </select>
          </label>
          <label className="text-xs">
            <span className="font-semibold text-ink">Corrective Action Ref</span>
            <input
              value={carRef}
              onChange={(e) => setCarRef(e.target.value)}
              placeholder="Optional NCR / CAPA reference"
              className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm"
            />
          </label>
        </div>

        <label className="block text-xs">
          <span className="font-semibold text-ink">Remarks</span>
          <textarea
            rows={2}
            value={remarks}
            onChange={(e) => setRemarks(e.target.value)}
            className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm"
          />
        </label>

        <div className="space-y-2 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold text-ink">Attach Supporting Documents</span>
            <input
              type="search"
              placeholder="Search certificate or document…"
              value={docSearch}
              onChange={(e) => {
                setDocSearch(e.target.value);
                setDocPage(1);
              }}
              className="rounded border border-steel-strong px-2 py-1"
            />
            <button type="button" disabled={docPage <= 1} onClick={() => setDocPage((p) => p - 1)} className="rounded border border-steel-strong px-2 py-0.5 disabled:opacity-40">Prev</button>
            <button type="button" disabled={!docsQ.data || docPage * docsQ.data.page_size >= docsQ.data.total} onClick={() => setDocPage((p) => p + 1)} className="rounded border border-steel-strong px-2 py-0.5 disabled:opacity-40">Next</button>
          </div>
          {(docsQ.data?.items ?? []).length > 0 && (
            <div className="flex flex-wrap gap-2">
              {(docsQ.data?.items ?? []).map((doc) => {
                const checked = selectedDocs.includes(doc.id);
                return (
                  <label key={doc.id} className="inline-flex items-center gap-1.5 rounded border border-steel-line px-2 py-1">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() =>
                        setSelectedDocs((prev) =>
                          checked ? prev.filter((x) => x !== doc.id) : [...prev, doc.id],
                        )
                      }
                    />
                    <span className="font-mono">{doc.code ?? doc.original_filename}</span>
                  </label>
                );
              })}
            </div>
          )}
        </div>

        <button
          type="button"
          disabled={(!materialItemId && !batchId) || mut.isPending}
          onClick={() => mut.mutate()}
          className="rounded bg-navy px-5 py-2 text-sm font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
        >
          {mut.isPending ? 'Recording…' : 'Record Inspection'}
        </button>
      </div>
    </div>
  );
}
