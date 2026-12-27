"use client";

import clsx from "clsx";
import { useId } from "react";

export const inputClass = "w-full min-h-11 rounded-lg border border-line bg-white px-3.5 text-base "
  + "transition placeholder:text-muted/70 hover:border-ink/30 focus:border-deep focus:outline-3 "
  + "focus:outline-orange/35 aria-invalid:border-danger";

/** A label, an input and what is wrong with it, connected for screen readers. */
export function Field({ label, hint, error, children }: {
  label: string;
  hint?: React.ReactNode;
  error?: string;
  children: (props: {
    id: string; className: string; "aria-describedby"?: string; "aria-invalid"?: true;
  }) => React.ReactNode;
}) {
  const id = useId();
  const described = error ? `${id}-error` : hint ? `${id}-hint` : undefined;
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-sm font-semibold">{label}</label>
      {children({
        id, className: inputClass, "aria-describedby": described,
        "aria-invalid": error ? true : undefined,
      })}
      {error
        ? <p id={`${id}-error`} className="text-sm font-medium text-danger">{error}</p>
        : hint && <p id={`${id}-hint`} className="text-sm text-muted">{hint}</p>}
    </div>
  );
}

/** A message about a whole form or area. Screen readers announce it. */
export function Alert({ tone = "danger", className, children }: {
  tone?: "danger" | "good" | "note";
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div
      role={tone === "danger" ? "alert" : "status"}
      className={clsx(
        "animate-fade rounded-lg px-3.5 py-2.5 text-sm font-medium",
        tone === "danger" && "bg-danger-soft text-danger",
        tone === "good" && "bg-leaf-soft text-[#14592f]",
        tone === "note" && "bg-sand text-ink",
        className,
      )}
    >
      {children}
    </div>
  );
}
