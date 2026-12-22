"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import { usePathname, useRouter } from "@/i18n/routing";

/**
 * List filters, sort and page live in the URL: shareable links, and Back undoes a filter.
 * Changing any filter returns to page 1.
 */
export function useListParams<K extends string>(keys: readonly K[]) {
  const searchParams = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();

  const values = useMemo(() => {
    const out = {} as Record<K, string>;
    for (const key of keys) out[key] = searchParams.get(key) ?? "";
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keys is a static list
  }, [searchParams]);

  const page = Math.max(1, Number(searchParams.get("page")) || 1);

  const update = useCallback(
    (changes: Partial<Record<K | "page", string | number | null>>) => {
      const next = new URLSearchParams(searchParams.toString());
      if (!("page" in changes)) next.delete("page");
      for (const [key, value] of Object.entries(changes)) {
        if (value === null || value === "" || value === undefined || (key === "page" && value === 1)) {
          next.delete(key);
        } else {
          next.set(key, String(value));
        }
      }
      const qs = next.toString();
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
    },
    [pathname, router, searchParams],
  );

  const clear = useCallback(() => router.replace(pathname, { scroll: false }), [pathname, router]);
  const active = keys.some((key) => key !== "sort" && values[key] !== "");

  return { values, page, update, clear, active };
}

/** A text box value that settles `delay` ms after the user stops typing. */
export function useDebouncedValue<T>(value: T, delay = 300): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setSettled(value), delay);
    return () => clearTimeout(id);
  }, [value, delay]);
  return settled;
}
