import { useQuery } from '@tanstack/react-query';
import { Columns, Filter, X } from 'lucide-react';
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { fetchGrades, fetchInventoryItems, fetchLocations, fetchWarehouses } from '../api/inventory';
import { PaginationBar } from '../components/PaginationBar';
import { ShapePreview } from '../components/ShapePreview';
import { StatusBadge, type BadgeTone } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type { MaterialItemDTO } from '../types/inventory';
import { formatIndianDate } from '../utils/factoryDate';
import { formatNumber } from '../utils/format';

function qualityTone(q: string): BadgeTone {
  if (q === 'PASSED') return 'ok';
  if (q === 'FAILED' || q === 'REJECTED') return 'err';
  if (q === 'PENDING' || q === 'ON_HOLD' || q === 'CONDITIONAL') return 'warn';
  return 'neutral';
}

function dimSummary(i: MaterialItemDTO): string {
  if (i.diameter_mm && i.inner_diameter_mm) {
    return `OD ${formatNumber(i.diameter_mm)} / ID ${formatNumber(i.inner_diameter_mm)} × ${formatNumber(i.thickness_mm)} mm`;
  }
  if (i.diameter_mm) {
    return `Ø ${formatNumber(i.diameter_mm)} × ${formatNumber(i.thickness_mm)} mm`;
  }
  if (i.base_mm && i.height_mm) {
    return `B ${formatNumber(i.base_mm)} × H ${formatNumber(i.height_mm)} × ${formatNumber(i.thickness_mm)} mm`;
  }
  const parts = [i.length_mm, i.width_mm, i.thickness_mm].filter(Boolean).map((v) => formatNumber(v));
  return parts.length ? `${parts.join(' × ')} mm` : '—';
}

