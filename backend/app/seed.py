"""Load the official dataset into the database. Run from backend/:

    python -m app.seed            add missing records and correct changed ones
    python -m app.seed --check    only compare the database with the files

Safe to run again: records that already match are not written. Never deletes anything.
"""

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import BACKEND_DIR
from app.db import DatabaseConfigError, safe_reason, transaction
from app.models import Dish, Restaurant

DATASET_DIR = BACKEND_DIR.parent / "data" / "raw" / "twiggy_genie_v1"
RESTAURANT_IDS = [f"R{number:03d}" for number in range(1, 121)]
DISH_IDS = [f"D{number:04d}" for number in range(1, 3001)]
DISHES_PER_RESTAURANT = 25


class SeedError(Exception):
    """Seeding must stop. The message never repeats text from the dataset."""


# Reading and validating the files


def _one_decimal(value: float) -> float:
    if round(value, 1) != value:
        raise ValueError("must have at most one decimal place")
    return value


CLOCK = "([01][0-9]|2[0-3]):[0-5][0-9]"
NonEmpty = Annotated[str, Field(pattern=r"\S")]
Rating = Annotated[float, Field(ge=0, le=5), AfterValidator(_one_decimal)]
Allergen = Literal["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"]


class Record(BaseModel):
    # Strict: "4" is not accepted for 4, and unknown fields are refused.
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


class RestaurantRecord(Record):
    id: str
    name: NonEmpty
    city: NonEmpty
    cuisine: NonEmpty
    description: NonEmpty
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    rating: Rating
    open_hours: str = Field(pattern=f"^{CLOCK}-{CLOCK}$")
    is_open: bool
    price_band: int = Field(ge=1, le=4)


class DishRecord(Record):
    id: str
    restaurant_id: str
    name: NonEmpty
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)
    allergens: list[Allergen]
    price: int = Field(gt=0)
    prep_minutes: int = Field(gt=0)
    rating: Rating

    @model_validator(mode="after")
    def jain_dishes_are_vegetarian(self) -> "DishRecord":
        if self.jain_friendly and self.veg_type != "veg":
            raise ValueError("a Jain-friendly dish must be vegetarian")
        return self


@dataclass(frozen=True)
class Catalogue:
    restaurants: list[RestaurantRecord]
    dishes: list[DishRecord]


def _read(path: Path, model: type[Record]) -> list[Any]:
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise SeedError(f"Cannot read {path.name}. See data/README.md for where to put it.") from None
    except ValueError:
        raise SeedError(f"{path.name} is not valid JSON.") from None
    if not isinstance(rows, list):
        raise SeedError(f"{path.name} must contain a list of records.")

    records, problems = [], []
    for number, row in enumerate(rows, start=1):
        try:
            records.append(model.model_validate(row))
        except ValidationError as error:
            for problem in error.errors(include_input=False, include_url=False):
                # A field name can itself be untrusted text, so only known names are shown.
                name = problem["loc"][0] if problem["loc"] else "record"
                field = name if name in (*model.model_fields, "record") else "unknown field"
                problems.append(f"record {number}, {field}: {problem['msg']}")
    if problems:
        shown = "".join(f"\n  {problem}" for problem in problems[:10])
        raise SeedError(f"{path.name} has {len(problems)} invalid values:{shown}")
    return records


def load_catalogue(folder: Path) -> Catalogue:
    """Read both files and check them completely, before any database work."""
    restaurants = _read(folder / "restaurants.json", RestaurantRecord)
    dishes = _read(folder / "dishes.json", DishRecord)

    for name, records, expected in (
        ("restaurants.json", restaurants, RESTAURANT_IDS),
        ("dishes.json", dishes, DISH_IDS),
    ):
        if sorted(record.id for record in records) != expected:
            raise SeedError(
                f"{name} must contain each ID from {expected[0]} to {expected[-1]} exactly once."
            )
    if Counter(dish.restaurant_id for dish in dishes) != dict.fromkeys(
        RESTAURANT_IDS, DISHES_PER_RESTAURANT
    ):
        raise SeedError(
            f"dishes.json must contain {DISHES_PER_RESTAURANT} dishes for each known restaurant."
        )
    return Catalogue(restaurants, dishes)


# Writing and comparing


