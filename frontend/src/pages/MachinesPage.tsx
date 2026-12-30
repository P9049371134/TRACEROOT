import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus } from 'lucide-react';
import { useState } from 'react';
import { createMachine, fetchMachines } from '../api/commercial';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatINR } from '../utils/format';

export function MachinesPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();
  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState('');
  const [type, setType] = useState('LASER');
  const [hourly, setHourly] = useState('1400');
  const [setup, setSetup] = useState('250');

  const q = useQuery({ queryKey: ['machines', orgId], queryFn: fetchMachines });
  const createMut = useMutation({
    mutationFn: () =>
      createMachine({
        name: name.trim(),
        machine_type: type,
        hourly_operating_cost_inr: Number(hourly || 0),
        setup_cost_inr: Number(setup || 0),
      }),
    onSuccess: () => {
      setShowCreate(false);
      setName('');
      void qc.invalidateQueries({ queryKey: ['machines'] });
    },
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy dark:text-white">Machines &amp; Rate Profiles</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Configure machine capabilities, operating rates, availability status, and daily shift capacity.
          </p>
        </div>
        {hasPermission('settings.manage') && (
          <button type="button" onClick={() => setShowCreate((v) => !v)} className="inline-flex items-center gap-1.5 rounded bg-navy px-4 py-2 text-xs font-semibold text-white hover:bg-navy-hover">
            <Plus className="h-3.5 w-3.5" /> Register Machine
          </button>
        )}
      </div>
      {showCreate && (
        <section className="grid gap-3 rounded-md border border-steel-line bg-white p-4 text-xs sm:grid-cols-4 dark:border-slate-700 dark:bg-slate-900">
          <label className="block"><span className="font-semibold">Machine Name *</span><input value={name} onChange={(e) => setName(e.target.value)} className="mt-1 w-full rounded border px-2 py-1.5" placeholder="Fiber Laser 3kW" /></label>
          <label className="block"><span className="font-semibold">Type</span><select value={type} onChange={(e) => setType(e.target.value)} className="mt-1 w-full rounded border bg-white px-2 py-1.5">{['LASER', 'PLASMA', 'WATERJET', 'CNC_MILL', 'SHEARING', 'BENDING', 'BAND_SAW', 'MANUAL'].map((t) => <option key={t} value={t}>{t}</option>)}</select></label>
          <label className="block"><span className="font-semibold">Hourly Rate (INR)</span><input type="number" value={hourly} onChange={(e) => setHourly(e.target.value)} className="mt-1 w-full rounded border px-2 py-1.5" /></label>
          <label className="block"><span className="font-semibold">Setup Cost (INR)</span><input type="number" value={setup} onChange={(e) => setSetup(e.target.value)} className="mt-1 w-full rounded border px-2 py-1.5" /></label>
          <div className="sm:col-span-4 flex gap-2">
            <button type="button" disabled={!name.trim() || createMut.isPending} onClick={() => createMut.mutate()} className="rounded bg-[#10b981] px-4 py-1.5 font-semibold text-white">Save Machine</button>
            <button type="button" onClick={() => setShowCreate(false)} className="rounded border px-3 py-1.5 font-semibold text-navy">Cancel</button>
          </div>
        </section>
      )}
      <div className="overflow-x-auto rounded-md border border-steel-line bg-white dark:border-slate-700 dark:bg-slate-900">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
              <th className="px-3 py-2">Code</th>
              <th className="px-3 py-2">Machine Name</th>
              <th className="px-3 py-2">Type</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Hourly Rate</th>
              <th className="px-3 py-2">Setup Cost</th>
              <th className="px-3 py-2">Capacity/Day</th>
            </tr>
          </thead>
          <tbody>
            {(q.data ?? []).length === 0 ? (
              <tr><td colSpan={7} className="px-3 py-8 text-center text-ink-muted">No machines registered yet.</td></tr>
            ) : (q.data ?? []).map((m) => (
              <tr key={m.id} className="border-b border-steel-bg">
                <td className="px-3 py-2 font-mono font-semibold text-navy">{m.code}</td>
                <td className="px-3 py-2 font-medium">{m.name}</td>
                <td className="px-3 py-2">{m.machine_type}</td>
                <td className="px-3 py-2"><StatusBadge tone={m.status === 'AVAILABLE' || m.status === 'RUNNING' ? 'ok' : 'warn'}>{m.status}</StatusBadge></td>
                <td className="px-3 py-2 font-mono">{formatINR(m.hourly_operating_cost_inr)}/hr</td>
                <td className="px-3 py-2 font-mono">{formatINR(m.setup_cost_inr)}</td>
                <td className="px-3 py-2 font-mono">{m.capacity_hours_per_day} hrs</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default MachinesPage;
