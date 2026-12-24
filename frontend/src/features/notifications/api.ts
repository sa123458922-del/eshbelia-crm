"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale } from "next-intl";

import { apiFetch } from "@/lib/api/client";
import type {
  NotificationOut,
  NotificationPreference,
  NotificationPreferenceIn,
  NotificationSummary,
  Page,
  ReadAllOut,
} from "@/lib/api/types";

/**
 * Notifications have their own query root: business mutations refresh "crm", which never
 * changes your own bell (you're never told about your own actions). The bell polls instead.
 * Titles and bodies come rendered from the API in the interface language, so the locale is
 * part of every key.
 */
export const notificationKeys = {
  all: ["notifications"] as const,
  summary: ["notifications", "summary"] as const,
  list: (locale: string, filters: object) => ["notifications", "list", locale, filters] as const,
  preferences: (locale: string) => ["notifications", "preferences", locale] as const,
};

const POLL_MS = 30_000;

function useRefresh() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: notificationKeys.all });
}

export function useNotificationSummary() {
  return useQuery({
    queryKey: notificationKeys.summary,
    queryFn: ({ signal }) => apiFetch<NotificationSummary>("/v1/notifications/summary", { signal }),
    refetchInterval: POLL_MS,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
  });
}

export interface NotificationFilters {
  unread_only?: boolean;
  category?: string;
  page?: number;
  size?: number;
}

export function useNotifications(filters: NotificationFilters, { poll = false, enabled = true } = {}) {
  const locale = useLocale();
  return useQuery({
    queryKey: notificationKeys.list(locale, filters),
    queryFn: ({ signal }) =>
      apiFetch<Page<NotificationOut>>("/v1/notifications", {
        query: { ...filters, unread_only: filters.unread_only || undefined, lang: locale },
        signal,
      }),
    placeholderData: keepPreviousData,
    refetchInterval: poll ? POLL_MS : false,
    enabled,
  });
}

export function useMarkNotification() {
  const refresh = useRefresh();
  const locale = useLocale();
  return useMutation({
    mutationFn: ({ id, read }: { id: string; read: boolean }) =>
      apiFetch<NotificationOut>(`/v1/notifications/${id}/${read ? "read" : "unread"}`, {
        method: "POST",
        query: { lang: locale },
      }),
    onSettled: refresh,
  });
}

export function useReadAll() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (category?: string) =>
      apiFetch<ReadAllOut>("/v1/notifications/read-all", { method: "POST", query: { category } }),
    onSettled: refresh,
  });
}

export function useNotificationPreferences() {
  const locale = useLocale();
  return useQuery({
    queryKey: notificationKeys.preferences(locale),
    queryFn: ({ signal }) =>
      apiFetch<NotificationPreference[]>("/v1/notifications/preferences", {
        query: { lang: locale },
        signal,
      }),
  });
}

export function useSavePreferences() {
  const queryClient = useQueryClient();
  const locale = useLocale();
  const key = notificationKeys.preferences(locale);
  return useMutation({
    mutationFn: (items: NotificationPreferenceIn[]) =>
      apiFetch<NotificationPreference[]>("/v1/notifications/preferences", {
        method: "PUT",
        json: { items },
        query: { lang: locale },
      }),
    // A switch moves at once; a refusal puts it back.
    onMutate: async (items) => {
      await queryClient.cancelQueries({ queryKey: key });
      const before = queryClient.getQueryData<NotificationPreference[]>(key);
      const changed = new Map(items.map((item) => [item.kind, item]));
      queryClient.setQueryData<NotificationPreference[]>(key, (current) =>
        current?.map((pref) => {
          const item = changed.get(pref.kind);
          return item ? { ...pref, in_app: item.in_app, email: item.email } : pref;
        }),
      );
      return { before };
    },
    onError: (_error, _items, context) => {
      if (context?.before) queryClient.setQueryData(key, context.before);
    },
    onSuccess: (saved) => queryClient.setQueryData(key, saved),
  });
}
