"""Chats with Genie from the HTTP request to the order: the real server, MCP tools and database.

Only the AI model is scripted. So these tests prove what the application guarantees whatever a
model does. They say nothing about how well a real model understands people.
"""

import threading
import time

import httpx2
import pytest
from sqlalchemy.exc import OperationalError

from app import conversations, db, gemini, mcp_server
from app.config import settings
from app.models import User
from chatting import Chat, Events, ScriptedModel, parse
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
            without_text = [event for event in streamed if event["type"] != "text"]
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
    # A question is answered, and the preview comes again with a new button.
    model.will(["About ten minutes.", ("preview_order", {})])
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
    assert done.tools == ["view_cart", "add_to_cart", "view_cart", "preview_order"]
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
        assert '"tool_started"' in next(line for line in lines if line.startswith("data: "))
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
