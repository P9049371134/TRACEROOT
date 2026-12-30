import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  Copy,
  Download,
  Pencil,
  Printer,
  RotateCcw,
  Save,
  X,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import {
  createLabelTemplate,
  duplicateLabelTemplate,
  identifierPdfUrl,
  listIdentifiers,
  listLabelTemplates,
  previewLabelLayout,
  updateLabelTemplate,
} from '../api/identifiers';
import { useAuth } from '../context/AuthContext';
import type {
  CodeFormat,
  LabelLayoutMode,
  LabelTemplateDTO,
  PrinterDpi,
} from '../types/identifiers';

const PT_TO_MM = 25.4 / 72;

interface LabelPreset {
  key: string;
  label: string;
  w: number;
  h: number;
  sym: number;
  margin: number;
  fontPt: number;
  layoutMode: LabelLayoutMode;
  fields: string[];
  cat: string;
}

const PRESETS: LabelPreset[] = [
  {
    key: '20x20',
    label: '20 × 20 mm (Small part)',
    w: 20,
    h: 20,
    sym: 13,
    margin: 1.2,
    fontPt: 5,
    layoutMode: 'VERTICAL',
    fields: ['code'],
    cat: 'COMPONENT',
  },
  {
    key: '25x25',
    label: '25 × 25 mm (Compact)',
    w: 25,
    h: 25,
    sym: 16.5,
    margin: 1.5,
    fontPt: 5.5,
    layoutMode: 'VERTICAL',
    fields: ['code'],
    cat: 'COMPONENT',
  },
  {
    key: '30x30',
    label: '30 × 30 mm (Standard part)',
    w: 30,
    h: 30,
    sym: 18,
    margin: 1.5,
    fontPt: 5.5,
    layoutMode: 'VERTICAL',
    fields: ['code', 'grade'],
    cat: 'COMPONENT',
  },
  {
    key: '50x30',
    label: '50 × 30 mm (Rack / Bin)',
    w: 50,
    h: 30,
    sym: 22,
    margin: 2,
    fontPt: 7,
    layoutMode: 'HORIZONTAL',
    fields: ['code', 'grade', 'batch', 'heat'],
    cat: 'WAREHOUSE',
  },
  {
    key: '75x50',
    label: '75 × 50 mm (Material sheet)',
    w: 75,
    h: 50,
    sym: 30,
    margin: 2.5,
    fontPt: 8,
    layoutMode: 'HORIZONTAL',
    fields: ['code', 'factory_name', 'grade', 'batch', 'heat'],
    cat: 'SHEET',
  },
  {
    key: '100x50',
    label: '100 × 50 mm (Batch / Dispatch)',
    w: 100,
    h: 50,
    sym: 38,
    margin: 3,
    fontPt: 9,
    layoutMode: 'HORIZONTAL',
    fields: ['code', 'factory_name', 'grade', 'batch', 'heat', 'dimensions'],
    cat: 'BATCH',
  },
];

const FIELD_OPTIONS = [
  { key: 'code', label: 'Material / Target ID' },
  { key: 'factory_name', label: 'Factory Name' },
  { key: 'grade', label: 'Material Grade' },
  { key: 'batch', label: 'Batch Code' },
  { key: 'heat', label: 'Heat Number' },
  { key: 'dimensions', label: 'Dimensions (mm)' },
];

function svgToDataUri(svg: string): string {
  const bytes = new TextEncoder().encode(svg);
  let bin = '';
  for (const b of bytes) bin += String.fromCharCode(b);
  return `data:image/svg+xml;base64,${btoa(bin)}`;
}

function deriveTemplateMode(t: LabelTemplateDTO): LabelLayoutMode {
  if (!t.fields.length) return 'CODE_ONLY';
  if (t.alignment === 'CENTER' && t.orientation === 'PORTRAIT') return 'VERTICAL';
  if (t.alignment === 'LEFT' && t.orientation === 'LANDSCAPE') return 'AUTO';
  return t.orientation === 'PORTRAIT' ? 'VERTICAL' : 'HORIZONTAL';
}

