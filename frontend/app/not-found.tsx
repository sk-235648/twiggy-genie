import type { Metadata } from "next";
import Link from "next/link";

import { Lamp } from "@/components/logo";
import { buttonClass } from "@/components/ui/button";

export const metadata: Metadata = { title: "Not on the menu" };

export default function NotFound() {
  return (
    <main className="grid min-h-dvh place-items-center p-6">
      <div className="flex max-w-sm flex-col items-center gap-3 text-center">
        <Lamp className="size-20" />
        <h1 className="text-2xl font-extrabold tracking-tight">This page is not on the menu</h1>
        <p className="text-muted">The address may be wrong, or the page has moved.</p>
        <Link href="/" className={buttonClass()}>Back to Genie</Link>
      </div>
    </main>
  );
}
