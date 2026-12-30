import { useState } from 'react';
import type { LayoutValidationDTO } from '../types/cutting';
import { formatINR } from '../utils/format';
import { planDxf } from '../utils/planDxf';

const labels = [
  'Net material cost (₹)',
  'Machine rate (₹/hour)',
  'Machine time (min)',
  'Labour & consumables (₹)',
  'Markup (%)',
];

function safeFilename(raw: string): string {
  return raw.replace(/[^a-zA-Z0-9_-]/g, '_').slice(0, 64) || 'layout';
}

export function PlanExports({
  layout,
  stock,
  financial,
}: {
  layout: LayoutValidationDTO;
  stock: string;
  financial: boolean;
}) {
  const [values, setValues] = useState(['', '', '', '', '0']);
  const [error, setError] = useState('');
  const ready =
    values.every((v) => v.trim() && Number.isFinite(+v) && +v >= 0 && +v <= 1e8) &&
    Number(values[4]) <= 1000;
  const cost = Number(values[0]) + (Number(values[1]) * Number(values[2])) / 60 + Number(values[3]);
  const total = cost * (1 + Number(values[4]) / 100);

  function download(content: string, suffix: string, mime: string) {
    const url = URL.createObjectURL(new Blob([content], { type: mime }));
    const a = document.createElement('a');
    a.href = url;
    a.download = `${safeFilename(stock)}${suffix}`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }

  return (
    <div className="space-y-2 rounded border border-steel-line p-2">
      <button
        type="button"
        className="font-semibold text-accent hover:underline"
        onClick={() => {
          try {
            download(planDxf(layout), '-parts-mm.dxf', 'application/dxf');
            setError('');
          } catch {
            setError('Cannot export these contours. Validate the layout again.');
          }
        }}
      >
        Download part contours · DXF
      </button>
      <p className="text-[11px] text-ink-muted">
        R12 polygon outlines in mm (CAD Y-up) for drawing review only. No toolpaths or kerf
        compensation.
      </p>
      {error && (
        <p role="alert" className="text-[11px] text-red-700">
          {error}
        </p>
      )}
      {financial && (
        <details>
          <summary className="cursor-pointer font-bold">Estimate job price</summary>
          <p className="my-2 text-[11px] text-ink-muted">
            Deduct reusable stock and scrap credit from material cost. Enter zero where applicable.
            Values reset on layout changes.
          </p>
          {labels.map((label, i) => (
            <label key={label} className="mb-2 block">
              {label}
              <input
                className="block w-full rounded border border-steel-strong p-1"
                type="number"
                min="0"
                max={i === 4 ? 1000 : 1e8}
                step="any"
                value={values[i]}
                onChange={(e) => setValues(values.map((v, j) => (i === j ? e.target.value : v)))}
              />
            </label>
          ))}
          {ready ? (
            <>
              <p>Job cost · {formatINR(cost)}</p>
              <p className="font-bold">Before tax · {formatINR(total)}</p>
              <button
                type="button"
                className="mt-2 text-accent hover:underline"
                onClick={() =>
                  download(
                    [
                      'TRACEROOT | Draft estimate | Before tax',
                      stock,
                      new Date().toISOString(),
                      ...layout.placed_summary.map((p) => `${p.name} | ${p.area_mm2} mm²`),
                      ...labels.map((label, i) => `${label} = ${values[i]}`),
                      `Job cost ${formatINR(cost)}`,
                      `Total before tax ${formatINR(total)}`,
                    ].join('\n'),
                    '-estimate.txt',
                    'text/plain;charset=utf-8',
                  )
                }
              >
                Download draft estimate
              </button>
            </>
          ) : (
            <p className="text-[11px] text-ink-muted">
              Enter non-negative values for all fields. Maximum markup 1,000%.
            </p>
          )}
        </details>
      )}
    </div>
  );
}
