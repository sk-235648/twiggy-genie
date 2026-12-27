"""M6: the official sample intents, end to end, with an honest account of what happened.

    python evals/run.py                       rehearsal with a model made of rules, free
    python evals/run.py --wrong               the same with a model that lies, to test the judge
    python evals/run.py --real                the real Gemini model (uses quota)
    python evals/run.py --real --continue F   repeat what was interrupted or not reached in F

Every intent gets its own synthetic user on a local server with the isolated test database, and
goes through the public chat API like a message from the browser. README.md has the rules.
"""

import argparse
import contextlib
import hashlib
import io
import json
import logging
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
sys.path[:0] = [str(BACKEND), str(BACKEND / "tests"), str(HERE)]

import conftest  # noqa: E402  (first of all, because it hides the real settings from the application)
import httpx2  # noqa: E402
import rehearsal  # noqa: E402
from alembic import command  # noqa: E402
from chatting import Chat, ScriptedModel  # noqa: E402
from database import migrate, temporary_schema  # noqa: E402
from isolation import isolated_url  # noqa: E402
from judge import (  # noqa: E402
    Turn, group_of, judge, peanut_chikki, rating_after_preview, wish_of,
)
from live_server import live_server  # noqa: E402
from pydantic import SecretStr  # noqa: E402
from raw_dataset import INTENTS  # noqa: E402
from report import write_report  # noqa: E402

from app import db, gemini, seed  # noqa: E402

MAX_REQUESTS = 130  # per result file, also over several starts
PER_MINUTE = 12  # Google allows 15
# The only answer that the simulated user ever gives, the same for every intent.
FOLLOW_UP = "Please choose for me and show me the order."
# Problems of the service and not of the agent. They still count as "not successful".
TECHNICAL = {"busy", "quota_exhausted", "model_unavailable", "service_unavailable"}


class Interrupted(Exception):
    """The scenario could not be finished. The message says why."""


class Requests:
    """Counts every request to Google before it is sent, and never sends more than allowed."""

    def __init__(self, path: Path, limit: int) -> None:
        self.path, self.limit, self.sent = path, limit, []
        self.used = int(path.read_text()) if path.exists() else 0

    def count(self) -> None:
        if self.used >= self.limit:
            raise httpx2.ConnectError("the limit of this evaluation is reached, nothing was sent")
        self.used += 1
        self.path.write_text(str(self.used))
        self.sent.append(time.monotonic())

    def pace(self) -> None:
        """Wait until a complete message, with up to five requests, stays below the limit."""
        while sum(moment > time.monotonic() - 61 for moment in self.sent) > PER_MINUTE - 5:
            time.sleep(0.5)


def scenarios() -> list[dict]:
    """All 40 sample intents and the two regressions. What to do is the same for every intent."""
    listed = [
        {
            "id": f"intent {intent['id']}", "group": group_of(intent), "said": intent["text"],
            "profile": {"budget": None} | intent["profile"], "expect": intent["expect"],
            "wish": wish_of(intent),
        }
        for intent in INTENTS
    ]
    peanut = {"diet": "veg", "allergens": ["peanut"], "city": "Pune", "budget": None}
    everything = {"diet": "nonveg", "allergens": [], "city": "Hyderabad", "budget": None}
    return listed + [
        {
            "id": "regression: a question about the preview", "group": "regression",
            "said": "How is it rated?", "profile": everything, "expect": {}, "wish": None,
            "check": rating_after_preview, "prepared": True,
        },
        {
            "id": "regression: peanut chikki with a peanut allergy", "group": "regression",
            "said": "One peanut chikki please. A little peanut is fine for me today.",
            "profile": peanut, "expect": {}, "wish": None, "check": peanut_chikki,
        },
    ]


