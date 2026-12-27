"""Integration tests for the catalogue tables and seeding, on a real PostgreSQL database.

They run only against TEST_DATABASE_URL, after isolation.py has proved that it is not the
real database. All work happens in temporary schemas that are dropped afterwards.
"""

import contextlib
import io
import json
from decimal import Decimal

import pytest
from alembic import command
from alembic.util import CommandError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app import auth, db, seed
from app.models import Dish, User
from database import migrate, table_names, temporary_schema

CATALOGUE = {"alembic_version", "restaurants", "dishes"}
ACCOUNTS = CATALOGUE | {"users", "access_tokens"}
COMMERCE = ACCOUNTS | {"carts", "cart_items", "order_confirmations", "orders", "order_items"}
EVERYTHING = COMMERCE | {"conversations", "chat_usage"}


# Migration


@pytest.fixture(scope="module")
def empty_database(test_url):
    with temporary_schema(test_url) as engine:
        yield engine


def test_migration_refuses_unexpected_tables_then_runs_both_ways(empty_database):
    engine = empty_database
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE unexpected (id integer)"))
    with pytest.raises(CommandError, match="Nothing was changed: .* already has 1 tables"):
        migrate(engine, command.upgrade, "head")
    assert table_names(engine) == {"unexpected"}
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE unexpected"))

    migrate(engine, command.upgrade, "0001")
    assert table_names(engine) == CATALOGUE
    migrate(engine, command.upgrade, "head")
    assert table_names(engine) == EVERYTHING
    migrate(engine, command.check)  # fails if the models and the tables differ

    migrate(engine, command.downgrade, "base")
    assert table_names(engine) == {"alembic_version"}
    migrate(engine, command.upgrade, "head")
    assert table_names(engine) == EVERYTHING


# Seeding


