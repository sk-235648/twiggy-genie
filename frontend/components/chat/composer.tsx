"use client";

import clsx from "clsx";
import { ArrowUp, Square } from "lucide-react";
import { useEffect, useRef } from "react";

import { useConversation } from "@/lib/conversation";
import { useCountdown } from "@/lib/countdown";

const MAX = 1000;

export function Composer() {
  const { draft, setDraft, say, stop, status, notice } = useConversation();
  const input = useRef<HTMLTextAreaElement>(null);
  const answering = status === "answering";
  const canSend = status === "ready" && draft.trim().length > 0;

  // As high as its text, up to the limit in the style.
  useEffect(() => {
    if (!input.current) return;
    input.current.style.height = "auto";
    input.current.style.height = `${input.current.scrollHeight}px`;
  }, [draft]);

  const submit = () => { if (canSend) say(draft, true); };
  return (
    <div className="border-t border-line bg-paper px-3 pb-[max(0.625rem,env(safe-area-inset-bottom))] pt-3 sm:px-6">
      <form
        className="mx-auto max-w-3xl"
        onSubmit={(event) => { event.preventDefault(); submit(); }}
      >
        {notice && <NoticeView key={notice.text + notice.retryAfter} text={notice.text} seconds={notice.retryAfter} />}
        <div className="flex items-end gap-2 rounded-2xl border-2 border-ink/80 bg-white p-1.5 pl-4 transition focus-within:border-deep">
          <label htmlFor="message" className="sr-only">Message to Genie</label>
          <textarea
            ref={input} id="message" rows={1} value={draft} maxLength={MAX}
            placeholder="Tell Genie what you feel like eating"
            className="max-h-40 min-h-11 flex-1 resize-none bg-transparent py-2.5 text-base outline-none placeholder:text-muted/80"
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              // Not while an input method is still composing a word, for example in Hindi.
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                submit();
              }
            }}
          />
          {answering
            ? (
              <button
                type="button" onClick={stop} aria-label="Stop the answer" title="Stop"
                className="grid size-11 shrink-0 place-items-center rounded-xl bg-ink text-paper transition hover:bg-ink/85"
              >
                <Square className="size-4 fill-current" aria-hidden />
              </button>
            )
            : (
              <button
                type="submit" disabled={!canSend} aria-label="Send" title="Send"
                className={clsx(
                  "grid size-11 shrink-0 place-items-center rounded-xl transition",
                  canSend ? "bg-orange text-ink hover:bg-[#ff7d33] active:translate-y-px" : "bg-sand text-muted",
                )}
              >
                <ArrowUp className="size-5" strokeWidth={3} aria-hidden />
              </button>
            )}
        </div>
        <p className="mt-1.5 text-balance px-1 text-center text-[0.8125rem] leading-snug text-muted">
          {draft.length > MAX - 100
            ? <span className="figures font-semibold text-ink">{MAX - draft.length} characters left</span>
            : "Google may use messages to improve its AI. Don’t share private details."}
        </p>
      </form>
    </div>
  );
}

function NoticeView({ text, seconds }: { text: string; seconds: number | null }) {
  const left = useCountdown(seconds);
  return (
    <p role="alert" className="mb-2 animate-rise rounded-lg bg-sand px-3.5 py-2 text-sm font-medium">
      {text}{left > 0 && <span className="figures"> You can send again in {left} s.</span>}
    </p>
  );
}
