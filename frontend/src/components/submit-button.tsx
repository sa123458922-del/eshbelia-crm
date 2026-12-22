"use client";

import { Loader2 } from "lucide-react";
import * as React from "react";

import { Button, type ButtonProps } from "@/components/ui/button";

/**
 * Form submit button that keeps focus where it is on mouse-down.
 *
 * Why: forms validate a field when it loses focus. Pressing the button would blur the
 * focused field, its error line would appear and push the button down, and the mouse-up
 * would then land elsewhere, swallowing the click. Keeping focus means the click always
 * submits, and submit-time validation shows every error at once.
 */
export const SubmitButton = React.forwardRef<
  HTMLButtonElement,
  Omit<ButtonProps, "type"> & { pending?: boolean }
>(({ pending, disabled, children, onMouseDown, ...props }, ref) => (
  <Button
    ref={ref}
    type="submit"
    disabled={pending || disabled}
    aria-busy={pending || undefined}
    onMouseDown={(event) => {
      event.preventDefault();
      onMouseDown?.(event);
    }}
    {...props}
  >
    {pending ? <Loader2 className="animate-spin" aria-hidden /> : null}
    {children}
  </Button>
));
SubmitButton.displayName = "SubmitButton";
