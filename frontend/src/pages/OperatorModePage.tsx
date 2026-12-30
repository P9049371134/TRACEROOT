import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, Pause, Play, QrCode } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { fetchJobCards, transitionJobCard } from '../api/commercial';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';

type Lang = 'en' | 'hi' | 'mr';

const I18N: Record<Lang, Record<string, string>> = {
  en: {
    title: 'Shop-Floor Operator Mode',
    subtitle: 'Touch-friendly controls for assigned jobs and QR material verification. Actions record status only — never control physical machines.',
    scanBtn: 'Scan QR / Data Matrix',
    empty: 'No manufacturing jobs assigned yet.',
    start: 'Start',
    pause: 'Pause',
    complete: 'Complete',
    qty: 'Qty',
  },
  hi: {
    title: 'शॉप-फ्लोर ऑपरेटर मोड',
    subtitle: 'सौंपे गए कार्यों और QR सामग्री सत्यापन के लिए सरल नियंत्रण। ये बटन केवल रिकॉर्ड अपडेट करते हैं।',
    scanBtn: 'QR / डेटा मैट्रिक्स स्कैन करें',
    empty: 'अभी कोई कार्य आवंटित नहीं है।',
    start: 'शुरू करें',
    pause: 'रोकें',
    complete: 'पूर्ण करें',
    qty: 'मात्रा',
  },
  mr: {
    title: 'शॉप-फ्लोअर ऑपरेटर मोड',
    subtitle: 'नेमलेल्या कामांसाठी आणि QR साहित्य पडताळणीसाठी सोपी नियंत्रणे. ही बटणे फक्त नोंद अद्ययावत करतात.',
    scanBtn: 'QR / डेटा मॅट्रिक्स स्कॅन करा',
    empty: 'सध्या कोणतेही काम नेमलेले नाही.',
    start: 'सुरू करा',
    pause: 'थांबवा',
    complete: 'पूर्ण करा',
    qty: 'प्रमाण',
  },
};

export function OperatorModePage() {
  const { auth } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();
  const [lang, setLang] = useState<Lang>('en');
  const t = I18N[lang];

  const jobsQ = useQuery({ queryKey: ['job-cards', orgId], queryFn: fetchJobCards });
  const moveMut = useMutation({
    mutationFn: ({ id, target }: { id: string; target: string }) => transitionJobCard(id, target),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['job-cards'] }),
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy dark:text-white">{t.title}</h1>
          <p className="mt-0.5 text-sm text-ink-muted">{t.subtitle}</p>
        </div>
        <div className="flex items-center gap-2">
          <div className="inline-flex overflow-hidden rounded border border-steel-strong text-xs font-semibold">
            {(['en', 'hi', 'mr'] as Lang[]).map((code) => (
              <button
                key={code}
                type="button"
                onClick={() => setLang(code)}
                className={`px-3 py-1.5 ${lang === code ? 'bg-navy text-white' : 'bg-white text-navy'}`}
              >
                {code === 'en' ? 'English' : code === 'hi' ? 'हिन्दी' : 'मराठी'}
              </button>
            ))}
          </div>
          <Link to="/identify/scan" className="inline-flex items-center gap-1.5 rounded bg-[#10b981] px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-600">
            <QrCode className="h-4 w-4" /> {t.scanBtn}
          </Link>
        </div>
      </div>

      {(jobsQ.data ?? []).length === 0 ? (
        <div className="rounded-md border border-steel-line bg-white p-10 text-center text-sm text-ink-muted dark:border-slate-700 dark:bg-slate-900">
          {t.empty}
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {(jobsQ.data ?? []).map((jc) => (
            <div key={jc.id} className="space-y-3 rounded-lg border border-steel-line bg-white p-5 shadow-sm dark:border-slate-700 dark:bg-slate-900">
              <div className="flex items-center justify-between">
                <span className="font-mono text-base font-bold text-navy dark:text-white">{jc.code}</span>
                <StatusBadge tone={jc.status === 'COMPLETED' || jc.status === 'ACCEPTED' ? 'ok' : jc.status === 'STARTED' ? 'warn' : 'neutral'}>
                  {jc.status}
                </StatusBadge>
              </div>
              <div className="text-base font-semibold">{jc.operation_name}</div>
              <div className="font-mono text-xs text-ink-muted">
                {t.qty}: {jc.completed_qty} / {jc.required_qty} · Est: {jc.estimated_minutes} min
              </div>
              <div className="flex flex-wrap gap-2 pt-1">
                {['ASSIGNED', 'MATERIAL_VERIFIED', 'READY', 'PAUSED', 'REWORK'].includes(jc.status) && (
                  <button type="button" onClick={() => moveMut.mutate({ id: jc.id, target: 'STARTED' })} className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-2 rounded-md bg-navy px-4 text-sm font-semibold text-white">
                    <Play className="h-4 w-4" /> {t.start}
                  </button>
                )}
                {jc.status === 'STARTED' && (
                  <>
                    <button type="button" onClick={() => moveMut.mutate({ id: jc.id, target: 'PAUSED' })} className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-2 rounded-md border border-amber-500 bg-amber-50 px-4 text-sm font-semibold text-amber-900">
                      <Pause className="h-4 w-4" /> {t.pause}
                    </button>
                    <button type="button" onClick={() => moveMut.mutate({ id: jc.id, target: 'COMPLETED' })} className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-2 rounded-md bg-[#10b981] px-4 text-sm font-semibold text-white">
                      <CheckCircle2 className="h-4 w-4" /> {t.complete}
                    </button>
                  </>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default OperatorModePage;
