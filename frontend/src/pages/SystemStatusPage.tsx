import { StatusBadge, type BadgeTone } from '../components/StatusBadge';
import { useSystemStatus } from '../hooks/useSystemStatus';
import { formatDateTimeIST } from '../utils/format';

function readinessBadge(
  isLoading: boolean,
  isError: boolean,
  status?: 'ready' | 'not_ready',
): { tone: BadgeTone; label: string } {
  if (isLoading) return { tone: 'neutral', label: 'Checking…' };
  if (isError) return { tone: 'err', label: 'Unavailable' };
  if (status === 'ready') return { tone: 'ok', label: 'Ready' };
  return { tone: 'err', label: 'Not Ready' };
}

export function SystemStatusPage() {
  const {
    healthQuery,
    readinessQuery,
    versionQuery,
    lastConnectedAt,
    isRefreshing,
    refreshAll,
  } = useSystemStatus();

  const backendBadge = healthQuery.isLoading
    ? { tone: 'neutral' as BadgeTone, label: 'Checking…' }
    : healthQuery.isError
      ? { tone: 'err' as BadgeTone, label: 'Unavailable' }
      : { tone: 'ok' as BadgeTone, label: 'Connected' };

  const dbStatus = readinessQuery.data?.payload;
  const dbBadge = readinessBadge(
    readinessQuery.isLoading,
    readinessQuery.isError,
    dbStatus?.status,
  );

  const displayTz = versionQuery.data?.business_defaults.display_timezone ?? 'Asia/Kolkata';

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy">System Status</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Live platform connectivity reported directly by the backend API.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void refreshAll()}
          disabled={isRefreshing}
          className="rounded bg-accent px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-60"
        >
          {isRefreshing ? 'Checking…' : 'Refresh status'}
        </button>
      </div>

      {/* Unavailable banner */}
      {healthQuery.isError && (
        <div
          role="alert"
          className="rounded-md border border-status-err/40 bg-[#fde8e8] px-4 py-3 text-sm text-[#8f1d1d]"
        >
          <strong className="font-semibold">Backend API is unavailable.</strong>{' '}
          {healthQuery.error instanceof Error
            ? healthQuery.error.message
            : 'Check that the FastAPI backend is running and reachable.'}
        </div>
      )}

      {/* Primary status cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <section
          aria-labelledby="backend-heading"
          className="rounded-md border border-t-[3px] border-steel-line border-t-accent bg-white p-4"
        >
          <div className="flex items-center justify-between gap-2">
            <h2 id="backend-heading" className="text-xs font-semibold uppercase tracking-wide text-ink-muted">
              Backend API
            </h2>
            <StatusBadge tone={backendBadge.tone}>{backendBadge.label}</StatusBadge>
          </div>
          <p className="mt-3 text-lg font-semibold text-navy">
            {healthQuery.isLoading
              ? 'Connecting…'
              : healthQuery.isError
                ? 'Offline'
                : healthQuery.data?.service ?? 'TRACEROOT 2.0'}
          </p>
          <p className="mt-1 text-xs text-ink-muted">
            {healthQuery.data
              ? `Request ID: ${healthQuery.data.request_id}`
              : 'Endpoint: GET /api/v1/health'}
          </p>
        </section>

        <section
          aria-labelledby="db-heading"
          className="rounded-md border border-t-[3px] border-steel-line border-t-accent bg-white p-4"
        >
          <div className="flex items-center justify-between gap-2">
            <h2 id="db-heading" className="text-xs font-semibold uppercase tracking-wide text-ink-muted">
              Database (PostgreSQL)
            </h2>
            <StatusBadge tone={dbBadge.tone}>{dbBadge.label}</StatusBadge>
          </div>
          <p className="mt-3 text-lg font-semibold text-navy">
            {readinessQuery.isLoading
              ? 'Checking…'
              : readinessQuery.isError
                ? 'Unavailable'
                : dbStatus?.database.connected
                  ? 'Connected'
                  : 'Disconnected'}
          </p>
          <p className="mt-1 text-xs text-ink-muted">
            {dbStatus
              ? `Migrations: ${dbStatus.database.migration_status}${
                  dbStatus.database.current_revision
                    ? ` (${dbStatus.database.current_revision})`
                    : ''
                }`
              : 'Endpoint: GET /api/v1/ready'}
          </p>
          {dbStatus?.reason && (
            <p className="mt-1.5 text-xs font-medium text-status-err">{dbStatus.reason}</p>
          )}
        </section>

        <section
          aria-labelledby="version-heading"
          className="rounded-md border border-t-[3px] border-steel-line border-t-steel-strong bg-white p-4 sm:col-span-2 lg:col-span-1"
        >
          <div className="flex items-center justify-between gap-2">
            <h2 id="version-heading" className="text-xs font-semibold uppercase tracking-wide text-ink-muted">
              Application Version
            </h2>
            <StatusBadge tone="neutral">
              {versionQuery.data?.environment ?? '—'}
            </StatusBadge>
          </div>
          <p className="mt-3 font-mono text-lg font-semibold text-navy">
            {versionQuery.isLoading
              ? 'Loading…'
              : versionQuery.isError
                ? 'Unavailable'
                : versionQuery.data?.version ?? '—'}
          </p>
          <p className="mt-1 text-xs text-ink-muted">
            {versionQuery.data
              ? `API ${versionQuery.data.api_version} · Build ${versionQuery.data.build_commit}`
              : 'Endpoint: GET /api/v1/version'}
          </p>
        </section>
      </div>

      {/* Metadata panel */}
      <section className="rounded-md border border-steel-line bg-white p-5">
        <h2 className="text-sm font-semibold text-navy">Runtime Details</h2>
        <dl className="mt-3 grid gap-x-6 gap-y-3 sm:grid-cols-2 lg:grid-cols-3">
          <div>
            <dt className="text-xs uppercase tracking-wide text-ink-muted">
              Last Successful Connection
            </dt>
            <dd className="mt-0.5 font-medium text-ink">
              {lastConnectedAt
                ? `${formatDateTimeIST(lastConnectedAt, displayTz)} (${displayTz})`
                : 'Not yet connected'}
            </dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-ink-muted">
              Currency &amp; Units
            </dt>
            <dd className="mt-0.5 font-medium text-ink">
              {versionQuery.data
                ? `${versionQuery.data.business_defaults.currency} · ${versionQuery.data.business_defaults.length_unit} · ${versionQuery.data.business_defaults.weight_unit} · ${versionQuery.data.business_defaults.area_unit}`
                : '—'}
            </dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-ink-muted">
              Timezone Configuration
            </dt>
            <dd className="mt-0.5 font-medium text-ink">
              {versionQuery.data
                ? `Display: ${versionQuery.data.business_defaults.display_timezone} / DB: ${versionQuery.data.business_defaults.storage_timezone}`
                : '—'}
            </dd>
          </div>
        </dl>
      </section>

      {/* Scope notice */}
      <div className="rounded-md border border-[#c7d6ec] bg-[#eef3fa] px-4 py-3 text-xs text-[#26334a]">
        <strong>TRACEROOT 2.0 Manufacturing Traceability Platform.</strong> Diagnostics above show
        live backend health, PostgreSQL connectivity, and Alembic migration status. Legacy reference
        application remains preserved separately in{' '}
        <code className="font-mono">legacy/TRACEROOT_FINAL (1).html</code>.
      </div>
    </div>
  );
}