export function LabelDesignerPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const canDesign = hasPermission('labels.design');
  const canPrint = hasPermission('labels.print');
  const qc = useQueryClient();

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingCode, setEditingCode] = useState<string | null>(null);
  const [name, setName] = useState('Sheet Label 75×50');
  const [category, setCategory] = useState('SHEET');
  const [codeFormat, setCodeFormat] = useState<CodeFormat>('QR');
  const [widthMm, setWidthMm] = useState(75);
  const [heightMm, setHeightMm] = useState(50);
  const [symbolSizeMm, setSymbolSizeMm] = useState(30);
  const [marginMm, setMarginMm] = useState(2.5);
  const [fontSizePt, setFontSizePt] = useState(8);
  const [layoutMode, setLayoutMode] = useState<LabelLayoutMode>('HORIZONTAL');
  const [dpi, setDpi] = useState<PrinterDpi>(300);
  const [showBorder, setShowBorder] = useState(true);
  const [showPrintableArea, setShowPrintableArea] = useState(true);
  const [fields, setFields] = useState<string[]>([
    'code',
    'factory_name',
    'grade',
    'batch',
    'heat',
  ]);
  const [selectedIdentifierId, setSelectedIdentifierId] = useState<string>('');
  const [zoom, setZoom] = useState<number>(1);
  const [notice, setNotice] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const activePreset = useMemo(
    () => PRESETS.find((p) => p.w === widthMm && p.h === heightMm) ?? null,
    [widthMm, heightMm],
  );

  const applyPreset = (p: LabelPreset, keepName = false) => {
    setWidthMm(p.w);
    setHeightMm(p.h);
    setSymbolSizeMm(p.sym);
    setMarginMm(p.margin);
    setFontSizePt(p.fontPt);
    setLayoutMode(p.layoutMode);
    setFields([...p.fields]);
    setCategory(p.cat);
    if (!keepName && !editingId) setName(`${p.cat} ${p.w}×${p.h}`);
  };

  const templatesQ = useQuery({
    queryKey: ['label-templates', orgId],
    queryFn: listLabelTemplates,
  });

  const identifiersQ = useQuery({
    queryKey: ['identifiers', orgId, 'label-picker'],
    queryFn: () => listIdentifiers({ status: 'ACTIVE', pageSize: 50 }),
  });

  // Debounce preview inputs slightly so typing dimensions stays crisp and responsive
  const previewParams = useMemo(
    () => ({
      identifier_id: selectedIdentifierId || null,
      code_format: codeFormat,
      width_mm: widthMm,
      height_mm: heightMm,
      symbol_size_mm: symbolSizeMm,
      margin_mm: marginMm,
      font_size_pt: fontSizePt,
      layout_mode: layoutMode,
      show_border: showBorder,
      fields: layoutMode === 'CODE_ONLY' ? [] : fields,
      dpi,
    }),
    [
      selectedIdentifierId,
      codeFormat,
      widthMm,
      heightMm,
      symbolSizeMm,
      marginMm,
      fontSizePt,
      layoutMode,
      showBorder,
      fields,
      dpi,
    ],
  );

  const [debouncedParams, setDebouncedParams] = useState(previewParams);
  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedParams(previewParams), 140);
    return () => window.clearTimeout(t);
  }, [previewParams]);

  const dimsValid =
    widthMm > 5 &&
    widthMm <= 300 &&
    heightMm > 5 &&
    heightMm <= 300 &&
    symbolSizeMm > 5 &&
    symbolSizeMm <= 200 &&
    marginMm >= 0 &&
    marginMm <= 50 &&
    fontSizePt >= 4 &&
    fontSizePt <= 36;

  const previewQ = useQuery({
    queryKey: ['label-preview', orgId, debouncedParams],
    queryFn: () => previewLabelLayout(debouncedParams),
    enabled: dimsValid,
    staleTime: 0,
  });

  const preview = previewQ.data ?? null;
  const symbolDataUri = useMemo(
    () => (preview?.symbol_svg ? svgToDataUri(preview.symbol_svg) : null),
    [preview?.symbol_svg],
  );

  const layoutInvalid = !dimsValid || Boolean(preview && !preview.is_valid);

  const saveMut = useMutation({
    mutationFn: () => {
      const payload = {
        name: name.trim(),
        template_category: category,
        code_format: codeFormat,
        width_mm: widthMm,
        height_mm: heightMm,
        symbol_size_mm: symbolSizeMm,
        margin_mm: marginMm,
        font_size_pt: fontSizePt,
        alignment: (layoutMode === 'VERTICAL' || layoutMode === 'CODE_ONLY'
          ? 'CENTER'
          : 'LEFT') as 'LEFT' | 'CENTER',
        orientation: (layoutMode === 'VERTICAL' || heightMm > widthMm
          ? 'PORTRAIT'
          : 'LANDSCAPE') as 'LANDSCAPE' | 'PORTRAIT',
        layout_mode: layoutMode,
        show_border: showBorder,
        fields: layoutMode === 'CODE_ONLY' ? [] : fields,
      };
      return editingId ? updateLabelTemplate(editingId, payload) : createLabelTemplate(payload);
    },
    onSuccess: async (tpl) => {
      await qc.invalidateQueries({ queryKey: ['label-templates', orgId] });
      setErrMsg(null);
      setNotice(
        editingId
          ? `Updated template ${tpl.code}: ${tpl.name}`
          : `Saved template ${tpl.code}: ${tpl.name}`,
      );
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : 'Unable to save template.'),
  });

  const dupMut = useMutation({
    mutationFn: (id: string) => duplicateLabelTemplate(id),
    onSuccess: async (tpl) => {
      await qc.invalidateQueries({ queryKey: ['label-templates', orgId] });
      setErrMsg(null);
      setNotice(`Duplicated template as ${tpl.code}: ${tpl.name}`);
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : 'Unable to duplicate template.'),
  });

  const loadTemplate = (t: LabelTemplateDTO, editMode: boolean) => {
    setEditingId(editMode ? t.id : null);
    setEditingCode(editMode ? t.code : null);
    setName(t.name);
    setCategory(t.template_category);
    setCodeFormat(t.code_format);
    setWidthMm(t.width_mm);
    setHeightMm(t.height_mm);
    setSymbolSizeMm(t.symbol_size_mm);
    setMarginMm(t.margin_mm);
    setFontSizePt(t.font_size_pt);
    setLayoutMode(deriveTemplateMode(t));
    setShowBorder(t.show_border);
    setFields([...t.fields]);
    setNotice(editMode ? `Editing ${t.code}. Click Update Template to save changes.` : `Loaded ${t.code} into designer.`);
    setErrMsg(null);
  };

  const toggleField = (key: string) =>
    setFields((prev) => (prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]));

  const baseScale = Math.min(380 / Math.max(widthMm, 1), 240 / Math.max(heightMm, 1));
  const effScale = baseScale * zoom;

  const handleBrowserPrint = () => {
    if (!preview || !preview.is_valid || !symbolDataUri) return;
    const win = window.open('', '_blank', 'width=640,height=480');
    if (!win) {
      setErrMsg('Pop-up blocked. Allow pop-ups to open browser print preview.');
      return;
    }
    const borderSvg = showBorder
      ? `<rect x="0.15" y="0.15" width="${Math.max(0.5, widthMm - 0.3)}" height="${Math.max(0.5, heightMm - 0.3)}" fill="#fff" stroke="#1b2538" stroke-width="0.25"/>`
      : '';
    const textSvg = preview.lines
      .map((ln) => {
        const anchor = ln.align === 'center' ? 'middle' : ln.align === 'right' ? 'end' : 'start';
        const esc = ln.text
          .replace(/&/g, '&amp;')
          .replace(/</g, '&lt;')
          .replace(/>/g, '&gt;');
        return `<text x="${ln.x_mm}" y="${ln.baseline_mm}" text-anchor="${anchor}" fill="#111827" font-family="Helvetica, Arial, sans-serif" font-size="${(ln.font_size_pt * PT_TO_MM).toFixed(3)}" font-weight="${ln.bold ? 700 : 400}">${esc}</text>`;
      })
      .join('');
    win.document.write(`<!doctype html><html><head><title>${name}</title><style>
      @page { size: ${widthMm}mm ${heightMm}mm; margin: 0; }
      html, body { margin: 0; padding: 0; background: #fff; }
      svg { display: block; width: ${widthMm}mm; height: ${heightMm}mm; }
    </style></head><body>
      <svg xmlns="http://www.w3.org/2000/svg" width="${widthMm}mm" height="${heightMm}mm" viewBox="0 0 ${widthMm} ${heightMm}">
        ${borderSvg}
        <image href="${symbolDataUri}" x="${preview.symbol_x_mm}" y="${preview.symbol_y_mm}" width="${preview.symbol_size_mm}" height="${preview.symbol_size_mm}" preserveAspectRatio="xMidYMid meet"/>
        ${textSvg}
      </svg>
      <script>window.onload = () => window.print();</script>
    </body></html>`);
    win.document.close();
  };

  const singlePdfHref =
    selectedIdentifierId && !layoutInvalid
      ? identifierPdfUrl(selectedIdentifierId, {
          widthMm,
          heightMm,
          symbolSizeMm,
          marginMm,
          fontSizePt,
          layoutMode,
          fields: layoutMode === 'CODE_ONLY' ? [] : fields,
          showBorder,
          dpi,
        })
      : null;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold text-navy">Industrial Label Designer</h1>
          <p className="mt-0.5 text-xs text-ink-muted">
            Adaptive millimeter layout matching live SVG preview, browser print preview, and
            ReportLab single/bulk PDF export. Always test printed labels with your scanner.
          </p>
        </div>
        {editingId && (
          <div className="flex items-center gap-2 rounded border border-blue-300 bg-blue-50 px-3 py-1.5 text-xs text-blue-900">
            <span>
              Editing <strong>{editingCode}</strong>
            </span>
            <button
              type="button"
              onClick={() => {
                setEditingId(null);
                setEditingCode(null);
                setNotice(null);
              }}
              className="inline-flex items-center gap-0.5 font-semibold underline"
            >
              <X className="h-3 w-3" /> Cancel Edit
            </button>
          </div>
        )}
      </div>

      {notice && (
        <div className="rounded border border-emerald-300 bg-emerald-50 p-2.5 text-xs text-emerald-900">
          {notice}
        </div>
      )}
      {errMsg && (
        <div className="rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900" role="alert">
          {errMsg}
        </div>
      )}
      {templatesQ.isError && (
        <div className="rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900" role="alert">
          Unable to load saved label templates.
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-2">
        <section className="space-y-3 rounded border border-steel-line bg-white p-4 text-xs">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-bold text-navy">Layout Configuration</h2>
            {activePreset && (
              <button
                type="button"
                onClick={() => applyPreset(activePreset, true)}
                className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-1 text-[11px] hover:bg-steel"
              >
                <RotateCcw className="h-3 w-3" /> Reset Preset Defaults
              </button>
            )}
          </div>

          <div className="flex flex-wrap gap-1.5">
            {PRESETS.map((p) => {
              const isSelected = activePreset?.key === p.key;
              return (
                <button
                  key={p.key}
                  type="button"
                  aria-pressed={isSelected}
                  onClick={() => applyPreset(p)}
                  className={`rounded border px-2 py-1 text-[11px] font-medium transition-colors ${
                    isSelected
                      ? 'border-navy bg-navy text-white'
                      : 'border-steel-strong bg-white text-navy hover:bg-steel'
                  }`}
                >
                  {p.label}
                </button>
              );
            })}
          </div>

          <div className="grid gap-2.5 sm:grid-cols-2">
            <label className="space-y-1">
              <span className="font-semibold text-navy">Template Name</span>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full rounded border border-steel-strong px-2.5 py-1.5"
              />
            </label>
            <label className="space-y-1">
              <span className="font-semibold text-navy">Symbology</span>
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
              <span className="font-semibold text-navy">Layout Mode</span>
              <select
                aria-label="Layout Mode"
                value={layoutMode}
                onChange={(e) => setLayoutMode(e.target.value as LabelLayoutMode)}
                className="w-full rounded border border-steel-strong px-2.5 py-1.5"
              >
                <option value="AUTO">Automatic (Adaptive)</option>
                <option value="VERTICAL">Vertical (Code above text)</option>
                <option value="HORIZONTAL">Horizontal (Code left of text)</option>
                <option value="CODE_ONLY">Code Only (Centered)</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className="font-semibold text-navy">Printer DPI</span>
              <select
                aria-label="Printer DPI"
                value={dpi}
                onChange={(e) => setDpi(Number(e.target.value) as PrinterDpi)}
                className="w-full rounded border border-steel-strong px-2.5 py-1.5"
              >
                <option value={203}>203 DPI (Standard thermal)</option>
                <option value={300}>300 DPI (Recommended)</option>
                <option value={600}>600 DPI (High precision)</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className="font-semibold text-navy">Label Width (mm)</span>
              <input
                type="number"
                step="0.5"
                min={10}
                max={300}
                value={widthMm}
                onChange={(e) => setWidthMm(Number(e.target.value))}
                className="w-full rounded border border-steel-strong px-2.5 py-1.5"
              />
            </label>
            <label className="space-y-1">
              <span className="font-semibold text-navy">Label Height (mm)</span>
              <input
                type="number"
                step="0.5"
                min={10}
                max={300}
                value={heightMm}
                onChange={(e) => setHeightMm(Number(e.target.value))}
                className="w-full rounded border border-steel-strong px-2.5 py-1.5"
              />
            </label>
            <label className="space-y-1">
              <span className="font-semibold text-navy">Symbol Size (mm)</span>
              <input
                type="number"
                step="0.5"
                min={6}
                max={200}
                value={symbolSizeMm}
                onChange={(e) => setSymbolSizeMm(Number(e.target.value))}
                className="w-full rounded border border-steel-strong px-2.5 py-1.5"
              />
            </label>
            <label className="space-y-1">
              <span className="font-semibold text-navy">Margin (mm)</span>
              <input
                type="number"
                step="0.2"
                min={0}
                max={30}
                value={marginMm}
                onChange={(e) => setMarginMm(Number(e.target.value))}
                className="w-full rounded border border-steel-strong px-2.5 py-1.5"
              />
            </label>
          </div>

          <label className="block space-y-1">
            <span className="font-semibold text-navy">Preview Target (optional)</span>
            <select
              aria-label="Preview Target"
              value={selectedIdentifierId}
              onChange={(e) => {
                const id = e.target.value;
                setSelectedIdentifierId(id);
                const match = identifiersQ.data?.items.find((x) => x.id === id);
                if (match) setCodeFormat(match.code_format);
              }}
              className="w-full rounded border border-steel-strong px-2.5 py-1.5"
            >
              <option value="">Sample Preview (MAT-000001 — clearly illustrative)</option>
              {(identifiersQ.data?.items ?? []).map((idn) => (
                <option key={idn.id} value={idn.id}>
                  {idn.human_code ?? idn.id.slice(0, 8)} · {idn.target_display_code} ({idn.code_format})
                </option>
              ))}
            </select>
          </label>

          <div className="space-y-1">
            <span className="font-semibold text-navy">Printed Fields (non-sensitive only)</span>
            <div className="flex flex-wrap gap-3 pt-1">
              {FIELD_OPTIONS.map((f) => (
                <label key={f.key} className="inline-flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    disabled={layoutMode === 'CODE_ONLY'}
                    checked={layoutMode !== 'CODE_ONLY' && fields.includes(f.key)}
                    onChange={() => toggleField(f.key)}
                  />
                  <span className={layoutMode === 'CODE_ONLY' ? 'text-ink-muted' : ''}>{f.label}</span>
                </label>
              ))}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-4">
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={showBorder}
                onChange={(e) => setShowBorder(e.target.checked)}
              />
              <span>Show Cut Border</span>
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={showPrintableArea}
                onChange={(e) => setShowPrintableArea(e.target.checked)}
              />
              <span>Printable Area Guide</span>
            </label>
            <label className="inline-flex items-center gap-1.5">
              <span>Font (pt):</span>
              <input
                type="number"
                step="0.5"
                min={4}
                max={24}
                value={fontSizePt}
                onChange={(e) => setFontSizePt(Number(e.target.value))}
                className="w-16 rounded border border-steel-strong px-2 py-1"
              />
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-2 pt-1">
            {canDesign && (
              <button
                type="button"
                disabled={saveMut.isPending || name.trim().length < 2 || layoutInvalid || previewQ.isLoading}
                onClick={() => saveMut.mutate()}
                className="inline-flex items-center gap-1.5 rounded bg-navy px-4 py-2 font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
              >
                <Save className="h-3.5 w-3.5" />
                {editingId ? 'Update Template' : 'Save Organization Template'}
              </button>
            )}
            <button
              type="button"
              disabled={!preview || layoutInvalid}
              onClick={handleBrowserPrint}
              className="inline-flex items-center gap-1.5 rounded border border-steel-strong bg-white px-3 py-2 font-semibold text-navy hover:bg-steel disabled:opacity-50"
            >
              <Printer className="h-3.5 w-3.5" /> Print Preview
            </button>
            {canPrint && singlePdfHref && (
              <a
                href={singlePdfHref}
                className="inline-flex items-center gap-1.5 rounded border border-emerald-700 bg-emerald-50 px-3 py-2 font-semibold text-emerald-900 hover:bg-emerald-100"
              >
                <Download className="h-3.5 w-3.5" /> Download PDF
              </a>
            )}
          </div>
        </section>

        {/* Live proportional preview using real backend QR/DM vector matrix + ReportLab layout */}
        <section className="space-y-3 rounded border border-steel-line bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold text-navy">
                Proportional Preview{' '}
                {preview?.is_sample !== false && (
                  <span className="ml-1 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-amber-900">
                    Sample
                  </span>
                )}
              </h2>
              <div className="font-mono text-[11px] text-ink-muted">
                {widthMm} × {heightMm} mm · {preview?.resolved_layout ?? layoutMode}
                {preview && (
                  <>
                    {' '}
                    · module {preview.module_size_mm.toFixed(2)} mm · {preview.dots_per_module.toFixed(1)} dots@{preview.dpi} DPI
                    · font {preview.effective_font_pt} pt
                  </>
                )}
              </div>
            </div>
            <div className="flex items-center gap-1 text-[11px]">
              <button
                type="button"
                aria-label="Zoom out"
                onClick={() => setZoom((z) => Math.max(0.5, Number((z - 0.25).toFixed(2))))}
                className="rounded border border-steel-strong p-1 hover:bg-steel"
              >
                <ZoomOut className="h-3.5 w-3.5" />
              </button>
              <span className="min-w-[40px] text-center font-mono">{Math.round(zoom * 100)}%</span>
              <button
                type="button"
                aria-label="Zoom in"
                onClick={() => setZoom((z) => Math.min(2.5, Number((z + 0.25).toFixed(2))))}
                className="rounded border border-steel-strong p-1 hover:bg-steel"
              >
                <ZoomIn className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={() => setZoom(1)}
                className="rounded border border-steel-strong px-2 py-1 hover:bg-steel"
              >
                Fit
              </button>
            </div>
          </div>

          <div className="flex min-h-[260px] items-center justify-center overflow-auto rounded bg-steel/40 p-4">
            {previewQ.isError ? (
              <div className="text-xs text-red-700" role="alert">
                Unable to render live preview. Check label settings and connectivity.
              </div>
            ) : (
              <svg
                width={Math.max(40, widthMm * effScale)}
                height={Math.max(40, heightMm * effScale)}
                viewBox={`0 0 ${widthMm} ${heightMm}`}
                className="bg-white shadow-sm"
                role="img"
                aria-label="Label layout preview"
                data-layout-mode={preview?.resolved_layout ?? layoutMode}
                data-valid={String(!layoutInvalid)}
              >
                <rect x="0" y="0" width={widthMm} height={heightMm} fill="#ffffff" />
                {showBorder && (
                  <rect
                    x="0.15"
                    y="0.15"
                    width={Math.max(0.5, widthMm - 0.3)}
                    height={Math.max(0.5, heightMm - 0.3)}
                    fill="none"
                    stroke="#1b2538"
                    strokeWidth="0.25"
                  />
                )}
                {showPrintableArea && marginMm > 0 && (
                  <rect
                    x={marginMm}
                    y={marginMm}
                    width={Math.max(0, widthMm - marginMm * 2)}
                    height={Math.max(0, heightMm - marginMm * 2)}
                    fill="none"
                    stroke="#0d9488"
                    strokeWidth="0.18"
                    strokeDasharray="0.8,0.6"
                  />
                )}
                {preview && symbolDataUri && (
                  <image
                    href={symbolDataUri}
                    x={preview.symbol_x_mm}
                    y={preview.symbol_y_mm}
                    width={preview.symbol_size_mm}
                    height={preview.symbol_size_mm}
                    preserveAspectRatio="xMidYMid meet"
                    data-testid="real-barcode-preview"
                  />
                )}
                {preview?.lines.map((ln, idx) => (
                  <text
                    key={`${ln.field_key}-${idx}`}
                    x={ln.x_mm}
                    y={ln.baseline_mm}
                    textAnchor={
                      ln.align === 'center' ? 'middle' : ln.align === 'right' ? 'end' : 'start'
                    }
                    fill="#141e33"
                    fontFamily="Helvetica, Arial, sans-serif"
                    fontSize={ln.font_size_pt * PT_TO_MM}
                    fontWeight={ln.bold ? 700 : 400}
                  >
                    {ln.text}
                  </text>
                ))}
              </svg>
            )}
          </div>

          {preview && (
            <div className="flex flex-wrap gap-3 text-[11px] text-ink-muted">
              <span>
                Matrix: <strong className="text-navy">{preview.module_count}</strong> modules +{' '}
                {preview.quiet_zone_modules} quiet-zone modules ({preview.total_modules} total)
              </span>
              <span>
                Symbol box: <strong className="text-navy">{preview.symbol_size_mm} mm</strong> at ({preview.symbol_x_mm}, {preview.symbol_y_mm}) mm
              </span>
              <span>
                Lines rendered: <strong className="text-navy">{preview.lines.length}</strong>
              </span>
            </div>
          )}

          {preview && preview.errors.length > 0 && (
            <div className="space-y-1 rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900" role="alert">
              <div className="flex items-center gap-1.5 font-bold">
                <AlertTriangle className="h-3.5 w-3.5" /> Incompatible Layout — Save &amp; Print Disabled
              </div>
              <ul className="list-disc space-y-0.5 pl-4">
                {preview.errors.map((e, i) => (
                  <li key={i}>{e}</li>
                ))}
              </ul>
              {preview.recommendations.length > 0 && (
                <div className="pt-1 text-[11px] text-red-800">
                  <strong>Recommendation:</strong> {preview.recommendations.join(' ')}
                </div>
              )}
            </div>
          )}

          {preview && preview.warnings.length > 0 && (
            <div className="space-y-1 rounded border border-amber-300 bg-amber-50 p-2.5 text-xs text-amber-900">
              <ul className="list-disc space-y-0.5 pl-4">
                {preview.warnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            </div>
          )}
        </section>
      </div>

      {/* Saved templates */}
      <section className="rounded border border-steel-line bg-white p-4">
        <h2 className="mb-2 text-sm font-bold text-navy">Saved Organization Templates</h2>
        {(templatesQ.data ?? []).length === 0 ? (
          <p className="text-xs text-ink-muted">No saved templates yet.</p>
        ) : (
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {(templatesQ.data ?? []).map((t) => (
              <div key={t.id} className="space-y-2 rounded border border-steel-line p-3 text-xs">
                <div>
                  <div className="font-mono font-bold text-navy">{t.code}</div>
                  <div className="font-semibold">{t.name}</div>
                  <div className="mt-1 text-[11px] text-ink-muted">
                    {t.code_format} · {t.width_mm}×{t.height_mm} mm · sym {t.symbol_size_mm} mm · margin {t.margin_mm} mm · {t.font_size_pt} pt
                  </div>
                  <div className="text-[11px] text-ink-muted">
                    Fields: {t.fields.length ? t.fields.join(', ') : 'Code only'}
                  </div>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  <button
                    type="button"
                    onClick={() => loadTemplate(t, canDesign)}
                    className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-1 text-[11px] hover:bg-steel"
                  >
                    <Pencil className="h-3 w-3" /> {canDesign ? 'Edit' : 'Load'}
                  </button>
                  {canDesign && (
                    <button
                      type="button"
                      disabled={dupMut.isPending}
                      onClick={() => dupMut.mutate(t.id)}
                      className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-1 text-[11px] hover:bg-steel disabled:opacity-50"
                    >
                      <Copy className="h-3 w-3" /> Duplicate
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
