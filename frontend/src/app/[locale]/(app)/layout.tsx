import type { ReactNode } from "react";
import { Suspense } from "react";

import { AppGate } from "@/features/shell/app-gate";

// Pages render on the client behind the session gate; the server only ships the shell.
export default function AppLayout({ children }: { children: ReactNode }) {
  return (
    <Suspense>
      <AppGate>{children}</AppGate>
    </Suspense>
  );
}
