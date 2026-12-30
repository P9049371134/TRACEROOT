import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Copy,
  Maximize2,
  Minimize2,
  Plus,
  Redo2,
  Search,
  Trash2,
  Undo2,
} from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import {
  createCuttingOperation,
  fetchEligibleMaterial,
  fetchEligibleMaterials,
  getCuttingOperation,
  updateCuttingPlan,
  validateCuttingLayout,
} from '../api/cutting';
import { PlanExports } from '../components/PlanExports';
import { ManualCuttingCanvas } from '../components/ManualCuttingCanvas';
import { useAuth } from '../context/AuthContext';
import type {
  CuttingMethod,
  LayoutValidationDTO,
  PartShape,
  PlannedPart,
} from '../types/cutting';
import { normalizeRotationDeg, buildPartPreviewPolygon, extractGeoJsonPolygons } from '../utils/cuttingGeometry';

const WORKFLOW_STEPS = [
  'Select Material',
  'Add Components',
  'Arrange Layout',
  'Validate Layout',
  'Save Plan',
  'Approve Plan',
  'Complete Cutting',
  'View Generated Outputs',
] as const;

const SHAPE_LABELS: Record<string, string> = {
  '': 'All Eligible Shapes',
  RECTANGULAR_SHEET: 'Rectangular Sheet',
  CIRCULAR_SHEET: 'Circular Sheet',
  PLATE: 'Plate',
  REUSABLE_REMNANT: 'Reusable Remnant',
};

function formatMaterialDims(it: {
  shape_type: string;
  length_mm: string | null;
  width_mm: string | null;
  diameter_mm: string | null;
  thickness_mm: string | null;
}): string {
  const t = it.thickness_mm ? ` × ${Number(it.thickness_mm)} mm` : '';
  if (it.shape_type === 'CIRCULAR_SHEET' && it.diameter_mm) {
    return `Ø${Number(it.diameter_mm)}${t}`;
  }
  if (it.length_mm && it.width_mm) {
    return `${Number(it.length_mm)} × ${Number(it.width_mm)}${t}`;
  }
  if (it.diameter_mm) return `Ø${Number(it.diameter_mm)}${t}`;
  return it.shape_type.replace(/_/g, ' ');
}

function hydratePlacements(raw: Array<Record<string, unknown>> | undefined): PlannedPart[] {
  if (!Array.isArray(raw)) return [];
  return raw.map((p, i) => ({
    id: `saved-${i}-${String(p.name ?? i)}`,
    name: String(p.name ?? `Part #${i + 1}`),
    reference: p.reference ? String(p.reference) : undefined,
    shape_type: String(p.shape_type ?? 'RECTANGLE').toUpperCase() as PartShape,
    x_mm: Number(p.x_mm ?? 0),
    y_mm: Number(p.y_mm ?? 0),
    rotation_deg: normalizeRotationDeg(Number(p.rotation_deg ?? 0)),
    length_mm: p.length_mm !== undefined && p.length_mm !== null ? Number(p.length_mm) : undefined,
    width_mm: p.width_mm !== undefined && p.width_mm !== null ? Number(p.width_mm) : undefined,
    diameter_mm:
      p.diameter_mm !== undefined && p.diameter_mm !== null ? Number(p.diameter_mm) : undefined,
    inner_diameter_mm:
      p.inner_diameter_mm !== undefined && p.inner_diameter_mm !== null
        ? Number(p.inner_diameter_mm)
        : undefined,
    base_mm: p.base_mm !== undefined && p.base_mm !== null ? Number(p.base_mm) : undefined,
    height_mm: p.height_mm !== undefined && p.height_mm !== null ? Number(p.height_mm) : undefined,
    notes: p.notes ? String(p.notes) : undefined,
  }));
}

