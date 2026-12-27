"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";

import { Lamp } from "@/components/logo";
import { OrderCard } from "@/components/order/order-card";
import { Button, buttonClass } from "@/components/ui/button";
import { STAGE } from "@/lib/format";
import { useOrders } from "@/lib/orders";

export function Orders() {
  const { orders, problem, refresh } = useOrders();
  const open = orders?.filter((order) => order.next_update_at !== null) ?? [];
  const done = orders?.filter((order) => order.next_update_at === null) ?? [];
  return (
    <div className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
      <h1 className="text-3xl font-extrabold tracking-tight sm:text-4xl">Your orders</h1>
      {problem && (
        <div role="alert" className="mt-5 flex flex-wrap items-center gap-3 rounded-lg bg-danger-soft px-4 py-3">
          <p className="flex-1">{problem}</p>
          <Button variant="quiet" size="small" onClick={() => void refresh()}>Try again</Button>
        </div>
      )}
      {!orders && !problem && (
        <div role="status" className="mt-6 grid gap-6 sm:grid-cols-2">
          <span className="sr-only">Loading your orders</span>
          {[0, 1].map((index) => <div key={index} className="h-52 animate-pulse rounded-lg bg-line/60" />)}
        </div>
      )}
      {orders?.length === 0 && (
        <div className="mt-10 flex flex-col items-start gap-3">
          <Lamp className="size-20" />
          <p className="font-display text-2xl font-bold">No orders yet</p>
          <p className="max-w-sm text-muted">Tell Genie what you feel like eating. The slips of your orders are kept here.</p>
          <Link href="/" className={buttonClass()}>Ask Genie <ArrowRight className="size-5" aria-hidden /></Link>
        </div>
      )}
      {open.length > 0 && (
        <section className="mt-7" aria-labelledby="current">
          <h2 id="current" className="mb-4 text-xl font-extrabold tracking-tight">
            {open.length === 1 ? STAGE[open[0]!.status] : "Current orders"}
          </h2>
          <div className="grid items-start gap-6 lg:grid-cols-2">
            {open.map((order) => <OrderCard key={order.order_id} order={order} />)}
          </div>
        </section>
      )}
      {done.length > 0 && (
        <section className="mt-9" aria-labelledby="earlier">
          <h2 id="earlier" className="mb-4 text-xl font-extrabold tracking-tight">Earlier</h2>
          <div className="grid items-start gap-x-6 gap-y-8 lg:grid-cols-2">
            {done.map((order) => <OrderCard key={order.order_id} order={order} />)}
          </div>
        </section>
      )}
    </div>
  );
}
