import { redirect } from "@/i18n/routing";

/** /reports opens the sales report. */
export default function Page({ params: { locale } }: { params: { locale: string } }) {
  redirect({ href: "/reports/sales", locale });
}
