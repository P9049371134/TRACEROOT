import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Printer } from 'lucide-react';
import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { exportBulkLabels } from '../api/identifiers';
import { useAuth } from '../context/AuthContext';
import type { CodeFormat } from '../types/identifiers';

export function BulkPrintPage() {
  const [sp] = useSearchParams();
  const { auth } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();
  const [idsText, setIdsText] = useState(sp.get('itemIds') ?? '');
  const [batchId, setBatchId] = useState(sp.get('batchId') ?? '');
  const [exportFormat, setExportFormat] = useState<'pdf' | 'zip_svg' | 'zip_png'>('pdf');
  const [codeFormat, setCodeFormat] = useState<CodeFormat>('QR');
  const [widthMm, setWidthMm] = useState(75);
  const [heightMm, setHeightMm] = useState(50);
  const [symbolSizeMm, setSymbolSizeMm] = useState(26);
  const [cols, setCols] = useState(2);
  const [rows, setRows] = useState(5);
  const [copyCount, setCopyCount] = useState(1);
  const [startPosition, setStartPosition] = useState(1);
  const [message, setMessage] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const exportMut = useMutation({
    mutationFn: () => {
      const materialIds = idsText
        .split(/[\s,;]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      return exportBulkLabels({
        material_item_ids: materialIds,
        batch_id: batchId.trim() || undefined,
        export_format: exportFormat,
        code_format: codeFormat,
        width_mm: widthMm,
        height_mm: heightMm,
        symbol_size_mm: symbolSizeMm,
        cols,
        rows,
        copy_count: copyCount,
        start_position: startPosition,
        show_border: true,
      });
    },
    onSuccess: async ({ blob, filename, warning: warn }) => {
      setErrMsg(null);
      setWarning(warn);
      setMessage(`Export generated: ${filename}`);
      await qc.invalidateQueries({ queryKey: ['identifiers', orgId] });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 3000);
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : 'Bulk export failed.'),
  });

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-bold text-navy">Bulk Label Printing & Export</h1>
        <p className="mt-0.5 text-xs text-ink-muted">
          Generate printable A4 sheet grids (PDF) or bulk vector/raster archives (ZIP of SVG or PNG).
          Existing active identifiers are reused automatically without creating duplicate serialized IDs.
        </p>
      </div>

      {message && (
        <div className="rounded border border-emerald-300 bg-emerald-50 p-2.5 text-xs text-emerald-900">
          {message}
        </div>
      )}
      {warning && (
        <div className="rounded border border-amber-300 bg-amber-50 p-2.5 text-xs text-amber-900">
          Warning: {warning}
        </div>
      )}
      {errMsg && (
        <div className="rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900" role="alert">
          {errMsg}
        </div>
      )}

      <form
        className="space-y-4 rounded border border-steel-line bg-white p-4 text-xs"
        onSubmit={(e) => {
          e.preventDefault();
          exportMut.mutate();
        }}
      >
        <div className="grid gap-3 md:grid-cols-2">
          <label className="space-y-1">
            <span className="font-semibold text-navy">Batch UUID (optional — exports all items in batch)</span>
            <input
              type="text"
              value={batchId}
              onChange={(e) => setBatchId(e.target.value)}
              placeholder="Paste batch UUID"
              className="w-full rounded border border-steel-strong px-2.5 py-1.5 font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-navy">Material Item UUIDs (comma / newline separated)</span>
            <textarea
              value={idsText}
              onChange={(e) => setIdsText(e.target.value)}
              rows={2}
              placeholder="Paste one or more material item UUIDs"
              className="w-full rounded border border-steel-strong px-2.5 py-1.5 font-mono"
            />
          </label>
        </div>

        <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-4">
          <label className="space-y-1">
            <span className="font-semibold text-navy">Export Format</span>
            <select
              value={exportFormat}
              onChange={(e) => setExportFormat(e.target.value as 'pdf' | 'zip_svg' | 'zip_png')}
              className="w-full rounded border border-steel-strong px-2.5 py-1.5"
            >
              <option value="pdf">Printable PDF Grid</option>
              <option value="zip_svg">ZIP of Vector SVGs</option>
              <option value="zip_png">ZIP of 300-DPI PNGs</option>
            </select>
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-navy">Symbology (for new codes)</span>
            <select
              value={codeFormat}
              onChange={(e) => setCodeFormat(e.target.value as CodeFormat)}
              className="w-full rounded border border-steel-strong px-2.5 py-1.5"
            >
              <option value="QR">QR Code</option>
              <option value="DATA_MATRIX">Data Matrix (ECC200)</option>
            </select>
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-navy">Label Width × Height (mm)</span>
            <div className="flex gap-1.5">
              <input
                type="number"
                value={widthMm}
                onChange={(e) => setWidthMm(Number(e.target.value))}
                className="w-full rounded border border-steel-strong px-2 py-1.5"
              />
              <input
                type="number"
                value={heightMm}
                onChange={(e) => setHeightMm(Number(e.target.value))}
                className="w-full rounded border border-steel-strong px-2 py-1.5"
              />
            </div>
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-navy">Symbol Size (mm)</span>
            <input
              type="number"
              value={symbolSizeMm}
              onChange={(e) => setSymbolSizeMm(Number(e.target.value))}
              className="w-full rounded border border-steel-strong px-2.5 py-1.5"
            />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-navy">Grid Columns × Rows</span>
            <div className="flex gap-1.5">
              <input
                type="number"
                min={1}
                max={10}
                value={cols}
                onChange={(e) => setCols(Number(e.target.value))}
                className="w-full rounded border border-steel-strong px-2 py-1.5"
              />
              <input
                type="number"
                min={1}
                max={20}
                value={rows}
                onChange={(e) => setRows(Number(e.target.value))}
                className="w-full rounded border border-steel-strong px-2 py-1.5"
              />
            </div>
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-navy">Copies per Label</span>
            <input
              type="number"
              min={1}
              max={20}
              value={copyCount}
              onChange={(e) => setCopyCount(Number(e.target.value))}
              className="w-full rounded border border-steel-strong px-2.5 py-1.5"
            />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-navy">Start Position (PDF sheet)</span>
            <input
              type="number"
              min={1}
              max={200}
              value={startPosition}
              onChange={(e) => setStartPosition(Number(e.target.value))}
              className="w-full rounded border border-steel-strong px-2.5 py-1.5"
            />
          </label>
        </div>

        {copyCount > 1 && (
          <div className="rounded border border-amber-300 bg-amber-50 p-2 text-amber-900">
            Printing {copyCount} copies of serialized labels creates physical duplicates — ensure
            reprinted labels are strictly controlled to prevent duplicate tagging.
          </div>
        )}

        <button
          type="submit"
          disabled={exportMut.isPending}
          className="inline-flex items-center gap-1.5 rounded bg-navy px-4 py-2 font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
        >
          <Printer className="h-3.5 w-3.5" />
          {exportMut.isPending ? 'Generating Export…' : 'Generate & Download'}
        </button>
      </form>
    </div>
  );
}
