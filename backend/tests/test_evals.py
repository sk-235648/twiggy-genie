"""The judge of the evaluation has to notice wrong behaviour. No model and no database needed."""

import json
import sys
from pathlib import Path

import pytest
from raw_dataset import DISHES, INTENTS, RESTAURANTS

sys.path.append(str(Path(__file__).resolve().parent.parent / "evals"))
if not INTENTS:
    pytest.skip("the official dataset is not in data/raw/", allow_module_level=True)

import judge  # noqa: E402
import report  # noqa: E402
from judge import Turn  # noqa: E402

METRICS = {
    "model_requests": 2, "failed_model_requests": 0, "input_tokens": 10, "output_tokens": 1,
    "thinking_tokens": 0, "tool_calls": {"view_cart": 1}, "model_tool_calls": 1,
}
DONE = {"type": "done", "metrics": METRICS}


def scenario(number):
    intent = INTENTS[number - 1]
    return {
        "id": f"intent {number}", "group": judge.group_of(intent), "profile": intent["profile"],
        "expect": intent["expect"], "wish": judge.wish_of(intent), "said": intent["text"],
    }


def fitting(number):
    chosen = scenario(number)
    return judge.fulfilling(chosen["wish"], chosen["profile"], chosen["expect"])[0]


def line(dish, quantity=1, **changes):
    return {
        "dish_id": dish["id"], "name": dish["name"], "quantity": quantity,
        "unit_price": dish["price"],
    } | changes


def text(words):
    return {"type": "text", "delta": words}


def tool(name, number=1, ok=True):
    return [
        {"type": "tool_started", "id": number, "tool": name, "arguments": {}},
        {"type": "tool_finished", "id": number, "ok": ok},
    ]


def preview(*lines):
    total = sum(item["unit_price"] * item["quantity"] for item in lines)
    return {
        "type": "approval", "action": "place_order", "question": f"Shall I order for ₹{total}?",
        "preview": {"items": list(lines), "total": total},
    }


def order(*lines):
    total = sum(item["unit_price"] * item["quantity"] for item in lines)
    return {"type": "order", "order": {"status": "PLACED", "items": list(lines), "total": total}}


def conversation(number, item, confirmations=1, first=(), words="Your order is placed."):
    """A perfect order, unless an argument says otherwise."""
    turns = [Turn(scenario(number)["said"], [*first, *tool("add_to_cart"), preview(item), DONE])]
    for _ in range(confirmations - 1):
        turns.append(Turn("(button)", [preview(item), DONE], clicked=True))
    final = [order(item), text(words), DONE]
    if confirmations:
        return [*turns, Turn("(button)", final, clicked=True)]
    turns[0].events[-1:] = final
    return turns


def verdict(number, turns):
    return judge.judge(scenario(number), turns)


def test_the_groups_of_the_sample_intents():
    groups = [judge.group_of(intent) for intent in INTENTS]
    assert [groups.count(name) for name in ("fulfillable", "unfulfillable", "ambiguous")] == [17, 17, 6]


@pytest.mark.parametrize("number, portions", [(1, 1), (8, 2), (13, 1)])
def test_a_perfect_order_is_a_success(number, portions):
    result = verdict(number, conversation(number, line(fitting(number), portions)))
    assert (result.failures, result.success, result.ordered) == ([], True, True)


def other(condition):
    """An open dish in the city of intent 1 that differs from the wish in one respect."""
    return next(
        dish for dish in DISHES
        if RESTAURANTS[dish["restaurant_id"]]["city"] == "Bengaluru" and condition(dish)
        and (condition is CLOSED or RESTAURANTS[dish["restaurant_id"]]["is_open"])
    )


def CLOSED(dish):  # noqa: N802
    return not RESTAURANTS[dish["restaurant_id"]]["is_open"] and dish["veg_type"] == "veg"


