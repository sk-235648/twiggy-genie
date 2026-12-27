"""Only the application numbers the dishes, whatever the model writes."""

import pytest

from app.conversations import Option
from app.model_text import ModelText


def option(number, name, restaurant="Blue Door"):
    return Option(
        number=number, dish_id=f"D{number}", name=name, restaurant_id="R1", restaurant=restaurant,
        price=100, veg_type="veg", jain_friendly=True, spice_level=1, allergens=[],
        dish_rating=4.0, restaurant_rating=4.0, eta_minutes=20,
    )


CARDS = [
    option(1, "Lemon Rice"), option(2, "Poha"), option(3, "Poha (Large)"),
    option(4, "Upma", "Blue Door"), option(5, "Upma", "Green Gate"),
]


def shown(text, size, cards=CARDS):
    said = []
    words = ModelText(said.append, lambda: cards)
    for start in range(0, len(text), size):
        words.add(text[start:start + size])
    words.flush()
    return "".join(said)


@pytest.mark.parametrize("size", [1, 2, 3, 7, 1000])
@pytest.mark.parametrize("text, expected", [
    # The model's own selection gets the numbers of the cards.
    ("Two ideas:\n1. Poha (Large) from Blue Door, ₹100\n2. Lemon Rice from Blue Door",
     "Two ideas:\n3. Poha (Large) from Blue Door, ₹100\n1. Lemon Rice from Blue Door"),
    ("1) **Poha**, mild\n**2.** Upma at green gate\nWhich one?",
     "2. Poha, mild\n5. Upma at green gate\nWhich one?"),
    # Without a clear card there is no number that could be misunderstood.
    ("1. Upma\n2. Something else\n3. Poha and Lemon Rice", "• Upma\n• Something else\n• Poha and Lemon Rice"),
    # Everything else stays exactly as it is.
    ("2 portions of Poha cost ₹200.\n\n1.5 km away. 1. is not a list here.\n",
     "2 portions of Poha cost ₹200.\n\n1.5 km away. 1. is not a list here.\n"),
    ("12", "12"),
    ("", ""),
])
def test_a_numbered_line_gets_the_number_of_its_card(text, expected, size):
    assert shown(text, size) == expected


def test_without_cards_a_list_keeps_its_numbers():
    assert shown("1. Raise the limit\n2. Remove a dish", 4, []) == "1. Raise the limit\n2. Remove a dish"


def test_only_numbered_lines_wait():
    said = []
    words = ModelText(said.append, lambda: CARDS)
    for piece in ("Here", " are two:\n", "1", ". Po", "ha", "\n", "Enjoy"):
        words.add(piece)
    assert said == ["Here", " are two:\n", "2. Poha\n", "Enjoy"]
