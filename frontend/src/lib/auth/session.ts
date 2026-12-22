/**
 * Browser session: the access token lives only in memory (never localStorage), the refresh
 * token in an httpOnly cookie the page can't read. On load we trade the cookie for a fresh
 * access token; while the tab is open we renew it a minute before it expires.
 *
 * Exposed as a tiny external store so React reads it with useSyncExternalStore.
 */

import type { Me, TokenResponse } from "@/lib/api/types";

export type SessionStatus = "loading" | "authenticated" | "anonymous";
/** Why the user is signed out: shown on the login page. */
export type SignedOutReason = "expired" | "signed_out" | null;

export interface SessionState {
  status: SessionStatus;
  user: Me | null;
  reason: SignedOutReason;
}

export const CSRF_HEADERS = { "X-Requested-With": "eshbelia" } as const;
const RENEW_BEFORE_EXPIRY_MS = 60_000;
const MIN_RENEW_DELAY_MS = 5_000;

const SERVER_STATE: SessionState = { status: "loading", user: null, reason: null };

let state: SessionState = SERVER_STATE;
let accessToken: string | null = null;
let renewTimer: ReturnType<typeof setTimeout> | undefined;
let inflight: Promise<boolean> | null = null;
const listeners = new Set<() => void>();

// ---- cross-tab sync: signing in or out in one tab updates the others ----

type TabMessage = "signed-in" | "signed-out";
let channel: BroadcastChannel | null | undefined;

function tabChannel(): BroadcastChannel | null {
  if (channel !== undefined) return channel;
  if (typeof window === "undefined" || typeof BroadcastChannel === "undefined") {
    channel = null;
    return channel;
  }
  channel = new BroadcastChannel("eshbelia-auth");
  channel.onmessage = (event: MessageEvent<TabMessage>) => {
    if (event.data === "signed-out") clearSession("signed_out", false);
    if (event.data === "signed-in" && state.status !== "authenticated") void refreshSession();
  };
  return channel;
}

function emit(next: SessionState): void {
  state = next;
  for (const listener of listeners) listener();
}

export const sessionStore = {
  subscribe(listener: () => void): () => void {
    tabChannel();
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
  getSnapshot: (): SessionState => state,
  getServerSnapshot: (): SessionState => SERVER_STATE,
};

export function getAccessToken(): string | null {
  return accessToken;
}

export function applyTokens(response: TokenResponse, { announce = false } = {}): void {
  accessToken = response.access_token;
  clearTimeout(renewTimer);
  renewTimer = setTimeout(
    () => void refreshSession(),
    Math.max(MIN_RENEW_DELAY_MS, response.expires_in * 1000 - RENEW_BEFORE_EXPIRY_MS),
  );
  emit({ status: "authenticated", user: response.user, reason: null });
  if (announce) tabChannel()?.postMessage("signed-in" satisfies TabMessage);
}

export function updateUser(user: Me): void {
  if (state.status === "authenticated") emit({ ...state, user });
}

export function clearSession(reason: SignedOutReason, broadcast = true): void {
  accessToken = null;
  clearTimeout(renewTimer);
  emit({ status: "anonymous", user: null, reason });
  if (broadcast) tabChannel()?.postMessage("signed-out" satisfies TabMessage);
}

/**
 * Trade the refresh cookie for a new access token. Concurrent callers share one request,
 * so a burst of 401s triggers a single rotation.
 */
export function refreshSession(): Promise<boolean> {
  inflight ??= (async () => {
    try {
      const response = await fetch("/api/v1/auth/refresh", {
        method: "POST",
        headers: CSRF_HEADERS,
        credentials: "same-origin",
        cache: "no-store",
      });
      if (!response.ok) {
        // A user who was signed in and lost the session sees "session ended" on the login page.
        clearSession(state.status === "authenticated" ? "expired" : null, false);
        return false;
      }
      applyTokens((await response.json()) as TokenResponse);
      return true;
    } catch {
      // Network blip: keep a live session (the next request retries); a page that was still
      // loading falls through to the login screen, where the error is shown on submit.
      if (state.status === "loading") emit({ status: "anonymous", user: null, reason: null });
      return false;
    } finally {
      inflight = null;
    }
  })();
  return inflight;
}

export async function signOut(): Promise<void> {
  try {
    await fetch("/api/v1/auth/logout", {
      method: "POST",
      headers: CSRF_HEADERS,
      credentials: "same-origin",
    });
  } finally {
    clearSession("signed_out");
  }
}
