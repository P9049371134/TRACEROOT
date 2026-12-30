import { Link, useLocation } from 'react-router-dom';

export function AccessDeniedPage() {
  const location = useLocation();
  const requiredPermission = (location.state as { requiredPermission?: string } | null)
    ?.requiredPermission;

  return (
    <div className="max-w-lg rounded-md border border-status-err/40 bg-white p-6">
      <h1 className="text-xl font-bold text-status-err">Access Denied</h1>
      <p className="mt-2 text-sm text-ink-muted">
        You do not have sufficient permissions inside the active factory to view this page.
      </p>
      {requiredPermission && (
        <p className="mt-2 text-xs text-ink-muted">
          Required permission:{' '}
          <code className="rounded bg-steel-bg px-1.5 py-0.5 font-mono text-navy">
            {requiredPermission}
          </code>
        </p>
      )}
      <Link
        to="/"
        className="mt-4 inline-block rounded bg-navy px-4 py-2 text-sm font-semibold text-white hover:bg-navy-hover"
      >
        Return to Workspace
      </Link>
    </div>
  );
}