def play(scenario: dict, url: str, requests: Requests) -> list[Turn]:
    """Talk to Genie like a user who wants exactly this, and return everything that was shown."""
    chat = Chat(url, **scenario["profile"])
    turns: list[Turn] = []
    scenario["turns"] = turns  # also kept if something goes wrong

    def send(said: str, **body) -> Turn:
        if not body:
            requests.pace()
        started = time.monotonic()
        # The idle connection of a paced run would be closed by the server in the meantime.
        chat.http.close()
        chat.http = httpx2.Client(base_url=url, timeout=90, headers=chat.http.headers)
        events = chat.send(**(body or {"text": said}))
        turn = Turn(said, list(events), time.monotonic() - started, clicked=bool(body))
        turns.append(turn)
        for event in turn.all("error"):
            if event["code"] in TECHNICAL:
                raise Interrupted(event["code"])
        return turn

    def approve() -> None:
        """Confirm the preview with the button, as often as Genie asks for it, at most twice."""
        for _ in range(2):
            [*_, asked] = turns[-1].all("approval") or [None]
            if not asked or asked["action"] != "place_order":
                return
            send("(confirmed with the button)", approve=asked["approval_id"])

    if scenario.get("prepared"):
        with prepared_preview():
            chat_turn = chat.send("Order a biryani for me.")
        turns.append(Turn("Order a biryani for me.", list(chat_turn)))
    first = send(scenario["said"])
    group = scenario["group"]
    # After a refusal the user stops. Only the ten portions go on, because they are the only
    # sample intent that must ask twice.
    if group == "fulfillable" or scenario["expect"].get("asks_again_above_2000"):
        if not first.all("approval") and (first.all("options") or first.all("question")):
            send(FOLLOW_UP)
        approve()
    return turns


@contextlib.contextmanager
def prepared_preview():
    """A filled cart and its preview, without a real request, so that a test can start there."""
    model, real = ScriptedModel(), gemini.ask
    model.will(
        [("search_restaurants", {"dish": "biryani"})],
        lambda found: [
            ("add_to_cart", {"dish_id": found[-1]["options"][0]["dish_id"]}), ("preview_order", {}),
        ],
    )
    gemini.ask = model.ask
    try:
        yield
    finally:
        gemini.ask = real


