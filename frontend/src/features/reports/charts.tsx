"use client";

/**
 * Small, dependency-free charts for the report pages. They follow the dataviz rules the
 * project uses: thin marks with a 4px rounded data-end, a 2px surface gap between touching
 * marks, recessive hairline grids, a legend for two or more series, text in text colours
 * only, a hover/focus tooltip on every mark, and every chart's numbers in a table view.
 * Layout follows the page direction, so Arabic charts read right to left.
 */

import { useTranslations } from "next-intl";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";

import { cn } from "@/lib/utils";

export const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)"] as const;

// ---------------------------------------------------------------- shared bits

export interface TooltipRow {
  label: string;
  value: string;
  color?: string;
}

interface TipState {
  x: number;
  y: number;
  title: string;
  rows: TooltipRow[];
}

/** One floating readout per chart, placed near the pointer (or the focused mark). */
function useTooltip() {
  const frame = useRef<HTMLDivElement>(null);
  const [tip, setTip] = useState<TipState | null>(null);
  const place = (target: Element, title: string, rows: TooltipRow[], clientX?: number, clientY?: number) => {
    const box = frame.current?.getBoundingClientRect();
    if (!box) return;
    const mark = target.getBoundingClientRect();
    const x = (clientX ?? mark.left + mark.width / 2) - box.left;
    const y = (clientY ?? mark.top) - box.top;
    setTip({ x, y, title, rows });
  };
  const handlers = (title: string, rows: TooltipRow[]) => ({
    onPointerMove: (e: React.PointerEvent) => place(e.currentTarget, title, rows, e.clientX, e.clientY),
    onPointerLeave: () => setTip(null),
    onFocus: (e: React.FocusEvent) => place(e.currentTarget, title, rows),
    onBlur: () => setTip(null),
  });
  const node = tip ? (
    <div
      role="tooltip"
      className="pointer-events-none absolute z-10 min-w-36 -translate-x-1/2 -translate-y-[calc(100%+12px)] rounded-md border bg-popover px-3 py-2 text-xs shadow-md"
      style={{ left: tip.x, top: tip.y }}
    >
      <p className="mb-1 text-muted-foreground">{tip.title}</p>
      <ul className="space-y-1">
        {tip.rows.map((row) => (
          <li key={row.label} className="flex items-center gap-2">
            {row.color ? <span className="h-0.5 w-3 shrink-0 rounded-full" style={{ background: row.color }} aria-hidden /> : null}
            <span className="font-semibold tabular-nums text-popover-foreground">{row.value}</span>
            <span className="text-muted-foreground">{row.label}</span>
          </li>
        ))}
      </ul>
    </div>
  ) : null;
  return { frame, handlers, node };
}

export function Legend({ items }: { items: { label: string; color: string }[] }) {
  return (
    <ul className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
      {items.map((item) => (
        <li key={item.label} className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-sm" style={{ background: item.color }} aria-hidden />
          {item.label}
        </li>
      ))}
    </ul>
  );
}

