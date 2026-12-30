export interface HealthResponse {
  status: 'ok';
  service: string;
  timestamp_utc: string;
  request_id: string;
}

export interface DatabaseStatus {
  connected: boolean;
  migration_status: 'current' | 'pending' | 'not_initialized' | 'unknown';
  current_revision: string | null;
  expected_revision: string | null;
}

export interface ReadinessResponse {
  status: 'ready' | 'not_ready';
  service: string;
  timestamp_utc: string;
  request_id: string;
  database: DatabaseStatus;
  reason?: string | null;
}

export interface BusinessDefaults {
  currency: string;
  length_unit: string;
  weight_unit: string;
  area_unit: string;
  display_timezone: string;
  storage_timezone: string;
}

export interface VersionResponse {
  name: string;
  version: string;
  api_version: string;
  environment: string;
  build_commit: string;
  business_defaults: BusinessDefaults;
}

export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    request_id?: string;
    details?: unknown;
  };
}
