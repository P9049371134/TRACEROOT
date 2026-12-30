import type { ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';

interface ProtectedRouteProps {
  children: ReactNode;
  requireOrganization?: boolean;
  requiredPermission?: string;
  requiredAnyPermission?: string[];
  requiredAllPermissions?: string[];
}

export function ProtectedRoute({
  children,
  requireOrganization = true,
  requiredPermission,
  requiredAnyPermission,
  requiredAllPermissions,
}: ProtectedRouteProps) {
  const { auth, isLoading, hasPermission, sessionExpired } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div className="flex min-h-[60vh] items-center justify-center text-sm text-ink-muted">
        Verifying session…
      </div>
    );
  }

  if (!auth) {
    const suffix = sessionExpired ? '?expired=1' : '';
    return <Navigate to={`/login${suffix}`} state={{ from: location.pathname + location.search + location.hash }} replace />;
  }

  if (requireOrganization && !auth.active_organization) {
    return <Navigate to="/select-organization" replace />;
  }

  if (requiredPermission && !hasPermission(requiredPermission)) {
    return <Navigate to="/access-denied" state={{ requiredPermission }} replace />;
  }

  if (requiredAnyPermission && !requiredAnyPermission.some((p) => hasPermission(p))) {
    return <Navigate to="/access-denied" state={{ requiredPermission: requiredAnyPermission.join(' | ') }} replace />;
  }

  if (requiredAllPermissions && !requiredAllPermissions.every((p) => hasPermission(p))) {
    return <Navigate to="/access-denied" state={{ requiredPermission: requiredAllPermissions.join(' & ') }} replace />;
  }

  return <>{children}</>;
}
