"use client";

import { ArrowDown } from "lucide-react";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import { Composer } from "@/components/chat/composer";
import { Empty } from "@/components/chat/empty";
import { TurnView } from "@/components/chat/turn";
import { Lamp } from "@/components/logo";
import { Button } from "@/components/ui/button";
import { useCheckout } from "@/lib/checkout";
import { useConversation } from "@/lib/conversation";
import { latest, type Turn } from "@/lib/turns";

export function Chat() {
  const { turns, status, reload } = useConversation();
  const { box, end, atEnd, toEnd } = useFollow(turns);
  const newest = turns.at(-1);
  // The preview has taken the focus by now, because effects of inner components run first.
  const { reviewing, reviewed } = useCheckout();
  useEffect(() => { if (reviewing) reviewed(); }, [reviewing, reviewed]);
  // Numbers such as "option 2" always mean the latest suggestions.
  const options = latest(turns, "options");

  return (
    <div className="flex h-full flex-col">
      <h1 className="sr-only">Chat with Genie</h1>
      <div ref={box} className="relative min-h-0 flex-1 overflow-y-auto overscroll-contain">
        <div className="mx-auto flex min-h-full max-w-3xl flex-col px-4 pb-6 pt-5 sm:px-6">
          {status === "loading" && <Restoring />}
          {status !== "loading" && !turns.length && <Empty />}
          <ol className="space-y-8" aria-label="Conversation">
            {turns.map((turn) => (
              <TurnView key={turn.turn} turn={turn} newest={turn === newest} options={options} />
            ))}
          </ol>
          {status === "recovering" && (
            <p role="status" className="mt-6 flex items-center gap-2 text-muted">
              <Lamp className="size-8 text-ink" busy />
              Checking what Genie has done so far. Nothing is sent again.
            </p>
          )}
          {status === "failed" && (
            <div role="alert" className="mt-6 flex flex-wrap items-center gap-3 rounded-lg bg-danger-soft p-4">
              <p className="min-w-0 flex-1">
                <b className="block">The connection to Genie broke.</b>
                Your cart and orders are safe. Nothing is sent again by itself.
              </p>
              <Button variant="quiet" size="small" onClick={reload}>Load the chat again</Button>
            </div>
          )}
          <div ref={end} />
        </div>
      </div>
      <div className="relative">
        {!atEnd && turns.length > 0 && (
          <button
            type="button" onClick={toEnd} aria-label="Go to the latest message"
            className="absolute -top-13 left-1/2 grid size-10 -translate-x-1/2 animate-rise place-items-center rounded-full border border-line bg-card shadow-slip hover:bg-white"
          >
            <ArrowDown className="size-5" aria-hidden />
          </button>
        )}
        <Composer />
      </div>
      <Announcer turn={newest} busy={status === "answering"} />
    </div>
  );
}

function Restoring() {
  return (
    <div role="status" className="m-auto flex flex-col items-center gap-2 text-muted">
      <Lamp className="size-16 text-ink" busy />
      Finding your conversation …
    </div>
  );
}

/** Follow new content, unless the user has scrolled up to read. */
function useFollow(turns: Turn[]) {
  const box = useRef<HTMLDivElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const [atEnd, setAtEnd] = useState(true);
  const following = useRef(true);

  useEffect(() => {
    if (!box.current || !end.current) return;
    const observer = new IntersectionObserver(([entry]) => {
      following.current = entry?.isIntersecting ?? true;
      setAtEnd(following.current);
    }, { root: box.current, rootMargin: "0px 0px 120px 0px" });
    observer.observe(end.current);
    return () => observer.disconnect();
  }, []);

  const toEnd = useCallback(() => {
    box.current?.scrollTo({ top: box.current.scrollHeight, behavior: "smooth" });
  }, []);

  const count = useRef(0);
  useLayoutEffect(() => {
    // A new message always scrolls. After that, reading further up is not disturbed.
    if (turns.length !== count.current || following.current) {
      box.current?.scrollTo({ top: box.current.scrollHeight });
    }
    count.current = turns.length;
  }, [turns]);

  return { box, end, atEnd, toEnd };
}

/** Screen readers hear a complete answer once, not every piece of it. */
function Announcer({ turn, busy }: { turn: Turn | undefined; busy: boolean }) {
  let words = busy ? "Genie is answering." : "";
  if (!busy) {
    for (const event of turn?.events ?? []) {
      if (event.type === "text") words += `${event.delta} `;
      if (event.type === "options") words += `${event.options.length} suggestions. `;
      if (event.type === "approval") words += event.question;
      if (event.type === "question") words += event.text;
      if (event.type === "error") words += event.message;
    }
  }
  return <p className="sr-only" aria-live="polite">{words}</p>;
}
