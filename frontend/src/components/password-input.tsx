"use client";

import { Eye, EyeOff, Wand2 } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";

import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

export const MIN_PASSWORD_LENGTH = 10;

/** Mirrors the server policy (app/core/security.py) so users see problems before submitting. */
export function passwordChecks(value: string) {
  return {
    length: value.length >= MIN_PASSWORD_LENGTH,
    letter: /\p{L}/u.test(value),
    digit: /\p{Nd}/u.test(value),
  };
}

export function isStrongPassword(value: string): boolean {
  return Object.values(passwordChecks(value)).every(Boolean);
}

/** A readable temporary password: letters and digits in groups, e.g. "Kp7m-Qx3r-Tz9w". */
export function generatePassword(): string {
  const alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
  const digits = "23456789";
  const bytes = new Uint32Array(12);
  crypto.getRandomValues(bytes);
  const pick = (set: string, n: number | undefined) => set.charAt((n ?? 0) % set.length);
  const groups: string[] = [];
  for (let g = 0; g < 3; g++) {
    const b = bytes.slice(g * 4, g * 4 + 4);
    groups.push(`${pick(alphabet, b[0])}${pick(alphabet, b[1])}${pick(digits, b[2])}${pick(alphabet, b[3])}`);
  }
  return groups.join("-");
}

interface PasswordInputProps extends Omit<React.InputHTMLAttributes<HTMLInputElement>, "type"> {
  /** Offer a "generate" button (admin setting a temporary password). */
  onGenerate?: (password: string) => void;
}

export const PasswordInput = React.forwardRef<HTMLInputElement, PasswordInputProps>(
  ({ className, onGenerate, ...props }, ref) => {
    const t = useTranslations("auth");
    const [visible, setVisible] = React.useState(false);
    const iconButton =
      "grid size-8 place-items-center rounded text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

    return (
      // One left-to-right control: passwords are Latin text, and the reserved padding must
      // sit on the same side as the icons whatever the page direction.
      <div className="relative" dir="ltr">
        <Input
          ref={ref}
          type={visible ? "text" : "password"}
          spellCheck={false}
          autoCapitalize="none"
          className={cn(onGenerate ? "pe-20" : "pe-11", "text-start", className)}
          {...props}
        />
        <div className="absolute inset-y-0 end-1 flex items-center gap-0.5">
          {onGenerate ? (
            <button
              type="button"
              className={iconButton}
              title={t("generatePassword")}
              aria-label={t("generatePassword")}
              onClick={() => {
                onGenerate(generatePassword());
                setVisible(true);
              }}
            >
              <Wand2 className="size-4" aria-hidden />
            </button>
          ) : null}
          <button
            type="button"
            className={iconButton}
            aria-label={visible ? t("hidePassword") : t("showPassword")}
            aria-pressed={visible}
            onClick={() => setVisible((v) => !v)}
          >
            {visible ? <EyeOff className="size-4" aria-hidden /> : <Eye className="size-4" aria-hidden />}
          </button>
        </div>
      </div>
    );
  },
);
PasswordInput.displayName = "PasswordInput";

export function PasswordRequirements({ value }: { value: string }) {
  const t = useTranslations("auth.requirements");
  const checks = passwordChecks(value);
  return (
    <ul className="space-y-1 text-xs" aria-label={t("label")}>
      {(["length", "letter", "digit"] as const).map((key) => (
        <li
          key={key}
          className={cn(
            "flex items-center gap-2",
            checks[key] ? "text-success" : "text-muted-foreground",
          )}
        >
          <span
            aria-hidden
            className={cn(
              "size-1.5 rounded-full",
              checks[key] ? "bg-success" : "bg-muted-foreground/50",
            )}
          />
          {t(key, { min: MIN_PASSWORD_LENGTH })}
          <span className="sr-only">{checks[key] ? t("met") : t("notMet")}</span>
        </li>
      ))}
    </ul>
  );
}
