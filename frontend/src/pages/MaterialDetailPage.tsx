import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { fetchInventoryItem, fetchLocations, fetchWarehouses } from '../api/inventory';
import {
  createIssue,
  createReservation,
  createReturn,
  createReversal,
  createScrap,
  createTransfer,
  fetchMaterialHistory,
  inspectItem,
  makeIdempotencyKey,
  releaseReservation,
} from '../api/inventoryOps';
import { documentDownloadUrl, fetchItemDocuments, fetchNcrs } from '../api/quality';
import { ReasonPromptModal } from '../components/ReasonPromptModal';
import { StatusBadge, type BadgeTone } from '../components/StatusBadge';
import { ShapePreview } from '../components/ShapePreview';
import { useAuth } from '../context/AuthContext';
import { factoryTodayDate } from '../utils/factoryDate';
import { formatDateTimeIST, formatINR, formatNumber } from '../utils/format';

type ActionKind = 'reserve' | 'issue' | 'return' | 'transfer' | 'scrap' | 'inspect' | null;
type DetailTab = 'overview' | 'stock' | 'quality' | 'certificates' | 'documents' | 'ncr';

const CERT_TYPES_SET = new Set([
  'MTC',
  'SUPPLIER_CERT',
  'MANUFACTURER_CERT',
  'CHEMICAL_REPORT',
  'MECHANICAL_REPORT',
]);

function qualityTone(q: string): BadgeTone {
  if (q === 'PASSED') return 'ok';
  if (q === 'FAILED' || q === 'REJECTED') return 'err';
  if (q === 'PENDING' || q === 'ON_HOLD' || q === 'CONDITIONAL') return 'warn';
  return 'neutral';
}

