"use client";

import { useQuery } from "@tanstack/react-query";
import { Database, RefreshCw, Server, Zap } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import type { ComponentType, SVGProps } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import type { Locale } from "@/i18n/routing";
import { apiFetch } from "@/lib/api/client";
import type { HealthReport, MetaInfo } from "@/lib/api/types";

type CheckStatus = HealthReport["checks"][string]["status"];
import { formatDateTime, formatNumber } from "@/lib/format";

const REFRESH_MS = 15_000;

type Icon = ComponentType<SVGProps<SVGSVGElement>>;

const DEPENDENCIES: { key: "database" | "redis"; icon: Icon }[] = [
  { key: "database", icon: Database },
  { key: "redis", icon: Zap },
];

function StatusBadge({ status }: { status: CheckStatus | "unreachable" }) {
  const t = useTranslations("status");
  const variant = status === "ok" ? "success" : "destructive";
  return (
    <Badge variant={variant}>
      <span className="size-1.5 rounded-full bg-current" aria-hidden />
      {t(status)}
    </Badge>
  );
}

function Row({
  icon: IconComponent,
  label,
  status,
  latencyMs,
}: {
  icon: Icon;
  label: string;
  status: CheckStatus | "unreachable";
  latencyMs?: number;
}) {
  const t = useTranslations("status");
  const locale = useLocale() as Locale;
  return (
    <li className="flex items-center gap-3 py-3">
      <span className="grid size-9 place-items-center rounded-md bg-muted text-muted-foreground">
        <IconComponent className="size-4" aria-hidden />
      </span>
      <span className="flex-1 font-medium">{label}</span>
      {latencyMs !== undefined && (
        <span className="text-sm tabular-nums text-muted-foreground">
          {t("latency", { ms: formatNumber(latencyMs, locale, 1) })}
        </span>
      )}
      <StatusBadge status={status} />
    </li>
  );
}

export function SystemStatus() {
  const t = useTranslations("status");
  const locale = useLocale() as Locale;

  const health = useQuery({
    queryKey: ["health"],
    // 503 still carries a full report: treat it as data, not as a failure.
    queryFn: () => apiFetch<HealthReport>("/health", { acceptStatuses: [503] }),
    refetchInterval: REFRESH_MS,
  });
  const meta = useQuery({
    queryKey: ["meta"],
    queryFn: () => apiFetch<MetaInfo>("/v1/meta"),
    staleTime: Infinity,
  });

  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <Card className="lg:col-span-2">
        <CardHeader className="flex-row items-start justify-between gap-4 space-y-0">
          <div className="space-y-1.5">
            <CardTitle>{t("services")}</CardTitle>
            <CardDescription>
              {health.data
                ? t("lastChecked", { time: formatDateTime(health.data.time, locale) })
                : t("checking")}
            </CardDescription>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void health.refetch()}
            disabled={health.isFetching}
          >
            <RefreshCw className={health.isFetching ? "animate-spin" : undefined} aria-hidden />
            {t("refresh")}
          </Button>
        </CardHeader>
        <CardContent>
          {health.isPending ? (
            <div className="space-y-3" aria-busy>
              {[0, 1, 2].map((i) => (
                <Skeleton key={i} className="h-12 w-full" />
              ))}
            </div>
          ) : health.isError ? (
            <ul className="divide-y">
              <Row icon={Server} label={t("api")} status="unreachable" />
              <li className="pt-3 text-sm text-muted-foreground">{t("unreachableHint")}</li>
            </ul>
          ) : (
            <ul className="divide-y">
              <Row icon={Server} label={t("api")} status="ok" />
              {DEPENDENCIES.map(({ key, icon }) => {
                const check = health.data.checks[key];
                return (
                  <Row
                    key={key}
                    icon={icon}
                    label={t(`dependency.${key}`)}
                    status={check?.status ?? "fail"}
                    latencyMs={check?.latency_ms}
                  />
                );
              })}
            </ul>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t("environment")}</CardTitle>
          <CardDescription>{t("environmentHint")}</CardDescription>
        </CardHeader>
        <CardContent>
          {meta.data ? (
            <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
              <dt className="text-muted-foreground">{t("version")}</dt>
              <dd className="text-end font-medium tabular-nums">
                <bdi dir="ltr">{meta.data.version}</bdi>
              </dd>
              <dt className="text-muted-foreground">{t("mode")}</dt>
              <dd className="text-end font-medium">{health.data?.environment ?? "—"}</dd>
              <dt className="text-muted-foreground">{t("currency")}</dt>
              <dd className="text-end font-medium">{meta.data.currency}</dd>
              <dt className="text-muted-foreground">{t("timezone")}</dt>
              <dd className="text-end font-medium">
                <bdi dir="ltr">{meta.data.timezone}</bdi>
              </dd>
            </dl>
          ) : (
            <Skeleton className="h-28 w-full" />
          )}
        </CardContent>
      </Card>
    </div>
  );
}
