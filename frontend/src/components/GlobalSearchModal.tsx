import { useQuery } from '@tanstack/react-query';
import {
  Boxes,
  Building2,
  ClipboardCheck,
  FileBadge2,
  Layers,
  Package,
  Scissors,
  Search,
  ShieldAlert,
  Truck,
  Wrench,
  X,
} from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { searchTraceability } from '../api/traceability';
import type { SearchHitDTO } from '../types/traceability';

const GROUP_META: Record<string, { label: string; icon: typeof Boxes }> = {
  materials: { label: 'Materials, Components & Remnants', icon: Boxes },
  batches: { label: 'Batches & Heat Numbers', icon: Layers },
  cutting_operations: { label: 'Cutting Operations', icon: Scissors },
  products: { label: 'Products', icon: Package },
  product_instances: { label: 'Product Serials', icon: Package },
  work_orders: { label: 'Assembly Work Orders', icon: Wrench },
  assemblies: { label: 'Assemblies', icon: Wrench },
  suppliers: { label: 'Suppliers', icon: Truck },
  customers: { label: 'Customers', icon: Building2 },
  inspections: { label: 'Inspections', icon: ClipboardCheck },
  certificates: { label: 'Certificates & Documents', icon: FileBadge2 },
  ncrs: { label: 'Non-Conformance Reports', icon: ShieldAlert },
  drawings: { label: 'Engineering Drawings', icon: Layers },
};

interface GlobalSearchModalProps {
  open: boolean;
  onClose: () => void;
}

export function GlobalSearchModal({ open, onClose }: GlobalSearchModalProps) {
  const [term, setTerm] = useState('');
  const [debounced, setDebounced] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();

  useEffect(() => {
    if (open) {
      setActiveIndex(0);
      setTimeout(() => inputRef.current?.focus(), 20);
    } else {
      setTerm('');
      setDebounced('');
    }
  }, [open]);

  useEffect(() => {
    const id = setTimeout(() => setDebounced(term.trim()), 180);
    return () => clearTimeout(id);
  }, [term]);

  const searchQ = useQuery({
    queryKey: ['global-search', debounced],
    queryFn: () => searchTraceability(debounced),
    enabled: open && debounced.length >= 2,
    staleTime: 10_000,
  });

  const flatHits = useMemo(() => {
    const list: Array<{ group: string; hit: SearchHitDTO }> = [];
    const groups = searchQ.data?.groups ?? {};
    for (const [gk, hits] of Object.entries(groups)) {
      for (const hit of hits) {
        list.push({ group: gk, hit });
      }
    }
    return list;
  }, [searchQ.data]);

  useEffect(() => {
    setActiveIndex(0);
  }, [flatHits.length]);

  const selectHit = (hit: SearchHitDTO) => {
    onClose();
    navigate(hit.route_href);
  };

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        setActiveIndex((i) => Math.min(i + 1, Math.max(0, flatHits.length - 1)));
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setActiveIndex((i) => Math.max(i - 1, 0));
      } else if (e.key === 'Enter' && flatHits[activeIndex]) {
        e.preventDefault();
        selectHit(flatHits[activeIndex].hit);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  if (!open) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Global Search"
      className="fixed inset-0 z-50 flex items-start justify-center bg-slate-900/55 px-4 pt-16 backdrop-blur-[1px]"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-2xl overflow-hidden rounded-lg border border-steel-line bg-white shadow-2xl dark:border-slate-700 dark:bg-slate-900">
        <div className="flex items-center gap-2.5 border-b border-steel-line px-4 py-3 dark:border-slate-700">
          <Search className="h-4 w-4 shrink-0 text-ink-muted" aria-hidden="true" />
          <input
            ref={inputRef}
            type="text"
            value={term}
            onChange={(e) => setTerm(e.target.value)}
            placeholder="Search Material ID, Batch, Heat No, Cutting Op, Product Serial, Supplier…"
            className="w-full bg-transparent text-sm text-ink placeholder:text-ink-muted focus:outline-none dark:text-slate-100"
          />
          <kbd className="hidden rounded border border-steel-strong px-1.5 py-0.5 font-mono text-[10px] text-ink-muted sm:inline">
            ESC
          </kbd>
          <button
            type="button"
            aria-label="Close search"
            onClick={onClose}
            className="rounded p-1 text-ink-muted hover:bg-steel dark:hover:bg-slate-800"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="max-h-[60vh] overflow-y-auto p-2">
          {debounced.length < 2 ? (
            <div className="px-3 py-8 text-center text-xs text-ink-muted">
              Type at least 2 characters to search across inventory, genealogy, cutting operations, products, work orders, suppliers, and customers.
            </div>
          ) : searchQ.isLoading ? (
            <div className="space-y-2 p-3">
              {[1, 2, 3].map((n) => (
                <div key={n} className="h-10 animate-pulse rounded bg-steel-bg dark:bg-slate-800" />
              ))}
            </div>
          ) : searchQ.isError ? (
            <div className="px-3 py-6 text-center text-xs text-status-err">
              Search is currently unavailable. Please try again.
            </div>
          ) : flatHits.length === 0 ? (
            <div className="px-3 py-8 text-center text-xs text-ink-muted">
              No authorized records matched <span className="font-semibold text-navy dark:text-white">&ldquo;{debounced}&rdquo;</span>.
            </div>
          ) : (
            Object.entries(searchQ.data?.groups ?? {}).map(([groupKey, hits]) => {
              const meta = GROUP_META[groupKey] ?? { label: groupKey.replace(/_/g, ' '), icon: Boxes };
              const Icon = meta.icon;
              return (
                <div key={groupKey} className="mb-2">
                  <div className="flex items-center gap-1.5 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-wider text-ink-muted">
                    <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{meta.label}</span>
                  </div>
                  {hits.map((hit) => {
                    const idx = flatHits.findIndex(
                      (x) => x.group === groupKey && x.hit.entity_id === hit.entity_id,
                    );
                    const isActive = idx === activeIndex;
                    return (
                      <button
                        key={`${groupKey}-${hit.entity_id}`}
                        type="button"
                        onMouseEnter={() => setActiveIndex(idx)}
                        onClick={() => selectHit(hit)}
                        className={`flex w-full items-center justify-between gap-3 rounded-md px-3 py-2 text-left text-xs transition-colors ${
                          isActive
                            ? 'bg-emerald-50 text-navy dark:bg-emerald-950/60 dark:text-white'
                            : 'text-ink hover:bg-steel-bg dark:text-slate-200 dark:hover:bg-slate-800'
                        }`}
                      >
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span className="font-mono font-semibold text-accent">{hit.code}</span>
                            <span className="truncate font-medium">{hit.title}</span>
                          </div>
                          {hit.subtitle && (
                            <div className="truncate text-[11px] text-ink-muted">{hit.subtitle}</div>
                          )}
                        </div>
                        {hit.status && (
                          <span className="shrink-0 rounded bg-steel px-1.5 py-0.5 font-mono text-[10px] font-semibold text-navy dark:bg-slate-700 dark:text-slate-100">
                            {hit.status}
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
