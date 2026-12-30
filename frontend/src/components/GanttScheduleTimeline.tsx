import { useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight, Clock, Minus, Plus, Wrench } from 'lucide-react';
import type { JobCardDTO, MachineProfileDTO } from '../api/commercial';
import { StatusBadge } from './StatusBadge';

type ViewMode = 'DAY' | 'WEEK' | 'MONTH';
type LaneMode = 'MACHINE' | 'OPERATOR';

interface Props {
  jobs: JobCardDTO[];
  machines: MachineProfileDTO[];
  canEdit: boolean;
  onReschedule: (
    job: JobCardDTO,
    patch: { machine_profile_id?: string | null; scheduled_start: string; scheduled_end: string; reason: string },
  ) => Promise<void>;
}

const PRIORITY_COLORS: Record<string, string> = {
  URGENT: 'bg-red-600 text-white border-red-800',
  HIGH: 'bg-amber-500 text-amber-950 border-amber-700',
  NORMAL: 'bg-emerald-600 text-white border-emerald-800',
  LOW: 'bg-slate-500 text-white border-slate-700',
};

function startOfDay(d: Date): Date {
  const c = new Date(d);
  c.setHours(0, 0, 0, 0);
  return c;
}

export function GanttScheduleTimeline({ jobs, machines, canEdit, onReschedule }: Props) {
  const [view, setView] = useState<ViewMode>('WEEK');
  const [laneMode, setLaneMode] = useState<LaneMode>('MACHINE');
  const [anchor, setAnchor] = useState<Date>(() => startOfDay(new Date()));
  const [draggingId, setDraggingId] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const windowHours = view === 'DAY' ? 24 : view === 'WEEK' ? 7 * 24 : 30 * 24;
  const windowStart = anchor.getTime();
  const windowEnd = windowStart + windowHours * 3600_000;

  const ticks = useMemo(() => {
    const out: Array<{ label: string; pct: number }> = [];
    if (view === 'DAY') {
      for (let h = 0; h < 24; h += 3) {
        out.push({ label: `${String(h).padStart(2, '0')}:00`, pct: (h / 24) * 100 });
      }
    } else if (view === 'WEEK') {
      for (let d = 0; d < 7; d++) {
        const dt = new Date(windowStart + d * 86400_000);
        out.push({
          label: dt.toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric' }),
          pct: (d / 7) * 100,
        });
      }
    } else {
      for (let d = 0; d < 30; d += 5) {
        const dt = new Date(windowStart + d * 86400_000);
        out.push({
          label: dt.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }),
          pct: (d / 30) * 100,
        });
      }
    }
    return out;
  }, [view, windowStart]);

  const lanes = useMemo(() => {
    if (laneMode === 'MACHINE') {
      const mLanes = machines.map((m) => ({
        id: m.id,
        label: `${m.code} — ${m.name}`,
        sub: m.status,
        blocked: m.status === 'MAINTENANCE' || m.status === 'DOWN',
        jobs: jobs.filter((j) => j.machine_profile_id === m.id),
      }));
      const unassigned = jobs.filter((j) => !j.machine_profile_id);
      if (unassigned.length > 0) {
        mLanes.push({
          id: '__none__',
          label: 'Unassigned Machine',
          sub: 'Assign by dragging',
          blocked: false,
          jobs: unassigned,
        });
      }
      return mLanes;
    }
    const opMap = new Map<string, JobCardDTO[]>();
    for (const j of jobs) {
      const key = j.assigned_operator_id || '__unassigned__';
      const arr = opMap.get(key) ?? [];
      arr.push(j);
      opMap.set(key, arr);
    }
    return Array.from(opMap.entries()).map(([k, list]) => ({
      id: k,
      label: k === '__unassigned__' ? 'Unassigned Operator' : `Operator ${k.slice(0, 8)}`,
      sub: `${list.length} job(s)`,
      blocked: false,
      jobs: list,
    }));
  }, [laneMode, machines, jobs]);

  const shiftWindow = (dir: -1 | 1) => {
    const stepDays = view === 'DAY' ? 1 : view === 'WEEK' ? 7 : 30;
    setAnchor((prev) => new Date(prev.getTime() + dir * stepDays * 86400_000));
  };

  const handleDropOnLane = async (laneId: string, e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    if (!canEdit || !draggingId) return;
    const job = jobs.find((j) => j.id === draggingId);
    setDraggingId(null);
    if (!job || !job.scheduled_start || !job.scheduled_end) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
    const rawTargetMs = windowStart + ratio * (windowEnd - windowStart);
    // Snap to nearest 30 minutes
    const snappedStartMs = Math.round(rawTargetMs / 1800_000) * 1800_000;
    const durMs = Math.max(30 * 60_000, new Date(job.scheduled_end).getTime() - new Date(job.scheduled_start).getTime());
    setBusyId(job.id);
    try {
      await onReschedule(job, {
        machine_profile_id: laneMode === 'MACHINE' && laneId !== '__none__' ? laneId : job.machine_profile_id,
        scheduled_start: new Date(snappedStartMs).toISOString(),
        scheduled_end: new Date(snappedStartMs + durMs).toISOString(),
        reason: 'Gantt drag reschedule',
      });
    } finally {
      setBusyId(null);
    }
  };

  const adjustDuration = async (job: JobCardDTO, deltaMinutes: number) => {
    if (!canEdit || !job.scheduled_start || !job.scheduled_end) return;
    const st = new Date(job.scheduled_start).getTime();
    const en = new Date(job.scheduled_end).getTime();
    const nextEnd = Math.max(st + 30 * 60_000, en + deltaMinutes * 60_000);
    setBusyId(job.id);
    try {
      await onReschedule(job, {
        machine_profile_id: job.machine_profile_id,
        scheduled_start: new Date(st).toISOString(),
        scheduled_end: new Date(nextEnd).toISOString(),
        reason: `Gantt duration ${deltaMinutes > 0 ? '+' : ''}${deltaMinutes}m`,
      });
    } finally {
      setBusyId(null);
    }
  };

  const shiftWindowSelected = async (job: JobCardDTO, deltaMinutes: number) => {
    if (!canEdit || !job.scheduled_start || !job.scheduled_end) return;
    const st = new Date(job.scheduled_start).getTime() + deltaMinutes * 60_000;
    const en = new Date(job.scheduled_end).getTime() + deltaMinutes * 60_000;
    setBusyId(job.id);
    try {
      await onReschedule(job, {
        machine_profile_id: job.machine_profile_id,
        scheduled_start: new Date(st).toISOString(),
        scheduled_end: new Date(en).toISOString(),
        reason: `Gantt shift ${deltaMinutes > 0 ? '+' : ''}${deltaMinutes}m`,
      });
    } finally {
      setBusyId(job.id);
    }
  };

  const selectedJob = jobs.find((j) => j.id === selectedId) ?? null;

  return (
    <div className="space-y-3 rounded-md border border-steel-line bg-white p-3 text-xs dark:border-slate-700 dark:bg-slate-900">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <button type="button" onClick={() => shiftWindow(-1)} className="rounded border border-steel-line p-1 hover:bg-steel-bg" aria-label="Previous range">
            <ChevronLeft className="h-3.5 w-3.5" />
          </button>
          <button type="button" onClick={() => setAnchor(startOfDay(new Date()))} className="rounded border border-steel-line px-2 py-1 font-semibold hover:bg-steel-bg">
            Today
          </button>
          <button type="button" onClick={() => shiftWindow(1)} className="rounded border border-steel-line p-1 hover:bg-steel-bg" aria-label="Next range">
            <ChevronRight className="h-3.5 w-3.5" />
          </button>
          <span className="ml-2 font-semibold text-navy dark:text-white">
            {anchor.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })} ({view})
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex overflow-hidden rounded border border-steel-line">
            {(['MACHINE', 'OPERATOR'] as LaneMode[]).map((lm) => (
              <button
                key={lm}
                type="button"
                onClick={() => setLaneMode(lm)}
                className={`px-2.5 py-1 font-semibold ${laneMode === lm ? 'bg-navy text-white' : 'bg-white text-ink-muted hover:bg-steel-bg'}`}
              >
                {lm === 'MACHINE' ? 'Machines' : 'Operators'}
              </button>
            ))}
          </div>
          <div className="inline-flex overflow-hidden rounded border border-steel-line">
            {(['DAY', 'WEEK', 'MONTH'] as ViewMode[]).map((vm) => (
              <button
                key={vm}
                type="button"
                onClick={() => setView(vm)}
                className={`px-2.5 py-1 font-semibold ${view === vm ? 'bg-[#10b981] text-white' : 'bg-white text-ink-muted hover:bg-steel-bg'}`}
              >
                {vm}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="overflow-x-auto">
        <div className="min-w-[720px] space-y-1">
          {/* Header ticks */}
          <div className="grid grid-cols-12 items-center border-b border-steel-line pb-1 text-[10px] font-semibold uppercase text-ink-muted">
            <div className="col-span-3 px-2">{laneMode === 'MACHINE' ? 'Machine Lane' : 'Operator Lane'}</div>
            <div className="relative col-span-9 h-5">
              {ticks.map((t) => (
                <span key={t.label} className="absolute top-0 border-l border-steel-bg pl-1" style={{ left: `${t.pct}%` }}>
                  {t.label}
                </span>
              ))}
            </div>
          </div>

          {lanes.length === 0 ? (
            <div className="py-8 text-center text-ink-muted">No machines or scheduled jobs found.</div>
          ) : (
            lanes.map((lane) => (
              <div key={lane.id} className="grid grid-cols-12 items-stretch border-b border-steel-bg">
                <div className="col-span-3 flex flex-col justify-center bg-steel-bg/40 px-2 py-2 dark:bg-slate-800/60">
                  <div className="truncate font-semibold text-navy dark:text-white">{lane.label}</div>
                  <div className="flex items-center gap-1 text-[10px] text-ink-muted">
                    {lane.blocked && <Wrench className="h-3 w-3 text-red-600" />}
                    <span className={lane.blocked ? 'font-bold text-red-700' : ''}>{lane.sub}</span>
                  </div>
                </div>
                <div
                  className={`relative col-span-9 min-h-[44px] ${lane.blocked ? 'bg-red-50/70 bg-[repeating-linear-gradient(45deg,transparent,transparent_6px,rgba(239,68,68,0.08)_6px,rgba(239,68,68,0.08)_12px)]' : 'bg-white dark:bg-slate-950'}`}
                  onDragOver={(e) => {
                    if (canEdit) e.preventDefault();
                  }}
                  onDrop={(e) => void handleDropOnLane(lane.id, e)}
                >
                  {ticks.map((t) => (
                    <div key={t.label} className="pointer-events-none absolute inset-y-0 border-l border-steel-bg/80" style={{ left: `${t.pct}%` }} />
                  ))}
                  {lane.jobs.map((j) => {
                    if (!j.scheduled_start || !j.scheduled_end) return null;
                    const st = new Date(j.scheduled_start).getTime();
                    const en = new Date(j.scheduled_end).getTime();
                    if (en < windowStart || st > windowEnd) return null;
                    const leftPct = Math.max(0, ((st - windowStart) / (windowEnd - windowStart)) * 100);
                    const rightPct = Math.min(100, ((en - windowStart) / (windowEnd - windowStart)) * 100);
                    const widthPct = Math.max(2.5, rightPct - leftPct);
                    const req = Math.max(1, Number(j.required_qty) || 1);
                    const done = Math.max(0, Number(j.completed_qty) || 0);
                    const progPct = Math.min(100, Math.round((done / req) * 100));
                    const colorCls = PRIORITY_COLORS[j.priority] ?? PRIORITY_COLORS.NORMAL;
                    return (
                      <button
                        key={j.id}
                        type="button"
                        draggable={canEdit}
                        onDragStart={() => setDraggingId(j.id)}
                        onClick={() => setSelectedId(j.id)}
                        disabled={busyId === j.id}
                        title={`${j.code}: ${j.operation_name} (${j.status}) — ${j.scheduled_start.slice(0, 16).replace('T', ' ')}`}
                        className={`absolute top-1.5 h-8 overflow-hidden whitespace-nowrap rounded border px-2 text-left text-[10px] font-semibold shadow-sm transition-opacity ${colorCls} ${selectedId === j.id ? 'ring-2 ring-navy' : ''} ${busyId === j.id ? 'opacity-60' : ''}`}
                        style={{ left: `${leftPct}%`, width: `${widthPct}%`, minWidth: '64px' }}
                      >
                        <div className="pointer-events-none absolute inset-y-0 left-0 bg-white/25" style={{ width: `${progPct}%` }} />
                        <div className="relative truncate leading-tight">{j.code}</div>
                        <div className="relative truncate text-[9px] font-normal opacity-90">{j.operation_name}</div>
                      </button>
                    );
                  })}
                </div>
              </div>
            ))
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-ink-muted">
        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded bg-red-600" /> Urgent</span>
          <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded bg-amber-500" /> High</span>
          <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded bg-emerald-600" /> Normal</span>
          <span className="inline-flex items-center gap-1"><Wrench className="h-3 w-3 text-red-600" /> Maintenance Block</span>
          <span>Shift note: A (06:00–14:00) · B (14:00–22:00 IST)</span>
        </div>
        {canEdit && <span>Tip: Drag any job bar onto a machine lane or time slot to reschedule (conflicts auto-revert).</span>}
      </div>

      {selectedJob && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-steel-line bg-steel-bg/60 p-2.5">
          <div className="space-y-0.5">
            <div className="flex items-center gap-2">
              <span className="font-mono font-bold text-navy dark:text-white">{selectedJob.code}</span>
              <span>{selectedJob.operation_name}</span>
              <StatusBadge tone={selectedJob.status === 'ACCEPTED' || selectedJob.status === 'COMPLETED' ? 'ok' : 'neutral'}>
                {selectedJob.status}
              </StatusBadge>
            </div>
            <div className="flex items-center gap-2 font-mono text-[11px] text-ink-muted">
              <Clock className="h-3 w-3" />
              {selectedJob.scheduled_start ? selectedJob.scheduled_start.slice(0, 16).replace('T', ' ') : '—'}
              {' → '}
              {selectedJob.scheduled_end ? selectedJob.scheduled_end.slice(0, 16).replace('T', ' ') : '—'}
            </div>
          </div>
          {canEdit && selectedJob.scheduled_start && selectedJob.scheduled_end && (
            <div className="flex flex-wrap items-center gap-1">
              <button type="button" onClick={() => void shiftWindowSelected(selectedJob, -60)} className="rounded border border-steel-strong bg-white px-2 py-1 font-semibold hover:bg-steel-bg">-1h Start</button>
              <button type="button" onClick={() => void shiftWindowSelected(selectedJob, 60)} className="rounded border border-steel-strong bg-white px-2 py-1 font-semibold hover:bg-steel-bg">+1h Start</button>
              <button type="button" onClick={() => void adjustDuration(selectedJob, -60)} className="inline-flex items-center gap-0.5 rounded border border-steel-strong bg-white px-2 py-1 font-semibold hover:bg-steel-bg"><Minus className="h-3 w-3" />1h</button>
              <button type="button" onClick={() => void adjustDuration(selectedJob, 60)} className="inline-flex items-center gap-0.5 rounded border border-steel-strong bg-white px-2 py-1 font-semibold hover:bg-steel-bg"><Plus className="h-3 w-3" />1h</button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
