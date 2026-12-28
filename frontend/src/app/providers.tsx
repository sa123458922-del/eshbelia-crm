"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useLocale } from "next-intl";
import { useEffect, useState, type ReactNode } from "react";
import { Toaster } from "sonner";

import { directionOf, type Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { refreshSession, sessionStore } from "@/lib/auth/session";
import { useDarkClass } from "@/lib/use-dark-class";

function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        refetchOnWindowFocus: false,
        // Don't retry client errors (validation, auth, not found); retry transient ones once.
        retry: (failureCount, error) =>
          !(error instanceof ApiError && error.status >= 400 && error.status < 500) &&
          failureCount < 1,
      },
    },
  });
}

/** On first load, trade the refresh cookie (if any) for an access token. */
function SessionBootstrap() {
  useEffect(() => {
    if (sessionStore.getSnapshot().status === "loading") void refreshSession();
  }, []);
  return null;
}

export function Providers({ children }: { children: ReactNode }) {
  const [queryClient] = useState(makeQueryClient);
  const locale = useLocale() as Locale;
  const dark = useDarkClass();

  // Signing out must not leave the previous user's data in the cache.
  useEffect(
    () =>
      sessionStore.subscribe(() => {
        if (sessionStore.getSnapshot().status === "anonymous") queryClient.clear();
      }),
    [queryClient],
  );

  return (
    <QueryClientProvider client={queryClient}>
      <SessionBootstrap />
      {children}
      <Toaster
        dir={directionOf(locale)}
        position={locale === "ar" ? "bottom-left" : "bottom-right"}
        theme={dark ? "dark" : "light"}
        richColors
        closeButton
        toastOptions={{ className: "font-sans" }}
      />
    </QueryClientProvider>
  );
}
