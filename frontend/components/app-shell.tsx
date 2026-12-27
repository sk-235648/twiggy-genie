"use client";

import clsx from "clsx";
import { LogOut, MessageSquarePlus, ReceiptText, ShoppingBag, UserRound, Utensils } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useMemo, useRef, useState } from "react";

import { Lamp, Wordmark } from "@/components/logo";
import { CartPanel } from "@/components/order/cart-panel";
import { Checkout } from "@/components/order/checkout";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { messageOf } from "@/lib/api";
import { CartProvider, useCart } from "@/lib/cart";
import { CheckoutContext } from "@/lib/checkout";
import { ConversationProvider, useConversation } from "@/lib/conversation";
import { rupees } from "@/lib/format";
import { OrdersProvider } from "@/lib/orders";
import { SessionProvider, useSession } from "@/lib/session";

export function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <SessionProvider
      loading={<Waiting />}
      failed={(message, retry) => (
        <Centered>
          <h1 className="text-2xl font-extrabold tracking-tight">The kitchen door is stuck</h1>
          <p className="text-muted" role="alert">{message}</p>
          <Button onClick={retry}>Try again</Button>
        </Centered>
      )}
    >
      <CartProvider>
        <OrdersProvider>
          <ConversationProvider>
            <Frame>{children}</Frame>
          </ConversationProvider>
        </OrdersProvider>
      </CartProvider>
    </SessionProvider>
  );
}

function Centered({ children }: { children: React.ReactNode }) {
  return (
    <main className="grid min-h-dvh place-items-center p-6">
      <div className="flex max-w-sm animate-rise flex-col items-center gap-3 text-center">
        <Lamp className="size-20" />
        {children}
      </div>
    </main>
  );
}

function Waiting() {
  return (
    <main className="grid min-h-dvh place-items-center" aria-busy>
      <div role="status" className="flex flex-col items-center gap-2 text-muted">
        <Lamp className="size-20 text-ink" busy />
        Lighting the lamp …
      </div>
    </main>
  );
}

const PAGES = [
  { href: "/", label: "Genie", icon: Utensils },
  { href: "/orders", label: "Orders", icon: ReceiptText },
  { href: "/profile", label: "Profile", icon: UserRound },
] as const;

