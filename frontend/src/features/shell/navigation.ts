import { LayoutDashboard, ScrollText, Users, UsersRound, type LucideIcon } from "lucide-react";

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

// Later phases add Inventory, Leads, Pipeline, Contracts, Finance, Brokers, Reports.
export const NAVIGATION: NavSection[] = [
  {
    key: "sectionWork",
    items: [{ href: "/", key: "home", icon: LayoutDashboard }],
  },
  {
    key: "sectionAdmin",
    items: [
      { href: "/users", key: "users", icon: Users, permission: "users:read" },
      { href: "/teams", key: "teams", icon: UsersRound, permission: "teams:read" },
      { href: "/audit", key: "audit", icon: ScrollText, permission: "audit:read" },
    ],
  },
];

export function isActive(pathname: string, href: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}
