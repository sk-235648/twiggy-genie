"""A small catalogue with easy numbers, and helpers to order from it.

It shares nothing with the official dataset, so these tests may change prices freely.
"""

import threading
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import text

from app import cart, db
from app.cart import CartChange
from app.catalogue import CITY_CENTRES
from app.models import Dish, Restaurant, User

RESTAURANTS = (
    # id, name, city, is_open
    ("K1", "Test Kitchen", "Pune", True),
    ("K2", "Second Kitchen", "Pune", True),
    ("K3", "Closed Kitchen", "Pune", False),
    ("K4", "Far Kitchen", "Delhi", True),
)
DISHES = (
    # id, restaurant, veg_type, jain_friendly, allergens, price, prep_minutes
    ("DOSA", "K1", "veg", True, [], 100, 10),
    ("PANEER", "K1", "veg", False, ["dairy"], 250, 20),
    ("NOODLES", "K1", "veg", False, ["peanut"], 150, 10),
    ("OMELETTE", "K1", "egg", False, [], 120, 10),  # the list omits egg, like bad data would
    ("CHICKEN", "K1", "nonveg", False, [], 300, 35),
    ("FEAST", "K1", "veg", True, [], 1000, 15),
    ("MINT", "K1", "veg", True, [], 1, 5),
    ("IDLI", "K2", "veg", True, [], 90, 12),
    ("VADA", "K3", "veg", True, [], 80, 10),
    ("THALI", "K4", "veg", True, [], 200, 10),
)


def fill_catalogue():
    with db.transaction() as session:
        session.add_all(
            Restaurant(
                id=id_, name=name, city=city, cuisine="Chinese", description="",
                # In the middle of the city, so that travelling takes no time.
                lat=CITY_CENTRES[city][0], lng=CITY_CENTRES[city][1],
                rating=4, open_hours="10:00-22:00", is_open=is_open, price_band=2,
            )
            for id_, name, city, is_open in RESTAURANTS
        )
        session.flush()
        session.add_all(
            Dish(
                id=id_, restaurant_id=place, name=id_.title(), veg_type=veg_type,
                jain_friendly=jain, spice_level=2, allergens=allergens, price=price,
                prep_minutes=prep, rating=4,
            )
            for id_, place, veg_type, jain, allergens, price, prep in DISHES
        )


def new_user(**profile):
    """An evaluation user, who has only a city. Returns the ID."""
    user = User(**{"city": "Pune", "diet": "nonveg", "allergens": [], "budget": None} | profile)
    with db.transaction() as session:
        session.add(user)
    return user.id


def sql(statement, **values):
    with db.transaction() as session:
        result = session.execute(text(statement), values)
        return result.all() if result.returns_rows else result.rowcount


def at_the_same_time(engine, *jobs):
    """Run up to five functions at once and return their results or errors."""
    ready = threading.Barrier(len(jobs))

    def start(job):
        # Opening a connection takes seconds. Without this, the jobs would take turns.
        with engine.connect():
            ready.wait(timeout=60)
        ready.wait(timeout=60)
        try:
            return job()
        except cart.CommerceError as error:
            return error

    with ThreadPoolExecutor(len(jobs)) as pool:
        return list(pool.map(start, jobs))


def run(function, user_id, *arguments):
    """Call a service function like the REST API and the MCP server do: in one transaction."""
    with db.transaction() as session:
        return function(session, session.get_one(User, user_id), *arguments)


def add(user_id, dish_id, quantity=None, **options):
    change = CartChange(dish_id=dish_id, quantity=quantity, **options)
    return run(cart.change_item, user_id, change)


def put(user_id, dish_id, quantity, **options):
    return add(user_id, dish_id, quantity, mode="set", **options)


def view(user_id):
    return run(cart.view, user_id)


def quantities(info):
    return {item.dish_id: item.quantity for item in info.items}
