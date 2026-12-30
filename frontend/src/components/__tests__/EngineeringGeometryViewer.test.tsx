import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { NewCuttingPlannerPage } from '../../pages/NewCuttingPlannerPage';
import { EngineeringGeometryViewer } from '../EngineeringGeometryViewer';

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({
    auth: {
      user: { id: 'u1', full_name: 'Admin', email: 'a@example.invalid' },
      active_organization: { org_id: 'o1', org_code: 'TR-001', org_name: 'TRACEROOT Industries', timezone: 'Asia/Kolkata' },
      permissions: ['cutting.read', 'cutting.create', 'inventory.read'],
    },
    hasPermission: () => true,
  }),
}));

vi.mock('../../api/inventory', () => ({
  fetchInventoryItems: vi.fn().mockResolvedValue({ items: [] }),
}));

function circleHole(cx: number, cy: number, r: number): number[][] {
  const pts: number[][] = [];
  for (let i = 0; i <= 16; i++) {
    const a = (-2 * Math.PI * i) / 16;
    pts.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]);
  }
  return pts;
}

describe('EngineeringGeometryViewer & Cutting Planner', () => {
  it('renders REM-000001-style polygon with 3 circular cutout holes and actual geometry badge', () => {
    render(
      <EngineeringGeometryViewer
        title="REM-000001"
        shapeType="REUSABLE_REMNANT"
        geometryJson={{
          type: 'Polygon',
          coordinates: [
            [[0, 0], [2500, 0], [2500, 1250], [0, 1250], [0, 0]],
            circleHole(230, 230, 210),
            circleHole(670, 230, 210),
            circleHole(1110, 230, 210),
          ],
        }}
        thicknessMm="3"
        areaMm2="2707061.7288"
        weightKg="64.401"
      />,
    );
    expect(screen.getByText('REM-000001')).toBeInTheDocument();
    expect(screen.getByText('3 holes/cutouts')).toBeInTheDocument();
    expect(screen.getByText('ACTUAL GEOMETRY')).toBeInTheDocument();
    expect(screen.queryByText(/Engineering drawing required/i)).not.toBeInTheDocument();
  });

  it('renders MultiPolygon geometry without placeholder error', () => {
    render(
      <EngineeringGeometryViewer
        title="MULTI-REM"
        shapeType="REUSABLE_REMNANT"
        geometryJson={{
          type: 'MultiPolygon',
          coordinates: [
            [[[0, 0], [400, 0], [400, 300], [0, 300], [0, 0]]],
            [[[600, 0], [900, 0], [900, 300], [600, 300], [600, 0]]],
          ],
        }}
      />,
    );
    expect(screen.getByText('ACTUAL GEOMETRY')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /MULTI-REM/i })).toBeInTheDocument();
  });

  it('shows unavailable notice (never fictional geometry) when no geometry or dims exist', () => {
    render(<EngineeringGeometryViewer title="UNKNOWN" shapeType="IRREGULAR_SHEET" />);
    expect(screen.getByText(/Engineering drawing unavailable/i)).toBeInTheDocument();
  });

  it('shows NO default sheet in NewCuttingPlannerPage before selecting eligible material', () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <NewCuttingPlannerPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.getByText(/Select an eligible sheet or remnant to begin/i)).toBeInTheDocument();
    expect(screen.getByText(/No default sheet dimensions are shown/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Add to Sheet/i })).toBeDisabled();
  });
});
