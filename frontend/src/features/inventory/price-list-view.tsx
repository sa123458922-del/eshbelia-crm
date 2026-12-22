"use client";

import { AlertTriangle, ArrowLeft, ArrowRight, Calculator, CheckCircle2, Search, Trash2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useState, type KeyboardEvent } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { ErrorState } from "@/components/page";
import { SubmitButton } from "@/components/submit-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { CheckboxField, Field } from "@/components/ui/field";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useCan } from "@/features/auth/use-session";
import { useDeletePriceList, usePriceList, usePriceListAction, useProject, useSetPrice, useUpdatePriceList } from "@/features/inventory/api";
import { PriceListStatusBadge } from "@/features/inventory/price-lists-tab";
import { formatArea } from "@/features/inventory/status";
import { UnitStatusBadge } from "@/features/inventory/unit-drawer";
import { localName } from "@/features/shell/app-shell";
import { Link, useRouter, type Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import { FINISHINGS, UNIT_TYPES, UNIT_VIEWS, type PriceListDetail, type PriceListItemOut, type PricingRulesInput } from "@/lib/api/types";
import { formatEGP, formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";

const ROUND_TO = [1, 10, 50, 100, 500, 1000, 5000, 10000] as const;
type RuleValues = Record<string, string>;

function rulesToValues(rules: PriceListDetail["rules"]): RuleValues {
  const out: RuleValues = {
    base: rules ? String(Number(rules.base_price_per_m2)) : "",
    outdoor: rules ? String(Number(rules.outdoor_price_per_m2)) : "0",
    round_to: String(rules?.round_to ?? 1000),
    roof: rules ? String(Number(rules.roof_adjustment)) : "0",
  };
  for (const [level, v] of Object.entries(rules?.floor_adjustments ?? {})) out[`floor:${level}`] = String(Number(v));
  for (const [k, v] of Object.entries(rules?.view_adjustments ?? {})) out[`view:${k}`] = String(Number(v));
  for (const [k, v] of Object.entries(rules?.type_adjustments ?? {})) out[`type:${k}`] = String(Number(v));
  for (const [k, v] of Object.entries(rules?.finishing_adjustments ?? {})) out[`finishing:${k}`] = String(Number(v));
  return out;
}

function valuesToRules(v: RuleValues): PricingRulesInput {
  const pick = (prefix: string) =>
    Object.fromEntries(
      Object.entries(v)
        .filter(([key, value]) => key.startsWith(`${prefix}:`) && value.trim() !== "" && Number(value) !== 0)
        .map(([key, value]) => [key.slice(prefix.length + 1), value.trim()]),
    );
  return {
    base_price_per_m2: (v.base ?? "").trim(),
    outdoor_price_per_m2: (v.outdoor ?? "").trim() || "0",
    round_to: Number(v.round_to ?? 1000) as PricingRulesInput["round_to"],
    roof_adjustment: (v.roof ?? "").trim() || "0",
    floor_adjustments: pick("floor"),
    view_adjustments: pick("view"),
    type_adjustments: pick("type"),
    finishing_adjustments: pick("finishing"),
  };
}

export function PriceListView({ listId }: { listId: string }) {
  const t = useTranslations("inventory");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const router = useRouter();
  const can = useCan();
  const query = usePriceList(listId);
  const list = query.data;
  const project = useProject(list?.project_id ?? "");
  const action = usePriceListAction();
  const remove = useDeletePriceList();
  const [confirm, setConfirm] = useState<"activate" | "delete" | null>(null);
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;
  const editable = list?.status === "draft" && can("prices:manage");

  if (query.isError) return <Card><ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} /></Card>;
  if (!list) return <Skeleton className="h-96 w-full" />;

  const run = async () => {
    try {
      if (confirm === "activate") {
        await action.mutateAsync({ id: list.id, action: "activate", version: list.version });
        toast.success(t("editor.activated", { number: list.number }));
      } else if (confirm === "delete") {
        await remove.mutateAsync(list.id);
        toast.success(t("editor.deleted", { number: list.number }));
        router.push(`/projects/${list.project_id}?tab=prices`);
      }
    } catch (error) {
      toast.error(errorText(error));
    }
    setConfirm(null);
  };

  return (
    <>
      <Link href={`/projects/${list.project_id}?tab=prices`} className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
        <Back className="size-4" aria-hidden />
        {project.data ? localName(project.data, locale) : t("projects.title")}
      </Link>
      <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-2xl font-semibold tracking-tight">{t("priceLists.name", { number: list.number, name: list.name })}</h1>
            <PriceListStatusBadge status={list.status} />
          </div>
          <p className="text-sm text-muted-foreground">
            {list.status === "draft"
              ? t("editor.draftHint")
              : list.effective_to
                ? t("priceLists.range", { from: list.effective_from ?? "", to: list.effective_to })
                : t("priceLists.since", { from: list.effective_from ?? "" })}
          </p>
        </div>
        {editable ? (
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => setConfirm("activate")} disabled={list.missing_count > 0 || list.item_count === 0}>
              <CheckCircle2 aria-hidden />
              {t("editor.activate")}
            </Button>
            <Button variant="ghost" className="text-destructive hover:text-destructive" onClick={() => setConfirm("delete")}>
              <Trash2 aria-hidden />
              {t("editor.delete")}
            </Button>
          </div>
        ) : null}
      </div>

      {editable && list.missing_count > 0 ? (
        <div role="status" className="mb-4 flex items-start gap-3 rounded-lg border border-warning/40 bg-warning/10 p-4 text-sm">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
          <p>{t("editor.missing", { count: list.missing_count, n: formatNumber(list.missing_count, locale) })}</p>
        </div>
      ) : null}

      <div className="grid gap-4 xl:grid-cols-[22rem_minmax(0,1fr)]">
        <RulesPanel list={list} editable={editable} />
        <ItemsTable list={list} editable={editable} />
      </div>

      <ConfirmDialog
        open={confirm !== null}
        onOpenChange={(open) => !open && setConfirm(null)}
        title={confirm === "activate" ? t("editor.activateTitle", { number: list.number }) : t("editor.deleteTitle", { number: list.number })}
        description={confirm === "activate" ? t("editor.activateDescription", { n: formatNumber(list.item_count, locale) }) : t("editor.deleteDescription")}
        confirmLabel={confirm === "activate" ? t("editor.activateConfirm") : t("editor.deleteConfirm")}
        pending={action.isPending || remove.isPending}
        onConfirm={() => void run()}
      />
    </>
  );
}

