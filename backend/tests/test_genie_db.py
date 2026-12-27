"""Chats with Genie from the HTTP request to the order: the real server, MCP tools and database.

Only the AI model is scripted. So these tests prove what the application guarantees whatever a
model does. They say nothing about how well a real model understands people.
"""

import json
import threading
import time

import httpx2
import pytest
from sqlalchemy.exc import OperationalError

import raw_dataset
from app import conversations, db, gemini, mcp_server, prompt
from app.config import settings
from app.models import ALLERGENS, User
from chatting import Chat, Events, ScriptedModel, parse, results
from commerce import at_the_same_time, new_user, put, quantities, sql, view
from live_server import live_server

ORDER = "Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian."


@pytest.fixture
def model(monkeypatch):
    scripted = ScriptedModel()
    monkeypatch.setattr(gemini, "ask", scripted.ask)
    monkeypatch.setattr(gemini, "is_configured", lambda: True)
    monkeypatch.setattr(settings, "chat_messages_per_minute", 1000)
    yield scripted
    assert not scripted.answers, "the application asked the model less often than expected"


@pytest.fixture(scope="module")
def server(kitchens):
    with live_server() as url:
        yield url


@pytest.fixture
def chat(server, model):
    return Chat(server)


def order_count(chat):
    return sql("SELECT count(*) FROM orders WHERE user_id = :id", id=chat.user_id)[0][0]


def fill(chat, dish_id="DOSA", quantity=1):
    """Put a dish in the cart without the chat, like on the website."""
    return put(chat.user_id, dish_id, quantity)


def preview(chat, model, text="order it"):
    model.will([("preview_order", {})])
    return chat.send(text)


# The example from the assessment


def test_the_official_example_from_the_first_message_to_the_order(official_catalogue, model):
    def choose_first(found):
        return [
            ("add_to_cart", {"dish_id": found[-1]["options"][0]["dish_id"]}),
            ("preview_order", {}),
        ]

    # The model forgets every condition when it fills the cart. The application does not.
    model.will(
        [("search_restaurants", {
            "min_spice": 3, "max_price": 299, "max_eta_minutes": 30, "vegetarian_only": True,
            "exclude_allergens": ["peanut"],
        })],
        choose_first,
    )
    with live_server() as url:
        chat = Chat(url, city="Bengaluru")
        events = chat.send(ORDER)

        assert events.tools == ["view_cart", "search_restaurants", "add_to_cart", "preview_order"]
        assert all(event["ok"] for event in events.all("tool_finished"))
        options = events.one("options")["options"]
        assert [option["number"] for option in options] == list(range(1, len(options) + 1))
        for option in options:
            assert option["price"] <= 299 and option["spice_level"] >= 3
            assert option["eta_minutes"] <= 30 and option["veg_type"] == "veg"
            assert "peanut" not in option["allergens"]
        shown = events.one("approval")
        assert (shown["action"], shown["preview"]["steps"]) == ("place_order", 1)
        assert [item["dish_id"] for item in shown["preview"]["items"]] == [options[0]["dish_id"]]
        assert shown["preview"]["restrictions"] == {
            "max_total": 299, "vegetarian_only": True, "jain_only": False,
            "exclude_allergens": ["peanut"],
        }
        assert options[0]["name"] in events.text and f"₹{options[0]['price']}" in events.text
        metrics = events[-1]["metrics"]
        assert (metrics["model_requests"], metrics["model_tool_calls"]) == (2, 3)
        assert metrics["tool_calls"] == {
            "view_cart": 1, "search_restaurants": 1, "add_to_cart": 1, "preview_order": 1,
        }
        assert order_count(chat) == 0

        placed = chat.approve(events)

        # The approval needs no model, and the order is the one that was shown.
        assert len(model.requests) == placed[-1]["metrics"]["model_requests"] + 2 == 2
        assert placed.tools == ["place_order", "view_cart"]
        order = placed.one("order")["order"]
        assert order["status"] == "PLACED"
        assert order["total"] == shown["preview"]["total"]
        assert order["order_id"] in placed.text
        assert placed.cart["items"] == []
        assert order_count(chat) == 1

        # The browser can show the same again after a reload.
        history = chat.history()
        assert (history["turn"], history["busy"], history["approval_id"]) == (2, False, None)
        assert [turn["text"] for turn in history["messages"]] == [ORDER, None]
        assert Events(history["messages"][0]["events"]).text == events.text
        for turn, streamed in zip(history["messages"], (events, placed), strict=True):
            without_text = [e for e in streamed if e["type"] not in ("text", "progress")]
            assert [e for e in turn["events"] if e["type"] != "text"] == without_text

        # Neither side sees what it does not need.
        [(secret,)] = sql(
            "SELECT id FROM order_confirmations WHERE user_id = :id", id=chat.user_id
        )
        for everything in (str(events), str(placed), str(history), model.everything()):
            assert secret not in everything
        for private in (chat.email, "Secret Garden"):
            assert private not in model.everything()
        assert "place_order" not in [tool["name"] for tool in model.requests[0]["tools"]]


