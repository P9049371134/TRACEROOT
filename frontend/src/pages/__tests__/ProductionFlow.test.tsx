import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { expect, it, vi } from 'vitest';
import { apiRequest } from '../../api/client';
import { ProductionFlowPage } from '../ProductionFlowPage';

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({ auth: {active_organization: {org_id: 'org-a'}}, hasPermission: () => true }),
}));
vi.mock('../../api/client', () => ({apiRequest: vi.fn()}));

it('connects batch, stock, operation, replacement and product without treating a held batch as passed', async () => {
  vi.mocked(apiRequest).mockResolvedValue({
    data: {has_more:false, items:[{
      batch_id:'a',batch:'BAT-4',batch_qc:'ON_HOLD',source_id:'b',source:'MAT-1',
      cut_id:'c',cut:'CUT-1',item_id:'d',item:'CMP-9',item_qc:'PASSED',
      instance_id:'e',serial:'PRD-I-1',assignment:'REMOVED',work_order:'AWO-1',
    }]},
  } as Awaited<ReturnType<typeof apiRequest>>);
  render(<QueryClientProvider client={new QueryClient()}>
    <MemoryRouter><ProductionFlowPage /></MemoryRouter>
  </QueryClientProvider>);
  expect(await screen.findByText('ON_HOLD')).toBeInTheDocument();
  expect(screen.getByText(/AWO-1 · REMOVED/)).toBeInTheDocument();
  for (const [name, href] of [
    ['BAT-4', '/inventory/batches/a'],['MAT-1','/inventory/items/b'],
    ['CUT-1','/manufacturing/cutting/c'],['CMP-9','/inventory/items/d'],
    ['PRD-I-1','/manufacturing/assembly/e'],
  ]) expect(screen.getByRole('link',{name})).toHaveAttribute('href',href);
  fireEvent.change(screen.getByLabelText('Find production records'),{target:{value:'BAT-4'}});
  fireEvent.click(screen.getByRole('button',{name:'Search'}));
  await waitFor(() => expect(apiRequest).toHaveBeenCalledWith('/cutting/production-flow?search=BAT-4&mode=all&page=1'));
});
