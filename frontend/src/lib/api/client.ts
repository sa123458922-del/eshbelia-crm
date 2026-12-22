/**
 * Thin fetch wrapper for the backend. Requests go to the same-origin proxy (/api/...), so
 * cookies stay first-party and the browser never needs the API's internal address.
 * Errors are RFC 7807 problem+json; `ApiError.code` is translated in the UI (errors.<CODE>).
 *
 * Authenticated calls carry the in-memory access token. When it has expired, the request
 * refreshes the session once and retries, so callers never see TOKEN_EXPIRED.
 */

import { getAccessToken, refreshSession } from "@/lib/auth/session";

export interface FieldError {
  field: string;
  message: string;
  code: string;
}

export interface Problem {
  type: string;
  title: string;
  status: number;
  code: string;
  detail?: string | null;
  instance?: string | null;
  request_id?: string | null;
  errors?: FieldError[];
  [extension: string]: unknown;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly problem: Problem;

  constructor(problem: Problem) {
    super(problem.detail ?? problem.title);
    this.name = "ApiError";
    this.status = problem.status;
    this.code = problem.code;
    this.problem = problem;
  }
}

function isProblem(value: unknown): value is Problem {
  return (
    typeof value === "object" &&
    value !== null &&
    "code" in value &&
    "status" in value &&
    "title" in value
  );
}

/** 401 codes that a fresh access token can cure (unlike, say, ACCOUNT_DISABLED). */
const RENEWABLE = new Set(["TOKEN_EXPIRED", "TOKEN_INVALID", "UNAUTHENTICATED"]);
const NO_RENEW_PATHS = ["/v1/auth/login", "/v1/auth/refresh", "/v1/auth/logout"];

export interface ApiRequestInit extends Omit<RequestInit, "body"> {
  json?: unknown;
  /** A multipart body (file uploads); the browser sets the boundary header. */
  form?: FormData;
  /** Accept these non-2xx statuses as data instead of throwing (e.g. 503 from /health). */
  acceptStatuses?: number[];
  /** Query parameters; undefined, null and "" values are skipped; arrays repeat the key. */
  query?: Record<
    string,
    string | number | boolean | null | undefined | readonly (string | number)[]
  >;
}

function buildUrl(path: string, query: ApiRequestInit["query"]): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (Array.isArray(value)) {
      for (const item of value) params.append(key, String(item));
    } else if (value !== undefined && value !== null && value !== "") {
      params.set(key, String(value));
    }
  }
  const qs = params.toString();
  return `/api${path}${qs ? `?${qs}` : ""}`;
}

async function readPayload(response: Response): Promise<unknown> {
  if (response.status === 204) return undefined;
  return response.json().catch(() => undefined);
}

/** Send with the access token; on an expired token refresh once and resend. */
async function send(path: string, init: ApiRequestInit): Promise<Response> {
  const { json, form, acceptStatuses: _accept, headers, query, ...rest } = init;
  const url = buildUrl(path, query);
  const body = form ?? (json === undefined ? undefined : JSON.stringify(json));

  const once = async (): Promise<Response> => {
    const finalHeaders = new Headers(headers);
    if (!finalHeaders.has("Accept")) {
      finalHeaders.set("Accept", "application/json, application/problem+json");
    }
    if (json !== undefined && !form) finalHeaders.set("Content-Type", "application/json");
    const token = getAccessToken();
    if (token) finalHeaders.set("Authorization", `Bearer ${token}`);
    try {
      return await fetch(url, { ...rest, headers: finalHeaders, body, credentials: "same-origin" });
    } catch {
      throw new ApiError({
        type: "about:blank",
        title: "Network error",
        status: 0,
        code: "NETWORK_ERROR",
      });
    }
  };

  const response = await once();
  if (response.status !== 401 || NO_RENEW_PATHS.some((p) => path.startsWith(p))) {
    return response;
  }
  const payload = await readPayload(response.clone());
  if (isProblem(payload) && RENEWABLE.has(payload.code) && (await refreshSession())) {
    return once();
  }
  return response;
}

function toError(response: Response, payload: unknown): ApiError {
  if (isProblem(payload)) return new ApiError(payload);
  return new ApiError({
    type: "about:blank",
    title: response.statusText || "Request failed",
    status: response.status,
    code: response.status >= 500 ? "INTERNAL_ERROR" : "BAD_REQUEST",
  });
}

export async function apiFetch<T>(path: string, init: ApiRequestInit = {}): Promise<T> {
  const response = await send(path, init);
  const payload = await readPayload(response);
  if (response.ok || (init.acceptStatuses ?? []).includes(response.status)) {
    return payload as T;
  }
  throw toError(response, payload);
}

/** A file from the API (documents): the bytes, for an object URL or a download. */
export async function apiBlob(path: string, init: ApiRequestInit = {}): Promise<Blob> {
  const response = await send(path, { ...init, headers: { Accept: "*/*", ...init.headers } });
  if (response.ok) return response.blob();
  throw toError(response, await readPayload(response));
}
