"use client";

import { Lamp } from "@/components/logo";
import { Button } from "@/components/ui/button";

/** A mistake in this application. Next.js has already written it to the console. */
export default function ErrorPage({ retry }: { error: unknown; retry: () => void }) {
  return (
    <main className="grid min-h-dvh place-items-center p-6">
      <div role="alert" className="flex max-w-sm flex-col items-center gap-3 text-center">
        <Lamp className="size-20" />
        <h1 className="text-2xl font-extrabold tracking-tight">Something was spilled</h1>
        <p className="text-muted">
          This page has a problem. Your cart and your orders are saved, and nothing was ordered by it.
        </p>
        <Button onClick={retry}>Try again</Button>
      </div>
    </main>
  );
}
