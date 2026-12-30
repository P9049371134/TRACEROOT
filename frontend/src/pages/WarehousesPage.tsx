import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Archive, ChevronDown, ChevronRight, FolderTree, Pencil, Warehouse } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { fetchWarehouseTree } from '../api/analytics';
import { ApiClientError } from '../api/client';
import {
  createLocation,
  createWarehouse,
  fetchLocations,
  fetchWarehouses,
  updateLocation,
  updateWarehouse,
} from '../api/inventory';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type { WarehouseTreeLocationNode, WarehouseTreeNode } from '../types/analytics';
import { formatINR, formatNumber } from '../utils/format';

const LOC_TYPES = ['ZONE', 'RACK', 'BIN', 'YARD', 'SHOP_FLOOR', 'QUARANTINE', 'SCRAP_BAY'];

function LocationBranch({
  node,
  depth,
  selectedId,
  onSelect,
}: {
  node: WarehouseTreeLocationNode;
  depth: number;
  selectedId: string | null;
  onSelect: (n: WarehouseTreeLocationNode) => void;
}) {
  const [expanded, setExpanded] = useState(true);
  const hasChildren = node.children.length > 0;
  const qtyText = Object.entries(node.aggregated_qty_by_unit ?? node.qty_by_unit)
    .map(([u, q]) => `${formatNumber(q)} ${u}`)
    .join(' · ');

  return (
    <div>
      <button
        type="button"
        onClick={() => onSelect(node)}
        style={{ paddingLeft: `${depth * 18 + 12}px` }}
        className={`flex w-full items-center justify-between gap-2 border-b border-steel-bg py-2 pr-3 text-left text-xs transition-colors ${
          selectedId === node.id ? 'bg-[#ecfdf5] font-semibold text-navy' : 'hover:bg-[#f8fafc]'
        }`}
      >
        <span className="flex min-w-0 items-center gap-1.5">
          {hasChildren ? (
            <span
              role="button"
              tabIndex={0}
              onClick={(e) => {
                e.stopPropagation();
                setExpanded((x) => !x);
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.stopPropagation();
                  setExpanded((x) => !x);
                }
              }}
              className="text-ink-muted"
            >
              {expanded ? (
                <ChevronDown className="h-3.5 w-3.5" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" />
              )}
            </span>
          ) : (
            <span className="w-3.5" />
          )}
          <span className="font-mono font-semibold text-navy">{node.code}</span>
          <span className="truncate text-ink">{node.name}</span>
          <StatusBadge tone={node.is_active === false ? 'warn' : 'neutral'}>
            {node.location_type}
          </StatusBadge>
        </span>
        <span className="shrink-0 font-mono text-[11px] text-ink-muted">
          {qtyText || 'Empty'}
          {node.utilization_pct !== null && (
            <span className="ml-2 text-[#065f46]">({node.utilization_pct}%)</span>
          )}
        </span>
      </button>
      {expanded &&
        node.children.map((ch) => (
          <LocationBranch
            key={ch.id}
            node={ch}
            depth={depth + 1}
            selectedId={selectedId}
            onSelect={onSelect}
          />
        ))}
    </div>
  );
}