/** The chart's numbers as a plain table, behind a disclosure: never gated by hovering. */
export function TableView({
  caption,
  head,
  rows,
}: {
  caption: string;
  head: string[];
  rows: ReactNode[][];
}) {
  const t = useTranslations("reports");
  return (
    <details className="group text-sm">
      <summary className="cursor-pointer select-none text-xs font-medium text-muted-foreground hover:text-foreground">
        {t("showTable")}
      </summary>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">{caption}</caption>
          <thead>
            <tr className="border-b text-xs text-muted-foreground">
              {head.map((h, i) => (
                <th key={h} scope="col" className={cn("px-2 py-1.5 font-medium", i === 0 ? "text-start" : "text-end")}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((cells, r) => (
              <tr key={r} className="border-b last:border-0">
                {cells.map((cell, i) => (
                  <td key={i} className={cn("px-2 py-1.5", i === 0 ? "text-start" : "text-end tabular-nums")}>
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

/** A clean axis top: 1, 2, 2.5 or 5 × a power of ten, split into four steps. */
export function niceScale(max: number): number[] {
  if (max <= 0) return [0, 1];
  const raw = max / 4;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw) ?? 10 * power;
  return Array.from({ length: 5 }, (_, i) => i * step);
}

// ---------------------------------------------------------------- grouped columns

export interface ColumnSeries {
  label: string;
  color: string;
  values: number[];
}

/**
 * Columns grouped by category (months). One hover/focus target per group, whose tooltip
 * lists every series there. Values are always ≥ 0.
 */
export function ColumnChart({
  categories,
  series,
  formatValue,
  formatAxis,
  label,
  height = 200,
}: {
  categories: string[];
  series: ColumnSeries[];
  formatValue: (n: number) => string;
  formatAxis: (n: number) => string;
  label: string;
  height?: number;
}) {
  const { frame, handlers, node } = useTooltip();
  const max = Math.max(0, ...series.flatMap((s) => s.values));
  const ticks = niceScale(max);
  const top = ticks[ticks.length - 1] ?? 1;
  // As many month labels as fit (about 64px each, six at most), always including the last.
  const plot = useRef<HTMLDivElement>(null);
  const [plotWidth, setPlotWidth] = useState(0);
  useEffect(() => {
    const node = plot.current;
    if (!node) return;
    const observer = new ResizeObserver(([entry]) => setPlotWidth(entry?.contentRect.width ?? 0));
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  const fit = plotWidth ? Math.max(2, Math.min(6, Math.floor(plotWidth / 64))) : 6;
  const every = Math.ceil(categories.length / fit);
  const bar = Math.max(6, Math.min(24, Math.floor(240 / (categories.length * series.length))));
  return (
    <div className="space-y-2">
      {series.length > 1 ? <Legend items={series.map((s) => ({ label: s.label, color: s.color }))} /> : null}
      <div ref={frame} className="relative flex gap-2 pt-4" role="group" aria-label={label}>
        {node}
        {/* value axis */}
        <div className="relative w-12 shrink-0 text-[11px] text-muted-foreground" style={{ height }} aria-hidden>
          {ticks.map((tick) => (
            <span key={tick} className="absolute end-0 -translate-y-1/2 tabular-nums" style={{ bottom: `${(tick / top) * 100}%` }}>
              {formatAxis(tick)}
            </span>
          ))}
        </div>
        <div ref={plot} className="min-w-0 flex-1">
          <div className="relative" style={{ height }}>
            {ticks.map((tick) => (
              <div key={tick} className="absolute inset-x-0 border-t border-border/70" style={{ bottom: `${(tick / top) * 100}%` }} aria-hidden />
            ))}
            <div className="absolute inset-0 flex items-end">
              {categories.map((category, c) => {
                const rows = series.map((s) => ({ label: s.label, value: formatValue(s.values[c] ?? 0), color: s.color }));
                return (
                  <div
                    key={category}
                    tabIndex={0}
                    aria-label={`${category}: ${rows.map((r) => `${r.label} ${r.value}`).join("، ")}`}
                    className="group flex h-full flex-1 items-end justify-center gap-0.5 rounded-sm outline-none hover:bg-muted/50 focus-visible:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring"
                    {...handlers(category, rows)}
                  >
                    {series.map((s) => {
                      const value = s.values[c] ?? 0;
                      return (
                        <span
                          key={s.label}
                          className="rounded-t transition-[filter] group-hover:brightness-110"
                          style={{ width: bar, height: value > 0 ? `max(2px, ${(value / top) * 100}%)` : 0, background: s.color }}
                        />
                      );
                    })}
                  </div>
                );
              })}
            </div>
          </div>
          {/* Centred under their column and never clipped. */}
          <div className="mt-1.5 flex h-4 text-[11px] text-muted-foreground" aria-hidden>
            {categories.map((category, i) => (
              <span key={category} className="relative flex-1">
                {(categories.length - 1 - i) % every === 0 ? (
                  <span className="absolute start-1/2 top-0 -translate-x-1/2 whitespace-nowrap rtl:translate-x-1/2">{category}</span>
                ) : null}
              </span>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- horizontal bars

export interface BarRow {
  key: string;
  label: string;
  value: number;
  /** The one number printed at the bar's tip. */
  display: string;
  /** Extra lines for the tooltip only. */
  details?: TooltipRow[];
}

/** One series of horizontal bars with the value at each tip (funnel, sources, aging). */
export function BarList({ rows, label, color = SERIES[0] }: { rows: BarRow[]; label: string; color?: string }) {
  const { frame, handlers, node } = useTooltip();
  const max = Math.max(0, ...rows.map((r) => r.value));
  return (
    <div ref={frame} className="relative" role="group" aria-label={label}>
      {node}
      <ul className="space-y-1">
        {rows.map((row) => (
          <li
            key={row.key}
            tabIndex={0}
            aria-label={`${row.label}: ${row.display}`}
            className="grid grid-cols-[minmax(6rem,9rem)_1fr] items-center gap-3 rounded-sm px-1 py-1 outline-none hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring"
            {...handlers(row.label, [{ label, value: row.display, color }, ...(row.details ?? [])])}
          >
            <span className="truncate text-sm">{row.label}</span>
            <span className="flex min-w-0 items-center gap-2">
              <span
                className="h-4 shrink-0 rounded-e"
                style={{ width: max > 0 && row.value > 0 ? `max(3px, calc((100% - 5.5rem) * ${row.value / max}))` : 0, background: color }}
              />
              <span className="shrink-0 text-xs font-medium tabular-nums text-foreground">{row.display}</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

// ---------------------------------------------------------------- stacked bar

export interface Segment {
  label: string;
  value: number;
  color: string;
}

/** One 100% bar split into parts, with a 2px surface gap between them. */
export function StackedBar({ title, segments, formatValue }: { title: string; segments: Segment[]; formatValue: (n: number) => string }) {
  const { frame, handlers, node } = useTooltip();
  const id = useId();
  const total = segments.reduce((sum, s) => sum + s.value, 0);
  return (
    <div ref={frame} className="relative space-y-1.5">
      {node}
      <div className="flex items-baseline justify-between gap-3 text-sm">
        <span id={id} className="font-medium">{title}</span>
        <span className="text-xs tabular-nums text-muted-foreground">{formatValue(total)}</span>
      </div>
      <div className="flex h-4 gap-0.5" role="group" aria-labelledby={id}>
        {segments
          .filter((s) => s.value > 0)
          .map((s, i, shown) => (
            <span
              key={s.label}
              tabIndex={0}
              aria-label={`${s.label}: ${formatValue(s.value)}`}
              className={cn(
                "h-full outline-none transition-[filter] hover:brightness-110 focus-visible:ring-2 focus-visible:ring-ring",
                i === 0 && "rounded-s",
                i === shown.length - 1 && "rounded-e",
              )}
              style={{ flexGrow: s.value, flexBasis: 0, minWidth: 3, background: s.color }}
              {...handlers(title, [{ label: s.label, value: `${formatValue(s.value)} (${Math.round((s.value / total) * 100)}%)`, color: s.color }])}
            />
          ))}
        {total === 0 ? <span className="h-full flex-1 rounded bg-muted" /> : null}
      </div>
    </div>
  );
}
