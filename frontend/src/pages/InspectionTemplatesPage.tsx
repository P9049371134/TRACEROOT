import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Trash2 } from 'lucide-react';
import { useState } from 'react';
import {
  createInspectionTemplate,
  createTemplateVersion,
  fetchInspectionTemplates,
} from '../api/quality';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type { InspectionTemplateDTO, TemplateCriterion } from '../types/quality';

const EMPTY_CRITERION: TemplateCriterion = {
  name: '',
  unit: 'mm',
  expected: '',
  lower_tol: '',
  upper_tol: '',
  required: true,
  inclusive: true,
};

export function InspectionTemplatesPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();
  const canManage = hasPermission('quality.templates.manage');

  const [showCreate, setShowCreate] = useState(false);
  const [versionBase, setVersionBase] = useState<InspectionTemplateDTO | null>(null);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [insType, setInsType] = useState('INCOMING');
  const [mandatoryRemarks, setMandatoryRemarks] = useState(false);
  const [requiresEvidence, setRequiresEvidence] = useState(false);
  const [criteria, setCriteria] = useState<TemplateCriterion[]>([
    {
      name: 'Thickness',
      unit: 'mm',
      expected: '3.00',
      lower_tol: '0.10',
      upper_tol: '0.10',
      required: true,
      inclusive: true,
    },
  ]);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const q = useQuery({
    queryKey: ['quality-templates', orgId, false],
    queryFn: () => fetchInspectionTemplates(false),
  });

  const resetForm = () => {
    setShowCreate(false);
    setVersionBase(null);
    setName('');
    setDescription('');
    setInsType('INCOMING');
    setMandatoryRemarks(false);
    setRequiresEvidence(false);
    setCriteria([
      {
        name: 'Thickness',
        unit: 'mm',
        expected: '3.00',
        lower_tol: '0.10',
        upper_tol: '0.10',
        required: true,
        inclusive: true,
      },
    ]);
  };

  const openNewVersion = (t: InspectionTemplateDTO) => {
    setErr(null);
    setMsg(null);
    setVersionBase(t);
    setName(t.name);
    setDescription(t.description ?? '');
    setInsType(t.inspection_type);
    setMandatoryRemarks(t.mandatory_remarks);
    setRequiresEvidence(t.requires_evidence);
    setCriteria(t.criteria.length > 0 ? t.criteria.map((c) => ({ ...c })) : [{ ...EMPTY_CRITERION }]);
    setShowCreate(true);
  };

  const validCriteria = criteria
    .map((c) => ({ ...c, name: c.name.trim(), unit: c.unit.trim() || 'mm' }))
    .filter((c) => c.name.length > 0);

  const mut = useMutation({
    mutationFn: () => {
      if (validCriteria.length === 0) {
        return Promise.reject(new Error('Add at least one named inspection criterion.'));
      }
      if (versionBase) {
        return createTemplateVersion(versionBase.id, {
          name: name.trim(),
          description: description.trim() || undefined,
          criteria: validCriteria,
          mandatory_remarks: mandatoryRemarks,
          requires_evidence: requiresEvidence,
        });
      }
      return createInspectionTemplate({
        name: name.trim(),
        description: description.trim() || undefined,
        inspection_type: insType,
        criteria: validCriteria,
        mandatory_remarks: mandatoryRemarks,
        requires_evidence: requiresEvidence,
      });
    },
    onSuccess: async (saved) => {
      setErr(null);
      setMsg(
        versionBase
          ? `Created ${saved.code} v${saved.version_num}. Previous version archived.`
          : `Created inspection template ${saved.code} v${saved.version_num}.`,
      );
      resetForm();
      await qc.invalidateQueries({ queryKey: ['quality-templates', orgId] });
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Failed to save template.'),
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy">Inspection Templates</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Versioned reusable checklists. Past inspections retain the exact criteria version
            recorded at inspection time.
          </p>
        </div>
        {canManage && (
          <button
            type="button"
            onClick={() => {
              if (showCreate) {
                resetForm();
              } else {
                setVersionBase(null);
                setShowCreate(true);
              }
            }}
            className="rounded bg-navy px-4 py-2 text-xs font-semibold text-white hover:bg-navy-hover"
          >
            {showCreate ? 'Cancel' : '+ New Template'}
          </button>
        )}
      </div>

      {msg && (
        <div className="rounded border border-emerald-300 bg-emerald-50 px-4 py-2 text-sm text-emerald-900">
          {msg}
        </div>
      )}
      {err && (
        <div
          role="alert"
          className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-sm text-[#8f1d1d]"
        >
          {err}
        </div>
      )}

      {showCreate && (
        <section className="space-y-3 rounded-md border border-navy/30 bg-white p-4 text-xs">
          <div className="text-sm font-bold text-navy">
            {versionBase
              ? `New Version of ${versionBase.code} (currently v${versionBase.version_num})`
              : 'Create Inspection Template'}
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <label>
              <span className="font-semibold text-ink">Template Name *</span>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Incoming SS 304 Sheet"
                className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm"
              />
            </label>
            <label>
              <span className="font-semibold text-ink">Inspection Type</span>
              <select
                value={insType}
                disabled={Boolean(versionBase)}
                onChange={(e) => setInsType(e.target.value)}
                className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm disabled:bg-steel-bg"
              >
                <option value="INCOMING">Incoming</option>
                <option value="DIMENSIONAL">Dimensional</option>
                <option value="VISUAL">Visual</option>
                <option value="CERTIFICATE_VERIFICATION">Certificate Verification</option>
              </select>
            </label>
            <label className="sm:col-span-2">
              <span className="font-semibold text-ink">Description (optional)</span>
              <input
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm"
              />
            </label>
          </div>

          <div className="flex flex-wrap gap-4">
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={mandatoryRemarks}
                onChange={(e) => setMandatoryRemarks(e.target.checked)}
              />
              Mandatory inspector remarks
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={requiresEvidence}
                onChange={(e) => setRequiresEvidence(e.target.checked)}
              />
              Require supporting document evidence
            </label>
          </div>

          <div className="space-y-1.5">
            {criteria.map((c, idx) => (
              <div key={idx} className="flex flex-wrap items-center gap-2">
                <input
                  value={c.name}
                  onChange={(e) =>
                    setCriteria((p) =>
                      p.map((x, i) => (i === idx ? { ...x, name: e.target.value } : x)),
                    )
                  }
                  placeholder="Parameter"
                  className="w-36 rounded border border-steel-strong px-2 py-1"
                />
                <input
                  value={c.unit}
                  onChange={(e) =>
                    setCriteria((p) =>
                      p.map((x, i) => (i === idx ? { ...x, unit: e.target.value } : x)),
                    )
                  }
                  placeholder="Unit"
                  className="w-16 rounded border border-steel-strong px-2 py-1"
                />
                <input
                  value={c.expected ?? ''}
                  onChange={(e) =>
                    setCriteria((p) =>
                      p.map((x, i) => (i === idx ? { ...x, expected: e.target.value } : x)),
                    )
                  }
                  placeholder="Expected"
                  className="w-20 rounded border border-steel-strong px-2 py-1 font-mono"
                />
                <input
                  value={c.lower_tol ?? ''}
                  onChange={(e) =>
                    setCriteria((p) =>
                      p.map((x, i) => (i === idx ? { ...x, lower_tol: e.target.value } : x)),
                    )
                  }
                  placeholder="-Tol"
                  className="w-16 rounded border border-steel-strong px-2 py-1 font-mono"
                />
                <input
                  value={c.upper_tol ?? ''}
                  onChange={(e) =>
                    setCriteria((p) =>
                      p.map((x, i) => (i === idx ? { ...x, upper_tol: e.target.value } : x)),
                    )
                  }
                  placeholder="+Tol"
                  className="w-16 rounded border border-steel-strong px-2 py-1 font-mono"
                />
                <label className="inline-flex items-center gap-1 text-[11px]">
                  <input
                    type="checkbox"
                    checked={Boolean(c.required)}
                    onChange={(e) =>
                      setCriteria((p) =>
                        p.map((x, i) => (i === idx ? { ...x, required: e.target.checked } : x)),
                      )
                    }
                  />
                  Req
                </label>
                {criteria.length > 1 && (
                  <button
                    type="button"
                    aria-label={`Remove criterion ${idx + 1}`}
                    onClick={() => setCriteria((p) => p.filter((_, i) => i !== idx))}
                    className="rounded border border-steel-line p-1 text-red-700 hover:bg-red-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            ))}
            <button
              type="button"
              onClick={() => setCriteria((p) => [...p, { ...EMPTY_CRITERION }])}
              className="text-xs font-semibold text-accent hover:underline"
            >
              + Add criterion
            </button>
          </div>

          <div className="flex gap-2">
            <button
              type="button"
              disabled={!name.trim() || validCriteria.length === 0 || mut.isPending}
              onClick={() => mut.mutate()}
              className="rounded bg-navy px-4 py-1.5 font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
            >
              {mut.isPending
                ? 'Saving…'
                : versionBase
                  ? `Publish v${versionBase.version_num + 1}`
                  : 'Save Template'}
            </button>
            <button
              type="button"
              onClick={resetForm}
              className="rounded border border-steel-strong bg-white px-3 py-1.5 font-semibold text-ink hover:bg-steel-bg"
            >
              Cancel
            </button>
          </div>
        </section>
      )}

      <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
        {q.isError ? (
          <p role="alert" className="p-4 text-sm text-[#8f1d1d]">
            {q.error instanceof Error ? q.error.message : 'Could not load inspection templates.'}
          </p>
        ) : q.isLoading ? (
          <p className="p-4 text-sm text-ink-muted">Loading templates…</p>
        ) : (q.data ?? []).length === 0 ? (
          <p className="p-6 text-sm text-ink-muted">No inspection templates configured yet.</p>
        ) : (
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                <th className="px-3 py-2.5">Code / Ver</th>
                <th className="px-3 py-2.5">Name</th>
                <th className="px-3 py-2.5">Type</th>
                <th className="px-3 py-2.5">Criteria</th>
                <th className="px-3 py-2.5">Rules</th>
                <th className="px-3 py-2.5">Status</th>
                {canManage && <th className="px-3 py-2.5">Actions</th>}
              </tr>
            </thead>
            <tbody>
              {(q.data ?? []).map((t) => (
                <tr key={t.id} className="border-b border-steel-bg">
                  <td className="px-3 py-2.5 font-mono font-semibold text-navy">
                    {t.code} v{t.version_num}
                  </td>
                  <td className="px-3 py-2.5 font-medium">{t.name}</td>
                  <td className="px-3 py-2.5">{t.inspection_type.replace(/_/g, ' ')}</td>
                  <td className="px-3 py-2.5">{t.criteria.length} checks</td>
                  <td className="px-3 py-2.5 text-ink-muted">
                    {[t.mandatory_remarks ? 'Remarks' : null, t.requires_evidence ? 'Evidence' : null]
                      .filter(Boolean)
                      .join(', ') || 'Standard'}
                  </td>
                  <td className="px-3 py-2.5">
                    <StatusBadge tone={t.is_active ? 'ok' : 'neutral'}>
                      {t.is_active ? 'Active' : 'Archived'}
                    </StatusBadge>
                  </td>
                  {canManage && (
                    <td className="px-3 py-2.5">
                      <button
                        type="button"
                        onClick={() => openNewVersion(t)}
                        className="rounded border border-steel-strong px-2 py-1 text-[11px] font-semibold text-navy hover:bg-steel-bg"
                      >
                        New Version
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
