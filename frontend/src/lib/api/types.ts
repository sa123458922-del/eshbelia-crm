// Hand-written for Phase 0. From Phase 1 on, types come from `npm run gen:api` (schema.d.ts).

export type CheckStatus = "ok" | "fail";

export interface DependencyCheck {
  status: CheckStatus;
  latency_ms: number;
  error?: string | null;
}

export interface HealthReport {
  status: "ok" | "degraded";
  version: string;
  environment: string;
  time: string;
  checks: Record<string, DependencyCheck>;
}

export interface MetaInfo {
  name: string;
  version: string;
  default_locale: string;
  locales: string[];
  currency: string;
  timezone: string;
}
