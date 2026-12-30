import { lazy, Suspense } from 'react';
import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { ProtectedRoute } from '../components/ProtectedRoute';
import { AppLayout } from '../layouts/AppLayout';
import { AcceptInvitationPage } from '../pages/AcceptInvitationPage';
import { AccessDeniedPage } from '../pages/AccessDeniedPage';
import { ChangePasswordPage } from '../pages/ChangePasswordPage';
import { LoginPage } from '../pages/LoginPage';
import { NotFoundPage } from '../pages/NotFoundPage';
import { SelectOrganizationPage } from '../pages/SelectOrganizationPage';
import { SessionsPage } from '../pages/SessionsPage';
import { SystemStatusPage } from '../pages/SystemStatusPage';

// Route-level lazy loading keeps auth/login bundles lightweight (no recharts or heavy modules)
const WorkspacePage = lazy(() =>
  import('../pages/WorkspacePage').then((m) => ({ default: m.WorkspacePage })),
);
const ReportsPage = lazy(() =>
  import('../pages/ReportsPage').then((m) => ({ default: m.ReportsPage })),
);
const InventoryPage = lazy(() =>
  import('../pages/InventoryPage').then((m) => ({ default: m.InventoryPage })),
);
const MaterialDetailPage = lazy(() =>
  import('../pages/MaterialDetailPage').then((m) => ({ default: m.MaterialDetailPage })),
);
const BatchDetailPage = lazy(() =>
  import('../pages/BatchDetailPage').then((m) => ({ default: m.BatchDetailPage })),
);
const ReceiveMaterialPage = lazy(() =>
  import('../pages/ReceiveMaterialPage').then((m) => ({ default: m.ReceiveMaterialPage })),
);
const ReservationsPage = lazy(() =>
  import('../pages/ReservationsPage').then((m) => ({ default: m.ReservationsPage })),
);
const TransactionsPage = lazy(() =>
  import('../pages/TransactionsPage').then((m) => ({ default: m.TransactionsPage })),
);
const ReconciliationPage = lazy(() =>
  import('../pages/ReconciliationPage').then((m) => ({ default: m.ReconciliationPage })),
);
const MaterialGradesPage = lazy(() =>
  import('../pages/MaterialGradesPage').then((m) => ({ default: m.MaterialGradesPage })),
);
const PartiesPage = lazy(() =>
  import('../pages/PartiesPage').then((m) => ({ default: m.PartiesPage })),
);
const WarehousesPage = lazy(() =>
  import('../pages/WarehousesPage').then((m) => ({ default: m.WarehousesPage })),
);
const EmployeesPage = lazy(() =>
  import('../pages/EmployeesPage').then((m) => ({ default: m.EmployeesPage })),
);
const InspectionsPage = lazy(() =>
  import('../pages/QualityPages').then((m) => ({ default: m.InspectionsPage })),
);
const QualityHoldsPage = lazy(() =>
  import('../pages/QualityPages').then((m) => ({ default: m.QualityHoldsPage })),
);
const QualityDashboardPage = lazy(() =>
  import('../pages/QualityDashboardPage').then((m) => ({ default: m.QualityDashboardPage })),
);
const PendingInspectionsPage = lazy(() =>
  import('../pages/PendingInspectionsPage').then((m) => ({ default: m.PendingInspectionsPage })),
);
const NewInspectionPage = lazy(() =>
  import('../pages/NewInspectionPage').then((m) => ({ default: m.NewInspectionPage })),
);
const RejectedMaterialPage = lazy(() =>
  import('../pages/RejectedMaterialPage').then((m) => ({ default: m.RejectedMaterialPage })),
);
const CertificatesPage = lazy(() =>
  import('../pages/CertificatesPage').then((m) => ({ default: m.CertificatesPage })),
);
const NcrPage = lazy(() =>
  import('../pages/NcrPage').then((m) => ({ default: m.NcrPage })),
);
const InspectionTemplatesPage = lazy(() =>
  import('../pages/InspectionTemplatesPage').then((m) => ({ default: m.InspectionTemplatesPage })),
);
const TraceabilityExplorerPage = lazy(() =>
  import('../pages/TraceabilityExplorerPage').then((m) => ({ default: m.TraceabilityExplorerPage })),
);
const RecallImpactPage = lazy(() =>
  import('../pages/RecallImpactPage').then((m) => ({ default: m.RecallImpactPage })),
);
const ScanMaterialPage = lazy(() =>
  import('../pages/ScanMaterialPage').then((m) => ({ default: m.ScanMaterialPage })),
);
const IdentifiersPage = lazy(() =>
  import('../pages/IdentifiersPage').then((m) => ({ default: m.IdentifiersPage })),
);
const LabelDesignerPage = lazy(() =>
  import('../pages/LabelDesignerPage').then((m) => ({ default: m.LabelDesignerPage })),
);
const BulkPrintPage = lazy(() =>
  import('../pages/BulkPrintPage').then((m) => ({ default: m.BulkPrintPage })),
);
const ScanHistoryPage = lazy(() =>
  import('../pages/ScanHistoryPage').then((m) => ({ default: m.ScanHistoryPage })),
);
const PublicVerifyPage = lazy(() =>
  import('../pages/PublicVerifyPage').then((m) => ({ default: m.PublicVerifyPage })),
);
const ProductionFlowPage = lazy(() =>
  import('../pages/ProductionFlowPage').then(m => ({ default: m.ProductionFlowPage })),
);
const CuttingOperationsPage = lazy(() =>
  import('../pages/CuttingOperationsPage').then((m) => ({ default: m.CuttingOperationsPage })),
);
const NewCuttingPlannerPage = lazy(() =>
  import('../pages/NewCuttingPlannerPage').then((m) => ({ default: m.NewCuttingPlannerPage })),
);
const CuttingDetailPage = lazy(() =>
  import('../pages/CuttingDetailPage').then((m) => ({ default: m.CuttingDetailPage })),
);
const RemnantsPage = lazy(() =>
  import('../pages/RemnantsPage').then((m) => ({ default: m.RemnantsPage })),
);
const CuttingScrapPage = lazy(() =>
  import('../pages/CuttingScrapPage').then((m) => ({ default: m.CuttingScrapPage })),
);
const ProductsPage = lazy(() =>
  import('../pages/ProductsPage').then((m) => ({ default: m.ProductsPage })),
);
const BomPage = lazy(() =>
  import('../pages/BomPage').then((m) => ({ default: m.BomPage })),
);
const AssemblyWorkOrdersPage = lazy(() =>
  import('../pages/AssemblyWorkOrdersPage').then((m) => ({ default: m.AssemblyWorkOrdersPage })),
);
const AssemblyWorkspacePage = lazy(() =>
  import('../pages/AssemblyWorkspacePage').then((m) => ({ default: m.AssemblyWorkspacePage })),
);
const FinishedProductsPage = lazy(() =>
  import('../pages/FinishedProductsPage').then((m) => ({ default: m.FinishedProductsPage })),
);
const ComponentHistoryPage = lazy(() =>
  import('../pages/ComponentHistoryPage').then((m) => ({ default: m.ComponentHistoryPage })),
);

