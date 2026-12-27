"use client";

import { useSearchParams } from "next/navigation";

import { AccountForm } from "@/components/account-form";

export function LoginForm() {
  return <AccountForm mode="login" expired={useSearchParams().has("expired")} />;
}
