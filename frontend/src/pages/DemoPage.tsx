import { Link, useSearchParams } from 'react-router-dom';
import { ArrowRight, Printer, ScanLine } from 'lucide-react';
import { cuts } from './demoCuts';

const stories = [
  { title: 'Trace a finished product', key: 'PRD-I-000001', note: 'Three installed parts came from two sheets. Select the support bracket to see how the factory used the leftover steel.' },
  { title: 'Reuse a remnant', key: 'REM-000004', note: 'The first cut left a reusable sheet with three circular openings. The second cut produced a support bracket for PRD-I-000001.' },
  { title: 'Review a replacement', key: 'PRD-I-000002', note: 'The operator removed flange B and installed flange C. The product history keeps both serial numbers.' },
  { title: 'Check a batch hold', key: 'BAT-000036', note: 'Two products contain rings from this batch. Both rings passed inspection, but the batch hold blocks dispatch. The remaining sheet is also on hold.' },
] as const;
const rows = cuts.flatMap(cut => cut.parts.map(part => ({cut, part})));
const area = (value: number) => (value / 1e6).toFixed(4) + ' m²';

export default function DemoPage() {
  const [params, setParams] = useSearchParams();
  const story = stories.find(s => s.key === params.get('case')) ?? stories[0];
  const matches = rows.filter(({cut,part}) => [part.serial, part.item, cut.src, cut.batch].includes(story.key));
  const selected = matches.find(r => r.part.item === params.get('item')) ?? matches[0];
  if (!selected) return <Link to="/demo">Return to the sample factory</Link>;
  const {cut,part} = selected;
  const held = cut.qc === 'ON_HOLD';
  const parent = rows.find(r => r.part.item === cut.src);
  const next = stories[(stories.indexOf(story) + 1) % stories.length] ?? stories[0];
  const remaining = cut.parts.filter(p => p.item.startsWith('REM')).reduce((a,p) => a + p.area,0);
  const component = cut.parts.reduce((a,p) => a + p.area,0) - remaining;
  return <div className="min-h-screen bg-[#eff3f6] text-navy print:bg-white">
    <header className="bg-[#102638] text-white">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-4 px-5 py-4">
        <ScanLine className="text-teal-300"/><strong className="tracking-[.16em]">TRACEROOT</strong>
        <span className="rounded bg-teal-900 px-3 py-1 text-xs text-teal-100">Sample factory · Fictional data · Read only</span>
        <Link className="ml-auto text-sm hover:underline print:hidden" to="/">Factory sign-in →</Link>
      </div>
    </header>
    <main className="mx-auto max-w-7xl space-y-5 p-5 md:px-8 print:p-1">
      <nav aria-label="Sample cases" className="grid grid-cols-2 gap-2 md:grid-cols-4 print:hidden">
        {stories.map((s,i) => <button key={s.key} aria-pressed={story===s} onClick={() => setParams({case:s.key})}
          className={'rounded-lg border px-3 py-3 text-left text-sm font-semibold '+(story===s?'border-teal-800 bg-teal-800 text-white':'border-steel-line bg-white hover:border-teal-600')}>
          <span className="mr-2 font-mono opacity-70">0{i+1}</span>{s.title}</button>)}
      </nav>
      <div className="flex items-start justify-between gap-3">
        <div><h1 className="text-2xl font-bold tracking-tight md:text-3xl">{story.title}</h1>
        <p className="mt-2 max-w-3xl text-slate-600">{story.note}</p></div>
        <button className="flex items-center gap-2 rounded-lg border bg-white px-3 py-2 print:hidden" onClick={()=>window.print()}><Printer size={16}/>Print</button>
      </div>
      <div className="grid gap-4 lg:grid-cols-[2fr_3fr] print:block">
        <section className="rounded-xl border border-steel-line bg-white p-4 print:p-1">
          <h2 className="mb-3 font-mono text-lg font-bold">{story.key}</h2>
          {matches.map(({cut:c,part:p}) => <button key={p.item} aria-pressed={p===part}
            onClick={()=>setParams({case:story.key,item:p.item})}
            className={'mb-2 block w-full rounded-lg border p-3 text-left print:p-1 '+(p===part?'border-teal-700 bg-teal-50':'border-steel-line hover:bg-slate-50')}>
            <span className="flex flex-wrap justify-between gap-1 font-semibold">{p.name}
              <span className={'text-xs '+(held || p.assignment==='REMOVED'?'text-amber-800':'text-teal-800')}>{held?'Batch hold':p.assignment ?? (p.item===story.key?'Reused':'Remnant')}</span>
            </span>
            <span className="mt-1 block font-mono text-xs text-slate-600">{p.item} · {p.serial ?? c.cut}</span>
          </button>)}
          <p className="pt-1 text-xs text-slate-600 print:hidden">Select a row to inspect its origin and cutting layout.</p>
        </section>
        <section className="min-w-0 rounded-xl bg-[#102638] p-5 text-white print:mt-2 print:break-inside-avoid">
          <div className="flex flex-wrap justify-between gap-2">
            <h2 className="font-semibold">{cut.cut} · {part.name}</h2>
            <span className="font-mono text-xs text-teal-200">{cut.view[2]} × {cut.view[3]} mm</span>
          </div>
          <svg role="img" aria-label={'Cutting layout highlighting '+part.item} viewBox={cut.view.join(' ')} className="my-4 h-56 w-full print:h-40">
            <path d={cut.outline} fill="#647b91" fillRule="evenodd"/>
            {cut.parts.map(p=><path key={p.item} d={p.path} fillRule="evenodd" stroke="#102638" strokeWidth="3"
              fill={p===part?'#ffb951':p.item.startsWith('REM')?'#36546c':'#56d9bf'}/>)}
          </svg>
          <div className="flex flex-wrap justify-between gap-2 text-xs"><strong className="text-amber-300">■ {part.item} · {area(part.area)}</strong>
            <span>Item QC · {part.qc.replace('_',' ')}</span><span>Batch · {cut.qc.replace('_',' ')}</span></div>
          <div className="mt-4 grid grid-cols-2 gap-3 border-t border-slate-600 pt-3 sm:grid-cols-4">
            {Object.entries({'Input':cut.area,'Parts':component,'Remnant':remaining,'Scrap + loss':cut.scrap+cut.loss}).map(([label,n])=>
              <div key={label}><div className="text-xs text-slate-300">{label}</div><div className="font-mono">{area(n)}</div></div>)}
          </div>
        </section>
      </div>
      <section className="rounded-xl border border-steel-line bg-white p-4 print:break-inside-avoid">
        <h2 className="mb-3 text-xs font-semibold uppercase tracking-widest text-slate-500">Material history · {cut.heat}</h2>
        <div className="flex flex-wrap items-center gap-3 font-mono text-sm font-semibold">
          {[cut.batch,parent?.cut.src,parent?.cut.cut,cut.src,cut.cut,part.item,part.serial].filter(Boolean).map((code,i)=>
            <span className="flex items-center gap-3" key={`${i}-${code}`}>{i>0 && <ArrowRight size={15} className="text-slate-400"/>}{code}</span>)}
        </div>
        {part.assignment==='REMOVED' && <p className="mt-2 text-amber-800">Removed from this product · Replacement CMP-000011</p>}
      </section>
      <footer className="flex flex-wrap justify-between gap-3 print:hidden">
        <Link to={'/manufacturing/history-flow?mode=sample&search='+story.key} className="py-2 text-accent hover:underline">Open sample history in your factory ↗</Link>
        <button className="rounded-lg bg-navy px-4 py-2 font-semibold text-white" onClick={()=>setParams({case:next.key})}>{next.title} →</button>
      </footer>
    </main>
  </div>;
}
