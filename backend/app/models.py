"""Database tables. Changing them also needs a migration."""

import uuid
from datetime import datetime
from typing import Any, Literal, get_args

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    Index,
    LargeBinary,
    Numeric,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

# The allergens that the catalogue records for each dish.
Allergen = Literal["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"]
ALLERGENS: tuple[Allergen, ...] = get_args(Allergen)

# What a user eats. Not the same as a dish's veg_type, which says what a dish contains.
Diet = Literal["veg", "jain", "eggetarian", "nonveg"]

TokenPurpose = Literal["web_session", "mcp"]

# The most portions of one dish in a cart.
MAX_QUANTITY = 50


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


class Cart(Base):
    """A user's only cart, with the restrictions that apply to the order being prepared.

    The row stays when the cart is emptied, so that version numbers are never used twice.
    """

    __tablename__ = "carts"
    __table_args__ = (CheckConstraint("max_total >= 0", name="max_total"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # Goes up with every change to the items or restrictions.
    version: Mapped[int]
    # The most that the whole order may cost in rupees. NULL means no limit was stated.
    max_total: Mapped[int | None]
    vegetarian_only: Mapped[bool]
    jain_only: Mapped[bool]
    exclude_allergens: Mapped[list[str]] = mapped_column(ARRAY(Text))


class CartItem(Base):
    """One dish in a cart. The restaurant and the price are always read from the catalogue."""

    __tablename__ = "cart_items"
    __table_args__ = (CheckConstraint(f"quantity BETWEEN 1 AND {MAX_QUANTITY}", name="quantity"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("carts.user_id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(
        ForeignKey("dishes.id", ondelete="RESTRICT"), primary_key=True
    )
    quantity: Mapped[int] = mapped_column(SmallInteger)
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class OrderConfirmation(Base):
    """A preview that was shown to a user. Its ID is needed to place exactly that order."""

    __tablename__ = "order_confirmations"
    __table_args__ = (CheckConstraint("octet_length(fingerprint) = 32", name="fingerprint"),)

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # Covers everything that the user agreed to. See app/orders.py.
    fingerprint: Mapped[bytes] = mapped_column(LargeBinary)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Large orders need two confirmations. The first one is marked as approved, and the
    # second one refers to it.
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_id: Mapped[str | None] = mapped_column(ForeignKey("order_confirmations.id"))


class Order(Base):
    """A placed order. Everything is copied, so later catalogue changes do not alter it.

    There is no status column: app/orders.py calculates the status from the times.
    """

    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("total > 0", name="total"),
        CheckConstraint("eta_minutes > 0", name="eta_minutes"),
        CheckConstraint("cancelled_at >= placed_at", name="cancelled_at"),
        Index(None, "user_id", "placed_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # Unique, so the database itself refuses a second order for the same confirmation.
    confirmation_id: Mapped[str] = mapped_column(
        ForeignKey("order_confirmations.id"), unique=True
    )
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id", ondelete="RESTRICT"))
    restaurant_name: Mapped[str] = mapped_column(Text)
    city: Mapped[str] = mapped_column(Text)
    address: Mapped[str | None] = mapped_column(Text)
    total: Mapped[int]  # whole rupees
    eta_minutes: Mapped[int] = mapped_column(SmallInteger)
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    items: Mapped[list["OrderItem"]] = relationship(order_by="OrderItem.dish_id", lazy="selectin")


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("unit_price > 0", name="unit_price"),
        CheckConstraint(f"quantity BETWEEN 1 AND {MAX_QUANTITY}", name="quantity"),
    )

    order_id: Mapped[str] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(
        ForeignKey("dishes.id", ondelete="RESTRICT"), primary_key=True
    )
    name: Mapped[str] = mapped_column(Text)
    unit_price: Mapped[int]  # whole rupees
    quantity: Mapped[int] = mapped_column(SmallInteger)


class Conversation(Base):
    """A chat with Genie. Carts and orders are never stored here, only what was shown."""

    __tablename__ = "conversations"
    __table_args__ = (CheckConstraint("turn >= 0", name="turn"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # The number of accepted messages. The next message must name the next number.
    turn: Mapped[int]
    # Set while a message is being answered. It ends by itself if the server crashes.
    busy_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Both have their types in app/conversations.py.
    messages: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    state: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ChatUsage(Base):
    """How many chat messages a user sent in the current minute and day, for the rate limit."""

    __tablename__ = "chat_usage"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    minute: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    minute_count: Mapped[int]
    day: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    day_count: Mapped[int]