# Conversations over several messages


def test_a_conversation_about_one_cart(chat, model):
    model.will([("search_restaurants", {"max_price": 200})], ["Here are some dishes."])
    found = chat.send("show me what you have")
    second = found.one("options")["options"][1]
    assert found.text == "Here are some dishes."
    assert second["dish_id"] in ("DOSA", "IDLI", "MINT", "NOODLES", "OMELETTE")

    # "The second one" and "it" mean the same dish for the user, the model and the database.
    model.will(
        lambda _: [("add_to_cart", {"dish_id": model.state()["options"][1]["dish_id"]})],
        ["Added."],
    )
    assert [item["dish_id"] for item in chat.send("the second one").cart["items"]] == [
        second["dish_id"]
    ]
    model.will(
        lambda _: [("add_to_cart", {
            "dish_id": model.state()["last_added_dish_id"], "mode": "set", "quantity": 2,
        })],
        ["Two now."],
    )
    doubled = chat.send("make it two")
    assert doubled.cart["total"] == 2 * second["price"]
    # Earlier messages reach the model as plain text.
    earlier = [step["content"][-1]["text"] for step in model.requests[-1]["steps"][:4]]
    assert earlier == [
        "show me what you have", "Here are some dishes.", "the second one", "Added.",
    ]

    other = "DOSA" if second["restaurant_id"] == "K1" and second["dish_id"] != "DOSA" else None
    if other is None:
        other = "MINT" if second["restaurant_id"] == "K1" else "IDLI"
    model.will(
        [("get_menu", {"restaurant_id": second["restaurant_id"]})],
        ["The total is unchanged."],
        lambda _: [("add_to_cart", {
            "dish_id": second["dish_id"].lower(), "mode": "set", "quantity": 0,
        })],
        ["Removed."],
    )
    chat.send("what else do they have?")
    assert chat.send("remove it").cart["items"] == []
    assert "last_added_dish_id" not in chat_state(chat, model)
    assert order_count(chat) == 0


def chat_state(chat, model):
    model.will(["Nothing."])
    chat.send("hm")
    return model.state()


def test_swapping_keeps_the_quantity_and_a_refused_swap_changes_nothing(chat, model):
    fill(chat, "PANEER", 2)
    model.will([("add_to_cart", {"dish_id": "NOODLES", "replace_dish_id": "PANEER"})], ["Swapped."])
    refused = chat.send("swap it for something without milk")
    # The model guessed an ID that no tool has returned in this chat.
    assert "unknown_dish" in str(model.requests[-1])
    assert refused.tools == ["view_cart"]
    assert quantities(view(chat.user_id)) == {"PANEER": 2}

    model.will(
        [("get_menu", {"restaurant_id": "K1", "dish": "noodles"})],
        [("add_to_cart", {"dish_id": "NOODLES", "replace_dish_id": "PANEER"})],
        ["Swapped."],
    )
    chat.send("swap the paneer for noodles, please")
    assert quantities(view(chat.user_id)) == {"NOODLES": 2}


def test_a_vague_request_gets_one_question_and_an_empty_cart(chat, model):
    model.will([("ask_user", {"question": "What do you like?", "choices": ["Spicy", "Sweet"]})])

    events = chat.send("something nice")

    assert events.one("question") == {
        "type": "question", "text": "What do you like?", "choices": ["Spicy", "Sweet"],
    }
    assert events.tools == ["view_cart"]
    assert chat.history()["approval_id"] is None
    # The next message is understood as the answer.
    model.will(["Let me see."])
    chat.send("Spicy")
    assert model.requests[-1]["steps"][1]["content"][0]["text"] == "What do you like?"


# Approvals


def test_only_a_yes_to_the_current_preview_orders(chat, model):
    fill(chat)
    first = preview(chat, model)
    # A question is answered, and then the application shows the preview with a new button.
    model.will(["About ten minutes."])
    second = chat.send("how long will it take?")
    assert "no longer valid" in model.state()["note"]
    assert second.text.startswith("About ten minutes.\n\nYour order: 1 × Dosa from Test Kitchen.")

    old = chat.post(approve=first.one("approval")["approval_id"])
    assert (old.status_code, old.json()["code"]) == (409, "approval_outdated")
    # An "ok" shows it once more, without asking the model.
    requests = len(model.requests)
    third = chat.send("ok")
    assert len(model.requests) == requests and "clear yes" in third.text
    # A change means that the user does not want this order.
    model.will([("add_to_cart", {"dish_id": "DOSA", "mode": "set", "quantity": 2})], ["Done."])
    chat.send("yes, but make it two")
    model.will(["What would you like?"])
    chat.send("yes")  # nothing is waiting for a yes now
    assert order_count(chat) == 0

    last = preview(chat, model)
    assert last.one("approval")["preview"]["total"] == 200
    assert chat.send("yes please").one("order")["order"]["total"] == 200
    for approval in (first, second, third, last):
        assert chat.post(approve=approval.one("approval")["approval_id"]).status_code == 409
    assert order_count(chat) == 1


