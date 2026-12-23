"use client";

import { Download, ExternalLink, FileText, Image as ImageIcon, Loader2, Paperclip, Trash2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useRef, useState, type ReactNode } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Select, inputClassName } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import {
  openDocument,
  useDeleteDocument,
  useDocuments,
  useUploadDocument,
  type DocumentOwner,
} from "@/features/sales/api";
import type { Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import {
  DOCUMENT_KINDS,
  type ApprovalStatus,
  type ContractStatus,
  type DocumentKind,
  type DocumentOut,
  type HoldStatus,
  type ReservationStatus,
} from "@/lib/api/types";
import { formatDateTime, formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";

// ---------------- statuses ----------------

export const TONE = {
  info: "bg-sky-100 text-sky-900 dark:bg-sky-900/50 dark:text-sky-100",
  warn: "bg-amber-100 text-amber-900 dark:bg-amber-900/50 dark:text-amber-100",
  good: "bg-emerald-100 text-emerald-900 dark:bg-emerald-900/50 dark:text-emerald-100",
  done: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200",
  bad: "bg-red-100 text-red-900 dark:bg-red-900/50 dark:text-red-100",
} as const;

const HOLD_TONE: Record<HoldStatus, keyof typeof TONE> = {
  active: "warn",
  released: "done",
  expired: "done",
  converted: "good",
};
const RESERVATION_TONE: Record<ReservationStatus, keyof typeof TONE> = {
  active: "info",
  converted: "good",
  cancelled: "bad",
  expired: "done",
};
const CONTRACT_TONE: Record<ContractStatus, keyof typeof TONE> = {
  draft: "info",
  pending_approval: "warn",
  signed: "good",
  cancellation_pending: "warn",
  cancelled: "bad",
};
const APPROVAL_TONE: Record<ApprovalStatus, keyof typeof TONE> = {
  pending: "warn",
  approved: "good",
  rejected: "bad",
  withdrawn: "done",
};

export function Pill({ tone, children }: { tone: keyof typeof TONE; children: ReactNode }) {
  return (
    <span className={cn("inline-flex whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium", TONE[tone])}>
      {children}
    </span>
  );
}

export function HoldBadge({ status }: { status: HoldStatus }) {
  const t = useTranslations("sales.holdStatus");
  return <Pill tone={HOLD_TONE[status]}>{t(status)}</Pill>;
}

export function ReservationBadge({ status }: { status: ReservationStatus }) {
  const t = useTranslations("sales.reservationStatus");
  return <Pill tone={RESERVATION_TONE[status]}>{t(status)}</Pill>;
}

export function ContractBadge({ status }: { status: ContractStatus }) {
  const t = useTranslations("sales.contractStatus");
  return <Pill tone={CONTRACT_TONE[status]}>{t(status)}</Pill>;
}

export function ApprovalBadge({ status }: { status: ApprovalStatus }) {
  const t = useTranslations("sales.approvalStatus");
  return <Pill tone={APPROVAL_TONE[status]}>{t(status)}</Pill>;
}

// ---------------- small pieces ----------------

export function Fact({ label, children, strong }: { label: ReactNode; children: ReactNode; strong?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className={cn("text-end tabular-nums", strong ? "text-base font-semibold" : "font-medium")}>{children}</dd>
    </div>
  );
}

export const DASH = <span className="text-muted-foreground">—</span>;

/** "2.5%" with Western digits, trailing zeros dropped. */
export function formatPct(value: string | number, locale: Locale): string {
  return `${formatNumber(Number(value), locale, 2)}%`;
}

/** "in 2 days" / "3 hours ago", rounded to the largest sensible unit. */
export function relativeTime(iso: string, locale: Locale, now = Date.now()): string {
  const seconds = (new Date(iso).getTime() - now) / 1000;
  const rtf = new Intl.RelativeTimeFormat(locale === "ar" ? "ar-EG-u-nu-latn" : "en", { numeric: "auto" });
  const abs = Math.abs(seconds);
  if (abs < 3600) return rtf.format(Math.round(seconds / 60), "minute");
  if (abs < 86400) return rtf.format(Math.round(seconds / 3600), "hour");
  return rtf.format(Math.round(seconds / 86400), "day");
}

/** Typed money ("1,200,000" or Arabic digits) -> "1200000"; "" when empty. */
export function moneyValue(raw: string): string {
  const western = raw.replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)));
  return western.replace(/[,\s٬]/g, "").trim();
}

