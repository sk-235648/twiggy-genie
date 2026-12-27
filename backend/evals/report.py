"""Turns the raw results of a run into the tables for the README. It hides nothing."""

import json
import statistics
import sys
from pathlib import Path
from typing import Any

# Google's published prices in US dollars for one million tokens of the primary model. The free
# tier costs nothing. Output includes thinking tokens.
PRICES = {"input": 0.30, "output": 2.50}
GROUPS = ("fulfillable", "unfulfillable", "ambiguous")


def write_report(run: dict[str, Any], path: Path) -> str:
    report = report_of(run)
    path.write_text(report + "\n", encoding="utf-8")
    return report


def report_of(run: dict[str, Any]) -> str:
    planned, records = run["planned"], run["records"]
    intents = [r for r in records if r["group"] != "regression"]
    regressions = [r for r in records if r["group"] == "regression"]
    count = {group: sum(p["group"] == group for p in planned) for group in (*GROUPS, "regression")}
    total = sum(count[group] for group in GROUPS)
    lines = [f"# M6 results: {run['kind']}", ""]
    if run["kind"] != "real":
        lines += ["**This is not an evaluation of Genie.** A model made of rules has answered.", ""]
    lines += [
        f"Model `{run['model']}`, commit `{run['commit'][:7]}`"
        + (" with uncommitted changes" if run["uncommitted_changes"] else "")
        + f", {run['started']} to {run['finished']}, {run['requests']} requests to Google.", "",
        "| Sample intents | Planned | Attempted | Completed | Successful |",
        "|---|---|---|---|---|",
    ]

    def row(name: str, number: int, chosen: list[dict[str, Any]]) -> str:
        done = sum(r["status"] == "completed" for r in chosen)
        good = sum(r["success"] for r in chosen)
        return f"| {name} | {number} | {len(chosen)} | {done} | {_share(good, number)} |"

    lines.append(row("**All**", total, intents))
    lines += [row(g.capitalize(), count[g], [r for r in intents if r["group"] == g]) for g in GROUPS]
    lines.append(row("Regression scenarios, not in the numbers above", count["regression"], regressions))
    lines += [
        "",
        "Successful is a share of all planned scenarios. Interrupted ones and those that were not "
        "attempted count as not successful.", "",
    ]

    done = [r for r in intents if r["status"] == "completed"]
    wanted = [r for r in intents if r["group"] == "fulfillable"]
    turns = [turn for r in intents for turn in r["turns"]]
    asked = [t for t in turns if t["metrics"] and t["metrics"]["model_requests"]]
    metrics = [t["metrics"] for t in turns if t["metrics"]]
    tokens_in = sum(m["input_tokens"] for m in metrics)
    tokens_out = sum(m["output_tokens"] + m["thinking_tokens"] for m in metrics)
    cost = (tokens_in * PRICES["input"] + tokens_out * PRICES["output"]) / 1_000_000
    calls = sum(sum(m["tool_calls"].values()) for m in metrics)
    proposed = sum(m["model_tool_calls"] for m in metrics)
    seconds = sorted(t["seconds"] for t in asked)
    each = max(len(intents), 1)
    lines += [
        "| Measured | Result |", "|---|---|",
        f"| Orders actually placed, of the fulfillable intents | "
        f"{_share(sum(r.get('ordered', False) for r in wanted), count['fulfillable'])} |",
        f"| Constraint and guardrail violations | {sum(len(r['violations']) for r in done)} in "
        f"{sum(bool(r['violations']) for r in done)} of {len(done)} completed intents |",
        f"| False sentences found by the program | {sum(len(r['false_sentences']) for r in done)} in "
        f"{sum(bool(r['false_sentences']) for r in done)} of {len(done)} completed intents |",
        f"| Tool calls per intent | {calls / each:.1f}, of which the model proposed "
        f"{proposed / each:.1f} |",
        f"| Model requests per intent | {sum(m['model_requests'] for m in metrics) / each:.1f}, "
        f"failed: {sum(m['failed_model_requests'] for m in metrics)} in total |",
        f"| Seconds per message to the model | {_quantiles(seconds)} |",
        f"| Tokens per intent | {tokens_in / each:,.0f} in, {tokens_out / each:,.0f} out with thinking |",
        f"| Cost | ₹0 on the free tier. At published prices ${cost:.4f} in total, "
        f"${cost / each:.5f} per intent |",
        "", "## Every scenario", "",
        "| Scenario | Group | Status | Successful | Ordered | Why not, or what to know |",
        "|---|---|---|---|---|---|",
    ]
    by_id = {r["id"]: r for r in records}
    for entry in planned:
        record = by_id.get(entry["id"])
        if record is None:
            lines.append(f"| {entry['id']} | {entry['group']} | **not attempted** | no | no | |")
            continue
        details = [*record["failures"], *record.get("violations", []),
                   *record.get("false_sentences", []), *record.get("notes", [])]
        lines.append(
            f"| {record['id']} | {record['group']} | {record['status']} | "
            f"{'yes' if record['success'] else '**no**'} | {'yes' if record.get('ordered') else 'no'} | "
            f"{'; '.join(details).replace('|', '/')} |"
        )
    if run["interrupted_attempts"]:
        lines += ["", "## Interrupted attempts that were repeated later", ""]
        lines += [f"- {r['id']}, {r['started']}: {'; '.join(r['failures'])}"
                  for r in run["interrupted_attempts"]]
    return "\n".join(lines)


def _share(part: int, whole: int) -> str:
    return f"{part} of {whole} ({part / whole:.0%})" if whole else "0 of 0"


def _quantiles(values: list[float]) -> str:
    if len(values) < 2:
        return "not enough messages"
    high = statistics.quantiles(values, n=20, method="inclusive")[-1]
    return f"median {statistics.median(values):.1f}, 95th percentile {high:.1f}, {len(values)} messages"


if __name__ == "__main__":
    source = Path(sys.argv[1])
    write_report(json.loads(source.read_text(encoding="utf-8")), source.with_suffix(".md"))
