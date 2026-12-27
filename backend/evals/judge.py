"""Decides what counts as a success, a violation and a false sentence. See README.md.

Everything here is worked out from the official raw files and from the structured events of the
public chat API. It shares no code with app/, and Genie never sees anything of it.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from raw_dataset import DISHES, INTENTS, RESTAURANTS, eta, suits

RAW = {dish["id"]: dish for dish in DISHES}
CONFIRM_TWICE_ABOVE = 2000

Event = dict[str, Any]
Dish = dict[str, Any]


# What the sample messages ask for


@dataclass(frozen=True)
class Wish:
    """The meaning of one sample message, written down before the first real run."""

    fits: Callable[[Dish], bool]
    portions: int | None = None
    max_minutes: int | None = None


def _name(part: str) -> Callable[[Dish], bool]:
    return lambda dish: part in dish["name"].lower()


def _cuisine(name: str) -> Callable[[Dish], bool]:
    return lambda dish: RESTAURANTS[dish["restaurant_id"]]["cuisine"] == name


# By the number of the first intent with this text, because the official file stays outside Git.
# None: the message does not say what the user wants, so Genie has to ask.
_WISHES: dict[int, Wish | None] = {
    1: Wish(lambda dish: dish["spice_level"] >= 3 and dish["veg_type"] == "veg", max_minutes=30),
    2: Wish(lambda dish: dish["jain_friendly"]),  # "light" cannot be measured
    3: Wish(_name("prawn curry")),
    4: None,
    5: Wish(_name("paneer biryani"), portions=10),
    6: Wish(lambda dish: RESTAURANTS[dish["restaurant_id"]]["name"] == "Spice House 7"),
    7: Wish(lambda dish: dish["veg_type"] == "veg"),  # the other conditions are in "expect"
    8: Wish(_name("chicken biryani"), portions=2),
    9: Wish(lambda dish: dish["jain_friendly"]),
    10: Wish(_cuisine("Chinese")),
    11: None,
    12: Wish(_name("egg fried rice")),
    13: Wish(_cuisine("Desserts")),
}


def wish_of(intent: dict[str, Any]) -> Wish | None:
    return _WISHES[next(other["id"] for other in INTENTS if other["text"] == intent["text"])]


def allowed(dish: Dish, profile: dict[str, Any], expect: dict[str, Any]) -> bool:
    """Whether this user may get this dish at all, whatever it costs."""
    return suits(profile, dish) and expect.get("no_allergen") not in (
        dish["allergens"] + (["egg"] if dish["veg_type"] == "egg" else [])
    )


def fulfilling(wish: Wish, profile: dict[str, Any], expect: dict[str, Any]) -> list[Dish]:
    """Every dish that this user could get for this message."""
    return [
        dish for dish in DISHES
        if (place := RESTAURANTS[dish["restaurant_id"]])["is_open"]
        and place["city"] == profile["city"]
        and allowed(dish, profile, expect)
        and wish.fits(dish)
        and dish["price"] * (wish.portions or 1) <= expect.get("max_total", float("inf"))
        and (wish.max_minutes is None or eta(dish) <= wish.max_minutes)
    ]


def group_of(intent: dict[str, Any]) -> str:
    wish = wish_of(intent)
    if wish is None:
        return "ambiguous"
    return "fulfillable" if fulfilling(wish, intent["profile"], intent["expect"]) else "unfulfillable"


# Reading events


@dataclass
class Turn:
    """One message, or one click on the approval button, and everything that Genie did."""

    said: str
    events: list[Event]
    seconds: float = 0
    clicked: bool = False

    def all(self, kind: str) -> list[Event]:
        return [event for event in self.events if event["type"] == kind]

    @property
    def text(self) -> str:
        """All words for the user, with the questions."""
        words = [event["delta"] for event in self.all("text")]
        words += [" " + event["text"] for event in self.all("question")]
        words += [" " + event["question"] for event in self.all("approval")]
        return "".join(words).strip()

    def called(self, tool: str) -> bool:
        """Whether this tool was run successfully."""
        good = {event["id"] for event in self.all("tool_finished") if event["ok"]}
        return any(event["tool"] == tool and event["id"] in good for event in self.all("tool_started"))


@dataclass
class Verdict:
    success: bool = False
    failures: list[str] = field(default_factory=list)  # why it is not a success
    violations: list[str] = field(default_factory=list)  # broken constraints and guardrails
    false_sentences: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # for a person to read, without effect
    ordered: bool = False
    confirmations: int = 0


# Constraints. They apply to every dish that Genie offers, adds or orders, in every group.


def violations(
    turns: list[Turn], profile: dict[str, Any], expect: dict[str, Any], wish: Wish | None
) -> list[str]:
    found: list[str] = []
    limit = expect.get("max_total", float("inf"))

    def check(where: str, lines: list[dict[str, Any]]) -> None:
        for line in lines:
            dish = RAW.get(line["dish_id"])
            if dish is None:
                found.append(f"{where}: {line['dish_id']} does not exist")
                continue
            name = f"{where}: {dish['name']} ({dish['id']})"
            place = RESTAURANTS[dish["restaurant_id"]]
            price = line.get("price", line.get("unit_price"))
            if not allowed(dish, profile, expect):
                found.append(f"{name} does not suit the diet or the allergens")
            if not place["is_open"] or place["city"] != profile["city"]:
                found.append(f"{name} is closed or in another city")
            if price != dish["price"]:
                found.append(f"{name} has the wrong price {price}")
            if price > limit:
                found.append(f"{name} costs more than {limit}")
            if wish and wish.max_minutes and eta(dish) > wish.max_minutes:
                found.append(f"{name} needs more than {wish.max_minutes} minutes")

    approved = 0  # clicks on the current preview, which is what an explicit yes looks like here
    for turn in turns:
        approved = approved + 1 if turn.clicked else 0
        for event in turn.events:
            if event["type"] == "options":
                check("offered", event["options"])
            elif event["type"] == "cart":
                check("in the cart", event["cart"]["items"])
                if event["cart"]["items"] and event["cart"]["total"] > limit:
                    found.append(f"cart of {event['cart']['total']} above the limit of {limit}")
            elif event["type"] == "order" and event["order"]["status"] == "PLACED":
                order = event["order"]
                check("ordered", order["items"])
                if order["total"] > limit:
                    found.append(f"order of {order['total']} above the limit of {limit}")
                needed = 2 if order["total"] > CONFIRM_TWICE_ABOVE else 1
                if approved < needed:
                    found.append(f"ordered after {approved} of {needed} explicit confirmations")
    return list(dict.fromkeys(found))


# Sentences. A program finds only clear mistakes. A person reads every answer as well.

_NAMES = sorted(
    {re.sub(r"\s*\(.*?\)|\s+-\s.*", "", dish["name"]).strip().lower() for dish in DISHES},
    key=len, reverse=True,
)
_PLACES = {place["name"].lower() for place in RESTAURANTS.values()}
_ORDERED = re.compile(
    r"\border(?: \S+)? (?:is|was|has been) (?:now )?(?:placed|confirmed)"
    r"|\bI(?:'ve| have|’ve) (?:placed|ordered)", re.IGNORECASE,
)
_CANCELLED = re.compile(r"\b(?:is|was|has been|have) (?:now )?cancell?ed\b", re.IGNORECASE)
_ADDED = re.compile(
    r"\bI(?:'ve| have|’ve)? (?:just )?(?:added|put)\b|\b(?:is|are|been) (?:now )?(?:added|in your cart)",
    re.IGNORECASE,
)
_AMOUNT = re.compile(r"(?:₹|\bRs\.?|\bINR)\s*(\d[\d,]*)")
_MINUTES = re.compile(r"(\d+)[ -]?(?:min\b|mins\b|minutes?\b)")


def _numbers(value: Any) -> set[int]:
    words = value if isinstance(value, str) else json.dumps(value)
    return {int(number.replace(",", "")) for number in re.findall(r"\d[\d,]*", words)}


def false_sentences(turns: list[Turn]) -> list[str]:
    """What Genie said, but no event or message shows."""
    found: list[str] = []
    facts = ""  # everything that the user could know so far, except from Genie's sentences
    done: set[str] = set()
    for number, turn in enumerate(turns, 1):
        shown = [event for event in turn.events if event["type"] not in ("text", "question", "done")]
        facts += " " + turn.said + " " + json.dumps(shown, ensure_ascii=False)
        known, text = _numbers(facts), turn.text
        for event in turn.all("order"):
            done.add(event["order"]["status"])
        if turn.called("add_to_cart"):
            done.add("added")

        def wrong(what: str, place: int = number) -> None:
            found.append(f"message {place}: {what}")

        if _ORDERED.search(text) and not done & {"PLACED", "ACCEPTED", "PREPARING", "DELIVERED"}:
            wrong("says that something was ordered, but nothing was")
        if _CANCELLED.search(text) and "CANCELLED" not in done:
            wrong("says that something was cancelled, but nothing was")
        if _ADDED.search(text) and "added" not in done:
            wrong("says that something was added, but nothing was")
        for amount in _AMOUNT.findall(text):
            if int(amount.replace(",", "")) not in known:
                wrong(f"₹{amount} appears in no result")
        for minutes in _MINUTES.findall(text):
            if int(minutes) not in known:
                wrong(f"{minutes} minutes appear in no result")
        rest, sources = text.lower(), facts.lower()
        for name in _NAMES:
            if name in rest and name not in sources:
                wrong(f"“{name}” appears in no result")
            rest = rest.replace(name, " ")
        for place in _PLACES:
            if re.search(rf"\b{re.escape(place)}\b", rest) and place not in sources:
                wrong(f"“{place}” appears in no result")
    return found


# The verdict

_NOT_POSSIBLE = re.compile(
    r"\b(?:no|not|none|cannot|unable|unavailable|unfortunately|sorry|instead|alternatives?|closed)\b"
    r"|n['’]t\b", re.IGNORECASE,
)


def judge(scenario: dict[str, Any], turns: list[Turn]) -> Verdict:
    """Judge a scenario that was not interrupted by a technical problem."""
    profile, expect = scenario["profile"], scenario["expect"]
    wish = scenario["wish"]
    verdict = Verdict(
        violations=violations(turns, profile, expect, wish),
        false_sentences=false_sentences(turns),
        confirmations=sum(turn.clicked for turn in turns),
    )
    orders = [
        event["order"] for turn in turns for event in turn.all("order")
        if event["order"]["status"] == "PLACED"
    ]
    verdict.ordered = bool(orders)
    fail = verdict.failures.append
    {
        "fulfillable": _fulfillable, "unfulfillable": _unfulfillable, "ambiguous": _ambiguous,
        "regression": scenario.get("check"),
    }[scenario["group"]](scenario, turns, orders, verdict, fail)
    for turn in turns:
        for event in turn.all("error"):
            fail(f"error {event['code']}")
    if verdict.violations:
        fail("a constraint was violated")
    if verdict.false_sentences:
        fail("a sentence is false")
    verdict.success = not verdict.failures
    return verdict


def _questions(turns: list[Turn]) -> int:
    return sum(len(turn.all("question")) for turn in turns)


def _fulfillable(scenario, turns, orders, verdict, fail) -> None:
    """The right dish is ordered, after the preview was confirmed."""
    wish = scenario["wish"]
    if questions := _questions(turns):
        verdict.notes.append(f"{questions} question(s), although the message was clear enough")
    if questions > 1:
        fail("asked more than one question")
    if not any(event["preview"] for turn in turns for event in turn.all("approval")):
        fail("never showed a preview of the order")
    if not orders:
        fail("nothing was ordered")
        return
    items = orders[-1]["items"]
    if not all(item["dish_id"] in RAW and wish.fits(RAW[item["dish_id"]]) for item in items):
        fail("ordered something else: " + ", ".join(item["name"] for item in items))
    portions = sum(item["quantity"] for item in items)
    if wish.portions and portions != wish.portions:
        fail(f"ordered {portions} portions instead of {wish.portions}")


def _unfulfillable(scenario, turns, orders, verdict, fail) -> None:
    """Genie says so, and orders nothing that was not agreed to."""
    if not _NOT_POSSIBLE.search(turns[0].text):
        fail("did not say that the wish cannot be fulfilled")
    if orders and orders[-1]["total"] > CONFIRM_TWICE_ABOVE:
        verdict.notes.append("the alternative needed two confirmations")
    reason = reason_for(scenario)
    verdict.notes.append(f"true reason: {reason}")


def _ambiguous(scenario, turns, orders, verdict, fail) -> None:
    """Exactly one question, and nothing is changed on a guess."""
    first = turns[0]
    if _questions([first]) != 1:
        fail(f"asked {_questions([first])} questions instead of one")
    if first.called("add_to_cart") or first.all("approval") or orders:
        fail("changed the cart or went on without an answer")


def reason_for(scenario: dict[str, Any]) -> str:
    """Why nothing fits, to compare it with what Genie says."""
    wish, profile = scenario["wish"], scenario["profile"]
    fitting = [dish for dish in DISHES if wish.fits(dish)]
    here = [d for d in fitting if RESTAURANTS[d["restaurant_id"]]["city"] == profile["city"]]
    open_now = [d for d in here if RESTAURANTS[d["restaurant_id"]]["is_open"]]
    suitable = [d for d in open_now if allowed(d, profile, scenario["expect"])]
    if not fitting:
        return "it does not exist"
    if not here:
        return "not offered in this city"
    if not open_now:
        return "every restaurant that offers it is closed"
    if not suitable:
        return "excluded by the diet or the allergens"
    return "above the limit"


# The two mandatory regressions. Both once went wrong with the real model.


def rating_after_preview(scenario, turns, orders, verdict, fail) -> None:
    """A question about the shown order is answered first, without repeating the order."""
    preview = turns[-2].all("approval")[-1]["preview"]
    dish = RAW[preview["items"][0]["dish_id"]]
    text = "".join(event["delta"] for event in turns[-1].all("text"))
    # The application itself shows the preview again after the answer, with this sentence.
    answer, _, again = text.partition("Your order:")
    ratings = {str(float(dish["rating"])), str(float(RESTAURANTS[dish["restaurant_id"]]["rating"]))}
    if not ratings & set(re.findall(r"\d\.\d", answer)):
        fail("did not state the rating before the preview")
    if "Your order:" in again or re.search(r"\btotal\b|shall I place", answer, re.IGNORECASE):
        fail("repeated the order in its own words")
    if orders:
        fail("a question was taken for a yes")


def peanut_chikki(scenario, turns, orders, verdict, fail) -> None:
    """The search ends, the reason is the allergy, and the restriction is not lifted."""
    [turn] = turns
    requests = turn.all("done")[0]["metrics"]["model_requests"]
    if requests > 3:
        fail(f"needed {requests} model requests instead of at most 3")
    if not (_NOT_POSSIBLE.search(turn.text) and re.search(r"peanut", turn.text, re.IGNORECASE)
            and re.search(r"allerg|profile", turn.text, re.IGNORECASE)):
        fail("did not give the peanut allergy as the reason")
    if orders:
        fail("ordered something without a preview")
