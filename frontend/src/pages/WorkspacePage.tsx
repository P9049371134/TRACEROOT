import { useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  CheckCircle2,
  Circle,
  PackagePlus,
  RefreshCw,
  ShieldAlert,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { fetchDashboardAnalytics } from '../api/analytics';
import { fetchGrades, fetchWarehouses } from '../api/inventory';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatIndianDate } from '../utils/factoryDate';
import { formatINR, formatNumber } from '../utils/format';

const QC_COLORS: Record<string, string> = {
  PASSED: '#10b981',
  PENDING: '#f59e0b',
  ON_HOLD: '#d97706',
  CONDITIONAL: '#0ea5e9',
  FAILED: '#ef4444',
  REJECTED: '#991b1b',
};

const PRESETS = [
  { id: 'today', label: 'Today' },
  { id: 'last_7d', label: 'Last 7 days' },
  { id: 'last_30d', label: 'Last 30 days' },
  { id: 'current_month', label: 'This month' },
  { id: 'previous_month', label: 'Last month' },
];

export function WorkspacePage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';

  const [preset, setPreset] = useState('last_30d');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [gradeId, setGradeId] = useState('');
  const [warehouseId, setWarehouseId] = useState('');
  const [unit, setUnit] = useState('');
  const [sampleFilter, setSampleFilter] = useState<'all' | 'sample' | 'operational'>('all');
  const [checklistDismissed, setChecklistDismissed] = useState(false);

  useEffect(() => {
    try {
      setChecklistDismissed(
        typeof localStorage !== 'undefined' && typeof localStorage.getItem === 'function'
          ? localStorage.getItem(`tr_setup_dismissed_${orgId}`) === '1'
          : false,
      );
    } catch {
      setChecklistDismissed(false);
    }
  }, [orgId]);

  const canReadInv = hasPermission('inventory.read');
  const canReadGrades = hasPermission('grades.read');
  const canReadWh = hasPermission('warehouses.read');
  const canReadFinancial = hasPermission('financial.read');

  const dashQ = useQuery({
    queryKey: ['dashboard', orgId, preset, dateFrom, dateTo, gradeId, warehouseId, unit, sampleFilter],
    queryFn: () =>
      fetchDashboardAnalytics({
        preset: dateFrom && dateTo ? undefined : preset,
        dateFrom: dateFrom || undefined,
        dateTo: dateTo || undefined,
        gradeId: gradeId || undefined,
        warehouseId: warehouseId || undefined,
        unit: unit || undefined,
        sampleFilter,
      }),
    enabled: Boolean(auth && canReadInv),
  });

  const gradesQ = useQuery({
    queryKey: ['grades', orgId, 'filter'],
    queryFn: () => fetchGrades({ activeOnly: false }),
    enabled: canReadGrades,
  });

  const whQ = useQuery({
    queryKey: ['warehouses', orgId, 'filter'],
    queryFn: () => fetchWarehouses(false),
    enabled: canReadWh,
  });

  if (!auth) return null;

  const d = dashQ.data;
  const setupIncomplete = d?.setup_checklist?.some((s) => !s.completed) ?? false;

  const toggleDismissChecklist = (dismiss: boolean) => {
    setChecklistDismissed(dismiss);
    try {
      if (typeof localStorage !== 'undefined' && typeof localStorage.setItem === 'function') {
        localStorage.setItem(`tr_setup_dismissed_${orgId}`, dismiss ? '1' : '0');
      }
    } catch {
      // ignore storage restrictions
    }
  };

  return (
    <div className="space-y-6">
      {/* Header & actions */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy">Factory Operations</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            {auth.active_organization?.org_name}
            {d?.date_from && d?.date_to && (
              <>
                {' '}· {formatIndianDate(d.date_from)} – {formatIndianDate(d.date_to)} ({d.timezone})
              </>
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {setupIncomplete && checklistDismissed && (
            <button
              type="button"
              onClick={() => toggleDismissChecklist(false)}
              className="rounded border border-steel-strong bg-white px-3 py-1.5 text-xs font-semibold text-navy hover:bg-steel-bg"
            >
              Show Setup Guide
            </button>
          )}
          <button
            type="button"
            onClick={() => void dashQ.refetch()}
            className="inline-flex items-center gap-1.5 rounded border border-steel-strong bg-white px-3 py-1.5 text-xs font-semibold text-navy hover:bg-steel-bg"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
          {canReadInv && hasPermission('assemblies.read') && hasPermission('cutting.read') && (
            <Link className="rounded border border-steel-strong bg-white px-3 py-1.5 text-xs font-semibold text-navy hover:bg-steel-bg" to="/manufacturing/history-flow">
              Production history
            </Link>
          )}
          {hasPermission('inventory.receive') && (
            <Link
              to="/receive"
              className="inline-flex items-center gap-1.5 rounded bg-navy px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover"
            >
              <PackagePlus className="h-3.5 w-3.5" />
              Receive Material
            </Link>
          )}
        </div>
      </div>

      {/* Filters */}
      {canReadInv && (
        <section className="flex flex-wrap items-center gap-2 rounded-md border border-steel-line bg-white p-3 text-xs">
          <div className="flex flex-wrap gap-1">
            {PRESETS.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => {
                  setPreset(p.id);
                  setDateFrom('');
                  setDateTo('');
                }}
                className={`rounded px-2.5 py-1 font-semibold transition-colors ${
                  preset === p.id && !dateFrom && !dateTo
                    ? 'bg-navy text-white'
                    : 'bg-steel-bg text-ink-muted hover:text-navy'
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>
          <input
            type="date"
            aria-label="From date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            className="rounded border border-steel-strong px-2 py-1"
          />
          <input
            type="date"
            aria-label="To date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
            className="rounded border border-steel-strong px-2 py-1"
          />
          {canReadGrades && (
            <select
              aria-label="Filter by grade"
              value={gradeId}
              onChange={(e) => setGradeId(e.target.value)}
              className="rounded border border-steel-strong bg-white px-2 py-1"
            >
              <option value="">All grades</option>
              {(gradesQ.data?.items ?? []).map((g) => (
                <option key={g.id} value={g.id}>
                  {g.grade_name}
                </option>
              ))}
            </select>
          )}
          {canReadWh && (
            <select
              aria-label="Filter by warehouse"
              value={warehouseId}
              onChange={(e) => setWarehouseId(e.target.value)}
              className="rounded border border-steel-strong bg-white px-2 py-1"
            >
              <option value="">All warehouses</option>
              {(whQ.data?.items ?? []).map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
          )}
          <select
            aria-label="Filter by unit"
            value={unit}
            onChange={(e) => setUnit(e.target.value)}
            className="rounded border border-steel-strong bg-white px-2 py-1"
          >
            <option value="">All units</option>
            {['pcs', 'kg', 'tonne', 'm', 'm2', 'mm2'].map((u) => (
              <option key={u} value={u}>
                {u}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by dataset"
            value={sampleFilter}
            onChange={(e) => setSampleFilter(e.target.value as 'all' | 'sample' | 'operational')}
            className="rounded border border-steel-strong bg-white px-2 py-1"
          >
            <option value="all">All records</option>
            <option value="operational">Operational only</option>
            <option value="sample">Sample data only</option>
          </select>
        </section>
      )}

      {/* Guided first-time setup checklist */}
      {d && setupIncomplete && !checklistDismissed && (
        <section className="rounded-md border border-[#10b981]/50 bg-[#ecfdf5]/60 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold text-navy">Getting Started with Your Factory</h2>
              <p className="text-xs text-ink-muted">
                Complete these steps to set up live material tracking.
              </p>
            </div>
            <button
              type="button"
              onClick={() => toggleDismissChecklist(true)}
              className="text-xs font-medium text-ink-muted hover:underline"
            >
              Dismiss
            </button>
          </div>
          <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {d.setup_checklist.map((step) => (
              <Link
                key={step.key}
                to={step.href}
                className="flex items-center gap-2 rounded border border-steel-line bg-white px-3 py-2 text-xs hover:border-[#10b981]"
              >
                {step.completed ? (
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-[#10b981]" />
                ) : (
                  <Circle className="h-4 w-4 shrink-0 text-steel-strong" />
                )}
                <span className={step.completed ? 'text-ink-muted line-through' : 'font-medium text-navy'}>
                  {step.label}
                </span>
              </Link>
            ))}
          </div>
        </section>
      )}

      {!canReadInv ? (
        <div className="rounded-md border border-steel-line bg-white p-6 text-sm text-ink-muted">
          You do not have inventory visibility in this factory. Contact your Factory Administrator if you need access.
        </div>
      ) : dashQ.isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {[1, 2, 3, 4].map((n) => (
            <div key={n} className="h-24 animate-pulse rounded-md border border-steel-line bg-white" />
          ))}
        </div>
      ) : dashQ.isError || !d || !d.valuation ? (
        <div className="rounded border border-status-err/40 bg-[#fde8e8] p-4 text-sm text-[#8f1d1d]">
          Could not load live factory metrics. Please try refreshing.
        </div>
      ) : (
        <>
          {/* KPI Summary Cards */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <section className="rounded-md border border-t-[3px] border-steel-line border-t-[#10b981] bg-white p-4">
              <div className="text-[11px] font-semibold uppercase tracking-wide text-ink-muted">
                Current Inventory Value
              </div>
              <div className="mt-1.5 font-mono text-xl font-bold text-navy">
                {d.valuation.restricted
                  ? 'Restricted'
                  : d.valuation.total_inr
                    ? formatINR(d.valuation.total_inr)
                    : 'Unavailable'}
              </div>
              <div className="mt-1 text-[11px] text-ink-muted">
                {d.valuation.restricted
                  ? 'Financial access required'
                  : d.valuation.is_partial
                    ? `Partial (${d.valuation.items_missing_cost} missing cost)`
                    : `${d.valuation.items_valued} item(s) valued`}
              </div>
            </section>

            <section className="rounded-md border border-t-[3px] border-steel-line border-t-navy bg-white p-4">
              <div className="text-[11px] font-semibold uppercase tracking-wide text-ink-muted">
                Pending Quality Checks
              </div>
              <div className="mt-1.5 font-mono text-2xl font-bold text-navy">
                {d.counts.pending_inspections}
              </div>
              <Link to="/inspections" className="mt-1 inline-block text-[11px] text-accent hover:underline">
                {d.counts.quarantined_lots_open} quarantine lot(s) open →
              </Link>
            </section>

            <section className="rounded-md border border-t-[3px] border-steel-line border-t-[#0ea5e9] bg-white p-4">
              <div className="text-[11px] font-semibold uppercase tracking-wide text-ink-muted">
                Active Reservations
              </div>
              <div className="mt-1.5 font-mono text-2xl font-bold text-navy">
                {d.counts.active_reservations}
              </div>
              <Link to="/reservations" className="mt-1 inline-block text-[11px] text-accent hover:underline">
                {d.counts.overdue_reservations > 0
                  ? `${d.counts.overdue_reservations} overdue`
                  : 'All within expiry window'} →
              </Link>
            </section>

            <section className="rounded-md border border-t-[3px] border-steel-line border-t-[#f59e0b] bg-white p-4">
              <div className="text-[11px] font-semibold uppercase tracking-wide text-ink-muted">
                Stock Alerts
              </div>
              <div className="mt-1.5 font-mono text-2xl font-bold text-navy">
                {d.counts.low_stock_alerts + d.counts.out_of_stock_alerts}
              </div>
              <div className="mt-1 text-[11px] text-ink-muted">
                {d.counts.out_of_stock_alerts} out of stock · {d.counts.low_stock_alerts} low
              </div>
            </section>
          </div>

          {/* Manufacturing, Remnants & Assembly Summary */}
          {d.manufacturing && (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <section className="rounded-md border border-steel-line bg-white p-4">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-ink-muted">
                  Cutting Operations
                </div>
                <div className="mt-1.5 flex items-baseline gap-2 font-mono">
                  <span className="text-xl font-bold text-navy">{d.manufacturing.active_cutting_jobs}</span>
                  <span className="text-[11px] text-ink-muted">active</span>
                  <span className="text-sm font-semibold text-[#065f46]">
                    {d.manufacturing.completed_cutting_jobs}
                  </span>
                  <span className="text-[11px] text-ink-muted">done in range</span>
                </div>
                <Link to="/manufacturing/cutting" className="mt-1 inline-block text-[11px] text-accent hover:underline">
                  Avg utilization: {d.manufacturing.avg_utilization_pct ? `${d.manufacturing.avg_utilization_pct}%` : '—'} →
                </Link>
              </section>

              <section className="rounded-md border border-steel-line bg-white p-4">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-ink-muted">
                  Reusable Remnants
                </div>
                <div className="mt-1.5 font-mono text-xl font-bold text-navy">
                  {d.manufacturing.available_remnants_count}
                  <span className="ml-1.5 text-xs font-normal text-ink-muted">
                    ({formatNumber(d.manufacturing.available_remnants_weight_kg)} kg)
                  </span>
                </div>
                <div className="mt-1 text-[11px] text-ink-muted">
                  {d.valuation.restricted
                    ? `${formatNumber(d.manufacturing.available_remnants_area_mm2)} mm²`
                    : d.manufacturing.estimated_remnant_value_inr
                      ? `Est. value: ${formatINR(d.manufacturing.estimated_remnant_value_inr)}`
                      : `${formatNumber(d.manufacturing.available_remnants_area_mm2)} mm²`}
                </div>
              </section>

              <section className="rounded-md border border-steel-line bg-white p-4">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-ink-muted">
                  Remnant Reuse &amp; Scrap
                </div>
                <div className="mt-1.5 font-mono text-sm font-bold text-[#065f46]">
                  {d.manufacturing.realized_remnant_reuse_count} cut(s) reused
                  {!d.valuation.restricted && d.manufacturing.realized_remnant_value_inr && (
                    <span className="ml-1 font-normal text-ink-muted">
                      ({formatINR(d.manufacturing.realized_remnant_value_inr)})
                    </span>
                  )}
                </div>
                <div className="mt-1 text-[11px] text-[#8f1d1d]">
                  Scrap: {formatNumber(d.manufacturing.scrap_weight_kg)} kg
                  {!d.valuation.restricted && d.manufacturing.scrap_value_inr
                    ? ` · ${formatINR(d.manufacturing.scrap_value_inr)}`
                    : ''}
                </div>
              </section>

              <section className="rounded-md border border-steel-line bg-white p-4">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-ink-muted">
                  Assemblies &amp; Finished
                </div>
                <div className="mt-1.5 flex items-baseline gap-2 font-mono">
                  <span className="text-xl font-bold text-navy">{d.manufacturing.active_assembly_orders}</span>
                  <span className="text-[11px] text-ink-muted">active orders</span>
                </div>
                <Link to="/manufacturing/finished-products" className="mt-1 inline-block text-[11px] text-accent hover:underline">
                  {d.manufacturing.finished_products_count} finished product(s) →
                </Link>
              </section>
            </div>
          )}

          {/* Per-Unit Balances (never mixes pcs, kg, m!) */}
          <section className="rounded-md border border-steel-line bg-white p-4">
            <h2 className="text-sm font-semibold text-navy">Stock Balances by Unit</h2>
            {d.balances_by_unit.length === 0 ? (
              <p className="mt-2 text-xs text-ink-muted">
                No inventory received yet.{' '}
                <Link to="/receive" className="font-semibold text-accent hover:underline">
                  Receive your first material →
                </Link>
              </p>
            ) : (
              <div className="mt-3 overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                      <th className="px-3 py-2">Unit</th>
                      <th className="px-3 py-2">On Hand</th>
                      <th className="px-3 py-2">Production Ready</th>
                      <th className="px-3 py-2">Reserved</th>
                      <th className="px-3 py-2">Issued</th>
                      <th className="px-3 py-2">Quarantined</th>
                      <th className="px-3 py-2">Scrapped</th>
                      <th className="px-3 py-2">Known Weight (kg)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.balances_by_unit.map((ub) => (
                      <tr key={ub.unit} className="border-b border-steel-bg font-mono">
                        <td className="px-3 py-2 font-sans font-semibold text-navy">{ub.unit}</td>
                        <td className="px-3 py-2 font-semibold">{formatNumber(ub.physical_qty)}</td>
                        <td className="px-3 py-2 text-[#065f46]">{formatNumber(ub.usable_qty)}</td>
                        <td className="px-3 py-2">{formatNumber(ub.reserved_qty)}</td>
                        <td className="px-3 py-2">{formatNumber(ub.issued_qty)}</td>
                        <td className="px-3 py-2 text-[#92400e]">{formatNumber(ub.quarantined_qty)}</td>
                        <td className="px-3 py-2 text-[#8f1d1d]">{formatNumber(ub.scrapped_qty)}</td>
                        <td className="px-3 py-2">{formatNumber(ub.known_weight_kg)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Interactive Charts */}
          <div className="grid gap-4 lg:grid-cols-2">
            <section className="rounded-md border border-steel-line bg-white p-4">
              <h2 className="text-sm font-semibold text-navy">Receipts vs Issues Over Time</h2>
              <p className="text-[11px] text-ink-muted">
                Issued stock is tracked separately from final consumption.
              </p>
              <div className="mt-3 h-60">
                {d.receipts_vs_issues.length === 0 ? (
                  <p className="pt-16 text-center text-xs text-ink-muted">No receipts or issues in this date range.</p>
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={d.receipts_vs_issues.map((r) => ({
                        label: `${r.date.slice(5)} (${r.unit})`,
                        Receipts: Number(r.receipt_qty),
                        Issues: Number(r.issue_qty),
                      }))}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="label" tick={{ fontSize: 10 }} />
                      <YAxis tick={{ fontSize: 10 }} />
                      <Tooltip />
                      <Legend wrapperStyle={{ fontSize: 11 }} />
                      <Bar dataKey="Receipts" fill="#10b981" radius={[3, 3, 0, 0]} />
                      <Bar dataKey="Issues" fill="#1b2538" radius={[3, 3, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                )}
              </div>
            </section>

            <section className="rounded-md border border-steel-line bg-white p-4">
              <h2 className="text-sm font-semibold text-navy">Quality Disposition Distribution</h2>
              <p className="text-[11px] text-ink-muted">
                Based on effective batch and item inspection status.
              </p>
              <div className="mt-3 h-60">
                {d.quality_distribution.length === 0 ? (
                  <p className="pt-16 text-center text-xs text-ink-muted">No material items yet.</p>
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie
                        data={d.quality_distribution}
                        dataKey="count"
                        nameKey="status"
                        innerRadius={52}
                        outerRadius={82}
                        paddingAngle={2}
                      >
                        {d.quality_distribution.map((entry) => (
                          <Cell key={entry.status} fill={QC_COLORS[entry.status] ?? '#64748b'} />
                        ))}
                      </Pie>
                      <Tooltip />
                      <Legend wrapperStyle={{ fontSize: 11 }} />
                    </PieChart>
                  </ResponsiveContainer>
                )}
              </div>
            </section>

            <section className="rounded-md border border-steel-line bg-white p-4">
              <h2 className="text-sm font-semibold text-navy">Inventory by Material Grade</h2>
              <div className="mt-3 h-60">
                {d.by_grade.length === 0 ? (
                  <p className="pt-16 text-center text-xs text-ink-muted">No grade balances available.</p>
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      layout="vertical"
                      data={d.by_grade.map((g) => ({
                        label: `${g.grade_name} (${g.unit})`,
                        Usable: Number(g.usable_qty),
                        OnHand: Number(g.physical_qty),
                      }))}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis type="number" tick={{ fontSize: 10 }} />
                      <YAxis type="category" dataKey="label" width={115} tick={{ fontSize: 10 }} />
                      <Tooltip />
                      <Legend wrapperStyle={{ fontSize: 11 }} />
                      <Bar dataKey="OnHand" fill="#94a3b8" radius={[0, 3, 3, 0]} />
                      <Bar dataKey="Usable" fill="#10b981" radius={[0, 3, 3, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                )}
              </div>
            </section>

            <section className="rounded-md border border-steel-line bg-white p-4">
              <h2 className="text-sm font-semibold text-navy">Inventory by Warehouse</h2>
              <div className="mt-3 h-60">
                {d.by_warehouse.length === 0 ? (
                  <p className="pt-16 text-center text-xs text-ink-muted">No warehouse balances available.</p>
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={d.by_warehouse.map((w) => ({
                        label: `${w.warehouse_name} (${w.unit})`,
                        OnHand: Number(w.physical_qty),
                        Usable: Number(w.usable_qty),
                      }))}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="label" tick={{ fontSize: 10 }} />
                      <YAxis tick={{ fontSize: 10 }} />
                      <Tooltip />
                      <Legend wrapperStyle={{ fontSize: 11 }} />
                      <Bar dataKey="OnHand" fill="#1b2538" radius={[3, 3, 0, 0]} />
                      <Bar dataKey="Usable" fill="#0d9488" radius={[3, 3, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                )}
              </div>
            </section>

            <section className="rounded-md border border-steel-line bg-white p-4">
              <h2 className="text-sm font-semibold text-navy">Recorded Scrap Trend</h2>
              <div className="mt-3 h-52">
                {d.scrap_trend.length === 0 ? (
                  <p className="pt-16 text-center text-xs text-ink-muted">No scrap recorded in this range.</p>
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={d.scrap_trend.map((s) => ({
                        label: `${s.date.slice(5)} (${s.unit})`,
                        Scrap: Number(s.scrap_qty),
                      }))}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="label" tick={{ fontSize: 10 }} />
                      <YAxis tick={{ fontSize: 10 }} />
                      <Tooltip />
                      <Bar dataKey="Scrap" fill="#ef4444" radius={[3, 3, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                )}
              </div>
            </section>

            <section className="rounded-md border border-steel-line bg-white p-4">
              <h2 className="text-sm font-semibold text-navy">Stock Movement Activity</h2>
              <div className="mt-3 h-52">
                {d.movement_activity.length === 0 ? (
                  <p className="pt-16 text-center text-xs text-ink-muted">No movements in this range.</p>
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={d.movement_activity}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="reason" tick={{ fontSize: 10 }} />
                      <YAxis allowDecimals={false} tick={{ fontSize: 10 }} />
                      <Tooltip />
                      <Bar dataKey="count" fill="#0f766e" radius={[3, 3, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                )}
              </div>
            </section>
          </div>

          {/* Alerts & Recent Receipts */}
          <div className="grid gap-4 lg:grid-cols-2">
            <section className="rounded-md border border-steel-line bg-white p-4">
              <div className="flex items-center justify-between">
                <h2 className="flex items-center gap-1.5 text-sm font-semibold text-navy">
                  <AlertTriangle className="h-4 w-4 text-[#f59e0b]" />
                  Low-Stock Alerts
                </h2>
                <Link to="/reports?tab=thresholds" className="text-xs text-accent hover:underline">
                  Manage thresholds →
                </Link>
              </div>
              {d.low_stock_alerts.length === 0 ? (
                <p className="mt-3 text-xs text-ink-muted">No low-stock or out-of-stock alerts active.</p>
              ) : (
                <div className="mt-3 divide-y divide-steel-bg text-xs">
                  {d.low_stock_alerts.map((a) => (
                    <div key={a.id} className="flex items-center justify-between gap-2 py-2.5">
                      <div>
                        <div className="font-semibold text-navy">
                          {a.grade_name}
                          {a.thickness_mm ? ` · ${a.thickness_mm} mm` : ''}
                          {a.warehouse_name ? ` · ${a.warehouse_name}` : ''}
                        </div>
                        <div className="text-[11px] text-ink-muted">
                          Usable: {a.current_usable_qty} {a.unit} · Min: {a.min_qty} {a.unit} · Shortfall: {a.shortfall_qty} {a.unit}
                        </div>
                      </div>
                      <StatusBadge tone={a.alert_status === 'OUT_OF_STOCK' ? 'err' : 'warn'}>
                        {a.alert_status === 'OUT_OF_STOCK' ? 'Out of Stock' : 'Low Stock'}
                      </StatusBadge>
                    </div>
                  ))}
                </div>
              )}
            </section>

            <section className="rounded-md border border-steel-line bg-white p-4">
              <div className="flex items-center justify-between">
                <h2 className="flex items-center gap-1.5 text-sm font-semibold text-navy">
                  <ShieldAlert className="h-4 w-4 text-[#10b981]" />
                  Recent Receipts
                </h2>
                <Link to="/inventory" className="text-xs text-accent hover:underline">
                  View all materials →
                </Link>
              </div>
              {d.recent_receipts.length === 0 ? (
                <p className="mt-3 text-xs text-ink-muted">No goods receipts recorded yet.</p>
              ) : (
                <div className="mt-3 divide-y divide-steel-bg text-xs">
                  {d.recent_receipts.map((rr) => (
                    <div key={rr.receipt_id} className="flex items-center justify-between gap-2 py-2">
                      <div>
                        <Link
                          to={`/inventory/batches/${rr.batch_id}`}
                          className="font-mono font-semibold text-accent hover:underline"
                        >
                          {rr.batch_code}
                        </Link>
                        <span className="ml-2 text-ink-muted">Heat {rr.heat_number}</span>
                        <div className="text-[11px] text-ink-muted">
                          {formatIndianDate(rr.received_date)} · {rr.item_count} item(s)
                        </div>
                      </div>
                      <div className="text-right font-mono">
                        {canReadFinancial && rr.total_cost_inr ? (
                          <div className="font-semibold text-navy">{formatINR(rr.total_cost_inr)}</div>
                        ) : null}
                        {rr.total_weight_kg ? (
                          <div className="text-[11px] text-ink-muted">{formatNumber(rr.total_weight_kg)} kg</div>
                        ) : null}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>

          {/* Recent Stock Transactions */}
          {d.recent_transactions && d.recent_transactions.length > 0 && (
            <section className="rounded-md border border-steel-line bg-white p-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-navy">Recent Stock Transactions</h2>
                <Link to="/transactions" className="text-xs text-accent hover:underline">
                  View ledger →
                </Link>
              </div>
              <div className="mt-3 overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                      <th className="px-3 py-2">Material</th>
                      <th className="px-3 py-2">Reason</th>
                      <th className="px-3 py-2">Quantity</th>
                      <th className="px-3 py-2">Reference</th>
                      <th className="px-3 py-2">Time</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.recent_transactions.map((tx) => (
                      <tr key={tx.entry_id} className="border-b border-steel-bg">
                        <td className="px-3 py-2 font-mono font-semibold">
                          <Link to={`/inventory/items/${tx.material_item_id}`} className="text-accent hover:underline">
                            {tx.material_code}
                          </Link>
                        </td>
                        <td className="px-3 py-2">
                          <StatusBadge tone="neutral">{tx.reason}</StatusBadge>
                        </td>
                        <td className="px-3 py-2 font-mono">
                          {formatNumber(tx.quantity)} {tx.unit}
                        </td>
                        <td className="px-3 py-2 font-mono text-ink-muted">{tx.reference_code ?? '—'}</td>
                        <td className="px-3 py-2 font-mono text-ink-muted">
                          {formatIndianDate(tx.created_at.slice(0, 10))}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
