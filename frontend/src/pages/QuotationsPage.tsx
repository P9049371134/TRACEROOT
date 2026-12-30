import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowRightCircle, FileDown, Plus } from 'lucide-react';
import { useState } from 'react';
import {
  convertQuotationToSO,
  createQuotation,
  fetchQuotations,
  quotationPdfUrl,
  reviseQuotation,
  transitionQuotation,
} from '../api/commercial';
import { fetchParties } from '../api/inventory';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatINR } from '../utils/format';

export function QuotationsPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();
  const [showCreate, setShowCreate] = useState(false);
  const [customerId, setCustomerId] = useState('');
  const [desc, setDesc] = useState('');
  const [qty, setQty] = useState('10');
  const [rate, setRate] = useState('1250');
  const [taxRate, setTaxRate] = useState('18');
  const [hsn, setHsn] = useState('7326');
  const [msg, setMsg] = useState<string | null>(null);

  const q = useQuery({ queryKey: ['quotations', orgId], queryFn: fetchQuotations });
  const custQ = useQuery({
    queryKey: ['customers-picker', orgId],
    queryFn: () => fetchParties('customers', { page: 1 }),
    enabled: showCreate,
  });

  const createMut = useMutation({
    mutationFn: () =>
      createQuotation({
        customer_id: customerId,
        tax_name: 'GST',
        tax_rate_pct: Number(taxRate || 0),
        hsn_sac_code: hsn || null,
        lines: [
          {
            description: desc.trim(),
            quantity: Number(qty),
            unit: 'pcs',
            unit_price_inr: Number(rate),
            hsn_sac_code: hsn || null,
          },
        ],
      }),
    onSuccess: (created) => {
      setShowCreate(false);
      setMsg(`Created quotation ${created.code}.`);
      void qc.invalidateQueries({ queryKey: ['quotations'] });
    },
    onError: (e: Error) => setMsg(e.message),
  });

  const convertMut = useMutation({
    mutationFn: (id: string) => convertQuotationToSO(id),
    onSuccess: (so) => {
      setMsg(`Converted to Sales Order ${so.code}.`);
      void qc.invalidateQueries({ queryKey: ['quotations'] });
    },
    onError: (e: Error) => setMsg(e.message),
  });

  const moveMut = useMutation({
    mutationFn: ({ id, target }: { id: string; target: string }) => transitionQuotation(id, target),
    onSuccess: (res) => {
      setMsg(`Updated ${res.code} to ${res.status}.`);
      void qc.invalidateQueries({ queryKey: ['quotations'] });
    },
    onError: (e: Error) => setMsg(e.message),
  });

  const reviseMut = useMutation({
    mutationFn: (id: string) => reviseQuotation(id),
    onSuccess: (res) => {
      setMsg(`Created revision ${res.code} Rev ${res.revision_number}.`);
      void qc.invalidateQueries({ queryKey: ['quotations'] });
    },
    onError: (e: Error) => setMsg(e.message),
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy dark:text-white">Quotations</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Generate customer-facing PDFs in INR with optional GST/HSN fields while keeping internal cost and margin confidential.
          </p>
        </div>
        {hasPermission('customers.manage') && (
          <button type="button" onClick={() => setShowCreate((v) => !v)} className="inline-flex items-center gap-1.5 rounded bg-navy px-4 py-2 text-xs font-semibold text-white hover:bg-navy-hover">
            <Plus className="h-3.5 w-3.5" /> New Quotation
          </button>
        )}
      </div>
      {msg && <div className="rounded border border-emerald-300 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">{msg}</div>}
      {showCreate && (
        <section className="grid gap-3 rounded-md border border-steel-line bg-white p-4 text-xs sm:grid-cols-3 dark:border-slate-700 dark:bg-slate-900">
          <label className="block"><span className="font-semibold">Customer *</span><select value={customerId} onChange={(e) => setCustomerId(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2 py-1.5"><option value="">Select customer…</option>{(custQ.data?.items ?? []).map((c) => <option key={c.id} value={c.id}>{c.company_name}</option>)}</select></label>
          <label className="block sm:col-span-2"><span className="font-semibold">Line Item Description *</span><input value={desc} onChange={(e) => setDesc(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5" placeholder="e.g. Laser-cut SS304 Mounting Flange" /></label>
          <label className="block"><span className="font-semibold">Qty</span><input type="number" value={qty} onChange={(e) => setQty(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5" /></label>
          <label className="block"><span className="font-semibold">Unit Rate (INR)</span><input type="number" value={rate} onChange={(e) => setRate(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5" /></label>
          <label className="block"><span className="font-semibold">Tax % / HSN</span><div className="mt-1 flex gap-1.5"><input type="number" value={taxRate} onChange={(e) => setTaxRate(e.target.value)} className="w-1/2 rounded border px-2 py-1.5" /><input value={hsn} onChange={(e) => setHsn(e.target.value)} className="w-1/2 rounded border px-2 py-1.5" /></div></label>
          <div className="sm:col-span-3 flex gap-2">
            <button type="button" disabled={!customerId || !desc.trim() || createMut.isPending} onClick={() => createMut.mutate()} className="rounded bg-[#10b981] px-4 py-1.5 font-semibold text-white disabled:opacity-50">Save Quotation</button>
            <button type="button" onClick={() => setShowCreate(false)} className="rounded border border-steel-strong px-3 py-1.5 font-semibold text-navy">Cancel</button>
          </div>
        </section>
      )}
      <div className="overflow-x-auto rounded-md border border-steel-line bg-white dark:border-slate-700 dark:bg-slate-900">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
              <th className="px-3 py-2">Quotation</th>
              <th className="px-3 py-2">Customer</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Grand Total</th>
              <th className="px-3 py-2">Valid Until</th>
              <th className="px-3 py-2">Actions</th>
            </tr>
          </thead>
          <tbody>
            {(q.data ?? []).length === 0 ? (
              <tr><td colSpan={6} className="px-3 py-8 text-center text-ink-muted">No quotations created yet.</td></tr>
            ) : (q.data ?? []).map((row) => (
              <tr key={row.id} className="border-b border-steel-bg">
                <td className="px-3 py-2 font-mono font-semibold text-navy">{row.code} <span className="text-[10px] text-ink-muted">Rev {row.revision_number}</span></td>
                <td className="px-3 py-2">{row.customer_name ?? '—'}</td>
                <td className="px-3 py-2"><StatusBadge tone={row.status === 'CONVERTED' ? 'ok' : 'neutral'}>{row.status}</StatusBadge></td>
                <td className="px-3 py-2 font-mono font-semibold">{formatINR(row.grand_total_inr)}</td>
                <td className="px-3 py-2 font-mono">{row.valid_until ?? '—'}</td>
                <td className="px-3 py-2 flex flex-wrap gap-1">
                  <a href={quotationPdfUrl(row.id)} className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-1 font-semibold text-navy hover:bg-steel-bg"><FileDown className="h-3 w-3" /> PDF</a>
                  {hasPermission('customers.manage') && row.status === 'DRAFT' && (
                    <button type="button" onClick={() => moveMut.mutate({ id: row.id, target: 'PENDING_APPROVAL' })} className="rounded border border-amber-400 bg-amber-50 px-2 py-1 font-semibold text-amber-900">Submit</button>
                  )}
                  {hasPermission('customers.manage') && row.status === 'PENDING_APPROVAL' && (
                    <button type="button" onClick={() => moveMut.mutate({ id: row.id, target: 'APPROVED' })} className="rounded bg-navy px-2 py-1 font-semibold text-white">Approve</button>
                  )}
                  {hasPermission('customers.manage') && row.status === 'APPROVED' && (
                    <button type="button" onClick={() => moveMut.mutate({ id: row.id, target: 'SENT' })} className="rounded border border-steel-strong px-2 py-1 font-semibold text-navy">Mark Sent</button>
                  )}
                  {hasPermission('customers.manage') && row.status === 'SENT' && (
                    <button type="button" onClick={() => moveMut.mutate({ id: row.id, target: 'ACCEPTED' })} className="rounded bg-[#10b981] px-2 py-1 font-semibold text-white">Accept</button>
                  )}
                  {hasPermission('customers.manage') && row.status === 'ACCEPTED' && (
                    <button type="button" onClick={() => convertMut.mutate(row.id)} className="inline-flex items-center gap-1 rounded bg-[#10b981] px-2 py-1 font-semibold text-white"><ArrowRightCircle className="h-3 w-3" /> Convert to SO</button>
                  )}
                  {hasPermission('customers.manage') && row.status !== 'CONVERTED' && (
                    <button type="button" onClick={() => reviseMut.mutate(row.id)} className="rounded border border-steel-strong px-2 py-1 font-semibold text-ink-muted hover:text-navy">Revise</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default QuotationsPage;
