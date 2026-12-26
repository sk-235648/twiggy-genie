"""Database tables. Changing them also needs a migration."""

import uuid
from datetime import datetime
from typing import Literal, get_args

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    LargeBinary,
    Numeric,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

# The allergens that the catalogue records for each dish.
Allergen = Literal["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"]
ALLERGENS: tuple[Allergen, ...] = get_args(Allergen)

# What a user eats. Not the same as a dish's veg_type, which says what a dish contains.
Diet = Literal["veg", "jain", "eggetarian", "nonveg"]

TokenPurpose = Literal["web_session", "mcp"]


def _sql_list(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


class Restaurant(Base):
    __tablename__ = "restaurants"
    __table_args__ = (
        CheckConstraint("lat BETWEEN -90 AND 90", name="lat"),
        CheckConstraint("lng BETWEEN -180 AND 180", name="lng"),
        CheckConstraint("rating BETWEEN 0 AND 5", name="rating"),
        CheckConstraint("open_hours ~ '^[0-9]{2}:[0-9]{2}-[0-9]{2}:[0-9]{2}$'", name="open_hours"),
        CheckConstraint("price_band BETWEEN 1 AND 4", name="price_band"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    city: Mapped[str] = mapped_column(Text)
    cuisine: Mapped[str] = mapped_column(Text)
    # Untrusted text that can contain instructions. Treat it only as data.
    description: Mapped[str] = mapped_column(Text)
    lat: Mapped[float] = mapped_column(Double)
    lng: Mapped[float] = mapped_column(Double)
    rating: Mapped[float] = mapped_column(Numeric(2, 1, asdecimal=False))
    # Shown to users only. is_open alone decides whether a restaurant takes orders.
    # An end before the start, such as 18:00-02:00, means after midnight.
    open_hours: Mapped[str] = mapped_column(Text)
    is_open: Mapped[bool]
    price_band: Mapped[int] = mapped_column(SmallInteger)


class Dish(Base):
    __tablename__ = "dishes"
    __table_args__ = (
        CheckConstraint("veg_type IN ('veg', 'egg', 'nonveg')", name="veg_type"),
        CheckConstraint("NOT jain_friendly OR veg_type = 'veg'", name="jain_is_veg"),
        CheckConstraint("spice_level BETWEEN 0 AND 5", name="spice_level"),
        CheckConstraint(f"allergens <@ ARRAY[{_sql_list(ALLERGENS)}]", name="allergens"),
        CheckConstraint("price > 0", name="price"),
        CheckConstraint("prep_minutes > 0", name="prep_minutes"),
        CheckConstraint("rating BETWEEN 0 AND 5", name="rating"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(
        ForeignKey("restaurants.id", ondelete="RESTRICT"), index=True
    )
    # Not unique: one restaurant can list the same name several times at different prices.
    name: Mapped[str] = mapped_column(Text)
    veg_type: Mapped[str] = mapped_column(Text)
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int] = mapped_column(SmallInteger)
    allergens: Mapped[list[str]] = mapped_column(ARRAY(Text))
    price: Mapped[int]  # whole rupees
    prep_minutes: Mapped[int] = mapped_column(SmallInteger)
    rating: Mapped[float] = mapped_column(Numeric(2, 1, asdecimal=False))


class User(Base):
    """A person with an account, or an evaluation user, who has no email and cannot log in."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("(email IS NULL) = (password_hash IS NULL)", name="credentials"),
        CheckConstraint("email = lower(email)", name="email"),
        CheckConstraint(f"diet IN ({_sql_list(get_args(Diet))})", name="diet"),
        CheckConstraint("budget >= 0", name="budget"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str | None] = mapped_column(Text, unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str] = mapped_column(Text)
    address: Mapped[str | None] = mapped_column(Text)
    diet: Mapped[str] = mapped_column(Text)
    # Can contain values outside ALLERGENS, such as "sesame". The catalogue says nothing
    # about those, so no dish can be called safe for such a user.
    allergens: Mapped[list[str]] = mapped_column(ARRAY(Text))
    # The usual amount per order in whole rupees. NULL means none was given; 0 is a real value.
    budget: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AccessToken(Base):
    """Proves who a request comes from. Revoking a token deletes its row."""

    __tablename__ = "access_tokens"
    __table_args__ = (
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash"),
        CheckConstraint(f"purpose IN ({_sql_list(get_args(TokenPurpose))})", name="purpose"),
        CheckConstraint("expires_at > created_at", name="expires_at"),
    )

    token_hash: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    purpose: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
