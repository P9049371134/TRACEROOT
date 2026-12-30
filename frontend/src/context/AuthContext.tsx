import { useQueryClient } from '@tanstack/react-query';
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from 'react';
import {
  fetchMe,
  loginRequest,
  logoutAllRequest,
  logoutRequest,
  switchOrganizationRequest,
} from '../api/auth';
import { setSessionExpiredHandler } from '../api/client';
import type { AuthMeResponse } from '../types/auth';

interface AuthContextValue {
  auth: AuthMeResponse | null;
  isLoading: boolean;
  sessionExpired: boolean;
  clearSessionExpired: () => void;
  login: (email: string, password: string) => Promise<AuthMeResponse>;
  logout: () => Promise<void>;
  logoutAll: () => Promise<void>;
  switchOrganization: (orgId: string) => Promise<AuthMeResponse>;
  refreshAuth: () => Promise<AuthMeResponse | null>;
  hasPermission: (perm: string) => boolean;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [auth, setAuth] = useState<AuthMeResponse | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [sessionExpired, setSessionExpired] = useState(false);

  const clearOrgScopedCaches = useCallback(() => {
    // Drop all cached server state (keep only public system health queries if desired).
    queryClient.removeQueries({
      predicate: (query) => query.queryKey[0] !== 'system',
    });
  }, [queryClient]);

  const refreshAuth = useCallback(async (): Promise<AuthMeResponse | null> => {
    try {
      const me = await fetchMe();
      setAuth(me);
      setSessionExpired(false);
      return me;
    } catch {
      setAuth(null);
      return null;
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshAuth();
  }, [refreshAuth]);

  useEffect(() => {
    setSessionExpiredHandler(() => {
      setAuth(null);
      setSessionExpired(true);
      clearOrgScopedCaches();
    });
    return () => setSessionExpiredHandler(null);
  }, [clearOrgScopedCaches]);

  const login = useCallback(async (email: string, password: string) => {
    const me = await loginRequest(email, password);
    clearOrgScopedCaches();
    setAuth(me);
    setSessionExpired(false);
    return me;
  }, [clearOrgScopedCaches]);

  const logout = useCallback(async () => {
    try {
      await logoutRequest();
    } finally {
      setAuth(null);
      setSessionExpired(false);
      clearOrgScopedCaches();
    }
  }, [clearOrgScopedCaches]);

  const logoutAll = useCallback(async () => {
    try {
      await logoutAllRequest();
    } finally {
      setAuth(null);
      setSessionExpired(false);
      clearOrgScopedCaches();
    }
  }, [clearOrgScopedCaches]);

  const switchOrganization = useCallback(
    async (orgId: string) => {
      const me = await switchOrganizationRequest(orgId);
      clearOrgScopedCaches();
      setAuth(me);
      return me;
    },
    [clearOrgScopedCaches],
  );

  const hasPermission = useCallback(
    (perm: string) => Boolean(auth?.permissions.includes(perm)),
    [auth],
  );

  return (
    <AuthContext.Provider
      value={{
        auth,
        isLoading,
        sessionExpired,
        clearSessionExpired: () => setSessionExpired(false),
        login,
        logout,
        logoutAll,
        switchOrganization,
        refreshAuth,
        hasPermission,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside <AuthProvider>.');
  }
  return ctx;
}