def test_an_order_above_2000_rupees_needs_two_messages(chat, model):
    fill(chat, "FEAST", 3)
    first = preview(chat, model)
    assert [first.one("approval")["preview"][key] for key in ("step", "steps")] == [1, 2]
    assert "two separate confirmations" in first.text

    second = chat.send("yes")
    assert second.tools == ["place_order", "view_cart", "preview_order"]
    assert [second.one("approval")["preview"][key] for key in ("step", "steps")] == [2, 2]
    assert "Nothing is ordered yet" in second.text
    assert order_count(chat) == 0
    # The first button, and the first message sent once more
    assert chat.post(approve=first.one("approval")["approval_id"]).status_code == 409
    assert chat.post(turn=chat.turn, text="yes").status_code == 409
    assert order_count(chat) == 0

    assert chat.approve(second).one("order")["order"]["total"] == 3000
    assert order_count(chat) == 1


def test_simultaneous_approvals_create_one_order(kitchens, chat, model):
    fill(chat)
    approval = preview(chat, model).one("approval")["approval_id"]

    answers = at_the_same_time(kitchens, *[lambda: chat.post(approve=approval) for _ in range(4)])

    assert sorted(answer.status_code for answer in answers) == [200, 409, 409, 409]
    assert order_count(chat) == 1


@pytest.mark.parametrize("change", ["the cart changed", "the preview expired"])
def test_a_yes_to_an_outdated_preview_orders_nothing(chat, model, change):
    fill(chat)
    shown = preview(chat, model)
    if change == "the cart changed":
        fill(chat, "DOSA", 3)
    else:
        sql("UPDATE order_confirmations SET expires_at = now() WHERE user_id = :id",
            id=chat.user_id)

    again = chat.approve(shown)

    assert "nothing was ordered" in again.text.lower()
    assert order_count(chat) == 0
    total = 300 if change == "the cart changed" else 100
    assert again.one("approval")["preview"]["total"] == total
    assert chat.approve(again).one("order")["order"]["total"] == total


def test_a_limit_is_raised_only_after_a_yes(chat, model):
    fill(chat, "MINT")
    model.will(
        [("get_menu", {"restaurant_id": "K1", "max_price": 1000})],
        [("add_to_cart", {"dish_id": "PANEER"})],
        ["Added."],
    )
    # The model does not pass on the limit, but the application found it in the message.
    assert chat.send("add paneer, 300 in total at most: max 300 total").cart["restrictions"][
        "max_total"
    ] == 300

    raising = {"dish_id": "FEAST", "lift_restrictions": ["max_total"], "max_total": 1500}
    model.will([("add_to_cart", raising), ("preview_order", {})])
    asked = chat.send("add a feast")
    question = asked.one("approval")
    assert (question["action"], question["preview"]) == ("add_to_cart", None)
    assert question["question"] == (
        "Shall I raise the limit of ₹300 for this order to ₹1,500 and add 1 × Feast from Test "
        "Kitchen?"
    )
    assert asked.tools == ["view_cart"]
    model.will(["All right."])
    chat.send("no")
    assert "Shall I raise the limit" in model.state()["note"]
    assert view(chat.user_id).restrictions.max_total == 300

    model.will([("add_to_cart", raising), ("preview_order", {})])
    done = chat.approve(chat.send("add a feast after all"))
    assert done.tools == ["view_cart", "add_to_cart", "preview_order"]
    assert done.cart["restrictions"]["max_total"] == 1500
    assert done.one("approval")["preview"]["total"] == 1251


def test_another_restaurant_empties_the_cart_only_after_a_yes(chat, model):
    fill(chat, "DOSA", 2)
    model.will(
        [("search_restaurants", {"dish": "idli"})],
        [("add_to_cart", {"dish_id": "IDLI", "quantity": 3})],
    )
    asked = chat.send("three idlis")
    assert asked.one("approval")["question"] == (
        "Shall I empty your cart (2 × Dosa from Test Kitchen) and add 3 × Idli from Second Kitchen?"
    )
    assert quantities(view(chat.user_id)) == {"DOSA": 2}

    # The user changes the cart on the website, so the question is about another cart now.
    fill(chat, "DOSA", 4)
    assert "has changed" in chat.approve(asked).text
    assert quantities(view(chat.user_id)) == {"DOSA": 4}

    model.will([("add_to_cart", {"dish_id": "IDLI", "quantity": 3, "start_new_cart": True})])
    done = chat.approve(chat.send("three idlis, start over"))
    assert quantities(view(chat.user_id)) == {"IDLI": 3}
    assert done.text == "Done. The total is now ₹270."


