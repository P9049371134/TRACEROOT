import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import {
  documentDownloadUrl,
  fetchDocuments,
  revokeDocument,
  supersedeDocument,
  uploadDocument,
  verifyDocument,
  verifyDocumentChecksum,
} from '../api/quality';
import { PaginationBar } from '../components/PaginationBar';
import { ReasonPromptModal } from '../components/ReasonPromptModal';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type { ChecksumVerifyDTO, DocumentDTO } from '../types/quality';
import { formatIndianDate } from '../utils/factoryDate';

interface CertificatesPageProps {
  mode: 'certificates' | 'documents';
}

const CERT_TYPES = [
  { value: 'MTC', label: 'Material Test Certificate (MTC)' },
  { value: 'SUPPLIER_CERT', label: 'Supplier Certificate' },
  { value: 'MANUFACTURER_CERT', label: 'Manufacturer Certificate' },
  { value: 'CHEMICAL_REPORT', label: 'Chemical Composition Report' },
  { value: 'MECHANICAL_REPORT', label: 'Mechanical Test Report' },
];

const DOC_TYPES = [
  { value: 'INSPECTION_REPORT', label: 'Dimensional Inspection Report' },
  { value: 'PURCHASE_INVOICE', label: 'Purchase Invoice (Confidential Financial)' },
  { value: 'DELIVERY_CHALLAN', label: 'Delivery Challan' },
  { value: 'ENGINEERING_DRAWING', label: 'Engineering Drawing' },
  { value: 'OTHER', label: 'Other Supporting Document' },
];

