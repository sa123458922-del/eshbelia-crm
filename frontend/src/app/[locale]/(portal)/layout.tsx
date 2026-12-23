import type { ReactNode } from "react";
import { Suspense } from "react";

import { PortalGate } from "@/features/portal/portal-gate";

// The broker portal: its own shell, for broker logins only.
export default function PortalLayout({ children }: { children: ReactNode }) {
  return (
    <Suspense>
      <PortalGate>{children}</PortalGate>
    </Suspense>
  );
}