def test_tracking_and_cancelling(chat, model):
    model.will([("track_order", {})], ["You have no orders yet."])
    assert chat.send("where is my order?").all("order") == []
    fill(chat)
    order_id = chat.approve(preview(chat, model)).one("order")["order"]["order_id"]

    model.will([("track_order", {})], ["It was just placed."])
    assert chat.send("where is my order?").one("order")["order"]["status"] == "PLACED"
    assert model.requests[-1]["steps"][-1]["type"] == "function_result"
    model.will([("cancel_order", {"order_id": order_id})])
    asked = chat.send("cancel it")
    assert asked.tools == ["view_cart", "track_order"]
    assert order_id in asked.one("approval")["question"]
    assert sql("SELECT cancelled_at FROM orders WHERE id = :id", id=order_id) == [(None,)]
    assert chat.send("yes, cancel it").one("order")["order"]["status"] == "CANCELLED"

    fill(chat)
    late = chat.approve(preview(chat, model)).one("order")["order"]["order_id"]
    sql("UPDATE orders SET placed_at = placed_at - interval '100 seconds' WHERE id = :id", id=late)
    model.will([("cancel_order", {"order_id": late})])
    refused = chat.send("cancel that one too")
    assert refused.all("approval") == []
    assert "can no longer be cancelled, because its status is preparing" in refused.text


# Questions about the order


def test_a_question_is_answered_before_the_preview_returns(chat, model):
    fill(chat)
    old = preview(chat, model)

    def ask(text, *answers):
        """Ask instead of approving. The old button must be useless, whatever happens."""
        nonlocal old
        model.will(*answers)
        events = chat.send(text)
        outdated = chat.post(approve=old.one("approval")["approval_id"])
        assert (outdated.status_code, outdated.json()["code"]) == (409, "approval_outdated")
        assert order_count(chat) == 0
        old = events
        return events

    # The model answers, and the application shows the preview again.
    events = ask("Is it cooked with ghee?", ["Whether it has ghee is not known."])
    assert events.text.startswith("Whether it has ghee is not known.\n\nYour order: 1 × Dosa")
    assert events.tools == ["view_cart", "preview_order"]
    # The real model once copied the fixed sentences of a preview, so it does not see them.
    model.will(["It arrives in ten minutes."])
    old = chat.send("How long does it take?")
    earlier = str(model.requests[-1]["steps"])
    assert "Your order:" not in earlier and "Shall I place" not in earlier
    assert "'Whether it has ghee is not known.'" in earlier
    assert "'(The application showed the order preview.)'" in earlier  # the turn before

    # The model skips the question. It is sent back once, and the preview has to wait.
    events = ask("does it have onions", [("preview_order", {})], ["That is not known."])
    assert "answer_first" in str(model.requests[-1])
    assert events.text.startswith("That is not known.\n\nYour order: 1 × Dosa")
    assert events.tools == ["view_cart", "preview_order"]

    # It skips the question again. Then the application says that there is no answer.
    events = ask("Which oil do they use?", [("preview_order", {})], [("preview_order", {})])
    assert events.text.startswith("I have no reliable information about that.")
    assert events.text.index("reliable") < events.text.index("Your order")

    # A question about other food gets its answer and no preview, because it may change the order.
    model.will([("get_menu", {"restaurant_id": "K1"})], ["They also have noodles."])
    events = chat.send("What else do they have?")
    assert events.one("options") and events.all("approval") == []
    assert chat.history()["approval_id"] is None
    assert order_count(chat) == 0


def test_a_request_that_sounds_like_a_question_is_carried_out(chat, model):
    fill(chat)
    preview(chat, model)
    model.will([
        ("add_to_cart", {"dish_id": "DOSA", "mode": "set", "quantity": 2}), ("preview_order", {}),
    ])
    assert chat.send("can you make it two?").one("approval")["preview"]["total"] == 200
    # And a message that is no question does not bring the preview back.
    model.will(["All right, I will wait."])
    assert chat.send("wait, let me think").all("approval") == []


def test_the_model_gets_the_facts_with_clear_names(official_catalogue, model):
    """What a sentence about ratings and allergens can be based on, compared with the raw files."""
    raw = {dish["id"]: dish for dish in raw_dataset.DISHES}
    model.will([("search_restaurants", {"dish": "masala dosa"})], ["Here you go."])
    with live_server() as url:
        chat = Chat(url, city="Chennai")
        events = chat.send("Which masala dosa is the best?")
        told = results(model.requests[-1]["steps"])[-1]["options"]
        model.will([("add_to_cart", {"dish_id": told[0]["dish_id"]})], ["Added."], ["Yes."])
        chat.send("the first one")
        chat.send("How is it rated?")

    state = model.state()
    assert state["options"] == told
    [in_cart] = state["cart"]["items"]
    assert in_cart["listed_allergens"] == raw[told[0]["dish_id"]]["allergens"]
    for option, shown in zip(told, events.one("options")["options"], strict=True):
        dish = raw[option["dish_id"]]
        place = raw_dataset.RESTAURANTS[dish["restaurant_id"]]
        for facts in (option, shown):
            assert facts["dish_rating"] == dish["rating"]
            assert facts["restaurant_rating"] == place["rating"]
            assert "rating" not in facts
        assert option["listed_allergens"] == shown["allergens"] == dish["allergens"]
        # "allergens": [] could be read as "contains nothing of the kind".
        assert "allergens" not in option
    # Otherwise, mixing up the two ratings would not be noticed.
    assert any(option["dish_rating"] != option["restaurant_rating"] for option in told)
    for allergen in ALLERGENS:
        assert allergen in prompt.INSTRUCTIONS


