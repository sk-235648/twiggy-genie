"use client";

import clsx from "clsx";
import { Check, ChevronDown, CircleAlert, LoaderCircle } from "lucide-react";

import type { Metrics } from "@/lib/api";
import { argumentTexts, count, duration, TOOLS } from "@/lib/format";
import type { ToolCall } from "@/lib/turns";

/** What Genie did, in plain words. Opened, it shows the exact MCP calls. */
export function ToolTrace({ calls, metrics }: { calls: ToolCall[]; metrics: Metrics | null }) {
  return (
    <ul className="space-y-0.5 border-l-2 border-line pl-3">
      {calls.map((call) => <li key={call.id}><Call call={call} /></li>)}
      {metrics && metrics.model_requests > 0 && (
        <li className="figures py-0.5 text-sm text-muted">
          {count(metrics.model_requests, "AI request")} · {(metrics.input_tokens + metrics.output_tokens + metrics.thinking_tokens).toLocaleString("en-IN")} tokens · {duration(metrics.total_ms)} in total
        </li>
      )}
    </ul>
  );
}

function Call({ call }: { call: ToolCall }) {
  const { result } = call;
  const words = TOOLS[call.tool] ?? { doing: call.tool, done: call.tool };
  const conditions = argumentTexts(call.arguments);
  return (
    <details className="group text-sm">
      <summary className="flex min-h-8 list-none items-start gap-2 rounded py-1 hover:text-deep">
        <span className="mt-0.5 shrink-0">
          {!result && <LoaderCircle className="size-4 animate-spin text-deep" aria-hidden />}
          {result?.ok && <Check className="size-4 text-leaf" strokeWidth={3} aria-hidden />}
          {result && !result.ok && <CircleAlert className="size-4 text-danger" aria-hidden />}
        </span>
        <span className="min-w-0">
          <span className="font-semibold">{!result ? `${words.doing} …` : result.ok ? words.done : `${words.doing}: refused`}</span>
          {conditions.length > 0 && <span className="text-muted"> · {conditions.join(", ")}</span>}
          {result && <span className="figures whitespace-nowrap text-muted"> · {duration(result.duration_ms)}</span>}
        </span>
        <ChevronDown className="mt-0.5 size-4 shrink-0 text-muted transition group-open:rotate-180" aria-hidden />
      </summary>
      <dl className="mb-2 ml-6 mt-1 grid animate-fade grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 rounded-lg bg-sand px-3 py-2">
        <dt className="text-muted">MCP tool</dt>
        <dd><code className="font-mono text-[0.8125rem]">{call.tool}</code></dd>
        <dt className="text-muted">Decided by</dt>
        <dd>{call.by === "model" ? "The AI model" : "The application"}</dd>
        <dt className="text-muted">Input</dt>
        <dd><code className="whitespace-pre-wrap break-words font-mono text-[0.8125rem]">{JSON.stringify(call.arguments, null, 1)}</code></dd>
        <dt className="text-muted">Result</dt>
        <dd className={clsx("break-words", result && !result.ok && "font-medium text-danger")}>{result?.summary ?? "Running"}</dd>
      </dl>
    </details>
  );
}
