// API types. Everything below `components` is generated from the backend's OpenAPI schema
// by `make openapi` (npm run gen:api) into schema.d.ts: regenerate after changing the API.

import type { components } from "./schema";

type Schemas = components["schemas"];

export type HealthReport = Schemas["HealthReport"];
export type DependencyCheck = Schemas["DependencyCheck"];
export type MetaInfo = Schemas["MetaInfo"];

export type Me = Schemas["MeOut"];
export type TokenResponse = Schemas["TokenResponse"];
export type PasswordChange = Schemas["PasswordChange"];
export type ProfileUpdate = Schemas["ProfileUpdate"];

export type UserOut = Schemas["UserOut"];
export type UserSummary = Schemas["UserSummary"];
export type UserCreate = Schemas["UserCreate"];
export type UserUpdate = Schemas["UserUpdate"];

export type TeamOut = Schemas["TeamOut"];
export type TeamDetail = Schemas["TeamDetail"];
export type TeamCreate = Schemas["TeamCreate"];
export type TeamUpdate = Schemas["TeamUpdate"];

export type AuditLogOut = Schemas["AuditLogOut"];

export type Role = UserOut["role"];
export type Locale = UserOut["locale"];

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

/** Display order, most to least senior. Broker is external and listed last. */
export const ROLES = [
  "admin",
  "sales_director",
  "sales_manager",
  "sales_agent",
  "finance",
  "viewer",
  "broker",
] as const satisfies readonly Role[];

/** Roles that can sit in the round-robin lead pool (mirrors SALES_ROLES on the backend). */
export const SALES_ROLES: ReadonlySet<Role> = new Set([
  "sales_agent",
  "sales_manager",
  "sales_director",
]);

export type Permission =
  | "users:read"
  | "users:manage"
  | "teams:read"
  | "teams:manage"
  | "audit:read"
  | "settings:read"
  | "settings:manage"
  | (string & {});