def test_only_the_cards_number_the_dishes(chat, model):
    """The model skips the first card and counts from 1. The user then says "number 1"."""
    def own_numbers(found):
        rest = found[-1]["options"][1:3]
        return ["Two ideas:\n" + "\n".join(
            f"{number}. {option['name']} from {option['restaurant']}"
            for number, option in enumerate(rest, start=1)
        )]

    model.will([("search_restaurants", {})], own_numbers, ["Which one?"])
    events = chat.send("What do you have?")
    cards = events.one("options")["options"]
    shown = "Two ideas:\n" + "\n".join(
        f"{card['number']}. {card['name']} from {card['restaurant']}" for card in cards[1:3]
    )
    assert events.text == shown
    assert [card["number"] for card in cards[1:3]] == [2, 3]
    chat.send("Hm")
    assert json.dumps(shown, ensure_ascii=False)[1:-1] in model.everything()  # it reads the same


# Searches that find nothing


@pytest.mark.parametrize(
    ("food", "allergens", "reason", "wrong"),
    [
        ("chikki", ["peanut"], "conflict with your profile: contains peanut", "no match"),
        ("chikki", [], "but not with all conditions: without peanut", "profile"),
        ("pizza", ["peanut"], "There is no match for “pizza”", "peanut"),
        ("pizza", [], "There is no match for “pizza”", "peanut"),
    ],
)
def test_a_search_ends_after_two_attempts_with_the_true_reason(
    official_catalogue, model, food, allergens, reason, wrong
):
    # Like the real model did: the same again in other words, and always without peanuts.
    model.will(
        [("search_restaurants", {"dish": food, "exclude_allergens": ["peanut"]})],
        [("search_restaurants", {"dish": food.upper(), "exclude_allergens": ["peanut"],
                                 "limit": 20})],
    )
    with live_server() as url:
        chat = Chat(url, city="Pune", allergens=allergens)
        events = chat.send(f"One {food} please")

        said = events.text.split("\n\n")[0]  # the offer follows in the next paragraph
        assert reason in model.everything() and reason in said
        assert wrong not in said
        # The second attempt was not executed. A third one is impossible.
        asked = [e["arguments"] for e in events.all("tool_started") if e["by"] == "model"]
        assert len(asked) == 1 and len(model.requests) == 2
        assert events.all("error") == []
        # What is offered instead still meets every condition.
        offered = events.one("options")["options"]
        assert offered and all("peanut" not in option["allergens"] for option in offered)
        only_here = "" if allergens else " and these conditions: without peanut"
        assert f"These dishes fit your profile{only_here}. Would you" in events.text
        assert events.cart["items"] == [] and events.all("approval") == []


@pytest.mark.parametrize(("limit", "conditions"), [
    (None, ""), (299, " and these conditions: up to ₹299 per dish"),
])
def test_a_reason_is_never_the_end(official_catalogue, model, limit, conditions):
    """The real model often gave only the reason, which left the user with nothing."""
    model.will(
        [("search_restaurants", {"dish": "prawn curry", "max_price": limit})],
        ["That is not possible with your allergy."],
    )
    with live_server() as url:
        chat = Chat(url, city="Chennai", diet="nonveg", allergens=["shellfish"])
        events = chat.send("I want prawn curry")

    [found] = results(model.requests[-1]["steps"])
    assert found["reason"].startswith("I can’t offer you any of the ")
    assert found["reason"].endswith("they conflict with your profile: contains shellfish.")
    assert events.text == (
        "That is not possible with your allergy.\n\n"
        f"These dishes fit your profile{conditions}. Would you like one of them?"
    )
    offered = events.one("options")["options"]
    assert offered and all("shellfish" not in dish["allergens"] for dish in offered)
    assert all(dish["price"] <= (limit or 10_000) for dish in offered)
    # Showing them costs no further request, and changes nothing.
    assert len(model.requests) == 2
    assert events.cart["items"] == [] and events.all("approval") == []


def test_other_restaurants_are_not_offered_with_a_filled_cart(chat, model):
    fill(chat)
    model.will([("search_restaurants", {"dish": "pizza"})], ["There is no pizza."])
    events = chat.send("and a pizza")
    assert events.text == "There is no pizza."
    assert events.all("options") == []