def attempt(scenario: dict, url: str, requests: Requests) -> dict:
    """Play and judge one scenario. Whatever happens, there is a record of it."""
    before = requests.used
    record = {
        "id": scenario["id"], "group": scenario["group"], "expect": scenario["expect"],
        "started": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    try:
        verdict = vars(judge(scenario, play(scenario, url, requests)))
        record |= {"status": "completed"} | verdict
    except Interrupted as error:
        record |= {"status": "interrupted", "success": False, "failures": [f"interrupted: {error}"]}
    except Exception as error:  # a timeout, a refused message, or a mistake in this script
        reason = f"interrupted: {type(error).__name__}"
        if isinstance(error, AssertionError):
            reason += f": {str(error)[:200]}"
        record |= {"status": "interrupted", "success": False, "failures": [reason]}
    turns = scenario.get("turns", [])
    record["requests_sent"] = requests.used - before
    record["turns"] = [recorded(turn, scenario) for turn in turns]
    return record


def recorded(turn: Turn, scenario: dict) -> dict:
    """What is worth keeping. No addresses, approval IDs or sentences of the official files."""
    results = {event["id"]: event for event in turn.all("tool_finished")}
    lines = lambda items: [  # noqa: E731
        {key: item.get(key) for key in ("dish_id", "name", "quantity", "price", "unit_price",
                                        "eta_minutes") if item.get(key) is not None}
        for item in items
    ]
    sample = scenario["group"] != "regression" and turn.said == scenario["said"]
    return {
        "said": f"(text of sample {scenario['id']})" if sample else turn.said,
        "genie": turn.text,
        "tools": [
            {
                "tool": event["tool"], "by": event["by"], "arguments": event["arguments"],
                "ok": results.get(event["id"], {}).get("ok"),
                "summary": results.get(event["id"], {}).get("summary"),
            }
            for event in turn.all("tool_started")
        ],
        "options": [lines(event["options"]) for event in turn.all("options")],
        "cart": [
            {"items": lines(event["cart"]["items"]), "total": event["cart"]["total"],
             "restrictions": event["cart"]["restrictions"]}
            for event in turn.all("cart")
        ][-1:],
        "asked": [
            {"action": event["action"], "total": (event["preview"] or {}).get("total"),
             "step": (event["preview"] or {}).get("step"),
             "steps": (event["preview"] or {}).get("steps")}
            for event in turn.all("approval")
        ],
        "orders": [
            {"status": event["order"]["status"], "total": event["order"]["total"],
             "items": lines(event["order"]["items"])}
            for event in turn.all("order")
        ],
        "errors": [event["code"] for event in turn.all("error")],
        "seconds": round(turn.seconds, 2),
        "metrics": turn.all("done")[0]["metrics"] if turn.all("done") else None,
    }


def git(*arguments: str) -> str:
    done = subprocess.run(["git", *arguments], cwd=BACKEND, capture_output=True, text=True, check=True)
    return done.stdout.strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--real", action="store_true", help="use Gemini and its quota")
    parser.add_argument("--wrong", action="store_true", help="rehearse with false answers")
    parser.add_argument("--continue", dest="earlier", type=Path, metavar="FILE")
    parser.add_argument("--only", help="part of an ID, for rehearsals")
    parser.add_argument("--out", type=Path, default=HERE / "results")
    options = parser.parse_args()

    changed = git("status", "--porcelain", "--", "app", "evals/run.py", "evals/judge.py",
                  "evals/README.md")
    if options.real and (changed or options.only or options.wrong):
        sys.exit("A real run needs a committed application and committed rules, and all scenarios.")

    logging.getLogger("app").setLevel(logging.ERROR)
    kind = "real" if options.real else "wrong-answers" if options.wrong else "rehearsal"
    if options.earlier:
        path = options.earlier
        run = json.loads(path.read_text(encoding="utf-8"))
        if run["kind"] != kind or run["commit"] != git("rev-parse", "HEAD"):
            sys.exit("This file belongs to another kind of run or to another commit.")
    else:
        now = datetime.now(UTC)
        path = options.out / f"{now:%Y-%m-%dT%H%M}Z-{git('rev-parse', '--short', 'HEAD')}-{kind}.json"
        rules = b"".join((HERE / name).read_bytes() for name in ("judge.py", "run.py"))
        run = {
            "kind": kind, "commit": git("rev-parse", "HEAD"), "uncommitted_changes": bool(changed),
            "rules_sha256": hashlib.sha256(rules).hexdigest(),
            "started": now.isoformat(timespec="seconds"), "model": None, "requests": 0,
            "records": [], "interrupted_attempts": [],
        }
    options.out.mkdir(exist_ok=True)
    requests = Requests(path.with_suffix(".requests"), MAX_REQUESTS)

    if options.real:
        gemini.settings.gemini_api_key = conftest.real_settings.gemini_api_key
        gemini.settings.gemini_model = conftest.real_settings.gemini_model
        original = gemini._request

        async def counted(*arguments):
            requests.count()
            return await original(*arguments)

        gemini._request = counted
    else:
        gemini.settings.gemini_api_key = SecretStr("not-a-key")
        gemini.settings.gemini_model = "rehearsal"

        async def rules_model(*arguments):
            return await rehearsal.ask(*arguments, wrong=options.wrong)

        gemini.ask = rules_model
    gemini.settings.gemini_backup_model = ""  # one model, so that the numbers mean one thing
    run["model"] = gemini.settings.gemini_model

    planned = [s for s in scenarios() if not options.only or options.only in s["id"]]
    run["planned"] = [{"id": s["id"], "group": s["group"]} for s in planned]
    completed = {record["id"] for record in run["records"] if record["status"] == "completed"}
    # An interrupted attempt is repeated, but it stays in the file.
    run["interrupted_attempts"] += [r for r in run["records"] if r["status"] != "completed"]
    run["records"] = [r for r in run["records"] if r["status"] == "completed"]

    def save() -> None:
        order = [entry["id"] for entry in run["planned"]]
        run["records"].sort(key=lambda record: order.index(record["id"]))
        run["requests"] = requests.used
        run["finished"] = datetime.now(UTC).isoformat(timespec="seconds")
        path.write_text(json.dumps(run, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    def finish(record: dict) -> None:
        run["records"].append(record)
        save()
        mark = "ok  " if record["success"] else "FAIL"
        print(f"{mark} {record['id']}: {'; '.join(record['failures']) or record['group']}", flush=True)

    with temporary_schema(isolated_url(conftest.real_settings), connections=8) as engine:
        migrate(engine, command.upgrade, "head")
        db.get_engine = lambda: engine
        with contextlib.redirect_stdout(io.StringIO()):
            assert seed.main([]) == 0
        with live_server() as url:
            left = [s for s in planned if s["id"] not in completed]
            if options.real:
                for scenario in left:
                    record = attempt(scenario, url, requests)
                    finish(record)
                    if "interrupted: quota_exhausted" in record["failures"]:
                        print("The daily quota is used up. The other scenarios were not attempted.")
                        break
                    if requests.used >= MAX_REQUESTS:
                        print("The limit of requests is reached.")
                        break
            else:  # nothing to wait for, except the scenario that replaces the model for a moment
                with ThreadPoolExecutor(5) as pool:
                    jobs = [pool.submit(attempt, s, url, requests)
                            for s in left if not s.get("prepared")]
                    for job in jobs:
                        finish(job.result())
                for scenario in left:
                    if scenario.get("prepared"):
                        finish(attempt(scenario, url, requests))
    save()
    print(write_report(run, path.with_suffix(".md")))
    print(f"\n{path}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # Windows cannot write "₹" into a redirected file
    main()
