import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ApiClientError } from '../api/client';
import {
  fetchGrades,
  fetchLocations,
  fetchParties,
  fetchWarehouses,
  previewCalculation,
  submitGoodsReceipt,
} from '../api/inventory';
import { InlineCreateModal, type InlineCreateKind } from '../components/InlineCreateModal';
import { ShapePreview } from '../components/ShapePreview';
import { useAuth } from '../context/AuthContext';
import type { CalculationPreviewDTO, GoodsReceiptResponse } from '../types/inventory';
import { factoryTodayDate } from '../utils/factoryDate';
import { formatINR, formatNumber } from '../utils/format';

const SHAPES = [
  ['RECTANGULAR_SHEET', 'Rectangular sheet'],
  ['PLATE', 'Plate'],
  ['CIRCULAR_SHEET', 'Circular plate'],
  ['RING', 'Ring / washer'],
  ['TRIANGULAR_PLATE', 'Triangular plate'],
  ['IRREGULAR_SHEET', 'Irregular sheet (no bbox estimate)'],
  ['PIPE', 'Pipe'],
  ['ROD', 'Rod'],
  ['BEAM', 'Beam'],
  ['OTHER', 'Other'],
];

function newIdempotencyKey(): string {
  return typeof crypto !== 'undefined' && 'randomUUID' in crypto
    ? `grn-${crypto.randomUUID()}`
    : `grn-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function ReceiveMaterialPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const orgTz = auth?.active_organization?.timezone ?? 'Asia/Kolkata';
  const queryClient = useQueryClient();

  const canReadFinancial = hasPermission('financial.read');
  const canAddSupplier = hasPermission('suppliers.manage');
  const canAddGrade = hasPermission('grades.manage');
  const canAddWh = hasPermission('warehouses.manage');

  const [step, setStep] = useState<'form' | 'review' | 'done'>('form');
  const [idempotencyKey, setIdempotencyKey] = useState(newIdempotencyKey);
  const [preview, setPreview] = useState<CalculationPreviewDTO | null>(null);
  const [previewStale, setPreviewStale] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<GoodsReceiptResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [inlineModal, setInlineModal] = useState<InlineCreateKind | null>(null);
  const reqSeqRef = useRef(0);

  const initialForm = () => ({
    supplier_id: '',
    purchase_order_ref: '',
    invoice_ref: '',
    received_date: factoryTodayDate(orgTz, auth?.factory_today),
    supplier_lot_number: '',
    heat_number: '',
    remarks: '',
    material_grade_id: '',
    description: '',
    material_category: 'SHEET',
    shape_type: 'RECTANGULAR_SHEET',
    tracking_mode: 'SERIALIZED',
    quantity: '1',
    unit: 'pcs',
    length_mm: '',
    width_mm: '',
    thickness_mm: '',
    diameter_mm: '',
    inner_diameter_mm: '',
    base_mm: '',
    height_mm: '',
    declared_area_mm2: '',
    measured_weight_kg: '',
    warehouse_id: '',
    storage_location_id: '',
    pricing_mode: 'PER_KG',
    unit_price: '',
    certificate_ref: '',
    inspection_required: true,
  });

  const [form, setForm] = useState(initialForm);

  const suppliersQ = useQuery({
    queryKey: ['suppliers', orgId, 'active'],
    queryFn: () => fetchParties('suppliers', { activeOnly: true }),
  });
  const gradesQ = useQuery({
    queryKey: ['grades', orgId, 'active'],
    queryFn: () => fetchGrades({ activeOnly: true }),
  });
  const whQ = useQuery({
    queryKey: ['warehouses', orgId, 'active'],
    queryFn: () => fetchWarehouses(true),
  });
  const locQ = useQuery({
    queryKey: ['locations', orgId, form.warehouse_id, 'active'],
    queryFn: () =>
      fetchLocations({ warehouseId: form.warehouse_id || undefined, activeOnly: true }),
    enabled: Boolean(form.warehouse_id),
  });

  const selectedGrade = (gradesQ.data?.items ?? []).find((g) => g.id === form.material_grade_id);

  // Debounced live calculation preview with stale-response protection
  useEffect(() => {
    if (!form.material_grade_id || !form.quantity || Number(form.quantity) <= 0) {
      setPreview(null);
      setPreviewError(null);
      setPreviewStale(false);
      return;
    }
    const mySeq = ++reqSeqRef.current;
    setPreviewStale(true);
    const timer = window.setTimeout(async () => {
      try {
        const res = await previewCalculation({
          material_grade_id: form.material_grade_id,
          shape_type: form.shape_type,
          quantity: form.quantity,
          tracking_mode: form.tracking_mode,
          unit: form.tracking_mode === 'SERIALIZED' ? 'pcs' : form.unit,
          length_mm: form.length_mm || null,
          width_mm: form.width_mm || null,
          thickness_mm: form.thickness_mm || null,
          diameter_mm: form.diameter_mm || null,
          inner_diameter_mm: form.inner_diameter_mm || null,
          base_mm: form.base_mm || null,
          height_mm: form.height_mm || null,
          declared_area_mm2: form.declared_area_mm2 || null,
          measured_weight_kg: form.measured_weight_kg || null,
          pricing_mode: canReadFinancial && form.unit_price ? form.pricing_mode : null,
          unit_price: canReadFinancial && form.unit_price ? form.unit_price : null,
        });
        if (mySeq === reqSeqRef.current) {
          setPreview(res);
          setPreviewError(null);
          setPreviewStale(false);
        }
      } catch (err) {
        if (mySeq === reqSeqRef.current) {
          setPreview(null);
          setPreviewStale(false);
          setPreviewError(err instanceof ApiClientError ? err.message : null);
        }
      }
    }, 280);
    return () => window.clearTimeout(timer);
  }, [
    form.material_grade_id,
    form.shape_type,
    form.quantity,
    form.tracking_mode,
    form.unit,
    form.length_mm,
    form.width_mm,
    form.thickness_mm,
    form.diameter_mm,
    form.inner_diameter_mm,
    form.base_mm,
    form.height_mm,
    form.declared_area_mm2,
    form.measured_weight_kg,
    form.pricing_mode,
    form.unit_price,
    canReadFinancial,
  ]);

  const setField = (k: keyof typeof form, v: string | boolean) =>
    setForm((prev) => ({ ...prev, [k]: v }));

  const handleReview = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!form.supplier_id || !form.material_grade_id || !form.warehouse_id || !form.storage_location_id) {
      setError('Please select Supplier, Material Grade, Warehouse, and Storage Location.');
      return;
    }
    if (!form.heat_number.trim() || !form.description.trim()) {
      setError('Heat number and material description are required.');
      return;
    }
    setLoading(true);
    try {
      const res = await previewCalculation({
        material_grade_id: form.material_grade_id,
        shape_type: form.shape_type,
        quantity: form.quantity,
        tracking_mode: form.tracking_mode,
        unit: form.tracking_mode === 'SERIALIZED' ? 'pcs' : form.unit,
        length_mm: form.length_mm || null,
        width_mm: form.width_mm || null,
        thickness_mm: form.thickness_mm || null,
        diameter_mm: form.diameter_mm || null,
        inner_diameter_mm: form.inner_diameter_mm || null,
        base_mm: form.base_mm || null,
        height_mm: form.height_mm || null,
        declared_area_mm2: form.declared_area_mm2 || null,
        measured_weight_kg: form.measured_weight_kg || null,
        pricing_mode: canReadFinancial && form.unit_price ? form.pricing_mode : null,
        unit_price: canReadFinancial && form.unit_price ? form.unit_price : null,
      });
      setPreview(res);
      setStep('review');
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : 'Please check your entered values.');
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = async () => {
    setError(null);
    setLoading(true);
    try {
      const res = await submitGoodsReceipt({
        idempotency_key: idempotencyKey,
        supplier_id: form.supplier_id,
        purchase_order_ref: form.purchase_order_ref.trim() || null,
        invoice_ref: form.invoice_ref.trim() || null,
        received_date: form.received_date,
        supplier_lot_number: form.supplier_lot_number.trim() || null,
        heat_number: form.heat_number.trim(),
        remarks: form.remarks.trim() || null,
        material_grade_id: form.material_grade_id,
        description: form.description.trim(),
        material_category: form.material_category,
        shape_type: form.shape_type,
        tracking_mode: form.tracking_mode,
        quantity: form.quantity,
        unit: form.tracking_mode === 'SERIALIZED' ? 'pcs' : form.unit,
        length_mm: form.length_mm || null,
        width_mm: form.width_mm || null,
        thickness_mm: form.thickness_mm || null,
        diameter_mm: form.diameter_mm || null,
        inner_diameter_mm: form.inner_diameter_mm || null,
        base_mm: form.base_mm || null,
        height_mm: form.height_mm || null,
        declared_area_mm2: form.declared_area_mm2 || null,
        measured_weight_kg: form.measured_weight_kg || null,
        warehouse_id: form.warehouse_id,
        storage_location_id: form.storage_location_id,
        pricing_mode: canReadFinancial && form.unit_price ? form.pricing_mode : null,
        unit_price: canReadFinancial && form.unit_price ? form.unit_price : null,
        currency: 'INR',
        certificate_ref: form.certificate_ref.trim() || null,
        inspection_required: form.inspection_required,
      });
      setReceipt(res);
      setStep('done');
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['inventory', orgId] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard', orgId] }),
        queryClient.invalidateQueries({ queryKey: ['quality-pending', orgId] }),
        queryClient.invalidateQueries({ queryKey: ['quality-dashboard', orgId] }),
        queryClient.invalidateQueries({ queryKey: ['reconciliation', orgId] }),
        queryClient.invalidateQueries({ queryKey: ['warehouse-tree', orgId] }),
        queryClient.invalidateQueries({ queryKey: ['eligible-cut-items', orgId] }),
        queryClient.invalidateQueries({ queryKey: ['tx-ledger', orgId] }),
      ]);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : 'Goods receipt failed.');
    } finally {
      setLoading(false);
    }
  };

  const handleInlineCreated = async (created: { id: string; label: string }) => {
    const kind = inlineModal;
    setInlineModal(null);
    if (kind === 'supplier') {
      await queryClient.invalidateQueries({ queryKey: ['suppliers', orgId] });
      setField('supplier_id', created.id);
    } else if (kind === 'grade') {
      await queryClient.invalidateQueries({ queryKey: ['grades', orgId] });
      setField('material_grade_id', created.id);
    } else if (kind === 'warehouse') {
      await queryClient.invalidateQueries({ queryKey: ['warehouses', orgId] });
      setForm((prev) => ({ ...prev, warehouse_id: created.id, storage_location_id: '' }));
    } else if (kind === 'location') {
      await queryClient.invalidateQueries({ queryKey: ['locations', orgId] });
      setField('storage_location_id', created.id);
    }
  };

  if (step === 'done' && receipt) {
    return (
      <div className="space-y-5">
        <div className="rounded-md border border-[#10b981]/50 bg-[#ecfdf5] p-5">
          <h1 className="text-xl font-bold text-[#065f46]">Material Received — {receipt.receipt_code}</h1>
          <p className="mt-1 text-sm text-[#065f46]">
            Batch <strong>{receipt.batch_code}</strong> (Heat {receipt.heat_number}) created with{' '}
            <strong>{receipt.item_count}</strong> tracked item(s). Status is <strong>Pending Inspection</strong> until approved by Quality Control.
          </p>
        </div>

        <div className="rounded-md border border-steel-line bg-white p-5 space-y-3 text-sm">
          <div className="grid gap-3 sm:grid-cols-3">
            <div><span className="text-xs text-ink-muted">Batch</span><div className="font-mono font-bold text-navy">{receipt.batch_code}</div></div>
            <div><span className="text-xs text-ink-muted">Estimated Total Weight</span><div className="font-mono font-bold text-navy">{receipt.total_estimated_weight_kg ? `${formatNumber(receipt.total_estimated_weight_kg)} kg` : '—'}</div></div>
            {canReadFinancial && (
              <div><span className="text-xs text-ink-muted">Total Receipt Cost</span><div className="font-mono font-bold text-navy">{formatINR(receipt.total_cost_inr)}</div></div>
            )}
          </div>
          <div>
            <div className="text-xs text-ink-muted mb-1">Generated Material IDs</div>
            <div className="flex flex-wrap gap-1.5">
              {receipt.material_codes.map((c, idx) => (
                <Link key={c} to={`/inventory/items/${receipt.material_ids[idx]}`} className="rounded bg-steel px-2 py-0.5 font-mono text-xs font-semibold text-accent hover:underline">
                  {c}
                </Link>
              ))}
            </div>
          </div>
          <div className="flex gap-3 pt-2">
            <Link to={`/inventory/batches/${receipt.batch_id}`} className="rounded bg-navy px-4 py-2 text-xs font-semibold text-white hover:bg-navy-hover">
              View Batch
            </Link>
            <button
              type="button"
              onClick={() => {
                setReceipt(null);
                setPreview(null);
                setError(null);
                setForm(initialForm());
                setIdempotencyKey(newIdempotencyKey());
                setStep('form');
              }}
              className="rounded border border-steel-strong px-4 py-2 text-xs font-semibold text-navy hover:bg-steel-bg"
            >
              Receive Another Batch
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-navy">Receive Material</h1>
        <p className="mt-0.5 text-sm text-ink-muted">
          Register incoming raw material sheets, plates, or bulk lots. New receipts start in pending quality inspection.
        </p>
      </div>

      {error && (
        <div role="alert" className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2.5 text-sm text-[#8f1d1d]">
          {error}
        </div>
      )}
      {(suppliersQ.isError || gradesQ.isError || whQ.isError || locQ.isError) && (
        <div role="alert" className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2.5 text-xs text-[#8f1d1d]">
          Unable to load master data pickers ({[suppliersQ.isError && 'suppliers', gradesQ.isError && 'grades', whQ.isError && 'warehouses', locQ.isError && 'locations'].filter(Boolean).join(', ')}).
        </div>
      )}

      {inlineModal && (
        <InlineCreateModal
          kind={inlineModal}
          warehouseId={form.warehouse_id}
          onClose={() => setInlineModal(null)}
          onCreated={(c) => void handleInlineCreated(c)}
        />
      )}

      {step === 'review' && preview ? (
        <section className="rounded-md border border-[#10b981] bg-white p-5 space-y-4">
          <h2 className="text-base font-bold text-navy">Review Receipt Before Saving</h2>
          <div className="grid gap-5 lg:grid-cols-2">
            <ShapePreview
              shapeType={form.shape_type}
              lengthMm={form.length_mm}
              widthMm={form.width_mm}
              thicknessMm={form.thickness_mm}
              diameterMm={form.diameter_mm}
              innerDiameterMm={form.inner_diameter_mm}
              baseMm={form.base_mm}
              heightMm={form.height_mm}
              gradeName={selectedGrade?.grade_name}
              areaMm2={preview.area_mm2}
              weightKg={preview.estimated_weight_kg}
            />
            <dl className="grid grid-cols-2 gap-3 text-xs content-start">
              <div><dt className="text-ink-muted">Heat Number</dt><dd className="font-mono font-semibold">{form.heat_number}</dd></div>
              <div><dt className="text-ink-muted">Receipt Date</dt><dd className="font-mono">{form.received_date}</dd></div>
              <div><dt className="text-ink-muted">Grade</dt><dd className="font-semibold">{selectedGrade?.grade_name}</dd></div>
              <div><dt className="text-ink-muted">IDs to Create</dt><dd className="font-mono font-bold text-navy">{preview.material_ids_to_create}</dd></div>
              <div><dt className="text-ink-muted">Area per Item</dt><dd className="font-mono">{preview.area_mm2 ? `${formatNumber(preview.area_mm2)} mm²` : 'Unknown'}</dd></div>
              <div><dt className="text-ink-muted">Total Weight</dt><dd className="font-mono font-semibold">{preview.total_estimated_weight_kg ? `${formatNumber(preview.total_estimated_weight_kg)} kg` : '—'}</dd></div>
              {canReadFinancial && (
                <div><dt className="text-ink-muted">Total Cost (INR)</dt><dd className="font-mono text-base font-bold text-navy">{formatINR(preview.total_cost_inr)}</dd></div>
              )}
              <div><dt className="text-ink-muted">Initial Quality</dt><dd className="font-semibold text-[#92400e]">Pending Inspection</dd></div>
            </dl>
          </div>
          <div className="flex gap-3 pt-2">
            <button
              type="button"
              onClick={() => setStep('form')}
              className="rounded border border-steel-strong px-4 py-2 text-xs font-semibold text-navy hover:bg-steel-bg"
            >
              ← Back to Edit
            </button>
            <button
              type="button"
              disabled={loading}
              onClick={() => void handleSubmit()}
              className="rounded bg-navy px-5 py-2 text-xs font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
            >
              {loading ? 'Saving Receipt…' : 'Confirm & Receive Material'}
            </button>
          </div>
        </section>
      ) : (
        <form onSubmit={(e) => void handleReview(e)} className="grid gap-5 lg:grid-cols-3">
          <div className="space-y-5 lg:col-span-2">
            {/* Section A: Purchase */}
            <section className="rounded-md border border-steel-line bg-white p-5 space-y-3 text-xs">
              <h2 className="text-sm font-bold text-navy">Purchase Details</h2>
              <div className="grid gap-3 sm:grid-cols-2">
                <label>
                  <span className="flex items-center justify-between font-medium text-ink">
                    <span>Supplier *</span>
                    {canAddSupplier && (
                      <button type="button" onClick={() => setInlineModal('supplier')} className="inline-flex items-center gap-0.5 text-[11px] font-semibold text-accent hover:underline">
                        <Plus className="h-3 w-3" /> Add Supplier
                      </button>
                    )}
                  </span>
                  <select required value={form.supplier_id} onChange={(e) => setField('supplier_id', e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                    <option value="">Select supplier…</option>
                    {(suppliersQ.data?.items ?? []).map((s) => (
                      <option key={s.id} value={s.id}>{s.company_name} ({s.code})</option>
                    ))}
                  </select>
                </label>
                <label>
                  <span className="font-medium text-ink">Receipt Date ({orgTz}) *</span>
                  <input type="date" required value={form.received_date} onChange={(e) => setField('received_date', e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
                </label>
                <label>
                  <span className="font-medium text-ink">Heat Number *</span>
                  <input required value={form.heat_number} onChange={(e) => setField('heat_number', e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 font-mono text-sm" />
                </label>
                <label>
                  <span className="font-medium text-ink">Supplier Batch / Lot No</span>
                  <input value={form.supplier_lot_number} onChange={(e) => setField('supplier_lot_number', e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
                </label>
                <label>
                  <span className="font-medium text-ink">PO Number</span>
                  <input value={form.purchase_order_ref} onChange={(e) => setField('purchase_order_ref', e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
                </label>
                <label>
                  <span className="font-medium text-ink">Invoice Number</span>
                  <input value={form.invoice_ref} onChange={(e) => setField('invoice_ref', e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
                </label>
              </div>
            </section>

            {/* Section B: Material Details */}
            <section className="rounded-md border border-steel-line bg-white p-5 space-y-3 text-xs">
              <h2 className="text-sm font-bold text-navy">Material &amp; Dimensions (mm)</h2>
              <div className="grid gap-3 sm:grid-cols-2">
                <label>
                  <span className="flex items-center justify-between font-medium text-ink">
                    <span>Material Grade *</span>
                    {canAddGrade && (
                      <button type="button" onClick={() => setInlineModal('grade')} className="inline-flex items-center gap-0.5 text-[11px] font-semibold text-accent hover:underline">
                        <Plus className="h-3 w-3" /> Add Grade
                      </button>
                    )}
                  </span>
                  <select required value={form.material_grade_id} onChange={(e) => setField('material_grade_id', e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                    <option value="">Select grade…</option>
                    {(gradesQ.data?.items ?? []).map((g) => (
                      <option key={g.id} value={g.id}>{g.grade_name} ({g.density_kg_m3} kg/m³)</option>
                    ))}
                  </select>
                </label>
                <label>
                  <span className="font-medium text-ink">Description *</span>
                  <input required value={form.description} onChange={(e) => setField('description', e.target.value)} placeholder="e.g. SS 304 3mm Cold Rolled Sheet" className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
                </label>
                <label>
                  <span className="font-medium text-ink">Tracking Mode</span>
                  <select value={form.tracking_mode} onChange={(e) => setForm((p) => ({ ...p, tracking_mode: e.target.value, unit: e.target.value === 'SERIALIZED' ? 'pcs' : p.unit }))} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                    <option value="SERIALIZED">Individual sheets / pieces (serialized)</option>
                    <option value="LOT_QUANTITY">Bulk lot quantity</option>
                  </select>
                </label>
                <label>
                  <span className="font-medium text-ink">Shape</span>
                  <select value={form.shape_type} onChange={(e) => setField('shape_type', e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                    {SHAPES.map(([val, lbl]) => <option key={val} value={val}>{lbl}</option>)}
                  </select>
                </label>
                <label>
                  <span className="font-medium text-ink">Quantity *</span>
                  <input type="number" step="any" min="0.001" required value={form.quantity} onChange={(e) => setField('quantity', e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
                </label>
                {form.tracking_mode === 'LOT_QUANTITY' && (
                  <label>
                    <span className="font-medium text-ink">Unit</span>
                    <select value={form.unit} onChange={(e) => setField('unit', e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                      {['kg', 'tonne', 'pcs', 'm', 'm2', 'mm2'].map((u) => <option key={u} value={u}>{u}</option>)}
                    </select>
                  </label>
                )}

                {(form.shape_type === 'RECTANGULAR_SHEET' || form.shape_type === 'PLATE') && (
                  <>
                    <label><span className="font-medium text-ink">Length (mm)</span><input type="number" step="any" value={form.length_mm} onChange={(e) => setField('length_mm', e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 font-mono text-sm" /></label>
                    <label><span className="font-medium text-ink">Width (mm)</span><input type="number" step="any" value={form.width_mm} onChange={(e) => setField('width_mm', e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 font-mono text-sm" /></label>
                  </>
                )}
                {(form.shape_type === 'CIRCULAR_SHEET' || form.shape_type === 'RING') && (
                  <label><span className="font-medium text-ink">{form.shape_type === 'RING' ? 'Outer Diameter (mm)' : 'Diameter (mm)'}</span><input type="number" step="any" value={form.diameter_mm} onChange={(e) => setField('diameter_mm', e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 font-mono text-sm" /></label>
                )}
                {form.shape_type === 'RING' && (
                  <label><span className="font-medium text-ink">Inner Diameter (mm)</span><input type="number" step="any" value={form.inner_diameter_mm} onChange={(e) => setField('inner_diameter_mm', e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 font-mono text-sm" /></label>
                )}
                {form.shape_type === 'TRIANGULAR_PLATE' && (
                  <>
                    <label><span className="font-medium text-ink">Base (mm)</span><input type="number" step="any" value={form.base_mm} onChange={(e) => setField('base_mm', e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 font-mono text-sm" /></label>
                    <label><span className="font-medium text-ink">Perpendicular Height (mm)</span><input type="number" step="any" value={form.height_mm} onChange={(e) => setField('height_mm', e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 font-mono text-sm" /></label>
                  </>
                )}
                <label><span className="font-medium text-ink">Thickness (mm)</span><input type="number" step="any" value={form.thickness_mm} onChange={(e) => setField('thickness_mm', e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 font-mono text-sm" /></label>
                <label><span className="font-medium text-ink">Measured Weight (kg, optional)</span><input type="number" step="any" value={form.measured_weight_kg} onChange={(e) => setField('measured_weight_kg', e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 font-mono text-sm" /></label>
              </div>
            </section>

            {/* Section C: Storage & Cost */}
            <section className="rounded-md border border-steel-line bg-white p-5 space-y-3 text-xs">
              <h2 className="text-sm font-bold text-navy">Storage &amp; Cost</h2>
              <div className="grid gap-3 sm:grid-cols-2">
                <label>
                  <span className="flex items-center justify-between font-medium text-ink">
                    <span>Warehouse *</span>
                    {canAddWh && (
                      <button type="button" onClick={() => setInlineModal('warehouse')} className="inline-flex items-center gap-0.5 text-[11px] font-semibold text-accent hover:underline">
                        <Plus className="h-3 w-3" /> Add Warehouse
                      </button>
                    )}
                  </span>
                  <select required value={form.warehouse_id} onChange={(e) => setForm((p) => ({ ...p, warehouse_id: e.target.value, storage_location_id: '' }))} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                    <option value="">Select warehouse…</option>
                    {(whQ.data?.items ?? []).map((w) => <option key={w.id} value={w.id}>{w.name} ({w.code})</option>)}
                  </select>
                </label>
                <label>
                  <span className="flex items-center justify-between font-medium text-ink">
                    <span>Rack / Location *</span>
                    {canAddWh && (
                      <button type="button" onClick={() => setInlineModal('location')} className="inline-flex items-center gap-0.5 text-[11px] font-semibold text-accent hover:underline">
                        <Plus className="h-3 w-3" /> Add Rack
                      </button>
                    )}
                  </span>
                  <select required disabled={!form.warehouse_id} value={form.storage_location_id} onChange={(e) => setField('storage_location_id', e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm disabled:bg-steel-bg">
                    <option value="">Select location…</option>
                    {(locQ.data?.items ?? []).map((l) => <option key={l.id} value={l.id}>{l.code} — {l.name}</option>)}
                  </select>
                </label>

                {canReadFinancial && (
                  <>
                    <label>
                      <span className="font-medium text-ink">Pricing Basis</span>
                      <select value={form.pricing_mode} onChange={(e) => setField('pricing_mode', e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                        <option value="PER_KG">Price per kg (INR)</option>
                        <option value="PER_ITEM">Price per piece (INR)</option>
                        <option value="PER_BATCH">Total batch price (INR)</option>
                      </select>
                    </label>
                    <label>
                      <span className="font-medium text-ink">Unit Price (INR)</span>
                      <input type="number" step="any" min="0" value={form.unit_price} onChange={(e) => setField('unit_price', e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 font-mono text-sm" />
                    </label>
                  </>
                )}
              </div>
            </section>

            <button
              type="submit"
              disabled={loading}
              className="rounded bg-navy px-6 py-2.5 text-sm font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
            >
              {loading ? 'Checking…' : 'Review Material Receipt →'}
            </button>
          </div>

          {/* Right sticky sidebar: Live Shape Preview + Material Summary */}
          <aside className="space-y-4 lg:sticky lg:top-16 lg:self-start">
            <ShapePreview
              shapeType={form.shape_type}
              lengthMm={form.length_mm}
              widthMm={form.width_mm}
              thicknessMm={form.thickness_mm}
              diameterMm={form.diameter_mm}
              innerDiameterMm={form.inner_diameter_mm}
              baseMm={form.base_mm}
              heightMm={form.height_mm}
              gradeName={selectedGrade?.grade_name}
              areaMm2={preview?.area_mm2}
              weightKg={preview?.estimated_weight_kg}
            />

            <section className="rounded-md border border-steel-line bg-white p-4 space-y-2 text-xs">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-bold text-navy">Material Summary</h2>
                {previewStale && <span className="text-[11px] text-ink-muted">Updating…</span>}
              </div>
              {previewError ? (
                <p className="text-[#8f1d1d]">{previewError}</p>
              ) : !preview ? (
                <p className="text-ink-muted">Select a material grade and enter dimensions to see weight and cost estimates.</p>
              ) : (
                <dl className="space-y-1.5">
                  <div className="flex justify-between"><dt className="text-ink-muted">Area / item</dt><dd className="font-mono">{preview.area_mm2 ? `${formatNumber(preview.area_mm2)} mm²` : 'Unknown'}</dd></div>
                  <div className="flex justify-between"><dt className="text-ink-muted">Volume / item</dt><dd className="font-mono">{preview.volume_mm3 ? `${formatNumber(preview.volume_mm3)} mm³` : '—'}</dd></div>
                  <div className="flex justify-between"><dt className="text-ink-muted">Est. weight / item</dt><dd className="font-mono">{preview.estimated_weight_kg ? `${formatNumber(preview.estimated_weight_kg)} kg` : '—'}</dd></div>
                  <div className="flex justify-between border-t border-steel-bg pt-1.5"><dt className="font-medium text-navy">Total est. weight</dt><dd className="font-mono font-bold text-navy">{preview.total_estimated_weight_kg ? `${formatNumber(preview.total_estimated_weight_kg)} kg` : '—'}</dd></div>
                  {canReadFinancial && (
                    <div className="flex justify-between"><dt className="font-medium text-navy">Estimated cost</dt><dd className="font-mono font-bold text-[#065f46]">{preview.total_cost_inr ? formatINR(preview.total_cost_inr) : '—'}</dd></div>
                  )}
                  <div className="flex justify-between"><dt className="text-ink-muted">IDs to generate</dt><dd className="font-mono font-semibold">{preview.material_ids_to_create}</dd></div>
                </dl>
              )}
            </section>
          </aside>
        </form>
      )}
    </div>
  );
}
