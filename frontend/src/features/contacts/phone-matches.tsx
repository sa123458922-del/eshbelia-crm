"use client";

import { Info, Link2, Loader2, Lock, UserRound } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { CheckboxField, Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { usePhoneCheck } from "@/features/leads/api";
import { StageBadge, checkablePhone, contactName } from "@/features/leads/ui";
import { Link } from "@/i18n/routing";
import type { DuplicateMatch } from "@/lib/api/types";
import { useDebouncedValue } from "@/lib/use-list-params";

export interface ShareChoice {
  share: boolean;
  reason: string;
}

/** True when saving this number as-is would be refused (someone else holds it, unshared). */
export function isBlocking(matches: DuplicateMatch[] | undefined, choice: ShareChoice): boolean {
  if (!matches?.length) return false;
  if (matches.every((m) => m.is_shared)) return false;
  return !(choice.share && choice.reason.trim().length >= 5);
}

/** Debounced server check of a phone box; the form and the panel share its result. */
export function usePhoneMatches(phone: string) {
  const checkable = checkablePhone(useDebouncedValue(phone, 400));
  const query = usePhoneCheck(checkable);
  return {
    checkable,
    pending: Boolean(checkable) && query.isFetching && !query.data,
    phoneE164: checkable ? query.data?.phone_e164 : undefined,
    matches: checkable ? query.data?.matches : undefined,
  };
}

export type PhoneMatchState = ReturnType<typeof usePhoneMatches>;

/**
 * Live duplicate check under a phone box. A number already on file is a soft stop: open or
 * attach the existing contact, or (with permission) flag it as a shared family/office line.
 */
export function PhoneMatches({
  check,
  canShare,
  choice,
  onChoice,
  onAttach,
}: {
  check: PhoneMatchState;
  canShare: boolean;
  choice: ShareChoice;
  onChoice: (choice: ShareChoice) => void;
  /** Offer "use this contact" (the lead form); without it the card links to the contact. */
  onAttach?: (match: DuplicateMatch) => void;
}) {
  const t = useTranslations("contacts.duplicates");
  const locale = useLocale();
  const { checkable, matches } = check;

  if (!checkable) return null;
  if (check.pending) {
    return (
      <p className="flex items-center gap-2 text-xs text-muted-foreground" aria-live="polite">
        <Loader2 className="size-3.5 animate-spin" aria-hidden />
        {t("checking")}
      </p>
    );
  }
  if (!matches?.length) return null;

  const shared = matches.every((m) => m.is_shared);
  return (
    <div className="space-y-3 rounded-lg border border-warning/40 bg-warning/5 p-3" role="status" aria-live="polite">
      <p className="flex items-start gap-2 text-sm font-medium">
        <Info className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
        {shared ? t("sharedNumber", { count: matches.length }) : t("found", { count: matches.length })}
      </p>
      <ul className="space-y-2">
        {matches.map((m, i) => (
          <li key={m.contact_id ?? `hidden-${i}`} className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-background p-2.5 text-sm">
            {m.visible && m.contact_id ? (
              <>
                <div className="min-w-0 space-y-1">
                  <p className="flex items-center gap-1.5 font-medium">
                    <UserRound className="size-4 text-muted-foreground" aria-hidden />
                    {contactName(m, locale)}
                  </p>
                  {m.open_leads.length ? (
                    <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                      {m.open_leads.map((l) => (
                        <span key={l.id} className="inline-flex items-center gap-1">
                          <StageBadge stage={l.stage} />
                          {l.project_name ?? t("noProject")}
                        </span>
                      ))}
                    </div>
                  ) : (
                    <p className="text-xs text-muted-foreground">{t("noOpenLeads")}</p>
                  )}
                </div>
                {onAttach ? (
                  <Button type="button" size="sm" variant="outline" onClick={() => onAttach(m)}>
                    <Link2 aria-hidden />
                    {t("attach")}
                  </Button>
                ) : (
                  <Button asChild size="sm" variant="outline">
                    <Link href={`/contacts/${m.contact_id}`}>{t("open")}</Link>
                  </Button>
                )}
              </>
            ) : (
              <p className="flex items-start gap-1.5 text-muted-foreground">
                <Lock className="mt-0.5 size-4 shrink-0" aria-hidden />
                {m.owner_name ? t("hiddenOwner", { owner: m.owner_name }) : t("hidden")}
              </p>
            )}
          </li>
        ))}
      </ul>
      {!shared ? (
        canShare ? (
          <div className="space-y-2 border-t pt-3">
            <CheckboxField
              label={t("markShared")}
              hint={t("markSharedHint")}
              checked={choice.share}
              onChange={(e) => onChoice({ ...choice, share: e.target.checked })}
            />
            {choice.share ? (
              <Field label={t("reason")} hint={t("reasonHint")}>
                {(c) => <Input {...c} value={choice.reason} onChange={(e) => onChoice({ ...choice, reason: e.target.value })} maxLength={300} />}
              </Field>
            ) : null}
          </div>
        ) : (
          <p className="border-t pt-3 text-xs text-muted-foreground">{t("askManager")}</p>
        )
      ) : null}
    </div>
  );
}
