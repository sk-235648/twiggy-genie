import type { Metadata } from "next";
import { Suspense } from "react";

import { DemoAccess } from "@/components/demo-access";

import { LoginForm } from "./form";

export const metadata: Metadata = { title: "Log in" };

export default function LoginPage() {
  return (
    <>
      <h1 className="text-4xl font-extrabold tracking-tight">Hungry again?</h1>
      <p className="mb-7 mt-2 text-lg text-muted">
        Log in and tell Genie what you feel like eating. It orders only after your yes.
      </p>
      <Suspense fallback={null}><LoginForm /></Suspense>
      <DemoAccess />
    </>
  );
}
