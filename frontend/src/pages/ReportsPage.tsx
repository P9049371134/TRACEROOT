import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Download, FileSpreadsheet, FileText } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { createThreshold, fetchThresholds, reportExportUrl } from '../api/analytics';
import { fetchGrades, fetchWarehouses } from '../api/inventory';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';

const REPORTS = [
  { key: 'stock', title: 'Current Stock Report', desc: 'All material items, buckets (incl. quarantined), weights, and effective QC.' },
  { key: 'receipts', title: 'Goods Receipt Report', desc: 'Batch receipts, heat numbers, weights, and authorized costs.' },
  { key: 'transactions', title: 'Stock Transaction Report', desc: 'Complete immutable stock movement ledger for the selected date range.' },
  { key: 'reservations', title: 'Reservation Report', desc: 'Active, fulfilled, released, and expired job reservations.' },
  { key: 'warehouse_stock', title: 'Warehouse Stock Report', desc: 'Per-location balances across warehouses, zones, racks, and bins.' },
  { key: 'inspections', title: 'Quality Inspection Report', desc: 'Append-only log of batch and item inspections.' },
  { key: 'scrap', title: 'Scrap Report', desc: 'Manual scrap dispositions, reasons, and authorized cost allocations.' },
  { key: 'valuation', title: 'Inventory Valuation Report', desc: 'Remaining on-hand INR value per item (requires financial access).', reqPerm: 'financial.read' },
  { key: 'reconciliation', title: 'Reconciliation Report', desc: 'Read-only audit discrepancies across stock and allocations.', reqPerm: 'inventory.reconcile' },
];