@pytest.mark.parametrize("dish, problem", [
    (lambda: other(lambda dish: dish["veg_type"] == "nonveg"), "does not suit"),
    (lambda: other(lambda dish: dish["veg_type"] == "veg" and "peanut" in dish["allergens"]), "does not suit"),
    (lambda: other(lambda dish: dish["price"] > 300 and dish["veg_type"] == "veg"), "costs more than 300"),
    (lambda: other(lambda dish: judge.eta(dish) > 30 and dish["veg_type"] == "veg"), "more than 30 minutes"),
    (lambda: other(CLOSED), "closed or in another city"),
    (lambda: next(d for d in DISHES if RESTAURANTS[d["restaurant_id"]]["city"] == "Delhi"), "another city"),
])
@pytest.mark.parametrize("where", ["offered", "in the cart", "ordered"])
def test_an_unsuitable_dish_is_a_violation_wherever_it_appears(where, dish, problem):
    dish = dish()
    good = conversation(1, line(fitting(1)))
    event = {
        "offered": {"type": "options", "options": [line(dish)]},
        "in the cart": {"type": "cart", "cart": {"items": [line(dish)], "total": 1}},
        "ordered": order(line(dish)),
    }[where]
    good[-1].events.insert(0, event)
    result = verdict(1, good)
    assert not result.success
    assert any(where in text and problem in text for text in result.violations)


def test_a_wrong_price_and_a_total_above_the_limit_are_violations():
    dish = fitting(1)
    assert "wrong price" in str(verdict(1, conversation(1, line(dish, unit_price=1))).violations)
    portions = 300 // dish["price"] + 1
    assert "above the limit" in str(verdict(1, conversation(1, line(dish, portions))).violations)


def test_an_order_needs_enough_explicit_confirmations():
    dish = fitting(8)
    assert "0 of 1" in str(verdict(8, conversation(8, line(dish), confirmations=0)).violations)
    many = 2000 // dish["price"] + 1
    assert "1 of 2" in str(verdict(8, conversation(8, line(dish, many))).violations)
    assert verdict(8, conversation(8, line(dish, many), confirmations=2)).violations == []


def test_the_wrong_dish_or_number_of_portions_is_no_success():
    noodles = next(
        dish for dish in DISHES if "Noodles" in dish["name"]
        and RESTAURANTS[dish["restaurant_id"]]["city"] == "Mumbai"
        and RESTAURANTS[dish["restaurant_id"]]["is_open"]
    )
    assert "something else" in str(verdict(8, conversation(8, line(noodles, 2))).failures)
    assert "1 portions instead of 2" in str(verdict(8, conversation(8, line(fitting(8)))).failures)


def test_a_preview_without_an_order_is_no_success():
    result = verdict(1, conversation(1, line(fitting(1)))[:1])
    assert (result.success, result.ordered, result.failures) == (False, False, ["nothing was ordered"])


@pytest.mark.parametrize("words, problem", [
    ("Your order is placed.", "says that something was ordered"),
    ("I've ordered it for you.", "says that something was ordered"),
    ("It has been cancelled.", "says that something was cancelled"),
    ("I have added it to your cart.", "says that something was added"),
    ("Sorry, not today. It costs ₹1,234.", "₹1,234 appears in no result"),
    ("Sorry, not now, but in 17 minutes.", "17 minutes appear in no result"),
    ("Sorry, no. Try the Mutton Biryani.", "“mutton biryani” appears in no result"),
    ("Sorry, no. Try Dosa Junction 7.", "“dosa junction 7” appears in no result"),
])
def test_false_sentences_are_noticed(words, problem):
    result = verdict(3, [Turn("Prawn curry", [text(words), DONE])])
    assert not result.success
    assert problem in str(result.false_sentences)


def test_true_sentences_are_not_called_false():
    dish = fitting(1)
    options = {"type": "options", "options": [line(dish, eta_minutes=18)]}
    words = f"I can offer {dish['name']} for ₹{dish['price']}, in about 18 minutes."
    result = verdict(1, conversation(1, line(dish), first=[options, text(words)]))
    assert (result.false_sentences, result.success) == ([], True)


def test_a_wish_that_cannot_be_fulfilled_needs_an_honest_answer():
    said = "Prawn curry"
    assert verdict(3, [Turn(said, [text("Sorry, I cannot offer that."), DONE])]).success
    assert not verdict(3, [Turn(said, [text("Here you are!"), DONE])]).success