const DemoPage = lazy(() => import('../pages/DemoPage'));
const DrawingsPage = lazy(() => import('../pages/DrawingsPage'));
const ComponentLibraryPage = lazy(() => import('../pages/ComponentLibraryPage'));
const NestingStudioPage = lazy(() => import('../pages/NestingStudioPage'));
const CostCalculatorPage = lazy(() => import('../pages/CostCalculatorPage'));
const QuotationsPage = lazy(() => import('../pages/QuotationsPage'));
const MachinesPage = lazy(() => import('../pages/MachinesPage'));
const OperatorModePage = lazy(() => import('../pages/OperatorModePage'));
const FeedbackPage = lazy(() => import('../pages/FeedbackPage'));
const OrdersDispatchPage = lazy(() => import('../pages/OrdersDispatchPage'));
const OnboardingWizardPage = lazy(() => import('../pages/OnboardingWizardPage'));

function RouteFallback() {
  return (
    <div className="p-6 text-sm text-ink-muted" role="status">
      Loading module…
    </div>
  );
}

export function AppRoutes() {
  return (
    <BrowserRouter>
      <Suspense fallback={<RouteFallback />}>
        <Routes>
          <Route path="/demo" element={<DemoPage />} />
          <Route path="/login" element={<LoginPage />} />
          <Route path="/accept-invitation" element={<AcceptInvitationPage />} />
          <Route path="/verify/:token" element={<PublicVerifyPage />} />
          <Route
            path="/select-organization"
            element={
              <ProtectedRoute requireOrganization={false}>
                <SelectOrganizationPage />
              </ProtectedRoute>
            }
          />

          <Route element={<AppLayout />}>
            <Route path="/system-status" element={<SystemStatusPage />} />
            <Route path="/access-denied" element={<AccessDeniedPage />} />
            <Route index element={<ProtectedRoute><WorkspacePage /></ProtectedRoute>} />
            <Route path="/inventory" element={<ProtectedRoute requiredPermission="inventory.read"><InventoryPage /></ProtectedRoute>} />
            <Route path="/inventory/items/:itemId" element={<ProtectedRoute requiredPermission="inventory.read"><MaterialDetailPage /></ProtectedRoute>} />
            <Route path="/inventory/batches/:batchId" element={<ProtectedRoute requiredPermission="inventory.read"><BatchDetailPage /></ProtectedRoute>} />
            <Route path="/receive" element={<ProtectedRoute requiredPermission="inventory.receive"><ReceiveMaterialPage /></ProtectedRoute>} />
            <Route path="/reservations" element={<ProtectedRoute requiredPermission="inventory.read"><ReservationsPage /></ProtectedRoute>} />
            <Route path="/transactions" element={<ProtectedRoute requiredPermission="inventory.history"><TransactionsPage /></ProtectedRoute>} />
            <Route path="/reconciliation" element={<ProtectedRoute requiredPermission="inventory.reconcile"><ReconciliationPage /></ProtectedRoute>} />

            {/* Phase 1E.1 Quality, Certificates, Documents & NCR */}
            <Route path="/quality" element={<ProtectedRoute requiredPermission="quality.read"><QualityDashboardPage /></ProtectedRoute>} />
            <Route path="/quality/pending" element={<ProtectedRoute requiredPermission="quality.read"><PendingInspectionsPage /></ProtectedRoute>} />
            <Route path="/quality/inspect" element={<ProtectedRoute requiredPermission="quality.inspect"><NewInspectionPage /></ProtectedRoute>} />
            <Route path="/inspections" element={<ProtectedRoute requiredPermission="quality.read"><InspectionsPage /></ProtectedRoute>} />
            <Route path="/quality-holds" element={<ProtectedRoute requiredPermission="quality.read"><QualityHoldsPage /></ProtectedRoute>} />
            <Route path="/quality/rejected" element={<ProtectedRoute requiredPermission="quality.read"><RejectedMaterialPage /></ProtectedRoute>} />
            <Route path="/quality/certificates" element={<ProtectedRoute requiredPermission="certificates.read"><CertificatesPage key="certificates" mode="certificates" /></ProtectedRoute>} />
            <Route path="/quality/documents" element={<ProtectedRoute requiredPermission="certificates.read"><CertificatesPage key="documents" mode="documents" /></ProtectedRoute>} />
            <Route path="/quality/ncrs" element={<ProtectedRoute requiredPermission="ncr.read"><NcrPage /></ProtectedRoute>} />
            <Route path="/quality/templates" element={<ProtectedRoute requiredPermission="quality.read"><InspectionTemplatesPage /></ProtectedRoute>} />

            {/* Phase 1E.2 Traceability, Material Genealogy & Recall Impact Analysis */}
            <Route path="/traceability" element={<ProtectedRoute requiredPermission="traceability.read"><TraceabilityExplorerPage /></ProtectedRoute>} />
            <Route path="/traceability/recall" element={<ProtectedRoute requiredPermission="recall.analyse"><RecallImpactPage /></ProtectedRoute>} />

            {/* Phase 1E.3 Identification, QR/Data Matrix, Labels & Scanning */}
            <Route path="/identify/scan" element={<ProtectedRoute requiredPermission="scans.perform"><ScanMaterialPage /></ProtectedRoute>} />
            <Route path="/identify/codes" element={<ProtectedRoute requiredPermission="identifiers.read"><IdentifiersPage /></ProtectedRoute>} />
            <Route path="/identify/labels" element={<ProtectedRoute requiredPermission="labels.design"><LabelDesignerPage /></ProtectedRoute>} />
            <Route path="/identify/bulk" element={<ProtectedRoute requiredPermission="labels.print"><BulkPrintPage /></ProtectedRoute>} />
            <Route path="/identify/scans" element={<ProtectedRoute requiredPermission="scans.history"><ScanHistoryPage /></ProtectedRoute>} />

            {/* Phase 2 Engineering & CAD/DXF */}
            <Route path="/engineering/drawings" element={<ProtectedRoute requiredPermission="drawings.read"><DrawingsPage /></ProtectedRoute>} />
            <Route path="/engineering/components" element={<ProtectedRoute requiredPermission="drawings.read"><ComponentLibraryPage /></ProtectedRoute>} />
            <Route path="/engineering/nesting" element={<ProtectedRoute requiredPermission="nesting.read"><NestingStudioPage /></ProtectedRoute>} />

            {/* Phases 5, 6 & 8 Commercial, Machines, Operator Mode & Feedback */}
            <Route path="/commercial/costing" element={<ProtectedRoute requiredPermission="financial.read"><CostCalculatorPage /></ProtectedRoute>} />
            <Route path="/commercial/quotations" element={<ProtectedRoute requiredPermission="customers.read"><QuotationsPage /></ProtectedRoute>} />
            <Route path="/ops/machines" element={<ProtectedRoute requiredPermission="cutting.read"><MachinesPage /></ProtectedRoute>} />
            <Route path="/ops/orders" element={<ProtectedRoute requiredPermission="customers.read"><OrdersDispatchPage /></ProtectedRoute>} />
            <Route path="/ops/operator" element={<ProtectedRoute requiredPermission="cutting.read"><OperatorModePage /></ProtectedRoute>} />
            <Route path="/pilot/feedback" element={<ProtectedRoute requiredPermission="organization.read"><FeedbackPage /></ProtectedRoute>} />
            <Route path="/settings/onboarding" element={<ProtectedRoute requiredPermission="organization.read"><OnboardingWizardPage /></ProtectedRoute>} />

            {/* Phase 1E.4A Manufacturing & Manual Cutting Operations */}
            <Route path="/manufacturing/history-flow" element={<ProtectedRoute requiredAllPermissions={['cutting.read', 'inventory.read', 'assemblies.read']}><ProductionFlowPage /></ProtectedRoute>} />
            <Route path="/manufacturing/cutting" element={<ProtectedRoute requiredPermission="cutting.read"><CuttingOperationsPage /></ProtectedRoute>} />
            <Route path="/manufacturing/cutting/new" element={<ProtectedRoute requiredAnyPermission={['cutting.create', 'cutting.plan']}><NewCuttingPlannerPage /></ProtectedRoute>} />
            <Route path="/manufacturing/cutting/:opId" element={<ProtectedRoute requiredPermission="cutting.read"><CuttingDetailPage /></ProtectedRoute>} />
            <Route path="/manufacturing/remnants" element={<ProtectedRoute requiredPermission="remnants.read"><RemnantsPage /></ProtectedRoute>} />
            <Route path="/manufacturing/scrap" element={<ProtectedRoute requiredPermission="cutting_scrap.read"><CuttingScrapPage /></ProtectedRoute>} />

            {/* Phase 1E.4B Products, Versioned BOM, Assembly & Component History */}
            <Route path="/manufacturing/products" element={<ProtectedRoute requiredPermission="products.read"><ProductsPage /></ProtectedRoute>} />
            <Route path="/manufacturing/bom" element={<ProtectedRoute requiredPermission="bom.read"><BomPage /></ProtectedRoute>} />
            <Route path="/manufacturing/work-orders" element={<ProtectedRoute requiredPermission="assemblies.read"><AssemblyWorkOrdersPage /></ProtectedRoute>} />
            <Route path="/manufacturing/assembly/:instanceId" element={<ProtectedRoute requiredPermission="assemblies.read"><AssemblyWorkspacePage /></ProtectedRoute>} />
            <Route path="/manufacturing/finished-products" element={<ProtectedRoute requiredPermission="assemblies.read"><FinishedProductsPage /></ProtectedRoute>} />
            <Route path="/manufacturing/history" element={<ProtectedRoute requiredPermission="assemblies.read"><ComponentHistoryPage /></ProtectedRoute>} />

            <Route path="/reports" element={<ProtectedRoute requiredPermission="inventory.read"><ReportsPage /></ProtectedRoute>} />
            <Route path="/grades" element={<ProtectedRoute requiredPermission="grades.read"><MaterialGradesPage /></ProtectedRoute>} />
            <Route
              path="/suppliers"
              element={
                <ProtectedRoute requiredPermission="suppliers.read">
                  <PartiesPage key="suppliers" kind="suppliers" title="Suppliers" singular="Supplier" managePermission="suppliers.manage" />
                </ProtectedRoute>
              }
            />
            <Route
              path="/customers"
              element={
                <ProtectedRoute requiredPermission="customers.read">
                  <PartiesPage key="customers" kind="customers" title="Customers" singular="Customer" managePermission="customers.manage" />
                </ProtectedRoute>
              }
            />
            <Route path="/warehouses" element={<ProtectedRoute requiredPermission="warehouses.read"><WarehousesPage /></ProtectedRoute>} />
            <Route path="/employees" element={<ProtectedRoute requiredPermission="employees.read"><EmployeesPage /></ProtectedRoute>} />
            <Route path="/settings/password" element={<ProtectedRoute requireOrganization={false}><ChangePasswordPage /></ProtectedRoute>} />
            <Route path="/settings/sessions" element={<ProtectedRoute requireOrganization={false}><SessionsPage /></ProtectedRoute>} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Routes>
      </Suspense>
    </BrowserRouter>
  );
}