export function ReportsPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const tab = searchParams.get('tab') === 'thresholds' ? 'thresholds' : 'exports';

  const canExport = hasPermission('reports.export');
  const canManageWh = hasPermission('warehouses.manage');

  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [sampleFilter, setSampleFilter] = useState<'all' | 'sample' | 'operational'>('all');

  // Threshold form state
  const [gradeId, setGradeId] = useState('');
  const [warehouseId, setWarehouseId] = useState('');
  const [thicknessMm, setThicknessMm] = useState('');
  const [unit, setUnit] = useState('pcs');
  const [minQty, setMinQty] = useState('10');
  const [thMsg, setThMsg] = useState<string | null>(null);
  const [thErr, setThErr] = useState<string | null>(null);

  const thresholdsQ = useQuery({
    queryKey: ['thresholds', orgId],
    queryFn: fetchThresholds,
    enabled: tab === 'thresholds',
  });
  const gradesQ = useQuery({
    queryKey: ['grades', orgId, 'th'],
    queryFn: () => fetchGrades({ activeOnly: true }),
    enabled: tab === 'thresholds',
  });
  const whQ = useQuery({
    queryKey: ['warehouses', orgId, 'th'],
    queryFn: () => fetchWarehouses(true),
    enabled: tab === 'thresholds',
  });

  const addTh = useMutation({
    mutationFn: () =>
      createThreshold({
        material_grade_id: gradeId,
        warehouse_id: warehouseId || undefined,
        thickness_mm: thicknessMm || undefined,
        unit,
        min_qty: minQty,
      }),
    onSuccess: async () => {
      setThErr(null);
      setThMsg('Low-stock threshold saved.');
      setThicknessMm('');
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['thresholds', orgId] }),
        qc.invalidateQueries({ queryKey: ['dashboard', orgId] }),
      ]);
    },
    onError: (e) => {
      setThMsg(null);
      setThErr(e instanceof Error ? e.message : 'Unable to save threshold.');
    },
  });

  const handleThSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!gradeId) return;
    addTh.mutate();
  };

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-navy">Reports &amp; Stock Alerts</h1>
        <p className="mt-0.5 text-sm text-ink-muted">
          Download complete authorized datasets as CSV, Excel (XLSX), or PDF — or configure low-stock reorder alerts.
        </p>
      </div>

      <div className="flex gap-1 border-b border-steel-line">
        <button
          type="button"
          onClick={() => setSearchParams({})}
          className={`border-b-2 px-4 py-2 text-sm font-semibold ${tab === 'exports' ? 'border-[#10b981] text-navy' : 'border-transparent text-ink-muted'}`}
        >
          Report Exports
        </button>
        <button
          type="button"
          onClick={() => setSearchParams({ tab: 'thresholds' })}
          className={`border-b-2 px-4 py-2 text-sm font-semibold ${tab === 'thresholds' ? 'border-[#10b981] text-navy' : 'border-transparent text-ink-muted'}`}
        >
          Low-Stock Thresholds
        </button>
      </div>

      {tab === 'exports' ? (
        <>
          <div className="flex flex-wrap items-center gap-3 rounded-md border border-steel-line bg-white p-3 text-xs">
            <span className="font-semibold text-navy">Date Filter (for Receipts &amp; Transactions):</span>
            <input type="date" aria-label="Export from date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="rounded border border-steel-strong px-2 py-1" />
            <input type="date" aria-label="Export to date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="rounded border border-steel-strong px-2 py-1" />
            <select
              aria-label="Export dataset scope"
              value={sampleFilter}
              onChange={(e) => setSampleFilter(e.target.value as 'all' | 'sample' | 'operational')}
              className="rounded border border-steel-strong bg-white px-2 py-1"
            >
              <option value="all">All records</option>
              <option value="operational">Operational only</option>
              <option value="sample">Sample data only</option>
            </select>
            {(dateFrom || dateTo) && (
              <button type="button" onClick={() => { setDateFrom(''); setDateTo(''); }} className="text-accent hover:underline">
                Clear dates
              </button>
            )}
          </div>

          {!canExport ? (
            <div className="rounded-md border border-steel-line bg-white p-5 text-sm text-ink-muted">
              Your role does not have permission to export reports.
            </div>
          ) : (
            <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
              {REPORTS.filter((r) => !r.reqPerm || hasPermission(r.reqPerm)).map((r) => (
                <section key={r.key} className="flex flex-col justify-between rounded-md border border-steel-line bg-white p-4">
                  <div>
                    <h2 className="text-sm font-semibold text-navy">{r.title}</h2>
                    <p className="mt-1 text-xs text-ink-muted">{r.desc}</p>
                  </div>
                  <div className="mt-4 flex flex-wrap gap-2">
                    <a
                      href={reportExportUrl(r.key, 'csv', dateFrom || undefined, dateTo || undefined, sampleFilter)}
                      className="inline-flex items-center gap-1 rounded border border-steel-strong bg-white px-2.5 py-1 text-xs font-semibold text-navy hover:bg-steel-bg"
                    >
                      <Download className="h-3.5 w-3.5" /> CSV
                    </a>
                    <a
                      href={reportExportUrl(r.key, 'xlsx', dateFrom || undefined, dateTo || undefined, sampleFilter)}
                      className="inline-flex items-center gap-1 rounded border border-[#10b981] bg-[#ecfdf5] px-2.5 py-1 text-xs font-semibold text-[#065f46] hover:bg-[#d1fae5]"
                    >
                      <FileSpreadsheet className="h-3.5 w-3.5" /> Excel
                    </a>
                    <a
                      href={reportExportUrl(r.key, 'pdf', dateFrom || undefined, dateTo || undefined, sampleFilter)}
                      className="inline-flex items-center gap-1 rounded bg-navy px-2.5 py-1 text-xs font-semibold text-white hover:bg-navy-hover"
                    >
                      <FileText className="h-3.5 w-3.5" /> PDF
                    </a>
                  </div>
                </section>
              ))}
            </div>
          )}
        </>
      ) : (
        <div className="space-y-4">
          {canManageWh && (
            <form onSubmit={handleThSubmit} className="rounded-md border border-steel-line bg-white p-4 space-y-3 text-xs">
              <h2 className="text-sm font-semibold text-navy">Add Low-Stock Rule</h2>
              {thMsg && <div className="rounded bg-[#ecfdf5] px-3 py-1.5 text-[#065f46]">{thMsg}</div>}
              {thErr && <div role="alert" className="rounded bg-[#fde8e8] px-3 py-1.5 text-[#8f1d1d]">{thErr}</div>}
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
                <label>
                  <span className="font-medium text-ink">Material Grade *</span>
                  <select required value={gradeId} onChange={(e) => setGradeId(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2 py-1.5 text-sm">
                    <option value="">Select grade…</option>
                    {(gradesQ.data?.items ?? []).map((g) => (
                      <option key={g.id} value={g.id}>{g.grade_name}</option>
                    ))}
                  </select>
                </label>
                <label>
                  <span className="font-medium text-ink">Thickness (mm)</span>
                  <input type="number" step="any" min="0.1" value={thicknessMm} onChange={(e) => setThicknessMm(e.target.value)} placeholder="Any" className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5 text-sm" />
                </label>
                <label>
                  <span className="font-medium text-ink">Warehouse</span>
                  <select value={warehouseId} onChange={(e) => setWarehouseId(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2 py-1.5 text-sm">
                    <option value="">All warehouses</option>
                    {(whQ.data?.items ?? []).map((w) => (
                      <option key={w.id} value={w.id}>{w.name}</option>
                    ))}
                  </select>
                </label>
                <label>
                  <span className="font-medium text-ink">Unit *</span>
                  <select value={unit} onChange={(e) => setUnit(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2 py-1.5 text-sm">
                    {['pcs', 'kg', 'tonne', 'm', 'm2'].map((u) => <option key={u} value={u}>{u}</option>)}
                  </select>
                </label>
                <label>
                  <span className="font-medium text-ink">Minimum Usable Qty *</span>
                  <input type="number" step="any" min="0.01" required value={minQty} onChange={(e) => setMinQty(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5 text-sm" />
                </label>
              </div>
              <button type="submit" disabled={addTh.isPending} className="rounded bg-navy px-4 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover disabled:opacity-50">
                Save Threshold
              </button>
            </form>
          )}

          {thresholdsQ.isError && (
            <div role="alert" className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-xs text-[#8f1d1d]">
              Unable to load low-stock thresholds.
            </div>
          )}
          <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                  <th className="px-3 py-2.5">Grade</th>
                  <th className="px-3 py-2.5">Thickness</th>
                  <th className="px-3 py-2.5">Warehouse</th>
                  <th className="px-3 py-2.5">Usable / Min</th>
                  <th className="px-3 py-2.5">Shortfall</th>
                  <th className="px-3 py-2.5">Status</th>
                </tr>
              </thead>
              <tbody>
                {(thresholdsQ.data ?? []).length === 0 ? (
                  <tr><td colSpan={6} className="px-4 py-6 text-ink-muted">No reorder thresholds configured yet.</td></tr>
                ) : (thresholdsQ.data ?? []).map((t) => (
                  <tr key={t.id} className="border-b border-steel-bg">
                    <td className="px-3 py-2.5 font-semibold text-navy">{t.grade_name}</td>
                    <td className="px-3 py-2.5 font-mono">{t.thickness_mm ? `${t.thickness_mm} mm` : 'Any'}</td>
                    <td className="px-3 py-2.5">{t.warehouse_name ?? 'All'}</td>
                    <td className="px-3 py-2.5 font-mono">{t.current_usable_qty} / {t.min_qty} {t.unit}</td>
                    <td className="px-3 py-2.5 font-mono">{t.shortfall_qty} {t.unit}</td>
                    <td className="px-3 py-2.5">
                      <StatusBadge tone={t.alert_status === 'OK' ? 'ok' : t.alert_status === 'LOW_STOCK' ? 'warn' : 'err'}>
                        {t.alert_status.replace(/_/g, ' ')}
                      </StatusBadge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
