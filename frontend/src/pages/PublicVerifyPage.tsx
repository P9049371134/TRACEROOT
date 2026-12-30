import { useQuery } from '@tanstack/react-query';
import { ShieldAlert, ShieldCheck, ShieldOff } from 'lucide-react';
import { useParams } from 'react-router-dom';
import { fetchPublicVerification } from '../api/identifiers';

export function PublicVerifyPage() {
  const { token = '' } = useParams();
  const q = useQuery({
    queryKey: ['public-verify', token],
    queryFn: () => fetchPublicVerification(token),
    enabled: Boolean(token),
    retry: false,
  });

  const data = q.data;
  const status = data?.status ?? (q.isError ? 'UNAVAILABLE' : null);

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-[#f1f5f9] p-6">
      <div className="w-full max-w-md rounded-lg border border-steel-line bg-white p-6 shadow-sm">
        <div className="mb-4 flex items-center gap-2 border-b border-steel-line pb-3">
          <div className="flex h-8 w-8 items-center justify-center rounded bg-navy text-xs font-black text-white">
            TR
          </div>
          <div>
            <div className="text-sm font-bold text-navy">TRACEROOT 2.0</div>
            <div className="text-[11px] text-ink-muted">Material Identifier Verification</div>
          </div>
        </div>

        {q.isLoading && (
          <p className="py-6 text-center text-xs text-ink-muted" role="status">
            Checking registered identifier…
          </p>
        )}

        {!q.isLoading && status === 'VERIFIED' && data && (
          <div className="space-y-3">
            <div className="flex items-center gap-2 rounded border border-emerald-300 bg-emerald-50 p-3 text-emerald-900">
              <ShieldCheck className="h-5 w-5 shrink-0" />
              <div className="text-xs font-semibold">{data.verification_notice}</div>
            </div>
            <dl className="divide-y divide-steel-line text-xs">
              {data.manufacturer_display_name && (
                <div className="flex justify-between py-2">
                  <dt className="text-ink-muted">Manufacturer</dt>
                  <dd className="font-semibold text-navy">{data.manufacturer_display_name}</dd>
                </div>
              )}
              {data.component_code && (
                <div className="flex justify-between py-2">
                  <dt className="text-ink-muted">Component Code</dt>
                  <dd className="font-mono font-semibold text-navy">{data.component_code}</dd>
                </div>
              )}
              {data.material_grade && (
                <div className="flex justify-between py-2">
                  <dt className="text-ink-muted">Material Grade</dt>
                  <dd className="font-semibold text-navy">{data.material_grade}</dd>
                </div>
              )}
              {data.quality_status && (
                <div className="flex justify-between py-2">
                  <dt className="text-ink-muted">Quality Status</dt>
                  <dd className="font-semibold text-navy">{data.quality_status}</dd>
                </div>
              )}
              {data.manufacturing_date && (
                <div className="flex justify-between py-2">
                  <dt className="text-ink-muted">Date</dt>
                  <dd className="font-mono text-navy">{data.manufacturing_date}</dd>
                </div>
              )}
              {data.certificate_summary && (
                <div className="flex justify-between py-2">
                  <dt className="text-ink-muted">Certificate</dt>
                  <dd className="text-right text-navy">{data.certificate_summary}</dd>
                </div>
              )}
              {data.public_notes && (
                <div className="py-2">
                  <dt className="text-ink-muted">Public Notes</dt>
                  <dd className="mt-1 text-navy">{data.public_notes}</dd>
                </div>
              )}
            </dl>
          </div>
        )}

        {!q.isLoading && status === 'REVOKED' && (
          <div className="flex items-start gap-2 rounded border border-red-300 bg-red-50 p-3 text-xs text-red-900">
            <ShieldOff className="h-5 w-5 shrink-0" />
            <div>{data?.verification_notice ?? 'This identifier has been revoked.'}</div>
          </div>
        )}

        {!q.isLoading && status === 'REPLACED' && (
          <div className="flex items-start gap-2 rounded border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
            <ShieldAlert className="h-5 w-5 shrink-0" />
            <div>{data?.verification_notice ?? 'This identifier has been replaced.'}</div>
          </div>
        )}

        {!q.isLoading && status === 'UNAVAILABLE' && (
          <div className="rounded border border-steel-line bg-steel/40 p-4 text-center text-xs text-ink-muted">
            Identifier not available for public verification.
          </div>
        )}

        <p className="mt-5 border-t border-steel-line pt-3 text-[10px] leading-relaxed text-ink-muted">
          {data?.authenticity_disclaimer ??
            'This verification confirms the registered digital identifier only. Physical marking integrity and product authenticity require additional verification where applicable.'}
        </p>
      </div>
    </div>
  );
}
