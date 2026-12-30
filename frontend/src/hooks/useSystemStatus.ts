import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { fetchHealth, fetchReadiness, fetchVersion } from '../api/system';

const REFRESH_INTERVAL_MS = 15_000;

export function useSystemStatus() {
  const [lastConnectedAt, setLastConnectedAt] = useState<string | null>(null);

  const healthQuery = useQuery({
    queryKey: ['system', 'health'],
    queryFn: fetchHealth,
    refetchInterval: REFRESH_INTERVAL_MS,
  });

  const readinessQuery = useQuery({
    queryKey: ['system', 'ready'],
    queryFn: fetchReadiness,
    refetchInterval: REFRESH_INTERVAL_MS,
  });

  const versionQuery = useQuery({
    queryKey: ['system', 'version'],
    queryFn: fetchVersion,
    staleTime: 60_000,
  });

  useEffect(() => {
    if (healthQuery.data?.timestamp_utc) {
      setLastConnectedAt(healthQuery.data.timestamp_utc);
    }
  }, [healthQuery.data?.timestamp_utc]);

  const refreshAll = async () => {
    await Promise.all([
      healthQuery.refetch(),
      readinessQuery.refetch(),
      versionQuery.refetch(),
    ]);
  };

  return {
    healthQuery,
    readinessQuery,
    versionQuery,
    lastConnectedAt,
    isRefreshing:
      healthQuery.isFetching ||
      readinessQuery.isFetching ||
      versionQuery.isFetching,
    refreshAll,
  };
}
