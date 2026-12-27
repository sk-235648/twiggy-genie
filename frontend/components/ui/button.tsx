import clsx from "clsx";
import { LoaderCircle } from "lucide-react";

const VARIANTS = {
  main: "bg-orange text-ink shadow-[inset_0_-2px_0_rgb(36_26_20/0.18)] hover:bg-[#ff7d33] "
    + "active:translate-y-px active:shadow-none",
  quiet: "border border-line bg-card text-ink hover:border-ink/40 hover:bg-white active:translate-y-px",
  plain: "text-deep hover:bg-orange-soft",
  danger: "border border-danger/40 bg-card text-danger hover:bg-danger-soft active:translate-y-px",
};
const SIZES = {
  normal: "min-h-11 px-5 text-base",
  small: "min-h-11 px-3.5 text-sm sm:min-h-9",
};

export const buttonClass = (
  variant: keyof typeof VARIANTS = "main", size: keyof typeof SIZES = "normal", className?: string,
) => clsx(
  "inline-flex select-none items-center justify-center gap-2 rounded-lg font-semibold transition",
  "disabled:pointer-events-none disabled:opacity-50", VARIANTS[variant], SIZES[size], className,
);

export function Button({ variant, size, busy = false, className, children, disabled, ...props }: {
  variant?: keyof typeof VARIANTS;
  size?: keyof typeof SIZES;
  /** Shows that something is happening, and prevents a second click. */
  busy?: boolean;
} & React.ComponentProps<"button">) {
  return (
    <button
      type="button" {...props} disabled={disabled || busy} aria-busy={busy || undefined}
      className={buttonClass(variant, size, className)}
    >
      {busy && <LoaderCircle className="size-4 animate-spin" aria-hidden />}
      {children}
    </button>
  );
}
