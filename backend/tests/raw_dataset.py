"""Calculates from the raw files what a user may see, to compare it with the application.

It is deliberately simple and shares no code with app/catalogue.py or app/eligibility.py.
"""

import json
import math

from app.seed import DATASET_DIR

CENTRES = {
    "Bengaluru": (12.9716, 77.5946),
    "Chennai": (13.0827, 80.2707),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Mumbai": (19.0760, 72.8777),
    "Pune": (18.5204, 73.8567),
}


def read(name):
    return json.loads((DATASET_DIR / f"{name}.json").read_text(encoding="utf-8"))


if DATASET_DIR.is_dir():
    RESTAURANTS = {record["id"]: record for record in read("restaurants")}
    DISHES = read("dishes")
    INTENTS = read("intents")
else:  # the files are not in Git
    RESTAURANTS, DISHES, INTENTS = {}, [], []


def suits(profile, dish):
    if profile["diet"] == "veg" and dish["veg_type"] != "veg":
        return False
    if profile["diet"] == "jain" and not (dish["veg_type"] == "veg" and dish["jain_friendly"]):
        return False
    if profile["diet"] == "eggetarian" and dish["veg_type"] == "nonveg":
        return False
    return not any(allergen in dish["allergens"] for allergen in profile["allergens"])


def eta(dish):
    """Preparation plus travel at 25 km/h, using the spherical law of cosines."""
    place = RESTAURANTS[dish["restaurant_id"]]
    lat1, lng1 = (math.radians(value) for value in CENTRES[place["city"]])
    lat2, lng2 = math.radians(place["lat"]), math.radians(place["lng"])
    cosine = math.sin(lat1) * math.sin(lat2) + math.cos(lat1) * math.cos(lat2) * math.cos(
        lng2 - lng1
    )
    return dish["prep_minutes"] + math.ceil(6371 * math.acos(cosine) / 25 * 60)


def expected_search(profile, condition=lambda dish: True):
    """What search_restaurants must find for this profile, per restaurant."""
    matches, closed, excluded = {}, set(), 0
    for dish in DISHES:
        place = RESTAURANTS[dish["restaurant_id"]]
        if place["city"] != profile["city"] or not condition(dish):
            continue
        if not suits(profile, dish):
            excluded += place["is_open"]
        elif place["is_open"]:
            matches.setdefault(place["id"], {})[dish["id"]] = eta(dish)
        else:
            closed.add(place["id"])
    return matches, closed, excluded


def check_search(result, profile, condition=lambda dish: True):
    """Compare a complete search answer (limit 20) with the raw files. Return what it found."""
    matches, closed, excluded = expected_search(profile, condition)
    found = {match["restaurant_id"]: match for match in result["restaurants"]}
    assert set(found) == set(matches)
    assert result["total_restaurants"] == len(matches)
    for id_, match in found.items():
        assert match["matching_dishes"] == len(matches[id_])
        assert match["fastest_eta_minutes"] == min(matches[id_].values())
        assert len(match["dishes"]) == min(3, len(matches[id_]))
        for dish in match["dishes"]:
            assert dish["eta_minutes"] == matches[id_][dish["dish_id"]]
    assert {place["restaurant_id"] for place in result["closed_restaurants"]} == closed
    assert result["excluded_by_profile"]["dishes"] == excluded
    return sum(len(dishes) for dishes in matches.values()), excluded


def check_menu(result, profile):
    """Compare a complete menu, without filters, with the raw files."""
    id_ = result["restaurant"]["restaurant_id"]
    place = RESTAURANTS[id_]
    can_order = place["is_open"] and place["city"] == profile["city"]
    assert result["restaurant"]["can_order"] is can_order
    dishes = [dish for dish in DISHES if dish["restaurant_id"] == id_]
    assert {dish["dish_id"]: dish["eta_minutes"] for dish in result["dishes"]} == {
        dish["id"]: eta(dish) if can_order else None for dish in dishes if suits(profile, dish)
    }
    assert {dish["dish_id"] for dish in result["unsuitable_dishes"]} == {
        dish["id"] for dish in dishes if not suits(profile, dish)
    }
    assert result["filtered_out"] == 0
