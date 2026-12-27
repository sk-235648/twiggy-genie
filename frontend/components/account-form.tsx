"use client";

import { ArrowRight, Eye, EyeOff } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { ProfileFields, readProfile } from "@/components/profile-fields";
import { Button } from "@/components/ui/button";
import { Alert, Field } from "@/components/ui/field";
import { api, ApiError, messageOf } from "@/lib/api";
import { announceAccount, forgetUser } from "@/lib/browser-state";
import { goTo } from "@/lib/session";

/** Login and signup. Both end with a complete page load, so nothing of another user remains. */
export function AccountForm({ mode, expired = false }: { mode: "login" | "signup"; expired?: boolean }) {
  const signup = mode === "signup";
  const [busy, setBusy] = useState(false);
  const [visible, setVisible] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const account = { email: String(data.get("email")), password: String(data.get("password")) };
    setBusy(true);
    setProblem(null);
    setErrors({});
    try {
      if (signup) {
        await api.signup({ ...account, ...readProfile(form) });
        forgetUser();
      } else {
        await api.login(account);
        announceAccount();
      }
      goTo("/");
    } catch (error) {
      setBusy(false);
      if (error instanceof ApiError && error.status === 409) {
        setErrors({ email: error.message });
        form.querySelector<HTMLInputElement>("[name=email]")?.focus();
        return;
      }
      if (error instanceof ApiError) setErrors(error.fields);
      setProblem(messageOf(error));
    }
  }

  return (
    <form onSubmit={submit} className="space-y-5">
      {expired && !problem && <Alert tone="note">Your session has ended. Please log in again.</Alert>}
      <Field
        label="Email" error={errors.email}
        hint={signup ? "Only used to log in. We never send email." : undefined}
      >
        {(props) => (
          <input {...props} name="email" type="email" required maxLength={254} autoComplete="email" autoFocus={!signup} />
        )}
      </Field>
      <Field label="Password" error={errors.password} hint={signup ? "At least 8 characters." : undefined}>
        {(props) => (
          <div className="relative">
            <input
              {...props} name="password" type={visible ? "text" : "password"} required
              minLength={signup ? 8 : 1} maxLength={128} className={`${props.className} pr-12`}
              autoComplete={signup ? "new-password" : "current-password"}
            />
            <button
              type="button" onClick={() => setVisible(!visible)} aria-pressed={visible}
              aria-label="Show password"
              className="absolute right-0.5 top-0 grid size-11 place-items-center rounded-lg text-muted hover:text-ink"
            >
              {visible ? <EyeOff className="size-5" aria-hidden /> : <Eye className="size-5" aria-hidden />}
            </button>
          </div>
        )}
      </Field>
      {signup && (
        <>
          <div className="tear pt-5">
            <h2 className="text-xl font-extrabold tracking-tight">Your food profile</h2>
            <p className="text-muted">Genie always follows it. You can change it at any time.</p>
          </div>
          <ProfileFields errors={errors} />
        </>
      )}
      {problem && <Alert>{problem}</Alert>}
      <Button type="submit" busy={busy} className="w-full text-lg">
        {signup ? "Create account" : "Log in"} {!busy && <ArrowRight className="size-5" aria-hidden />}
      </Button>
      <p className="text-center text-muted">
        {signup ? "Already have an account? " : "New here? "}
        <Link
          href={signup ? "/login" : "/signup"}
          className="font-semibold text-deep underline decoration-2 underline-offset-4 hover:text-ink"
        >
          {signup ? "Log in" : "Create an account"}
        </Link>
      </p>
    </form>
  );
}
