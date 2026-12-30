import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { MessageSquarePlus } from 'lucide-react';
import { useState } from 'react';
import { fetchFeedback, submitFeedback } from '../api/commercial';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';

export function FeedbackPage() {
  const { auth } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();
  const [moduleRef, setModuleRef] = useState('Cutting Planner');
  const [severity, setSeverity] = useState('MEDIUM');
  const [description, setDescription] = useState('');
  const [msg, setMsg] = useState<string | null>(null);

  const q = useQuery({ queryKey: ['factory-feedback', orgId], queryFn: fetchFeedback });
  const mut = useMutation({
    mutationFn: () =>
      submitFeedback({ module_ref: moduleRef, severity, description: description.trim() }),
    onSuccess: (res) => {
      setDescription('');
      setMsg(`Submitted feedback ${String(res.code ?? '')}.`);
      void qc.invalidateQueries({ queryKey: ['factory-feedback'] });
    },
    onError: (e: Error) => setMsg(e.message),
  });

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold text-navy dark:text-white">Factory Pilot Feedback</h1>
        <p className="mt-0.5 text-sm text-ink-muted">
          Log usability observations, bugs, or workflow suggestions during real factory evaluation.
        </p>
      </div>
      {msg && <div className="rounded border border-emerald-300 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">{msg}</div>}
      <section className="grid gap-3 rounded-md border border-steel-line bg-white p-4 text-xs sm:grid-cols-2 dark:border-slate-700 dark:bg-slate-900">
        <label className="block"><span className="font-semibold">Module / Page</span><input value={moduleRef} onChange={(e) => setModuleRef(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5" /></label>
        <label className="block"><span className="font-semibold">Severity</span><select value={severity} onChange={(e) => setSeverity(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5">{['LOW', 'MEDIUM', 'HIGH', 'CRITICAL'].map((s) => <option key={s} value={s}>{s}</option>)}</select></label>
        <label className="block sm:col-span-2"><span className="font-semibold">Description *</span><textarea rows={3} value={description} onChange={(e) => setDescription(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5" placeholder="Describe the issue or suggestion…" /></label>
        <div className="sm:col-span-2">
          <button type="button" disabled={description.trim().length < 5 || mut.isPending} onClick={() => mut.mutate()} className="inline-flex items-center gap-1.5 rounded bg-[#10b981] px-4 py-2 font-semibold text-white disabled:opacity-50">
            <MessageSquarePlus className="h-3.5 w-3.5" /> Submit Feedback
          </button>
        </div>
      </section>
      <div className="overflow-x-auto rounded-md border border-steel-line bg-white dark:border-slate-700 dark:bg-slate-900">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
              <th className="px-3 py-2">Code</th>
              <th className="px-3 py-2">Module</th>
              <th className="px-3 py-2">Severity</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Description</th>
            </tr>
          </thead>
          <tbody>
            {(q.data ?? []).length === 0 ? (
              <tr><td colSpan={5} className="px-3 py-6 text-center text-ink-muted">No pilot feedback recorded yet.</td></tr>
            ) : (q.data ?? []).map((f) => (
              <tr key={String(f.id)} className="border-b border-steel-bg">
                <td className="px-3 py-2 font-mono font-semibold text-navy">{String(f.code)}</td>
                <td className="px-3 py-2">{String(f.module_ref)}</td>
                <td className="px-3 py-2"><StatusBadge tone={f.severity === 'CRITICAL' || f.severity === 'HIGH' ? 'err' : 'neutral'}>{String(f.severity)}</StatusBadge></td>
                <td className="px-3 py-2"><StatusBadge tone="neutral">{String(f.status)}</StatusBadge></td>
                <td className="px-3 py-2">{String(f.description)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default FeedbackPage;
