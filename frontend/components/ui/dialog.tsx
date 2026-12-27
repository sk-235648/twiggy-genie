"use client";

import clsx from "clsx";
import { X } from "lucide-react";
import { Dialog as Radix } from "radix-ui";

/**
 * A window above the page, or a drawer that comes from an edge. Radix keeps the keyboard focus
 * inside, closes it with Escape and tells screen readers about it.
 */
export function Dialog({ open, onOpenChange, title, description, side = "center", onCloseAutoFocus, children }: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  side?: "center" | "cart";
  onCloseAutoFocus?: (event: Event) => void;
  children: React.ReactNode;
}) {
  return (
    <Radix.Root open={open} onOpenChange={onOpenChange}>
      <Radix.Portal>
        <Radix.Overlay className="fixed inset-0 z-40 animate-fade bg-ink/45 backdrop-blur-[2px]" />
        <Radix.Content
          {...(description ? {} : { "aria-describedby": undefined })}
          onCloseAutoFocus={onCloseAutoFocus}
          className={clsx(
            "fixed z-50 flex max-h-[92dvh] flex-col bg-paper shadow-2xl outline-none",
            "inset-x-0 bottom-0 animate-drawer rounded-t-2xl",
            side === "center" && "sm:inset-x-auto sm:bottom-auto sm:left-1/2 sm:top-1/2 sm:w-[min(30rem,92vw)] "
              + "sm:-translate-x-1/2 sm:-translate-y-1/2 sm:animate-fade sm:rounded-2xl",
            side === "cart" && "sm:inset-y-0 sm:left-auto sm:right-0 sm:max-h-none sm:w-[24rem] "
              + "sm:animate-side sm:rounded-none",
          )}
        >
          <header className="flex items-center justify-between gap-4 px-5 pb-2 pt-4">
            <Radix.Title className="text-xl font-extrabold tracking-tight">{title}</Radix.Title>
            <Radix.Close
              aria-label="Close"
              className="-mr-2 grid size-11 place-items-center rounded-full text-muted transition hover:bg-sand hover:text-ink"
            >
              <X className="size-5" aria-hidden />
            </Radix.Close>
          </header>
          {description && (
            <Radix.Description className="px-5 pb-1 text-muted">{description}</Radix.Description>
          )}
          <div className="overflow-y-auto overscroll-contain px-5 pb-6 pt-2">{children}</div>
        </Radix.Content>
      </Radix.Portal>
    </Radix.Root>
  );
}