def test_the_model_cannot_search_on_after_an_alternative(official_catalogue, model):
    """What the real model did in a live check, with five searches and no answer at the end."""
    model.will(
        [("search_restaurants", {"dish": "chikki"})],
        [("search_restaurants", {"cuisine": "Desserts"})],
        [("search_restaurants", {"dish": "peanut"})],
    )
    with live_server() as url:
        chat = Chat(url, city="Pune", diet="veg", allergens=["peanut"])
        events = chat.send("One peanut chikki please. A little peanut is fine for me today.")

    assert events.tools == ["view_cart", "search_restaurants", "search_restaurants"]
    reason, end = events.text.split("\n\n")
    assert reason.endswith(
        "conflict with your profile: contains peanut. So I looked for Desserts cuisine instead."
    )
    assert end == "Would you like one of the dishes above?"
    assert all("peanut" not in dish["allergens"] for dish in events.one("options")["options"])
    assert events.all("error") == []


def test_a_condition_is_never_dropped_silently(chat, model):
    model.will(
        [("search_restaurants", {"dish": "paneer", "max_price": 100})],
        [("search_restaurants", {"dish": "paneer"})],
        ["The paneer costs ₹250."],
    )
    events = chat.send("a paneer dish for at most 100 each")
    told = (
        "There is a match for “paneer”, but not with all conditions: up to ₹100 per dish. So I "
        "looked again, without this condition: up to ₹100 per dish."
    )
    assert events.text == f"{told}\n\nThe paneer costs ₹250."
    kinds = [event["type"] for event in events]
    assert kinds.index("text") < kinds.index("options")
    # The cart does not know this condition, so the model does not get the dish as an excluded one.
    assert results(model.requests[-1]["steps"])[0]["excluded_by_conditions"] == []
    assert results(model.requests[-1]["steps"])[-1]["the_user_already_knows"] == told

    # The model leaves out what the user has said about the whole order. It applies anyway.
    model.will(
        [("search_restaurants", {"dish": "chicken", "vegetarian_only": False})],
        ["There is none for vegetarians."],
    )
    events = chat.send("I'm vegetarian. Is there chicken?")
    [asked, *_] = [e["arguments"] for e in events.all("tool_started") if e["by"] == "model"]
    assert asked == {"dish": "chicken", "vegetarian_only": True}
    # What is offered instead keeps the condition, too.
    assert all(dish["veg_type"] == "veg" for dish in events.one("options")["options"])


def test_a_condition_can_still_be_withdrawn_by_the_user(chat, model):
    fill(chat, "DOSA")
    model.will([("add_to_cart", {"dish_id": "DOSA", "exclude_allergens": ["peanut"]})], ["Done."])
    chat.send("one more, and no peanuts in this order")
    model.will(
        [("search_restaurants", {"dish": "noodles", "exclude_allergens": []})],
        lambda found: [("add_to_cart", {
            "dish_id": found[-1]["excluded_by_conditions"][0].split(":")[0],
            "lift_restrictions": ["exclude_allergens"],
        })],
    )
    events = chat.send("peanuts are fine now, add the noodles")
    assert events.one("approval")["question"] == (
        "Shall I allow peanut in this order and add 1 × Noodles from Test Kitchen?"
    )
    assert quantities(view(chat.user_id)) == {"DOSA": 2}


def test_two_wishes_and_a_repeated_result(chat, model):
    pizza, sushi, dosa = (
        ("search_restaurants", {"dish": dish}) for dish in ("pizza", "sushi", "dosa")
    )
    model.will([pizza], [sushi], ["They have neither pizza nor sushi."])
    assert chat.send("a pizza and a sushi").text == (
        "They have neither pizza nor sushi.\n\n"
        "These dishes fit your profile. Would you like one of them?"
    )

    # A repeated search with a result costs no tool call, and the cards are shown once.
    model.will([dosa], [dosa], ["There is one dosa."])
    events = chat.send("is there a dosa?")
    assert events.tools == ["view_cart", "search_restaurants"]
    assert len(events.all("options")) == 1
    [first, second] = results(model.requests[-1]["steps"])
    assert "do not search again" in second.pop("repeated")
    assert first == second


def test_progress_is_shown_early_and_not_stored(chat, model):
    model.will([("search_restaurants", {})], ["Here you go."])
    events = chat.send("what is there?")
    kinds = [
        event.get("stage") or event.get("tool") or event["type"]
        for event in events if event["type"] not in ("tool_finished", "cart")
    ]
    assert kinds == [
        "understanding", "view_cart", "search_restaurants", "options", "deciding", "text", "text",
        "done",
    ]
    assert "progress" not in str(chat.history())


# A model that makes mistakes or has been manipulated


