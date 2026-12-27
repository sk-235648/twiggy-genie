import { Check } from "lucide-react";

import { VegMark } from "@/components/food";
import { Lamp, Wordmark } from "@/components/logo";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] xl:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
      <div className="flex flex-col">
        <header className="relative overflow-hidden bg-orange px-5 pb-6 pt-5 sm:px-10 lg:bg-transparent lg:px-14 lg:pb-0 lg:pt-6">
          <Wordmark className="lg:hidden" plain />
          <Wordmark className="max-lg:hidden" />
          {/* On a phone, this stands for the example next to the form. */}
          <p className="mt-4 max-w-64 font-display text-2xl font-extrabold leading-tight tracking-tight lg:hidden">
            Say what you feel like. Genie reads the menus.
          </p>
          <Lamp className="absolute -bottom-10 -right-6 size-44 text-ink opacity-25 mix-blend-multiply lg:hidden" />
        </header>
        <main className="mx-auto w-full max-w-md flex-1 px-5 pb-10 pt-8 sm:px-0 lg:pt-14">{children}</main>
      </div>
      <Showcase />
    </div>
  );
}

/** What Genie does, shown with one of its real answers. */
function Showcase() {
  return (
    <aside className="relative hidden overflow-hidden bg-orange lg:block" aria-label="An example">
      <Lamp className="absolute -bottom-24 -right-20 size-[34rem] text-ink/15 opacity-25 mix-blend-multiply" />
      <div className="sticky top-0 flex h-dvh flex-col justify-center gap-6 px-12 xl:px-20">
        <p className="max-w-md font-display text-4xl font-extrabold leading-[1.05] tracking-tight xl:text-5xl">
          Say what you feel like. Genie reads the menus.
        </p>
        <div className="max-w-md space-y-4">
          <p className="ml-10 rounded-2xl rounded-br-sm bg-ink px-4 py-3 text-paper">
            Something spicy under ₹300, in 30 minutes, no peanuts. I’m vegetarian.
          </p>
          <ul className="space-y-1 text-sm font-semibold">
            {["Found 7 restaurants with a match", "Kept your diet, allergens and limit"].map((text) => (
              <li key={text} className="flex items-center gap-2">
                <Check className="size-4" strokeWidth={3} aria-hidden /> {text}
              </li>
            ))}
          </ul>
          <div className="slip relative -rotate-1">
            <div className="slip-paper px-5 pt-4">
              <p className="text-sm text-muted">Sweet Corner 85</p>
              <div className="mt-1 flex items-start justify-between gap-4">
                <p className="flex items-center gap-2 text-lg font-bold">
                  <VegMark type="veg" /> Mysore Masala Dosa
                </p>
                <p className="figures text-lg font-bold">₹272</p>
              </div>
              <p className="tear mt-3 py-3 text-sm text-muted">Hot · about 18 minutes · nothing ordered yet</p>
            </div>
            <p className="absolute -right-3 -top-4 rotate-6 rounded border-[3px] border-leaf bg-card px-2.5 py-1 font-display text-sm font-extrabold uppercase tracking-wide text-leaf">
              Only after your yes
            </p>
          </div>
        </div>
      </div>
    </aside>
  );
}