export function InventoryPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const [searchParams] = useSearchParams();

  const [search, setSearch] = useState('');
  const [quality, setQuality] = useState('');
  const [status, setStatus] = useState('');
  const [warehouseId, setWarehouseId] = useState('');
  const [locationId, setLocationId] = useState(searchParams.get('location') ?? '');
  const [gradeId, setGradeId] = useState('');
  const [shapeType, setShapeType] = useState('');
  const [thicknessMin, setThicknessMin] = useState('');
  const [thicknessMax, setThicknessMax] = useState('');
  const [receivedFrom, setReceivedFrom] = useState('');
  const [receivedTo, setReceivedTo] = useState('');
  const [usableOnly, setUsableOnly] = useState(false);
  const [sortBy, setSortBy] = useState('created_at');
  const [page, setPage] = useState(1);
  const [showFilters, setShowFilters] = useState(Boolean(searchParams.get('location')));
  const [showCols, setShowCols] = useState(false);
  const [cols, setCols] = useState({
    preview: true,
    batch: true,
    grade: true,
    shape: true,
    dims: true,
    balances: true,
    weight: true,
    location: true,
    quality: true,
    received: true,
  });

  const whQ = useQuery({ queryKey: ['warehouses', orgId, 'inv'], queryFn: () => fetchWarehouses() });
  const locQ = useQuery({ queryKey: ['locations', orgId, 'inv'], queryFn: () => fetchLocations() });
  const grQ = useQuery({ queryKey: ['grades', orgId, 'inv'], queryFn: () => fetchGrades() });

  const query = useQuery({
    queryKey: [
      'inventory', orgId, search, quality, status, warehouseId, locationId,
      gradeId, shapeType, thicknessMin, thicknessMax, receivedFrom, receivedTo,
      usableOnly, sortBy, page,
    ],
    queryFn: () =>
      fetchInventoryItems({
        search, quality, status, warehouseId, locationId, gradeId, shapeType,
        thicknessMin, thicknessMax, receivedFrom, receivedTo, usableOnly, sortBy, page,
      }),
  });

  const clearFilters = () => {
    setSearch('');
    setQuality('');
    setStatus('');
    setWarehouseId('');
    setLocationId('');
    setGradeId('');
    setShapeType('');
    setThicknessMin('');
    setThicknessMax('');
    setReceivedFrom('');
    setReceivedTo('');
    setUsableOnly(false);
    setPage(1);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy">Material Inventory</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Manage your raw material sheets, coils, and lots. Pending or held stock is excluded from production-ready availability.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link to="/reservations" className="rounded border border-steel-strong bg-white px-3 py-2 text-xs font-semibold text-navy hover:bg-steel">
            Reservations
          </Link>
          {hasPermission('inventory.receive') && (
            <Link to="/receive" className="rounded bg-navy px-4 py-2 text-xs font-semibold text-white hover:bg-navy-hover">
              + Receive Material
            </Link>
          )}
        </div>
      </div>

      {/* Primary filter bar */}
      <div className="space-y-3 rounded-md border border-steel-line bg-white p-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <input
            placeholder="Search material ID, batch, heat no, grade…"
            value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(1); }}
            className="w-full max-w-xs rounded border border-steel-strong px-3 py-1.5 text-sm"
          />
          <select value={quality} onChange={(e) => { setQuality(e.target.value); setPage(1); }} className="rounded border border-steel-strong bg-white px-2.5 py-1.5 text-xs">
            <option value="">All quality statuses</option>
            {['PENDING', 'PASSED', 'CONDITIONAL', 'ON_HOLD', 'FAILED', 'REJECTED'].map((q) => (
              <option key={q} value={q}>{q.replace('_', ' ')}</option>
            ))}
          </select>
          <select value={sortBy} onChange={(e) => setSortBy(e.target.value)} className="rounded border border-steel-strong bg-white px-2.5 py-1.5 text-xs">
            <option value="created_at">Sort: Newest</option>
            <option value="code">Sort: Material ID</option>
            <option value="received_date">Sort: Receipt Date</option>
          </select>
          <label className="flex items-center gap-1.5 text-xs font-medium text-[#3a4558]">
            <input type="checkbox" checked={usableOnly} onChange={(e) => { setUsableOnly(e.target.checked); setPage(1); }} />
            Production-ready only
          </label>
          <button type="button" onClick={() => setShowFilters((s) => !s)} className="ml-auto inline-flex items-center gap-1 rounded border border-steel-strong bg-white px-2.5 py-1.5 text-xs font-semibold text-navy hover:bg-steel-bg">
            <Filter className="h-3.5 w-3.5" /> Filters
          </button>
          <button type="button" onClick={() => setShowCols((s) => !s)} className="inline-flex items-center gap-1 rounded border border-steel-strong bg-white px-2.5 py-1.5 text-xs font-semibold text-navy hover:bg-steel-bg">
            <Columns className="h-3.5 w-3.5" /> Columns
          </button>
        </div>

        {showFilters && (
          <div className="grid gap-2.5 border-t border-steel-bg pt-3 sm:grid-cols-3 lg:grid-cols-6 text-xs">
            <select value={gradeId} onChange={(e) => { setGradeId(e.target.value); setPage(1); }} className="rounded border border-steel-strong bg-white px-2 py-1.5">
              <option value="">All grades</option>
              {(grQ.data?.items ?? []).map((g) => <option key={g.id} value={g.id}>{g.grade_name}</option>)}
            </select>
            <select value={warehouseId} onChange={(e) => { setWarehouseId(e.target.value); setPage(1); }} className="rounded border border-steel-strong bg-white px-2 py-1.5">
              <option value="">All warehouses</option>
              {(whQ.data?.items ?? []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
            </select>
            <select value={locationId} onChange={(e) => { setLocationId(e.target.value); setPage(1); }} className="rounded border border-steel-strong bg-white px-2 py-1.5">
              <option value="">All racks/locations</option>
              {(locQ.data?.items ?? []).map((l) => <option key={l.id} value={l.id}>{l.code} — {l.name}</option>)}
            </select>
            <select value={shapeType} onChange={(e) => { setShapeType(e.target.value); setPage(1); }} className="rounded border border-steel-strong bg-white px-2 py-1.5">
              <option value="">All shapes</option>
              {['RECTANGULAR_SHEET', 'PLATE', 'CIRCULAR_SHEET', 'RING', 'TRIANGULAR_PLATE', 'IRREGULAR_SHEET', 'OTHER'].map((s) => (
                <option key={s} value={s}>{s.replace(/_/g, ' ')}</option>
              ))}
            </select>
            <input type="number" step="any" placeholder="Min thick (mm)" value={thicknessMin} onChange={(e) => { setThicknessMin(e.target.value); setPage(1); }} className="rounded border border-steel-strong px-2 py-1.5" />
            <input type="number" step="any" placeholder="Max thick (mm)" value={thicknessMax} onChange={(e) => { setThicknessMax(e.target.value); setPage(1); }} className="rounded border border-steel-strong px-2 py-1.5" />
            <select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }} className="rounded border border-steel-strong bg-white px-2 py-1.5">
              <option value="">All stock statuses</option>
              {['AVAILABLE', 'RESERVED', 'ISSUED', 'QUARANTINED', 'SCRAPPED'].map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
            <input type="date" aria-label="Received from" value={receivedFrom} onChange={(e) => { setReceivedFrom(e.target.value); setPage(1); }} className="rounded border border-steel-strong px-2 py-1.5" />
            <input type="date" aria-label="Received to" value={receivedTo} onChange={(e) => { setReceivedTo(e.target.value); setPage(1); }} className="rounded border border-steel-strong px-2 py-1.5" />
            <button type="button" onClick={clearFilters} className="inline-flex items-center justify-center gap-1 rounded border border-steel-strong bg-steel-bg px-2 py-1.5 font-semibold text-navy hover:bg-steel">
              <X className="h-3.5 w-3.5" /> Clear Filters
            </button>
          </div>
        )}

        {showCols && (
          <div className="flex flex-wrap gap-3 border-t border-steel-bg pt-2.5 text-xs">
            {(Object.keys(cols) as Array<keyof typeof cols>).map((k) => (
              <label key={k} className="flex items-center gap-1.5 capitalize">
                <input
                  type="checkbox"
                  checked={cols[k]}
                  onChange={() => setCols((prev) => ({ ...prev, [k]: !prev[k] }))}
                />
                {k}
              </label>
            ))}
          </div>
        )}
      </div>

      <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
        {query.isLoading ? (
          <p className="p-4 text-sm text-ink-muted">Loading materials…</p>
        ) : query.isError ? (
          <p role="alert" className="p-4 text-sm text-status-err">Unable to load inventory records.</p>
        ) : (query.data?.items ?? []).length === 0 ? (
          <div className="p-6 text-sm text-ink-muted">
            No material items match your filters.
            {hasPermission('inventory.receive') && (
              <>
                {' '}
                <Link to="/receive" className="font-semibold text-accent hover:underline">
                  Receive your first material batch →
                </Link>
              </>
            )}
          </div>
        ) : (
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-steel-line bg-steel uppercase tracking-wide text-[#3a4558]">
                {cols.preview && <th className="px-2 py-2.5">Shape</th>}
                <th className="px-3 py-2.5">Material ID</th>
                {cols.batch && <th className="px-3 py-2.5">Batch</th>}
                {cols.grade && <th className="px-3 py-2.5">Grade</th>}
                {cols.dims && <th className="px-3 py-2.5">Dimensions</th>}
                {cols.balances && <th className="px-3 py-2.5">Avail / Res / Qrn</th>}
                {cols.weight && <th className="px-3 py-2.5">Weight</th>}
                {cols.location && <th className="px-3 py-2.5">Location</th>}
                {cols.quality && <th className="px-3 py-2.5">Quality</th>}
                <th className="px-3 py-2.5">Status</th>
                {cols.received && <th className="px-3 py-2.5">Received</th>}
              </tr>
            </thead>
            <tbody>
              {(query.data?.items ?? []).map((i) => (
                <tr key={i.id} className="border-b border-steel-bg hover:bg-[#fafbfc]">
                  {cols.preview && (
                    <td className="px-2 py-1.5">
                      <ShapePreview
                        compact
                        shapeType={i.shape_type}
                        geometryJson={i.geometry_json}
                        lengthMm={i.length_mm}
                        widthMm={i.width_mm}
                        diameterMm={i.diameter_mm}
                        innerDiameterMm={i.inner_diameter_mm}
                        baseMm={i.base_mm}
                        heightMm={i.height_mm}
                      />
                    </td>
                  )}
                  <td className="px-3 py-2.5 font-mono font-semibold">
                    <Link to={`/inventory/items/${i.id}`} className="text-accent hover:underline">{i.code}</Link>
                  </td>
                  {cols.batch && (
                    <td className="px-3 py-2.5 font-mono">
                      <Link to={`/inventory/batches/${i.batch_id}`} className="text-navy hover:underline">{i.batch_code}</Link>
                    </td>
                  )}
                  {cols.grade && <td className="px-3 py-2.5 font-medium">{i.grade_name}</td>}
                  {cols.dims && <td className="px-3 py-2.5 font-mono">{dimSummary(i)}</td>}
                  {cols.balances && (
                    <td className="px-3 py-2.5 font-mono">
                      {formatNumber(i.available_qty)} / {formatNumber(i.reserved_qty)} /{' '}
                      <span className={Number(i.quarantined_qty ?? 0) > 0 ? 'font-bold text-[#92400e]' : ''}>
                        {formatNumber(i.quarantined_qty ?? '0')}
                      </span>{' '}
                      {i.unit}
                    </td>
                  )}
                  {cols.weight && <td className="px-3 py-2.5 font-mono">{i.calculated_weight_kg ? `${formatNumber(i.calculated_weight_kg)} kg` : '—'}</td>}
                  {cols.location && <td className="px-3 py-2.5 font-mono">{i.storage_location_code ?? '—'}</td>}
                  {cols.quality && <td className="px-3 py-2.5"><StatusBadge tone={qualityTone(i.quality_disposition)}>{i.quality_disposition}</StatusBadge></td>}
                  <td className="px-3 py-2.5"><StatusBadge tone="neutral">{i.status}</StatusBadge></td>
                  {cols.received && <td className="px-3 py-2.5 font-mono">{formatIndianDate(i.received_date)}</td>}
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
