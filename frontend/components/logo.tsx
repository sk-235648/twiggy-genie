import clsx from "clsx";

/** An oil lamp. Its steam is a twig with two leaves. */
export function Lamp({ className, busy = false }: { className?: string; busy?: boolean }) {
  return (
    <svg viewBox="0 0 64 64" fill="none" aria-hidden className={clsx("shrink-0", className)}>
      <g className={clsx("origin-[55px_32px]", busy && "animate-steam")}>
        <path
          d="M56 30c2-7-7-9-6-16 .5-4 3-6 6-8"
          stroke="var(--color-leaf)" strokeWidth="3" strokeLinecap="round"
        />
        <path d="M50 17c-8 2-13-1-15-8 8-2 13 1 15 8Z" fill="var(--color-leaf)" />
        <path d="M54 26c4-6 6-8 10-9-1 6-4 9-10 9Z" fill="var(--color-leaf)" />
      </g>
      <path
        d="M14 42C3 41 2 28 11 28c4 0 6 3 6 6"
        stroke="currentColor" strokeWidth="4" strokeLinecap="round"
      />
      <path
        d="M10 38h30c7 0 12-2 18-7 1 12-7 20-20 21H26C17 52 10 46 10 38Z"
        fill="var(--color-orange)"
      />
      <path d="M17 38c0-9 17-9 17 0" fill="var(--color-deep)" />
      <circle cx="25.500" cy="29" r="2.500" fill="var(--color-deep)" />
      <path d="M22 57h18" stroke="currentColor" strokeWidth="4" strokeLinecap="round" />
    </svg>
  );
}

/** plain: in one colour, for an orange background. */
export function Wordmark({ className, plain = false }: { className?: string; plain?: boolean }) {
  return (
    <span className={clsx("inline-flex items-center gap-2", className)}>
      {!plain && <Lamp className="size-8" />}
      <span className="font-display text-xl font-extrabold tracking-tight">
        Twiggy <span className={plain ? undefined : "text-deep"}>Genie</span>
      </span>
    </span>
  );
}
