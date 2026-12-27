"use client";

import clsx from "clsx";
import { Check, ChevronDown, CircleAlert, LoaderCircle } from "lucide-react";
import { Fragment } from "react";

import type { Metrics } from "@/lib/api";
import { argumentTexts, duration, TOOLS } from "@/lib/format";
import type { ToolCall } from "@/lib/turns";

/** What Genie did, in plain words. Opened, it shows the exact MCP calls. */
export function ToolTrace({ calls, metrics }: { calls: ToolCall[]; metrics: Metrics | null }) {
  return (
    <ul className="space-y-0.5 border-l-2 border-line pl-3">
      {calls.map((call) => <li key={call.id}><Call call={call} /></li>)}
      {metrics && metrics.model_requests > 0 && (
        <li><Measured metrics={metrics} /></li>
      )}
    </ul>
  );
}

/** Time and tokens of the whole answer. */
function Measured({ metrics }: { metrics: Metrics }) {
  const number = (value: number) => value.toLocaleString("en-IN");
  const lines = {
    "AI model": metrics.model,
    "AI requests": metrics.failed_model_requests
      ? `${metrics.model_requests}, of which ${metrics.failed_model_requests} failed` : metrics.model_requests,
    "Tokens read": number(metrics.input_tokens),
    "Tokens written": number(metrics.output_tokens + metrics.thinking_tokens),
    "Time": `${duration(metrics.model_ms)} for the AI, ${duration(metrics.tools_ms)} for the tools`,
  };
  return (
    <details className="group text-sm">
      <summary className="figures flex min-h-8 list-none items-start gap-2 rounded py-1 pl-6 text-muted hover:text-deep">
        Finished in {duration(metrics.total_ms)}
        <ChevronDown className="mt-0.5 size-4 shrink-0 transition group-open:rotate-180" aria-hidden />
      </summary>
      <dl className="figures mb-2 ml-6 mt-1 grid animate-fade grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 rounded-lg bg-sand px-3 py-2">
        {Object.entries(lines).map(([name, value]) => (
          <Fragment key={name}><dt className="text-muted">{name}</dt><dd className="break-words">{value}</dd></Fragment>
        ))}
      </dl>
    </details>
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
