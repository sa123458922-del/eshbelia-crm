/**
 * Same-origin proxy to the FastAPI backend.
 *   /api/health        -> {API_INTERNAL_URL}/health
 *   /api/v1/...        -> {API_INTERNAL_URL}/api/v1/...
 * The target is read at request time, so one image works in any environment.
 */
import { type NextRequest } from "next/server";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const HOP_BY_HOP = [
  "connection",
  "keep-alive",
  "transfer-encoding",
  "upgrade",
  "proxy-connection",
  "te",
  "trailer",
  "host",
];

function apiBase(): string {
  return (process.env.API_INTERNAL_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
}

function targetUrl(path: string[], search: string): URL | null {
  if (path.length === 0 || path.some((seg) => seg === "" || seg === "." || seg === "..")) {
    return null;
  }
  const joined = path.map(encodeURIComponent).join("/");
  const prefix = path[0] === "health" ? "" : "/api";
  const url = new URL(`${apiBase()}${prefix}/${joined}`);
  url.search = search;
  return url;
}

function problem(status: number, code: string, title: string): Response {
  return Response.json(
    { type: "about:blank", title, status, code, errors: [] },
    { status, headers: { "Content-Type": "application/problem+json" } },
  );
}

async function proxy(
  request: NextRequest,
  { params }: { params: { path: string[] } },
): Promise<Response> {
  const url = targetUrl(params.path, request.nextUrl.search);
  if (!url) return problem(400, "BAD_REQUEST", "Invalid path");

  const headers = new Headers(request.headers);
  for (const name of HOP_BY_HOP) headers.delete(name);
  headers.set("x-forwarded-host", request.headers.get("host") ?? "");
  headers.set("x-forwarded-proto", request.nextUrl.protocol.replace(":", ""));

  const init: RequestInit & { duplex?: "half" } = {
    method: request.method,
    headers,
    redirect: "manual",
    cache: "no-store",
  };
  if (request.method !== "GET" && request.method !== "HEAD") {
    init.body = request.body;
    init.duplex = "half";
  }

  let upstream: Response;
  try {
    upstream = await fetch(url, init);
  } catch {
    return problem(502, "SERVICE_UNAVAILABLE", "API unreachable");
  }

  const responseHeaders = new Headers(upstream.headers);
  // fetch() already decoded the body; drop headers that describe the encoded form.
  responseHeaders.delete("content-encoding");
  responseHeaders.delete("content-length");
  responseHeaders.delete("transfer-encoding");

  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: responseHeaders,
  });
}

export {
  proxy as DELETE,
  proxy as GET,
  proxy as HEAD,
  proxy as OPTIONS,
  proxy as PATCH,
  proxy as POST,
  proxy as PUT,
};
