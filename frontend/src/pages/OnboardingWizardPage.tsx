import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, Circle, Download, FileSpreadsheet, Play, Upload } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { fetchDashboardAnalytics } from '../api/analytics';
import { apiRequest } from '../api/client';
import { fetchMachines } from '../api/commercial';
import { fetchDrawings } from '../api/engineering';
import { fetchParties } from '../api/inventory';
import { useAuth } from '../context/AuthContext';

type EntityType = 'suppliers' | 'customers' | 'grades';

const TEMPLATES: Record<EntityType, { fields: string[]; sample: string }> = {
  suppliers: {
    fields: ['company_name', 'contact_person', 'contact_email', 'contact_phone', 'gstin', 'city', 'state', 'country'],
    sample: 'company_name,contact_person,contact_email,contact_phone,gstin,city,state,country\nExample Metals LLP,R. Kulkarni,sales@examplemetals.test,9876543210,,Pune,Maharashtra,India\n',
  },
  customers: {
    fields: ['company_name', 'contact_person', 'contact_email', 'contact_phone', 'gstin', 'city', 'state', 'country'],
    sample: 'company_name,contact_person,contact_email,contact_phone,gstin,city,state,country\nExample Machinery Pvt Ltd,A. Deshmukh,buy@examplemach.test,9876500001,,Chakan,Maharashtra,India\n',
  },
  grades: {
    fields: ['grade_name', 'material_family', 'density_kg_m3', 'specification_standard'],
    sample: 'grade_name,material_family,density_kg_m3,specification_standard\nSS 316L,STAINLESS_STEEL,8000,ASTM A240\nAl 6061-T6,ALUMINIUM,2700,ASTM B209\n',
  },
};

interface ImportResult {
  entity_type: string;
  dry_run: boolean;
  committed: boolean;
  ready_count: number;
  imported_count: number;
  imported_codes: string[];
  skipped_count: number;
  skipped: Array<{ row: number; name: string; reason: string }>;
  error_count: number;
  errors: Array<{ row: number; error: string }>;
  preview: Array<Record<string, string | null>>;
}

interface HistoryItem {
  at: string;
  entity_type: EntityType;
  imported: number;
  skipped: number;
}

function parseCsvLine(line: string): string[] {
  const out: string[] = [];
  let cur = '';
  let inQ = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      if (inQ && line[i + 1] === '"') {
        cur += '"';
        i++;
      } else {
        inQ = !inQ;
      }
    } else if (ch === ',' && !inQ) {
      out.push(cur.trim());
      cur = '';
    } else {
      cur += ch;
    }
  }
  out.push(cur.trim());
  return out;
}