export function WarehousesPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const queryClient = useQueryClient();
  const canManage = hasPermission('warehouses.manage');
  const canFin = hasPermission('financial.read');

  const [selectedLoc, setSelectedLoc] = useState<WarehouseTreeLocationNode | null>(null);
  const [editingWhId, setEditingWhId] = useState<string | null>(null);
  const [editWhName, setEditWhName] = useState('');
  const [editWhAddress, setEditWhAddress] = useState('');
  const [editingLocId, setEditingLocId] = useState<string | null>(null);
  const [editLocForm, setEditLocForm] = useState({
    name: '',
    location_type: 'RACK',
    parent_location_id: '',
    capacity_qty: '',
    capacity_unit: 'pcs',
  });

  const [whName, setWhName] = useState('');
  const [whAddress, setWhAddress] = useState('');
  const [locForm, setLocForm] = useState({
    warehouse_id: '',
    parent_location_id: '',
    name: '',
    location_type: 'RACK',
    capacity_qty: '',
    capacity_unit: 'pcs',
  });
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const treeQ = useQuery({
    queryKey: ['warehouse-tree', orgId],
    queryFn: () => fetchWarehouseTree(),
  });
  const whQuery = useQuery({ queryKey: ['warehouses', orgId], queryFn: () => fetchWarehouses() });
  const locQuery = useQuery({ queryKey: ['locations', orgId], queryFn: () => fetchLocations() });

  const refresh = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['warehouse-tree', orgId] }),
      queryClient.invalidateQueries({ queryKey: ['warehouses', orgId] }),
      queryClient.invalidateQueries({ queryKey: ['locations', orgId] }),
      queryClient.invalidateQueries({ queryKey: ['dashboard', orgId] }),
    ]);
  };

  const addWh = useMutation({
    mutationFn: () =>
      createWarehouse({ name: whName.trim(), address: whAddress.trim() || undefined }),
    onSuccess: async () => {
      setWhName('');
      setWhAddress('');
      setMsg('Warehouse created.');
      setError(null);
      await refresh();
    },
    onError: (err) => setError(err instanceof ApiClientError ? err.message : 'Failed to create warehouse.'),
  });

  const patchWh = useMutation({
    mutationFn: (vars: { id: string; payload: Record<string, unknown> }) =>
      updateWarehouse(vars.id, vars.payload),
    onSuccess: async (updated) => {
      setEditingWhId(null);
      setMsg(`Updated warehouse ${updated.code}.`);
      setError(null);
      await refresh();
    },
    onError: (err) => setError(err instanceof ApiClientError ? err.message : 'Failed to update warehouse.'),
  });

  const addLoc = useMutation({
    mutationFn: () =>
      createLocation({
        warehouse_id: locForm.warehouse_id,
        parent_location_id: locForm.parent_location_id || null,
        name: locForm.name.trim(),
        location_type: locForm.location_type,
        capacity_qty: locForm.capacity_qty || null,
        capacity_unit: locForm.capacity_qty ? locForm.capacity_unit : null,
      }),
    onSuccess: async () => {
      setLocForm({ ...locForm, name: '', parent_location_id: '', capacity_qty: '' });
      setMsg('Storage location created.');
      setError(null);
      await refresh();
    },
    onError: (err) => setError(err instanceof ApiClientError ? err.message : 'Failed to create location.'),
  });

  const patchLoc = useMutation({
    mutationFn: (vars: { id: string; payload: Record<string, unknown> }) =>
      updateLocation(vars.id, vars.payload),
    onSuccess: async (updated) => {
      setEditingLocId(null);
      setSelectedLoc(null);
      setMsg(`Updated storage location ${updated.code}.`);
      setError(null);
      await refresh();
    },
    onError: (err) => setError(err instanceof ApiClientError ? err.message : 'Failed to update location.'),
  });

  const startEditWh = (wh: WarehouseTreeNode) => {
    const raw = (whQuery.data?.items ?? []).find((x) => x.id === wh.id);
    setEditingWhId(wh.id);
    setEditWhName(raw?.name ?? wh.name);
    setEditWhAddress(raw?.address ?? '');
    setError(null);
  };

  const handleToggleWh = (wh: WarehouseTreeNode) => {
    const raw = (whQuery.data?.items ?? []).find((x) => x.id === wh.id);
    if (!raw) return;
    patchWh.mutate({ id: wh.id, payload: { version: raw.version, is_active: !raw.is_active } });
  };

  const startEditLoc = (loc: WarehouseTreeLocationNode) => {
    const raw = (locQuery.data?.items ?? []).find((x) => x.id === loc.id);
    setEditingLocId(loc.id);
    setEditLocForm({
      name: raw?.name ?? loc.name,
      location_type: raw?.location_type ?? loc.location_type,
      parent_location_id: raw?.parent_location_id ?? '',
      capacity_qty: raw?.capacity_qty ?? loc.capacity_qty ?? '',
      capacity_unit: raw?.capacity_unit ?? loc.capacity_unit ?? 'pcs',
    });
    setError(null);
  };

  const handleToggleLoc = (loc: WarehouseTreeLocationNode) => {
    const raw = (locQuery.data?.items ?? []).find((x) => x.id === loc.id);
    if (!raw) return;
    patchLoc.mutate({ id: loc.id, payload: { version: raw.version, is_active: !raw.is_active } });
  };

  const handleWhSubmit = (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (whName.trim()) addWh.mutate();
  };

  const handleLocSubmit = (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!locForm.warehouse_id || !locForm.name.trim()) {
      setError('Select a warehouse and enter a location name.');
      return;
    }
    addLoc.mutate();
  };

  const parentChoices = (locQuery.data?.items ?? []).filter(
    (l) => !locForm.warehouse_id || l.warehouse_id === locForm.warehouse_id,
  );
  const selectedRawLoc = selectedLoc
    ? (locQuery.data?.items ?? []).find((x) => x.id === selectedLoc.id)
    : undefined;
  const editParentChoices = selectedRawLoc
    ? (locQuery.data?.items ?? []).filter(
        (l) => l.warehouse_id === selectedRawLoc.warehouse_id && l.id !== selectedRawLoc.id,
      )
    : [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-navy">Warehouses &amp; Storage Locations</h1>
        <p className="mt-0.5 text-sm text-ink-muted">
          Explore your factory storage hierarchy from warehouses down to zones, racks, and bins.
        </p>
      </div>

      {msg && (
        <div className="rounded border border-emerald-300 bg-emerald-50 px-4 py-2 text-sm text-emerald-900">
          {msg}
        </div>
      )}
      {(error || treeQ.isError || whQuery.isError || locQuery.isError) && (
        <div
          role="alert"
          className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-sm text-[#8f1d1d]"
        >
          {error ||
            (treeQ.error instanceof Error ? treeQ.error.message : '') ||
            (whQuery.error instanceof Error ? whQuery.error.message : '') ||
            (locQuery.error instanceof Error ? locQuery.error.message : 'Failed to load warehouses.')}
        </div>
      )}

      {/* Visual Tree + Detail Panel */}
      <div className="grid gap-5 lg:grid-cols-3">
        <div className="overflow-hidden rounded-md border border-steel-line bg-white lg:col-span-2">
          <div className="flex items-center gap-2 border-b border-steel-line bg-steel px-4 py-2.5 text-xs font-bold uppercase tracking-wide text-[#3a4558]">
            <FolderTree className="h-4 w-4" />
            <span>{auth?.active_organization?.org_name ?? 'Factory'}</span>
          </div>
          {treeQ.isLoading ? (
            <p className="p-4 text-sm text-ink-muted">Loading warehouse hierarchy…</p>
          ) : (treeQ.data ?? []).length === 0 ? (
            <p className="p-5 text-sm text-ink-muted">No warehouses created yet.</p>
          ) : (
            (treeQ.data ?? []).map((wh) => {
              const rawWh = (whQuery.data?.items ?? []).find((x) => x.id === wh.id);
              return (
                <div key={wh.id} className="border-b border-steel-line last:border-b-0">
                  <div className="flex flex-wrap items-center justify-between gap-2 bg-[#f8fafc] px-4 py-2.5">
                    <div className="flex items-center gap-2 text-sm font-bold text-navy">
                      <Warehouse className="h-4 w-4 text-[#10b981]" />
                      <span>{wh.name}</span>
                      <span className="font-mono text-xs font-normal text-ink-muted">
                        ({wh.code})
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge tone={wh.is_active ? 'ok' : 'warn'}>
                        {wh.is_active ? 'Active' : 'Inactive'}
                      </StatusBadge>
                      {canManage && rawWh && (
                        <>
                          <button
                            type="button"
                            disabled={patchWh.isPending}
                            onClick={() => startEditWh(wh)}
                            className="inline-flex items-center gap-1 rounded border border-steel-strong bg-white px-2 py-0.5 text-[11px] font-medium text-navy hover:bg-steel-bg disabled:opacity-50"
                          >
                            <Pencil className="h-3 w-3" /> Edit
                          </button>
                          <button
                            type="button"
                            disabled={patchWh.isPending}
                            onClick={() => handleToggleWh(wh)}
                            className="inline-flex items-center gap-1 rounded border border-steel-strong bg-white px-2 py-0.5 text-[11px] font-medium text-ink hover:bg-steel-bg disabled:opacity-50"
                          >
                            <Archive className="h-3 w-3" />
                            {rawWh.is_active ? 'Archive' : 'Activate'}
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                  {editingWhId === wh.id && rawWh && (
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        patchWh.mutate({
                          id: wh.id,
                          payload: {
                            version: rawWh.version,
                            name: editWhName.trim(),
                            address: editWhAddress.trim() || null,
                          },
                        });
                      }}
                      className="flex flex-wrap items-center gap-2 border-t border-steel-bg bg-amber-50/50 px-4 py-2 text-xs"
                    >
                      <input
                        required
                        value={editWhName}
                        onChange={(e) => setEditWhName(e.target.value)}
                        className="rounded border border-steel-strong bg-white px-2 py-1"
                        placeholder="Warehouse name"
                      />
                      <input
                        value={editWhAddress}
                        onChange={(e) => setEditWhAddress(e.target.value)}
                        className="flex-1 rounded border border-steel-strong bg-white px-2 py-1"
                        placeholder="Address"
                      />
                      <button
                        type="submit"
                        disabled={patchWh.isPending || !editWhName.trim()}
                        className="rounded bg-navy px-3 py-1 font-semibold text-white disabled:opacity-50"
                      >
                        Save
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditingWhId(null)}
                        className="rounded border border-steel-strong bg-white px-2.5 py-1"
                      >
                        Cancel
                      </button>
                    </form>
                  )}
                  {wh.locations.length === 0 ? (
                    <p className="px-8 py-2 text-xs text-ink-muted">
                      No storage locations inside this warehouse.
                    </p>
                  ) : (
                    wh.locations.map((loc) => (
                      <LocationBranch
                        key={loc.id}
                        node={loc}
                        depth={1}
                        selectedId={selectedLoc?.id ?? null}
                        onSelect={(n) => {
                          setSelectedLoc(n);
                          setEditingLocId(null);
                        }}
                      />
                    ))
                  )}
                </div>
              );
            })
          )}
        </div>

        {/* Selected Location Inspector */}
        <aside className="self-start rounded-md border border-steel-line bg-white p-4 text-xs">
          <h2 className="text-sm font-bold text-navy">Location Details</h2>
          {!selectedLoc ? (
            <p className="mt-2 text-ink-muted">
              Select any zone, rack, or bin in the hierarchy to inspect stored stock, restrictions,
              and capacity.
            </p>
          ) : (
            <div className="mt-3 space-y-3">
              <div>
                <div className="font-mono text-base font-bold text-navy">{selectedLoc.code}</div>
                <div className="text-ink-muted">
                  {selectedLoc.name} · {selectedLoc.location_type}
                </div>
              </div>
              <dl className="space-y-1.5 border-t border-steel-bg pt-2">
                <div className="flex justify-between">
                  <dt className="text-ink-muted">Stored items</dt>
                  <dd className="font-mono font-semibold">{selectedLoc.items_count}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-ink-muted">Known weight</dt>
                  <dd className="font-mono">{formatNumber(selectedLoc.known_weight_kg)} kg</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-ink-muted">Quality restricted</dt>
                  <dd className="font-mono text-[#92400e]">{selectedLoc.restricted_count}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-ink-muted">With reservations</dt>
                  <dd className="font-mono">{selectedLoc.reserved_count}</dd>
                </div>
                {canFin && selectedLoc.value_inr !== null && (
                  <div className="flex justify-between">
                    <dt className="text-ink-muted">Est. stored value</dt>
                    <dd className="font-mono font-semibold">{formatINR(selectedLoc.value_inr)}</dd>
                  </div>
                )}
                {selectedLoc.capacity_qty && (
                  <div className="flex justify-between">
                    <dt className="text-ink-muted">Capacity</dt>
                    <dd className="font-mono">
                      {selectedLoc.capacity_qty} {selectedLoc.capacity_unit}
                      {selectedLoc.utilization_pct ? ` (${selectedLoc.utilization_pct}% used)` : ''}
                    </dd>
                  </div>
                )}
              </dl>
              <div className="flex flex-wrap gap-2">
                <Link
                  to={`/inventory?location=${encodeURIComponent(selectedLoc.id)}`}
                  className="inline-block rounded bg-navy px-3 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover"
                >
                  View Stored Materials →
                </Link>
                {canManage && selectedRawLoc && (
                  <>
                    <button
                      type="button"
                      disabled={patchLoc.isPending}
                      onClick={() => startEditLoc(selectedLoc)}
                      className="rounded border border-steel-strong px-2.5 py-1.5 font-semibold text-navy hover:bg-steel-bg disabled:opacity-50"
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      disabled={patchLoc.isPending}
                      onClick={() => handleToggleLoc(selectedLoc)}
                      className="rounded border border-steel-strong px-2.5 py-1.5 font-semibold text-ink hover:bg-steel-bg disabled:opacity-50"
                    >
                      {selectedRawLoc.is_active ? 'Archive' : 'Activate'}
                    </button>
                  </>
                )}
              </div>

              {editingLocId === selectedLoc.id && selectedRawLoc && (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    patchLoc.mutate({
                      id: selectedLoc.id,
                      payload: {
                        version: selectedRawLoc.version,
                        name: editLocForm.name.trim(),
                        location_type: editLocForm.location_type,
                        parent_location_id: editLocForm.parent_location_id || null,
                        capacity_qty: editLocForm.capacity_qty || null,
                        capacity_unit: editLocForm.capacity_qty ? editLocForm.capacity_unit : null,
                      },
                    });
                  }}
                  className="space-y-2 border-t border-steel-line pt-3"
                >
                  <input
                    required
                    value={editLocForm.name}
                    onChange={(e) => setEditLocForm({ ...editLocForm, name: e.target.value })}
                    className="w-full rounded border border-steel-strong px-2 py-1"
                    placeholder="Location name"
                  />
                  <select
                    value={editLocForm.location_type}
                    onChange={(e) =>
                      setEditLocForm({ ...editLocForm, location_type: e.target.value })
                    }
                    className="w-full rounded border border-steel-strong bg-white px-2 py-1"
                  >
                    {LOC_TYPES.map((t) => (
                      <option key={t} value={t}>
                        {t.replace(/_/g, ' ')}
                      </option>
                    ))}
                  </select>
                  <select
                    value={editLocForm.parent_location_id}
                    onChange={(e) =>
                      setEditLocForm({ ...editLocForm, parent_location_id: e.target.value })
                    }
                    className="w-full rounded border border-steel-strong bg-white px-2 py-1"
                  >
                    <option value="">No parent (top-level)</option>
                    {editParentChoices.map((l) => (
                      <option key={l.id} value={l.id}>
                        {l.code} — {l.name}
                      </option>
                    ))}
                  </select>
                  <div className="flex gap-2">
                    <input
                      type="number"
                      step="any"
                      min="0.01"
                      placeholder="Capacity"
                      value={editLocForm.capacity_qty}
                      onChange={(e) =>
                        setEditLocForm({ ...editLocForm, capacity_qty: e.target.value })
                      }
                      className="w-full rounded border border-steel-strong px-2 py-1"
                    />
                    <select
                      value={editLocForm.capacity_unit}
                      onChange={(e) =>
                        setEditLocForm({ ...editLocForm, capacity_unit: e.target.value })
                      }
                      className="rounded border border-steel-strong bg-white px-2 py-1"
                    >
                      {['pcs', 'kg', 'tonne', 'm'].map((u) => (
                        <option key={u} value={u}>
                          {u}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="flex gap-2">
                    <button
                      type="submit"
                      disabled={patchLoc.isPending || !editLocForm.name.trim()}
                      className="rounded bg-navy px-3 py-1 font-semibold text-white disabled:opacity-50"
                    >
                      {patchLoc.isPending ? 'Saving…' : 'Save Changes'}
                    </button>
                    <button
                      type="button"
                      onClick={() => setEditingLocId(null)}
                      className="rounded border border-steel-strong px-2.5 py-1"
                    >
                      Cancel
                    </button>
                  </div>
                </form>
              )}
            </div>
          )}
        </aside>
      </div>

      {/* Create forms */}
      {canManage && (
        <div className="grid gap-5 lg:grid-cols-2">
          <form
            onSubmit={handleWhSubmit}
            className="space-y-3 rounded-md border border-steel-line bg-white p-4 text-xs"
          >
            <h2 className="text-sm font-bold text-navy">Add Warehouse</h2>
            <input
              required
              placeholder="Warehouse name *"
              value={whName}
              onChange={(e) => setWhName(e.target.value)}
              className="w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm"
            />
            <input
              placeholder="Address (optional)"
              value={whAddress}
              onChange={(e) => setWhAddress(e.target.value)}
              className="w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm"
            />
            <button
              type="submit"
              disabled={addWh.isPending}
              className="rounded bg-navy px-4 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
            >
              {addWh.isPending ? 'Creating…' : 'Create Warehouse'}
            </button>
          </form>

          <form
            onSubmit={handleLocSubmit}
            className="space-y-3 rounded-md border border-steel-line bg-white p-4 text-xs"
          >
            <h2 className="text-sm font-bold text-navy">Add Storage Location</h2>
            <div className="grid gap-2.5 sm:grid-cols-2">
              <select
                required
                value={locForm.warehouse_id}
                onChange={(e) =>
                  setLocForm({ ...locForm, warehouse_id: e.target.value, parent_location_id: '' })
                }
                className="rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
              >
                <option value="">Warehouse *</option>
                {(whQuery.data?.items ?? []).map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name}
                  </option>
                ))}
              </select>
              <select
                value={locForm.parent_location_id}
                onChange={(e) => setLocForm({ ...locForm, parent_location_id: e.target.value })}
                className="rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
              >
                <option value="">Parent location (optional)</option>
                {parentChoices.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.code} — {l.name}
                  </option>
                ))}
              </select>
              <input
                required
                placeholder="Location name *"
                value={locForm.name}
                onChange={(e) => setLocForm({ ...locForm, name: e.target.value })}
                className="rounded border border-steel-strong px-2.5 py-1.5 text-sm"
              />
              <select
                value={locForm.location_type}
                onChange={(e) => setLocForm({ ...locForm, location_type: e.target.value })}
                className="rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
              >
                {LOC_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t.replace(/_/g, ' ')}
                  </option>
                ))}
              </select>
              <input
                type="number"
                step="any"
                min="0.01"
                placeholder="Capacity qty (optional)"
                value={locForm.capacity_qty}
                onChange={(e) => setLocForm({ ...locForm, capacity_qty: e.target.value })}
                className="rounded border border-steel-strong px-2.5 py-1.5 text-sm"
              />
              <select
                value={locForm.capacity_unit}
                onChange={(e) => setLocForm({ ...locForm, capacity_unit: e.target.value })}
                className="rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
              >
                {['pcs', 'kg', 'tonne', 'm'].map((u) => (
                  <option key={u} value={u}>
                    {u}
                  </option>
                ))}
              </select>
            </div>
            <button
              type="submit"
              disabled={addLoc.isPending}
              className="rounded bg-navy px-4 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
            >
              {addLoc.isPending ? 'Creating…' : 'Create Location'}
            </button>
          </form>
        </div>
      )}
    </div>
  );
}