export function MaterialDetailPage() {
  const { itemId = '' } = useParams();
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();

  const canReadFinancial = hasPermission('financial.read');
  const canHistory = hasPermission('inventory.history');
  const canReserve = hasPermission('inventory.reserve');
  const canRelease = hasPermission('inventory.release');
  const canIssue = hasPermission('inventory.issue');
  const canReturn = hasPermission('inventory.return');
  const canTransfer = hasPermission('inventory.transfer');
  const canScrap = hasPermission('inventory.scrap');
  const canReverse = hasPermission('inventory.reverse');
  const canInspect = hasPermission('quality.inspect');
  const canApproveQC = hasPermission('quality.approve');
  const canRejectQC = hasPermission('quality.reject');
  const canReadDocs = hasPermission('certificates.read');
  const canDownloadDocs = hasPermission('documents.download');
  const canReadNcr = hasPermission('ncr.read');

  const [activeTab, setActiveTab] = useState<DetailTab>('overview');
  const [activeAction, setActiveAction] = useState<ActionKind>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [promptState, setPromptState] = useState<
    | { kind: 'reverse'; targetType: 'RESERVATION' | 'ISSUE' | 'TRANSFER' | 'SCRAP'; targetId: string; idempotencyKey: string; error: string | null }
    | { kind: 'release'; id: string; version: number; qty: string; idempotencyKey: string; error: string | null }
    | null
  >(null);

  // Action form fields
  const [qty, setQty] = useState('');
  const [sourceLocId, setSourceLocId] = useState('');
  const [dstWhId, setDstWhId] = useState('');
  const [dstLocId, setDstLocId] = useState('');
  const [prodRef, setProdRef] = useState('');
  const [recipient, setRecipient] = useState('');
  const [department, setDepartment] = useState('');
  const [expiresAt, setExpiresAt] = useState('');
  const [reservationId, setReservationId] = useState('');
  const [issueId, setIssueId] = useState('');
  const [condition, setCondition] = useState('Good / Clean');
  const [requiresQc, setRequiresQc] = useState(false);
  const [reasonCode, setReasonCode] = useState('PHYSICAL_DAMAGE');
  const [reason, setReason] = useState('');
  const [qcType, setQcType] = useState('VISUAL');
  const [qcDecision, setQcDecision] = useState(canApproveQC ? 'PASS' : 'CONDITIONAL');

  const itemQ = useQuery({
    queryKey: ['inventory', orgId, 'item', itemId],
    queryFn: () => fetchInventoryItem(itemId),
    enabled: Boolean(itemId),
  });
  const historyQ = useQuery({
    queryKey: ['inventory', orgId, 'history', itemId],
    queryFn: () => fetchMaterialHistory(itemId),
    enabled: Boolean(itemId) && canHistory,
  });
  const whQ = useQuery({
    queryKey: ['warehouses', orgId, 'active'],
    queryFn: () => fetchWarehouses(true),
    enabled: activeAction === 'transfer' || activeAction === 'return',
  });
  const locQ = useQuery({
    queryKey: ['locations', orgId, 'active', dstWhId],
    queryFn: () => fetchLocations({ warehouseId: dstWhId || undefined, activeOnly: true }),
    enabled: (activeAction === 'transfer' || activeAction === 'return') && Boolean(dstWhId),
  });
  const docsQ = useQuery({
    queryKey: ['item-documents', orgId, itemId],
    queryFn: () => fetchItemDocuments(itemId),
    enabled: Boolean(itemId) && canReadDocs && (activeTab === 'certificates' || activeTab === 'documents'),
  });
  const ncrQ = useQuery({
    queryKey: ['item-ncrs', orgId, itemId],
    queryFn: () => fetchNcrs({ materialItemId: itemId }),
    enabled: Boolean(itemId) && canReadNcr && activeTab === 'ncr',
  });

  const invalidateAll = async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ['inventory', orgId] }),
      qc.invalidateQueries({ queryKey: ['reservations', orgId] }),
      qc.invalidateQueries({ queryKey: ['reconciliation', orgId] }),
      qc.invalidateQueries({ queryKey: ['dashboard', orgId] }),
      qc.invalidateQueries({ queryKey: ['quality-pending', orgId] }),
      qc.invalidateQueries({ queryKey: ['quality-dashboard', orgId] }),
      qc.invalidateQueries({ queryKey: ['quality-rejected', orgId] }),
      qc.invalidateQueries({ queryKey: ['quarantine', orgId] }),
      qc.invalidateQueries({ queryKey: ['inspections', orgId] }),
      qc.invalidateQueries({ queryKey: ['production-flow', orgId] }),
      qc.invalidateQueries({ queryKey: ['remnants', orgId] }),
      qc.invalidateQueries({ queryKey: ['eligible-cut-items', orgId] }),
      qc.invalidateQueries({ queryKey: ['inv-for-assembly', orgId] }),
      qc.invalidateQueries({ queryKey: ['tx-ledger', orgId] }),
      qc.invalidateQueries({ queryKey: ['tx-reservations', orgId] }),
      qc.invalidateQueries({ queryKey: ['tx-issues', orgId] }),
      qc.invalidateQueries({ queryKey: ['tx-transfers', orgId] }),
      qc.invalidateQueries({ queryKey: ['tx-scrap', orgId] }),
      qc.invalidateQueries({ queryKey: ['tx-reversals', orgId] }),
    ]);
  };

  const tz = auth?.active_organization?.timezone ?? 'Asia/Kolkata';
  const today = factoryTodayDate(tz, auth?.factory_today);

  const actionMutation = useMutation({
    mutationFn: async () => {
      const m = itemQ.data;
      if (!m || !activeAction) return;
      const moveQty = qty.trim() || (m.tracking_mode === 'SERIALIZED' ? '1' : '');
      if (activeAction === 'reserve') {
        await createReservation({
          material_item_id: m.id,
          quantity: moveQty,
          source_location_id: sourceLocId || undefined,
          production_ref: prodRef.trim(),
          expires_at: expiresAt ? new Date(expiresAt).toISOString() : undefined,
          notes: reason.trim() || undefined,
          expected_version: m.version,
          idempotency_key: makeIdempotencyKey('res'),
        });
      } else if (activeAction === 'issue') {
        await createIssue({
          material_item_id: m.id,
          reservation_id: reservationId || undefined,
          source_location_id: sourceLocId || undefined,
          quantity: moveQty,
          production_ref: prodRef.trim(),
          department: department.trim() || undefined,
          recipient_name: recipient.trim(),
          issue_date: today,
          notes: reason.trim() || undefined,
          expected_version: m.version,
          idempotency_key: makeIdempotencyKey('iss'),
        });
      } else if (activeAction === 'return') {
        await createReturn({
          issue_id: issueId,
          quantity: moveQty,
          reason: reason.trim(),
          condition: condition.trim(),
          destination_warehouse_id: dstWhId,
          destination_location_id: dstLocId,
          requires_inspection: requiresQc,
          idempotency_key: makeIdempotencyKey('ret'),
        });
      } else if (activeAction === 'transfer') {
        await createTransfer({
          material_item_id: m.id,
          source_location_id: sourceLocId || undefined,
          destination_warehouse_id: dstWhId,
          destination_location_id: dstLocId,
          quantity: moveQty,
          reason: reason.trim(),
          expected_version: m.version,
          idempotency_key: makeIdempotencyKey('trf'),
        });
      } else if (activeAction === 'scrap') {
        await createScrap({
          material_item_id: m.id,
          source_location_id: sourceLocId || undefined,
          quantity: moveQty,
          reason_code: reasonCode,
          remarks: reason.trim(),
          expected_version: m.version,
          idempotency_key: makeIdempotencyKey('scr'),
        });
      } else if (activeAction === 'inspect') {
        await inspectItem(m.id, {
          inspection_type: qcType,
          decision: qcDecision,
          inspection_date: today,
          remarks: reason.trim() || undefined,
        });
      }
    },
    onSuccess: async () => {
      const done = activeAction;
      setErrorMsg(null);
      setNotice(`Action "${done}" completed and recorded.`);
      setActiveAction(null);
      setReason('');
      await invalidateAll();
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : 'Transaction failed.'),
  });

  const reverseMutation = useMutation({
    mutationFn: (p: { targetType: 'RESERVATION' | 'ISSUE' | 'TRANSFER' | 'SCRAP'; targetId: string; reason: string; idempotencyKey: string }) =>
      createReversal({
        target_type: p.targetType,
        target_id: p.targetId,
        reason: p.reason,
        idempotency_key: p.idempotencyKey,
      }),
    onSuccess: async (rv) => {
      setPromptState(null);
      setErrorMsg(null);
      setNotice(`Reversal ${rv.code} recorded.`);
      await invalidateAll();
    },
    onError: (err) => {
      const msg = err instanceof Error ? err.message : 'Reversal failed.';
      setPromptState((cur) => (cur ? { ...cur, error: msg } : null));
      setErrorMsg(msg);
    },
  });

  const releaseQuickMutation = useMutation({
    mutationFn: (p: { id: string; version: number; qty: string; reason: string; idempotencyKey: string }) =>
      releaseReservation(p.id, {
        quantity: p.qty,
        reason: p.reason,
        expected_version: p.version,
        idempotency_key: p.idempotencyKey,
      }),
    onSuccess: async (res) => {
      setPromptState(null);
      setErrorMsg(null);
      setNotice(`Reservation ${res.code} released.`);
      await invalidateAll();
    },
    onError: (err) => {
      const msg = err instanceof Error ? err.message : 'Release failed.';
      setPromptState((cur) => (cur ? { ...cur, error: msg } : null));
      setErrorMsg(msg);
    },
  });

  if (itemQ.isLoading) return <p className="text-sm text-ink-muted">Loading material record…</p>;
  if (itemQ.isError || !itemQ.data) {
    return (
      <div className="rounded border border-status-err/40 bg-[#fde8e8] p-4 text-sm text-[#8f1d1d]">
        Material record not found.
      </div>
    );
  }

  const m = itemQ.data;
  const h = historyQ.data;
  const effQuality = h?.effective_quality_disposition ?? m.quality_disposition;
  const qualityBlockReason =
    h?.quality_block_reason ??
    (effQuality === 'PENDING'
      ? 'Material awaiting quality inspection.'
      : effQuality !== 'PASSED'
        ? `Quality status is ${effQuality.replace('_', ' ')}.`
        : null);

  const availNum = Number(m.available_qty);
  const resNum = Number(m.reserved_qty);
  const issNum = Number(m.issued_qty);
  const requestedNum = Number(qty || (m.tracking_mode === 'SERIALIZED' ? '1' : '0'));

  const reserveDisabledReason = qualityBlockReason
    ? qualityBlockReason
    : availNum <= 0
      ? resNum > 0
        ? 'This sheet is reserved for another job.'
        : 'No available balance left to reserve.'
      : null;

  const issueDisabledReason = qualityBlockReason
    ? qualityBlockReason
    : availNum <= 0 && resNum <= 0
      ? issNum > 0
        ? 'Material has already been issued.'
        : 'No available or reserved balance to issue.'
      : null;

  const openAction = (kind: ActionKind) => {
    setErrorMsg(null);
    setNotice(null);
    setActiveAction(kind);
    setQty(m.tracking_mode === 'SERIALIZED' ? '1' : '');
    setSourceLocId(m.storage_location_id ?? '');
    setDstWhId(m.warehouse_id ?? '');
    setDstLocId('');
    setReason('');
    if (kind === 'issue' && h) {
      const actRes = h.reservations.find((r) => r.status === 'ACTIVE' || r.status === 'PARTIALLY_FULFILLED');
      setReservationId(actRes?.id ?? '');
      if (actRes) setProdRef(actRes.production_ref);
    }
    if (kind === 'return' && h) {
      const openIss = h.issues.find((i) => i.status === 'OPEN' || i.status === 'PARTIALLY_RETURNED');
      setIssueId(openIss?.id ?? '');
    }
  };

  const projectedAfter = () => {
    if (!Number.isFinite(requestedNum) || requestedNum <= 0) return null;
    if (activeAction === 'reserve') {
      return { avail: availNum - requestedNum, res: resNum + requestedNum, iss: issNum };
    }
    if (activeAction === 'issue') {
      return reservationId
        ? { avail: availNum, res: resNum - requestedNum, iss: issNum + requestedNum }
        : { avail: availNum - requestedNum, res: resNum, iss: issNum + requestedNum };
    }
    if (activeAction === 'return') {
      return { avail: availNum + requestedNum, res: resNum, iss: issNum - requestedNum };
    }
    if (activeAction === 'scrap') {
      return { avail: availNum - requestedNum, res: resNum, iss: issNum };
    }
    return null;
  };
  const proj = projectedAfter();

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-mono text-2xl font-bold text-navy">{m.code}</h1>
          <p className="text-sm text-ink-muted">{m.description}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge tone={qualityTone(effQuality)}>QC: {effQuality}</StatusBadge>
          <StatusBadge tone="neutral">{m.status}</StatusBadge>
          {m.usable_for_production ? (
            <StatusBadge tone="ok">Production Ready</StatusBadge>
          ) : (
            <StatusBadge tone="warn">Blocked from Production</StatusBadge>
          )}
        </div>
      </div>

      {qualityBlockReason && (
        <div className="rounded-md border border-[#d97706]/40 bg-[#fffbeb] px-4 py-2.5 text-xs font-medium text-[#92400e]">
          <strong>Production restriction:</strong> {qualityBlockReason}
          {h && h.batch_quality_disposition !== 'PASSED' && h.item_quality_disposition === 'PASSED' && (
            <span> (Batch {m.batch_code} is {h.batch_quality_disposition}; batch holds override item approvals.)</span>
          )}
        </div>
      )}

      {notice && (
        <div className="rounded border border-[#10b981]/40 bg-[#ecfdf5] px-4 py-2.5 text-sm text-[#065f46]">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2.5 text-sm text-[#8f1d1d]">
          {errorMsg}
        </div>
      )}

      {hasPermission('cutting.read') && hasPermission('inventory.read') && hasPermission('assemblies.read') && (
              <Link className="mr-3 text-sm font-semibold text-accent hover:underline" to={'/manufacturing/history-flow?search=' + encodeURIComponent(m.code)}>Production history →</Link>
            )}
            {/* Grouped action toolbar */}
      <section className="rounded-md border border-steel-line bg-white p-4 space-y-3">
        <div className="grid gap-3 md:grid-cols-5">
          {hasPermission('cutting.create') && m.cutting_eligible && (
            <div className="space-y-1.5">
              <div className="text-[10px] font-bold uppercase tracking-wider text-ink-muted">Start Cutting</div>
              <Link
                to={`/manufacturing/cutting/new?itemId=${encodeURIComponent(m.id)}`}
                className="inline-flex rounded bg-accent px-3 py-1.5 text-xs font-semibold text-white hover:opacity-90"
              >
                Start Cutting
              </Link>
            </div>
          )}

          <div className="space-y-1.5 md:col-span-2">
            <div className="text-[10px] font-bold uppercase tracking-wider text-ink-muted">Stock Actions</div>
            <div className="flex flex-wrap gap-1.5">
              {canReserve && (
                <button
                  type="button"
                  disabled={Boolean(reserveDisabledReason)}
                  title={reserveDisabledReason ?? 'Reserve stock for a production job'}
                  onClick={() => openAction('reserve')}
                  className="rounded bg-navy px-2.5 py-1 text-xs font-semibold text-white hover:bg-navy-hover disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Reserve
                </button>
              )}
              {canIssue && (
                <button
                  type="button"
                  disabled={Boolean(issueDisabledReason)}
                  title={issueDisabledReason ?? 'Issue stock to shop floor'}
                  onClick={() => openAction('issue')}
                  className="rounded border border-navy bg-white px-2.5 py-1 text-xs font-semibold text-navy hover:bg-steel disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Issue
                </button>
              )}
              {canReturn && issNum > 0 && (
                <button
                  type="button"
                  onClick={() => openAction('return')}
                  className="rounded border border-steel-strong bg-white px-2.5 py-1 text-xs font-semibold text-navy hover:bg-steel"
                >
                  Return
                </button>
              )}
              {canTransfer && availNum > 0 && (
                <button
                  type="button"
                  onClick={() => openAction('transfer')}
                  className="rounded border border-steel-strong bg-white px-2.5 py-1 text-xs font-semibold text-navy hover:bg-steel"
                >
                  Transfer
                </button>
              )}
              {canScrap && availNum > 0 && (
                <button
                  type="button"
                  onClick={() => openAction('scrap')}
                  className="rounded border border-status-err/50 bg-white px-2.5 py-1 text-xs font-semibold text-[#8f1d1d] hover:bg-[#fde8e8]"
                >
                  Scrap
                </button>
              )}
            </div>
          </div>

          {canInspect && (
            <div className="space-y-1.5">
              <div className="text-[10px] font-bold uppercase tracking-wider text-ink-muted">Quality</div>
              <button
                type="button"
                onClick={() => openAction('inspect')}
                className="rounded border border-[#10b981] bg-[#ecfdf5] px-2.5 py-1 text-xs font-semibold text-[#065f46] hover:bg-[#d1fae5]"
              >
                Record QC
              </button>
            </div>
          )}

          <div className="space-y-1.5">
            <div className="text-[10px] font-bold uppercase tracking-wider text-ink-muted">Traceability & ID</div>
            <div className="flex flex-wrap gap-1.5">
              {hasPermission('traceability.read') && (
                <Link
                  to={`/traceability?rootType=MATERIAL_ITEM&rootId=${encodeURIComponent(m.id)}`}
                  className="rounded border border-steel-strong bg-white px-2 py-1 text-[11px] font-semibold text-navy hover:bg-steel"
                >
                  Genealogy
                </Link>
              )}
              {hasPermission('recall.analyse') && (
                <Link
                  to={`/traceability/recall?sourceType=MATERIAL_ITEM&sourceId=${encodeURIComponent(m.id)}`}
                  className="rounded border border-status-err/40 bg-white px-2 py-1 text-[11px] font-semibold text-[#8f1d1d] hover:bg-[#fff5f5]"
                >
                  Impact
                </Link>
              )}
              {hasPermission('identifiers.read') && (
                <Link
                  to={`/identify/codes?targetType=MATERIAL_ITEM&targetId=${encodeURIComponent(m.id)}`}
                  className="rounded border border-steel-strong bg-white px-2 py-1 text-[11px] font-semibold text-navy hover:bg-steel"
                >
                  QR / DM
                </Link>
              )}
              {hasPermission('labels.print') && (
                <Link
                  to={`/identify/bulk?itemIds=${encodeURIComponent(m.id)}`}
                  className="rounded border border-steel-strong bg-white px-2 py-1 text-[11px] font-semibold text-navy hover:bg-steel"
                >
                  Label
                </Link>
              )}
              {hasPermission('scans.perform') && (
                <Link
                  to="/identify/scan"
                  className="rounded border border-steel-strong bg-white px-2 py-1 text-[11px] font-semibold text-navy hover:bg-steel"
                >
                  Scan
                </Link>
              )}
            </div>
          </div>
        </div>
        {(reserveDisabledReason || issueDisabledReason) && (
          <p className="text-[11px] text-ink-muted">
            {reserveDisabledReason ?? issueDisabledReason}
          </p>
        )}
      </section>

      {/* Action confirmation panel with before-and-after balances */}
      {activeAction && (
        <section className="rounded-md border border-[#10b981] bg-[#f8fafc] p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold uppercase tracking-wide text-navy">
              Confirm {activeAction} — {m.code} ({m.grade_name})
            </h2>
            <button type="button" onClick={() => setActiveAction(null)} className="text-xs text-ink-muted hover:underline">
              Cancel
            </button>
          </div>

          <div className="grid gap-3 rounded bg-white p-3 text-xs border border-steel-line sm:grid-cols-3">
            <div><span className="text-ink-muted">Current Location:</span> <strong className="font-mono">{m.warehouse_name} / {m.storage_location_code}</strong></div>
            <div><span className="text-ink-muted">Current Balances:</span> <strong className="font-mono">Avail {formatNumber(m.available_qty)} · Res {formatNumber(m.reserved_qty)} · Iss {formatNumber(m.issued_qty)} {m.unit}</strong></div>
            {proj && (
              <div><span className="text-ink-muted">After Action:</span> <strong className="font-mono text-[#065f46]">Avail {formatNumber(String(proj.avail))} · Res {formatNumber(String(proj.res))} · Iss {formatNumber(String(proj.iss))} {m.unit}</strong></div>
            )}
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 text-xs">
            {activeAction !== 'inspect' && (
              <label>
                <span className="font-medium text-ink">Quantity ({m.unit}) *</span>
                <input
                  type="number"
                  step="any"
                  min="0"
                  disabled={m.tracking_mode === 'SERIALIZED'}
                  value={qty}
                  onChange={(e) => setQty(e.target.value)}
                  className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm disabled:bg-steel-bg"
                />
              </label>
            )}

            {(activeAction === 'reserve' || activeAction === 'issue' || activeAction === 'transfer' || activeAction === 'scrap') && (h?.location_balances ?? []).length > 1 && (
              <label>
                <span className="font-medium text-ink">Source Location</span>
                <select value={sourceLocId} onChange={(e) => setSourceLocId(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                  {(h?.location_balances ?? []).map((b) => (
                    <option key={b.storage_location_id} value={b.storage_location_id}>
                      {b.storage_location_code} (Avail {formatNumber(b.available_qty)} / Res {formatNumber(b.reserved_qty)})
                    </option>
                  ))}
                </select>
              </label>
            )}

            {(activeAction === 'reserve' || activeAction === 'issue') && (
              <label>
                <span className="font-medium text-ink">Production / Job Reference *</span>
                <input value={prodRef} onChange={(e) => setProdRef(e.target.value)} placeholder="WO-2026-001" className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
              </label>
            )}

            {activeAction === 'reserve' && (
              <label>
                <span className="font-medium text-ink">Expiry (optional)</span>
                <input type="datetime-local" value={expiresAt} onChange={(e) => setExpiresAt(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
              </label>
            )}

            {activeAction === 'issue' && (
              <>
                <label>
                  <span className="font-medium text-ink">Fulfill Reservation (optional)</span>
                  <select value={reservationId} onChange={(e) => setReservationId(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                    <option value="">Direct from available stock</option>
                    {(h?.reservations ?? [])
                      .filter((r) => r.status === 'ACTIVE' || r.status === 'PARTIALLY_FULFILLED')
                      .map((r) => (
                        <option key={r.id} value={r.id}>{r.code} ({formatNumber(r.remaining_qty)} {r.unit} · {r.production_ref})</option>
                      ))}
                  </select>
                </label>
                <label>
                  <span className="font-medium text-ink">Recipient Name *</span>
                  <input value={recipient} onChange={(e) => setRecipient(e.target.value)} placeholder="Operator / Supervisor" className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
                </label>
                <label>
                  <span className="font-medium text-ink">Department / Machine</span>
                  <input value={department} onChange={(e) => setDepartment(e.target.value)} placeholder="Laser Bay 1" className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
                </label>
              </>
            )}

            {activeAction === 'return' && (
              <>
                <label>
                  <span className="font-medium text-ink">Original Issue *</span>
                  <select value={issueId} onChange={(e) => setIssueId(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                    <option value="">Select issue…</option>
                    {(h?.issues ?? [])
                      .filter((i) => i.status === 'OPEN' || i.status === 'PARTIALLY_RETURNED')
                      .map((i) => (
                        <option key={i.id} value={i.id}>{i.code} (Out: {formatNumber(i.outstanding_qty)} {i.unit})</option>
                      ))}
                  </select>
                </label>
                <label>
                  <span className="font-medium text-ink">Condition *</span>
                  <input value={condition} onChange={(e) => setCondition(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
                </label>
                <label className="flex items-center gap-2 pt-5">
                  <input type="checkbox" checked={requiresQc} onChange={(e) => setRequiresQc(e.target.checked)} />
                  <span>Requires re-inspection</span>
                </label>
              </>
            )}

            {(activeAction === 'transfer' || activeAction === 'return') && (
              <>
                <label>
                  <span className="font-medium text-ink">Destination Warehouse *</span>
                  <select value={dstWhId} onChange={(e) => { setDstWhId(e.target.value); setDstLocId(''); }} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                    <option value="">Select warehouse…</option>
                    {(whQ.data?.items ?? []).map((w) => (
                      <option key={w.id} value={w.id}>{w.name} ({w.code})</option>
                    ))}
                  </select>
                </label>
                <label>
                  <span className="font-medium text-ink">Destination Location *</span>
                  <select value={dstLocId} onChange={(e) => setDstLocId(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                    <option value="">Select rack / bin…</option>
                    {(locQ.data?.items ?? []).map((l) => (
                      <option key={l.id} value={l.id}>{l.code} — {l.name}</option>
                    ))}
                  </select>
                </label>
              </>
            )}

            {activeAction === 'scrap' && (
              <label>
                <span className="font-medium text-ink">Scrap Reason Code *</span>
                <select value={reasonCode} onChange={(e) => setReasonCode(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                  {['PHYSICAL_DAMAGE', 'CORROSION', 'QUALITY_REJECTION', 'MANUFACTURING_DEFECT', 'WRONG_DIMENSIONS', 'OTHER'].map((rc) => (
                    <option key={rc} value={rc}>{rc.replace(/_/g, ' ')}</option>
                  ))}
                </select>
              </label>
            )}

            {activeAction === 'inspect' && (
              <>
                <label>
                  <span className="font-medium text-ink">Inspection Type</span>
                  <select value={qcType} onChange={(e) => setQcType(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                    {['VISUAL', 'DIMENSIONAL', 'ULTRASONIC', 'MAGNETIC_PARTICLE', 'DYE_PENETRANT', 'HARDNESS', 'CHEMICAL_PMI', 'OTHER'].map((it) => (
                      <option key={it} value={it}>{it.replace(/_/g, ' ')}</option>
                    ))}
                  </select>
                </label>
                <label>
                  <span className="font-medium text-ink">Disposition Decision *</span>
                  <select value={qcDecision} onChange={(e) => setQcDecision(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                    {canApproveQC && <option value="PASS">PASS (Approve for production)</option>}
                    <option value="CONDITIONAL">CONDITIONAL</option>
                    {canRejectQC && (
                      <>
                        <option value="ON_HOLD">ON HOLD</option>
                        <option value="FAIL">FAIL</option>
                        <option value="REJECT">REJECT</option>
                      </>
                    )}
                  </select>
                </label>
              </>
            )}

            <label className="sm:col-span-2 lg:col-span-3">
              <span className="font-medium text-ink">
                {activeAction === 'reserve' || activeAction === 'issue' || activeAction === 'inspect' ? 'Remarks (optional)' : 'Reason / Remarks *'}
              </span>
              <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Document reason for audit history…" className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
            </label>
          </div>

          <button
            type="button"
            disabled={actionMutation.isPending}
            onClick={() => actionMutation.mutate()}
            className="rounded bg-navy px-5 py-2 text-xs font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
          >
            {actionMutation.isPending ? 'Submitting…' : `Confirm ${activeAction}`}
          </button>
        </section>
      )}

      {/* Tabs */}
      <nav aria-label="Material detail sections" className="flex flex-wrap gap-1 border-b border-steel-line">
        {(
          [
            ['overview', 'Overview', true],
            ['stock', 'Stock History', canHistory],
            ['quality', 'Quality History', canHistory],
            ['certificates', 'Certificates', canReadDocs],
            ['documents', 'Documents', canReadDocs],
            ['ncr', 'Non-Conformance', canReadNcr],
          ] as Array<[DetailTab, string, boolean]>
        )
          .filter(([, , show]) => show)
          .map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setActiveTab(id)}
              className={`border-b-2 px-3 py-2 text-xs font-semibold transition-colors ${
                activeTab === id
                  ? 'border-[#10b981] text-navy'
                  : 'border-transparent text-ink-muted hover:text-navy'
              }`}
            >
              {label}
            </button>
          ))}
      </nav>

      {/* Identity & specs + proportional SVG shape preview */}
      {activeTab === 'overview' && (
      <div className="grid gap-5 lg:grid-cols-3">
        <section className="rounded-md border border-steel-line bg-white p-5 lg:col-span-2">
          <h2 className="text-sm font-semibold text-navy">Identity &amp; Engineering Specs</h2>
          <dl className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3 text-sm">
            <div><dt className="text-xs text-ink-muted">Batch</dt><dd><Link to={`/inventory/batches/${m.batch_id}`} className="font-mono font-semibold text-accent hover:underline">{m.batch_code}</Link></dd></div>
            <div><dt className="text-xs text-ink-muted">Heat Number</dt><dd className="font-mono font-semibold">{m.heat_number}</dd></div>
            <div><dt className="text-xs text-ink-muted">Grade</dt><dd>{m.grade_name} ({m.grade_code})</dd></div>
            <div><dt className="text-xs text-ink-muted">Density Snapshot</dt><dd className="font-mono">{m.density_snapshot_kg_m3 ? `${m.density_snapshot_kg_m3} kg/m³` : '—'}</dd></div>
            <div><dt className="text-xs text-ink-muted">Shape / Mode</dt><dd>{m.shape_type.replace('_', ' ')} · {m.tracking_mode}</dd></div>
            <div><dt className="text-xs text-ink-muted">Area</dt><dd className="font-mono">{m.area_mm2 ? `${formatNumber(m.area_mm2)} mm²` : 'Unknown'} ({m.area_provenance ?? '—'})</dd></div>
            <div><dt className="text-xs text-ink-muted">Estimated Weight</dt><dd className="font-mono">{m.calculated_weight_kg ? `${formatNumber(m.calculated_weight_kg)} kg` : 'Unknown'}</dd></div>
            <div><dt className="text-xs text-ink-muted">Measured Weight</dt><dd className="font-mono">{m.measured_weight_kg ? `${formatNumber(m.measured_weight_kg)} kg` : '—'}</dd></div>
            <div><dt className="text-xs text-ink-muted">Primary Location</dt><dd className="font-mono">{m.warehouse_name ?? '—'} / {m.storage_location_code ?? '—'}</dd></div>
            <div><dt className="text-xs text-ink-muted">Received Date</dt><dd className="font-mono">{m.received_date}</dd></div>
            {canReadFinancial && (
              <>
                <div><dt className="text-xs text-ink-muted">Allocated Unit Cost</dt><dd className="font-mono">{formatINR(m.unit_cost)}</dd></div>
                <div><dt className="text-xs text-ink-muted">Allocated Total Cost</dt><dd className="font-mono font-semibold">{formatINR(m.total_cost)}</dd></div>
              </>
            )}
          </dl>
        </section>
        <ShapePreview
          shapeType={m.shape_type}
          geometryJson={m.geometry_json}
          lengthMm={m.length_mm}
          widthMm={m.width_mm}
          thicknessMm={m.thickness_mm}
          diameterMm={m.diameter_mm}
          innerDiameterMm={m.inner_diameter_mm}
          baseMm={m.base_mm}
          heightMm={m.height_mm}
          gradeName={m.grade_name}
          areaMm2={m.area_mm2}
          weightKg={m.calculated_weight_kg}
        />
      </div>
      )}

      {/* Stock buckets */}
      {activeTab === 'overview' && (
      <section className="rounded-md border border-steel-line bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-navy">Conserved Stock Buckets ({m.unit})</h2>
          <div className="flex flex-wrap items-center gap-3 text-xs">
            {m.source_cutting_op_id && m.source_cutting_op_code && (
              <span>
                Produced by:{' '}
                <Link to={`/manufacturing/cutting/${m.source_cutting_op_id}`} className="font-mono font-semibold text-accent hover:underline">
                  {m.source_cutting_op_code}
                </Link>
              </span>
            )}
            {m.consuming_cutting_op_id && m.consuming_cutting_op_code && (
              <span>
                Consumed by:{' '}
                <Link to={`/manufacturing/cutting/${m.consuming_cutting_op_id}`} className="font-mono font-semibold text-accent hover:underline">
                  {m.consuming_cutting_op_code}
                </Link>
              </span>
            )}
          </div>
        </div>
        <dl className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-5 lg:grid-cols-10 text-xs">
          {[['Original', m.original_qty], ['Available', m.available_qty], ['Reserved', m.reserved_qty], ['Issued', m.issued_qty], ['Quarantined', m.quarantined_qty ?? '0'], ['Rejected', m.rejected_qty ?? '0'], ['Installed', m.installed_qty], ['Removed', m.removed_qty], ['Scrapped', m.scrapped_qty], ['Consumed (Cut)', m.consumed_by_cutting_qty]].map(([label, val]) => (
            <div key={String(label)} className={`rounded p-2.5 ${label === 'Quarantined' && Number(val) > 0 ? 'bg-[#fffbeb] border border-[#f59e0b]/40' : label === 'Rejected' && Number(val) > 0 ? 'bg-[#fff5f5] border border-status-err/40' : label === 'Consumed (Cut)' && Number(val) > 0 ? 'bg-[#f1f5f9] border border-[#64748b]/40' : 'bg-steel-bg'}`}>
              <dt className="text-ink-muted">{label}</dt>
              <dd className="font-mono text-sm font-bold text-navy">{formatNumber(val)}</dd>
            </div>
          ))}
        </dl>
      </section>
      )}

      {/* Location balances */}
      {activeTab === 'overview' && h && h.location_balances.length > 0 && (
        <section className="overflow-x-auto rounded-md border border-steel-line bg-white">
          <h2 className="border-b border-steel-line px-4 py-3 text-sm font-semibold text-navy">
            Location-Level Balances
          </h2>
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                <th className="px-4 py-2">Warehouse</th>
                <th className="px-4 py-2">Location</th>
                <th className="px-4 py-2">Available</th>
                <th className="px-4 py-2">Reserved</th>
              </tr>
            </thead>
            <tbody>
              {h.location_balances.map((lb) => (
                <tr key={lb.id} className="border-b border-steel-bg">
                  <td className="px-4 py-2">{lb.warehouse_name}</td>
                  <td className="px-4 py-2 font-mono font-semibold">{lb.storage_location_code}</td>
                  <td className="px-4 py-2 font-mono">{formatNumber(lb.available_qty)} {lb.unit}</td>
                  <td className="px-4 py-2 font-mono">{formatNumber(lb.reserved_qty)} {lb.unit}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {/* History timeline & reversals */}
      {(activeTab === 'stock' || activeTab === 'quality') && historyQ.isError && (
        <div role="alert" className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-xs text-[#8f1d1d]">
          Unable to load stock and quality history.
        </div>
      )}
      {(activeTab === 'stock' || activeTab === 'quality') && h && (
        <div className="grid gap-4 lg:grid-cols-2">
          {activeTab === 'stock' && (
          <section className="overflow-x-auto rounded-md border border-steel-line bg-white">
            <h2 className="border-b border-steel-line px-4 py-3 text-sm font-semibold text-navy">
              Reservations &amp; Issues
            </h2>
            <div className="divide-y divide-steel-bg text-xs">
              {h.reservations.map((r) => (
                <div key={r.id} className="flex items-center justify-between gap-2 px-4 py-2.5">
                  <div>
                    <span className="font-mono font-semibold">{r.code}</span> · {formatNumber(r.remaining_qty)}/{formatNumber(r.quantity)} {r.unit} · {r.production_ref}
                    <div className="text-[11px] text-ink-muted">{r.status}</div>
                  </div>
                  <div className="flex gap-2">
                    {canRelease && (r.status === 'ACTIVE' || r.status === 'PARTIALLY_FULFILLED') && (
                      <button
                        type="button"
                        disabled={releaseQuickMutation.isPending || reverseMutation.isPending}
                        onClick={() =>
                          setPromptState({
                            kind: 'release',
                            id: r.id,
                            version: r.version,
                            qty: r.remaining_qty,
                            idempotencyKey: makeIdempotencyKey('rel'),
                            error: null,
                          })
                        }
                        className="text-accent hover:underline disabled:opacity-40"
                      >
                        Release
                      </button>
                    )}
                    {canReverse && r.status === 'ACTIVE' && r.remaining_qty === r.quantity && (
                      <button
                        type="button"
                        disabled={releaseQuickMutation.isPending || reverseMutation.isPending}
                        onClick={() =>
                          setPromptState({
                            kind: 'reverse',
                            targetType: 'RESERVATION',
                            targetId: r.id,
                            idempotencyKey: makeIdempotencyKey('rev'),
                            error: null,
                          })
                        }
                        className="text-[#8f1d1d] hover:underline disabled:opacity-40"
                      >
                        Reverse
                      </button>
                    )}
                  </div>
                </div>
              ))}
              {h.issues.map((i) => (
                <div key={i.id} className="flex items-center justify-between gap-2 px-4 py-2.5">
                  <div>
                    <span className="font-mono font-semibold">{i.code}</span> · {formatNumber(i.quantity)} {i.unit} to {i.recipient_name} ({i.production_ref})
                    <div className="text-[11px] text-ink-muted">{i.status} · Returned: {formatNumber(i.returned_qty)}</div>
                  </div>
                  {canReverse && i.status === 'OPEN' && Number(i.returned_qty) === 0 && (
                    <button
                      type="button"
                      disabled={reverseMutation.isPending}
                      onClick={() =>
                        setPromptState({
                          kind: 'reverse',
                          targetType: 'ISSUE',
                          targetId: i.id,
                          idempotencyKey: makeIdempotencyKey('rev'),
                          error: null,
                        })
                      }
                      className="text-[#8f1d1d] hover:underline disabled:opacity-40"
                    >
                      Reverse
                    </button>
                  )}
                </div>
              ))}
              {h.reservations.length === 0 && h.issues.length === 0 && (
                <p className="px-4 py-4 text-ink-muted">No reservations or issues yet.</p>
              )}
            </div>
          </section>
          )}

          {activeTab === 'quality' && (
          <section className="overflow-x-auto rounded-md border border-steel-line bg-white lg:col-span-2">
            <h2 className="border-b border-steel-line px-4 py-3 text-sm font-semibold text-navy">
              Quality Inspections (Append-Only)
            </h2>
            <div className="divide-y divide-steel-bg text-xs">
              {h.inspections.length === 0 ? (
                <p className="px-4 py-4 text-ink-muted">No inspections recorded yet.</p>
              ) : h.inspections.map((ins) => (
                <div key={ins.id} className="px-4 py-2.5">
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-semibold">{ins.code} · {ins.inspection_type}</span>
                    <StatusBadge tone={ins.result === 'PASS' ? 'ok' : ins.result === 'FAIL' ? 'err' : 'warn'}>{ins.result}</StatusBadge>
                  </div>
                  <div className="text-[11px] text-ink-muted">
                    {ins.batch_id ? 'Batch-level' : 'Item-level'} · {ins.inspector_name ?? 'Inspector'} · {ins.inspection_date}
                  </div>
                  {ins.remarks && <div className="mt-0.5 text-ink">{ins.remarks}</div>}
                </div>
              ))}
            </div>
          </section>
          )}

          {activeTab === 'stock' && (
          <section className="overflow-x-auto rounded-md border border-steel-line bg-white lg:col-span-2">
            <h2 className="border-b border-steel-line px-4 py-3 text-sm font-semibold text-navy">
              Immutable Stock Ledger Timeline
            </h2>
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                  <th className="px-3 py-2">Timestamp ({tz})</th>
                  <th className="px-3 py-2">Reason</th>
                  <th className="px-3 py-2">Bucket Transition</th>
                  <th className="px-3 py-2">Qty</th>
                  <th className="px-3 py-2">Actor</th>
                  <th className="px-3 py-2">Notes</th>
                </tr>
              </thead>
              <tbody>
                {h.ledger_entries.map((le) => (
                  <tr key={le.id} className="border-b border-steel-bg">
                    <td className="px-3 py-2 font-mono text-ink-muted">{formatDateTimeIST(le.created_at, tz)}</td>
                    <td className="px-3 py-2"><StatusBadge tone={le.reason === 'REVERSAL' ? 'warn' : le.reason === 'SCRAP' ? 'err' : 'neutral'}>{le.reason}</StatusBadge></td>
                    <td className="px-3 py-2 font-mono">{le.source_bucket} → {le.destination_bucket}</td>
                    <td className="px-3 py-2 font-mono font-semibold">{formatNumber(le.quantity)} {le.unit}</td>
                    <td className="px-3 py-2">{le.actor_name ?? 'System'}</td>
                    <td className="px-3 py-2 text-ink-muted">{le.notes ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
          )}
        </div>
      )}

      {(activeTab === 'certificates' || activeTab === 'documents') && (
        <section className="overflow-x-auto rounded-md border border-steel-line bg-white">
          <div className="border-b border-steel-line px-4 py-3 text-sm font-semibold text-navy">
            {activeTab === 'certificates' ? 'Linked & Inherited Batch Certificates' : 'Linked & Inherited Batch Documents'}
          </div>
          {docsQ.isLoading ? (
            <p className="p-4 text-xs text-ink-muted">Loading documents…</p>
          ) : docsQ.isError ? (
            <p role="alert" className="p-4 text-xs text-status-err">Unable to load linked documents.</p>
          ) : (
            (() => {
              const filtered = (docsQ.data ?? []).filter((d) =>
                activeTab === 'certificates'
                  ? CERT_TYPES_SET.has(d.document_type)
                  : !CERT_TYPES_SET.has(d.document_type),
              );
              if (filtered.length === 0) {
                return <p className="p-4 text-xs text-ink-muted">No {activeTab} linked to this material or its batch.</p>;
              }
              return (
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                      <th className="px-3 py-2">Code / Rev</th>
                      <th className="px-3 py-2">Type</th>
                      <th className="px-3 py-2">Source</th>
                      <th className="px-3 py-2">Status</th>
                      <th className="px-3 py-2">Download</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.map((doc) => (
                      <tr key={doc.id} className="border-b border-steel-bg">
                        <td className="px-3 py-2 font-mono font-semibold text-navy">{doc.code} v{doc.revision}</td>
                        <td className="px-3 py-2">{doc.document_type.replace(/_/g, ' ')}</td>
                        <td className="px-3 py-2">
                          <StatusBadge tone={doc.source === 'DIRECT' ? 'ok' : 'neutral'}>
                            {doc.source === 'DIRECT' ? 'Direct' : 'Inherited Batch'}
                          </StatusBadge>
                        </td>
                        <td className="px-3 py-2">{doc.verification_status.replace(/_/g, ' ')}</td>
                        <td className="px-3 py-2">
                          {canDownloadDocs ? (
                            <a href={documentDownloadUrl(doc.id)} className="font-semibold text-accent hover:underline">
                              Download
                            </a>
                          ) : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              );
            })()
          )}
        </section>
      )}

      {activeTab === 'ncr' && (
        <section className="overflow-x-auto rounded-md border border-steel-line bg-white">
          <div className="border-b border-steel-line px-4 py-3 text-sm font-semibold text-navy">
            Non-Conformance Reports
          </div>
          {ncrQ.isLoading ? (
            <p className="p-4 text-xs text-ink-muted">Loading NCRs…</p>
          ) : ncrQ.isError ? (
            <p role="alert" className="p-4 text-xs text-status-err">Unable to load non-conformance reports.</p>
          ) : (ncrQ.data?.items ?? []).length === 0 ? (
            <p className="p-4 text-xs text-ink-muted">No non-conformance reports recorded for this material.</p>
          ) : (
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                  <th className="px-3 py-2">Code</th>
                  <th className="px-3 py-2">Category</th>
                  <th className="px-3 py-2">Severity</th>
                  <th className="px-3 py-2">Status</th>
                  <th className="px-3 py-2">Hold</th>
                </tr>
              </thead>
              <tbody>
                {(ncrQ.data?.items ?? []).map((n) => (
                  <tr key={n.id} className="border-b border-steel-bg">
                    <td className="px-3 py-2 font-mono font-semibold text-navy">{n.code}</td>
                    <td className="px-3 py-2">{n.problem_category}</td>
                    <td className="px-3 py-2">{n.severity}</td>
                    <td className="px-3 py-2">{n.status.replace(/_/g, ' ')}</td>
                    <td className="px-3 py-2">{n.blocks_production && !['RESOLVED', 'CLOSED'].includes(n.status) ? 'BLOCKED' : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}

      <Link to="/inventory" className="inline-block text-sm text-accent hover:underline">
        ← Back to Inventory
      </Link>

      {promptState && (
        <ReasonPromptModal
          title={
            promptState.kind === 'release'
              ? 'Release Reservation'
              : `Reverse ${promptState.targetType}`
          }
          description={
            promptState.kind === 'release'
              ? `Return ${formatNumber(promptState.qty)} back to available stock.`
              : 'Reversal creates an append-only compensating entry in the stock ledger.'
          }
          confirmLabel={promptState.kind === 'release' ? 'Release Reservation' : 'Confirm Reversal'}
          confirmVariant={promptState.kind === 'reverse' ? 'danger' : 'primary'}
          minLength={3}
          submitting={releaseQuickMutation.isPending || reverseMutation.isPending}
          error={promptState.error}
          onClose={() => setPromptState(null)}
          onConfirm={(val) => {
            if (promptState.kind === 'release') {
              releaseQuickMutation.mutate({
                id: promptState.id,
                version: promptState.version,
                qty: promptState.qty,
                reason: val,
                idempotencyKey: promptState.idempotencyKey,
              });
            } else {
              reverseMutation.mutate({
                targetType: promptState.targetType,
                targetId: promptState.targetId,
                reason: val,
                idempotencyKey: promptState.idempotencyKey,
              });
            }
          }}
        />
      )}
    </div>
  );
}
