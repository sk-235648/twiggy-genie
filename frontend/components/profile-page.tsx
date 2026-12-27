"use client";

import { Check, Copy, KeyRound, LogOut } from "lucide-react";
import { useState } from "react";

import { ProfileFields, readProfile } from "@/components/profile-fields";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Alert } from "@/components/ui/field";
import { api, ApiError, type McpToken, messageOf } from "@/lib/api";
import { useCart } from "@/lib/cart";
import { day } from "@/lib/format";
import { MCP_URL } from "@/lib/mcp";
import { useSession } from "@/lib/session";

export function ProfilePage() {
  const { profile, logout } = useSession();
  const [problem, setProblem] = useState<string | null>(null);
  return (
    <div className="mx-auto grid max-w-5xl grid-cols-[minmax(0,1fr)] gap-x-14 gap-y-12 px-4 py-8 sm:px-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <section aria-labelledby="profile">
        <h1 id="profile" className="text-3xl font-extrabold tracking-tight sm:text-4xl">Your food profile</h1>
        <p className="mb-6 mt-1 text-muted">Logged in as <span className="break-all">{profile.email}</span></p>
        <ProfileForm />
        <div className="tear mt-8 space-y-3 pt-5 sm:hidden">
          <Button variant="quiet" onClick={() => void logout().catch((error) => setProblem(messageOf(error)))}>
            <LogOut className="size-4" aria-hidden /> Log out
          </Button>
          {problem && <Alert>{problem}</Alert>}
        </div>
      </section>
      <Connect />
    </div>
  );
}

function ProfileForm() {
  const { profile, updateProfile } = useSession();
  const { refresh } = useCart();
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const changes = readProfile(event.currentTarget);
    setBusy(true);
    setSaved(false);
    setProblem(null);
    setErrors({});
    try {
      await updateProfile(changes);
      setSaved(true);
      void refresh(); // a dish in the cart may no longer fit
    } catch (error) {
      if (error instanceof ApiError) setErrors(error.fields);
      setProblem(messageOf(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={save} onChange={() => setSaved(false)} className="space-y-5">
      <ProfileFields profile={profile} errors={errors} />
      {problem && <Alert>{problem}</Alert>}
      <div className="flex items-center gap-4">
        <Button type="submit" busy={busy}>Save changes</Button>
        {saved && (
          <p role="status" className="flex animate-fade items-center gap-1.5 font-semibold text-leaf">
            <Check className="size-5" strokeWidth={3} aria-hidden /> Saved
          </p>
        )}
      </div>
    </form>
  );
}

/** A personal token for other AI assistants. The chat on this website never uses it. */
function Connect() {
  const [token, setToken] = useState<McpToken | null>(null);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const settings = JSON.stringify({
    mcpServers: {
      "twiggy-genie": {
        url: MCP_URL, headers: { Authorization: `Bearer ${token?.token ?? "<your token>"}` },
      },
    },
  }, null, 2);

  async function create() {
    setBusy(true);
    setProblem(null);
    try {
      setToken(await api.createMcpToken());
      setAsking(false);
    } catch (error) {
      setProblem(messageOf(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="connect" className="space-y-5">
      <div>
        <h2 id="connect" className="text-2xl font-extrabold tracking-tight">Order from your own assistant</h2>
        <p className="mt-1 text-muted">
          Cursor and other apps that support MCP can search, fill this cart and order, with the
          same rules for your diet, allergens and limits.
        </p>
      </div>
      <ol className="space-y-5">
        <li>
          <h3 className="mb-1.5 font-bold">1. Create your token</h3>
          {token
            ? (
              <div className="animate-fade space-y-2">
                <CopyBox label="Token" text={token.token} />
                <p className="text-sm font-medium">
                  Copy it now, it is shown only once. It works until {day(token.expires_at)} and can
                  do everything here that you can. Never share it.
                </p>
              </div>
            )
            : (
              <Button variant="quiet" onClick={() => setAsking(true)}>
                <KeyRound className="size-4" aria-hidden /> Create token
              </Button>
            )}
        </li>
        <li>
          <h3 className="mb-1.5 font-bold">2. Add this server</h3>
          <CopyBox label="Server address" text={MCP_URL} />
        </li>
        <li>
          <h3 className="mb-1.5 font-bold">3. Or copy the settings, for example for Cursor</h3>
          <CopyBox label="Settings" text={settings} />
          <p className="mt-2 text-sm text-muted">
            The app must be able to send a fixed header. Apps that only support OAuth cannot connect.
          </p>
        </li>
      </ol>
      <Dialog
        open={asking} onOpenChange={setAsking} title="Create a new token?"
        description="If you created one before, it stops working. Your login here is not affected."
      >
        {problem && <Alert className="mb-3">{problem}</Alert>}
        <div className="flex flex-wrap gap-2 pt-2">
          <Button busy={busy} onClick={() => void create()}>Create token</Button>
          <Button variant="quiet" onClick={() => setAsking(false)}>Not now</Button>
        </div>
      </Dialog>
    </section>
  );
}

function CopyBox({ label, text }: { label: string; text: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  return (
    <div className="relative rounded-lg border border-line bg-card">
      <pre className="overflow-x-auto p-3.5 pr-14 font-mono text-[0.8125rem] leading-relaxed" tabIndex={0} aria-label={label}>{text}</pre>
      <button
        type="button" aria-label={`Copy: ${label}`} title="Copy"
        className="absolute right-1 top-1 grid size-10 place-items-center rounded-md bg-card text-muted transition hover:bg-sand hover:text-ink"
        onClick={() => {
          navigator.clipboard.writeText(text).then(() => setState("copied"), () => setState("failed"));
          setTimeout(() => setState("idle"), 2000);
        }}
      >
        {state === "copied" ? <Check className="size-4 text-leaf" strokeWidth={3} aria-hidden /> : <Copy className="size-4" aria-hidden />}
      </button>
      <span role="status" className="sr-only">{state === "copied" ? "Copied" : state === "failed" ? "Could not copy" : ""}</span>
    </div>
  );
}
