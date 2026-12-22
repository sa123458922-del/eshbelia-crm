/**
 * Thin fetch wrapper for the backend. Requests go to the same-origin proxy (/api/...), so
 * cookies stay first-party and the browser never needs the API's internal address.
 * Errors are RFC 7807 problem+json; `ApiError.code` is translated in the UI (errors.<CODE>).
 */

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

export interface ApiRequestInit extends Omit<RequestInit, "body"> {
  json?: unknown;
  /** Accept these non-2xx statuses as data instead of throwing (e.g. 503 from /health). */
  acceptStatuses?: number[];
}

export async function apiFetch<T>(path: string, init: ApiRequestInit = {}): Promise<T> {
  const { json, acceptStatuses = [], headers, ...rest } = init;
  const finalHeaders = new Headers(headers);
  finalHeaders.set("Accept", "application/json, application/problem+json");
  let body: BodyInit | undefined;
  if (json !== undefined) {
    finalHeaders.set("Content-Type", "application/json");
    body = JSON.stringify(json);
  }

  let response: Response;
  try {
    response = await fetch(`/api${path}`, { ...rest, headers: finalHeaders, body });
  } catch {
    throw new ApiError({
      type: "about:blank",
      title: "Network error",
      status: 0,
      code: "NETWORK_ERROR",
    });
  }

  const payload: unknown =
    response.status === 204 ? undefined : await response.json().catch(() => undefined);

  if (response.ok || acceptStatuses.includes(response.status)) {
    return payload as T;
  }
  if (isProblem(payload)) {
    throw new ApiError(payload);
  }
  throw new ApiError({
    type: "about:blank",
    title: response.statusText || "Request failed",
    status: response.status,
    code: response.status >= 500 ? "INTERNAL_ERROR" : "BAD_REQUEST",
  });
}