def _write(session: Session, model: type[Restaurant | Dish], records: list[Any]) -> str:
    """Add missing rows and change only the values that differ."""
    existing = {row.id: row for row in session.scalars(select(model))}
    added = updated = 0
    for record in records:
        values = record.model_dump()
        row = existing.get(record.id)
        if row is None:
            session.add(model(**values))
            added += 1
            continue
        changes = {name: value for name, value in values.items() if getattr(row, name) != value}
        for name, value in changes.items():
            setattr(row, name, value)
        updated += bool(changes)
    session.flush()
    unchanged = len(records) - added - updated
    return f"{added} added, {updated} updated, {unchanged} unchanged"


def _stored(session: Session, model: type[Restaurant | Dish]) -> dict[str, dict[str, Any]]:
    """Read every row from the database.

    Selecting columns instead of objects matters: SQLAlchemy would return the objects
    it already holds in memory, which can hide a value that was stored differently.
    """
    columns = model.__table__.columns
    return {row["id"]: dict(row) for row in session.execute(select(*columns)).mappings()}


@dataclass(frozen=True)
class Comparison:
    restaurants: dict[str, dict[str, Any]]
    dishes: dict[str, dict[str, Any]]
    wrong: list[str]  # official IDs that are missing or stored with other values
    extra: int  # rows that are not in the files


def compare(session: Session, catalogue: Catalogue) -> Comparison:
    """Compare every stored value with the files."""
    restaurants, dishes = _stored(session, Restaurant), _stored(session, Dish)
    wrong = [
        record.id
        for stored, records in ((restaurants, catalogue.restaurants), (dishes, catalogue.dishes))
        for record in records
        if stored.get(record.id) != record.model_dump()
    ]
    extra = len(restaurants) + len(dishes) - len(RESTAURANT_IDS) - len(DISH_IDS)
    missing = sum(id_ not in restaurants and id_ not in dishes for id_ in wrong)
    return Comparison(restaurants, dishes, wrong, extra + missing)


def seed(session: Session, catalogue: Catalogue) -> tuple[list[str], Comparison]:
    """Write the catalogue and prove it was stored exactly. The caller owns the transaction."""
    # Restaurants first: every dish refers to one.
    lines = [
        f"Restaurants  {_write(session, Restaurant, catalogue.restaurants)}",
        f"Dishes       {_write(session, Dish, catalogue.dishes)}",
    ]
    result = compare(session, catalogue)
    if result.wrong:
        raise SeedError(f"{len(result.wrong)} records were not stored exactly as in the files.")
    return lines, result


# Command line


def _describe(result: Comparison) -> list[str]:
    restaurants, dishes = result.restaurants.values(), result.dishes.values()
    open_count = sum(row["is_open"] for row in restaurants)

    def spread(rows: Any, column: str) -> str:
        counts = sorted(Counter(row[column] for row in rows).items())
        return ", ".join(f"{value} {count}" for value, count in counts)

    return [
        f"Restaurants  {len(restaurants)} ({open_count} open, {len(restaurants) - open_count} closed)",
        f"Dishes       {len(dishes)} ({spread(dishes, 'veg_type')})",
        f"Cities       {spread(restaurants, 'city')}",
    ]


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.seed", description="Load the dataset.")
    parser.add_argument("--check", action="store_true", help="only compare, write nothing")
    parser.add_argument("--data", type=Path, default=DATASET_DIR, help="folder with the JSON files")
    options = parser.parse_args(arguments)

    try:
        catalogue = load_catalogue(options.data)
        with transaction() as session:
            if options.check:
                session.execute(text("SET TRANSACTION READ ONLY"))
                result = compare(session, catalogue)
                lines = _describe(result)
            else:
                lines, result = seed(session, catalogue)
    except SeedError as error:
        print(f"FAILED, nothing was changed. {error}", file=sys.stderr)
        return 1
    except (DatabaseConfigError, SQLAlchemyError) as error:
        print(
            f"FAILED: {safe_reason(error)}. Nothing is ever saved partly. "
            "Use --check to see what the database holds.",
            file=sys.stderr,
        )
        return 1

    print("\n".join(lines))
    if result.extra:
        print(f"NOTE: {result.extra} rows are not in the files. They were left as they are.")
    if result.wrong:
        shown = ", ".join(result.wrong[:10])
        print(f"DIFFERENT: {len(result.wrong)} records do not match the files, such as {shown}.")
    elif not result.extra:
        print("The database matches the files exactly.")
    return 1 if result.wrong or (options.check and result.extra) else 0


if __name__ == "__main__":
    sys.exit(main())
