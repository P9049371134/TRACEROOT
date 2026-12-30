import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Download, Globe, Plus, RefreshCw, ShieldOff } from 'lucide-react';
import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  createIdentifier,
  identifierPdfUrl,
  identifierPngUrl,
  identifierSvgUrl,
  listIdentifiers,
  publishIdentifier,
  replaceIdentifier,
  revokeIdentifier,
} from '../api/identifiers';
import { fetchInventoryItem, fetchInventoryItems } from '../api/inventory';
import { PaginationBar } from '../components/PaginationBar';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type {
  CodeFormat,
  IdentifierDTO,
  IdentifierTargetType,
  PayloadMode,
} from '../types/identifiers';

export function IdentifiersPage() {
  const [sp] = useSearchParams();
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();

  const canCreate = hasPermission('identifiers.create');
  const canRevoke = hasPermission('identifiers.revoke');
  const canReplace = hasPermission('identifiers.replace');
  const canPublish = hasPermission('identifiers.publish');
  const canExport = hasPermission('labels.export');
  const canEngrave = hasPermission('engraving.export');

  const [q, setQ] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [formatFilter, setFormatFilter] = useState('');
  const [page, setPage] = useState(1);

  const [targetType, setTargetType] = useState<IdentifierTargetType>(
    (sp.get('targetType') as IdentifierTargetType | null) ?? 'MATERIAL_ITEM',
  );
  const [targetId, setTargetId] = useState(sp.get('targetId') ?? '');
  const [targetSearch, setTargetSearch] = useState('');
  const [targetPage, setTargetPage] = useState(1);
  const [codeFormat, setCodeFormat] = useState<CodeFormat>('QR');
  const [payloadMode, setPayloadMode] = useState<PayloadMode>('INTERNAL');
  const [legacyPayload, setLegacyPayload] = useState('');
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [selected, setSelected] = useState<IdentifierDTO | null>(null);
  const [actionKind, setActionKind] = useState<'revoke' | 'replace' | 'publish' | null>(null);
  const [reason, setReason] = useState('');
  const [replaceFmt, setReplaceFmt] = useState<CodeFormat>('DATA_MATRIX');
  const [pubName, setPubName] = useState('');
  const [pubNotes, setPubNotes] = useState('');

  const listQ = useQuery({
    queryKey: ['identifiers', orgId, q, statusFilter, formatFilter, page],
    queryFn: () =>
      listIdentifiers({ q, status: statusFilter, codeFormat: formatFilter, page, pageSize: 20 }),
  });

  const targetPickerQ = useQuery({
    queryKey: ['identifier-targets', orgId, targetSearch, targetPage],
    queryFn: () => fetchInventoryItems({ search: targetSearch || undefined, page: targetPage }),
    enabled: canCreate && targetType === 'MATERIAL_ITEM',
  });
  const directTargetQ = useQuery({
    queryKey: ['identifier-target-direct', orgId, targetId],
    queryFn: () => fetchInventoryItem(targetId),
    enabled: canCreate && targetType === 'MATERIAL_ITEM' && Boolean(targetId),
  });

  const invalidate = () => qc.invalidateQueries({ queryKey: ['identifiers', orgId] });

  const createMut = useMutation({
    mutationFn: () =>
      createIdentifier({
        target_type: targetType,
        target_id: targetId.trim(),
        code_format: codeFormat,
        payload_mode: payloadMode,
        legacy_payload: payloadMode === 'LEGACY' && legacyPayload.trim() ? legacyPayload.trim() : undefined,
      }),
    onSuccess: async (dto) => {
      await invalidate();
      setErrorMsg(null);
      const warn = dto.warnings.length ? ` Warning: ${dto.warnings.join(' ')}` : '';
      setFeedback(`Registered identifier ${dto.human_code ?? dto.id}.${warn}`);
      setSelected(dto);
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : 'Failed to create identifier.'),
  });

  const revokeMut = useMutation({
    mutationFn: ({ id, r }: { id: string; r: string }) => revokeIdentifier(id, r),
    onSuccess: async () => {
      await invalidate();
      setActionKind(null);
      setReason('');
      setFeedback('Identifier revoked. Historical scan logs remain preserved.');
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : 'Failed to revoke.'),
  });

  const replaceMut = useMutation({
    mutationFn: ({ id, r, fmt }: { id: string; r: string; fmt: CodeFormat }) =>
      replaceIdentifier(id, { reason: r, code_format: fmt }),
    onSuccess: async (dto) => {
      await invalidate();
      setActionKind(null);
      setReason('');
      setSelected(dto);
      setFeedback(`Replacement identifier ${dto.human_code ?? dto.id} issued (Rev ${dto.label_revision}).`);
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : 'Failed to replace.'),
  });

  const publishMut = useMutation({
    mutationFn: ({ id, publish }: { id: string; publish: boolean }) =>
      publishIdentifier(id, {
        is_published: publish,
        public_display_name: pubName || undefined,
        public_notes: pubNotes || undefined,
      }),
    onSuccess: async (dto) => {
      await invalidate();
      setActionKind(null);
      setSelected(dto);
      const warn = dto.warnings.length ? ` ${dto.warnings.join(' ')}` : '';
      setFeedback(`Publication updated: ${dto.is_published ? 'Published' : 'Unpublished'}.${warn}`);
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : 'Failed to update publication.'),
  });

  const items = listQ.data?.items ?? [];

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-bold text-navy">QR & Data Matrix Identifiers</h1>
        <p className="mt-0.5 text-xs text-ink-muted">
          Generate standards-compatible QR and ECC200 Data Matrix codes, export pure-vector engraving
          artwork, printable PDF labels, and manage revocation, replacement, and public verification.
        </p>
      </div>

      {feedback && (
        <div className="rounded border border-emerald-300 bg-emerald-50 p-2.5 text-xs text-emerald-900">
          {feedback}
        </div>
      )}
      {errorMsg && (
        <div className="rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900" role="alert">
          {errorMsg}
        </div>
      )}

      {listQ.isError && (
        <div role="alert" className="rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900">
          Unable to load identifiers list.
        </div>
      )}
      {targetPickerQ.isError && (
        <div role="alert" className="rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900">
          Unable to load material target options.
        </div>
      )}

      {canCreate && (
        <section className="rounded border border-steel-line bg-white p-4">
          <h2 className="mb-3 flex items-center gap-1.5 text-sm font-bold text-navy">
            <Plus className="h-4 w-4" />
            Register / Reuse Active Identifier
          </h2>
          <form
            className="grid gap-3 md:grid-cols-5"
            onSubmit={(e) => {
              e.preventDefault();
              createMut.mutate();
            }}
          >
            <select
              value={targetType}
              onChange={(e) => setTargetType(e.target.value as IdentifierTargetType)}
              className="rounded border border-steel-strong px-2.5 py-1.5 text-xs"
            >
              <option value="MATERIAL_ITEM">Material Item / Sheet</option>
              <option value="MATERIAL_BATCH">Material Batch</option>
              <option value="PRODUCT">Product</option>
              <option value="PRODUCT_INSTANCE">Product Instance</option>
              <option value="ASSEMBLY">Assembly</option>
            </select>
            {targetType === 'MATERIAL_ITEM' ? (
              <div className="space-y-1.5 md:col-span-2">
                <div className="flex items-center gap-1.5">
                  <input
                    type="search"
                    value={targetSearch}
                    onChange={(e) => {
                      setTargetSearch(e.target.value);
                      setTargetPage(1);
                    }}
                    placeholder="Search material code, heat, or grade…"
                    className="flex-1 rounded border border-steel-strong px-2 py-1 text-xs"
                  />
                  <button type="button" disabled={targetPage <= 1} onClick={() => setTargetPage((p) => p - 1)} className="rounded border border-steel-strong px-1.5 py-1 text-[10px] disabled:opacity-40">Prev</button>
                  <button type="button" disabled={!targetPickerQ.data || targetPage * targetPickerQ.data.page_size >= targetPickerQ.data.total} onClick={() => setTargetPage((p) => p + 1)} className="rounded border border-steel-strong px-1.5 py-1 text-[10px] disabled:opacity-40">Next</button>
                </div>
                <select
                  required
                  value={targetId}
                  onChange={(e) => setTargetId(e.target.value)}
                  className="w-full rounded border border-steel-strong px-2.5 py-1.5 text-xs"
                >
                  <option value="">Select Material Item…</option>
                  {directTargetQ.data &&
                    !(targetPickerQ.data?.items ?? []).some((x) => x.id === directTargetQ.data?.id) && (
                      <option value={directTargetQ.data.id}>
                        {directTargetQ.data.code} — {directTargetQ.data.grade_name} ({directTargetQ.data.shape_type.replace(/_/g, ' ')}) [{directTargetQ.data.status}]
                      </option>
                    )}
                  {(targetPickerQ.data?.items ?? []).map((it) => (
                    <option key={it.id} value={it.id}>
                      {it.code} — {it.grade_name} ({it.shape_type.replace(/_/g, ' ')}) [{it.status}]
                    </option>
                  ))}
                </select>
              </div>
            ) : (
              <input
                type="text"
                required
                value={targetId}
                onChange={(e) => setTargetId(e.target.value)}
                placeholder="Target UUID"
                className="rounded border border-steel-strong px-2.5 py-1.5 font-mono text-xs md:col-span-2"
              />
            )}
            <select
              value={codeFormat}
              onChange={(e) => setCodeFormat(e.target.value as CodeFormat)}
              className="rounded border border-steel-strong px-2.5 py-1.5 text-xs"
            >
              <option value="QR">QR Code</option>
              <option value="DATA_MATRIX">Data Matrix (ECC200)</option>
            </select>
            <select
              value={payloadMode}
              onChange={(e) => setPayloadMode(e.target.value as PayloadMode)}
              className="rounded border border-steel-strong px-2.5 py-1.5 text-xs"
            >
              <option value="INTERNAL">Internal Opaque ID</option>
              <option value="PUBLIC_URL">Public Verify URL</option>
              <option value="LEGACY">Legacy TRACEROOT://</option>
            </select>
            {payloadMode === 'LEGACY' && (
              <input
                type="text"
                value={legacyPayload}
                onChange={(e) => setLegacyPayload(e.target.value)}
                placeholder="Optional custom legacy payload"
                className="rounded border border-steel-strong px-2.5 py-1.5 font-mono text-xs md:col-span-4"
              />
            )}
            <button
              type="submit"
              disabled={createMut.isPending}
              className="rounded bg-navy px-4 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
            >
              {createMut.isPending ? 'Generating…' : 'Generate Identifier'}
            </button>
          </form>
        </section>
      )}

      {/* Filter bar */}
      <div className="flex flex-wrap gap-2">
        <input
          type="search"
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setPage(1);
          }}
          placeholder="Search ID / payload…"
          className="rounded border border-steel-strong bg-white px-3 py-1.5 text-xs"
        />
        <select
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value);
            setPage(1);
          }}
          className="rounded border border-steel-strong bg-white px-2.5 py-1.5 text-xs"
        >
          <option value="">All Statuses</option>
          <option value="ACTIVE">Active</option>
          <option value="REPLACED">Replaced</option>
          <option value="REVOKED">Revoked</option>
        </select>
        <select
          value={formatFilter}
          onChange={(e) => {
            setFormatFilter(e.target.value);
            setPage(1);
          }}
          className="rounded border border-steel-strong bg-white px-2.5 py-1.5 text-xs"
        >
          <option value="">All Formats</option>
          <option value="QR">QR</option>
          <option value="DATA_MATRIX">Data Matrix</option>
        </select>
      </div>

      {/* Identifiers Table */}
      <div className="overflow-x-auto rounded border border-steel-line bg-white">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-steel-line bg-steel/60 text-[11px] uppercase text-ink-muted">
            <tr>
              <th className="px-3 py-2">Code / Rev</th>
              <th className="px-3 py-2">Target</th>
              <th className="px-3 py-2">Format / Mode</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Public</th>
              <th className="px-3 py-2 text-right">Exports & Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-steel-line">
            {items.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-3 py-6 text-center text-ink-muted">
                  {listQ.isLoading ? 'Loading identifiers…' : 'No identifiers registered yet.'}
                </td>
              </tr>
            ) : (
              items.map((row) => (
                <tr key={row.id} className="hover:bg-steel/25">
                  <td className="px-3 py-2 font-mono font-bold text-navy">
                    {row.human_code ?? row.id.slice(0, 8)}
                    <span className="ml-1.5 text-[10px] font-normal text-ink-muted">
                      Rev {row.label_revision}
                    </span>
                  </td>
                  <td className="px-3 py-2">
                    <div className="font-mono font-semibold text-navy">{row.target_display_code}</div>
                    <div className="text-[10px] text-ink-muted">{row.target_type}</div>
                  </td>
                  <td className="px-3 py-2">
                    <div className="font-semibold">{row.code_format}</div>
                    <div className="text-[10px] text-ink-muted">{row.payload_mode}</div>
                  </td>
                  <td className="px-3 py-2">
                    <StatusBadge
                      tone={row.status === 'ACTIVE' ? 'ok' : row.status === 'REVOKED' ? 'err' : 'warn'}
                    >
                      {row.status}
                    </StatusBadge>
                  </td>
                  <td className="px-3 py-2">
                    {row.is_published ? (
                      <StatusBadge tone="ok">Published</StatusBadge>
                    ) : (
                      <span className="text-[10px] text-ink-muted">Private</span>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap justify-end gap-1.5">
                      {canExport && (
                        <>
                          <a
                            href={identifierSvgUrl(row.id, { sizeMm: 25 })}
                            className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-1 text-[10px] font-semibold hover:bg-steel"
                          >
                            <Download className="h-3 w-3" /> SVG
                          </a>
                          <a
                            href={identifierPngUrl(row.id, { sizeMm: 30, dpi: 300 })}
                            className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-1 text-[10px] font-semibold hover:bg-steel"
                          >
                            PNG
                          </a>
                          <a
                            href={identifierPdfUrl(row.id)}
                            className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-1 text-[10px] font-semibold hover:bg-steel"
                          >
                            PDF
                          </a>
                        </>
                      )}
                      {canEngrave && (
                        <a
                          href={identifierSvgUrl(row.id, { sizeMm: 25, engraving: true, symbolOnly: true })}
                          className="rounded border border-navy px-2 py-1 text-[10px] font-semibold text-navy hover:bg-steel"
                        >
                          Engrave SVG
                        </a>
                      )}
                      {canReplace && row.status === 'ACTIVE' && (
                        <button
                          type="button"
                          onClick={() => {
                            setSelected(row);
                            setReplaceFmt(row.code_format === 'QR' ? 'DATA_MATRIX' : 'QR');
                            setActionKind('replace');
                          }}
                          className="inline-flex items-center gap-1 rounded border border-amber-400 px-2 py-1 text-[10px] font-semibold text-amber-900 hover:bg-amber-50"
                        >
                          <RefreshCw className="h-3 w-3" /> Replace
                        </button>
                      )}
                      {canRevoke && row.status === 'ACTIVE' && (
                        <button
                          type="button"
                          onClick={() => {
                            setSelected(row);
                            setActionKind('revoke');
                          }}
                          className="inline-flex items-center gap-1 rounded border border-red-300 px-2 py-1 text-[10px] font-semibold text-red-800 hover:bg-red-50"
                        >
                          <ShieldOff className="h-3 w-3" /> Revoke
                        </button>
                      )}
                      {canPublish && row.status === 'ACTIVE' && (
                        <button
                          type="button"
                          onClick={() => {
                            setSelected(row);
                            setPubName(row.public_display_name ?? '');
                            setPubNotes(row.public_notes ?? '');
                            setActionKind('publish');
                          }}
                          className="inline-flex items-center gap-1 rounded border border-emerald-400 px-2 py-1 text-[10px] font-semibold text-emerald-900 hover:bg-emerald-50"
                        >
                          <Globe className="h-3 w-3" /> {row.is_published ? 'Unpublish' : 'Publish'}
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

      {/* Pagination */}
      {listQ.data && listQ.data.total > 0 && (
        <div className="rounded border border-steel-line bg-white">
          <PaginationBar
            page={page}
            pageSize={20}
            total={listQ.data.total}
            onPageChange={setPage}
            disabled={listQ.isFetching}
          />
        </div>
      )}

      {/* Action Modal */}
      {selected && actionKind && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={
            actionKind === 'revoke'
              ? `Revoke ${selected.human_code ?? selected.id}`
              : actionKind === 'replace'
                ? `Replace ${selected.human_code ?? selected.id}`
                : `${selected.is_published ? 'Unpublish' : 'Publish'} ${selected.human_code ?? selected.id}`
          }
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
        >
          <div className="w-full max-w-md rounded border border-steel-line bg-white p-5 shadow-lg">
            <h3 className="text-sm font-bold text-navy">
              {actionKind === 'revoke' && `Revoke ${selected.human_code ?? selected.id}`}
              {actionKind === 'replace' && `Replace ${selected.human_code ?? selected.id}`}
              {actionKind === 'publish' &&
                `${selected.is_published ? 'Unpublish' : 'Publish'} ${selected.human_code ?? selected.id}`}
            </h3>

            {actionKind === 'publish' ? (
              <div className="mt-3 space-y-2 text-xs">
                <p className="text-ink-muted">
                  Only allowlisted non-sensitive fields (display name, component code, grade, quality
                  status, public notes) are exposed when public verification is enabled on the server.
                </p>
                <input
                  type="text"
                  value={pubName}
                  onChange={(e) => setPubName(e.target.value)}
                  placeholder="Manufacturer display name"
                  className="w-full rounded border border-steel-strong px-2.5 py-1.5"
                />
                <textarea
                  value={pubNotes}
                  onChange={(e) => setPubNotes(e.target.value)}
                  placeholder="Optional public note"
                  rows={2}
                  className="w-full rounded border border-steel-strong px-2.5 py-1.5"
                />
              </div>
            ) : (
              <div className="mt-3 space-y-2 text-xs">
                {actionKind === 'replace' && (
                  <select
                    value={replaceFmt}
                    onChange={(e) => setReplaceFmt(e.target.value as CodeFormat)}
                    className="w-full rounded border border-steel-strong px-2.5 py-1.5"
                  >
                    <option value="QR">Replacement Format: QR</option>
                    <option value="DATA_MATRIX">Replacement Format: Data Matrix (ECC200)</option>
                  </select>
                )}
                <textarea
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder="Reason (required for audit log, min 3 chars)"
                  rows={3}
                  className="w-full rounded border border-steel-strong px-2.5 py-1.5"
                />
              </div>
            )}

            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                disabled={revokeMut.isPending || replaceMut.isPending || publishMut.isPending}
                onClick={() => {
                  setActionKind(null);
                  setReason('');
                }}
                className="rounded border border-steel-strong px-3 py-1.5 text-xs disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={
                  revokeMut.isPending ||
                  replaceMut.isPending ||
                  publishMut.isPending ||
                  (actionKind !== 'publish' && reason.trim().length < 3)
                }
                onClick={() => {
                  if (actionKind === 'revoke') {
                    revokeMut.mutate({ id: selected.id, r: reason.trim() });
                  } else if (actionKind === 'replace') {
                    replaceMut.mutate({ id: selected.id, r: reason.trim(), fmt: replaceFmt });
                  } else {
                    publishMut.mutate({ id: selected.id, publish: !selected.is_published });
                  }
                }}
                className="rounded bg-navy px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
              >
                {revokeMut.isPending || replaceMut.isPending || publishMut.isPending
                  ? 'Saving…'
                  : 'Confirm'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
