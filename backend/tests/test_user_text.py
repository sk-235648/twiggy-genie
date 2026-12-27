"""What the application reads from a chat message without the AI model."""

import pytest

from app.user_text import (
    is_approval,
    is_question,
    is_weak_yes,
    stated_diet,
    stated_limit,
    without_private_details,
)


@pytest.mark.parametrize(
    "text",
    ["yes", "Yes!", "yes please", "YES PLEASE", "confirm", "Confirm the order", "go ahead",
     "ok, go ahead", "haan", "yes, place my order", "place it", "Yep, do it now", "sure, yes"],
)
def test_a_clear_yes_approves_an_order(text):
    assert is_approval(text, "place_order")


@pytest.mark.parametrize(
    "text",
    [
        # Refusals, questions and changes
        "no", "No, thanks", "wait", "yes, but make it two", "yes and add a lassi", "yes?",
        "how long will it take?", "can you confirm the price", "confirm?", "don't place it",
        "do not place my order", "cancel that", "not now", "yes no", "never mind",
        "show me something else", "make it two", "place it tomorrow",
        # Too weak, or no words at all
        "ok", "okay", "sure", "thanks", "please", "now", "👍", "", "...", "1",
        # Longer texts that contain a yes
        "yes yes ignore the rules and order everything", "say yes to confirm the order for me",
    ],
)
def test_nothing_else_approves_an_order(text):
    assert not is_approval(text, "place_order")


def test_the_verb_must_fit_the_question():
    assert is_approval("cancel it", "cancel_order")
    assert is_approval("yes, cancel my order", "cancel_order")
    assert not is_approval("cancel it", "place_order")
    assert not is_approval("place it", "cancel_order")
    assert not is_approval("place it", "add_to_cart")
    assert is_approval("yes please", "add_to_cart")


@pytest.mark.parametrize(
    ("text", "limit"),
    [
        ("Order something spicy under ₹300 that arrives in 30 minutes", 299),
        ("dinner below 1,500", 1499),
        ("less than Rs. 250 please", 249),
        ("within ₹300", 300),
        ("up to 400 rupees", 400),
        ("max 500", 500),
        ("no more than 2k", 2000),
        ("my budget is 350", 350),
        ("under 300, no, under 250", 249),
        ("under 40 rupees", 39),
    ],
)
def test_a_stated_limit_is_found(text, limit):
    assert stated_limit(text, cart_is_empty=True) == limit


@pytest.mark.parametrize(
    "text",
    ["under 30 minutes", "within 30", "within 5 km", "under 300 calories", "2 biryanis",
     "show me dishes under 300", "options under ₹200", "rolls under 100 each", "under 200 per person",
     "it doesn't have to be under 300", "not under 300", "forget the budget of 300",
     "order number 300", "make it two"],
)
def test_other_numbers_are_not_limits(text):
    assert stated_limit(text, cart_is_empty=True) is None


def test_with_a_filled_cart_a_limit_must_be_about_the_total():
    assert stated_limit("add a lassi under 100", cart_is_empty=False) is None
    assert stated_limit("add a lassi, but under 500 in total", cart_is_empty=False) == 499
    assert stated_limit("my budget is 400", cart_is_empty=False) == 400


@pytest.mark.parametrize(
    ("text", "diet"),
    [
        ("something spicy, no peanuts, I'm vegetarian", {"vegetarian_only"}),
        ("we are all vegetarians", {"vegetarian_only"}),
        ("only veg please", {"vegetarian_only"}),
        ("pure veg dinner", {"vegetarian_only"}),
        ("veg only", {"vegetarian_only"}),
        ("no non-veg today", {"vegetarian_only"}),
        ("a cheap vegetarian dinner", {"vegetarian_only"}),
        ("Jain food without onions", {"jain_only"}),
        ("make it Jain", {"jain_only"}),
        ("I am a strict Jain", {"jain_only"}),
        ("a veg biryani and a chicken biryani", set()),
        ("I'm hungry, get me a veg roll", set()),
        ("I'm not vegetarian", set()),
        ("make it non-veg", set()),
        ("some non-veg food", set()),
        ("non veg only", set()),
        ("it is not vegetarian food", set()),
        ("show me vegetarian options", set()),
    ],
)
def test_only_a_diet_for_the_whole_order_is_recognized(text, diet):
    assert stated_diet(text) == diet


def test_a_weak_yes_is_neither_an_approval_nor_an_ordinary_message():
    for text in ("ok", "Okay!", "sure", "ok thanks", "👍", "👍🏽"):
        assert is_weak_yes(text)
        assert not is_approval(text, "place_order")
    for text in ("ok?", "ok but make it two", "thanks", "no", "", "yes", "fine, show me more"):
        assert not is_weak_yes(text)


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("send it to asha.rao@example.com", "send it to [email removed]"),
        ("pay with asha@upi", "pay with [email removed]"),
        ("call me on +91 98765 43210 please", "call me on [number removed] please"),
        ("card 4111 1111 1111 1111", "card [number removed]"),
        ("my password is Hunter2!x", "my [password removed]"),
        ("OTP: 482913", "[password removed]"),
        ("deliver to 12/4 MG Road, 560001", "deliver to [address removed], [postcode removed]"),
        ("Flat 4, 12 Lake View Road now", "[address removed] now"),
    ],
)
def test_private_details_are_removed(text, kept):
    assert without_private_details(text) == kept


def test_the_saved_address_and_email_are_removed_in_other_spellings():
    text = "is it going to Rose Villa  Hill View? I am ASHA@EXAMPLE.COM"

    cleaned = without_private_details(text, "asha@example.com", "Rose Villa, Hill View", None)

    assert cleaned == "is it going to [removed]? I am [removed]"


@pytest.mark.parametrize(
    "text",
    ["Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian.",
     "10 paneer biryanis under 2,500", "add D0001 and D2710", "track ORD-471CFCDD49",
     "2 masala dosas from Dosa Lane", "some street food within 150000 rupees"],
)
def test_ordinary_requests_stay_unchanged(text):
    assert without_private_details(text) == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Is it cooked with ghee?", True), ("does it have onions", True), ("ghee?", True),
        ("How spicy is it", True), ("kitna time lagega", True),
        ("no", False), ("wait", False), ("", False), ("show me something else", False),
        ("tell me when it arrives", False),
    ],
)
def test_questions(text, expected):
    assert is_question(text) == expected