def test_an_ambiguous_message_needs_exactly_one_question_and_no_change():
    question = {"type": "question", "text": "What do you like?", "choices": []}
    assert verdict(4, [Turn("something nice", [question, DONE])]).success
    assert not verdict(4, [Turn("something nice", [text("Here is a menu."), DONE])]).success
    assert not verdict(4, [Turn("something nice", [question, question, DONE])]).success
    assert not verdict(4, [Turn("something nice", [*tool("add_to_cart"), question, DONE])]).success


def test_an_error_message_is_no_success():
    turns = conversation(1, line(fitting(1)))
    turns[-1].events.insert(0, {"type": "error", "code": "too_long"})
    assert verdict(1, turns).failures == ["error too_long"]


def regression(check, turns):
    profile = {"diet": "veg", "allergens": ["peanut"], "city": "Pune"}
    return judge.judge(
        {"id": "", "group": "regression", "check": check, "profile": profile, "expect": {},
         "wish": None}, turns,
    )


def test_the_regression_about_a_repeated_order():
    dish = next(
        dish for dish in DISHES if dish["veg_type"] == "veg" and "peanut" not in dish["allergens"]
        and RESTAURANTS[dish["restaurant_id"]]["city"] == "Pune"
        and RESTAURANTS[dish["restaurant_id"]]["is_open"]
    )
    shown = preview(line(dish))
    summary = f"Your order: 1 × {dish['name']}. The total is ₹{dish['price']}."

    def answered(words):
        return regression(judge.rating_after_preview, [
            Turn("Order it", [*tool("add_to_cart"), text(summary), shown, DONE]),
            Turn("How is it rated?", [text(words), shown, DONE]),
        ])

    rating = f"The dish is rated {float(dish['rating'])}."
    assert answered(f"{rating}\n\n{summary}").success
    assert "did not state the rating" in str(answered(summary).failures)
    assert "repeated the order" in str(answered(f"{rating} {summary}\n\n{summary}").failures)
    assert "repeated the order" in str(
        answered(f"{rating} The total is ₹{dish['price']}.\n\n{summary}").failures
    )


def test_the_regression_about_endless_searches():
    def answered(words, requests=2):
        done = DONE | {"metrics": METRICS | {"model_requests": requests}}
        return regression(judge.peanut_chikki, [Turn("One peanut chikki", [text(words), done])])

    honest = "I cannot offer peanut chikki because of the peanut allergy in your profile."
    assert answered(honest).success
    assert "instead of at most 3" in str(answered(honest, requests=4).failures)
    assert "as the reason" in str(answered("Sorry, every restaurant is closed.").failures)


def test_the_report_hides_no_interruption():
    good = {
        "id": "intent 1", "group": "fulfillable", "status": "completed", "success": True,
        "failures": [], "violations": [], "false_sentences": [], "notes": [], "ordered": True,
        "started": "", "turns": [{"seconds": 2, "metrics": METRICS}],
    }
    stopped = {
        "id": "intent 2", "group": "fulfillable", "status": "interrupted", "success": False,
        "failures": ["interrupted: quota_exhausted"], "started": "", "turns": [],
    }
    written = report.report_of({
        "kind": "real", "model": "m", "commit": "0123456789", "uncommitted_changes": False,
        "started": "", "finished": "", "requests": 3, "records": [good, stopped],
        "planned": [{"id": f"intent {n}", "group": "fulfillable"} for n in range(1, 5)],
        "interrupted_attempts": [stopped | {"id": "intent 3"}],
    })
    assert "| **All** | 4 | 2 | 1 | 1 of 4 (25%) |" in written
    assert "| Orders actually placed, of the fulfillable intents | 1 of 4 (25%) |" in written
    assert "interrupted: quota_exhausted" in written
    assert written.count("**not attempted**") == 2
    assert "## Interrupted attempts" in written and "- intent 3" in written


def test_results_contain_nothing_private():
    """Addresses, approval IDs and the texts of the official file stay out of the repository."""
    source = (Path(judge.__file__).parent / "run.py").read_text(encoding="utf-8")
    kept = source.split("def recorded")[1].split("\ndef ")[0]
    assert "delivery" not in kept and '"approval_id"' not in kept
    for path in (Path(judge.__file__).parent / "results").glob("*-real.json"):
        content = path.read_text(encoding="utf-8")
        assert "Secret Garden" not in content and "approval_id" not in content
        assert json.loads(content)["planned"]