export function CertificatesPage({ mode }: CertificatesPageProps) {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();

  const isCertMode = mode === 'certificates';
  const canUpload = isCertMode
    ? hasPermission('certificates.upload') || hasPermission('certificates.manage')
    : hasPermission('documents.upload');
  const canVerify = hasPermission('certificates.verify');
  const canRevoke = hasPermission('certificates.revoke');
  const canDownload = hasPermission('documents.download');

  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [page, setPage] = useState(1);
  const [showUpload, setShowUpload] = useState(false);
  const [revokingDoc, setRevokingDoc] = useState<DocumentDTO | null>(null);
  const [revokeErr, setRevokeErr] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [docType, setDocType] = useState(isCertMode ? 'MTC' : 'INSPECTION_REPORT');
  const [certNo, setCertNo] = useState('');
  const [issuer, setIssuer] = useState('');
  const [heatNo, setHeatNo] = useState('');
  const [batchNo, setBatchNo] = useState('');
  const [spec, setSpec] = useState('');
  const [expiryDate, setExpiryDate] = useState('');
  const [remarks, setRemarks] = useState('');
  const [previewDoc, setPreviewDoc] = useState<DocumentDTO | null>(null);
  const [checksumInfo, setChecksumInfo] = useState<ChecksumVerifyDTO | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const q = useQuery({
    queryKey: ['documents', orgId, mode, statusFilter, search, page],
    queryFn: () =>
      fetchDocuments({
        category: mode,
        verificationStatus: statusFilter || undefined,
        search: search || undefined,
        page,
      }),
  });

  const invalidateDocs = async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ['documents', orgId] }),
      qc.invalidateQueries({ queryKey: ['item-documents', orgId] }),
      qc.invalidateQueries({ queryKey: ['quality-dashboard', orgId] }),
    ]);
  };

  const upMut = useMutation({
    mutationFn: async () => {
      if (!file) throw new Error('Select a PDF, PNG, or JPEG file.');
      const fd = new FormData();
      fd.append('file', file);
      fd.append('document_type', docType);
      if (certNo.trim()) fd.append('certificate_number', certNo.trim());
      if (issuer.trim()) fd.append('issuing_org', issuer.trim());
      if (heatNo.trim()) fd.append('heat_number', heatNo.trim());
      if (batchNo.trim()) fd.append('batch_number', batchNo.trim());
      if (spec.trim()) fd.append('specification', spec.trim());
      if (expiryDate) fd.append('expiry_date', expiryDate);
      if (remarks.trim()) fd.append('remarks', remarks.trim());
      return uploadDocument(fd);
    },
    onSuccess: async (doc) => {
      setErr(null);
      setMsg(`Uploaded ${doc.code ?? doc.original_filename} (SHA-256 recorded).`);
      setShowUpload(false);
      setFile(null);
      setCertNo('');
      setIssuer('');
      setHeatNo('');
      setBatchNo('');
      setSpec('');
      setRemarks('');
      await invalidateDocs();
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Upload failed.'),
  });

  const verifyMut = useMutation({
    mutationFn: (p: { id: string; decision: 'VERIFIED' | 'REJECTED' }) =>
      verifyDocument(p.id, { decision: p.decision }),
    onSuccess: async (doc) => {
      setErr(null);
      setMsg(`Certificate ${doc.code} marked ${doc.verification_status}.`);
      setPreviewDoc(doc);
      await invalidateDocs();
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Verification failed.'),
  });

  const revokeMut = useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) => revokeDocument(id, reason),
    onSuccess: async (doc) => {
      setRevokingDoc(null);
      setRevokeErr(null);
      setErr(null);
      setMsg(`Certificate ${doc.code} revoked.`);
      setPreviewDoc(doc);
      await invalidateDocs();
    },
    onError: (e) => {
      const m = e instanceof Error ? e.message : 'Revocation failed.';
      setRevokeErr(m);
      setErr(m);
    },
  });

  const supersedeMut = useMutation({
    mutationFn: async (p: { id: string; newFile: File }) => {
      const fd = new FormData();
      fd.append('file', p.newFile);
      return supersedeDocument(p.id, fd);
    },
    onSuccess: async (doc) => {
      setErr(null);
      setMsg(`Uploaded new revision ${doc.code} (Rev ${doc.revision}).`);
      setPreviewDoc(doc);
      await invalidateDocs();
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Revision upload failed.'),
  });

  const checkChecksum = async (id: string) => {
    try {
      const res = await verifyDocumentChecksum(id);
      setChecksumInfo(res);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Checksum verification failed.');
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy">
            {isCertMode ? 'Material Test Certificates' : 'Document Library'}
          </h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            {isCertMode
              ? 'Manage MTCs, supplier certificates, revisions, metadata checks, and human verification decisions.'
              : 'Secure org-scoped PDF, PNG, and JPEG storage. Antivirus scanning & OCR are deferred.'}
          </p>
        </div>
        {canUpload && (
          <button
            type="button"
            onClick={() => setShowUpload((s) => !s)}
            className="rounded bg-navy px-4 py-2 text-xs font-semibold text-white hover:bg-navy-hover"
          >
            {showUpload ? 'Close Upload' : `+ Upload ${isCertMode ? 'Certificate' : 'Document'}`}
          </button>
        )}
      </div>

      {msg && <div className="rounded border border-[#10b981]/40 bg-[#ecfdf5] px-4 py-2 text-sm text-[#065f46]">{msg}</div>}
      {err && <div className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-sm text-[#8f1d1d]">{err}</div>}

      {showUpload && (
        <section className="space-y-3 rounded-md border border-navy/30 bg-white p-4 text-xs">
          <h2 className="text-sm font-bold text-navy">Upload File (PDF, PNG, JPEG — max 15 MB)</h2>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <label>
              <span className="font-semibold text-ink">Document Type *</span>
              <select
                value={docType}
                onChange={(e) => setDocType(e.target.value)}
                className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
              >
                {(isCertMode ? CERT_TYPES : DOC_TYPES).map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span className="font-semibold text-ink">File *</span>
              <input
                type="file"
                accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="mt-1 w-full rounded border border-steel-strong px-2 py-1 text-xs"
              />
            </label>
            {isCertMode && (
              <>
                <label>
                  <span className="font-semibold text-ink">Certificate Number</span>
                  <input value={certNo} onChange={(e) => setCertNo(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
                </label>
                <label>
                  <span className="font-semibold text-ink">Issuing Organization</span>
                  <input value={issuer} onChange={(e) => setIssuer(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
                </label>
                <label>
                  <span className="font-semibold text-ink">Heat Number</span>
                  <input value={heatNo} onChange={(e) => setHeatNo(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm font-mono" />
                </label>
                <label>
                  <span className="font-semibold text-ink">Expiry Date</span>
                  <input type="date" value={expiryDate} onChange={(e) => setExpiryDate(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
                </label>
              </>
            )}
          </div>
          <label className="block">
            <span className="font-semibold text-ink">Remarks</span>
            <input value={remarks} onChange={(e) => setRemarks(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
          </label>
          <button
            type="button"
            disabled={!file || upMut.isPending}
            onClick={() => upMut.mutate()}
            className="rounded bg-navy px-4 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
          >
            {upMut.isPending ? 'Uploading…' : 'Upload & Record Checksum'}
          </button>
        </section>
      )}

      <div className="flex flex-wrap items-center gap-3 rounded-md border border-steel-line bg-white p-3">
        <input
          placeholder="Search code, cert no, heat no, filename…"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(1);
          }}
          className="w-72 rounded border border-steel-strong px-3 py-1.5 text-sm"
        />
        <select
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value);
            setPage(1);
          }}
          className="rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
        >
          <option value="">All statuses</option>
          <option value="UPLOADED">Uploaded</option>
          <option value="PENDING_VERIFICATION">Pending Verification</option>
          <option value="VERIFIED">Verified</option>
          <option value="REJECTED">Rejected</option>
          <option value="SUPERSEDED">Superseded</option>
          <option value="REVOKED">Revoked</option>
        </select>
      </div>

      <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
        {q.isLoading ? (
          <p className="p-4 text-sm text-ink-muted">Loading documents…</p>
        ) : q.isError ? (
          <p role="alert" className="p-4 text-sm text-status-err">Unable to load documents.</p>
        ) : (q.data?.items ?? []).length === 0 ? (
          <p className="p-6 text-sm text-ink-muted">No {isCertMode ? 'certificates' : 'documents'} uploaded yet.</p>
        ) : (
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                <th className="px-3 py-2.5">Code / Rev</th>
                <th className="px-3 py-2.5">Type</th>
                <th className="px-3 py-2.5">Cert No / Filename</th>
                <th className="px-3 py-2.5">Heat No</th>
                <th className="px-3 py-2.5">Expiry</th>
                <th className="px-3 py-2.5">Status</th>
                <th className="px-3 py-2.5">Warnings</th>
                <th className="px-3 py-2.5">Actions</th>
              </tr>
            </thead>
            <tbody>
              {(q.data?.items ?? []).map((doc) => (
                <tr key={doc.id} className="border-b border-steel-bg">
                  <td className="px-3 py-2.5 font-mono font-semibold text-navy">
                    {doc.code ?? '—'} <span className="text-ink-muted">v{doc.revision}</span>
                  </td>
                  <td className="px-3 py-2.5">{doc.document_type.replace(/_/g, ' ')}</td>
                  <td className="px-3 py-2.5 font-mono">
                    {doc.certificate_number ?? doc.original_filename ?? '—'}
                    {doc.is_confidential_financial && (
                      <span className="ml-1.5 rounded bg-[#fef3c7] px-1.5 py-0.5 text-[10px] font-semibold text-[#92400e]">
                        FINANCIAL
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2.5 font-mono">{doc.heat_number ?? '—'}</td>
                  <td className="px-3 py-2.5 font-mono">{doc.expiry_date ? formatIndianDate(doc.expiry_date) : '—'}</td>
                  <td className="px-3 py-2.5">
                    <StatusBadge
                      tone={
                        doc.verification_status === 'VERIFIED'
                          ? 'ok'
                          : doc.verification_status === 'REJECTED' || doc.verification_status === 'REVOKED'
                            ? 'err'
                            : 'warn'
                      }
                    >
                      {doc.verification_status.replace(/_/g, ' ')}
                    </StatusBadge>
                  </td>
                  <td className="px-3 py-2.5">
                    {doc.mismatches.length > 0 ? (
                      <span className="font-semibold text-[#92400e]">{doc.mismatches.length} issue(s)</span>
                    ) : (
                      <span className="text-ink-muted">None</span>
                    )}
                  </td>
                  <td className="px-3 py-2.5 space-x-2">
                    <button
                      type="button"
                      onClick={() => {
                        setPreviewDoc(doc);
                        setChecksumInfo(null);
                      }}
                      className="font-semibold text-accent hover:underline"
                    >
                      Inspect
                    </button>
                    {canDownload && (
                      <a
                        href={documentDownloadUrl(doc.id, false)}
                        className="font-semibold text-navy hover:underline"
                      >
                        Download
                      </a>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {q.data && q.data.total > 0 && (
          <PaginationBar
            page={page}
            pageSize={q.data.page_size}
            total={q.data.total}
            onPageChange={setPage}
            disabled={q.isFetching}
          />
        )}
      </div>
      {previewDoc && (
        <section className="space-y-3 rounded-md border border-navy/30 bg-white p-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-bold text-navy">
              {previewDoc.code} — {previewDoc.original_filename} (Rev {previewDoc.revision})
            </h2>
            <button type="button" onClick={() => setPreviewDoc(null)} className="text-ink-muted hover:underline">
              Close
            </button>
          </div>

          {previewDoc.mismatches.length > 0 && (
            <div className="space-y-1 rounded border border-[#f59e0b]/50 bg-[#fffbeb] p-3 text-[#92400e]">
              <div className="font-semibold">Metadata Discrepancies:</div>
              {previewDoc.mismatches.map((m, i) => (
                <div key={i}>
                  • <strong>{m.code}:</strong> {m.message}{' '}
                  {m.certificate_value ? `(Cert: ${m.certificate_value} vs Record: ${m.record_value ?? '—'})` : ''}
                </div>
              ))}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-ink-muted">
            <span>SHA-256: {previewDoc.checksum_sha256 ?? '—'}</span>
            <button
              type="button"
              onClick={() => void checkChecksum(previewDoc.id)}
              className="rounded border border-steel-strong px-2 py-0.5 font-sans text-xs font-semibold text-navy hover:bg-steel"
            >
              Verify Checksum
            </button>
          </div>
          {checksumInfo && (
            <div
              className={`rounded border px-3 py-2 text-xs ${
                checksumInfo.integrity_ok
                  ? 'border-[#10b981]/40 bg-[#ecfdf5] text-[#065f46]'
                  : 'border-status-err/40 bg-[#fde8e8] text-[#8f1d1d]'
              }`}
            >
              {checksumInfo.integrity_note}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2">
            {canVerify && !['SUPERSEDED', 'REVOKED'].includes(previewDoc.verification_status) && (
              <>
                <button
                  type="button"
                  disabled={verifyMut.isPending || revokeMut.isPending || supersedeMut.isPending}
                  onClick={() => verifyMut.mutate({ id: previewDoc.id, decision: 'VERIFIED' })}
                  className="rounded bg-[#065f46] px-3 py-1.5 font-semibold text-white hover:opacity-90 disabled:opacity-50"
                >
                  Mark Verified
                </button>
                <button
                  type="button"
                  disabled={verifyMut.isPending || revokeMut.isPending || supersedeMut.isPending}
                  onClick={() => verifyMut.mutate({ id: previewDoc.id, decision: 'REJECTED' })}
                  className="rounded bg-[#8f1d1d] px-3 py-1.5 font-semibold text-white hover:opacity-90 disabled:opacity-50"
                >
                  Reject
                </button>
              </>
            )}
            {canRevoke && previewDoc.verification_status !== 'REVOKED' && (
              <button
                type="button"
                disabled={verifyMut.isPending || revokeMut.isPending || supersedeMut.isPending}
                onClick={() => {
                  setRevokeErr(null);
                  setRevokingDoc(previewDoc);
                }}
                className="rounded border border-[#8f1d1d] px-3 py-1.5 font-semibold text-[#8f1d1d] hover:bg-[#fff5f5] disabled:opacity-50"
              >
                Revoke
              </button>
            )}
            {canUpload && previewDoc.verification_status !== 'SUPERSEDED' && (
              <label className={`rounded border border-steel-strong px-3 py-1.5 font-semibold text-navy hover:bg-steel ${supersedeMut.isPending ? 'opacity-50 pointer-events-none' : 'cursor-pointer'}`}>
                {supersedeMut.isPending ? 'Uploading…' : 'Upload Revision'}
                <input
                  type="file"
                  disabled={supersedeMut.isPending}
                  className="sr-only"
                  accept=".pdf,.png,.jpg,.jpeg"
                  onChange={(e) => {
                    const nf = e.target.files?.[0];
                    if (nf) supersedeMut.mutate({ id: previewDoc.id, newFile: nf });
                    e.target.value = '';
                  }}
                />
              </label>
            )}
          </div>

          {canDownload && previewDoc.mime_type?.startsWith('image/') && (
            <img
              src={documentDownloadUrl(previewDoc.id, true)}
              alt={previewDoc.original_filename ?? 'Document preview'}
              className="max-h-96 rounded border border-steel-line object-contain"
            />
          )}
          {canDownload && previewDoc.mime_type === 'application/pdf' && (
            <iframe
              title={previewDoc.original_filename ?? 'PDF preview'}
              src={documentDownloadUrl(previewDoc.id, true)}
              className="h-96 w-full rounded border border-steel-line"
            />
          )}
        </section>
      )}

      {revokingDoc && (
        <ReasonPromptModal
          title={`Revoke ${revokingDoc.code ?? revokingDoc.original_filename}`}
          description="Revoked documents remain preserved in audit history and cannot be linked to new inspections."
          confirmLabel="Revoke Document"
          confirmVariant="danger"
          minLength={3}
          submitting={revokeMut.isPending}
          error={revokeErr}
          onClose={() => {
            setRevokingDoc(null);
            setRevokeErr(null);
          }}
          onConfirm={(reason) => revokeMut.mutate({ id: revokingDoc.id, reason })}
        />
      )}
    </div>
  );
}