// ---------------- rules ----------------

function RulesPanel({ list, editable }: { list: PriceListDetail; editable: boolean }) {
  const t = useTranslations("inventory");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const update = useUpdatePriceList();
  const action = usePriceListAction();
  const [values, setValues] = useState<RuleValues>(() => rulesToValues(list.rules));
  const [dirty, setDirty] = useState(false);
  const [keepManual, setKeepManual] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!dirty) setValues(rulesToValues(list.rules));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- refresh from the server unless editing
  }, [list.rules]);

  const levels = useMemo(() => [...new Set(list.items.filter((i) => !i.floor_is_roof).map((i) => i.floor_level))].sort((a, b) => a - b), [list.items]);
  const hasRoof = list.items.some((i) => i.floor_is_roof);
  const set = (key: string, value: string) => {
    setValues((v) => ({ ...v, [key]: value }));
    setDirty(true);
    setError(null);
  };
  const levelName = (l: number) => (l === 0 ? t("structure.ground") : l < 0 ? t("structure.basementN", { n: -l }) : t("structure.floorN", { n: formatNumber(l, locale) }));

  const invalid = Object.entries(values).some(([, v]) => v.trim() !== "" && !Number.isFinite(Number(v)));
  const busy = update.isPending || action.isPending;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!(Number(values.base) > 0)) {
      setError(t("validation.basePrice"));
      return;
    }
    if (invalid) {
      setError(t("validation.numbers"));
      return;
    }
    try {
      let version = list.version;
      if (dirty || !list.rules) {
        const saved = await update.mutateAsync({ id: list.id, data: { version, rules: valuesToRules(values) } });
        version = saved.version;
        setDirty(false);
      }
      const result = (await action.mutateAsync({ id: list.id, action: "generate", version, keepManual })) as PriceListDetail;
      toast.success(t("editor.generated", { n: formatNumber(result.item_count, locale) }));
    } catch (err) {
      if (err instanceof ApiError && err.code === "PRICE_NOT_POSITIVE") {
        const codes = (err.problem.unit_codes as string[] | undefined) ?? [];
        setError(`${errorText(err)} ${codes.slice(0, 5).join("، ")}`);
        return;
      }
      setError(errorText(err));
    }
  };

  const numberInput = (key: string, label: string) => (
    <Field key={key} label={label}>
      {(c) => <Input {...c} value={values[key] ?? ""} onChange={(e) => set(key, e.target.value)} disabled={!editable} inputMode="decimal" dir="ltr" className="text-start tabular-nums" placeholder="0" />}
    </Field>
  );

  return (
    <Card className="h-fit p-4">
      <form onSubmit={(e) => void submit(e)} noValidate className="space-y-5">
        <div className="space-y-1">
          <h2 className="font-semibold">{t("editor.rules")}</h2>
          <p className="text-sm text-muted-foreground">{t("editor.rulesHint")}</p>
        </div>
        {error ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{error}</p> : null}
        <div className="grid grid-cols-2 gap-3">
          {numberInput("base", t("rules.base"))}
          {numberInput("outdoor", t("rules.outdoor"))}
          <Field label={t("rules.roundTo")} className="col-span-2">
            {(c) => (
              <Select {...c} value={values.round_to} onChange={(e) => set("round_to", e.target.value)} disabled={!editable}>
                {ROUND_TO.map((n) => <option key={n} value={n}>{formatEGP(n, locale)}</option>)}
              </Select>
            )}
          </Field>
        </div>
        <fieldset className="space-y-3">
          <legend className="mb-1 text-sm font-medium">{t("rules.floors")}</legend>
          <div className="grid grid-cols-2 gap-3">
            {levels.map((l) => numberInput(`floor:${l}`, levelName(l)))}
            {hasRoof ? numberInput("roof", t("structure.roof")) : null}
          </div>
        </fieldset>
        <fieldset className="space-y-3">
          <legend className="mb-1 text-sm font-medium">{t("rules.views")}</legend>
          <div className="grid grid-cols-2 gap-3">{UNIT_VIEWS.map((v) => numberInput(`view:${v}`, t(`unitView.${v}`)))}</div>
        </fieldset>
        <fieldset className="space-y-3">
          <legend className="mb-1 text-sm font-medium">{t("rules.types")}</legend>
          <div className="grid grid-cols-2 gap-3">{UNIT_TYPES.map((v) => numberInput(`type:${v}`, t(`unitType.${v}`)))}</div>
        </fieldset>
        <fieldset className="space-y-3">
          <legend className="mb-1 text-sm font-medium">{t("rules.finishings")}</legend>
          <div className="grid grid-cols-2 gap-3">{FINISHINGS.map((v) => numberInput(`finishing:${v}`, t(`finishing.${v}`)))}</div>
        </fieldset>
        {editable ? (
          <div className="space-y-3 border-t pt-4">
            <CheckboxField checked={keepManual} onChange={(e) => setKeepManual(e.target.checked)} label={t("editor.keepManual")} hint={t("editor.keepManualHint")} />
            <SubmitButton pending={busy} className="w-full">
              <Calculator aria-hidden />
              {dirty || !list.rules ? t("editor.saveAndGenerate") : t("editor.generate")}
            </SubmitButton>
          </div>
        ) : null}
      </form>
    </Card>
  );
}

