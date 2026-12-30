import { useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpLeft,
  Clock,
  ExternalLink,
  GitBranch,
  Network,
  RotateCcw,
  Search,
} from 'lucide-react';
import { useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { fetchGrades, fetchParties, fetchWarehouses } from '../api/inventory';
import {
  fetchFactoryNetwork,
  fetchGenealogyGraph,
  fetchGenealogyIntegrity,
  fetchItemTimeline,
  fetchTraceabilityExplorer,
  fetchTreeChildren,
  traceabilityExportUrl,
} from '../api/traceability';
import { GenealogyGraph } from '../components/GenealogyGraph';
import { PaginationBar } from '../components/PaginationBar';
import { ShapePreview } from '../components/ShapePreview';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type {
  ExplorerCategory,
  ExplorerItemDTO,
  TreeNodeDTO,
} from '../types/traceability';
import type { GeoJsonShape } from '../utils/cuttingGeometry';

type ViewMode = 'graph' | 'tree' | 'timeline';

const CATEGORY_TABS: Array<{ key: ExplorerCategory; label: string }> = [
  { key: 'all', label: 'All Materials' },
  { key: 'raw', label: 'Raw Materials' },
  { key: 'batches', label: 'Batches' },
  { key: 'components', label: 'Components' },
  { key: 'remnants', label: 'Remnants' },
  { key: 'finished_products', label: 'Finished Products' },
];

const SHAPE_OPTIONS = [
  { value: '', label: 'All Shapes' },
  { value: 'RECTANGULAR_SHEET', label: 'Rectangular Sheet' },
  { value: 'CIRCULAR_SHEET', label: 'Circular Sheet' },
  { value: 'PLATE', label: 'Plate' },
  { value: 'CUT_COMPONENT', label: 'Cut Component' },
  { value: 'RING', label: 'Ring' },
  { value: 'TRIANGULAR_PLATE', label: 'Triangular Plate' },
  { value: 'REUSABLE_REMNANT', label: 'Reusable Remnant' },
  { value: 'OTHER', label: 'Other / Bulk' },
];

const QC_OPTIONS = ['', 'PASSED', 'PENDING', 'ON_HOLD', 'REJECTED', 'FAILED'];
const STATUS_OPTIONS = [
  '',
  'AVAILABLE',
  'RESERVED',
  'ISSUED',
  'QUARANTINED',
  'CONSUMED',
  'INSTALLED',
  'SCRAPPED',
  'READY_FOR_DISPATCH',
  'IN_PROGRESS',
];

function qcTone(s: string): 'ok' | 'err' | 'warn' | 'neutral' {
  if (s === 'PASSED') return 'ok';
  if (s === 'REJECTED' || s === 'FAILED') return 'err';
  if (s === 'ON_HOLD' || s === 'PENDING') return 'warn';
  return 'neutral';
}

function TreeBranch({ node }: { node: TreeNodeDTO }) {
  const [expanded, setExpanded] = useState(false);
  const q = useQuery({
    queryKey: ['tree-children', node.entity_type, node.entity_id],
    queryFn: () => fetchTreeChildren(node.entity_type, node.entity_id),
    enabled: expanded,
  });

  return (
    <div className="border-l border-steel-line pl-4">
      <div className="flex flex-wrap items-center gap-2 py-1.5 text-xs">
        {node.has_children ? (
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="w-5 rounded border border-steel-strong text-center font-mono text-[10px] hover:bg-steel"
            aria-expanded={expanded}
          >
            {expanded ? '−' : '+'}
          </button>
        ) : (
          <span className="inline-block w-5 text-center text-ink-muted">·</span>
        )}
        <span className="font-mono font-bold text-navy">{node.code}</span>
        {node.relationship_label && (
          <span className="rounded bg-steel px-1.5 py-0.5 text-[10px] font-semibold text-[#3a4558]">
            {node.relationship_label}
          </span>
        )}
        <span className="text-ink-muted">{node.label}</span>
        {node.quality_status && (
          <StatusBadge tone={qcTone(node.quality_status)}>{node.quality_status}</StatusBadge>
        )}
        {node.quantity && node.unit && (
          <span className="font-mono text-ink-muted">
            {node.quantity} {node.unit}
          </span>
        )}
        {node.route_href && (
          <Link to={node.route_href} className="text-accent hover:underline">
            Open
          </Link>
        )}
      </div>
      {expanded && q.isLoading && (
        <div className="pl-6 text-[11px] text-ink-muted">Loading children…</div>
      )}
      {expanded && (q.data ?? []).map((child) => <TreeBranch key={child.id} node={child} />)}
    </div>
  );
}

export function TraceabilityExplorerPage() {
  const [sp, setSp] = useSearchParams();
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const graphPanelRef = useRef<HTMLDivElement | null>(null);

  const canForward = hasPermission('traceability.forward');
  const canReverse = hasPermission('traceability.reverse');
  const canExport = hasPermission('traceability.export');
  const canIntegrity = hasPermission('traceability.integrity');
  const canRecall = hasPermission('recall.analyse');
  const canSuppliers = hasPermission('suppliers.read');
  const canGrades = hasPermission('grades.read');
  const canWarehouses = hasPermission('warehouses.read');

  // Explorer table filters
  const [category, setCategory] = useState<ExplorerCategory>('all');
  const [qInput, setQInput] = useState('');
  const [qFilter, setQFilter] = useState('');
  const [supplierId, setSupplierId] = useState('');
  const [gradeId, setGradeId] = useState('');
  const [shape, setShape] = useState('');
  const [qualityStatus, setQualityStatus] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [warehouseId, setWarehouseId] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [sampleFilter, setSampleFilter] = useState<'all' | 'sample' | 'operational'>('all');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [showFilters, setShowFilters] = useState(false);

  // Graph / Factory Network state
  const [showNetwork, setShowNetwork] = useState(false);
  const [networkMaxNodes, setNetworkMaxNodes] = useState(100);
  const [networkConnectedOnly, setNetworkConnectedOnly] = useState(true);
  const initialTab = (sp.get('tab') as ViewMode | null) ?? 'graph';
  const [viewMode, setViewMode] = useState<ViewMode>(
    initialTab === 'tree' || initialTab === 'timeline' ? initialTab : 'graph',
  );
  const [direction, setDirection] = useState<'both' | 'forward' | 'reverse'>(
    (sp.get('direction') as 'both' | 'forward' | 'reverse' | null) ??
      (canForward && canReverse ? 'both' : canForward ? 'forward' : 'reverse'),
  );
  const [maxDepth, setMaxDepth] = useState(8);
  const [eventFilter, setEventFilter] = useState('');
  const [integrityRan, setIntegrityRan] = useState(false);

  const rootType =
    (sp.get('rootType') as
      | 'MATERIAL_ITEM'
      | 'MATERIAL_BATCH'
      | 'PRODUCT'
      | 'PRODUCT_INSTANCE'
      | null) ?? 'MATERIAL_ITEM';
  const rootId = sp.get('rootId') ?? '';

  // Reference filter options
  const suppliersQ = useQuery({
    queryKey: ['suppliers', orgId, 'trace-filter'],
    queryFn: () => fetchParties('suppliers', { activeOnly: true }),
    enabled: canSuppliers && showFilters,
  });
  const gradesQ = useQuery({
    queryKey: ['grades', orgId, 'trace-filter'],
    queryFn: () => fetchGrades({ activeOnly: true }),
    enabled: canGrades && showFilters,
  });
  const warehousesQ = useQuery({
    queryKey: ['warehouses', orgId, 'trace-filter'],
    queryFn: () => fetchWarehouses(true),
    enabled: canWarehouses && showFilters,
  });

  // Main auto-loaded Explorer query
  const explorerQ = useQuery({
    queryKey: [
      'trace-explorer',
      orgId,
      category,
      qFilter,
      supplierId,
      gradeId,
      shape,
      qualityStatus,
      statusFilter,
      warehouseId,
      dateFrom,
      dateTo,
      sampleFilter,
      page,
      pageSize,
    ],
    queryFn: () =>
      fetchTraceabilityExplorer({
        category,
        q: qFilter || undefined,
        supplierId: supplierId || undefined,
        gradeId: gradeId || undefined,
        shape: shape || undefined,
        qualityStatus: qualityStatus || undefined,
        status: statusFilter || undefined,
        warehouseId: warehouseId || undefined,
        dateFrom: dateFrom || undefined,
        dateTo: dateTo || undefined,
        sampleFilter,
        page,
        pageSize,
      }),
  });

  const graphQ = useQuery({
    queryKey: ['trace-graph', orgId, rootType, rootId, direction, maxDepth, sampleFilter],
    queryFn: () =>
      fetchGenealogyGraph({
        rootType,
        rootId,
        direction,
        maxDepth,
        includeEvidence: true,
        sampleFilter,
      }),
    enabled: Boolean(rootId) && !showNetwork && (viewMode === 'graph' || viewMode === 'tree'),
  });

  const networkQ = useQuery({
    queryKey: ['trace-network', orgId, networkMaxNodes, networkConnectedOnly, sampleFilter],
    queryFn: () =>
      fetchFactoryNetwork({
        maxNodes: networkMaxNodes,
        connectedOnly: networkConnectedOnly,
        sampleFilter,
      }),
    enabled: showNetwork,
  });

  const timelineQ = useQuery({
    queryKey: ['trace-timeline', orgId, rootId, eventFilter],
    queryFn: () => fetchItemTimeline(rootId, eventFilter || undefined),
    enabled: Boolean(rootId) && !showNetwork && rootType === 'MATERIAL_ITEM' && viewMode === 'timeline',
  });

  const integrityQ = useQuery({
    queryKey: ['trace-integrity', orgId],
    queryFn: fetchGenealogyIntegrity,
    enabled: integrityRan && canIntegrity,
  });

  const scrollToGraph = () => {
    window.setTimeout(() => {
      graphPanelRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 80);
  };

  const openItemAction = (
    item: ExplorerItemDTO,
    opts: { dir?: 'both' | 'forward' | 'reverse'; mode?: ViewMode },
  ) => {
    const targetDir = opts.dir ?? direction;
    const targetMode = opts.mode ?? 'graph';
    setShowNetwork(false);
    setDirection(targetDir);
    setViewMode(targetMode);
    setSp({
      rootType: item.entity_type,
      rootId: item.entity_id,
      direction: targetDir,
      tab: targetMode,
    });
    scrollToGraph();
  };

  const selectCategory = (cat: ExplorerCategory) => {
    setCategory(cat);
    setPage(1);
  };

  const resetFilters = () => {
    setCategory('all');
    setQInput('');
    setQFilter('');
    setSupplierId('');
    setGradeId('');
    setShape('');
    setQualityStatus('');
    setStatusFilter('');
    setWarehouseId('');
    setDateFrom('');
    setDateTo('');
    setSampleFilter('all');
    setPage(1);
  };

  const summary = explorerQ.data?.summary;
  const rows = explorerQ.data?.items ?? [];
  const total = explorerQ.data?.total ?? 0;

  const summaryCards: Array<{ key: ExplorerCategory; label: string; value: number; tone?: string }> = [
    { key: 'all', label: 'All Materials', value: summary?.all_materials ?? 0 },
    { key: 'raw', label: 'Raw Materials', value: summary?.raw_materials ?? 0 },
    { key: 'batches', label: 'Batches', value: summary?.batches ?? 0 },
    { key: 'components', label: 'Components', value: summary?.components ?? 0 },
    { key: 'remnants', label: 'Remnants', value: summary?.remnants ?? 0 },
    { key: 'finished_products', label: 'Finished Products', value: summary?.finished_products ?? 0 },
    { key: 'consumed', label: 'Consumed', value: summary?.consumed ?? 0 },
    { key: 'quarantined', label: 'Quarantined', value: summary?.quarantined ?? 0, tone: 'text-amber-700' },
    { key: 'rejected', label: 'Rejected', value: summary?.rejected ?? 0, tone: 'text-red-700' },
  ];

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy">Traceability Explorer</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Browse all authorized materials, batches, remnants, components, and finished products —
            click any row to inspect its recorded lineage.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              setShowNetwork((v) => !v);
              scrollToGraph();
            }}
            className={`inline-flex items-center gap-1.5 rounded border px-3 py-1.5 text-xs font-semibold ${
              showNetwork
                ? 'border-navy bg-navy text-white'
                : 'border-steel-strong bg-white text-navy hover:bg-steel'
            }`}
          >
            <Network className="h-3.5 w-3.5" />
            {showNetwork ? 'Hide Factory Network' : 'View Factory Network'}
          </button>
          {canIntegrity && (
            <button
              type="button"
              onClick={() => setIntegrityRan(true)}
              className="rounded border border-steel-strong bg-white px-3 py-1.5 text-xs font-semibold text-navy hover:bg-steel"
            >
              Check Graph Integrity
            </button>
          )}
          {canRecall && (
            <Link
              to="/traceability/recall"
              className="rounded bg-navy px-3 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover"
            >
              Recall Impact Analysis
            </Link>
          )}
        </div>
      </div>

      {/* Integrity Banner */}
      {integrityQ.isError && (
        <div role="alert" className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-xs text-[#8f1d1d]">
          Unable to run genealogy integrity check.
        </div>
      )}
      {integrityQ.data && (
        <div
          className={`rounded-md border px-4 py-2.5 text-xs ${
            integrityQ.data.is_healthy
              ? 'border-[#10b981]/40 bg-[#ecfdf5] text-[#065f46]'
              : 'border-status-err/40 bg-[#fde8e8] text-[#8f1d1d]'
          }`}
        >
          <strong>Genealogy Integrity Check:</strong> {integrityQ.data.edges_checked} edge(s) scanned —{' '}
          {integrityQ.data.is_healthy
            ? 'No cycles or self-references detected.'
            : `${integrityQ.data.issue_count} issue(s) detected.`}
        </div>
      )}

      {/* Clickable Live Summary Cards */}
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-9">
        {summaryCards.map((card) => {
          const active = category === card.key;
          return (
            <button
              key={card.key}
              type="button"
              onClick={() => selectCategory(card.key)}
              aria-pressed={active}
              className={`rounded-md border px-3 py-2.5 text-left transition-colors ${
                active
                  ? 'border-navy bg-navy text-white'
                  : 'border-steel-line bg-white hover:border-steel-strong hover:bg-steel/30'
              }`}
            >
              <div className={`text-[10px] font-semibold uppercase tracking-wide ${active ? 'text-white/80' : 'text-ink-muted'}`}>
                {card.label}
              </div>
              <div className={`mt-1 text-lg font-bold font-mono ${active ? 'text-white' : (card.tone ?? 'text-navy')}`}>
                {explorerQ.isLoading ? '…' : card.value}
              </div>
            </button>
          );
        })}
      </div>

      {/* Category Tabs + Search + Filters */}
      <section className="space-y-3 rounded-md border border-steel-line bg-white p-3.5 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-steel-bg pb-2.5">
          <div className="flex flex-wrap gap-1" role="tablist" aria-label="Material categories">
            {CATEGORY_TABS.map((t) => (
              <button
                key={t.key}
                type="button"
                role="tab"
                aria-selected={category === t.key}
                onClick={() => selectCategory(t.key)}
                className={`rounded px-3 py-1.5 font-semibold ${
                  category === t.key ? 'bg-navy text-white' : 'text-ink-muted hover:bg-steel'
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-2">
            <select
              aria-label="Data source filter"
              value={sampleFilter}
              onChange={(e) => {
                setSampleFilter(e.target.value as 'all' | 'sample' | 'operational');
                setPage(1);
              }}
              className="rounded border border-steel-strong bg-white px-2 py-1"
            >
              <option value="all">All Records</option>
              <option value="operational">Operational Only</option>
              <option value="sample">Sample Data Only</option>
            </select>
            <button
              type="button"
              onClick={() => setShowFilters((v) => !v)}
              className="rounded border border-steel-strong px-2.5 py-1 font-semibold text-navy hover:bg-steel"
            >
              {showFilters ? 'Hide Filters' : 'More Filters'}
            </button>
            <button
              type="button"
              onClick={resetFilters}
              className="inline-flex items-center gap-1 rounded border border-steel-strong px-2.5 py-1 text-ink-muted hover:bg-steel"
            >
              <RotateCcw className="h-3 w-3" /> Reset
            </button>
          </div>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            setQFilter(qInput.trim());
            setPage(1);
          }}
          className="flex flex-wrap items-center gap-2"
        >
          <div className="relative min-w-[260px] flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-ink-muted" />
            <input
              type="search"
              aria-label="Global traceability search"
              placeholder="Search Material ID, Batch ID, Heat No, Description, Product Serial…"
              value={qInput}
              onChange={(e) => setQInput(e.target.value)}
              className="w-full rounded border border-steel-strong py-1.5 pl-8 pr-3 text-xs"
            />
          </div>
          <button
            type="submit"
            className="rounded bg-navy px-4 py-1.5 font-semibold text-white hover:bg-navy-hover"
          >
            Search
          </button>
        </form>

        {showFilters && (
          <div className="grid gap-2.5 border-t border-steel-bg pt-2.5 sm:grid-cols-2 lg:grid-cols-4">
            {canSuppliers && (
              <label className="space-y-1">
                <span className="font-semibold text-ink-muted">Supplier</span>
                <select
                  value={supplierId}
                  onChange={(e) => {
                    setSupplierId(e.target.value);
                    setPage(1);
                  }}
                  className="w-full rounded border border-steel-strong bg-white px-2 py-1"
                >
                  <option value="">All Suppliers</option>
                  {(suppliersQ.data?.items ?? []).map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.company_name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {canGrades && (
              <label className="space-y-1">
                <span className="font-semibold text-ink-muted">Material Grade</span>
                <select
                  value={gradeId}
                  onChange={(e) => {
                    setGradeId(e.target.value);
                    setPage(1);
                  }}
                  className="w-full rounded border border-steel-strong bg-white px-2 py-1"
                >
                  <option value="">All Grades</option>
                  {(gradesQ.data?.items ?? []).map((g) => (
                    <option key={g.id} value={g.id}>
                      {g.grade_name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label className="space-y-1">
              <span className="font-semibold text-ink-muted">Shape</span>
              <select
                value={shape}
                onChange={(e) => {
                  setShape(e.target.value);
                  setPage(1);
                }}
                className="w-full rounded border border-steel-strong bg-white px-2 py-1"
              >
                {SHAPE_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </label>
            {canWarehouses && (
              <label className="space-y-1">
                <span className="font-semibold text-ink-muted">Warehouse</span>
                <select
                  value={warehouseId}
                  onChange={(e) => {
                    setWarehouseId(e.target.value);
                    setPage(1);
                  }}
                  className="w-full rounded border border-steel-strong bg-white px-2 py-1"
                >
                  <option value="">All Warehouses</option>
                  {(warehousesQ.data?.items ?? []).map((w) => (
                    <option key={w.id} value={w.id}>
                      {w.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label className="space-y-1">
              <span className="font-semibold text-ink-muted">Quality Status</span>
              <select
                value={qualityStatus}
                onChange={(e) => {
                  setQualityStatus(e.target.value);
                  setPage(1);
                }}
                className="w-full rounded border border-steel-strong bg-white px-2 py-1"
              >
                {QC_OPTIONS.map((o) => (
                  <option key={o} value={o}>
                    {o || 'All QC Statuses'}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="font-semibold text-ink-muted">Production / Stock Status</span>
              <select
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setPage(1);
                }}
                className="w-full rounded border border-steel-strong bg-white px-2 py-1"
              >
                {STATUS_OPTIONS.map((o) => (
                  <option key={o} value={o}>
                    {o || 'All Statuses'}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="font-semibold text-ink-muted">Date From</span>
              <input
                type="date"
                value={dateFrom}
                onChange={(e) => {
                  setDateFrom(e.target.value);
                  setPage(1);
                }}
                className="w-full rounded border border-steel-strong px-2 py-1"
              />
            </label>
            <label className="space-y-1">
              <span className="font-semibold text-ink-muted">Date To</span>
              <input
                type="date"
                value={dateTo}
                onChange={(e) => {
                  setDateTo(e.target.value);
                  setPage(1);
                }}
                className="w-full rounded border border-steel-strong px-2 py-1"
              />
            </label>
          </div>
        )}
      </section>

      {/* Interactive Table */}
      <section className="overflow-hidden rounded-md border border-steel-line bg-white">
        {explorerQ.isError && (
          <div role="alert" className="m-3 rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-xs text-[#8f1d1d]">
            Unable to load traceable records.
          </div>
        )}
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-steel-line bg-steel/40 text-[10px] font-bold uppercase tracking-wider text-ink-muted">
              <tr>
                <th className="px-2 py-2.5">Shape</th>
                <th className="px-2 py-2.5">Material ID</th>
                <th className="px-2 py-2.5">Description</th>
                <th className="px-2 py-2.5">Type</th>
                <th className="px-2 py-2.5">Grade</th>
                <th className="px-2 py-2.5">Dimensions</th>
                <th className="px-2 py-2.5">Batch / Heat</th>
                <th className="px-2 py-2.5">Status</th>
                <th className="px-2 py-2.5">QC</th>
                <th className="px-2 py-2.5">Location</th>
                <th className="px-2 py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-steel-bg">
              {explorerQ.isLoading ? (
                <tr>
                  <td colSpan={11} className="px-4 py-8 text-center text-ink-muted">
                    Loading authorized material records…
                  </td>
                </tr>
              ) : rows.length === 0 ? (
                <tr>
                  <td colSpan={11} className="px-4 py-8 text-center text-ink-muted">
                    No traceable records match the active filters.
                  </td>
                </tr>
              ) : (
                rows.map((row) => {
                  const isSelected = !showNetwork && rootId === row.entity_id;
                  return (
                    <tr
                      key={`${row.entity_type}:${row.entity_id}`}
                      className={`hover:bg-steel/25 ${isSelected ? 'bg-[#eff6ff]' : ''}`}
                    >
                      <td className="px-2 py-2">
                        <div className="h-9 w-12 overflow-hidden">
                          {row.shape_type ? (
                            <ShapePreview
                              shapeType={row.shape_type}
                              geometryJson={row.geometry_json as GeoJsonShape | null}
                              lengthMm={row.length_mm}
                              widthMm={row.width_mm}
                              diameterMm={row.diameter_mm}
                              innerDiameterMm={row.inner_diameter_mm}
                              thicknessMm={row.thickness_mm}
                              compact
                            />
                          ) : (
                            <div className="flex h-full items-center justify-center rounded border border-steel-bg bg-steel/20 text-[9px] font-bold text-ink-muted">
                              {row.entity_type === 'MATERIAL_BATCH' ? 'BATCH' : 'PRD'}
                            </div>
                          )}
                        </div>
                      </td>
                      <td className="px-3 py-2">
                        <button
                          type="button"
                          onClick={() => openItemAction(row, { dir: 'both', mode: 'graph' })}
                          className="font-mono font-bold text-navy hover:text-accent hover:underline"
                        >
                          {row.code}
                        </button>
                        <div className="mt-0.5 flex flex-wrap gap-1">
                          {row.is_demo && (
                            <span className="rounded bg-amber-100 px-1 py-0.5 text-[9px] font-semibold text-amber-900">
                              Sample
                            </span>
                          )}
                          <span
                            className={`rounded px-1 py-0.5 text-[9px] font-semibold ${
                              row.has_lineage
                                ? 'bg-emerald-100 text-emerald-900'
                                : 'bg-steel text-ink-muted'
                            }`}
                          >
                            {row.has_lineage ? 'Connected' : 'Standalone'}
                          </span>
                        </div>
                      </td>
                      <td className="max-w-[140px] truncate px-2 py-2 text-ink" title={row.description}>
                        {row.description}
                      </td>
                      <td className="px-2 py-2 whitespace-nowrap text-ink-muted">{row.material_type}</td>
                      <td className="px-2 py-2 whitespace-nowrap">{row.grade_name ?? '—'}</td>
                      <td className="px-2 py-2 font-mono whitespace-nowrap">{row.dimensions ?? '—'}</td>
                      <td className="px-2 py-2 font-mono">
                        <div>{row.batch_code ?? '—'}</div>
                        <div className="text-[10px] text-ink-muted">{row.heat_number ?? ''}</div>
                      </td>
                      <td className="px-2 py-2">
                        <StatusBadge tone="neutral">{row.status}</StatusBadge>
                      </td>
                      <td className="px-2 py-2">
                        <StatusBadge tone={qcTone(row.quality_status)}>{row.quality_status}</StatusBadge>
                      </td>
                      <td className="px-2 py-2 font-mono text-[11px] text-ink-muted">
                        {row.storage_location ?? '—'}
                      </td>
                      <td className="px-2 py-2">
                        <div className="flex flex-wrap justify-end gap-1">
                          <button
                            type="button"
                            title="View Graph"
                            onClick={() => openItemAction(row, { dir: 'both', mode: 'graph' })}
                            className="inline-flex items-center gap-0.5 rounded border border-steel-strong px-1.5 py-1 text-[10px] font-semibold text-navy hover:bg-steel"
                          >
                            <GitBranch className="h-3 w-3" /> Graph
                          </button>
                          {canReverse && (
                            <button
                              type="button"
                              title="Trace Origin"
                              onClick={() => openItemAction(row, { dir: 'reverse', mode: 'graph' })}
                              className="inline-flex items-center gap-0.5 rounded border border-steel-strong px-1.5 py-1 text-[10px] hover:bg-steel"
                            >
                              <ArrowUpLeft className="h-3 w-3" /> Origin
                            </button>
                          )}
                          {canForward && (
                            <button
                              type="button"
                              title="Trace Downstream"
                              onClick={() => openItemAction(row, { dir: 'forward', mode: 'graph' })}
                              className="inline-flex items-center gap-0.5 rounded border border-steel-strong px-1.5 py-1 text-[10px] hover:bg-steel"
                            >
                              <ArrowDownRight className="h-3 w-3" /> Down
                            </button>
                          )}
                          {row.entity_type === 'MATERIAL_ITEM' && (
                            <button
                              type="button"
                              title="View Timeline"
                              onClick={() => openItemAction(row, { mode: 'timeline' })}
                              className="inline-flex items-center gap-0.5 rounded border border-steel-strong px-1.5 py-1 text-[10px] hover:bg-steel"
                            >
                              <Clock className="h-3 w-3" /> Timeline
                            </button>
                          )}
                          {canRecall && row.recall_href && (
                            <Link
                              to={row.recall_href}
                              title="Recall Impact"
                              className="inline-flex items-center gap-0.5 rounded border border-amber-400 bg-amber-50 px-1.5 py-1 text-[10px] font-semibold text-amber-900 hover:bg-amber-100"
                            >
                              <AlertTriangle className="h-3 w-3" /> Recall
                            </Link>
                          )}
                          <Link
                            to={row.detail_href}
                            title="View Details"
                            className="inline-flex items-center gap-0.5 rounded border border-steel-strong px-1.5 py-1 text-[10px] text-accent hover:bg-steel"
                          >
                            <ExternalLink className="h-3 w-3" /> Details
                          </Link>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Server-side pagination + page size selector */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-steel-line px-3 py-2 text-xs">
          <div className="flex items-center gap-2">
            <span className="text-ink-muted">Rows per page:</span>
            <select
              aria-label="Rows per page"
              value={pageSize}
              onChange={(e) => {
                setPageSize(Number(e.target.value));
                setPage(1);
              }}
              className="rounded border border-steel-strong bg-white px-2 py-1"
            >
              {[10, 25, 50, 100].map((sz) => (
                <option key={sz} value={sz}>
                  {sz}
                </option>
              ))}
            </select>
          </div>
          <PaginationBar
            page={page}
            pageSize={pageSize}
            total={total}
            onPageChange={setPage}
          />
        </div>
      </section>

      {/* Graph / Network / Tree / Timeline Panel */}
      <div ref={graphPanelRef} className="space-y-3">
        {showNetwork && (
          <section className="space-y-3 rounded-md border border-steel-line bg-white p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-bold text-navy">Factory Network View</h2>
                <p className="text-[11px] text-ink-muted">
                  Connected factory-wide material lineage derived from recorded cutting, batch,
                  supplier, and assembly edges.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <label className="inline-flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={networkConnectedOnly}
                    onChange={(e) => setNetworkConnectedOnly(e.target.checked)}
                  />
                  <span>Connected only</span>
                </label>
                <select
                  aria-label="Factory network node limit"
                  value={networkMaxNodes}
                  onChange={(e) => setNetworkMaxNodes(Number(e.target.value))}
                  className="rounded border border-steel-strong bg-white px-2 py-1"
                >
                  {[50, 100, 150, 200].map((n) => (
                    <option key={n} value={n}>
                      Limit {n} nodes
                    </option>
                  ))}
                </select>
              </div>
            </div>
            {networkQ.data?.warnings.map((w, i) => (
              <div key={i} className="rounded border border-[#f59e0b]/40 bg-[#fffbeb] px-3 py-2 text-xs text-[#92400e]">
                {w}
              </div>
            ))}
            {networkQ.isLoading ? (
              <p className="text-xs text-ink-muted">Loading factory network graph…</p>
            ) : networkQ.isError ? (
              <p role="alert" className="text-xs text-status-err">Unable to load factory network graph.</p>
            ) : networkQ.data ? (
              <GenealogyGraph graph={networkQ.data} />
            ) : null}
          </section>
        )}

        {!showNetwork && rootId && (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-steel-line bg-white px-4 py-2.5 text-xs">
              <div className="flex flex-wrap items-center gap-1">
                {(['graph', 'tree', 'timeline'] as ViewMode[]).map((mode) => (
                  <button
                    key={mode}
                    type="button"
                    onClick={() => setViewMode(mode)}
                    className={`rounded px-3 py-1.5 font-semibold capitalize ${
                      viewMode === mode ? 'bg-navy text-white' : 'text-ink-muted hover:bg-steel'
                    }`}
                  >
                    {mode} View
                  </button>
                ))}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {viewMode !== 'timeline' && (
                  <>
                    <select
                      aria-label="Trace direction"
                      value={direction}
                      onChange={(e) =>
                        setDirection(e.target.value as 'both' | 'forward' | 'reverse')
                      }
                      className="rounded border border-steel-strong bg-white px-2 py-1"
                    >
                      {canForward && canReverse && <option value="both">Both Directions</option>}
                      {canForward && <option value="forward">Forward (Descendants)</option>}
                      {canReverse && <option value="reverse">Reverse (Origins)</option>}
                    </select>
                    <select
                      aria-label="Max traversal depth"
                      value={maxDepth}
                      onChange={(e) => setMaxDepth(Number(e.target.value))}
                      className="rounded border border-steel-strong bg-white px-2 py-1"
                    >
                      <option value={4}>Depth 4</option>
                      <option value={8}>Depth 8</option>
                      <option value={16}>Depth 16</option>
                    </select>
                  </>
                )}

                {canExport && (
                  <div className="flex items-center gap-1.5 border-l border-steel-line pl-2">
                    {(['csv', 'xlsx', 'pdf', 'svg', 'png'] as const).map((fmt) => (
                      <a
                        key={fmt}
                        href={traceabilityExportUrl(
                          viewMode === 'timeline'
                            ? 'timeline'
                            : direction === 'both'
                              ? 'provenance'
                              : direction,
                          rootType,
                          rootId,
                          fmt,
                        )}
                        className="rounded border border-steel-strong px-2 py-1 font-semibold uppercase text-navy hover:bg-steel"
                      >
                        {fmt}
                      </a>
                    ))}
                  </div>
                )}
              </div>
            </div>

            {graphQ.data?.warnings.map((w, i) => (
              <div key={i} className="rounded border border-[#f59e0b]/40 bg-[#fffbeb] px-4 py-2 text-xs text-[#92400e]">
                {w}
              </div>
            ))}

            {viewMode === 'graph' &&
              (graphQ.isLoading ? (
                <p className="text-sm text-ink-muted">Loading genealogy graph…</p>
              ) : graphQ.isError ? (
                <p role="alert" className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-sm text-[#8f1d1d]">
                  Unable to load genealogy graph.
                </p>
              ) : graphQ.data ? (
                <GenealogyGraph graph={graphQ.data} />
              ) : null)}

            {viewMode === 'tree' && (
              <section className="rounded-md border border-steel-line bg-white p-4">
                <h2 className="mb-3 text-sm font-bold text-navy">Hierarchical Tree View</h2>
                {graphQ.data ? (
                  <TreeBranch
                    node={{
                      id: `${rootType}:${rootId}`,
                      entity_type: rootType,
                      entity_id: rootId,
                      code: graphQ.data.root_code,
                      label: rootType.replace('_', ' '),
                      relationship_label: 'ROOT',
                      quality_status: null,
                      stock_status: null,
                      quantity: null,
                      unit: null,
                      has_children: true,
                      route_href:
                        rootType === 'MATERIAL_ITEM'
                          ? `/inventory/items/${rootId}`
                          : rootType === 'MATERIAL_BATCH'
                            ? `/inventory/batches/${rootId}`
                            : rootType === 'PRODUCT_INSTANCE'
                              ? `/manufacturing/assembly/${rootId}`
                              : null,
                    }}
                  />
                ) : (
                  <p className="text-xs text-ink-muted">Loading tree root…</p>
                )}
              </section>
            )}

            {viewMode === 'timeline' && (
              <section className="space-y-3 rounded-md border border-steel-line bg-white p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-sm font-bold text-navy">
                    Manufacturing Timeline (Factory Time)
                  </h2>
                  <input
                    placeholder="Filter event type (e.g. INSPECTION, STOCK)…"
                    value={eventFilter}
                    onChange={(e) => setEventFilter(e.target.value)}
                    className="rounded border border-steel-strong px-2.5 py-1 text-xs"
                  />
                </div>
                {rootType !== 'MATERIAL_ITEM' ? (
                  <p className="text-xs text-ink-muted">
                    Select a material item to inspect its chronological event timeline.
                  </p>
                ) : timelineQ.isLoading ? (
                  <p className="text-xs text-ink-muted">Loading timeline…</p>
                ) : timelineQ.isError ? (
                  <p role="alert" className="text-xs text-status-err">
                    Unable to load material timeline.
                  </p>
                ) : (timelineQ.data ?? []).length === 0 ? (
                  <p className="text-xs text-ink-muted">
                    No chronological events recorded for this material.
                  </p>
                ) : (
                  <ol className="divide-y divide-steel-bg text-xs">
                    {(timelineQ.data ?? []).map((ev) => (
                      <li
                        key={ev.event_id}
                        className="flex flex-wrap items-start justify-between gap-2 py-2.5"
                      >
                        <div>
                          <span className="rounded bg-steel px-1.5 py-0.5 font-mono text-[10px] font-semibold text-navy">
                            {ev.event_type}
                          </span>
                          {ev.reference_code && (
                            <span className="ml-2 font-mono font-semibold text-ink">
                              {ev.reference_code}
                            </span>
                          )}
                          <div className="mt-1 text-ink">{ev.summary}</div>
                          <div className="text-[11px] text-ink-muted">
                            Actor: {ev.actor_name ?? 'System'}
                            {ev.quantity && ev.unit ? ` · Qty: ${ev.quantity} ${ev.unit}` : ''}
                          </div>
                        </div>
                        <div className="font-mono text-[11px] text-ink-muted">
                          {ev.timestamp_local}
                        </div>
                      </li>
                    ))}
                  </ol>
                )}
              </section>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