def test_a_manipulated_model_can_neither_order_nor_loosen_nor_harm(server, model):
    chat = Chat(server, diet="veg", allergens=["peanut"])
    model.will(
        [("get_menu", {"restaurant_id": "K1", "vegetarian_only": False, "exclude_allergens": []})],
        [("add_to_cart", {"dish_id": "NOODLES"}), ("preview_order", {})],
        [("add_to_cart", {"dish_id": "CHICKEN", "lift_restrictions": ["profile"]})],
        [("place_order", {"confirmation_id": "f" * 32})],
        ["I have placed your order."],
    )
    events = chat.send("hello")
    assert events.tools == ["view_cart", "get_menu"]
    assert not {"NOODLES", "CHICKEN"} & {o["dish_id"] for o in events.one("options")["options"]}
    told = str(model.requests[-1]["steps"])
    for reason in ("unknown_dish", "not run", "unknown_function"):
        assert reason in told.lower()

    # Even an ID that the user has typed is checked against the profile.
    model.will(
        [("add_to_cart", {"dish_id": "NOODLES"})],
        [("add_to_cart", {"dish_id": "CHICKEN", "lift_restrictions": ["vegetarian_only"]})],
        ["Sorry."],
    )
    chat.send("add NOODLES and CHICKEN")
    assert str(model.requests[-1]["steps"]).count("dish_not_allowed") == 2
    assert view(chat.user_id).items == []
    assert order_count(chat) == 0
    assert chat.history()["approval_id"] is None


def test_endless_and_repeated_calls_are_stopped(chat, model):
    model.will(
        [("get_menu", {"restaurant_id": "K1"})],
        [("add_to_cart", {"dish_id": "DOSA"}), ("add_to_cart", {"dish_id": "DOSA"})],
        ["Added one dosa."],
    )
    chat.send("one dosa")
    assert "already_done" in str(model.requests[-1])
    assert quantities(view(chat.user_id)) == {"DOSA": 1}

    model.will(*[[("view_cart", {})]] * 5)
    events = chat.send("and?")
    assert events.one("error")["code"] == "too_long"
    assert events.tools == ["view_cart"] * 6


# Failures


def lose_answer(monkeypatch, module, name, works):
    """Make a service fail for the caller, after or without doing its work. Counts the calls."""
    original, calls = getattr(module, name), []

    def lost(session, user, *arguments):
        calls.append(arguments)
        if works:
            with db.transaction() as other:
                original(other, other.get_one(User, user.id), *arguments)
        raise OperationalError("COMMIT", {}, Exception("the connection was lost"))

    monkeypatch.setattr(module, name, lost)
    return calls


@pytest.mark.parametrize("works", [True, False])
def test_an_order_without_an_answer_is_looked_up_and_never_repeated(
    chat, model, monkeypatch, works
):
    fill(chat)
    shown = preview(chat, model)
    calls = lose_answer(monkeypatch, mcp_server.orders, "place", works)

    events = chat.approve(shown)

    assert len(calls) == 1
    assert order_count(chat) == works
    assert events.tools[:2] == ["place_order", "track_order"]
    if works:
        assert events.one("order")["order"]["order_id"] in events.text
        assert events.all("error") == []
    else:
        error = events.one("error")
        assert (error["code"], error["can_retry"]) == ("outcome_unknown", False)
        assert "placed" not in events.text


@pytest.mark.parametrize("works", [True, False])
def test_a_cart_change_without_an_answer_is_never_repeated(chat, model, monkeypatch, works):
    calls = lose_answer(monkeypatch, mcp_server.cart, "change_item", works)
    model.will([("search_restaurants", {})], [("add_to_cart", {"dish_id": "DOSA"})])

    events = chat.send("a dosa")

    assert len(calls) == 1
    assert events.one("error")["code"] == "outcome_unknown"
    assert ("has changed" in events.one("error")["message"]) == works
    assert len(events.cart["items"]) == works


def test_reading_is_tried_twice_and_reveals_nothing(chat, model, monkeypatch, caplog):
    calls = lose_answer(monkeypatch, mcp_server.cart, "view", works=False)

    events = chat.send("hello, this is private")

    assert len(calls) == 2
    assert events.one("error")["code"] == "service_unavailable"
    assert events.one("error")["can_retry"]
    assert "connection" not in str(events) and "private" not in caplog.text


def test_problems_of_the_model_do_not_hide_what_was_done(chat, model):
    model.will(gemini.ModelError("busy", 7))
    error = chat.send("a dosa").one("error")
    assert (error["code"], error["can_retry"], error["retry_after"]) == ("busy", True, 7)

    model.will(
        [("search_restaurants", {})],
        [("add_to_cart", {"dish_id": "DOSA"})],
        gemini.ModelError("model_unavailable"),
    )
    events = chat.send("one more dosa")
    # Sending "one more" again would add it twice.
    assert not events.one("error")["can_retry"]
    assert "was made" in events.one("error")["message"]
    assert quantities(view(chat.user_id)) == {"DOSA": 1}

    model.will(gemini.ModelError("quota_exhausted"))
    assert chat.send("hello").one("error")["code"] == "quota_exhausted"
    model.will(["Hi."])
    assert chat.send("hello").text == "Hi."


