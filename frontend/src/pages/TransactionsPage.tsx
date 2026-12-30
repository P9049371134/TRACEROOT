import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  fetchIssues,
  fetchReversals,
  fetchScrapRecords,
  fetchStockLedger,
  fetchTransfers,
} from '../api/inventoryOps';
import { PaginationBar } from '../components/PaginationBar';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatDateTimeIST, formatINR, formatNumber } from '../utils/format';

type Tab = 'ledger' | 'issues' | 'transfers' | 'scrap' | 'reversals';

export function TransactionsPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const tz = auth?.active_organization?.timezone ?? 'Asia/Kolkata';
  const canReadFinancial = hasPermission('financial.read');

  const [searchParams, setSearchParams] = useSearchParams();
  const initialTab = (searchParams.get('tab') as Tab | null) ?? 'ledger';
  const [tab, setTab] = useState<Tab>(
    ['ledger', 'issues', 'transfers', 'scrap', 'reversals'].includes(initialTab)
      ? initialTab
      : 'ledger',
  );
  useEffect(() => {
    const qp = searchParams.get('tab');
    if (qp && ['ledger', 'issues', 'transfers', 'scrap', 'reversals'].includes(qp)) {
      setTab(qp as Tab);
    }
  }, [searchParams]);
  const [search, setSearch] = useState('');
  const [reason, setReason] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [page, setPage] = useState(1);

  const ledgerQ = useQuery({
    queryKey: ['tx-ledger', orgId, search, reason, dateFrom, dateTo, page],
    queryFn: () => fetchStockLedger({ search, reason, dateFrom, dateTo, page }),
    enabled: tab === 'ledger',
  });
  const issuesQ = useQuery({
    queryKey: ['tx-issues', orgId, search, page],
    queryFn: () => fetchIssues({ search, page }),
    enabled: tab === 'issues',
  });
  const transfersQ = useQuery({
    queryKey: ['tx-transfers', orgId, search, page],
    queryFn: () => fetchTransfers({ search, page }),
    enabled: tab === 'transfers',
  });
  const scrapQ = useQuery({
    queryKey: ['tx-scrap', orgId, page],
    queryFn: () => fetchScrapRecords({ page }),
    enabled: tab === 'scrap',
  });
  const reversalsQ = useQuery({
    queryKey: ['tx-reversals', orgId, page],
    queryFn: () => fetchReversals({ page }),
    enabled: tab === 'reversals',
  });
  const activeQ =
    tab === 'ledger'
      ? ledgerQ
      : tab === 'issues'
        ? issuesQ
        : tab === 'transfers'
          ? transfersQ
          : tab === 'scrap'
            ? scrapQ
            : reversalsQ;

  const tabs: Array<{ id: Tab; label: string }> = [
    { id: 'ledger', label: 'Stock Ledger' },
    { id: 'issues', label: 'Issues' },
    { id: 'transfers', label: 'Location Transfers' },
    { id: 'scrap', label: 'Manual Scrap' },
    { id: 'reversals', label: 'Reversals' },
  ];

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-navy">Inventory Transactions &amp; Ledger</h1>
        <p className="mt-0.5 text-sm text-ink-muted">
          Immutable double-entry stock ledger, shop-floor issues, location transfers, manual scrap, and compensating reversals.
        </p>
      </div>

      <div className="flex flex-wrap gap-1 border-b border-steel-line">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => {
              setTab(t.id);
              setPage(1);
              setSearchParams({ tab: t.id }, { replace: true });
            }}
            className={`border-b-2 px-4 py-2 text-sm font-semibold transition-colors ${
              tab === t.id
                ? 'border-[#10b981] text-navy'
                : 'border-transparent text-ink-muted hover:text-navy'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {(tab === 'ledger' || tab === 'issues' || tab === 'transfers') && (
        <div className="flex flex-wrap items-center gap-3 rounded-md border border-steel-line bg-white p-3">
          <input
            placeholder="Search material ID, batch, ref, or notes…"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            className="w-full max-w-xs rounded border border-steel-strong px-3 py-1.5 text-sm"
          />
          {tab === 'ledger' && (
            <>
              <select
                value={reason}
                onChange={(e) => {
                  setReason(e.target.value);
                  setPage(1);
                }}
                className="rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
              >
                <option value="">All movement types</option>
                {['RECEIPT', 'RESERVATION', 'RESERVATION_RELEASE', 'ISSUE', 'RETURN', 'SCRAP', 'REVERSAL'].map((r) => (
                  <option key={r} value={r}>{r.replace('_', ' ')}</option>
                ))}
              </select>
              <input type="date" aria-label="From date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="rounded border border-steel-strong px-2.5 py-1.5 text-xs" />
              <input type="date" aria-label="To date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="rounded border border-steel-strong px-2.5 py-1.5 text-xs" />
            </>
          )}
        </div>
      )}

      {activeQ.isError && (
        <div role="alert" className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-xs text-[#8f1d1d]">
          Unable to load {tab} records.
        </div>
      )}

      <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
        {tab === 'ledger' && (
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                <th className="px-3 py-2.5">Timestamp ({tz})</th>
                <th className="px-3 py-2.5">Material</th>
                <th className="px-3 py-2.5">Reason</th>
                <th className="px-3 py-2.5">From → To</th>
                <th className="px-3 py-2.5">Qty</th>
                <th className="px-3 py-2.5">Actor</th>
                <th className="px-3 py-2.5">Notes</th>
              </tr>
            </thead>
            <tbody>
              {(ledgerQ.data?.items ?? []).length === 0 ? (
                <tr><td colSpan={7} className="px-4 py-6 text-ink-muted">{ledgerQ.isLoading ? 'Loading ledger…' : 'No stock ledger movements found.'}</td></tr>
              ) : (ledgerQ.data?.items ?? []).map((e) => (
                <tr key={e.id} className="border-b border-steel-bg">
                  <td className="px-3 py-2 font-mono text-ink-muted">{formatDateTimeIST(e.created_at, tz)}</td>
                  <td className="px-3 py-2 font-mono font-semibold"><Link to={`/inventory/items/${e.material_item_id}`} className="text-accent hover:underline">{e.material_code}</Link></td>
                  <td className="px-3 py-2"><StatusBadge tone={e.reason === 'REVERSAL' ? 'warn' : e.reason === 'SCRAP' ? 'err' : 'neutral'}>{e.reason}</StatusBadge></td>
                  <td className="px-3 py-2 font-mono">{e.source_bucket} → {e.destination_bucket}</td>
                  <td className="px-3 py-2 font-mono font-semibold">{formatNumber(e.quantity)} {e.unit}</td>
                  <td className="px-3 py-2">{e.actor_name ?? 'System'}</td>
                  <td className="px-3 py-2 text-ink-muted">{e.notes ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {tab === 'issues' && (
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                <th className="px-3 py-2.5">Issue ID</th>
                <th className="px-3 py-2.5">Material</th>
                <th className="px-3 py-2.5">Job Ref</th>
                <th className="px-3 py-2.5">Recipient</th>
                <th className="px-3 py-2.5">Issued / Returned</th>
                <th className="px-3 py-2.5">Date</th>
                <th className="px-3 py-2.5">Status</th>
              </tr>
            </thead>
            <tbody>
              {(issuesQ.data?.items ?? []).length === 0 ? (
                <tr><td colSpan={7} className="px-4 py-6 text-ink-muted">{issuesQ.isLoading ? 'Loading issues…' : 'No material issues recorded.'}</td></tr>
              ) : (issuesQ.data?.items ?? []).map((i) => (
                <tr key={i.id} className="border-b border-steel-bg">
                  <td className="px-3 py-2 font-mono font-semibold text-navy">{i.code}</td>
                  <td className="px-3 py-2 font-mono"><Link to={`/inventory/items/${i.material_item_id}`} className="text-accent hover:underline">{i.material_code}</Link></td>
                  <td className="px-3 py-2">{i.production_ref}</td>
                  <td className="px-3 py-2">{i.recipient_name}</td>
                  <td className="px-3 py-2 font-mono">{formatNumber(i.quantity)} / {formatNumber(i.returned_qty)} {i.unit}</td>
                  <td className="px-3 py-2 font-mono">{i.issue_date}</td>
                  <td className="px-3 py-2"><StatusBadge tone={i.status === 'REVERSED' ? 'warn' : 'neutral'}>{i.status}</StatusBadge></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {tab === 'transfers' && (
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                <th className="px-3 py-2.5">Transfer ID</th>
                <th className="px-3 py-2.5">Material</th>
                <th className="px-3 py-2.5">From Location</th>
                <th className="px-3 py-2.5">To Location</th>
                <th className="px-3 py-2.5">Qty</th>
                <th className="px-3 py-2.5">Reason</th>
                <th className="px-3 py-2.5">Status</th>
              </tr>
            </thead>
            <tbody>
              {(transfersQ.data?.items ?? []).length === 0 ? (
                <tr><td colSpan={7} className="px-4 py-6 text-ink-muted">{transfersQ.isLoading ? 'Loading transfers…' : 'No warehouse transfers recorded.'}</td></tr>
              ) : (transfersQ.data?.items ?? []).map((t) => (
                <tr key={t.id} className="border-b border-steel-bg">
                  <td className="px-3 py-2 font-mono font-semibold text-navy">{t.code}</td>
                  <td className="px-3 py-2 font-mono"><Link to={`/inventory/items/${t.material_item_id}`} className="text-accent hover:underline">{t.material_code}</Link></td>
                  <td className="px-3 py-2 font-mono">{t.source_location_code}</td>
                  <td className="px-3 py-2 font-mono">{t.destination_location_code}</td>
                  <td className="px-3 py-2 font-mono">{formatNumber(t.quantity)} {t.unit}</td>
                  <td className="px-3 py-2 text-ink-muted">{t.reason}</td>
                  <td className="px-3 py-2"><StatusBadge tone={t.status === 'REVERSED' ? 'warn' : 'ok'}>{t.status}</StatusBadge></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {tab === 'scrap' && (
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                <th className="px-3 py-2.5">Scrap ID</th>
                <th className="px-3 py-2.5">Material</th>
                <th className="px-3 py-2.5">Qty</th>
                <th className="px-3 py-2.5">Reason</th>
                <th className="px-3 py-2.5">Remarks</th>
                {canReadFinancial && <th className="px-3 py-2.5">Allocated Cost</th>}
              </tr>
            </thead>
            <tbody>
              {(scrapQ.data?.items ?? []).length === 0 ? (
                <tr><td colSpan={6} className="px-4 py-6 text-ink-muted">{scrapQ.isLoading ? 'Loading scrap records…' : 'No manual scrap records found.'}</td></tr>
              ) : (scrapQ.data?.items ?? []).map((s) => (
                <tr key={s.id} className="border-b border-steel-bg">
                  <td className="px-3 py-2 font-mono font-semibold text-navy">{s.code}</td>
                  <td className="px-3 py-2 font-mono"><Link to={`/inventory/items/${s.material_item_id}`} className="text-accent hover:underline">{s.material_code}</Link></td>
                  <td className="px-3 py-2 font-mono">{formatNumber(s.quantity)} {s.unit}</td>
                  <td className="px-3 py-2"><StatusBadge tone="err">{s.reason_code.replace('_', ' ')}</StatusBadge></td>
                  <td className="px-3 py-2 text-ink-muted">{s.remarks}</td>
                  {canReadFinancial && <td className="px-3 py-2 font-mono">{formatINR(s.allocated_cost_inr)}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {tab === 'reversals' && (
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                <th className="px-3 py-2.5">Reversal ID</th>
                <th className="px-3 py-2.5">Target Type</th>
                <th className="px-3 py-2.5">Reason</th>
                <th className="px-3 py-2.5">Reversed By</th>
                <th className="px-3 py-2.5">Timestamp ({tz})</th>
                {canReadFinancial && <th className="px-3 py-2.5">Restored Cost</th>}
              </tr>
            </thead>
            <tbody>
              {(reversalsQ.data?.items ?? []).length === 0 ? (
                <tr><td colSpan={6} className="px-4 py-6 text-ink-muted">{reversalsQ.isLoading ? 'Loading reversals…' : 'No compensating reversals recorded.'}</td></tr>
              ) : (reversalsQ.data?.items ?? []).map((rv) => (
                <tr key={rv.id} className="border-b border-steel-bg">
                  <td className="px-3 py-2 font-mono font-semibold text-navy">{rv.code}</td>
                  <td className="px-3 py-2"><StatusBadge tone="warn">{rv.target_type}</StatusBadge></td>
                  <td className="px-3 py-2">{rv.reason}</td>
                  <td className="px-3 py-2">{rv.reversed_by_name ?? '—'}</td>
                  <td className="px-3 py-2 font-mono text-ink-muted">{formatDateTimeIST(rv.reversed_at, tz)}</td>
                  {canReadFinancial && <td className="px-3 py-2 font-mono">{formatINR(rv.restored_cost_inr)}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {activeQ.data && activeQ.data.total > 0 && (
          <PaginationBar
            page={page}
            pageSize={activeQ.data.page_size}
            total={activeQ.data.total}
            onPageChange={setPage}
            disabled={activeQ.isFetching}
          />
        )}
      </div>
    </div>
  );
}