// ---------------- items ----------------

function ItemsTable({ list, editable }: { list: PriceListDetail; editable: boolean }) {
  const t = useTranslations("inventory");
  const locale = useLocale() as Locale;
  const [q, setQ] = useState("");
  const [building, setBuilding] = useState("");
  const buildings = useMemo(() => [...new Set(list.items.map((i) => i.building_code))], [list.items]);
  const rows = list.items.filter((i) => (!building || i.building_code === building) && (!q || i.unit_code.toLowerCase().includes(q.trim().toLowerCase())));
  const total = rows.reduce((sum, i) => sum + Number(i.total_price ?? 0), 0);

  return (
    <Card className="min-w-0 overflow-hidden">
      <div className="flex flex-wrap items-center gap-3 border-b p-4">
        <div className="relative w-full max-w-xs">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <Input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("editor.searchUnit")} aria-label={t("editor.searchUnit")} className="ps-9" dir="ltr" />
        </div>
        <Select value={building} onChange={(e) => setBuilding(e.target.value)} aria-label={t("fields.building")} className="w-40">
          <option value="">{t("editor.allBuildings")}</option>
          {buildings.map((b) => <option key={b} value={b}>{t("grid.building", { code: b })}</option>)}
        </Select>
        <p className="ms-auto text-sm text-muted-foreground tabular-nums">
          {t("editor.totalValue", { n: formatNumber(rows.length, locale), total: formatEGP(total, locale) })}
        </p>
      </div>
      <div className="overflow-x-auto">
        <Table>
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead>{t("fields.unit")}</TableHead>
              <TableHead>{t("fields.unitType")}</TableHead>
              <TableHead className="text-end">{t("fields.area")}</TableHead>
              <TableHead className="text-end">{t("fields.pricePerM2")}</TableHead>
              <TableHead className="text-end">{t("fields.totalPrice")}</TableHead>
              <TableHead className="text-end">{t("editor.change")}</TableHead>
              <TableHead>{t("fields.status")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((item) => <ItemRow key={item.unit_id} item={item} listId={list.id} editable={editable && item.unit_status === "available"} showChange={list.status === "draft"} />)}
          </TableBody>
        </Table>
      </div>
    </Card>
  );
}

