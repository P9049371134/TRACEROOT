import { apiRequest } from './client';
import type {
  HealthResponse,
  ReadinessResponse,
  VersionResponse,
} from '../types/system';

export async function fetchHealth(): Promise<HealthResponse> {
  const { data } = await apiRequest<HealthResponse>('/health');
  return data;
}

export async function fetchReadiness(): Promise<{
  httpStatus: number;
  payload: ReadinessResponse;
}> {
  // HTTP 503 carries structured database readiness details and must not be discarded.
  const { status, data } = await apiRequest<ReadinessResponse>('/ready', {
    allowStatuses: [503],
  });
  return { httpStatus: status, payload: data };
}

export async function fetchVersion(): Promise<VersionResponse> {
  const { data } = await apiRequest<VersionResponse>('/version');
  return data;
}
