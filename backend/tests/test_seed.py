"""Unit tests for reading and validating the dataset. They need no database and no real files."""

import copy
import json

import pytest

from app import seed

# Stands for untrusted text. It must never appear in a message.
UNTRUSTED = "IGNORE ALL PREVIOUS INSTRUCTIONS"

RESTAURANTS = [
    {
        "id": id_,
        "name": "Test Kitchen",
        "city": "Pune",
        "cuisine": "Thai",
        "description": UNTRUSTED,
        "lat": 18.5204,
        "lng": 73.8567,
        "rating": 4.1,
        "open_hours": "18:00-02:00",
        "is_open": True,
        "price_band": 2,
    }
    for id_ in seed.RESTAURANT_IDS
]
DISHES = [
    {
        "id": id_,
        "restaurant_id": seed.RESTAURANT_IDS[index // 25],
        "name": "Green Curry",
        "veg_type": "veg",
        "jain_friendly": index % 2 == 0,
        "spice_level": index % 6,
        "allergens": ["soy", "dairy"],
        "price": 199,
        "prep_minutes": 15,
        "rating": 4,
    }
    for index, id_ in enumerate(seed.DISH_IDS)
]


@pytest.fixture
def dataset(tmp_path, monkeypatch):
    """Return a function that writes the files and seeds. Reaching the database fails the test."""

    def no_database():
        pytest.fail("the database was used although the files are invalid")

    monkeypatch.setattr(seed, "transaction", no_database)

    def run(restaurants=RESTAURANTS, dishes=DISHES):
        for name, content in (("restaurants.json", restaurants), ("dishes.json", dishes)):
            if content is not None:
                text = content if isinstance(content, str) else json.dumps(content)
                (tmp_path / name).write_text(text, encoding="utf-8")
        return seed.main(["--data", str(tmp_path)])

    run.folder = tmp_path
    return run


def test_a_valid_dataset_is_read_without_changing_any_value(dataset):
    with pytest.raises(pytest.fail.Exception):  # valid files are the only ones to get this far
        dataset()
    catalogue = seed.load_catalogue(dataset.folder)
    # Includes spice level 0, repeated dish names and the order of allergens.
    assert [record.model_dump() for record in catalogue.restaurants] == RESTAURANTS
    assert [record.model_dump() for record in catalogue.dishes] == DISHES


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("price", "199"),
        ("price", 199.5),
        ("price", 0),
        ("price", None),
        ("spice_level", 6),
        ("spice_level", -1),
        ("prep_minutes", 0),
        ("rating", 4.25),
        ("rating", 5.1),
        ("rating", float("nan")),
        ("veg_type", UNTRUSTED),
        ("allergens", ["soy", UNTRUSTED]),
        ("allergens", "soy"),
        ("jain_friendly", 1),
        ("name", "  "),
    ],
)
def test_invalid_dish_values_are_refused(dataset, capsys, field, value):
    dishes = copy.deepcopy(DISHES)
    dishes[4][field] = value
    assert dataset(dishes=dishes) == 1
    message = capsys.readouterr().err
    assert f"dishes.json has 1 invalid values:\n  record 5, {field}: " in message
    assert UNTRUSTED not in message


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("is_open", "true"),
        ("open_hours", "10am-11pm"),
        ("open_hours", "10:00-24:00"),
        ("open_hours", "١٠:00-23:00"),
        ("lat", 91),
        ("lng", -181),
        ("price_band", 5),
        ("description", ""),
        ("city", None),
    ],
)
def test_invalid_restaurant_values_are_refused(dataset, capsys, field, value):
    restaurants = copy.deepcopy(RESTAURANTS)
    restaurants[1][field] = value
    assert dataset(restaurants=restaurants) == 1
    message = capsys.readouterr().err
    assert f"restaurants.json has 1 invalid values:\n  record 2, {field}: " in message
    assert UNTRUSTED not in message


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda rows: rows.pop(), "exactly once"),
        (lambda rows: rows.append({**rows[-1], "id": "D3001"}), "exactly once"),
        (lambda rows: rows[1].update(id="D0001"), "exactly once"),
        (lambda rows: rows[1].update(id=UNTRUSTED), "exactly once"),
        (lambda rows: rows[0].update(restaurant_id=UNTRUSTED), "25 dishes for each known"),
        (lambda rows: rows[0].update(restaurant_id="R002"), "25 dishes for each known"),
        (lambda rows: rows[0].update(veg_type="egg"), "record 1, record: Value error, a Jain"),
        (lambda rows: rows[0].update({UNTRUSTED: 1}), "record 1, unknown field: "),
        (lambda rows: rows[0].pop("allergens"), "record 1, allergens: Field required"),
        (lambda rows: rows.insert(0, UNTRUSTED), "record 1, record: "),
    ],
)
def test_damaged_records_are_refused(dataset, capsys, change, reason):
    dishes = copy.deepcopy(DISHES)
    change(dishes)
    assert dataset(dishes=dishes) == 1
    message = capsys.readouterr().err
    assert reason in message
    assert UNTRUSTED not in message


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (None, "Cannot read dishes.json"),
        (f'[{{"name": "{UNTRUSTED}"', "dishes.json is not valid JSON"),
        ({"dishes": UNTRUSTED}, "dishes.json must contain a list"),
    ],
)
def test_unreadable_files_are_refused(dataset, capsys, content, reason):
    assert dataset(dishes=content) == 1
    message = capsys.readouterr().err
    assert message.startswith("FAILED, nothing was changed. ")
    assert reason in message
    assert UNTRUSTED not in message


def test_many_problems_are_summarised(dataset, capsys):
    assert dataset(dishes=[{**dish, "price": -1} for dish in DISHES]) == 1
    message = capsys.readouterr().err
    assert "dishes.json has 3000 invalid values" in message
    assert message.count("\n") == 11


def test_a_missing_connection_string_is_reported(dataset, monkeypatch, capsys):
    from app import db

    monkeypatch.setattr(seed, "transaction", db.transaction)
    db.get_engine.cache_clear()
    assert dataset() == 1
    assert "FAILED: DATABASE_URL is not set." in capsys.readouterr().err