export function isMoney(raw: string, { allowZero = true } = {}): boolean {
  const v = moneyValue(raw);
  if (!/^\d+(\.\d{1,2})?$/.test(v)) return false;
  return allowZero ? true : Number(v) > 0;
}

// ---------------- a reason (release, cancel, void) ----------------

export function ReasonDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel,
  label,
  required,
  destructive,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: ReactNode;
  description: ReactNode;
  confirmLabel: ReactNode;
  /** The text box's label; "Reason" by default. */
  label?: ReactNode;
  required?: boolean;
  destructive?: boolean;
  onConfirm: (reason: string) => Promise<void>;
}) {
  const t = useTranslations("sales");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (required && !reason.trim()) {
      setError(t("validation.reason"));
      return;
    }
    setPending(true);
    try {
      await onConfirm(reason.trim());
      setReason("");
      onOpenChange(false);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setPending(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !pending && onOpenChange(next)}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          <Field label={label ?? t("fields.reason")} optional={required ? undefined : common("optional")} error={error ?? undefined}>
            {(c) => (
              <textarea
                {...c}
                value={reason}
                onChange={(e) => { setReason(e.target.value); setError(null); }}
                rows={3}
                maxLength={300}
                className={cn(inputClassName, "h-auto py-2")}
              />
            )}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={pending}>
              {common("cancel")}
            </Button>
            <SubmitButton pending={pending} variant={destructive ? "destructive" : "default"}>
              {confirmLabel}
            </SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------- documents ----------------

const ACCEPT = "application/pdf,image/jpeg,image/png,image/webp";
const MAX_MB = 20;

function formatSize(bytes: number, locale: Locale): string {
  if (bytes < 1024 * 1024) return `${formatNumber(Math.max(1, Math.round(bytes / 1024)), locale)} KB`;
  return `${formatNumber(bytes / (1024 * 1024), locale, 1)} MB`;
}

export function DocumentsCard({
  owner,
  kinds = DOCUMENT_KINDS,
  defaultKind = "other",
  canUpload,
  title,
  highlightId,
  rowAction,
}: {
  owner: DocumentOwner;
  kinds?: readonly DocumentKind[];
  defaultKind?: DocumentKind;
  canUpload: boolean;
  title?: ReactNode;
  /** A document to mark (the signed scan of a contract). */
  highlightId?: string | null;
  rowAction?: (doc: DocumentOut) => ReactNode;
}) {
  const t = useTranslations("sales.documents");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const query = useDocuments(owner);
  const upload = useUploadDocument();
  const remove = useDeleteDocument();
  const input = useRef<HTMLInputElement>(null);
  const [kind, setKind] = useState<DocumentKind>(defaultKind);
  const [deleting, setDeleting] = useState<DocumentOut | null>(null);
  const [opening, setOpening] = useState<string | null>(null);

  const onFile = async (file: File | undefined) => {
    if (!file) return;
    if (file.size > MAX_MB * 1024 * 1024) {
      toast.error(t("tooLarge", { mb: MAX_MB }));
      return;
    }
    try {
      await upload.mutateAsync({ owner, kind, file });
      toast.success(t("uploaded", { name: file.name }));
    } catch (error) {
      toast.error(errorText(error));
    } finally {
      if (input.current) input.current.value = "";
    }
  };

  const open = async (doc: DocumentOut, download: boolean) => {
    setOpening(doc.id);
    try {
      await openDocument(doc, download);
    } catch (error) {
      toast.error(errorText(error));
    } finally {
      setOpening(null);
    }
  };

  const onDelete = async () => {
    if (!deleting) return;
    try {
      await remove.mutateAsync(deleting.id);
      toast.success(t("deleted"));
    } catch (error) {
      toast.error(errorText(error));
    } finally {
      setDeleting(null);
    }
  };

  return (
    <Card className="p-5">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="font-semibold">{title ?? t("title")}</h2>
      </div>
      {query.isLoading ? (
        <Skeleton className="h-16 w-full" />
      ) : query.data && query.data.length > 0 ? (
        <ul className="divide-y">
          {query.data.map((doc) => {
            const Icon = doc.mime_type === "application/pdf" ? FileText : ImageIcon;
            return (
              <li key={doc.id} className="flex items-center gap-3 py-2.5">
                <Icon className="size-5 shrink-0 text-muted-foreground" aria-hidden />
                <div className="min-w-0 flex-1">
                  <button
                    type="button"
                    onClick={() => void open(doc, false)}
                    className="block max-w-full truncate text-start text-sm font-medium text-primary underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    {doc.title ?? doc.filename}
                  </button>
                  <p className="text-xs text-muted-foreground">
                    {t(`kind.${doc.kind}`)} · {formatSize(doc.size_bytes, locale)} · {formatDateTime(doc.created_at, locale)}
                    {highlightId === doc.id ? ` · ${t("signedScan")}` : ""}
                  </p>
                </div>
                {opening === doc.id ? <Loader2 className="size-4 animate-spin text-muted-foreground" aria-hidden /> : null}
                {rowAction?.(doc)}
                <Button variant="ghost" size="icon" onClick={() => void open(doc, false)} aria-label={t("open", { name: doc.filename })} title={t("openShort")}>
                  <ExternalLink aria-hidden />
                </Button>
                <Button variant="ghost" size="icon" onClick={() => void open(doc, true)} aria-label={t("download", { name: doc.filename })} title={t("downloadShort")}>
                  <Download aria-hidden />
                </Button>
                {canUpload ? (
                  <Button variant="ghost" size="icon" className="text-destructive hover:text-destructive" onClick={() => setDeleting(doc)} aria-label={t("delete", { name: doc.filename })} title={t("deleteShort")}>
                    <Trash2 aria-hidden />
                  </Button>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">{t("empty")}</p>
      )}
      {canUpload ? (
        <div className="mt-4 flex flex-wrap items-end gap-2 border-t pt-4">
          {kinds.length > 1 ? (
            <Select value={kind} onChange={(e) => setKind(e.target.value as DocumentKind)} aria-label={t("kindLabel")} className="w-auto min-w-40 flex-1">
              {kinds.map((k) => <option key={k} value={k}>{t(`kind.${k}`)}</option>)}
            </Select>
          ) : null}
          <input ref={input} type="file" accept={ACCEPT} className="sr-only" tabIndex={-1} aria-hidden onChange={(e) => void onFile(e.target.files?.[0])} />
          <Button variant="outline" onClick={() => input.current?.click()} disabled={upload.isPending}>
            {upload.isPending ? <Loader2 className="animate-spin" aria-hidden /> : <Paperclip aria-hidden />}
            {t("upload")}
          </Button>
          <p className="basis-full text-xs text-muted-foreground">{t("hint", { mb: MAX_MB })}</p>
        </div>
      ) : null}
      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(next) => !next && setDeleting(null)}
        title={t("deleteTitle", { name: deleting?.filename ?? "" })}
        description={t("deleteDescription")}
        confirmLabel={t("deleteConfirm")}
        pending={remove.isPending}
        onConfirm={() => void onDelete()}
      />
    </Card>
  );
}