function Frame({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const [cartOpen, setCartOpen] = useState(false);
  const [checkoutOpen, setCheckoutOpen] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const afterDrawer = useRef(false);
  const chat = path === "/";
  const review = useCallback(() => {
    if (!chat) router.push("/");
    // An open drawer keeps the focus inside, so the preview can have it only after that.
    if (cartOpen) { afterDrawer.current = true; setCartOpen(false); } else setReviewing(true);
  }, [cartOpen, chat, router]);
  const checkout = useMemo(() => ({
    open: () => { setCartOpen(false); setCheckoutOpen(true); },
    review, reviewing, reviewed: () => setReviewing(false),
  }), [review, reviewing]);

  return (
    <CheckoutContext value={checkout}>
      <a
        href="#content"
        className="sr-only z-50 rounded-lg bg-ink px-4 py-2 text-paper focus:not-sr-only focus:fixed focus:left-3 focus:top-3"
      >
        Skip to the content
      </a>
      {/* A stamp swings in larger than it is. Without the clipping, phones would keep a wider page. */}
      <div className={clsx("flex flex-col overflow-x-clip", chat ? "h-dvh" : "min-h-dvh")}>
        <header className="sticky top-0 z-30 border-b border-line bg-paper/95 backdrop-blur">
          <div className="flex h-15 items-center gap-1 px-3 sm:px-5">
            <Link href="/" aria-label="Twiggy Genie, to the chat" className="shrink-0 rounded-lg">
              <Lamp className="size-9 sm:hidden" />
              <Wordmark className="max-sm:hidden" />
            </Link>
            <nav aria-label="Pages" className="ml-0.5 flex sm:ml-6">
              {PAGES.map(({ href, label, icon: Icon }) => (
                <Link
                  key={href} href={href} aria-current={path === href ? "page" : undefined}
                  className={clsx(
                    "relative flex h-15 min-w-11 items-center justify-center gap-1.5 px-2 font-semibold transition sm:px-3.5",
                    path === href ? "text-ink after:absolute after:inset-x-2 after:bottom-0 after:h-1 after:rounded-t after:bg-orange" : "text-muted hover:text-ink",
                  )}
                >
                  {/* On a phone, the first one is the name of the application. */}
                  <Icon className={clsx("size-5 sm:size-4.5", href === "/" && "max-sm:hidden")} aria-hidden />
                  <span className={href === "/" ? "max-sm:font-display max-sm:text-lg max-sm:font-extrabold" : "max-sm:sr-only"}>{label}</span>
                </Link>
              ))}
            </nav>
            <div className="ml-auto flex items-center sm:gap-1">
              <NewChat />
              <CartButton onOpen={() => setCartOpen(true)} hideOnDesktop={chat} />
              <Logout />
            </div>
          </div>
        </header>
        <div className={clsx("flex-1", chat && "grid min-h-0 lg:grid-cols-[minmax(0,1fr)_24rem]")}>
          <main id="content" tabIndex={-1} className={clsx("outline-none", chat && "min-h-0")}>
            {children}
          </main>
          {chat && (
            <aside
              aria-label="Your cart"
              className="hidden min-h-0 overflow-y-auto border-l border-line bg-sand/60 p-5 lg:block"
            >
              <CartPanel />
            </aside>
          )}
        </div>
      </div>
      <Dialog
        open={cartOpen} onOpenChange={setCartOpen} title="Your cart" side="cart"
        onCloseAutoFocus={(event) => {
          if (!afterDrawer.current) return;
          afterDrawer.current = false;
          event.preventDefault(); // not back to the cart button
          setReviewing(true);
        }}
      >
        <CartPanel />
      </Dialog>
      <Checkout open={checkoutOpen} onOpenChange={setCheckoutOpen} />
    </CheckoutContext>
  );
}

const iconButton = "grid size-11 place-items-center rounded-lg text-muted transition hover:bg-sand hover:text-ink";

function NewChat() {
  const { turns, startNew } = useConversation();
  const router = useRouter();
  if (!turns.length) return null;
  return (
    <button
      type="button" title="New chat" aria-label="New chat" className={iconButton}
      onClick={() => { startNew(); router.push("/"); }}
    >
      <MessageSquarePlus className="size-5" aria-hidden />
    </button>
  );
}

function CartButton({ onOpen, hideOnDesktop }: { onOpen: () => void; hideOnDesktop: boolean }) {
  const { cart } = useCart();
  const portions = cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0;
  return (
    <button
      type="button" onClick={onOpen}
      className={clsx(
        "flex h-11 min-w-11 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg px-2.5 font-semibold transition",
        portions ? "bg-orange text-ink" : "text-muted hover:bg-sand hover:text-ink",
        hideOnDesktop && "lg:hidden",
      )}
    >
      <ShoppingBag className="size-5" aria-hidden />
      <span className="sr-only">Cart{portions ? ", portions and total: " : ", empty"}</span>
      {portions > 0 && (
        <span key={`${portions}-${cart?.total}`} className="figures animate-rise text-sm">
          {portions}
          {/* The narrowest phones have no space for the amount. */}
          <span className="max-[359px]:sr-only"> · {rupees(cart?.total ?? 0)}</span>
        </span>
      )}
    </button>
  );
}

function Logout() {
  const { logout } = useSession();
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <>
      <button
        type="button" title="Log out" aria-label="Log out" disabled={busy}
        className={clsx(iconButton, "max-sm:hidden")} // on a phone, it is on the profile page
        onClick={() => {
          setBusy(true);
          logout().catch((error) => { setProblem(messageOf(error)); setBusy(false); });
        }}
      >
        <LogOut className="size-5" aria-hidden />
      </button>
      <Dialog open={problem !== null} onOpenChange={() => setProblem(null)} title="You are still logged in">
        <p>{problem}</p>
      </Dialog>
    </>
  );
}