function ItemRow({ item, listId, editable, showChange }: { item: PriceListItemOut; listId: string; editable: boolean; showChange: boolean }) {
  const t = useTranslations("inventory");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const setPrice = useSetPrice(listId);
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);

  const start = () => {
    setValue(item.total_price ? String(Number(item.total_price)) : "");
    setError(null);
    setEditing(true);
  };
  const save = async () => {
    const clean = value.replace(/[,\s]/g, "");
    if (!(Number(clean) > 0)) {
      setError(t("validation.positive"));
      return;
    }
    try {
      await setPrice.mutateAsync({ unitId: item.unit_id, total: clean });
      setEditing(false);
    } catch (err) {
      setError(errorText(err));
    }
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") {
      e.preventDefault();
      void save();
    } else if (e.key === "Escape") {
      e.preventDefault();
      setEditing(false);
    }
  };

  const change = item.total_price && item.current_total_price ? (Number(item.total_price) / Number(item.current_total_price) - 1) * 100 : null;

  return (
    <TableRow className={cn(item.total_price === null && "bg-warning/5")}>
      <TableCell>
        <span className="font-medium" dir="ltr">{item.unit_code}</span>
        <span className="block text-xs text-muted-foreground">
          {item.floor_is_roof ? t("structure.roof") : item.floor_level === 0 ? t("structure.ground") : t("structure.floorN", { n: formatNumber(item.floor_level, locale) })}
        </span>
      </TableCell>
      <TableCell>
        {t(`unitType.${item.unit_type}`)}
        {item.view ? <span className="block text-xs text-muted-foreground">{t(`unitView.${item.view}`)}</span> : null}
      </TableCell>
      <TableCell className="text-end tabular-nums">
        {formatArea(item.area_m2, locale)}
        {Number(item.outdoor_area_m2) > 0 ? <span className="block text-xs text-muted-foreground">+ {formatArea(item.outdoor_area_m2, locale)}</span> : null}
      </TableCell>
      <TableCell className="text-end tabular-nums">{item.price_per_m2 ? formatNumber(Number(item.price_per_m2), locale) : "—"}</TableCell>
      <TableCell className="text-end">
        {editing ? (
          <div className="ms-auto w-40 space-y-1">
            <Input
              autoFocus
              value={value}
              onChange={(e) => setValue(e.target.value)}
              onKeyDown={onKey}
              onBlur={() => !setPrice.isPending && setEditing(false)}
              aria-label={t("editor.priceFor", { code: item.unit_code })}
              aria-invalid={Boolean(error)}
              inputMode="decimal"
              dir="ltr"
              className="h-9 text-end tabular-nums"
              disabled={setPrice.isPending}
            />
            {error ? <p className="text-start text-xs text-destructive" role="alert">{error}</p> : null}
          </div>
        ) : editable ? (
          <button type="button" onClick={start} className="rounded px-1.5 py-0.5 font-medium tabular-nums underline decoration-dotted underline-offset-4 hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" aria-label={t("editor.editPrice", { code: item.unit_code })}>
            {item.total_price ? formatEGP(item.total_price, locale) : t("editor.setPrice")}
          </button>
        ) : (
          <span className="font-medium tabular-nums">{item.total_price ? formatEGP(item.total_price, locale) : "—"}</span>
        )}
        {item.is_manual ? <Badge variant="outline" className="ms-2">{t("editor.manual")}</Badge> : null}
      </TableCell>
      <TableCell className="text-end tabular-nums">
        {showChange && change !== null && Math.abs(change) >= 0.05 ? (
          <span className={change > 0 ? "text-success" : "text-destructive"}>
            {change > 0 ? "+" : ""}
            {formatNumber(change, locale, 1)}%
          </span>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </TableCell>
      <TableCell><UnitStatusBadge status={item.unit_status} /></TableCell>
    </TableRow>
  );
}
