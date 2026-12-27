"use client";

import { ArrowRight } from "lucide-react";
import { useRef, useState } from "react";

import { VegMark } from "@/components/food";
import { Button } from "@/components/ui/button";
import { Alert } from "@/components/ui/field";
import { api, messageOf } from "@/lib/api";
import { forgetUser } from "@/lib/browser-state";
import { DEMO_PROFILES, type DemoProfile, newDemoAccount } from "@/lib/demo";
import { goTo } from "@/lib/session";

/** One click to a new account of one's own. Nothing about it is special for the backend. */
export function DemoAccess() {
  const [chosen, setChosen] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  // The buttons are disabled only after the next render. A second click can come before that.
  const started = useRef(false);

  async function enter(demo: DemoProfile) {
    if (started.current) return;
    started.current = true;
    setChosen(demo.label);
    setProblem(null);
    try {
      await api.signup(newDemoAccount(demo));
      forgetUser();
      goTo("/"); // the buttons stay disabled until the new page is there
    } catch (error) {
      started.current = false;
      setChosen(null);
      setProblem(messageOf(error));
    }
  }

  return (
    <section aria-labelledby="demo" className="tear mt-8 pt-6">
      <h2 id="demo" className="text-xl font-extrabold tracking-tight">Just looking? Try a demo</h2>
      <p className="mb-4 mt-1 text-muted">
        One click creates a fresh account with a fictional profile and its own cart. No password
        needed. After you log out, nobody can open it again.
      </p>
      <div className="space-y-2.5">
        {DEMO_PROFILES.map((demo) => (
          <Button
            key={demo.label} variant="quiet" className="w-full py-2.5 text-left"
            busy={chosen === demo.label} disabled={chosen !== null} onClick={() => void enter(demo)}
          >
            <span aria-hidden className="contents"><VegMark type={demo.veg ? "veg" : "nonveg"} /></span>
            <span className="min-w-0 flex-1">
              {demo.label} <span className="sr-only">demo:</span>
              <span className="figures block text-sm font-medium text-muted">{demo.details}</span>
            </span>
            <ArrowRight className="size-5 shrink-0" aria-hidden />
          </Button>
        ))}
      </div>
      {problem && <Alert className="mt-4">{problem}</Alert>}
    </section>
  );
}