export function OnboardingWizardPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();
  const [entityType, setEntityType] = useState<EntityType>('suppliers');
  const [headers, setHeaders] = useState<string[]>([]);
  const [rawRows, setRawRows] = useState<string[][]>([]);
  const [colMap, setColMap] = useState<Record<string, string>>({});
  const [csvError, setCsvError] = useState<string | null>(null);
  const [importRes, setImportRes] = useState<ImportResult | null>(null);
  const [history, setHistory] = useState<HistoryItem[]>([]);

  useEffect(() => {
    try {
      const saved = localStorage.getItem(`tr_import_history_${orgId}`);
      setHistory(saved ? (JSON.parse(saved) as HistoryItem[]) : []);
    } catch {
      setHistory([]);
    }
  }, [orgId]);

  const dashQ = useQuery({ queryKey: ['onb-dash', orgId], queryFn: () => fetchDashboardAnalytics({}) });
  const custQ = useQuery({ queryKey: ['onb-cust', orgId], queryFn: () => fetchParties('customers', { page: 1 }) });
  const mchQ = useQuery({ queryKey: ['onb-mch', orgId], queryFn: fetchMachines });
  const dwgQ = useQuery({ queryKey: ['onb-dwg', orgId], queryFn: () => fetchDrawings({ pageSize: 5 }) });

  const doneMap = Object.fromEntries((dashQ.data?.setup_checklist ?? []).map((s) => [s.key, s.completed]));
  const steps = [
    { num: 1, title: 'Factory Information & Branding', done: Boolean(auth?.active_organization?.org_name), href: '/system-status' },
    { num: 2, title: 'Employees, Roles & Permissions', done: true, href: '/employees' },
    { num: 3, title: 'Warehouses & Storage Racks', done: Boolean(doneMap.warehouse && doneMap.location), href: '/warehouses' },
    { num: 4, title: 'Material Grades & Densities', done: Boolean(doneMap.grade), href: '/grades' },
    { num: 5, title: 'Suppliers & Customers', done: Boolean(doneMap.supplier && (custQ.data?.total ?? 0) > 0), href: '/customers' },
    { num: 6, title: 'Machines & Operating Rates', done: (mchQ.data?.length ?? 0) > 0, href: '/ops/machines' },
    { num: 7, title: 'Engineering DXF Drawings', done: (dwgQ.data?.total ?? 0) > 0, href: '/engineering/drawings' },
    { num: 8, title: 'Quality Inspection Templates', done: Boolean(doneMap.inspection), href: '/quality/templates' },
    { num: 9, title: 'QR & Label Printer Templates', done: true, href: '/identify/labels' },
    { num: 10, title: 'First Material Receipt & Pilot Sign-Off', done: Boolean(doneMap.material), href: '/receive' },
  ];
  const completedCount = steps.filter((s) => s.done).length;

  const downloadTemplate = () => {
    const blob = new Blob([TEMPLATES[entityType].sample], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `traceroot_${entityType}_template.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleCsvFile = (file: File | null) => {
    setCsvError(null);
    setImportRes(null);
    if (!file) return;
    if (!file.name.toLowerCase().endsWith('.csv')) {
      setCsvError('Select a .csv file (Excel users: Save As CSV UTF-8).');
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const lines = String(reader.result ?? '')
        .split(/\r?\n/)
        .filter((l) => l.trim().length > 0);
      if (lines.length < 2) {
        setCsvError('CSV must include a header row and at least one data row.');
        return;
      }
      const hdr = parseCsvLine(lines[0] ?? '');
      const data = lines.slice(1, 501).map(parseCsvLine);
      const autoMap: Record<string, string> = {};
      for (const f of TEMPLATES[entityType].fields) {
        const match = hdr.find((h) => h.toLowerCase() === f.toLowerCase());
        if (match) autoMap[f] = match;
      }
      setHeaders(hdr);
      setRawRows(data);
      setColMap(autoMap);
    };
    reader.readAsText(file);
  };

  const buildMappedRows = (): Array<Record<string, string>> =>
    rawRows.map((row) => {
      const obj: Record<string, string> = {};
      for (const f of TEMPLATES[entityType].fields) {
        const src = colMap[f];
        if (!src) continue;
        const idx = headers.indexOf(src);
        if (idx >= 0) obj[f] = row[idx] ?? '';
      }
      return obj;
    });

  const importMut = useMutation({
    mutationFn: async (dryRun: boolean) => {
      const { data } = await apiRequest<ImportResult>('/master/import-csv', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          entity_type: entityType,
          dry_run: dryRun,
          rows: buildMappedRows(),
        }),
      });
      return data;
    },
    onSuccess: (res) => {
      setImportRes(res);
      setCsvError(null);
      if (res.committed) {
        const next: HistoryItem[] = [
          { at: new Date().toISOString(), entity_type: entityType, imported: res.imported_count, skipped: res.skipped_count },
          ...history,
        ].slice(0, 10);
        setHistory(next);
        try {
          localStorage.setItem(`tr_import_history_${orgId}`, JSON.stringify(next));
        } catch {
          // ignore storage quota errors
        }
        void qc.invalidateQueries({ queryKey: ['onb-dash'] });
        void qc.invalidateQueries({ queryKey: ['onb-cust'] });
      }
    },
    onError: (e: Error) => setCsvError(e.message),
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy dark:text-white">Factory Onboarding Wizard</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Live setup progress auto-detected from PostgreSQL, with transactional CSV import, column mapping &amp; duplicate protection.
          </p>
        </div>
        <div className="rounded-md border border-emerald-300 bg-emerald-50 px-3 py-1.5 font-mono text-sm font-bold text-emerald-900">
          {completedCount} / {steps.length} Complete ({Math.round((completedCount / steps.length) * 100)}%)
        </div>
      </div>

      <div className="h-2.5 w-full overflow-hidden rounded-full bg-steel">
        <div className="h-full bg-[#10b981] transition-all" style={{ width: `${(completedCount / steps.length) * 100}%` }} />
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        {steps.map((s) => (
          <Link
            key={s.num}
            to={s.href}
            className={`flex items-center justify-between rounded-md border p-3.5 text-xs transition-colors ${
              s.done ? 'border-emerald-200 bg-emerald-50/40' : 'border-steel-line bg-white hover:border-navy'
            }`}
          >
            <div className="flex items-center gap-2.5">
              {s.done ? <CheckCircle2 className="h-4 w-4 text-[#10b981]" /> : <Circle className="h-4 w-4 text-steel-strong" />}
              <span className="font-mono text-ink-muted">{String(s.num).padStart(2, '0')}</span>
              <span className="font-semibold text-navy">{s.title}</span>
            </div>
            <span className="text-[11px] font-semibold text-accent">{s.done ? 'Review →' : 'Configure →'}</span>
          </Link>
        ))}
      </div>

      {/* Transactional CSV Master Data Import */}
      <section className="space-y-3 rounded-md border border-steel-line bg-white p-4 text-xs dark:border-slate-700 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 font-semibold text-navy dark:text-white">
            <FileSpreadsheet className="h-4 w-4 text-[#10b981]" /> Transactional Master-Data CSV Import
          </div>
          <button type="button" onClick={downloadTemplate} className="inline-flex items-center gap-1 rounded border border-steel-strong px-2.5 py-1 font-semibold text-navy hover:bg-steel-bg">
            <Download className="h-3.5 w-3.5" /> Download Template
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={entityType}
            onChange={(e) => {
              setEntityType(e.target.value as EntityType);
              setHeaders([]);
              setRawRows([]);
              setImportRes(null);
            }}
            className="rounded border border-steel-strong bg-white px-2 py-1.5 font-semibold"
          >
            <option value="suppliers">Suppliers</option>
            <option value="customers">Customers</option>
            <option value="grades">Material Grades</option>
          </select>
          <label className="inline-flex cursor-pointer items-center gap-2 rounded border border-steel-strong px-3 py-1.5 font-semibold text-navy hover:bg-steel-bg">
            <Upload className="h-3.5 w-3.5" /> Choose CSV File
            <input type="file" accept=".csv" className="sr-only" onChange={(e) => handleCsvFile(e.target.files?.[0] ?? null)} />
          </label>
          {rawRows.length > 0 && <span className="text-ink-muted">{rawRows.length} row(s) loaded</span>}
        </div>

        {headers.length > 0 && (
          <div className="space-y-2 rounded border border-steel-bg bg-steel-bg/40 p-3">
            <div className="font-semibold text-navy">Column Mapping</div>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
              {TEMPLATES[entityType].fields.map((f) => (
                <label key={f} className="block">
                  <span className="font-mono text-[10px] text-ink-muted">{f}</span>
                  <select
                    value={colMap[f] ?? ''}
                    onChange={(e) => setColMap((m) => ({ ...m, [f]: e.target.value }))}
                    className="mt-0.5 w-full rounded border border-steel-line bg-white px-1.5 py-1 text-[11px]"
                  >
                    <option value="">(skip)</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                </label>
              ))}
            </div>
            <div className="flex flex-wrap gap-2 pt-1">
              <button
                type="button"
                disabled={importMut.isPending || !hasPermission('settings.manage')}
                onClick={() => importMut.mutate(true)}
                className="inline-flex items-center gap-1 rounded bg-navy px-3 py-1.5 font-semibold text-white disabled:opacity-50"
              >
                <Play className="h-3.5 w-3.5" /> Validate &amp; Dry-Run Preview
              </button>
              <button
                type="button"
                disabled={importMut.isPending || !importRes || !importRes.dry_run || importRes.error_count > 0 || importRes.ready_count === 0}
                onClick={() => importMut.mutate(false)}
                className="inline-flex items-center gap-1 rounded bg-[#10b981] px-3 py-1.5 font-semibold text-white disabled:opacity-50"
              >
                <CheckCircle2 className="h-3.5 w-3.5" /> Commit Transactional Import ({importRes?.ready_count ?? 0})
              </button>
            </div>
          </div>
        )}

        {csvError && <div className="rounded bg-red-50 p-2 text-red-800">{csvError}</div>}

        {importRes && (
          <div className={`space-y-1.5 rounded border p-3 ${importRes.error_count > 0 ? 'border-red-300 bg-red-50' : importRes.committed ? 'border-emerald-300 bg-emerald-50' : 'border-blue-300 bg-blue-50'}`}>
            <div className="font-semibold">
              {importRes.committed
                ? `Committed ${importRes.imported_count} record(s) (${importRes.skipped_count} duplicate(s) skipped).`
                : `Dry-Run: ${importRes.ready_count} ready · ${importRes.skipped_count} duplicate(s) skipped · ${importRes.error_count} error(s).`}
            </div>
            {importRes.errors.length > 0 && (
              <ul className="list-disc pl-5 text-red-900">
                {importRes.errors.slice(0, 8).map((er) => <li key={er.row}>Row {er.row}: {er.error}</li>)}
              </ul>
            )}
            {importRes.skipped.length > 0 && (
              <ul className="list-disc pl-5 text-amber-900">
                {importRes.skipped.slice(0, 5).map((sk) => <li key={sk.row}>Row {sk.row} ({sk.name}): {sk.reason}</li>)}
              </ul>
            )}
          </div>
        )}

        {history.length > 0 && (
          <div className="border-t border-steel-bg pt-2">
            <div className="font-semibold text-navy">Recent Import History</div>
            <ul className="mt-1 space-y-0.5 font-mono text-[11px] text-ink-muted">
              {history.map((h, i) => (
                <li key={i}>{h.at.slice(0, 16).replace('T', ' ')} · {h.entity_type} · imported {h.imported}, skipped {h.skipped}</li>
              ))}
            </ul>
          </div>
        )}
      </section>
    </div>
  );
}

export default OnboardingWizardPage;
