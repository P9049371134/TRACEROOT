import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { expect, it } from 'vitest';
import DemoPage from '../DemoPage';
import { cuts } from '../demoCuts';
import { PlanExports } from '../../components/PlanExports';
import type { LayoutValidationDTO } from '../../types/cutting';
import { planDxf } from '../../utils/planDxf';

it('traces a recut across both operations and distinguishes replacement and batch holds', () => {
  render(<MemoryRouter><DemoPage /></MemoryRouter>);
  fireEvent.click(screen.getByRole('button',{name:/Support Bracket/}));
  for(const code of ['CUT-000005','REM-000004','CUT-000008','CMP-000016']) expect(screen.getByText(code)).toBeVisible();
  fireEvent.click(screen.getByRole('button',{name:/02.*Reuse/}));
  expect(screen.getByText('Reused')).toBeVisible();
  fireEvent.click(screen.getByRole('button',{name:/03.*Review/}));
  expect(screen.getByText(/Replacement CMP-000011/)).toBeVisible();
  fireEvent.click(screen.getByRole('button',{name:/04.*Check/}));
  expect(screen.getByText('Batch · ON HOLD')).toBeVisible();
  expect(screen.getByText('Item QC · PASSED')).toBeVisible();
  for(const c of cuts) expect(c.parts.reduce((sum,p)=>sum+p.area,c.loss+c.scrap)).toBeCloseTo(c.area,2);
});

const layout = {valid:true,placed_summary:[{geometry_json:{type:'Polygon',coordinates:[
  [[0,0],[10,0],[10,10],[0,10],[0,0]],[[1,1],[2,1],[2,2],[1,1]]
]}}]} as LayoutValidationDTO;

it('exports closed part and hole outlines only after validation',()=>{
  const result=planDxf(layout);
  expect(result).toContain('PART_1_INNER');
  expect(result).toContain('PART_1_OUTER');
  expect(result.match(/VERTEX/g)).toHaveLength(7);
  expect(()=>planDxf({...layout,valid:false})).toThrow();
});

it('limits draft estimates to financial access and applies markup to total cost',()=>{
  const ui=render(<PlanExports layout={layout} stock="TEST" financial={false}/>);
  expect(screen.queryByText('Estimate job price')).toBeNull();
  ui.rerender(<PlanExports layout={layout} stock="TEST" financial/>);
  fireEvent.click(screen.getByText('Estimate job price'));
  screen.getAllByRole('spinbutton').forEach((field,i)=>fireEvent.change(field,{target:{value:['100','200','30','50','10'][i]}}));
  expect(screen.getByText(/Before tax/)).toHaveTextContent('275.00');
});
