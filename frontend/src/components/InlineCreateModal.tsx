import { X } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import { createGrade, createLocation, createParty, createWarehouse } from '../api/inventory';

export type InlineCreateKind = 'supplier' | 'grade' | 'warehouse' | 'location';

interface InlineCreateModalProps {
  kind: InlineCreateKind;
  warehouseId?: string;
  onClose: () => void;
  onCreated: (created: { id: string; label: string }) => void;
}

export function InlineCreateModal({
  kind,
  warehouseId,
  onClose,
  onCreated,
}: InlineCreateModalProps) {
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [gstin, setGstin] = useState('');
  const [family, setFamily] = useState('MILD_STEEL');
  const [density, setDensity] = useState('7850');
  const [locType, setLocType] = useState('RACK');
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const titles: Record<InlineCreateKind, string> = {
    supplier: 'Add Supplier',
    grade: 'Add Material Grade',
    warehouse: 'Add Warehouse',
    location: 'Add Storage Location',
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (!name.trim()) {
      setErr('Name is required.');
      return;
    }
    setSaving(true);
    setErr(null);
    try {
      if (kind === 'supplier') {
        const res = await createParty('suppliers', {
          company_name: name.trim(),
          contact_phone: phone.trim() || undefined,
          gstin: gstin.trim() || undefined,
        });
        onCreated({ id: res.id, label: res.company_name });
      } else if (kind === 'grade') {
        const res = await createGrade({
          material_family: family,
          grade_name: name.trim(),
          density_kg_m3: density.trim(),
        });
        onCreated({ id: res.id, label: res.grade_name });
      } else if (kind === 'warehouse') {
        const res = await createWarehouse({ name: name.trim() });
        onCreated({ id: res.id, label: res.name });
      } else if (kind === 'location') {
        if (!warehouseId) {
          setErr('Select a warehouse first before creating a location.');
          setSaving(false);
          return;
        }
        const res = await createLocation({
          warehouse_id: warehouseId,
          name: name.trim(),
          location_type: locType,
        });
        onCreated({ id: res.id, label: `${res.code} — ${res.name}` });
      }
    } catch (error) {
      setErr(error instanceof Error ? error.message : 'Could not create record.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="inline-create-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4"
    >
      <div className="w-full max-w-md rounded-md border border-steel-line bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-steel-line px-4 py-3">
          <h2 id="inline-create-title" className="text-sm font-bold text-navy">
            {titles[kind]}
          </h2>
          <button
            type="button"
            aria-label="Close modal"
            onClick={onClose}
            className="rounded p-1 text-ink-muted hover:bg-steel-bg"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3 p-4 text-xs">
          {err && (
            <div className="rounded border border-status-err/40 bg-[#fde8e8] px-3 py-2 text-[#8f1d1d]">
              {err}
            </div>
          )}

          <label className="block">
            <span className="font-medium text-ink">
              {kind === 'supplier' ? 'Company Name *' : kind === 'grade' ? 'Grade Name *' : 'Name *'}
            </span>
            <input
              autoFocus
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm"
            />
          </label>

          {kind === 'supplier' && (
            <>
              <label className="block">
                <span className="font-medium text-ink">Phone (optional)</span>
                <input
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm"
                />
              </label>
              <label className="block">
                <span className="font-medium text-ink">GSTIN (optional)</span>
                <input
                  maxLength={15}
                  value={gstin}
                  onChange={(e) => setGstin(e.target.value.toUpperCase())}
                  className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 font-mono text-sm"
                />
              </label>
            </>
          )}

          {kind === 'grade' && (
            <>
              <label className="block">
                <span className="font-medium text-ink">Material Family</span>
                <select
                  value={family}
                  onChange={(e) => setFamily(e.target.value)}
                  className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
                >
                  {['MILD_STEEL', 'CARBON_STEEL', 'STAINLESS_STEEL', 'ALLOY_STEEL', 'ALUMINIUM', 'COPPER', 'BRASS', 'OTHER'].map((f) => (
                    <option key={f} value={f}>{f.replace(/_/g, ' ')}</option>
                  ))}
                </select>
              </label>
              <label className="block">
                <span className="font-medium text-ink">Reference Density (kg/m³) *</span>
                <input
                  type="number"
                  step="any"
                  min="1"
                  required
                  value={density}
                  onChange={(e) => setDensity(e.target.value)}
                  className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 font-mono text-sm"
                />
              </label>
            </>
          )}

          {kind === 'location' && (
            <label className="block">
              <span className="font-medium text-ink">Location Type</span>
              <select
                value={locType}
                onChange={(e) => setLocType(e.target.value)}
                className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
              >
                {['ZONE', 'RACK', 'BIN', 'YARD', 'SHOP_FLOOR', 'QUARANTINE', 'SCRAP_BAY'].map((t) => (
                  <option key={t} value={t}>{t.replace(/_/g, ' ')}</option>
                ))}
              </select>
            </label>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded border border-steel-strong bg-white px-3.5 py-1.5 text-xs font-semibold text-ink hover:bg-steel-bg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded bg-navy px-4 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
            >
              {saving ? 'Saving…' : 'Save & Select'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
