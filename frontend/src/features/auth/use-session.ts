"use client";

import { useCallback, useSyncExternalStore } from "react";

import type { Permission } from "@/lib/api/types";
import { sessionStore, type SessionState } from "@/lib/auth/session";

export function useSession(): SessionState {
  return useSyncExternalStore(
    sessionStore.subscribe,
    sessionStore.getSnapshot,
    sessionStore.getServerSnapshot,
  );
}

/** `can("users:manage")`: UI gating only; the API enforces every permission itself. */
export function useCan(): (permission: Permission) => boolean {
  const { user } = useSession();
  return useCallback(
    (permission: Permission) => user?.permissions.includes(permission) ?? false,
    [user],
  );
}
