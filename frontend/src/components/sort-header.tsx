"use client";

import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import type { ReactNode } from "react";

import { TableHead } from "@/components/ui/table";
import { cn } from "@/lib/utils";

/** Column header that toggles ascending -> descending -> default for one sort field. */
export function SortHeader({
  field,
  sort,
  onSort,
  children,
  className,
}: {
  field: string;
  /** Current sort string, e.g. "-created_at". */
  sort: string;
  onSort: (sort: string | null) => void;
  children: ReactNode;
  className?: string;
}) {
  const direction = sort === field ? "ascending" : sort === `-${field}` ? "descending" : "none";
  const Icon = direction === "ascending" ? ArrowUp : direction === "descending" ? ArrowDown : ArrowUpDown;
  const next = direction === "none" ? field : direction === "ascending" ? `-${field}` : null;

  return (
    <TableHead aria-sort={direction} className={className}>
      <button
        type="button"
        onClick={() => onSort(next)}
        className={cn(
          "-mx-2 inline-flex h-8 items-center gap-1.5 rounded px-2 transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
          direction !== "none" && "text-foreground",
        )}
      >
        {children}
        <Icon className={cn("size-3.5", direction === "none" && "opacity-40")} aria-hidden />
      </button>
    </TableHead>
  );
}
