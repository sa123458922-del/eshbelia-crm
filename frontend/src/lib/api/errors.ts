"use client";

import { useMessages, useTranslations } from "next-intl";
import { useCallback } from "react";
import type { FieldValues, Path, UseFormSetError } from "react-hook-form";

import { ApiError } from "./client";

type ErrorKey = keyof IntlMessages["errors"];

/** Translate any thrown error into one user-facing sentence. */
export function useErrorText(): (error: unknown) => string {
  const t = useTranslations("errors");
  const messages = useMessages() as unknown as IntlMessages;
  return useCallback(
    (error: unknown) => {
      let code = error instanceof ApiError ? error.code : "INTERNAL_ERROR";
      // The same code covers "the unit is sold" and "someone is mid-click on it": tell them apart.
      if (error instanceof ApiError && code === "UNIT_LOCKED" && error.problem.reason === "busy") code = "UNIT_BUSY";
      return code in messages.errors ? t(code as ErrorKey) : t("INTERNAL_ERROR");
    },
    [messages, t],
  );
}

/**
 * Put server-side validation errors on the matching form fields.
 *
 * Sources, in order: `errors[]` from request validation ("body.email" -> "email"), a
 * `field` extension on business errors (e.g. a duplicate team name), and `codeFields`
 * for codes that always concern one field (EMAIL_TAKEN -> email).
 * Returns true when at least one field got a message (so no extra toast is needed).
 */
export function applyServerErrors<T extends FieldValues>(
  error: unknown,
  setError: UseFormSetError<T>,
  fields: readonly Path<T>[],
  message: (error: unknown) => string,
  codeFields: Partial<Record<string, Path<T>>> = {},
): boolean {
  if (!(error instanceof ApiError)) return false;
  const known = new Set<string>(fields);
  let applied = false;
  const put = (field: string, text: string) => {
    if (!known.has(field)) return;
    setError(field as Path<T>, { type: "server", message: text }, { shouldFocus: !applied });
    applied = true;
  };

  const codeField = codeFields[error.code];
  if (codeField) put(codeField, message(error));
  const extensionField = error.problem.field;
  if (typeof extensionField === "string") put(extensionField, message(error));
  for (const item of error.problem.errors ?? []) {
    put(item.field.replace(/^body\./, ""), message(error));
  }
  return applied;
}
