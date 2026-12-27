import type { Metadata } from "next";

import { AccountForm } from "@/components/account-form";

export const metadata: Metadata = { title: "Create an account" };

export default function SignupPage() {
  return (
    <>
      <h1 className="text-4xl font-extrabold tracking-tight">Let’s set your table</h1>
      <p className="mb-7 mt-2 text-lg text-muted">
        Tell Genie once what you eat and what you can’t. It remembers for every order.
      </p>
      <AccountForm mode="signup" />
    </>
  );
}
