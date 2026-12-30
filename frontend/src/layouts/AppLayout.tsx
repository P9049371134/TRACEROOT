import {
  Activity,
  AlertTriangle,
  ArrowLeftRight,
  BarChart3,
  Boxes,
  Building2,
  CalendarClock,
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  FileBadge2,
  FileCode2,
  FolderOpen,
  GitBranch,
  KeyRound,
  Layers,
  LayoutDashboard,
  ListChecks,
  LogOut,
  Menu,
  Moon,
  Package,
  PackageCheck,
  PackagePlus,
  PlusCircle,
  Printer,
  QrCode,
  ScanLine,
  Scissors,
  ScrollText,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sun,
  Tag,
  Trash2,
  Truck,
  Users,
  Warehouse,
  Wrench,
  XCircle,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { GlobalSearchModal } from '../components/GlobalSearchModal';
import { useAuth } from '../context/AuthContext';

interface NavGroup {
  heading: string;
  items: Array<{
    to: string;
    label: string;
    icon: typeof LayoutDashboard;
    show: boolean;
    end?: boolean;
  }>;
}

const ROUTE_LABELS: Record<string, string> = {
  '/': 'Dashboard',
  '/inventory': 'Materials',
  '/receive': 'Receive Material',
  '/reservations': 'Reservations',
  '/transactions': 'Transactions',
  '/quality': 'Quality Dashboard',
  '/quality/pending': 'Pending Inspections',
  '/quality/inspect': 'New Inspection',
  '/inspections': 'Inspection History',
  '/quality-holds': 'Quality Holds',
  '/quality/rejected': 'Rejected Material',
  '/quality/certificates': 'Certificates',
  '/quality/documents': 'Document Library',
  '/quality/ncrs': 'Non-Conformance',
  '/quality/templates': 'Inspection Templates',
  '/traceability': 'Traceability Explorer',
  '/traceability/recall': 'Recall Impact Analysis',
  '/identify/scan': 'Scan Material',
  '/identify/codes': 'QR & Data Matrix',
  '/identify/labels': 'Label Designer',
  '/identify/bulk': 'Bulk Print',
  '/identify/scans': 'Scan History',
  '/engineering/drawings': 'Engineering Drawings & DXF',
  '/engineering/components': 'Component Design Library',
  '/engineering/nesting': 'Auto Nesting Studio',
  '/commercial/costing': 'Cost Calculator',
  '/commercial/quotations': 'Quotations',
  '/ops/machines': 'Machines & Rates',
  '/ops/orders': 'Orders, Scheduling & Dispatch',
  '/ops/operator': 'Operator Mode',
  '/pilot/feedback': 'Pilot Feedback',
  '/settings/onboarding': 'Factory Onboarding',
  '/manufacturing/history-flow': 'Production history',
  '/manufacturing/cutting': 'Cutting Operations',
  '/manufacturing/cutting/new': 'Manual Cutting Planner',
  '/manufacturing/remnants': 'Reusable Remnants',
  '/manufacturing/scrap': 'Cutting Scrap',
  '/manufacturing/products': 'Products',
  '/manufacturing/bom': 'Bill of Materials',
  '/manufacturing/work-orders': 'Assembly Work Orders',
  '/manufacturing/finished-products': 'Finished Products',
  '/manufacturing/history': 'Component History',
  '/reconciliation': 'Reconciliation',
  '/grades': 'Material Grades',
  '/suppliers': 'Suppliers',
  '/customers': 'Customers',
  '/warehouses': 'Warehouses',
  '/reports': 'Reports & Analytics',
  '/employees': 'Employees',
  '/settings/sessions': 'Active Sessions',
  '/settings/password': 'Change Password',
  '/system-status': 'System Status',
};

export function AppLayout() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [darkMode, setDarkMode] = useState(() => {
    try {
      return typeof localStorage !== 'undefined' && typeof localStorage.getItem === 'function'
        ? localStorage.getItem('tr_theme') === 'dark'
        : false;
    } catch {
      return false;
    }
  });
  const { auth, hasPermission, logout, switchOrganization } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  useEffect(() => {
    const root = document.documentElement;
    if (darkMode) root.classList.add('dark');
    else root.classList.remove('dark');
    try {
      if (typeof localStorage !== 'undefined' && typeof localStorage.setItem === 'function') {
        localStorage.setItem('tr_theme', darkMode ? 'dark' : 'light');
      }
    } catch {
      // ignore storage errors
    }
  }, [darkMode]);

  useEffect(() => {
    if (!auth) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setSearchOpen((prev) => !prev);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [auth]);

  const handleLogout = async () => {
    await logout();
    navigate('/login', { replace: true });
  };

  const handleOrgSwitch = async (orgId: string) => {
    if (!orgId || orgId === auth?.active_organization?.org_id) return;
    await switchOrganization(orgId);
    navigate('/', { replace: true });
  };

  const groups: NavGroup[] = auth
    ? [
        {
          heading: 'Overview',
          items: [{ to: '/', label: 'Dashboard', icon: LayoutDashboard, show: true, end: true }],
        },
        {
          heading: 'Inventory',
          items: [
            { to: '/inventory', label: 'Materials', icon: Boxes, show: hasPermission('inventory.read') },
            { to: '/receive', label: 'Receive Material', icon: PackagePlus, show: hasPermission('inventory.receive') },
            { to: '/reservations', label: 'Reservations', icon: CalendarClock, show: hasPermission('inventory.read') },
            { to: '/transactions', label: 'Transactions', icon: ScrollText, show: hasPermission('inventory.history') },
          ],
        },
        {
          heading: 'Quality',
          items: [
            { to: '/quality', label: 'Quality Dashboard', icon: ShieldCheck, show: hasPermission('quality.read'), end: true },
            { to: '/quality/pending', label: 'Pending Inspections', icon: ListChecks, show: hasPermission('quality.read') },
            { to: '/quality/inspect', label: 'New Inspection', icon: PlusCircle, show: hasPermission('quality.inspect') },
            { to: '/inspections', label: 'Inspection History', icon: ClipboardCheck, show: hasPermission('quality.read') },
            { to: '/quality-holds', label: 'Quarantined Material', icon: AlertTriangle, show: hasPermission('quality.read') },
            { to: '/quality/rejected', label: 'Rejected Material', icon: XCircle, show: hasPermission('quality.read') },
            { to: '/quality/certificates', label: 'Certificates', icon: FileBadge2, show: hasPermission('certificates.read') },
            { to: '/quality/documents', label: 'Document Library', icon: FolderOpen, show: hasPermission('certificates.read') },
            { to: '/quality/ncrs', label: 'Non-Conformance', icon: ShieldAlert, show: hasPermission('ncr.read') },
            { to: '/quality/templates', label: 'Templates', icon: ListChecks, show: hasPermission('quality.read') },
          ],
        },
        {
          heading: 'Traceability',
          items: [
            { to: '/traceability', label: 'Traceability Explorer', icon: GitBranch, show: hasPermission('traceability.read'), end: true },
            { to: '/traceability/recall', label: 'Recall Impact Analysis', icon: ShieldAlert, show: hasPermission('recall.analyse') },
          ],
        },
        {
          heading: 'Identification',
          items: [
            { to: '/identify/scan', label: 'Scan Material', icon: ScanLine, show: hasPermission('scans.perform') },
            { to: '/identify/codes', label: 'QR & Data Matrix', icon: QrCode, show: hasPermission('identifiers.read') },
            { to: '/identify/labels', label: 'Label Designer', icon: Tag, show: hasPermission('labels.design') },
            { to: '/identify/bulk', label: 'Bulk Print', icon: Printer, show: hasPermission('labels.print') },
            { to: '/identify/scans', label: 'Scan History', icon: ClipboardCheck, show: hasPermission('scans.history') },
          ],
        },
        {
          heading: 'Operations',
          items: [
            { to: '/transactions?tab=transfers', label: 'Transfers', icon: ArrowLeftRight, show: hasPermission('inventory.history') },
            { to: '/transactions?tab=scrap', label: 'Scrap', icon: Trash2, show: hasPermission('inventory.history') },
            { to: '/reconciliation', label: 'Reconciliation', icon: CheckSquare, show: hasPermission('inventory.reconcile') },
          ],
        },
        {
          heading: 'Commercial',
          items: [
            { to: '/commercial/costing', label: 'Cost Calculator', icon: BarChart3, show: hasPermission('financial.read') },
            { to: '/commercial/quotations', label: 'Quotations', icon: ScrollText, show: hasPermission('customers.read') },
          ],
        },
        {
          heading: 'Orders & Floor',
          items: [
            { to: '/ops/orders', label: 'Orders & Dispatch', icon: PackageCheck, show: hasPermission('customers.read') },
            { to: '/ops/machines', label: 'Machines & Rates', icon: Wrench, show: hasPermission('cutting.read') },
            { to: '/ops/operator', label: 'Operator Mode', icon: ScanLine, show: hasPermission('cutting.read') },
            { to: '/pilot/feedback', label: 'Pilot Feedback', icon: AlertTriangle, show: hasPermission('organization.read') },
            { to: '/settings/onboarding', label: 'Setup Wizard', icon: CheckSquare, show: hasPermission('organization.read') },
          ],
        },
        {
          heading: 'Engineering',
          items: [
            { to: '/engineering/drawings', label: 'DXF Drawings', icon: FileCode2, show: hasPermission('drawings.read') },
            { to: '/engineering/components', label: 'Component Library', icon: Layers, show: hasPermission('drawings.read') },
            { to: '/engineering/nesting', label: 'Auto Nesting', icon: Scissors, show: hasPermission('nesting.read') },
          ],
        },
        {
          heading: 'Manufacturing',
          items: [
            { to: '/manufacturing/history-flow', label: 'Production history', icon: GitBranch, show: hasPermission('cutting.read') && hasPermission('inventory.read') && hasPermission('assemblies.read') },
            { to: '/manufacturing/cutting', label: 'Cutting Operations', icon: Scissors, show: hasPermission('cutting.read'), end: true },
            { to: '/manufacturing/cutting/new', label: 'Cutting Planner', icon: PlusCircle, show: hasPermission('cutting.create') },
            { to: '/manufacturing/remnants', label: 'Reusable Remnants', icon: Layers, show: hasPermission('remnants.read') },
            { to: '/manufacturing/scrap', label: 'Cutting Scrap', icon: Trash2, show: hasPermission('cutting_scrap.read') },
            { to: '/manufacturing/products', label: 'Products', icon: Package, show: hasPermission('products.read') },
            { to: '/manufacturing/bom', label: 'Bill of Materials', icon: ListChecks, show: hasPermission('bom.read') },
            { to: '/manufacturing/work-orders', label: 'Assembly Orders', icon: Wrench, show: hasPermission('assemblies.read') },
            { to: '/manufacturing/finished-products', label: 'Finished Products', icon: PackageCheck, show: hasPermission('assemblies.read') },
            { to: '/manufacturing/history', label: 'Component History', icon: ScrollText, show: hasPermission('assemblies.read') },
          ],
        },
        {
          heading: 'Master Data',
          items: [
            { to: '/grades', label: 'Material Grades', icon: Layers, show: hasPermission('grades.read') },
            { to: '/suppliers', label: 'Suppliers', icon: Truck, show: hasPermission('suppliers.read') },
            { to: '/customers', label: 'Customers', icon: Building2, show: hasPermission('customers.read') },
            { to: '/warehouses', label: 'Warehouses', icon: Warehouse, show: hasPermission('warehouses.read') },
          ],
        },
        {
          heading: 'Reports',
          items: [
            { to: '/reports', label: 'Reports & Analytics', icon: BarChart3, show: hasPermission('inventory.read') },
          ],
        },
        {
          heading: 'Administration',
          items: [
            { to: '/employees', label: 'Employees', icon: Users, show: hasPermission('employees.read') },
            { to: '/settings/sessions', label: 'Active Sessions', icon: ShieldCheck, show: true },
            { to: '/settings/password', label: 'Change Password', icon: KeyRound, show: true },
            { to: '/system-status', label: 'System Status', icon: Activity, show: true },
          ],
        },
      ]
    : [
        {
          heading: 'System',
          items: [{ to: '/system-status', label: 'System Status', icon: Activity, show: true }],
        },
      ];

  const currentCrumb = ROUTE_LABELS[location.pathname] ?? 'Details';

  const linkClass = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-2.5 border-l-[3px] px-4 py-2 text-[13px] transition-colors ${
      isActive
        ? 'border-[#10b981] bg-navy-hover font-semibold text-white'
        : 'border-transparent text-[#cfd6e2] hover:bg-navy-hover hover:text-white'
    }`;

  return (
    <div className="min-h-screen bg-steel-bg text-ink dark:bg-[#0f172a] dark:text-slate-100">
      <GlobalSearchModal open={searchOpen} onClose={() => setSearchOpen(false)} />
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded focus:bg-navy focus:px-4 focus:py-2 focus:text-white"
      >
        Skip to main content
      </a>

      {mobileOpen && (
        <button
          type="button"
          aria-label="Close navigation menu"
          className="fixed inset-0 z-20 bg-black/40 lg:hidden"
          onClick={() => setMobileOpen(false)}
        />
      )}

      {/* Industrial navy sidebar */}
      <aside
        aria-label="Primary navigation"
        className={`fixed inset-y-0 left-0 z-30 flex flex-col bg-navy text-[#cfd6e2] transition-all duration-200 lg:translate-x-0 ${
          mobileOpen ? 'translate-x-0' : '-translate-x-full'
        } ${collapsed ? 'w-16' : 'w-60'}`}
      >
        <div className="flex items-center justify-between border-b border-navy-border px-4 py-3.5">
          {!collapsed && (
            <div>
              <div className="flex items-center gap-2">
                <span className="h-2.5 w-2.5 rounded-sm bg-[#10b981]" aria-hidden="true" />
                <span className="text-base font-bold tracking-[0.12em] text-white">TRACEROOT</span>
              </div>
              <div className="mt-0.5 text-[11px] text-[#8e9bb3]">Material Traceability</div>
            </div>
          )}
          <button
            type="button"
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            onClick={() => setCollapsed((c) => !c)}
            className="hidden rounded p-1 text-[#8e9bb3] hover:bg-navy-hover hover:text-white lg:inline-flex"
          >
            {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          </button>
        </div>

        <nav className="flex-1 overflow-y-auto py-2">
          {groups.map((grp) => {
            const visible = grp.items.filter((i) => i.show);
            if (visible.length === 0) return null;
            return (
              <div key={grp.heading} className="mb-2">
                {!collapsed && (
                  <div className="px-4 py-1 text-[10px] font-semibold uppercase tracking-wider text-[#7a89a3]">
                    {grp.heading}
                  </div>
                )}
                {visible.map((item) => {
                  const Icon = item.icon;
                  return (
                    <NavLink
                      key={`${grp.heading}-${item.to}`}
                      to={item.to}
                      end={item.end}
                      title={collapsed ? item.label : undefined}
                      className={linkClass}
                      onClick={() => setMobileOpen(false)}
                    >
                      <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                      {!collapsed && <span className="truncate">{item.label}</span>}
                    </NavLink>
                  );
                })}
              </div>
            );
          })}
        </nav>

        {!collapsed && auth && (
          <div className="border-t border-navy-border px-4 py-3 text-xs text-[#8e9bb3]">
            <div className="truncate font-semibold text-white">{auth.user.full_name}</div>
            <div className="truncate text-[11px] text-[#9fb0cc]">{auth.user.email}</div>
            <div className="mt-1 truncate text-[10px] font-semibold uppercase tracking-wider text-[#10b981]">
              {auth.active_organization?.org_name ?? 'No factory selected'}
            </div>
          </div>
        )}
      </aside>

      {/* Main content area */}
      <div className={`flex min-h-screen flex-col transition-all duration-200 ${collapsed ? 'lg:pl-16' : 'lg:pl-60'}`}>
        <header className="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-3 border-b border-steel-line bg-white px-4 py-2.5 dark:border-slate-700 dark:bg-slate-900 lg:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              aria-label="Toggle navigation menu"
              aria-expanded={mobileOpen}
              onClick={() => setMobileOpen((prev) => !prev)}
              className="rounded border border-steel-strong p-1.5 text-navy hover:bg-steel lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="flex items-center gap-2 text-xs text-ink-muted">
              <span className="font-semibold text-navy">
                {auth?.active_organization?.org_name ?? 'TRACEROOT'}
              </span>
              {auth && (
                <>
                  <span>/</span>
                  <span className="font-medium text-ink">{currentCrumb}</span>
                </>
              )}
            </div>
            {auth?.active_organization && (
              <span className="hidden rounded bg-steel px-2 py-0.5 font-mono text-[11px] text-[#3a4558] sm:inline">
                {auth.active_organization.org_code}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2.5">
            {auth && (
              <button
                type="button"
                aria-label="Open global search"
                onClick={() => setSearchOpen(true)}
                className="inline-flex items-center gap-2 rounded border border-steel-strong bg-steel-bg px-2.5 py-1.5 text-xs text-ink-muted hover:border-accent hover:text-navy dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:text-white"
              >
                <Search className="h-3.5 w-3.5" aria-hidden="true" />
                <span className="hidden md:inline">Search…</span>
                <kbd className="hidden rounded border border-steel-strong bg-white px-1 py-0.5 font-mono text-[10px] text-ink-muted dark:border-slate-600 dark:bg-slate-900 md:inline">
                  ⌘K
                </kbd>
              </button>
            )}
            <button
              type="button"
              aria-label={darkMode ? 'Switch to light mode' : 'Switch to dark mode'}
              onClick={() => setDarkMode((d) => !d)}
              className="inline-flex items-center justify-center rounded border border-steel-strong bg-white p-1.5 text-navy hover:bg-steel dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              {darkMode ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
            </button>
            {auth && hasPermission('inventory.receive') && (
              <Link
                to="/receive"
                className="hidden items-center gap-1.5 rounded bg-navy px-3 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover sm:inline-flex"
              >
                <PackagePlus className="h-3.5 w-3.5" />
                <span>Receive</span>
              </Link>
            )}
            {auth && auth.available_organizations.length > 1 && (
              <select
                aria-label="Switch active organization"
                value={auth.active_organization?.org_id ?? ''}
                onChange={(e) => void handleOrgSwitch(e.target.value)}
                className="rounded border border-steel-strong bg-white px-2 py-1 text-xs font-medium text-ink"
              >
                {auth.available_organizations.map((org) => (
                  <option key={org.org_id} value={org.org_id}>
                    {org.org_name} ({org.org_code})
                  </option>
                ))}
              </select>
            )}
            {auth ? (
              <button
                type="button"
                onClick={() => void handleLogout()}
                className="inline-flex items-center gap-1.5 rounded border border-steel-strong bg-white px-2.5 py-1.5 text-xs font-semibold text-ink hover:bg-steel"
              >
                <LogOut className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Sign out</span>
              </button>
            ) : (
              <NavLink
                to="/login"
                className="rounded bg-navy px-3 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover"
              >
                Sign in
              </NavLink>
            )}
          </div>
        </header>

        <main id="main-content" className="mx-auto w-full max-w-7xl flex-1 p-4 lg:p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