export function NewCuttingPlannerPage() {
  const [sp] = useSearchParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';

  const editOpId = sp.get('opId') ?? '';
  const queryItemId = sp.get('itemId') ?? '';
  const isEditMode = Boolean(editOpId);

  const [itemId, setItemId] = useState(queryItemId);
  const [title, setTitle] = useState('Manual Sheet Cutting Plan');
  const [method, setMethod] = useState<CuttingMethod>('LASER');
  const [kerfMm, setKerfMm] = useState('1.5');
  const [marginMm, setMarginMm] = useState('10');
  const [spacingMm, setSpacingMm] = useState('5');
  const [productionRef, setProductionRef] = useState('');
  const [remarks, setRemarks] = useState('');
  const [editVersion, setEditVersion] = useState<number | null>(null);
  const [editStatus, setEditStatus] = useState<string | null>(null);
  const hydratedOpIdRef = useRef<string | null>(null);

  // Server-side searchable & paginated material picker
  const [matSearch, setMatSearch] = useState('');
  const [shapeFilter, setShapeFilter] = useState('');
  const [matPage, setMatPage] = useState(1);
  const pageSize = 20;

  // New part form
  const [pName, setPName] = useState('Component A');
  const [pShape, setPShape] = useState<PartShape>('RECTANGLE');
  const [pQty, setPQty] = useState(1);
  const [pLen, setPLen] = useState('400');
  const [pWid, setPWid] = useState('300');
  const [pDia, setPDia] = useState('300');
  const [pIdia, setPIdia] = useState('150');
  const [pBase, setPBase] = useState('300');
  const [pHt, setPHt] = useState('250');

  const [parts, setParts] = useState<PlannedPart[]>([]);
  const [past, setPast] = useState<PlannedPart[][]>([]);
  const [future, setFuture] = useState<PlannedPart[][]>([]);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [validation, setValidation] = useState<LayoutValidationDTO | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [valNotice, setValNotice] = useState<string | null>(null);

  // Monotonic token discards stale async validation responses
  const valSeqRef = useRef(0);
  const invalidateValidation = (reason?: string) => {
    valSeqRef.current += 1;
    setValidation(null);
    if (reason) setValNotice(reason);
  };

  // Load existing operation when editing (?opId=...)
  const editOpQ = useQuery({
    queryKey: ['cutting-op-edit', orgId, editOpId],
    queryFn: () => getCuttingOperation(editOpId),
    enabled: isEditMode,
  });

  useEffect(() => {
    if (!isEditMode) {
      if (hydratedOpIdRef.current !== null) {
        hydratedOpIdRef.current = null;
        setItemId(queryItemId);
        setTitle('Manual Sheet Cutting Plan');
        setMethod('LASER');
        setKerfMm('1.5');
        setMarginMm('10');
        setSpacingMm('5');
        setProductionRef('');
        setRemarks('');
        setEditVersion(null);
        setEditStatus(null);
        setParts([]);
        setPast([]);
        setFuture([]);
        setSelectedId(null);
        invalidateValidation();
      }
      return;
    }
    const op = editOpQ.data;
    if (!op || hydratedOpIdRef.current === op.id) return;
    hydratedOpIdRef.current = op.id;
    setItemId(op.input_material_item_id ?? '');
    setTitle(op.title ?? op.code);
    setMethod(op.cutting_method);
    setKerfMm(op.kerf_width_mm ?? '0');
    setMarginMm(op.edge_margin_mm ?? '0');
    setSpacingMm(op.part_spacing_mm ?? '0');
    setProductionRef(op.production_ref ?? '');
    setRemarks(op.remarks ?? '');
    setEditVersion(op.version);
    setEditStatus(op.status);
    setParts(hydratePlacements(op.layout_json?.placements));
    setPast([]);
    setFuture([]);
    setValidation(op.planned_preview ?? null);
    setValNotice(null);
  }, [isEditMode, queryItemId, editOpQ.data]);

  // Paginated server-side picker
  const pickerQ = useQuery({
    queryKey: ['eligible-cut-items', orgId, matSearch, shapeFilter, matPage],
    queryFn: () =>
      fetchEligibleMaterials({
        search: matSearch,
        shapeType: shapeFilter,
        eligibleOnly: true,
        page: matPage,
        pageSize,
      }),
    enabled: !isEditMode,
  });

  // Direct lookup by ?itemId= (or selected item) so items past page 1 ALWAYS load
  const directItemQ = useQuery({
    queryKey: ['eligible-cut-item-direct', orgId, itemId],
    queryFn: () => fetchEligibleMaterial(itemId),
    enabled: Boolean(itemId),
  });

  const activeItem = directItemQ.data ?? pickerQ.data?.items.find((i) => i.id === itemId) ?? null;
  const totalPages = Math.max(1, Math.ceil((pickerQ.data?.total ?? 0) / pageSize));

  const sheetW = activeItem ? Number(activeItem.length_mm ?? activeItem.diameter_mm ?? 0) : 0;
  const sheetH = activeItem ? Number(activeItem.width_mm ?? activeItem.diameter_mm ?? 0) : 0;
  const sheetDia = activeItem?.diameter_mm ? Number(activeItem.diameter_mm) : null;
  const isRemnantMissingGeom =
    activeItem?.shape_type === 'REUSABLE_REMNANT' && !activeItem.geometry_json;
  const hasRealSheet = Boolean(
    activeItem &&
      !isRemnantMissingGeom &&
      (activeItem.geometry_json ||
        (activeItem.shape_type === 'CIRCULAR_SHEET' && sheetDia && sheetDia > 0) ||
        (sheetW > 0 && sheetH > 0)),
  );
  const canEditLayout = isEditMode
    ? (editStatus === 'DRAFT' || editStatus === 'PLANNED') && hasPermission('cutting.plan')
    : hasPermission('cutting.create');
  const inputIsEligible = !!activeItem?.eligible;

  const commitParts = (updater: (prev: PlannedPart[]) => PlannedPart[]) => {
    setPast(p => [...p.slice(-24), parts]);
    setFuture([]);
    setParts(updater);
    invalidateValidation('Layout modified — re-run validation before approval.');
  };

  const pushUndoSnapshot = () => {
    setPast((p) => [...p.slice(-24), parts]);
    setFuture([]);
  };

  const undo = () => {
    const prevState = past[past.length - 1];
    if (!prevState) return;
    setPast((p) => p.slice(0, -1));
    setFuture((f) => [parts, ...f.slice(0, 24)]);
    setParts(prevState);
    invalidateValidation('Undid last change — re-run validation.');
  };

  const redo = () => {
    const nextState = future[0];
    if (!nextState) return;
    setFuture((f) => f.slice(1));
    setPast((p) => [...p.slice(-24), parts]);
    setParts(nextState);
    invalidateValidation('Redid change — re-run validation.');
  };

  const makeUniqueName = (base: string, existing: PlannedPart[]): string => {
    const clean = base.trim() || 'Component';
    const names = new Set(existing.map((x) => x.name.trim().toLowerCase()));
    if (!names.has(clean.toLowerCase())) return clean;
    let idx = 2;
    while (names.has(`${clean} #${idx}`.toLowerCase())) idx++;
    return `${clean} #${idx}`;
  };

  const otherPlans = activeItem?.open_plans?.filter(plan => plan.id !== editOpId) ?? [];
  const roundStock = activeItem?.shape_type === 'CIRCULAR_SHEET' && !!sheetDia;
  const roundPart = pShape === 'RING' || pShape === 'CIRCLE';
  const partWidth = Number(roundPart ? pDia : pShape === 'TRIANGLE' ? pBase : pLen);
  const partHeight = Number(roundPart ? pDia : pShape === 'TRIANGLE' ? pHt : pShape === 'SQUARE' ? pLen : pWid);
  const inset = Number(marginMm) + Number(kerfMm) / 2;
  const gap = Number(spacingMm) + Number(kerfMm);
  const bounds = extractGeoJsonPolygons(activeItem?.geometry_json);
  const stockW = bounds ? bounds.maxX - bounds.minX : roundStock ? Number(sheetDia) : sheetW;
  const stockH = bounds ? bounds.maxY - bounds.minY : roundStock ? Number(sheetDia) : sheetH;
  const settingsInvalid = [marginMm, kerfMm, spacingMm].some(v => !v.trim() || !Number.isFinite(Number(v)) || Number(v) < 0);
  const issue = !hasRealSheet ? '' :
    settingsInvalid ? 'Enter a non-negative margin, spacing and kerf.' :
    !Number.isInteger(pQty) || pQty < 1 || pQty > 30 ? 'Enter a quantity from 1 to 30.' :
    !pName.trim() ? 'Enter a part name.' :
    ![partWidth, partHeight].every(n => Number.isFinite(n) && n > 0) ? 'Enter positive part dimensions in mm.' :
    pShape === 'RING' && !(Number(pIdia) > 0 && Number(pIdia) < partWidth) ? 'Inside diameter must be positive and smaller than outside diameter.' :
    roundStock && (roundPart ? partWidth : Math.hypot(partWidth, partHeight)) > stockW - 2 * inset ?
      'This part cannot fit inside the circular stock. Reduce its size or choose a larger sheet.' :
    Math.max(partWidth,partHeight) > Math.hypot(stockW,stockH) ? 'Part is larger than the stock. Check dimensions.' : '';

  const addParts = () => {
    if (!hasRealSheet || !inputIsEligible || issue) return;
    const newItems: PlannedPart[] = [];
    const running = [...parts];
    const occupied = parts.map(p => buildPartPreviewPolygon(p));
    setErrMsg(null);
    for (let i = 0; i < Math.max(1, pQty); i++) {

      const candidateName = pQty > 1 ? `${pName} #${i + 1}` : pName;
      const uniqueName = makeUniqueName(candidateName, running);
      // Try the centre of round stock, then open positions beside existing parts.
      // This is initial placement only. Server validation checks holes and exact contours.
      const left = inset + 0.01;
      const xs = [...new Set([left, ...occupied.map(b => b.maxX + gap + 0.01)])];
      const ys = [...new Set([left, ...occupied.map(b => b.maxY + gap + 0.01)])];
      const d = stockW / 2;
      if (roundStock) {
        xs.unshift(d - partWidth / 2);
        ys.unshift(d - partHeight / 2);
      }
      let position: [number, number] | undefined;
      for (const y of ys) {
        for (const x of xs) {
          const right = x + partWidth, bottom = y + partHeight;
          if (x < inset || y < inset || right > stockW - inset || bottom > stockH - inset) continue;
          if (roundStock) {
            const radius = roundPart ? Math.hypot(x + partWidth/2 - d, y + partHeight/2 - d) + partWidth/2 :
              Math.hypot(Math.max(Math.abs(x-d),Math.abs(right-d)), Math.max(Math.abs(y-d),Math.abs(bottom-d)));
            if (radius > d - inset) continue;
          }
          if (occupied.some(b => x < b.maxX + gap && right + gap > b.minX &&
              y < b.maxY + gap && bottom + gap > b.minY)) continue;
          position = [x, y];
          break;
        }
        if (position) break;
      }
      if (!position) {
        setErrMsg('No clear starting position found. Move existing parts, reduce quantity or select another sheet. No parts were added.');
        return;
      }
      const [baseX, baseY] = position;
      const added: PlannedPart = {
        id: `p-${Date.now()}-${i}-${Math.random().toString(36).slice(2, 6)}`,
        name: uniqueName,
        shape_type: pShape,
        x_mm: baseX,
        y_mm: baseY,
        rotation_deg: 0,
        length_mm: pShape === 'RECTANGLE' || pShape === 'SQUARE' ? Number(pLen) : undefined,
        width_mm: pShape === 'RECTANGLE' ? Number(pWid) : undefined,
        diameter_mm: pShape === 'CIRCLE' || pShape === 'RING' ? Number(pDia) : undefined,
        inner_diameter_mm: pShape === 'RING' ? Number(pIdia) : undefined,
        base_mm: pShape === 'TRIANGLE' ? Number(pBase) : undefined,
        height_mm: pShape === 'TRIANGLE' ? Number(pHt) : undefined,
      };
      newItems.push(added);
      running.push(added);
      occupied.push(buildPartPreviewPolygon(added));
    }
    commitParts((prev) => [...prev, ...newItems]);
    const first = newItems[0];
    if (first) setSelectedId(first.id);
  };

  const updatePartField = (id: string, patch: Partial<PlannedPart>) => {
    setParts((prev) => prev.map((p) => (p.id === id ? { ...p, ...patch } : p)));
    invalidateValidation('Component updated — re-run validation.');
  };

  const validateMut = useMutation({
    mutationFn: async (arrange: boolean) => {
      const seq = ++valSeqRef.current;
      try {
        const res = await validateCuttingLayout({
          auto_arrange: arrange,
          input_material_item_id: itemId,
          kerf_width_mm: Number(kerfMm || 0),
          edge_margin_mm: Number(marginMm || 0),
          part_spacing_mm: Number(spacingMm || 0),
          placements: parts,
        });
        return { seq, res, arrange, err: null as string | null };
      } catch (e) {
        return {
          seq,
          res: null as LayoutValidationDTO | null,
          arrange,
          err: e instanceof Error ? e.message : 'Validation failed.',
        };
      }
    },
    onSuccess: ({ seq, res, arrange, err }) => {
      // Discard stale out-of-order responses and errors
      if (seq !== valSeqRef.current) return;
      if (err || !res) {
        setErrMsg(err ?? 'Validation failed.');
        return;
      }
      if (arrange) {
        if (!res.valid || res.placed_summary.length !== parts.length) {
          setErrMsg(res.errors.join(' ') || 'Could not arrange all parts. Layout unchanged.');
          return;
        }
        commitParts((prev) =>
          prev.map((part, i) => {
            const placed = res.placed_summary[i];
            if (!placed) return part;
            return { ...part, x_mm: placed.x_mm, y_mm: placed.y_mm };
          }),
        );
      }
      setErrMsg(null);
      setValNotice(null);
      setValidation(res);
    },
  });

  const saveMut = useMutation({
    mutationFn: async () => {
      if (isEditMode && editVersion !== null) {
        return updateCuttingPlan(editOpId, {
          expected_version: editVersion,
          title: title.trim() || undefined,
          cutting_method: method,
          kerf_width_mm: kerfMm || '0',
          edge_margin_mm: marginMm || '0',
          part_spacing_mm: spacingMm || '0',
          remarks: remarks.trim() || undefined,
          placements: parts,
        });
      }
      return createCuttingOperation({
        title: title.trim(),
        input_material_item_id: itemId,
        cutting_method: method,
        kerf_width_mm: kerfMm || '0',
        edge_margin_mm: marginMm || '0',
        part_spacing_mm: spacingMm || '0',
        production_ref: productionRef.trim() || undefined,
        remarks: remarks.trim() || undefined,
        placements: parts,
      });
    },
    onSuccess: (op) => {
      qc.setQueryData(['cutting-op', orgId, op.id], op);
      qc.setQueryData(['cutting-op-edit', orgId, op.id], op);
      void qc.invalidateQueries({ queryKey: ['eligible-cut-item-direct', orgId, itemId] });
      void qc.invalidateQueries({ queryKey: ['eligible-cut-items', orgId] });
      void qc.invalidateQueries({ queryKey: ['remnants', orgId] });
      void qc.invalidateQueries({ queryKey: ['cutting-ops', orgId] });
      void qc.invalidateQueries({ queryKey: ['production-flow', orgId] });
      navigate(`/manufacturing/cutting/${op.id}`);
    },
    onError: (e) =>
      setErrMsg(e instanceof Error ? e.message : 'Failed to save cutting operation.'),
  });

  const selected = parts.find((p) => p.id === selectedId) ?? null;

  // Determine current workflow step index (0..7)
  const currentStep = !hasRealSheet
    ? 0
    : parts.length === 0
      ? 1
      : !validation
        ? 2
        : !validation.valid
          ? 3
          : 4;

  const isInvalidOrUnvalidated = parts.length > 0 && (!validation || !validation.valid);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold text-navy">
            {isEditMode
              ? `Edit Cutting Plan${editOpQ.data ? ` — ${editOpQ.data.code}` : ''}`
              : 'Manual 2D Cutting Planner'}
          </h1>
          <p className="mt-0.5 text-xs text-ink-muted">
            Interactive manual placement workspace in millimetres. Supports rectangular sheets,
            circular sheets, and verified irregular remnants with previous cutouts.
          </p>
        </div>
        {isEditMode && (
          <Link
            to={`/manufacturing/cutting/${editOpId}`}
            className="rounded border border-steel-strong bg-white px-3 py-1.5 text-xs font-semibold text-navy hover:bg-steel"
          >
            Back to Operation
          </Link>
        )}
      </div>

      {/* 8-Step Operator Workflow Stepper */}
      <nav aria-label="Cutting workflow steps" className="overflow-x-auto rounded border border-steel-line bg-white p-2">
        <ol className="flex min-w-max items-center gap-1.5 text-[11px]">
          {WORKFLOW_STEPS.map((label, idx) => {
            const done = idx < currentStep;
            const active = idx === currentStep;
            return (
              <li key={label} className="flex items-center gap-1.5">
                <span
                  className={`inline-flex items-center gap-1 rounded px-2 py-1 font-semibold ${
                    done
                      ? 'bg-emerald-50 text-emerald-900'
                      : active
                        ? 'bg-navy text-white'
                        : 'bg-steel/40 text-ink-muted'
                  }`}
                >
                  <span className="font-mono text-[10px]">{idx + 1}.</span>
                  {label}
                </span>
                {idx < WORKFLOW_STEPS.length - 1 && (
                  <ChevronRight className="h-3 w-3 text-ink-muted" />
                )}
              </li>
            );
          })}
        </ol>
      </nav>

      {isEditMode && editOpQ.isError && (
        <div className="rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900" role="alert">
          Could not load cutting operation for editing. Confirm it exists in your active factory.
        </div>
      )}

      {isEditMode && !editOpQ.isLoading && !canEditLayout && (
        <div className="rounded border border-amber-300 bg-amber-50 p-2.5 text-xs text-amber-950">
          This operation is in status <strong>{editStatus}</strong> and can no longer be edited.
        </div>
      )}

      {errMsg && (
        <div className="rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900" role="alert">
          {errMsg}
        </div>
      )}

      {directItemQ.isError && (
        <div className="rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900" role="alert">
          Could not load the requested material item. Confirm it belongs to your active factory.
        </div>
      )}

      {activeItem && !activeItem.eligible && (
        <div className="flex items-start gap-2 rounded border border-red-300 bg-red-50 p-3 text-xs text-red-900" role="alert">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <div className="font-bold">
              {activeItem.code} is not eligible for cutting planning
            </div>
            <p className="mt-0.5">{activeItem.ineligible_reason}</p>
          </div>
        </div>
      )}

      {/* Step 1: Server-side Searchable Material Picker & Parameters */}
      <section className="space-y-3 rounded border border-steel-line bg-white p-3 text-xs">
        {!isEditMode && (
          <div className="grid gap-2 md:grid-cols-12">
            <div className="md:col-span-4">
              <label className="font-semibold text-navy">Search Eligible Material</label>
              <div className="relative mt-1">
                <Search className="pointer-events-none absolute left-2 top-2 h-3.5 w-3.5 text-ink-muted" />
                <input
                  value={matSearch}
                  onChange={(e) => {
                    setMatSearch(e.target.value);
                    setMatPage(1);
                  }}
                  placeholder="Code (MAT-/REM-), batch, heat, grade…"
                  className="w-full rounded border border-steel-strong py-1.5 pl-7 pr-2"
                />
              </div>
            </div>
            <div className="md:col-span-3">
              <label className="font-semibold text-navy">Stock shape · before cutting</label>
              <select
                aria-label="Stock shape" value={shapeFilter}
                onChange={(e) => {
                  if (activeItem && e.target.value && e.target.value !== activeItem.shape_type) {
                    setItemId('');
                    invalidateValidation('Select new stock and revalidate the existing parts.');
                  }
                  setShapeFilter(e.target.value);
                  setMatPage(1);
                }}
                className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
              >
                {Object.entries(SHAPE_LABELS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </div>
            <div className="md:col-span-5">
              <label className="font-semibold text-navy">
                1. Input Sheet / Validated Remnant * ({pickerQ.data?.total ?? 0} eligible)
              </label>
              <select
                aria-label="Input sheet or validated remnant"
                value={itemId}
                onChange={(e) => {
                  setItemId(e.target.value);
                  invalidateValidation('Input material changed — re-run validation.');
                }}
                className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
              >
                <option value="">Select eligible PASSED sheet or remnant…</option>
                {activeItem && !(pickerQ.data?.items ?? []).some((i) => i.id === activeItem.id) && (
                  <option value={activeItem.id}>
                    {activeItem.code} — {activeItem.grade_name} ({formatMaterialDims(activeItem)}) [selected]
                  </option>
                )}
                {(pickerQ.data?.items ?? []).map((it) => (
                  <option key={it.id} value={it.id}>
                    {it.code} — {it.grade_name} ({formatMaterialDims(it)}) [{it.shape_type.replace(/_/g, ' ')}]
                  </option>
                ))}
              </select>
              <div className="mt-1 flex items-center justify-between text-[10px] text-ink-muted">
                <span>
                  Page {matPage} of {totalPages}
                </span>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    disabled={matPage <= 1}
                    onClick={() => setMatPage((p) => Math.max(1, p - 1))}
                    className="inline-flex items-center rounded border border-steel-line px-1.5 py-0.5 hover:bg-steel disabled:opacity-40"
                  >
                    <ChevronLeft className="h-3 w-3" /> Prev
                  </button>
                  <button
                    type="button"
                    disabled={matPage >= totalPages}
                    onClick={() => setMatPage((p) => Math.min(totalPages, p + 1))}
                    className="inline-flex items-center rounded border border-steel-line px-1.5 py-0.5 hover:bg-steel disabled:opacity-40"
                  >
                    Next <ChevronRight className="h-3 w-3" />
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}

        {otherPlans.length > 0 && (
          <div className="rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
            <strong>Existing plans for {activeItem?.code}</strong>
            <p>Open a saved layout to continue it. A new plan starts empty and does not combine previous layouts.</p>
            <div className="mt-2 flex flex-wrap gap-3">
              {otherPlans.map(plan => <Link key={plan.id} className="font-semibold underline"
                to={'/manufacturing/cutting/' + plan.id}>{plan.code} · {plan.status}</Link>)}
            </div>
          </div>
        )}
        <div className="grid gap-3 border-t border-steel-line pt-2 md:grid-cols-6">
          <label className="md:col-span-2">
            <span className="font-semibold text-navy">Operation Title</span>
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
            />
          </label>
          <label>
            <span className="font-semibold text-navy">Method</span>
            <select
              value={method}
              onChange={(e) => setMethod(e.target.value as CuttingMethod)}
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
            >
              <option value="LASER">Laser</option>
              <option value="PLASMA">Plasma</option>
              <option value="WATER_JET">Waterjet</option>
              <option value="SHEARING">Shearing</option>
              <option value="BAND_SAW">Saw Cutting</option>
              <option value="MANUAL">Manual</option>
              <option value="OTHER">Other</option>
            </select>
          </label>
          <label>
            <span className="font-semibold text-navy">Edge Margin (mm)</span>
            <input
              value={marginMm}
              onChange={(e) => {
                setMarginMm(e.target.value);
                invalidateValidation('Edge margin changed — re-run validation.');
              }}
              aria-label="Edge margin mm"
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5 font-mono"
            />
          </label>
          <label>
            <span className="font-semibold text-navy">Part Spacing (mm)</span>
            <input
              value={spacingMm}
              onChange={(e) => {
                setSpacingMm(e.target.value);
                invalidateValidation('Part spacing changed — re-run validation.');
              }}
              aria-label="Part spacing mm"
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5 font-mono"
            />
          </label>
          <label>
            <span className="font-semibold text-navy">Kerf Width (mm)</span>
            <input
              value={kerfMm}
              onChange={(e) => {
                setKerfMm(e.target.value);
                invalidateValidation('Kerf width changed — re-run validation.');
              }}
              aria-label="Kerf width mm"
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5 font-mono"
            />
          </label>
        </div>
      </section>

      {/* Live Status Summary Strip */}
      <div className="grid gap-2 text-xs sm:grid-cols-2 lg:grid-cols-5">
        <div className="rounded border border-steel-line bg-white px-3 py-2">
          <div className="text-[10px] uppercase text-ink-muted">Input Material</div>
          <div className="font-mono font-bold text-navy">
            {activeItem ? activeItem.code : 'Not selected'}
          </div>
          <div className="text-[10px] text-ink-muted">
            {activeItem ? formatMaterialDims(activeItem) : '—'}
          </div>
        </div>
        <div className="rounded border border-steel-line bg-white px-3 py-2">
          <div className="text-[10px] uppercase text-ink-muted">Components</div>
          <div className="font-mono text-base font-bold text-navy">{parts.length}</div>
        </div>
        <div className="rounded border border-steel-line bg-white px-3 py-2">
          <div className="text-[10px] uppercase text-ink-muted">Utilization</div>
          <div className="font-mono text-base font-bold text-emerald-800">
            {validation ? `${validation.utilization_pct}%` : '—'}
          </div>
        </div>
        <div className="rounded border border-steel-line bg-white px-3 py-2">
          <div className="text-[10px] uppercase text-ink-muted">Remaining Area</div>
          <div className="font-mono font-bold text-orange-800">
            {validation ? `${validation.reusable_remnant_area_mm2} mm²` : '—'}
          </div>
        </div>
        <div className="rounded border border-steel-line bg-white px-3 py-2">
          <div className="text-[10px] uppercase text-ink-muted">Validation Status</div>
          <div
            className={`font-semibold ${
              validation?.valid
                ? 'text-emerald-800'
                : validation
                  ? 'text-red-800'
                  : 'text-amber-800'
            }`}
          >
            {validation?.valid
              ? 'VALIDATED'
              : validation
                ? 'INVALID LAYOUT'
                : parts.length > 0
                  ? 'NEEDS VALIDATION'
                  : 'Awaiting Parts'}
          </div>
        </div>
      </div>

      {/* 3-panel Engineering Workspace */}
      <div className="grid gap-4 lg:grid-cols-12">
        {/* Left panel: Add & edit components */}
        <aside className="space-y-3 rounded border border-steel-line bg-white p-3 text-xs lg:col-span-3">
          <h2 className="font-bold text-navy">2. Part to cut</h2>
          <p className="text-ink-muted">For discs from a rectangular sheet, choose rectangular stock above and Circle here.</p>
          <input
            value={pName}
            onChange={(e) => setPName(e.target.value)}
            placeholder="Part name"
            className="w-full rounded border border-steel-strong px-2 py-1.5"
          />
          <div className="flex gap-2">
            <select
              aria-label="Part shape" value={pShape}
              onChange={(e) => setPShape(e.target.value as PartShape)}
              className="flex-1 rounded border border-steel-strong px-2 py-1.5"
            >
              <option value="RECTANGLE">Rectangle</option>
              <option value="SQUARE">Square</option>
              <option value="CIRCLE">Circle</option>
              <option value="RING">Ring / Washer</option>
              <option value="TRIANGLE">Triangle</option>
            </select>
            <input
              type="number"
              min={1}
              max={30}
              value={pQty}
              onChange={(e) => setPQty(Number(e.target.value))}
              title="Quantity"
              className="w-16 rounded border border-steel-strong px-2 py-1.5"
            />
          </div>
          {(pShape === 'RECTANGLE' || pShape === 'SQUARE') && (
            <div className="flex gap-2">
              <label className="min-w-0 flex-1">{pShape === 'SQUARE' ? 'Side' : 'Length'} (mm)<input
                value={pLen}
                onChange={(e) => setPLen(e.target.value)}
                placeholder={pShape === 'SQUARE' ? 'Side mm' : 'Length mm'}
                className="w-full rounded border border-steel-strong px-2 py-1"
              /></label>
              {pShape === 'RECTANGLE' && (
                <label className="min-w-0 flex-1">Width (mm)<input
                  value={pWid}
                  onChange={(e) => setPWid(e.target.value)}
                  placeholder="Width mm"
                  className="w-full rounded border border-steel-strong px-2 py-1"
                /></label>
              )}
            </div>
          )}
          {(pShape === 'CIRCLE' || pShape === 'RING') && (
            <div className="flex gap-2">
              <label className="min-w-0 flex-1">Outer diameter (mm)<input
                value={pDia}
                onChange={(e) => setPDia(e.target.value)}
                placeholder="OD mm"
                className="w-full rounded border border-steel-strong px-2 py-1"
              /></label>
              {pShape === 'RING' && (
                <label className="min-w-0 flex-1">Inner diameter (mm)<input
                  value={pIdia}
                  onChange={(e) => setPIdia(e.target.value)}
                  placeholder="ID mm"
                  className="w-full rounded border border-steel-strong px-2 py-1"
                /></label>
              )}
            </div>
          )}
          {pShape === 'TRIANGLE' && (
            <div className="flex gap-2">
              <label className="min-w-0 flex-1">Base (mm)<input
                value={pBase}
                onChange={(e) => setPBase(e.target.value)}
                placeholder="Base mm"
                className="w-full rounded border border-steel-strong px-2 py-1"
              /></label>
              <label className="min-w-0 flex-1">Height (mm)<input
                value={pHt}
                onChange={(e) => setPHt(e.target.value)}
                placeholder="Height mm"
                className="w-full rounded border border-steel-strong px-2 py-1"
              /></label>
            </div>
          )}
          {issue && <p role="alert" className="rounded bg-amber-50 p-2 text-amber-900">{issue}</p>}
          <button
            type="button"
            disabled={!hasRealSheet || !inputIsEligible || !canEditLayout || !!issue}
            onClick={addParts}
            title={
              !hasRealSheet
                ? 'Select an eligible input sheet or remnant first'
                : 'Add part(s) to layout'
            }
            className="inline-flex w-full items-center justify-center gap-1 rounded bg-accent px-3 py-1.5 font-semibold text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
          >
            <Plus className="h-3.5 w-3.5" /> Add to Sheet
          </button>

          <div className="border-t border-steel-line pt-2">
            <h3 className="mb-1 font-semibold text-navy">Placed Parts ({parts.length})</h3>
            <div className="max-h-52 space-y-1 overflow-y-auto">
              {parts.map((pt) => (
                <div
                  key={pt.id}
                  onClick={() => setSelectedId(pt.id)}
                  className={`flex cursor-pointer items-center justify-between rounded border px-2 py-1 ${
                    pt.id === selectedId
                      ? 'border-accent bg-accent/10'
                      : 'border-steel-line hover:bg-steel/40'
                  }`}
                >
                  <div className="min-w-0">
                    <div className="truncate font-semibold">{pt.name}</div>
                    <div className="font-mono text-[10px] text-ink-muted">
                      {pt.shape_type} · ({pt.x_mm}, {pt.y_mm}) · {pt.rotation_deg}°
                    </div>
                  </div>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      title="Duplicate"
                      disabled={!canEditLayout}
                      onClick={(e) => {
                        e.stopPropagation();
                        commitParts((prev) => [
                          ...prev,
                          {
                            ...pt,
                            id: `p-${Date.now()}-${Math.random().toString(36).slice(2, 5)}`,
                            name: makeUniqueName(`${pt.name} copy`, prev),
                            x_mm: pt.x_mm + 40,
                            y_mm: pt.y_mm + 40,
                          },
                        ]);
                      }}
                    >
                      <Copy className="h-3 w-3 text-ink-muted" />
                    </button>
                    <button
                      type="button"
                      title="Delete"
                      disabled={!canEditLayout}
                      onClick={(e) => {
                        e.stopPropagation();
                        commitParts((prev) => prev.filter((x) => x.id !== pt.id));
                        if (selectedId === pt.id) setSelectedId(null);
                      }}
                    >
                      <Trash2 className="h-3 w-3 text-red-700" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {selected && (
            <div className="space-y-2 border-t border-steel-line pt-2">
              <div className="font-semibold text-navy">Edit: {selected.name}</div>
              <div className="grid grid-cols-3 gap-1.5">
                <label className="text-[10px] text-ink-muted">
                  X (mm)
                  <input
                    type="number"
                    disabled={!canEditLayout}
                    value={selected.x_mm}
                    onChange={(e) =>
                      updatePartField(selected.id, { x_mm: Math.max(0, Number(e.target.value)) })
                    }
                    className="mt-0.5 w-full rounded border border-steel-strong px-1.5 py-1 font-mono text-navy disabled:opacity-50"
                  />
                </label>
                <label className="text-[10px] text-ink-muted">
                  Y (mm)
                  <input
                    type="number"
                    disabled={!canEditLayout}
                    value={selected.y_mm}
                    onChange={(e) =>
                      updatePartField(selected.id, { y_mm: Math.max(0, Number(e.target.value)) })
                    }
                    className="mt-0.5 w-full rounded border border-steel-strong px-1.5 py-1 font-mono text-navy disabled:opacity-50"
                  />
                </label>
                <label className="text-[10px] text-ink-muted">
                  Rot (°)
                  <input
                    type="number"
                    disabled={!canEditLayout}
                    value={selected.rotation_deg}
                    onChange={(e) =>
                      updatePartField(selected.id, {
                        rotation_deg: normalizeRotationDeg(Number(e.target.value)),
                      })
                    }
                    className="mt-0.5 w-full rounded border border-steel-strong px-1.5 py-1 font-mono text-navy disabled:opacity-50"
                  />
                </label>
              </div>
              {(selected.shape_type === 'RECTANGLE' || selected.shape_type === 'SQUARE') && (
                <div className="grid grid-cols-2 gap-1.5">
                  <label className="text-[10px] text-ink-muted">
                    {selected.shape_type === 'SQUARE' ? 'Side (mm)' : 'Length (mm)'}
                    <input
                      type="number"
                      min={1}
                      value={selected.length_mm ?? ''}
                      onChange={(e) =>
                        updatePartField(selected.id, { length_mm: Number(e.target.value) })
                      }
                      className="mt-0.5 w-full rounded border border-steel-strong px-1.5 py-1 font-mono text-navy"
                    />
                  </label>
                  {selected.shape_type === 'RECTANGLE' && (
                    <label className="text-[10px] text-ink-muted">
                      Width (mm)
                      <input
                        type="number"
                        min={1}
                        value={selected.width_mm ?? ''}
                        onChange={(e) =>
                          updatePartField(selected.id, { width_mm: Number(e.target.value) })
                        }
                        className="mt-0.5 w-full rounded border border-steel-strong px-1.5 py-1 font-mono text-navy"
                      />
                    </label>
                  )}
                </div>
              )}
              {(selected.shape_type === 'CIRCLE' || selected.shape_type === 'RING') && (
                <div className="grid grid-cols-2 gap-1.5">
                  <label className="text-[10px] text-ink-muted">
                    OD (mm)
                    <input
                      type="number"
                      min={1}
                      value={selected.diameter_mm ?? ''}
                      onChange={(e) =>
                        updatePartField(selected.id, { diameter_mm: Number(e.target.value) })
                      }
                      className="mt-0.5 w-full rounded border border-steel-strong px-1.5 py-1 font-mono text-navy"
                    />
                  </label>
                  {selected.shape_type === 'RING' && (
                    <label className="text-[10px] text-ink-muted">
                      ID (mm)
                      <input
                        type="number"
                        min={1}
                        value={selected.inner_diameter_mm ?? ''}
                        onChange={(e) =>
                          updatePartField(selected.id, {
                            inner_diameter_mm: Number(e.target.value),
                          })
                        }
                        className="mt-0.5 w-full rounded border border-steel-strong px-1.5 py-1 font-mono text-navy"
                      />
                    </label>
                  )}
                </div>
              )}
              {selected.shape_type === 'TRIANGLE' && (
                <div className="grid grid-cols-2 gap-1.5">
                  <label className="text-[10px] text-ink-muted">
                    Base (mm)
                    <input
                      type="number"
                      min={1}
                      value={selected.base_mm ?? ''}
                      onChange={(e) =>
                        updatePartField(selected.id, { base_mm: Number(e.target.value) })
                      }
                      className="mt-0.5 w-full rounded border border-steel-strong px-1.5 py-1 font-mono text-navy"
                    />
                  </label>
                  <label className="text-[10px] text-ink-muted">
                    Height (mm)
                    <input
                      type="number"
                      min={1}
                      value={selected.height_mm ?? ''}
                      onChange={(e) =>
                        updatePartField(selected.id, { height_mm: Number(e.target.value) })
                      }
                      className="mt-0.5 w-full rounded border border-steel-strong px-1.5 py-1 font-mono text-navy"
                    />
                  </label>
                </div>
              )}
            </div>
          )}
        </aside>

        {/* Center panel: True-proportion mm canvas */}
        <section
          className={
            isFullscreen
              ? 'fixed inset-0 z-50 flex flex-col gap-2 bg-white p-4'
              : 'space-y-2 lg:col-span-6'
          }
        >
          <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-steel-line bg-white px-2.5 py-1.5 text-xs">
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={past.length === 0 || !canEditLayout}
                onClick={undo}
                className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-1 hover:bg-steel disabled:opacity-40"
              >
                <Undo2 className="h-3.5 w-3.5" /> Undo
              </button>
              <button
                type="button"
                disabled={future.length === 0 || !canEditLayout}
                onClick={redo}
                className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-1 hover:bg-steel disabled:opacity-40"
              >
                <Redo2 className="h-3.5 w-3.5" /> Redo
              </button>
            </div>
            <button
              type="button"
              onClick={() => setIsFullscreen((f) => !f)}
              className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-1 hover:bg-steel"
            >
              {isFullscreen ? (
                <>
                  <Minimize2 className="h-3.5 w-3.5" /> Exit Fullscreen
                </>
              ) : (
                <>
                  <Maximize2 className="h-3.5 w-3.5" /> Fullscreen
                </>
              )}
            </button>
          </div>
          {hasRealSheet && activeItem ? (
            <ManualCuttingCanvas
              sheetWidthMm={sheetW}
              sheetHeightMm={sheetH}
              edgeMarginMm={Number(marginMm || 0)}
              inputShapeType={activeItem.shape_type}
              inputDiameterMm={sheetDia}
              inputGeometryJson={activeItem.geometry_json}
              parts={parts}
              selectedPartId={selectedId}
              validation={validation}
              readOnly={!canEditLayout}
              onSelectPart={setSelectedId}
              onDragStart={pushUndoSnapshot}
              onMovePart={(id, xMm, yMm) => {
                setParts((prev) =>
                  prev.map((p) => (p.id === id ? { ...p, x_mm: xMm, y_mm: yMm } : p)),
                );
                invalidateValidation('Component moved — re-run validation.');
              }}
            />
          ) : (
            <div className="flex min-h-[340px] flex-col items-center justify-center rounded border border-dashed border-steel-strong bg-[#f8fafc] p-8 text-center">
              <div className="text-sm font-bold text-navy">
                {isRemnantMissingGeom
                  ? 'Selected irregular remnant is missing verified polygon geometry'
                  : 'Select an eligible sheet or remnant to begin'}
              </div>
              <p className="mt-1 max-w-md text-xs text-ink-muted">
                {isRemnantMissingGeom
                  ? 'A rectangular bounding box cannot be substituted for an irregular remnant without persisted polygon geometry.'
                  : 'No default sheet dimensions are shown. Use search, shape filter, or pagination above to pick a verified PASSED sheet, circular blank, or reusable remnant.'}
              </p>
            </div>
          )}
        </section>

        {/* Right panel: Accounting & validation */}
        <aside className="space-y-3 rounded border border-steel-line bg-white p-3 text-xs lg:col-span-3">
          <h2 className="font-bold text-navy">3. Validation & Saving</h2>
          <button type="button" className="w-full rounded bg-teal-800 px-3 py-2 font-semibold text-white disabled:opacity-50"
            disabled={!hasRealSheet || !inputIsEligible || !canEditLayout || settingsInvalid || !parts.length || parts.length > 30 || validateMut.isPending || saveMut.isPending}
            onClick={() => validateMut.mutate(true)}>Auto-arrange &amp; validate</button>
          <p className="text-[11px] text-ink-muted">Moves up to 30 parts on this sheet. Keeps rotations and checks cutouts. Undo restores your layout.</p>
          <div className="flex flex-col gap-2">
            <button
              type="button"
              disabled={!hasRealSheet || !inputIsEligible || settingsInvalid || !parts.length || validateMut.isPending}
              onClick={() => validateMut.mutate(false)}
              className="rounded border border-navy px-3 py-1.5 font-semibold text-navy hover:bg-steel disabled:opacity-50"
            >
              {validateMut.isPending ? 'Validating Geometry…' : 'Validate Layout (Shapely)'}
            </button>
            <button
              type="button"
              disabled={
                !hasRealSheet || !parts.length || settingsInvalid || validateMut.isPending ||
                !inputIsEligible ||
                !canEditLayout ||
                saveMut.isPending
              }
              onClick={() => saveMut.mutate()}
              className="rounded bg-navy px-3 py-1.5 font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
            >
              {saveMut.isPending
                ? 'Saving…'
                : isEditMode
                  ? isInvalidOrUnvalidated
                    ? 'Update as Draft (Needs Validation)'
                    : 'Save Updated Cutting Plan'
                  : isInvalidOrUnvalidated
                    ? 'Save as Draft (Needs Validation)'
                    : 'Save Cutting Plan'}
            </button>
          </div>

          {valNotice && !validation && (
            <div className="rounded border border-amber-300 bg-amber-50 p-2 text-[11px] text-amber-950">
              {valNotice}
            </div>
          )}

          {isInvalidOrUnvalidated && (
            <p className="rounded border border-amber-200 bg-amber-50/70 p-2 text-[10px] text-amber-900">
              Unvalidated or invalid layouts save strictly as <strong>DRAFT</strong>. Approval and
              cutting execution require successful backend Shapely validation.
            </p>
          )}

          {validation && (
            <div className="space-y-2 border-t border-steel-line pt-2">
              <div
                className={`flex items-center gap-1.5 rounded p-2 font-semibold ${
                  validation.valid
                    ? 'border border-emerald-300 bg-emerald-50 text-emerald-900'
                    : 'border border-red-300 bg-red-50 text-red-900'
                }`}
              >
                {validation.valid ? (
                  <CheckCircle2 className="h-4 w-4 shrink-0" />
                ) : (
                  <AlertTriangle className="h-4 w-4 shrink-0" />
                )}
                {validation.valid ? 'GEOMETRY VALIDATED' : 'INVALID PLACEMENT'}
              </div>
              {validation.errors.map((err) => (
                <div key={err} className="rounded bg-red-50 p-1.5 text-[11px] text-red-800">
                  • {err}
                </div>
              ))}
              {validation.warnings.map((w) => (
                <div
                  key={w}
                  className="rounded border border-amber-200 bg-amber-50 p-1.5 text-[11px] text-amber-900"
                >
                  ⚠ {w}
                </div>
              ))}
              <dl className="space-y-1 text-[11px]">
                <div className="flex justify-between">
                  <dt className="text-ink-muted">Input Area</dt>
                  <dd className="font-mono font-semibold">{validation.input_area_mm2} mm²</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-ink-muted">Analytical Components</dt>
                  <dd className="font-mono text-emerald-800">
                    {validation.analytical_component_area_mm2 ?? validation.component_area_mm2} mm²
                  </dd>
                </div>
                {validation.polygonal_component_area_mm2 && (
                  <div className="flex justify-between">
                    <dt className="text-ink-muted">Polygonal Partition</dt>
                    <dd className="font-mono text-ink-muted">
                      {validation.polygonal_component_area_mm2} mm²
                    </dd>
                  </div>
                )}
                {validation.approximation_delta_mm2 && (
                  <div className="flex justify-between">
                    <dt className="text-ink-muted">Curve Approx Delta</dt>
                    <dd className="font-mono text-amber-800">
                      {validation.approximation_delta_mm2} mm²
                    </dd>
                  </div>
                )}
                <div className="flex justify-between">
                  <dt className="text-ink-muted">Reusable Remnants</dt>
                  <dd className="font-mono text-orange-800">
                    {validation.reusable_remnant_area_mm2} mm²
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-ink-muted">Scrap Area</dt>
                  <dd className="font-mono">{validation.scrap_area_mm2} mm²</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-ink-muted">Kerf Loss</dt>
                  <dd className="font-mono">{validation.kerf_loss_area_mm2} mm²</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-ink-muted">Partition Discrepancy</dt>
                  <dd className="font-mono font-semibold">{validation.discrepancy_area_mm2} mm²</dd>
                </div>
                <div className="flex justify-between border-t border-steel-line pt-1 font-bold text-navy">
                  <dt>Utilization</dt>
                  <dd className="font-mono">{validation.utilization_pct}%</dd>
                </div>
                <div className="flex justify-between font-semibold text-navy">
                  <dt>Recoverable</dt>
                  <dd className="font-mono">{validation.recoverable_pct}%</dd>
                </div>
              </dl>
              {validation.valid && activeItem && validation.placed_summary?.length > 0 && (
                <PlanExports
                  key={`${activeItem.id}:${kerfMm}:${marginMm}:${spacingMm}:${validation.placed_summary.map((p) => `${p.name}@${p.x_mm},${p.y_mm},${p.rotation_deg}`).join('|')}`}
                  layout={validation}
                  stock={activeItem.code}
                  financial={hasPermission('financial.read')}
                />
              )}
              {validation.kerf_model && (
                <p className="rounded bg-steel/40 p-1.5 text-[10px] text-ink-muted">
                  <strong>Kerf Model:</strong> {validation.kerf_model} (pre-CAM geometric allowance,
                  not a CNC toolpath).
                </p>
              )}
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
