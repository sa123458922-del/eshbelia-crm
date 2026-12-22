import { getTranslations, setRequestLocale } from "next-intl/server";

import { LocaleSwitcher } from "@/components/locale-switcher";
import { SystemStatus } from "@/features/system/system-status";

export default async function HomePage({ params: { locale } }: { params: { locale: string } }) {
  setRequestLocale(locale);
  const t = await getTranslations("home");
  const app = await getTranslations("app");

  return (
    <div className="flex min-h-screen flex-col">
      <header className="border-b bg-card">
        <div className="container flex h-16 items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <span
              className="grid size-9 place-items-center rounded-md bg-primary text-lg font-bold text-primary-foreground"
              aria-hidden
            >
              {app("monogram")}
            </span>
            <div className="leading-tight">
              <p className="font-semibold">{app("name")}</p>
              <p className="text-xs text-muted-foreground">{app("tagline")}</p>
            </div>
          </div>
          <LocaleSwitcher />
        </div>
      </header>

      <main className="container flex-1 py-10">
        <div className="mb-8 max-w-2xl space-y-2">
          <h1 className="text-2xl font-semibold tracking-tight">{t("title")}</h1>
          <p className="text-muted-foreground">{t("description")}</p>
        </div>
        <SystemStatus />
      </main>
    </div>
  );
}
