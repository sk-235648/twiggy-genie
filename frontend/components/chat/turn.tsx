"use client";

import { memo } from "react";

import { Approval } from "@/components/chat/approval";
import { DishOptions } from "@/components/chat/dish-options";
import { ToolTrace } from "@/components/chat/tool-trace";
import { Lamp } from "@/components/logo";
import { OrderCard } from "@/components/order/order-card";
import { Button } from "@/components/ui/button";
import type { EventOf } from "@/lib/api";
import { useConversation } from "@/lib/conversation";
import { useCountdown } from "@/lib/countdown";
import { STATUS } from "@/lib/format";
import { type Block, blocksOf, isCutOff, metricsOf, type Turn } from "@/lib/turns";

/** One message and everything that Genie did about it. Live answers and the history look alike. */
export const TurnView = memo(function TurnView({ turn, newest, options }: {
  turn: Turn;
  newest: boolean;
  options: EventOf<"options"> | null;
}) {
  const blocks = blocksOf(turn.events);
  const lastTools = blocks.findLast((block) => block.kind === "tools");
  return (
    <li className="space-y-4">
      {turn.text
        ? (
          <p className="ml-auto w-fit max-w-[85%] animate-rise whitespace-pre-wrap break-words rounded-2xl rounded-br-sm bg-ink px-4 py-2.5 text-paper">
            <span className="sr-only">You: </span>{turn.text}
          </p>
        )
        : <p className="ml-auto w-fit animate-rise rounded-full bg-leaf-soft px-3.5 py-1 text-sm font-semibold text-[#14592f]">You confirmed with the button</p>}
      <div className="space-y-4">
        <span className="sr-only">Genie:</span>
        {blocks.map((block) => (
          // Words about the progress change quickly. Fading in, they would hardly ever be readable.
          <div key={block.key} className={isProgress(block) ? undefined : "animate-rise"}>
            <BlockView
              block={block} turn={turn} newest={newest} options={options}
              metrics={block === lastTools ? metricsOf(turn) : null}
            />
          </div>
        ))}
        {newest && <StillWorking turn={turn} />}
        {isCutOff(turn) && (
          <p className="text-muted">This answer was interrupted here. Nothing more has happened.</p>
        )}
      </div>
    </li>
  );
});

const isProgress = (block: Block) =>
  block.kind === "tools" || (block.kind === "event" && block.event.type === "progress");

function BlockView({ block, turn, newest, options, metrics }: {
  block: Block;
  turn: Turn;
  newest: boolean;
  options: EventOf<"options"> | null;
  metrics: EventOf<"done">["metrics"] | null;
}) {
  // Plain text on purpose: whatever a model or a menu contains, it is never treated as HTML.
  if (block.kind === "text") return <p className="whitespace-pre-wrap text-[1.0625rem] leading-relaxed">{block.text}</p>;
  if (block.kind === "tools") return <ToolTrace calls={block.calls} metrics={metrics} />;
  const { event } = block;
  switch (event.type) {
    case "progress":
      return <Progress>{event.stage === "understanding" ? READING : "Choosing for you …"}</Progress>;
    case "options":
      return <DishOptions event={event} current={event === options} />;
    case "approval":
      return <Approval event={event} newest={newest} />;
    case "order":
      return <OrderInChat event={event} />;
    case "question":
      return <Question event={event} newest={newest} />;
    case "error":
      return <Problem event={event} text={turn.text} newest={newest} />;
  }
}

const READING = "Reading your message …";

function Progress({ children }: { children: string }) {
  return (
    <p className="flex items-center gap-2 font-medium text-muted">
      <Lamp className="size-8 text-ink" busy /> {children}
    </p>
  );
}

/** After a finished tool, the model can need seconds. Without a word, it would look stuck. */
function StillWorking({ turn }: { turn: Turn }) {
  const { status } = useConversation();
  const last = turn.events.at(-1)?.type;
  if (status !== "answering" || (last !== "tool_finished" && last !== "cart")) return null;
  return <Progress>{turn.text ? READING : "One moment …"}</Progress>;
}

function OrderInChat({ event: { order } }: { event: EventOf<"order"> }) {
  const { turns } = useConversation();
  const last = turns.flatMap((turn) => turn.events)
    .findLast((event) => event.type === "order" && event.order.order_id === order.order_id);
  // One live card per order. Earlier ones only say what the status was then.
  if (last?.type === "order" && last.order === order) return <div className="max-w-md pt-2"><OrderCard order={order} /></div>;
  return <p className="text-sm text-muted">Order {order.order_id} was: {STATUS[order.status].toLowerCase()}</p>;
}

function Question({ event, newest }: { event: EventOf<"question">; newest: boolean }) {
  const { say, status } = useConversation();
  return (
    <div className="space-y-3">
      <p className="font-display text-xl font-bold">{event.text}</p>
      {event.choices.length > 0 && (
        <ul className="flex flex-wrap gap-2">
          {event.choices.map((choice) => (
            <li key={choice}>
              <Button variant="quiet" size="small" disabled={!newest || status !== "ready"} onClick={() => say(choice)}>
                {choice}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {newest && <p className="text-sm text-muted">Or answer in your own words.</p>}
    </div>
  );
}

function Problem({ event, text, newest }: { event: EventOf<"error">; text: string | null; newest: boolean }) {
  const { say, status } = useConversation();
  // Only for a fresh answer. In the history, the waiting time is long over.
  const left = useCountdown(newest ? event.retry_after : null);
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-lg border-l-4 border-danger bg-danger-soft px-4 py-3">
      <p className="min-w-0 flex-1 basis-60">{event.message}</p>
      {/* The server allows it only if nothing was changed. Otherwise something could happen twice. */}
      {event.can_retry && newest && text && (
        <Button variant="quiet" size="small" disabled={left > 0 || status !== "ready"} onClick={() => say(text)}>
          {left > 0 ? `Try again in ${left} s` : "Try again"}
        </Button>
      )}
    </div>
  );
}
