import type { Metadata } from "next";

import { Orders } from "@/components/order/orders";

export const metadata: Metadata = { title: "Your orders" };

export default function OrdersPage() {
  return <Orders />;
}
