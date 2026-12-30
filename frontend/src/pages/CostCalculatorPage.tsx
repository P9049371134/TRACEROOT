import { useMutation, useQuery } from '@tanstack/react-query';
import { Calculator, FilePlus2 } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  createQuotation,
  estimateCost,
  estimateFromNesting,
  fetchMachines,
  type CostEstimateResultDTO,
  type NestingCostEstimateDTO,
} from '../api/commercial';
import { fetchParties } from '../api/inventory';
import { formatINR } from '../utils/format';

export function CostCalculatorPage() {
  const [searchParams] = useSearchParams();
  const [quantity, setQuantity] = useState('10');
  const [supplyMode, setSupplyMode] = useState<'FACTORY_INVENTORY' | 'REMNANT' | 'CUSTOMER_SUPPLIED'>('FACTORY_INVENTORY');
  const [materialCost, setMaterialCost] = useState('350');
  const [scrapWt, setScrapWt] = useState('0.5');
  const [scrapRate, setScrapRate] = useState('38');
  const [perimeterMm, setPerimeterMm] = useState('1200');
  const [speedMmMin, setSpeedMmMin] = useState('1800');
  const [pierceCount, setPierceCount] = useState('4');
  const [pierceSec, setPierceSec] = useState('2');
  const [pierceCost, setPierceCost] = useState('3');
  const [setupCost, setSetupCost] = useState('250');
  const [hourlyRate, setHourlyRate] = useState('1400');
  const [elecRate, setElecRate] = useState('220');
  const [labourRate, setLabourRate] = useState('250');
  const [incElec, setIncElec] = useState(true);
  const [incLabour, setIncLabour] = useState(false);
  const [overheadPct, setOverheadPct] = useState('8');
  const [pricingMode, setPricingMode] = useState<'MARGIN' | 'MARKUP'>('MARGIN');
  const [targetPct, setTargetPct] = useState('22');
  const [itemDesc, setItemDesc] = useState('Laser-cut Component');
  const [customerId, setCustomerId] = useState('');
  const [selectedMachineId, setSelectedMachineId] = useState('');
  const [nestingRes, setNestingRes] = useState<NestingCostEstimateDTO | null>(null);
  const [createdQuote, setCreatedQuote] = useState<{ id: string; code: string } | null>(null);
  const [res, setRes] = useState<CostEstimateResultDTO | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const nestingJobId = searchParams.get('nestingJobId');
  const candidateIndex = Number(searchParams.get('candidateIndex') ?? '0');

  const machinesQ = useQuery({ queryKey: ['machines'], queryFn: fetchMachines });
  const customersQ = useQuery({ queryKey: ['customers-cost'], queryFn: () => fetchParties('customers', { page: 1 }) });

  const nestCalcMut = useMutation({
    mutationFn: (overrideMachineId?: string) =>
      estimateFromNesting({
        nesting_job_id: nestingJobId,
        candidate_index: Number.isFinite(candidateIndex) ? candidateIndex : 0,
        machine_profile_id: (overrideMachineId ?? selectedMachineId) || null,
        cutting_speed_mm_per_min: Number(speedMmMin) || 1800,
        scrap_recovery_rate_per_kg_inr: Number(scrapRate) || 0,
        overhead_pct: Number(overheadPct) || 0,
        pricing_mode: pricingMode,
        target_pct: Number(targetPct) || 20,
      }),
    onSuccess: (data) => {
      setNestingRes(data);
      setErr(null);
    },
    onError: (e: Error) => setErr(e.message),
  });

  useEffect(() => {
    const pm = searchParams.get('perimeterMm');
    const pc = searchParams.get('pierceCount');
    const qt = searchParams.get('qty');
    const desc = searchParams.get('desc');
    const mc = searchParams.get('materialCost');
    if (pm) setPerimeterMm(pm);
    if (pc) setPierceCount(pc);
    if (qt) setQuantity(qt);
    if (desc) setItemDesc(desc);
    if (mc) setMaterialCost(mc);
    if (nestingJobId) {
      nestCalcMut.mutate('');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  const quoteMut = useMutation({
    mutationFn: () => {
      if (nestingRes) {
        return createQuotation({
          customer_id: customerId,
          tax_name: 'GST',
          tax_rate_pct: 18,
          is_demo: nestingRes.source.is_demo,
          notes: `Authoritative costing from ${nestingRes.source.nesting_job_code} (${nestingRes.source.strategy ?? 'AUTO'})`,
          lines: nestingRes.components.map((c) => ({
            description: `${c.label} (${nestingRes.source.nesting_job_code})`,
            quantity: c.quantity,
            unit: 'pcs',
            supply_mode: 'FACTORY_INVENTORY',
            machine_profile_id: nestingRes.source.machine_profile_id,
            unit_internal_cost_inr: Number(c.estimate.unit_internal_cost_inr),
            pricing_mode: pricingMode,
            target_pct: Number(targetPct),
            unit_price_inr: Number(c.estimate.unit_price_inr),
            cost_breakdown_json: {
              source: nestingRes.source,
              part_id: c.part_id,
              unit_area_mm2: c.unit_area_mm2,
              unit_perimeter_mm: c.unit_perimeter_mm,
              pierces_per_unit: c.pierces_per_unit,
              estimate: c.estimate,
            },
          })),
        });
      }
      if (!res) throw new Error('Calculate cost first.');
      return createQuotation({
        customer_id: customerId,
        tax_name: 'GST',
        tax_rate_pct: 18,
        lines: [
          {
            description: itemDesc.trim() || 'Calculated Manufacturing Item',
            quantity: Number(res.quantity),
            unit: 'pcs',
            supply_mode: supplyMode,
            machine_profile_id: selectedMachineId || null,
            unit_internal_cost_inr: Number(res.unit_internal_cost_inr),
            pricing_mode: pricingMode,
            target_pct: Number(targetPct),
            unit_price_inr: Number(res.unit_price_inr),
            cost_breakdown_json: res,
          },
        ],
      });
    },
    onSuccess: (q) => setCreatedQuote({ id: q.id, code: q.code }),
    onError: (e: Error) => setErr(e.message),
  });

  const calcMut = useMutation({
    mutationFn: () =>
      estimateCost({
        quantity: Number(quantity),
        supply_mode: supplyMode,
        material_cost_per_unit_inr: Number(materialCost),
        scrap_weight_kg_per_unit: Number(scrapWt),
        scrap_recovery_rate_per_kg_inr: Number(scrapRate),
        cutting_perimeter_mm: Number(perimeterMm),
        cutting_speed_mm_per_min: Number(speedMmMin),
        pierce_count: Number(pierceCount),
        piercing_time_sec: Number(pierceSec),
        piercing_cost_inr: Number(pierceCost),
        setup_cost_inr: Number(setupCost),
        hourly_operating_cost_inr: Number(hourlyRate),
        electricity_cost_per_hr_inr: Number(elecRate),
        labour_cost_per_hr_inr: Number(labourRate),
        includes_in_hourly: { electricity: incElec, labour: incLabour },
        overhead_pct: Number(overheadPct),
        pricing_mode: pricingMode,
        target_pct: Number(targetPct),
      }),
    onSuccess: (data) => {
      setRes(data);
      setErr(null);
    },
    onError: (e: Error) => setErr(e.message),
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy dark:text-white">Manufacturing Cost Calculator</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Exact Decimal costing separating profit margin from markup, with anti-double-counting hourly-rate flags.
          </p>
        </div>
        <button
          type="button"
          onClick={() => (nestingJobId ? nestCalcMut.mutate(selectedMachineId) : calcMut.mutate())}
          disabled={calcMut.isPending || nestCalcMut.isPending}
          className="inline-flex items-center gap-1.5 rounded bg-[#10b981] px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-600"
        >
          <Calculator className="h-3.5 w-3.5" /> {nestingJobId ? 'Recalculate from Nesting' : 'Calculate Cost'}
        </button>
      </div>

      {err && <div className="rounded border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-900">{err}</div>}

      {nestingRes && (
        <section className="space-y-3 rounded-md border border-[#10b981] bg-emerald-50/40 p-4 text-xs dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold text-navy dark:text-white">
                Authoritative Nesting Costing — {nestingRes.source.nesting_job_code} ({nestingRes.source.strategy})
              </h2>
              <p className="text-ink-muted">
                {nestingRes.sheet_summary.sheets_used} sheet(s) · {nestingRes.sheet_summary.utilization_pct}% utilization · Per-component perimeter, hole pierces &amp; area-allocated material cost (no average perimeter substitution).
              </p>
            </div>
            {nestingRes.source.has_unknown_material_cost && (
              <span className="rounded bg-amber-100 px-2 py-1 font-semibold text-amber-900">
                Missing inventory material cost on 1+ sheet(s) — treated as ₹0
              </span>
            )}
          </div>
          <div className="overflow-x-auto rounded border border-steel-line bg-white dark:border-slate-700 dark:bg-slate-950">
            <table className="w-full text-left font-mono text-[11px]">
              <thead className="bg-steel-bg font-sans uppercase text-ink-muted">
                <tr>
                  <th className="px-2 py-1.5">Component</th>
                  <th className="px-2 py-1.5 text-right">Qty</th>
                  <th className="px-2 py-1.5 text-right">Area (mm²)</th>
                  <th className="px-2 py-1.5 text-right">Perim (mm)</th>
                  <th className="px-2 py-1.5 text-right">Pierces/u</th>
                  <th className="px-2 py-1.5 text-right">Mat. Cost</th>
                  <th className="px-2 py-1.5 text-right">Internal/u</th>
                  <th className="px-2 py-1.5 text-right">Price/u</th>
                </tr>
              </thead>
              <tbody>
                {nestingRes.components.map((c) => (
                  <tr key={`${c.part_id}-${c.label}`} className="border-t border-steel-bg">
                    <td className="px-2 py-1.5 font-sans font-semibold text-navy dark:text-white">{c.label}</td>
                    <td className="px-2 py-1.5 text-right">{c.quantity}</td>
                    <td className="px-2 py-1.5 text-right">{c.unit_area_mm2}</td>
                    <td className="px-2 py-1.5 text-right">{c.unit_perimeter_mm}</td>
                    <td className="px-2 py-1.5 text-right">{c.pierces_per_unit}</td>
                    <td className="px-2 py-1.5 text-right">{formatINR(c.estimate.material_cost_inr)}</td>
                    <td className="px-2 py-1.5 text-right">{formatINR(c.estimate.unit_internal_cost_inr)}</td>
                    <td className="px-2 py-1.5 text-right font-bold text-[#065f46]">{formatINR(c.estimate.unit_price_inr)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="grid gap-2 sm:grid-cols-6 font-mono">
            <div className="rounded bg-white p-2 dark:bg-slate-950"><div className="font-sans text-[10px] uppercase text-ink-muted">Material Cost</div><div className="font-bold text-navy dark:text-white">{formatINR(nestingRes.totals.material_cost_inr)}</div></div>
            <div className="rounded bg-white p-2 dark:bg-slate-950"><div className="font-sans text-[10px] uppercase text-ink-muted">Scrap Credit</div><div className="font-bold text-amber-800">- {formatINR(nestingRes.totals.scrap_recovery_credit_inr)}</div></div>
            <div className="rounded bg-white p-2 dark:bg-slate-950"><div className="font-sans text-[10px] uppercase text-ink-muted">Total Internal</div><div className="font-bold text-navy dark:text-white">{formatINR(nestingRes.totals.total_internal_cost_inr)}</div></div>
            <div className="rounded bg-white p-2 dark:bg-slate-950"><div className="font-sans text-[10px] uppercase text-ink-muted">Total Price</div><div className="font-bold text-[#065f46]">{formatINR(nestingRes.totals.total_price_inr)}</div></div>
            <div className="rounded bg-white p-2 dark:bg-slate-950"><div className="font-sans text-[10px] uppercase text-ink-muted">Run Time</div><div className="font-bold text-navy dark:text-white">{nestingRes.totals.total_run_minutes} min</div></div>
            <div className="rounded bg-white p-2 dark:bg-slate-950"><div className="font-sans text-[10px] uppercase text-ink-muted">Margin / Markup</div><div className="font-bold text-navy dark:text-white">{nestingRes.totals.actual_margin_pct ?? '—'}% / {nestingRes.totals.actual_markup_pct ?? '—'}%</div></div>
          </div>
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <select value={customerId} onChange={(e) => setCustomerId(e.target.value)} className="rounded border border-steel-strong bg-white px-2 py-1.5 text-xs">
              <option value="">Select customer to create multi-line quotation…</option>
              {(customersQ.data?.items ?? []).map((c) => <option key={c.id} value={c.id}>{c.company_name}</option>)}
            </select>
            <button
              type="button"
              disabled={!customerId || quoteMut.isPending}
              onClick={() => quoteMut.mutate()}
              className="inline-flex items-center gap-1.5 rounded bg-navy px-3 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
            >
              <FilePlus2 className="h-3.5 w-3.5" /> Create Quotation ({nestingRes.components.length} line(s))
            </button>
            {createdQuote && (
              <span className="text-emerald-900">
                Created <strong>{createdQuote.code}</strong>. <Link to="/commercial/quotations" className="underline">View →</Link>
              </span>
            )}
          </div>
        </section>
      )}

      <div className="grid gap-4 lg:grid-cols-12">
        <section className="grid gap-3 rounded-md border border-steel-line bg-white p-4 text-xs sm:grid-cols-2 dark:border-slate-700 dark:bg-slate-900 lg:col-span-7">
          <label className="block sm:col-span-2">
            <span className="font-semibold">Item Description</span>
            <input value={itemDesc} onChange={(e) => setItemDesc(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5" />
          </label>
          {(machinesQ.data ?? []).length > 0 && (
            <label className="block sm:col-span-2">
              <span className="font-semibold">Auto-Fill from Machine Rate Profile</span>
              <select
                value={selectedMachineId}
                onChange={(e) => {
                  setSelectedMachineId(e.target.value);
                  const m = (machinesQ.data ?? []).find((x) => x.id === e.target.value);
                  if (!m) return;
                  setHourlyRate(m.hourly_operating_cost_inr);
                  setSetupCost(m.setup_cost_inr);
                  setPierceSec(m.piercing_time_sec);
                  setPierceCost(m.piercing_cost_inr);
                  setElecRate(m.electricity_cost_per_hr_inr);
                  setLabourRate(m.labour_cost_per_hr_inr);
                  setIncElec(Boolean(m.includes_in_hourly?.electricity));
                  setIncLabour(Boolean(m.includes_in_hourly?.labour));
                  if (nestingJobId) {
                    nestCalcMut.mutate(e.target.value);
                  }
                }}
                className="mt-1 w-full rounded border border-steel-strong bg-white px-2 py-1.5"
              >
                <option value="">Select machine profile to load rates…</option>
                {(machinesQ.data ?? []).map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.code} — {m.name} ({formatINR(m.hourly_operating_cost_inr)}/hr)
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="block"><span className="font-semibold">Quantity</span><input type="number" value={quantity} onChange={(e) => setQuantity(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5" /></label>
          <label className="block"><span className="font-semibold">Material Supply Mode</span><select value={supplyMode} onChange={(e) => setSupplyMode(e.target.value as typeof supplyMode)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2 py-1.5"><option value="FACTORY_INVENTORY">Factory Inventory</option><option value="REMNANT">Reusable Remnant</option><option value="CUSTOMER_SUPPLIED">Customer-Supplied (₹0)</option></select></label>
          <label className="block"><span className="font-semibold">Material Cost / Unit (INR)</span><input type="number" value={materialCost} onChange={(e) => setMaterialCost(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5" /></label>
          <label className="block"><span className="font-semibold">Scrap Recovery (kg/unit × ₹/kg)</span><div className="mt-1 flex gap-1.5"><input type="number" value={scrapWt} onChange={(e) => setScrapWt(e.target.value)} className="w-1/2 rounded border border-steel-strong px-2 py-1.5" /><input type="number" value={scrapRate} onChange={(e) => setScrapRate(e.target.value)} className="w-1/2 rounded border border-steel-strong px-2 py-1.5" /></div></label>
          <label className="block"><span className="font-semibold">Cut Perimeter (mm)</span><input type="number" value={perimeterMm} onChange={(e) => setPerimeterMm(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5" /></label>
          <label className="block"><span className="font-semibold">Cut Speed (mm/min)</span><input type="number" value={speedMmMin} onChange={(e) => setSpeedMmMin(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5" /></label>
          <label className="block"><span className="font-semibold">Pierces / Unit &amp; Time (s)</span><div className="mt-1 flex gap-1.5"><input type="number" value={pierceCount} onChange={(e) => setPierceCount(e.target.value)} className="w-1/3 rounded border border-steel-strong px-2 py-1.5" /><input type="number" value={pierceSec} onChange={(e) => setPierceSec(e.target.value)} className="w-1/3 rounded border border-steel-strong px-2 py-1.5" /><input type="number" value={pierceCost} onChange={(e) => setPierceCost(e.target.value)} className="w-1/3 rounded border border-steel-strong px-2 py-1.5" title="INR per pierce" /></div></label>
          <label className="block"><span className="font-semibold">Setup Cost (INR)</span><input type="number" value={setupCost} onChange={(e) => setSetupCost(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5" /></label>
          <label className="block"><span className="font-semibold">Machine Rate (INR/hr)</span><input type="number" value={hourlyRate} onChange={(e) => setHourlyRate(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5" /></label>
          <label className="block"><span className="font-semibold">Overhead (%)</span><input type="number" value={overheadPct} onChange={(e) => setOverheadPct(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5" /></label>
          <div className="space-y-1"><label className="flex items-center gap-1.5"><input type="checkbox" checked={incElec} onChange={(e) => setIncElec(e.target.checked)} /> Electricity included in hourly rate</label><input type="number" value={elecRate} disabled={incElec} onChange={(e) => setElecRate(e.target.value)} className="w-full rounded border border-steel-strong px-2 py-1 disabled:opacity-50" placeholder="Elec INR/hr" /></div>
          <div className="space-y-1"><label className="flex items-center gap-1.5"><input type="checkbox" checked={incLabour} onChange={(e) => setIncLabour(e.target.checked)} /> Labour included in hourly rate</label><input type="number" value={labourRate} disabled={incLabour} onChange={(e) => setLabourRate(e.target.value)} className="w-full rounded border border-steel-strong px-2 py-1 disabled:opacity-50" placeholder="Labour INR/hr" /></div>
          <label className="block"><span className="font-semibold">Pricing Method</span><select value={pricingMode} onChange={(e) => setPricingMode(e.target.value as typeof pricingMode)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2 py-1.5"><option value="MARGIN">Profit Margin (cost / (1 - m))</option><option value="MARKUP">Markup (cost × (1 + k))</option></select></label>
          <label className="block"><span className="font-semibold">Target %</span><input type="number" value={targetPct} onChange={(e) => setTargetPct(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5" /></label>
        </section>

        <section className="rounded-md border border-steel-line bg-white p-4 text-xs dark:border-slate-700 dark:bg-slate-900 lg:col-span-5">
          <h2 className="text-sm font-semibold text-navy dark:text-white">Transparent Cost Breakdown</h2>
          {!res ? (
            <p className="py-12 text-center text-ink-muted">Click <strong>Calculate Cost</strong> to view exact INR breakdown.</p>
          ) : (
            <div className="mt-3 space-y-1.5 font-mono">
              {[
                ['Material Cost', formatINR(res.material_cost_inr)],
                ['Scrap Recovery Credit', `- ${formatINR(res.scrap_recovery_credit_inr)}`],
                ['Setup Cost', formatINR(res.setup_cost_inr)],
                ['Machine Operating', formatINR(res.machine_operating_cost_inr)],
                ['Electricity', formatINR(res.electricity_cost_inr)],
                ['Labour', formatINR(res.labour_cost_inr)],
                ['Piercing', formatINR(res.piercing_cost_inr)],
                ['Overhead', formatINR(res.overhead_inr)],
              ].map(([l, v]) => (
                <div key={l} className="flex justify-between border-b border-steel-bg py-1"><span className="font-sans text-ink-muted">{l}</span><span>{v}</span></div>
              ))}
              <div className="flex justify-between pt-2 text-sm font-bold text-navy dark:text-white"><span className="font-sans">Total Internal Cost</span><span>{formatINR(res.total_internal_cost_inr)}</span></div>
              <div className="flex justify-between text-xs text-ink-muted"><span className="font-sans">Unit Internal Cost</span><span>{formatINR(res.unit_internal_cost_inr)}</span></div>
              <div className="mt-2 rounded bg-emerald-50 p-3 text-emerald-950">
                <div className="flex justify-between text-sm font-bold"><span className="font-sans">Recommended Unit Price</span><span>{formatINR(res.unit_price_inr)}</span></div>
                <div className="mt-1 flex justify-between font-bold"><span className="font-sans">Line Total</span><span>{formatINR(res.line_total_inr)}</span></div>
                <div className="mt-1 text-[11px]">
                  Profit: {formatINR(res.profit_inr)} · Margin: {res.actual_margin_pct ?? '—'}% · Markup: {res.actual_markup_pct ?? '—'}%
                </div>
              </div>
              {res.excluded_double_count_categories.length > 0 && (
                <div className="pt-1 font-sans text-[11px] text-ink-muted">
                  Excluded from separate add-on (already in hourly rate): {res.excluded_double_count_categories.join(', ')}
                </div>
              )}
              <div className="mt-3 space-y-2 border-t border-steel-bg pt-3 font-sans">
                <select value={customerId} onChange={(e) => setCustomerId(e.target.value)} className="w-full rounded border border-steel-strong bg-white px-2 py-1.5 text-xs">
                  <option value="">Select customer to create quotation…</option>
                  {(customersQ.data?.items ?? []).map((c) => <option key={c.id} value={c.id}>{c.company_name}</option>)}
                </select>
                <button
                  type="button"
                  disabled={!customerId || quoteMut.isPending}
                  onClick={() => quoteMut.mutate()}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded bg-navy px-3 py-2 text-xs font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
                >
                  <FilePlus2 className="h-3.5 w-3.5" /> Create Quotation from Estimate
                </button>
                {createdQuote && (
                  <div className="rounded bg-emerald-50 p-2 text-emerald-900">
                    Created <strong>{createdQuote.code}</strong>.{' '}
                    <Link to="/commercial/quotations" className="underline">View in Quotations →</Link>
                  </div>
                )}
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

export default CostCalculatorPage;
