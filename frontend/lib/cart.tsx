"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

import { api, type Cart, messageOf } from "./api";
import { isNewerCart } from "./turns";

interface CartState {
  cart: Cart | null;
  /** Why the cart could not be loaded, or why the last change was refused. */
  problem: string | null;
  /** Quantities that were clicked but not confirmed yet. */
  wanted: ReadonlyMap<string, number>;
  /** Take a cart that Genie has sent. */
  apply: (cart: Cart) => void;
  refresh: () => Promise<void>;
  setQuantity: (dish: string, quantity: number) => void;
  /** Run any other change, and throw if it was refused. */
  change: (request: () => Promise<Cart>) => Promise<void>;
}

const CartContext = createContext<CartState | null>(null);

export function useCart(): CartState {
  const cart = useContext(CartContext);
  if (!cart) throw new Error("useCart needs a CartProvider");
  return cart;
}

/** How long to wait for further clicks, so that five quick clicks become one request. */
const QUIET_MS = 250;

export function CartProvider({ children }: { children: React.ReactNode }) {
  const [cart, setCart] = useState<Cart | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [wanted, setWanted] = useState<ReadonlyMap<string, number>>(new Map());
  const known = useRef<{ cart: Cart; asked: number } | null>(null);
  const requests = useRef(0);
  const queue = useRef(new Map<string, number>());
  const working = useRef(false);

  // Genie and the buttons change the same cart, so answers can overtake each other.
  const take = useCallback((next: Cart, asked: number) => {
    if (!isNewerCart({ cart: next, asked }, known.current)) return;
    known.current = { cart: next, asked };
    setCart(next);
  }, []);

  const apply = useCallback((next: Cart) => take(next, ++requests.current), [take]);

  const run = useCallback(async (request: () => Promise<Cart>) => {
    const asked = ++requests.current;
    take(await request(), asked);
  }, [take]);

  const refresh = useCallback(async () => {
    try {
      await run(api.cart);
    } catch (error) {
      setProblem(messageOf(error));
    }
  }, [run]);

  const change = useCallback(async (request: () => Promise<Cart>) => {
    await run(request);
    setProblem(null);
  }, [run]);

  const setQuantity = useCallback(async (dish: string, quantity: number) => {
    queue.current.set(dish, quantity);
    setWanted(new Map(queue.current));
    if (working.current) return;
    working.current = true;
    await new Promise((resolve) => setTimeout(resolve, QUIET_MS));
    // One after another. A quantity is absolute, so it cannot be counted twice.
    for (let next = first(queue.current); next; next = first(queue.current)) {
      const [name, count] = next;
      try {
        await run(() => api.setQuantity(name, count));
        setProblem(null);
        if (queue.current.get(name) === count) queue.current.delete(name);
      } catch (error) {
        queue.current.delete(name);
        await refresh(); // the cart as it really is, also after a lost answer
        setProblem(messageOf(error));
      }
      setWanted(new Map(queue.current));
    }
    working.current = false;
  }, [refresh, run]);

  useEffect(() => {
    // The first cart, and the current one after a visit to another tab.
    const load = () => {
      if (!document.hidden) run(api.cart).then(() => setProblem(null), (error) => setProblem(messageOf(error)));
    };
    load();
    document.addEventListener("visibilitychange", load);
    return () => document.removeEventListener("visibilitychange", load);
  }, [run]);

  const state = useMemo(
    () => ({ cart, problem, wanted, apply, refresh, setQuantity, change }),
    [cart, problem, wanted, apply, refresh, setQuantity, change],
  );
  return <CartContext value={state}>{children}</CartContext>;
}

const first = (queue: Map<string, number>) => queue.entries().next().value;
