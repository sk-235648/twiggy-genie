"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { api, messageOf, type Order } from "./api";
import { isNewerOrder } from "./turns";

interface OrdersState {
  /** Newest first. null while loading. */
  orders: Order[] | null;
  problem: string | null;
  /** Take an order that Genie or the checkout has returned. */
  apply: (order: Order) => void;
  refresh: () => Promise<void>;
  cancel: (id: string) => Promise<void>;
}

const OrdersContext = createContext<OrdersState | null>(null);

export function useOrders(): OrdersState {
  const orders = useContext(OrdersContext);
  if (!orders) throw new Error("useOrders needs an OrdersProvider");
  return orders;
}

const merge = (now: Order[], next: Order[]): Order[] => {
  const all = new Map(now.map((order) => [order.order_id, order]));
  for (const order of next) {
    if (isNewerOrder(order, all.get(order.order_id))) all.set(order.order_id, order);
  }
  return [...all.values()].sort((a, b) => Date.parse(b.placed_at) - Date.parse(a.placed_at));
};

export function OrdersProvider({ children }: { children: React.ReactNode }) {
  const [orders, setOrders] = useState<Order[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [checks, setChecks] = useState(0);

  const apply = useCallback((order: Order) => setOrders((now) => merge(now ?? [], [order])), []);

  const refresh = useCallback(() => api.orders().then(
    ({ orders: loaded }) => { setOrders((now) => merge(now ?? [], loaded)); setProblem(null); },
    (error: unknown) => setProblem(messageOf(error)),
  ), []);

  const cancel = useCallback(async (id: string) => apply(await api.cancelOrder(id)), [apply]);

  useEffect(() => { void refresh(); }, [refresh]);

  // Follow unfinished orders. The backend says when the next status is due.
  useEffect(() => {
    const open = (orders ?? []).filter((order) => order.next_update_at);
    if (!open.length) return;
    const check = () => {
      if (document.hidden) return; // continues when the page is visible again
      Promise.allSettled(open.map((order) => api.order(order.order_id).then(apply)))
        .finally(() => setChecks((count) => count + 1));
    };
    const due = Math.min(...open.map((order) => Date.parse(order.next_update_at ?? "")));
    // The limits also help if this computer's clock is wrong.
    const timer = setTimeout(check, Math.min(Math.max(due - Date.now() + 400, 2000), 15_000));
    document.addEventListener("visibilitychange", check);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", check);
    };
  }, [orders, checks, apply]);

  const state = useMemo(
    () => ({ orders, problem, apply, refresh, cancel }), [orders, problem, apply, refresh, cancel],
  );
  return <OrdersContext value={state}>{children}</OrdersContext>;
}
