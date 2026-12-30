import { useQuery } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { apiRequest } from '../api/client';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';

type Row = {
  batch_id: string; batch: string; heat: string; source_id: string; source: string;
  source_qc: string; batch_qc: string; cut_id: string; cut: string; cut_status: string;
  is_demo: boolean; part: string | null; item_id: string | null; item: string | null;
  item_qc: string | null; stock: string | null; kind: string | null; assignment: string | null;
  instance_id: string | null; serial: string | null; work_order: string | null;
  recut: string | null; recut_id: string | null;
};
type Page = { items: Row[]; has_more: boolean };
const link = 'font-mono font-semibold text-accent hover:underline';
const control = 'rounded border border-steel-strong bg-white px-3 py-2 text-sm disabled:opacity-40';

export function ProductionFlowPage() {
  const { auth, hasPermission } = useAuth();
  const [params, setParams] = useSearchParams();
  const mode = ['sample', 'operational'].includes(params.get('mode') ?? '') ? String(params.get('mode')) : 'all';
  const search = params.get('search') ?? '';
  const page = Math.max(1, Number.parseInt(params.get('page') ?? '1', 10) || 1);
  const allowed =
    hasPermission('cutting.read') &&
    hasPermission('inventory.read') &&
    hasPermission('assemblies.read');
  const query = useQuery({
    queryKey: ['production-flow', auth?.active_organization?.org_id, search, mode, page],
    enabled: allowed,
    staleTime: 0,
    queryFn: async () => {
      const args = new URLSearchParams({ search, mode, page: String(page) });
      return (await apiRequest<Page>('/cutting/production-flow?' + args)).data;
    },
  });
  if (!allowed) return <p>Inventory and assembly access are required to view production history.</p>;
  return <div className="history-report space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h1 className="text-2xl font-bold text-navy">Production history</h1>
      <button className={control + ' print:hidden'} disabled={!query.data?.items.length} onClick={() => window.print()}>Print this page</button>
    </div>
    <div className="hidden print:block">TRACEROOT · {auth?.active_organization?.org_name} · {mode} · {search || 'All production records'} · Page {page}</div>
    <p className="text-sm text-ink-muted">Follow each sheet through cutting, inspection and assembly. A replaced part stays linked to its former product.</p>
    <form className="flex flex-wrap gap-2 print:hidden" onSubmit={e => {
      e.preventDefault();
      setParams({ mode, search: String(new FormData(e.currentTarget).get('search') ?? '').trim() });
    }}>
      <input key={search} className={control + ' min-w-52 flex-1'} aria-label="Find production records" name="search" maxLength={120} defaultValue={search} placeholder="Batch, heat, sheet, cut, part, work order or product serial" />
      <select aria-label="Record type" className={control} value={mode} onChange={e => setParams({ mode: e.target.value, search })}>
        <option value="all">All records</option><option value="sample">Sample only</option><option value="operational">Operational only</option>
      </select>
      <button className="rounded bg-navy px-4 text-sm font-semibold text-white">Search</button>
      <button className={control} type="reset" onClick={() => setParams({})}>Reset</button>
    </form>
    {query.isPending ? <p>Loading production history…</p> : query.isError ?
      <p role="alert">Could not load production history. <button className={control} onClick={() => void query.refetch()}>Retry</button></p> :
      <div className="overflow-x-auto rounded-lg border border-steel-line bg-white">
        <table className="w-full text-left text-xs">
          <thead className="bg-steel text-navy"><tr>{['Batch & heat','Input stock','Cutting operation','Output','Quality','Next operation or assembly'].map(s => <th key={s} className="p-3">{s}</th>)}</tr></thead>
          <tbody>{query.data.items.map((r,i) => {
            const qc = r.batch_qc !== 'PASSED' ? r.batch_qc : r.source_qc && r.source_qc !== 'PASSED' ? r.source_qc : r.item_qc ?? r.source_qc;
            return <tr key={i} className="border-t border-steel-line align-top leading-5 hover:bg-steel/20">
              <td className="p-3"><Link className={link} to={'/inventory/batches/' + r.batch_id}>{r.batch}</Link><div>{r.heat}</div></td>
              <td className="p-3"><Link className={link} to={'/inventory/items/' + r.source_id}>{r.source}</Link>
                {r.is_demo && <div className="text-amber-800">Sample</div>}</td>
              <td className="p-3"><Link className={link} to={'/manufacturing/cutting/' + r.cut_id}>{r.cut}</Link><div>{r.cut_status}</div></td>
              <td className="p-3">{r.item_id ? <><Link className={link} to={'/inventory/items/' + r.item_id}>{r.item}</Link><div>{r.part}</div></> : 'No recorded output'}</td>
              <td className="p-3"><StatusBadge tone={qc === 'PASSED' ? 'ok' : ['REJECTED', 'FAILED'].includes(qc ?? '') ? 'err' : 'warn'}>{qc}</StatusBadge>
                {r.batch_qc !== 'PASSED' && <div>Source batch</div>}
                {r.batch_qc === 'PASSED' && r.source_qc && r.source_qc !== 'PASSED' && <div>Input stock</div>}</td>
              <td className="p-3">{r.serial ? <><Link to={'/manufacturing/assembly/' + r.instance_id} className={link}>{r.serial}</Link>
                <div>{r.work_order} · {r.assignment}</div></> :
                r.recut ? <Link to={'/manufacturing/cutting/' + r.recut_id} className={link}>Reused in {r.recut}</Link> :
                qc === 'PENDING' ? 'Awaiting inspection' : qc !== 'PASSED' ? 'Quality review required' :
                !r.item_id ? 'See cutting plan' : r.kind === 'REUSABLE_REMNANT' ? 'Remnant · ' + r.stock : r.stock}</td>
            </tr>;
          })}</tbody>
        </table>
        {!query.data.items.length && <p className="p-5">No matching production records.</p>}
        <div className="flex items-center justify-end gap-3 print:hidden border-t border-steel-line p-3 text-xs">
          <button className={control} disabled={page === 1} onClick={() => setParams({mode,search,page:String(page-1)})}>Previous</button>
          Page {page}
          <button className={control} disabled={!query.data.has_more} onClick={() => setParams({mode,search,page:String(page+1)})}>Next</button>
        </div>
      </div>}
  </div>;
}