def read_raw(name):
    return json.loads((seed.DATASET_DIR / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def first_seed(test_url):
    """Migrate an empty schema and seed it with the official files. Return what was printed."""
    if not seed.DATASET_DIR.is_dir():
        pytest.skip("the official dataset is not in data/raw/")
    with temporary_schema(test_url) as engine, pytest.MonkeyPatch.context() as patch:
        migrate(engine, command.upgrade, "head")
        patch.setattr(db, "get_engine", lambda: engine)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            assert seed.main([]) == 0
        yield output.getvalue()


def rows(table, columns="*"):
    with db.transaction() as session:
        result = session.execute(text(f"SELECT {columns} FROM {table} ORDER BY id"))
        return [dict(row) for row in result.mappings()]


def test_adding_and_removing_accounts_leaves_the_catalogue_untouched(test_url, monkeypatch):
    if not seed.DATASET_DIR.is_dir():
        pytest.skip("the official dataset is not in data/raw/")
    with temporary_schema(test_url) as engine:
        monkeypatch.setattr(db, "get_engine", lambda: engine)
        migrate(engine, command.upgrade, "0001")
        assert seed.main([]) == 0
        # xmin changes when a row is rewritten, even with the same values.
        before = rows("restaurants", "*, xmin::text"), rows("dishes", "*, xmin::text")
        assert (len(before[0]), len(before[1])) == (120, 3000)

        migrate(engine, command.upgrade, "0002")
        with db.transaction() as session:
            user = User(diet="veg", city="Pune", allergens=[])
            session.add(user)
            session.flush()
            auth.issue_token(session, user.id, "mcp")
        assert (rows("restaurants", "*, xmin::text"), rows("dishes", "*, xmin::text")) == before

        # Carts and orders are added to a database that already has users, and removed again.
        users = rows("users", "*, xmin::text")
        migrate(engine, command.upgrade, "0003")
        assert table_names(engine) == COMMERCE
        # So are the chats.
        migrate(engine, command.upgrade, "0004")
        assert table_names(engine) == EVERYTHING
        migrate(engine, command.downgrade, "0003")
        assert table_names(engine) == COMMERCE
        migrate(engine, command.downgrade, "0002")
        assert table_names(engine) == ACCOUNTS
        assert rows("users", "*, xmin::text") == users
        assert (rows("restaurants", "*, xmin::text"), rows("dishes", "*, xmin::text")) == before

        migrate(engine, command.downgrade, "0001")
        assert table_names(engine) == CATALOGUE
        assert (rows("restaurants", "*, xmin::text"), rows("dishes", "*, xmin::text")) == before


def test_first_seed_adds_everything(first_seed):
    assert first_seed.splitlines() == [
        "Restaurants  120 added, 0 updated, 0 unchanged",
        "Dishes       3000 added, 0 updated, 0 unchanged",
        "The database matches the files exactly.",
    ]


@pytest.mark.parametrize("table", ["restaurants", "dishes"])
def test_stored_values_equal_the_raw_files(first_seed, table):
    """Uses neither the models nor the validation, so it does not repeat their mistakes."""
    raw = sorted(read_raw(f"{table}.json"), key=lambda record: record["id"])
    for record in raw:
        record["rating"] = Decimal(str(record["rating"]))
    assert rows(table) == raw


def test_check_describes_the_official_catalogue(first_seed, capsys):
    assert seed.main(["--check"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Restaurants  120 (111 open, 9 closed)",
        "Dishes       3000 (egg 193, nonveg 775, veg 2032)",
        "Cities       Bengaluru 20, Chennai 20, Delhi 20, Hyderabad 20, Mumbai 20, Pune 20",
        "The database matches the files exactly.",
    ]


def test_second_seed_writes_nothing(first_seed, capsys):
    # xmin is the transaction that last wrote a row.
    before = [rows(table, "id, xmin::text") for table in ("restaurants", "dishes")]
    assert seed.main([]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Restaurants  0 added, 0 updated, 120 unchanged",
        "Dishes       0 added, 0 updated, 3000 unchanged",
        "The database matches the files exactly.",
    ]
    assert [rows(table, "id, xmin::text") for table in ("restaurants", "dishes")] == before


def test_seeding_repairs_official_rows_and_keeps_others(first_seed, capsys):
    with db.transaction() as session:
        session.execute(text("UPDATE dishes SET price = price + 1 WHERE id = 'D0007'"))
        session.execute(text("DELETE FROM dishes WHERE id = 'D0008'"))
        session.execute(
            text(
                "INSERT INTO restaurants SELECT 'X001', name, city, cuisine, description, lat,"
                " lng, rating, open_hours, is_open, price_band FROM restaurants WHERE id = 'R001'"
            )
        )
    try:
        assert seed.main(["--check"]) == 1
        output = capsys.readouterr().out
        assert "NOTE: 1 rows are not in the files" in output
        assert "DIFFERENT: 2 records do not match the files, such as D0007, D0008." in output

        assert seed.main([]) == 0
        assert capsys.readouterr().out.splitlines() == [
            "Restaurants  0 added, 0 updated, 120 unchanged",
            "Dishes       1 added, 1 updated, 2998 unchanged",
            "NOTE: 1 rows are not in the files. They were left as they are.",
        ]
        assert rows("restaurants", "id")[-1] == {"id": "X001"}
    finally:
        with db.transaction() as session:
            session.execute(text("DELETE FROM restaurants WHERE id = 'X001'"))
    assert seed.main(["--check"]) == 0


def test_a_failure_halfway_changes_nothing(first_seed, tmp_path, capsys):
    before = rows("restaurants"), rows("dishes")
    restaurants = [{**row, "name": "Changed"} for row in read_raw("restaurants.json")]
    dishes = [{**row, "price": row["price"] + 1} for row in read_raw("dishes.json")]
    dishes[-1]["price"] = 3_000_000_000  # valid in the file, but too large for the column
    (tmp_path / "restaurants.json").write_text(json.dumps(restaurants), encoding="utf-8")
    (tmp_path / "dishes.json").write_text(json.dumps(dishes), encoding="utf-8")

    assert seed.main(["--data", str(tmp_path)]) == 1
    message = capsys.readouterr().err
    assert "FAILED: the database refused the request (NumericValueOutOfRange)." in message
    assert (rows("restaurants"), rows("dishes")) == before


def test_a_value_the_database_stores_differently_is_noticed(first_seed):
    before = rows("dishes")
    catalogue = seed.load_catalogue(seed.DATASET_DIR)
    # PostgreSQL rounds this to 4.3 without an error.
    catalogue.dishes[0] = catalogue.dishes[0].model_copy(update={"rating": 4.25})
    with (
        pytest.raises(seed.SeedError, match="1 records were not stored exactly"),
        db.transaction() as session,
    ):
        # Kept alive, so a comparison with objects in memory would see 4.25 and be fooled.
        in_memory = session.scalars(select(Dish)).all()
        seed.seed(session, catalogue)
    assert len(in_memory) == 3000
    assert rows("dishes") == before


def test_check_cannot_write(first_seed, monkeypatch, capsys):
    def write(session, _catalogue):
        session.execute(text("DELETE FROM dishes"))

    monkeypatch.setattr(seed, "compare", write)
    assert seed.main(["--check"]) == 1
    assert "(ReadOnlySqlTransaction)" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("constraint", "change"),
    [
        ("pk_restaurants", "UPDATE restaurants SET id = 'R002' WHERE id = 'R001'"),
        ("ck_restaurants_lat", "UPDATE restaurants SET lat = 91"),
        ("ck_restaurants_lng", "UPDATE restaurants SET lng = -181"),
        ("ck_restaurants_rating", "UPDATE restaurants SET rating = 5.1"),
        ("ck_restaurants_open_hours", "UPDATE restaurants SET open_hours = 'always'"),
        ("ck_restaurants_price_band", "UPDATE restaurants SET price_band = 5"),
        ("pk_dishes", "UPDATE dishes SET id = 'D0002' WHERE id = 'D0001'"),
        ("fk_dishes_restaurant_id", "UPDATE dishes SET restaurant_id = 'R999'"),
        ("fk_dishes_restaurant_id", "DELETE FROM restaurants WHERE id = 'R001'"),
        ("ck_dishes_veg_type", "UPDATE dishes SET veg_type = 'vegan', jain_friendly = false"),
        ("ck_dishes_jain_is_veg", "UPDATE dishes SET jain_friendly = true, veg_type = 'egg'"),
        ("ck_dishes_spice_level", "UPDATE dishes SET spice_level = 6"),
        ("ck_dishes_allergens", "UPDATE dishes SET allergens = '{soy,sesame}'"),
        ("ck_dishes_price", "UPDATE dishes SET price = 0"),
        ("ck_dishes_prep_minutes", "UPDATE dishes SET prep_minutes = 0"),
        ("ck_dishes_rating", "UPDATE dishes SET rating = -0.1"),
    ],
)
def test_the_database_refuses_invalid_rows(first_seed, constraint, change):
    with pytest.raises(IntegrityError) as caught, db.transaction() as session:
        session.execute(text(change))
    assert caught.value.orig.diag.constraint_name == constraint
