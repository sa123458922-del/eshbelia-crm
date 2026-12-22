"use client";

import * as LabelPrimitive from "@radix-ui/react-label";
import * as React from "react";

import { Checkbox } from "@/components/ui/input";
import { cn } from "@/lib/utils";

const Label = React.forwardRef<
  React.ElementRef<typeof LabelPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof LabelPrimitive.Root>
>(({ className, ...props }, ref) => (
  <LabelPrimitive.Root
    ref={ref}
    className={cn(
      "text-sm font-medium leading-none peer-disabled:cursor-not-allowed peer-disabled:opacity-70",
      className,
    )}
    {...props}
  />
));
Label.displayName = "Label";

interface FieldProps {
  label: React.ReactNode;
  /** Format hint under the control (never a substitute for the label). */
  hint?: React.ReactNode;
  error?: string;
  optional?: React.ReactNode;
  className?: string;
  /** Receives the ids to wire onto the control: id, aria-describedby, aria-invalid. */
  children: (control: {
    id: string;
    "aria-describedby": string | undefined;
    "aria-invalid": boolean;
  }) => React.ReactNode;
}

/** Label + control + hint + error, with ids wired for screen readers. */
function Field({ label, hint, error, optional, className, children }: FieldProps) {
  const id = React.useId();
  const hintId = hint ? `${id}-hint` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  const describedBy = [errorId, hintId].filter(Boolean).join(" ") || undefined;

  return (
    <div className={cn("space-y-2", className)}>
      <Label htmlFor={id} className="flex items-baseline gap-1.5">
        {label}
        {optional ? (
          <span className="text-xs font-normal text-muted-foreground">{optional}</span>
        ) : null}
      </Label>
      {children({ id, "aria-describedby": describedBy, "aria-invalid": Boolean(error) })}
      {error ? (
        <p id={errorId} className="text-sm text-destructive" role="alert">
          {error}
        </p>
      ) : hint ? (
        <p id={hintId} className="text-xs text-muted-foreground">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

interface CheckboxFieldProps extends Omit<React.InputHTMLAttributes<HTMLInputElement>, "type"> {
  label: React.ReactNode;
  hint?: React.ReactNode;
}

/** Checkbox whose label is its name and whose hint is its description (read separately). */
const CheckboxField = React.forwardRef<HTMLInputElement, CheckboxFieldProps>(
  ({ label, hint, className, ...props }, ref) => {
    const id = React.useId();
    const hintId = hint ? `${id}-hint` : undefined;
    return (
      <div className={cn("flex items-start gap-3 text-sm", className)}>
        <Checkbox ref={ref} id={id} aria-describedby={hintId} className="mt-0.5" {...props} />
        <div className="space-y-0.5">
          <label htmlFor={id} className="font-medium">
            {label}
          </label>
          {hint ? (
            <p id={hintId} className="text-muted-foreground">
              {hint}
            </p>
          ) : null}
        </div>
      </div>
    );
  },
);
CheckboxField.displayName = "CheckboxField";

export { CheckboxField, Field, Label };
