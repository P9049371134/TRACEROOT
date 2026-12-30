import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  expireReservations,
  fetchReservations,
  makeIdempotencyKey,
  releaseReservation,
} from '../api/inventoryOps';
import { PaginationBar } from '../components/PaginationBar';
import { StatusBadge, type BadgeTone } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type { ReservationDTO } from '../types/inventoryOps';
import { formatIndianDate } from '../utils/factoryDate';
import { formatNumber } from '../utils/format';

function resTone(status: string): BadgeTone {
  if (status === 'ACTIVE' || status === 'PARTIALLY_FULFILLED') return 'ok';
  if (status === 'EXPIRED' || status === 'CANCELLED') return 'err';
  return 'neutral';
}

export function ReservationsPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();

  const [search, setSearch] = useState('');
  const [status, setStatus] = useState('');
  const [page, setPage] = useState(1);
  const [message, setMessage] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [releaseTarget, setReleaseTarget] = useState<ReservationDTO | null>(null);
  const [releaseQty, setReleaseQty] = useState('');
  const [releaseReason, setReleaseReason] = useState('');

  const query = useQuery({
    queryKey: ['reservations', orgId, search, status, page],
    queryFn: () => fetchReservations({ search, status, page }),
  });

  const invalidate = async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ['reservations', orgId] }),
      qc.invalidateQueries({ queryKey: ['inventory', orgId] }),
      qc.invalidateQueries({ queryKey: ['dashboard', orgId] }),
      qc.invalidateQueries({ queryKey: ['reconciliation', orgId] }),
      qc.invalidateQueries({ queryKey: ['tx-ledger', orgId] }),
    ]);
  };

  const expireMutation = useMutation({
    mutationFn: () => expireReservations(),
    onSuccess: async (res) => {
      setErrorMsg(null);
      setMessage(
        res.expired_count === 0
          ? 'No overdue reservations found.'
          : `Released ${res.expired_count} expired reservation(s): ${res.expired_reservation_codes.join(', ')}.`,
      );
      await invalidate();
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : 'Expiry sweep failed.'),
  });

  const releaseMutation = useMutation({
    mutationFn: (r: ReservationDTO) =>
      releaseReservation(r.id, {
        quantity: releaseQty.trim() || undefined,
        reason: releaseReason.trim(),
        expected_version: r.version,
        idempotency_key: makeIdempotencyKey('rel'),
      }),
    onSuccess: async (updated) => {
      setErrorMsg(null);
      setMessage(`Reservation ${updated.code} updated (${updated.status}).`);
      setReleaseTarget(null);
      setReleaseQty('');
      setReleaseReason('');
      await invalidate();
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : 'Release failed.'),
  });

  const canRelease = hasPermission('inventory.release');

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy">Material Reservations</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Job-level stock reservations with partial release and auditable expiry control.
          </p>
        </div>
        {canRelease && (
          <button
            type="button"
            disabled={expireMutation.isPending}
            onClick={() => expireMutation.mutate()}
            className="rounded border border-steel-strong bg-white px-3.5 py-2 text-xs font-semibold text-navy hover:bg-steel disabled:opacity-50"
          >
            {expireMutation.isPending ? 'Checking expiry…' : 'Process Expired Reservations'}
          </button>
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

      {message && (
        <div className="rounded border border-[#10b981]/40 bg-[#ecfdf5] px-4 py-2.5 text-sm text-[#065f46]">
          {message}
        </div>
      )}
      {errorMsg && (
        <div className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2.5 text-sm text-[#8f1d1d]">
          {errorMsg}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-3 rounded-md border border-steel-line bg-white p-3">
        <input
          placeholder="Search reservation, material ID, or job ref…"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(1);
          }}
          className="w-full max-w-xs rounded border border-steel-strong px-3 py-1.5 text-sm"
        />
        <select
          value={status}
          onChange={(e) => {
            setStatus(e.target.value);
            setPage(1);
          }}
          className="rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
        >
          <option value="">All statuses</option>
          {['ACTIVE', 'PARTIALLY_FULFILLED', 'FULFILLED', 'RELEASED', 'EXPIRED', 'CANCELLED'].map(
            (s) => (
              <option key={s} value={s}>
                {s.replace('_', ' ')}
              </option>
            ),
          )}
        </select>
      </div>

      {releaseTarget && (
        <section className="rounded-md border border-[#10b981] bg-[#f8fafc] p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-navy">
              Release Reservation {releaseTarget.code} ({releaseTarget.material_code})
            </h2>
            <button
              type="button"
              onClick={() => setReleaseTarget(null)}
              className="text-xs text-ink-muted hover:underline"
            >
              Cancel
            </button>
          </div>
          <p className="text-xs text-ink-muted">
            Remaining reserved: <strong>{formatNumber(releaseTarget.remaining_qty)} {releaseTarget.unit}</strong>. Leave quantity blank to release the full remaining balance.
          </p>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-xs">
              <span className="font-medium text-ink">Release Quantity ({releaseTarget.unit})</span>
              <input
                type="number"
                step="any"
                min="0"
                placeholder={releaseTarget.remaining_qty}
                value={releaseQty}
                onChange={(e) => setReleaseQty(e.target.value)}
                className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm"
              />
            </label>
            <label className="text-xs">
              <span className="font-medium text-ink">Reason *</span>
              <input
                required
                placeholder="Order cancelled or reduced…"
                value={releaseReason}
                onChange={(e) => setReleaseReason(e.target.value)}
                className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm"
              />
            </label>
          </div>
          <button
            type="button"
            disabled={!releaseReason.trim() || releaseMutation.isPending}
            onClick={() => releaseMutation.mutate(releaseTarget)}
            className="rounded bg-navy px-4 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
          >
            {releaseMutation.isPending ? 'Releasing…' : 'Confirm Release'}
          </button>
        </section>
      )}

      <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
        {query.isLoading ? (
          <p className="p-4 text-sm text-ink-muted">Loading reservations…</p>
        ) : query.isError ? (
          <p role="alert" className="p-4 text-sm text-status-err">Unable to load material reservations.</p>
        ) : (query.data?.items ?? []).length === 0 ? (
          <p className="p-6 text-sm text-ink-muted">
            No reservations recorded yet. Open any{' '}
            <Link to="/inventory" className="font-semibold text-accent hover:underline">
              material item
            </Link>{' '}
            to reserve stock for a job.
          </p>
        ) : (
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-steel-line bg-steel uppercase tracking-wide text-[#3a4558]">
                <th className="px-3 py-2.5">Reservation</th>
                <th className="px-3 py-2.5">Material</th>
                <th className="px-3 py-2.5">Job Ref</th>
                <th className="px-3 py-2.5">Location</th>
                <th className="px-3 py-2.5">Remaining / Qty</th>
                <th className="px-3 py-2.5">Expires</th>
                <th className="px-3 py-2.5">Status</th>
                <th className="px-3 py-2.5">Action</th>
              </tr>
            </thead>
            <tbody>
              {(query.data?.items ?? []).map((r) => (
                <tr key={r.id} className="border-b border-steel-bg hover:bg-[#fafbfc]">
                  <td className="px-3 py-2.5 font-mono font-semibold text-navy">{r.code}</td>
                  <td className="px-3 py-2.5 font-mono">
                    <Link to={`/inventory/items/${r.material_item_id}`} className="text-accent hover:underline">
                      {r.material_code}
                    </Link>
                  </td>
                  <td className="px-3 py-2.5 font-medium">{r.production_ref}</td>
                  <td className="px-3 py-2.5 font-mono">{r.source_location_code ?? '—'}</td>
                  <td className="px-3 py-2.5 font-mono">
                    {formatNumber(r.remaining_qty)} / {formatNumber(r.quantity)} {r.unit}
                  </td>
                  <td className="px-3 py-2.5 font-mono text-ink-muted">
                    {r.expires_at ? formatIndianDate(r.expires_at) : '—'}
                  </td>
                  <td className="px-3 py-2.5">
                    <StatusBadge tone={resTone(r.status)}>{r.status}</StatusBadge>
                  </td>
                  <td className="px-3 py-2.5">
                    {canRelease && (r.status === 'ACTIVE' || r.status === 'PARTIALLY_FULFILLED') ? (
                      <button
                        type="button"
                        onClick={() => {
                          setReleaseTarget(r);
                          setReleaseQty(r.remaining_qty);
                          setReleaseReason('');
                        }}
                        className="font-semibold text-accent hover:underline"
                      >
                        Release
                      </button>
                    ) : (
                      <span className="text-ink-muted">—</span>
                    )}
                  </td>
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
