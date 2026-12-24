import {
  ArrowLeftRight,
  Ban,
  BadgeCheck,
  Banknote,
  CalendarRange,
  ClipboardList,
  Building2,
  Coins,
  Handshake,
  Percent,
  CalendarClock,
  ChartPie,
  HandCoins,
  TrendingUp,
  Columns3,
  Contact2,
  FileSignature,
  FileX2,
  Inbox,
  Webhook,
  LayoutDashboard,
  LayoutGrid,
  Landmark,
  Receipt,
  ScrollText,
  Users,
  UsersRound,
  type LucideIcon,
} from "lucide-react";

import type { Permission } from "@/lib/api/types";

export interface NavItem {
  href: string;
  /** Also the key of its home-page description, so every page gets one. */
  key: keyof IntlMessages["nav"] & keyof IntlMessages["home"]["descriptions"];
  icon: LucideIcon;
  /** Hidden unless the user has this permission (the API enforces it regardless). */
  permission?: Permission;
}

export interface NavSection {
  key: keyof IntlMessages["nav"];
  items: NavItem[];
}

// Broker users get the portal's own menu (portal/navigation).
export const NAVIGATION: NavSection[] = [
  {
    key: "sectionWork",
    items: [{ href: "/", key: "home", icon: LayoutDashboard }],
  },
  {
    key: "sectionSales",
    items: [
      { href: "/pipeline", key: "pipeline", icon: Columns3, permission: "leads:read" },
      { href: "/leads", key: "leads", icon: Inbox, permission: "leads:read" },
      { href: "/agenda", key: "agenda", icon: CalendarClock, permission: "leads:read" },
      { href: "/contacts", key: "contacts", icon: Contact2, permission: "contacts:read" },
      { href: "/reservations", key: "reservations", icon: Receipt, permission: "leads:read" },
      { href: "/contracts", key: "contracts", icon: FileSignature, permission: "contracts:read" },
      { href: "/approvals", key: "approvals", icon: BadgeCheck, permission: "contracts:read" },
      { href: "/transfers", key: "transfers", icon: ArrowLeftRight, permission: "contracts:read" },
      { href: "/cancellations", key: "cancellations", icon: FileX2, permission: "contracts:read" },
    ],
  },
  {
    key: "sectionFinance",
    items: [
      { href: "/collections", key: "collections", icon: ClipboardList, permission: "payments:read" },
      { href: "/payments", key: "payments", icon: Banknote, permission: "payments:read" },
      { href: "/payment-plans", key: "paymentPlans", icon: CalendarRange, permission: "contracts:read" },
    ],
  },
  {
    key: "sectionReports",
    items: [
      { href: "/reports/sales", key: "reportsSales", icon: TrendingUp, permission: "reports:read" },
      { href: "/reports/inventory", key: "reportsInventory", icon: ChartPie, permission: "reports:read" },
      { href: "/reports/collections", key: "reportsCollections", icon: HandCoins, permission: "reports:read" },
    ],
  },
  {
    key: "sectionBrokers",
    items: [
      { href: "/brokers", key: "brokers", icon: Handshake, permission: "brokers:read" },
      { href: "/commissions", key: "commissions", icon: Coins, permission: "brokers:read" },
      { href: "/commission-rules", key: "commissionRules", icon: Percent, permission: "brokers:read" },
    ],
  },
  {
    key: "sectionInventory",
    items: [
      { href: "/projects", key: "projects", icon: Building2, permission: "projects:read" },
      { href: "/units", key: "units", icon: LayoutGrid, permission: "projects:read" },
      { href: "/land-owners", key: "landOwners", icon: Landmark, permission: "owner_share:manage" },
    ],
  },
  {
    key: "sectionAdmin",
    items: [
      { href: "/users", key: "users", icon: Users, permission: "users:read" },
      { href: "/teams", key: "teams", icon: UsersRound, permission: "teams:read" },
      { href: "/lost-reasons", key: "lostReasons", icon: Ban, permission: "settings:manage" },
      { href: "/cancellation-reasons", key: "cancellationReasons", icon: FileX2, permission: "settings:manage" },
      { href: "/lead-capture", key: "leadCapture", icon: Webhook, permission: "integrations:manage" },
      { href: "/audit", key: "audit", icon: ScrollText, permission: "audit:read" },
    ],
  },
];

export function isActive(pathname: string, href: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}
