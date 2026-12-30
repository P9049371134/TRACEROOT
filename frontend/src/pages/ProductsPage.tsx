import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Archive, Plus, Search } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { archiveProduct, createProduct, fetchProducts } from '../api/assembly';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';

export function ProductsPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();
  const canManage = hasPermission('products.manage');

  const [q, setQ] = useState('');
  const [sampleFilter, setSampleFilter] = useState<'all' | 'sample' | 'operational'>('all');
  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState('');
  const [productType, setProductType] = useState('ASSEMBLY');
  const [drawingNo, setDrawingNo] = useState('');
  const [rev, setRev] = useState('A');
  const [desc, setDesc] = useState('');
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const prodsQ = useQuery({
    queryKey: ['products', orgId, q, sampleFilter],
    queryFn: () => fetchProducts({ q: q.trim() || undefined, sampleFilter }),
  });

  const createMut = useMutation({
    mutationFn: () =>
      createProduct({
        name: name.trim(),
        product_type: productType.trim(),
        drawing_number: drawingNo.trim() || undefined,
        engineering_revision: rev.trim() || 'A',
        description: desc.trim() || undefined,
      }),
    onSuccess: async (p) => {
      setMsg(`Created product ${p.code} — ${p.name}.`);
      setErr(null);
      setShowCreate(false);
      setName('');
      setDrawingNo('');
      setDesc('');
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['products', orgId] }),
        qc.invalidateQueries({ queryKey: ['boms', orgId] }),
        qc.invalidateQueries({ queryKey: ['dashboard', orgId] }),
      ]);
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Failed to create product.'),
  });

  const archiveMut = useMutation({
    mutationFn: (id: string) => archiveProduct(id),
    onSuccess: async (p) => {
      setErr(null);
      setMsg(`Archived product ${p.code}.`);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['products', orgId] }),
        qc.invalidateQueries({ queryKey: ['boms', orgId] }),
        qc.invalidateQueries({ queryKey: ['dashboard', orgId] }),
      ]);
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Failed to archive product.'),
  });

  const items = prodsQ.data ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold text-navy">Products</h1>
          <p className="mt-0.5 text-xs text-ink-muted">
            Manufactured product master definitions, engineering revisions, and linked BOM status.
          </p>
        </div>
        {canManage && (
          <button
            type="button"
            onClick={() => setShowCreate((s) => !s)}
            className="inline-flex items-center gap-1 rounded bg-navy px-3 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover"
          >
            <Plus className="h-3.5 w-3.5" /> New Product
          </button>
        )}
      </div>

      {msg && (
        <div className="rounded border border-emerald-300 bg-emerald-50 p-2 text-xs text-emerald-900">
          {msg}
        </div>
      )}
      {prodsQ.isError && (
        <div className="rounded border border-red-300 bg-red-50 p-2 text-xs text-red-900" role="alert">
          Unable to load products.
        </div>
      )}
      {err && (
        <div className="rounded border border-red-300 bg-red-50 p-2 text-xs text-red-900" role="alert">
          {err}
        </div>
      )}

      {showCreate && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            createMut.mutate();
          }}
          className="grid gap-3 rounded border border-steel-line bg-white p-4 text-xs md:grid-cols-4"
        >
          <label className="md:col-span-2">
            <span className="font-semibold text-navy">Product Name *</span>
            <input
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Industrial Mounting Assembly"
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
            />
          </label>
          <label>
            <span className="font-semibold text-navy">Category / Type *</span>
            <input
              required
              value={productType}
              onChange={(e) => setProductType(e.target.value)}
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
            />
          </label>
          <label>
            <span className="font-semibold text-navy">Eng. Revision</span>
            <input
              value={rev}
              onChange={(e) => setRev(e.target.value)}
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
            />
          </label>
          <label>
            <span className="font-semibold text-navy">Drawing Number</span>
            <input
              value={drawingNo}
              onChange={(e) => setDrawingNo(e.target.value)}
              placeholder="DRG-..."
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
            />
          </label>
          <label className="md:col-span-3">
            <span className="font-semibold text-navy">Description</span>
            <input
              value={desc}
              onChange={(e) => setDesc(e.target.value)}
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
            />
          </label>
          <div className="flex items-center gap-2 md:col-span-4">
            <button
              type="submit"
              disabled={createMut.isPending}
              className="rounded bg-accent px-4 py-1.5 font-semibold text-white hover:opacity-90 disabled:opacity-50"
            >
              {createMut.isPending ? 'Saving…' : 'Create Product'}
            </button>
            <button
              type="button"
              onClick={() => setShowCreate(false)}
              className="rounded border border-steel-strong px-3 py-1.5"
            >
              Cancel
            </button>
          </div>
        </form>
      )}

      <div className="flex flex-wrap items-center gap-2 rounded border border-steel-line bg-white p-2.5 text-xs">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted" />
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search by code, name, or drawing number…"
            className="w-full rounded border border-steel-strong py-1.5 pl-7 pr-2"
          />
        </div>
        <select
          value={sampleFilter}
          onChange={(e) => setSampleFilter(e.target.value as 'all' | 'sample' | 'operational')}
          className="rounded border border-steel-strong px-2 py-1.5"
        >
          <option value="all">All records</option>
          <option value="operational">Operational only</option>
          <option value="sample">Sample records</option>
        </select>
      </div>

      <div className="overflow-x-auto rounded border border-steel-line bg-white">
        <table className="min-w-full divide-y divide-steel-line text-left text-xs">
          <thead className="bg-steel/50 text-[11px] uppercase tracking-wide text-ink-muted">
            <tr>
              <th className="px-3 py-2">Code</th>
              <th className="px-3 py-2">Product</th>
              <th className="px-3 py-2">Type</th>
              <th className="px-3 py-2">Drawing / Rev</th>
              <th className="px-3 py-2">Approved BOM</th>
              <th className="px-3 py-2">Instances</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-steel-line">
            {items.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-3 py-6 text-center text-ink-muted">
                  {prodsQ.isLoading ? 'Loading products…' : 'No products found.'}
                </td>
              </tr>
            ) : (
              items.map((p) => (
                <tr key={p.id} className="hover:bg-steel/20">
                  <td className="px-3 py-2 font-mono font-semibold text-navy">
                    {p.code}
                    {p.is_demo && (
                      <span className="ml-1 rounded bg-amber-100 px-1 py-0.5 text-[9px] text-amber-800">
                        SAMPLE
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <div className="font-semibold text-navy">{p.name}</div>
                    {p.customer_name && <div className="text-[11px] text-ink-muted">{p.customer_name}</div>}
                  </td>
                  <td className="px-3 py-2">{p.product_type}</td>
                  <td className="px-3 py-2 font-mono">
                    {p.drawing_number ?? '—'} · Rev {p.engineering_revision}
                  </td>
                  <td className="px-3 py-2 font-mono">
                    {p.approved_bom_code ? (
                      <Link to={`/manufacturing/bom?productId=${p.id}`} className="text-accent underline">
                        {p.approved_bom_code}
                      </Link>
                    ) : (
                      <span className="text-ink-muted">None</span>
                    )}
                  </td>
                  <td className="px-3 py-2 font-mono">{p.instance_count}</td>
                  <td className="px-3 py-2">
                    <StatusBadge tone={p.is_archived ? 'neutral' : 'ok'}>
                      {p.is_archived ? 'ARCHIVED' : p.status}
                    </StatusBadge>
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex items-center gap-2">
                      <Link
                        to={`/manufacturing/bom?productId=${p.id}`}
                        className="text-accent hover:underline"
                      >
                        BOM ({p.bom_count})
                      </Link>
                      {canManage && !p.is_archived && (
                        <button
                          type="button"
                          disabled={archiveMut.isPending}
                          onClick={() => archiveMut.mutate(p.id)}
                          className="inline-flex items-center gap-0.5 text-ink-muted hover:text-red-700 disabled:opacity-40"
                          title="Archive product"
                        >
                          <Archive className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
