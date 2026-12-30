import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Download } from 'lucide-react';
import { useState } from 'react';
import { listScanHistory, reviewScanEvent, scanHistoryExportUrl } from '../api/identifiers';
import { PaginationBar } from '../components/PaginationBar';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type { ScanEventDTO } from '../types/identifiers';
import { formatDateTimeIST } from '../utils/format';

export function ScanHistoryPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const tz = auth?.active_organization?.timezone ?? 'Asia/Kolkata';
  const canReview = hasPermission('scans.review');
  const qc = useQueryClient();

  const [resultFilter, setResultFilter] = useState('');
  const [anomaliesOnly, setAnomaliesOnly] = useState(false);
  const [page, setPage] = useState(1);
  const [reviewing, setReviewing] = useState<ScanEventDTO | null>(null);
  const [notes, setNotes] = useState('');
  const [feedback, setFeedback] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const histQ = useQuery({
    queryKey: ['scan-history', orgId, resultFilter, anomaliesOnly, page],
    queryFn: () =>
      listScanHistory({ scanResult: resultFilter, anomaliesOnly, page, pageSize: 25 }),
  });

  const reviewMut = useMutation({
    mutationFn: ({ id, text }: { id: string; text: string }) => reviewScanEvent(id, text),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['scan-history', orgId] });
      setReviewing(null);
      setNotes('');
      setErr(null);
      setFeedback('Review decision recorded in immutable audit history.');
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Unable to save review decision.'),
  });

  const rows = histQ.data?.items ?? [];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-navy">Scan History & Anomaly Log</h1>
          <p className="mt-0.5 text-xs text-ink-muted">
            Append-only log of internal and public identifier scans with duplicate/revoked/unknown
            anomaly flags. Review notes are stored as immutable audit entries.
          </p>
        </div>
        <a
          href={scanHistoryExportUrl()}
          className="inline-flex items-center gap-1.5 rounded border border-steel-strong bg-white px-3 py-1.5 text-xs font-semibold text-navy hover:bg-steel"
        >
          <Download className="h-3.5 w-3.5" />
          Export CSV
        </a>
      </div>

      {feedback && (
        <div className="rounded border border-emerald-300 bg-emerald-50 p-2.5 text-xs text-emerald-900">
          {feedback}
        </div>
      )}
      {err && (
        <div role="alert" className="rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900">
          {err}
        </div>
      )}
      {histQ.isError && (
        <div role="alert" className="rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900">
          Unable to load scan history.
        </div>
      )}

      <div className="flex flex-wrap items-center gap-3 text-xs">
        <select
          value={resultFilter}
          onChange={(e) => {
            setResultFilter(e.target.value);
            setPage(1);
          }}
          className="rounded border border-steel-strong bg-white px-2.5 py-1.5"
        >
          <option value="">All Results</option>
          <option value="VALID">Valid</option>
          <option value="REVOKED">Revoked</option>
          <option value="REPLACED">Replaced</option>
          <option value="UNKNOWN">Unknown</option>
        </select>
        <label className="inline-flex items-center gap-1.5">
          <input
            type="checkbox"
            checked={anomaliesOnly}
            onChange={(e) => {
              setAnomaliesOnly(e.target.checked);
              setPage(1);
            }}
          />
          <span>Anomalies only</span>
        </label>
      </div>

      <div className="overflow-x-auto rounded border border-steel-line bg-white">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-steel-line bg-steel/60 text-[11px] uppercase text-ink-muted">
            <tr>
              <th className="px-3 py-2">Timestamp ({tz})</th>
              <th className="px-3 py-2">Identifier / Target</th>
              <th className="px-3 py-2">Source</th>
              <th className="px-3 py-2">Result</th>
              <th className="px-3 py-2">Actor</th>
              <th className="px-3 py-2">Review</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-steel-line">
            {rows.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-3 py-6 text-center text-ink-muted">
                  {histQ.isLoading ? 'Loading scan events…' : 'No scan events recorded yet.'}
                </td>
              </tr>
            ) : (
              rows.map((ev) => (
                <tr key={ev.id} className={ev.is_anomaly_flagged ? 'bg-red-50/40' : ''}>
                  <td className="px-3 py-2 font-mono text-[11px]">{formatDateTimeIST(ev.scanned_at, tz)}</td>
                  <td className="px-3 py-2">
                    <div className="font-mono font-semibold text-navy">
                      {ev.target_display_code ?? ev.identifier_code ?? '—'}
                    </div>
                    {ev.is_public_scan && <span className="text-[10px] text-ink-muted">Public scan</span>}
                  </td>
                  <td className="px-3 py-2">{ev.scan_source}</td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap items-center gap-1">
                      <StatusBadge
                        tone={
                          ev.scan_result === 'VALID'
                            ? 'ok'
                            : ev.scan_result === 'REVOKED' || ev.scan_result === 'UNKNOWN'
                              ? 'err'
                              : 'warn'
                        }
                      >
                        {ev.scan_result}
                      </StatusBadge>
                      {ev.is_anomaly_flagged && <StatusBadge tone="err">Anomaly</StatusBadge>}
                    </div>
                  </td>
                  <td className="px-3 py-2">{ev.actor_name ?? 'Anonymous'}</td>
                  <td className="px-3 py-2">
                    {ev.review_notes ? (
                      <span className="text-[11px] text-ink">{ev.review_notes}</span>
                    ) : canReview && ev.is_anomaly_flagged ? (
                      <button
                        type="button"
                        onClick={() => {
                          setReviewing(ev);
                          setNotes('');
                        }}
                        className="rounded border border-navy px-2 py-0.5 text-[10px] font-semibold text-navy hover:bg-steel"
                      >
                        Review
                      </button>
                    ) : (
                      <span className="text-[11px] text-ink-muted">—</span>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
        {histQ.data && histQ.data.total > 0 && (
          <PaginationBar
            page={page}
            pageSize={25}
            total={histQ.data.total}
            onPageChange={setPage}
            disabled={histQ.isFetching}
          />
        )}
      </div>

      {reviewing && (
        <div role="dialog" aria-modal="true" aria-label="Record Anomaly Review" className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-md rounded border border-steel-line bg-white p-5 shadow-lg">
            <h3 className="text-sm font-bold text-navy">Record Anomaly Review</h3>
            <p className="mt-1 text-xs text-ink-muted">
              This appends an immutable review audit entry without modifying the original scan log.
            </p>
            <textarea
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              rows={3}
              placeholder="Review findings (min 3 chars)"
              className="mt-3 w-full rounded border border-steel-strong px-2.5 py-1.5 text-xs"
            />
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setReviewing(null)}
                className="rounded border border-steel-strong px-3 py-1.5 text-xs"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={notes.trim().length < 3 || reviewMut.isPending}
                onClick={() => reviewMut.mutate({ id: reviewing.id, text: notes.trim() })}
                className="rounded bg-navy px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
              >
                Save Review
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
