import {
  Ban,
  Building2,
  CalendarClock,
  Columns3,
  Contact2,
  Inbox,
  Webhook,
  LayoutDashboard,
  LayoutGrid,
  Landmark,
  ScrollText,
  Users,
  UsersRound,
  type LucideIcon,
} from "lucide-react";

import type { Permission } from "@/lib/api/types";

export interface NavItem {
  href: string;
  key: keyof IntlMessages["nav"];
  icon: LucideIcon;
  /** Hidden unless the user has this permission (the API enforces it regardless). */
  permission?: Permission;
}

export interface NavSection {
  key: keyof IntlMessages["nav"];
  items: NavItem[];
}

// Later phases add Contracts, Finance, Brokers, Reports.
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
      { href: "/lead-capture", key: "leadCapture", icon: Webhook, permission: "integrations:manage" },
      { href: "/audit", key: "audit", icon: ScrollText, permission: "audit:read" },
    ],
  },
];

export function isActive(pathname: string, href: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}
