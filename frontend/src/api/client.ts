import type { ApiErrorEnvelope } from '../types/system';

const rawBase = import.meta.env.VITE_API_BASE_URL ?? '/api/v1';
export const API_BASE_URL = rawBase.replace(/\/+$/, '');

const UNSAFE_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);
const CSRF_COOKIE_NAME = 'traceroot_csrf';
const CSRF_HEADER_NAME = 'X-CSRF-Token';

let onSessionExpiredHandler: (() => void) | null = null;

export function setSessionExpiredHandler(handler: (() => void) | null): void {
  onSessionExpiredHandler = handler;
}

function readCookie(name: string): string | null {
  const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const match = document.cookie.match(new RegExp(`(?:^|;\\s*)${escaped}=([^;]*)`));
  return match?.[1] ? decodeURIComponent(match[1]) : null;
}

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string;
  readonly payload?: unknown;

  constructor(
    message: string,
    status: number,
    code: string,
    requestId?: string,
    payload?: unknown,
  ) {
    super(message);
    this.name = 'ApiClientError';
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.payload = payload;
  }
}

export interface ApiRequestOptions extends RequestInit {
  /** HTTP statuses that should still return parsed JSON instead of throwing. */
  allowStatuses?: number[];
  /** Suppress automatic session-expiry callback (used during initial /auth/me probe). */
  suppressAuthRedirect?: boolean;
}

export async function apiRequest<T>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<{ status: number; data: T; headers: Headers }> {
  const { allowStatuses = [], suppressAuthRedirect = false, headers, method, ...rest } = options;
  const upperMethod = (method ?? 'GET').toUpperCase();
  const url = `${API_BASE_URL}${path.startsWith('/') ? path : `/${path}`}`;

  const mergedHeaders = new Headers(headers);
  if (!mergedHeaders.has('Accept')) {
    mergedHeaders.set('Accept', 'application/json');
  }
  if (UNSAFE_METHODS.has(upperMethod)) {
    const csrfToken = readCookie(CSRF_COOKIE_NAME);
    if (csrfToken && !mergedHeaders.has(CSRF_HEADER_NAME)) {
      mergedHeaders.set(CSRF_HEADER_NAME, csrfToken);
    }
  }

  let response: Response;
  try {
    response = await fetch(url, {
      ...rest,
      method: upperMethod,
      credentials: 'include',
      headers: mergedHeaders,
    });
  } catch (err) {
    const detail = err instanceof Error ? err.message : 'Network error';
    throw new ApiClientError(
      `Unable to reach the backend API (${detail}).`,
      0,
      'NETWORK_ERROR',
    );
  }

  let parsed: unknown = null;
  const contentType = response.headers.get('content-type') ?? '';
  if (contentType.includes('application/json')) {
    try {
      parsed = await response.json();
    } catch {
      parsed = null;
    }
  }

  if (response.ok || allowStatuses.includes(response.status)) {
    return { status: response.status, data: parsed as T, headers: response.headers };
  }

  const envelope = parsed as ApiErrorEnvelope | null;
  const message =
    envelope?.error?.message ?? `Request failed with HTTP ${response.status}.`;
  const code = envelope?.error?.code ?? `HTTP_${response.status}`;
  const requestId =
    envelope?.error?.request_id ?? response.headers.get('X-Request-ID') ?? undefined;

  if (
    response.status === 401 &&
    !suppressAuthRedirect &&
    (code === 'SESSION_EXPIRED' || code === 'SESSION_INVALID' || code === 'UNAUTHENTICATED')
  ) {
    onSessionExpiredHandler?.();
  }

  throw new ApiClientError(message, response.status, code, requestId, parsed);
}