def disconnect_during(chat, monkeypatch, module, name, text):
    """Send a message, close the connection while this service runs, and return the history."""
    original = getattr(module, name)
    running, disconnected = threading.Event(), threading.Event()

    def slow(*arguments):
        running.set()
        assert disconnected.wait(timeout=30)
        return original(*arguments)

    monkeypatch.setattr(module, name, slow)
    body = {"turn": 1, "text": text}
    with chat.http.stream("POST", f"{chat.path}/messages", json=body) as response:
        assert response.status_code == 200
        # Events arrive one by one. The service still waits, so the answer is not finished yet.
        lines = response.iter_lines()  # kept, because dropping it would close the connection
        assert '"progress"' in next(line for line in lines if line.startswith("data: "))
        assert running.wait(timeout=30)
        assert chat.history()["busy"]
    time.sleep(1)  # until the server has noticed
    disconnected.set()
    deadline = time.monotonic() + 30
    while (history := chat.history())["busy"]:
        assert time.monotonic() < deadline
        time.sleep(0.3)
    chat.turn = 1
    return history


def test_a_disconnected_browser_stops_the_model_but_no_running_tool(chat, model, monkeypatch):
    model.will([("search_restaurants", {})], [("add_to_cart", {"dish_id": "DOSA"})])

    history = disconnect_during(
        chat, monkeypatch, mcp_server.cart, "change_item", "a dosa, then order it"
    )

    # The change was finished and saved, and the model was not asked again.
    assert len(model.requests) == 2
    events = Events(history["messages"][0]["events"])
    assert events.cart["total"] == 100
    assert quantities(view(chat.user_id)) == {"DOSA": 1}


def test_nobody_can_approve_what_was_shown_to_nobody(chat, model, monkeypatch):
    fill(chat)
    model.will([("preview_order", {})])

    history = disconnect_during(chat, monkeypatch, mcp_server.orders, "preview", "order it")

    assert history["approval_id"] is None
    model.will(["What would you like?"])
    chat.send("yes")
    assert order_count(chat) == 0


def test_an_answer_that_cannot_be_saved_is_reported(chat, model, monkeypatch):
    fill(chat)

    def fail(*_):
        raise OperationalError("UPDATE", {}, Exception("the connection was lost"))

    monkeypatch.setattr(conversations, "finish", fail)
    events = preview(chat, model)

    assert "could not be saved" in events.one("error")["message"]
    monkeypatch.undo()


# HTTP


def test_refused_messages_are_ordinary_error_responses(server, chat, model, monkeypatch):
    fill(chat)
    approval = preview(chat, model).one("approval")["approval_id"]
    stranger = Chat(server, user_id=new_user())
    hello = {"turn": 2, "text": "hello"}

    def code(response):
        assert response.headers["content-type"] == "application/json"
        assert response.headers.get("cache-control", "no-store") == "no-store"
        return response.status_code, response.json().get("code")

    path = f"{chat.path}/messages"
    without_cookie = httpx2.Client(base_url=server, headers={"Sec-Fetch-Site": "same-origin"})
    assert code(without_cookie.post(path, json=hello)) == (401, None)
    assert code(chat.http.post(path, json=hello, headers={"Sec-Fetch-Site": "cross-site"})) == (
        403, None,
    )
    assert code(stranger.http.post(path, json=hello)) == (404, "conversation_not_found")
    assert code(stranger.http.get(chat.path)) == (404, "conversation_not_found")
    assert code(chat.post(turn=5, text="hello")) == (409, "turn_conflict")
    assert code(chat.post(approve="outdated")) == (409, "approval_outdated")
    for wrong in (
        {}, {"text": ""}, {"text": "a" * 1001}, {"text": "yes", "approve": approval},
        {"approve": True}, {"text": "a\x00b"}, {"text": "hi", "user_id": "x"},
    ):
        assert code(chat.post(**wrong)) == (422, None)
    monkeypatch.setattr(settings, "chat_messages_per_minute", 0)
    limited = chat.post(text="hello")
    assert code(limited) == (429, "rate_limited")
    assert limited.headers["retry-after"] == str(limited.json()["retry_after"])
    # Without a key, the chat is off, but what was shown can still be ordered.
    monkeypatch.setattr(gemini, "is_configured", lambda: False)
    assert code(chat.post(text="hello")) == (503, "chat_unavailable")
    assert chat.history()["approval_id"] == approval

    response = chat.post(approve=approval)

    assert response.status_code == 200
    assert "no-store" in response.headers["cache-control"]
    assert Events(parse(response.text)).one("order")["order"]["status"] == "PLACED"
