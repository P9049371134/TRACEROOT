import { useMutation, useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { runRecallAnalysis, searchTraceability, traceabilityExportUrl } from '../api/traceability';
import { GenealogyGraph } from '../components/GenealogyGraph';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type { RecallImpactResponse } from '../types/traceability';
import { formatNumber } from '../utils/format';

export function RecallImpactPage() {
  const [sp] = useSearchParams();
  const { hasPermission } = useAuth();
  const canExport = hasPermission('traceability.export');

  const [sourceType, setSourceType] = useState(sp.get('sourceType') ?? 'HEAT_NUMBER');
  const [sourceValue, setSourceValue] = useState(sp.get('heat') ?? '');
  const [sourceId, setSourceId] = useState(sp.get('sourceId') ?? '');
  const [entityQuery, setEntityQuery] = useState('');
  const [selectedLabel, setSelectedLabel] = useState('');
  const [result, setResult] = useState<RecallImpactResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const searchQ = useQuery({
    queryKey: ['recall-entity-search', entityQuery],
    queryFn: () => searchTraceability(entityQuery.trim()),
    enabled: entityQuery.trim().length >= 2,
  });

  const matchingHits = (() => {
    const all = Object.values(searchQ.data?.groups ?? {}).flat();
    const filtered = all.filter((h) => h.entity_type === sourceType);
    return (filtered.length > 0 ? filtered : all).slice(0, 12);
  })();

  // Suggest matching identifier type automatically when operator enters a code in wrong dropdown!
  const suggestedType = (() => {
    const v = (sourceValue || entityQuery).trim().toUpperCase();
    if (v.startsWith('BAT-') && sourceType !== 'MATERIAL_BATCH') return 'MATERIAL_BATCH';
    if ((v.startsWith('MAT-') || v.startsWith('CMP-') || v.startsWith('REM-')) && sourceType !== 'MATERIAL_ITEM') return 'MATERIAL_ITEM';
    if (v.startsWith('HT-') && sourceType !== 'HEAT_NUMBER') return 'HEAT_NUMBER';
    if (v.startsWith('CERT-') && sourceType !== 'CERTIFICATE') return 'CERTIFICATE';
    if (v.startsWith('NCR-') && sourceType !== 'NCR') return 'NCR';
    return null;
  })();

  const mut = useMutation({
    mutationFn: (selectedBatchId?: string) =>
      runRecallAnalysis({
        source_type: sourceType,
        ...(sourceType === 'HEAT_NUMBER' || sourceType === 'SUPPLIER_LOT'
          ? { source_value: sourceValue.trim(), selected_batch_id: selectedBatchId }
          : { source_id: sourceId.trim() }),
      }),
    onSuccess: (res) => {
      setErr(null);
      setResult(res);
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Recall analysis failed.'),
  });

  const affectedIds = new Set((result?.affected_items ?? []).map((i) => i.material_item_id));

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-navy">Recall Impact Analysis</h1>
        <p className="mt-0.5 text-sm text-ink-muted">
          Read-only downstream traceability assessment. Does not modify inventory, quality status, or customer records.
        </p>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          mut.mutate(undefined);
        }}
        className="flex flex-wrap items-end gap-3 rounded-md border border-steel-line bg-white p-4 text-xs"
      >
        <label>
          <span className="font-semibold text-ink">Starting Source</span>
          <select
            value={sourceType}
            onChange={(e) => {
              setSourceType(e.target.value);
              setSourceId('');
              setSelectedLabel('');
              setResult(null);
            }}
            className="mt-1 block rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
          >
            <option value="HEAT_NUMBER">Heat Number</option>
            <option value="SUPPLIER_LOT">Supplier Lot Reference</option>
            <option value="MATERIAL_BATCH">Material Batch ID</option>
            <option value="MATERIAL_ITEM">Material Item ID</option>
            <option value="CERTIFICATE">Certificate ID</option>
            <option value="NCR">NCR ID</option>
            <option value="SUPPLIER">Supplier ID</option>
          </select>
        </label>

        {sourceType === 'HEAT_NUMBER' || sourceType === 'SUPPLIER_LOT' ? (
          <label className="min-w-[240px] flex-1">
            <span className="font-semibold text-ink">
              {sourceType === 'HEAT_NUMBER' ? 'Heat Number *' : 'Supplier Lot *'}
            </span>
            <input
              required
              value={sourceValue}
              onChange={(e) => setSourceValue(e.target.value)}
              placeholder="e.g. HT-SMP-2617"
              className="mt-1 w-full rounded border border-steel-strong px-3 py-1.5 font-mono text-sm"
            />
          </label>
        ) : (
          <div className="relative min-w-[280px] flex-1">
            <span className="font-semibold text-ink">Search {sourceType.replace(/_/g, ' ')} *</span>
            <input
              value={entityQuery}
              onChange={(e) => {
                setEntityQuery(e.target.value);
                setSourceId('');
                setSelectedLabel('');
              }}
              placeholder="Type e.g. BAT-000017, MAT-000001, CERT-000001…"
              className="mt-1 w-full rounded border border-steel-strong px-3 py-1.5 font-mono text-sm"
            />
            {selectedLabel && (
              <div className="mt-1 text-[11px] font-semibold text-emerald-800">Selected: {selectedLabel}</div>
            )}
            {!selectedLabel &&
              entityQuery.trim().length >= 2 &&
              matchingHits.length > 0 && (
                <div className="absolute z-20 mt-1 max-h-48 w-full overflow-y-auto rounded border border-steel-strong bg-white shadow-md">
                  {matchingHits.map((hit) => (
                      <button
                        key={`${hit.entity_type}-${hit.entity_id}`}
                        type="button"
                        onClick={() => {
                          setSourceId(hit.entity_id);
                          setSelectedLabel(`${hit.code} (${hit.entity_type.replace(/_/g, ' ')})`);
                          setEntityQuery(hit.code);
                          if (
                            hit.entity_type === 'MATERIAL_BATCH' ||
                            hit.entity_type === 'MATERIAL_ITEM' ||
                            hit.entity_type === 'CERTIFICATE' ||
                            hit.entity_type === 'NCR' ||
                            hit.entity_type === 'SUPPLIER'
                          ) {
                            setSourceType(hit.entity_type);
                          }
                        }}
                        className="flex w-full items-center justify-between px-3 py-1.5 text-left text-xs hover:bg-steel/60"
                      >
                        <span className="font-mono font-bold text-navy">{hit.code}</span>
                        <span className="text-[10px] text-ink-muted">
                          {hit.title ?? hit.entity_type}
                        </span>
                      </button>
                    ))}
                </div>
              )}
            {searchQ.isError && (
              <div role="alert" className="mt-1 text-[11px] text-status-err">Search unavailable.</div>
            )}
          </div>
        )}

        {suggestedType && (
          <button
            type="button"
            onClick={() => {
              setSourceType(suggestedType);
              if (suggestedType !== 'HEAT_NUMBER' && sourceValue) {
                setEntityQuery(sourceValue);
                setSourceValue('');
              }
            }}
            className="rounded border border-amber-400 bg-amber-50 px-2.5 py-1.5 text-[11px] font-semibold text-amber-900 hover:bg-amber-100"
          >
            Switch to {suggestedType.replace(/_/g, ' ')}?
          </button>
        )}

        <button
          type="submit"
          disabled={
            mut.isPending ||
            (sourceType === 'HEAT_NUMBER' || sourceType === 'SUPPLIER_LOT'
              ? !sourceValue.trim()
              : !sourceId.trim())
          }
          className="rounded bg-navy px-4 py-2 text-xs font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
        >
          {mut.isPending ? 'Analysing…' : 'Analyse Impact'}
        </button>
      </form>

      {err && <div className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-sm text-[#8f1d1d]">{err}</div>}

      {result && (
        <div className="space-y-4">
          <div className="rounded border border-[#1b2538]/20 bg-[#f8fafc] px-4 py-2 text-xs font-medium text-navy">
            {result.read_only_notice}
          </div>

          {result.warnings.map((w, i) => (
            <div key={i} className="rounded border border-[#f59e0b]/40 bg-[#fffbeb] px-4 py-2 text-xs text-[#92400e]">
              {w}
            </div>
          ))}

          {result.ambiguous_heat_number && result.matching_batches.length > 0 && (
            <section className="rounded-md border border-[#f59e0b] bg-white p-4 text-xs">
              <h2 className="mb-2 text-sm font-bold text-navy">Select Specific Batch to Analyse</h2>
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                    <th className="px-3 py-2">Batch</th>
                    <th className="px-3 py-2">Heat No</th>
                    <th className="px-3 py-2">Supplier</th>
                    <th className="px-3 py-2">Grade</th>
                    <th className="px-3 py-2">Received</th>
                    <th className="px-3 py-2">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {result.matching_batches.map((b) => (
                    <tr key={b.batch_id} className="border-b border-steel-bg">
                      <td className="px-3 py-2 font-mono font-semibold">{b.batch_code}</td>
                      <td className="px-3 py-2 font-mono">{b.heat_number}</td>
                      <td className="px-3 py-2">{b.supplier_name ?? '—'}</td>
                      <td className="px-3 py-2">{b.grade_name}</td>
                      <td className="px-3 py-2 font-mono">{b.received_date}</td>
                      <td className="px-3 py-2">
                        <button
                          type="button"
                          disabled={mut.isPending}
                          onClick={() => mut.mutate(b.batch_id)}
                          className="font-semibold text-accent hover:underline disabled:opacity-40"
                        >
                          Select &amp; Analyse
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}

          {!result.ambiguous_heat_number && (
            <>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
                <div className="rounded-md border border-steel-line bg-white p-3">
                  <div className="text-[11px] uppercase text-ink-muted">Affected Materials</div>
                  <div className="mt-1 text-xl font-bold text-navy">{result.summary_counts.affected_items ?? 0}</div>
                </div>
                <div className="rounded-md border border-steel-line bg-white p-3">
                  <div className="text-[11px] uppercase text-ink-muted">Confirmed Direct</div>
                  <div className="mt-1 text-xl font-bold text-[#991b1b]">{result.summary_counts.confirmed_direct ?? 0}</div>
                </div>
                <div className="rounded-md border border-steel-line bg-white p-3">
                  <div className="text-[11px] uppercase text-ink-muted">Potentially Affected</div>
                  <div className="mt-1 text-xl font-bold text-[#92400e]">{result.summary_counts.potentially_affected ?? 0}</div>
                </div>
                <div className="rounded-md border border-steel-line bg-white p-3">
                  <div className="text-[11px] uppercase text-ink-muted">Current Installs</div>
                  <div className="mt-1 text-xl font-bold text-[#5b21b6]">{result.summary_counts.current_installations ?? 0}</div>
                </div>
                <div className="rounded-md border border-steel-line bg-white p-3">
                  <div className="text-[11px] uppercase text-ink-muted">Historical Installs</div>
                  <div className="mt-1 text-xl font-bold text-ink-muted">{result.summary_counts.historical_installations ?? 0}</div>
                </div>
              </div>

              {canExport && result.graph && (() => {
                const rg = result.graph;
                return (
                <div className="flex items-center gap-2 text-xs">
                  <span className="font-semibold text-ink-muted">Export Impact Report:</span>
                  {(['csv', 'xlsx', 'pdf'] as const).map((fmt) => (
                    <a
                      key={fmt}
                      href={traceabilityExportUrl(
                        'recall',
                        rg.root_entity_type,
                        rg.root_entity_id,
                        fmt,
                      )}
                      className="rounded border border-steel-strong bg-white px-2.5 py-1 font-semibold uppercase text-navy hover:bg-steel"
                    >
                      {fmt}
                    </a>
                  ))}
                </div>
                );
              })()}

              <section className="overflow-x-auto rounded-md border border-steel-line bg-white">
                <h2 className="border-b border-steel-line px-4 py-2.5 text-sm font-bold text-navy">
                  Affected Material Items ({result.affected_items.length})
                </h2>
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                      <th className="px-3 py-2">Material</th>
                      <th className="px-3 py-2">Batch / Heat</th>
                      <th className="px-3 py-2">Impact</th>
                      <th className="px-3 py-2">Quality</th>
                      <th className="px-3 py-2">Avail</th>
                      <th className="px-3 py-2">Reserved</th>
                      <th className="px-3 py-2">Issued</th>
                      <th className="px-3 py-2">Quar.</th>
                      <th className="px-3 py-2">Consumed</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.affected_items.map((it) => (
                      <tr key={it.material_item_id} className="border-b border-steel-bg">
                        <td className="px-3 py-2 font-mono font-semibold">
                          <Link to={`/inventory/items/${it.material_item_id}`} className="text-accent hover:underline">
                            {it.material_code}
                          </Link>
                        </td>
                        <td className="px-3 py-2 font-mono">{it.batch_code} · {it.heat_number}</td>
                        <td className="px-3 py-2">
                          <StatusBadge tone={it.impact_class === 'CONFIRMED_DIRECT' ? 'err' : 'warn'}>
                            {it.impact_class.replace(/_/g, ' ')}
                          </StatusBadge>
                        </td>
                        <td className="px-3 py-2">{it.quality_status}</td>
                        <td className="px-3 py-2 font-mono">{formatNumber(it.available_qty)} {it.unit}</td>
                        <td className="px-3 py-2 font-mono">{formatNumber(it.reserved_qty)}</td>
                        <td className="px-3 py-2 font-mono">{formatNumber(it.issued_qty)}</td>
                        <td className="px-3 py-2 font-mono">{formatNumber(it.quarantined_qty)}</td>
                        <td className="px-3 py-2 font-mono">{formatNumber(it.consumed_qty)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>

              {result.affected_products.length > 0 && (
                <section className="overflow-x-auto rounded-md border border-steel-line bg-white">
                  <h2 className="border-b border-steel-line px-4 py-2.5 text-sm font-bold text-navy">
                    Affected Product Installations
                  </h2>
                  <table className="w-full border-collapse text-left text-xs">
                    <thead>
                      <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                        <th className="px-3 py-2">Product</th>
                        <th className="px-3 py-2">Serial</th>
                        <th className="px-3 py-2">Material</th>
                        <th className="px-3 py-2">Position</th>
                        <th className="px-3 py-2">Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {result.affected_products.map((p) => (
                        <tr key={p.assignment_id} className="border-b border-steel-bg">
                          <td className="px-3 py-2 font-semibold text-navy">{p.product_code} — {p.product_name}</td>
                          <td className="px-3 py-2 font-mono">{p.serial_number ?? '—'}</td>
                          <td className="px-3 py-2 font-mono">{p.material_code}</td>
                          <td className="px-3 py-2">{p.position_label}</td>
                          <td className="px-3 py-2">
                            <StatusBadge tone={p.is_current ? 'err' : 'neutral'}>
                              {p.is_current ? 'CURRENT' : 'HISTORICAL'} ({p.assignment_status})
                            </StatusBadge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </section>
              )}

              {result.graph && (
                <section className="space-y-2">
                  <h2 className="text-sm font-bold text-navy">Highlighted Impact Graph</h2>
                  <GenealogyGraph graph={result.graph} highlightAffectedIds={affectedIds} />
                </section>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
