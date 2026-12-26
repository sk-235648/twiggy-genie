"""Checkout and orders: preview, confirmation, placement, status and cancellation.

An order exists only if place() received the ID of a preview that this server issued to the
same user, that has not expired, and that still describes exactly the same order. This is
decided here and not by the AI model, so a model cannot order anything on its own.
"""

import hashlib
import json
import secrets
from datetime import datetime, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import cart as carts
from app.cart import (
    CartItemInfo,
    CommerceError,
    LoadedCart,
    OrderRestrictions,
    RestaurantInfo,
    RestrictionsInfo,
    rupees,
)
from app.models import Order, OrderConfirmation, OrderItem, User
from app.profiles import NO_NUL, WebRequest

CONFIRMATION_LIFETIME = timedelta(minutes=5)

# Orders above this amount need two confirmations. Set by the assessment.
SECOND_CONFIRMATION_ABOVE = 2000

Status = Literal[
    "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"
]

# The simulated order. Much faster than a real one, so that it can be watched.
STATUS_AFTER: dict[Status, timedelta] = {
    "PLACED": timedelta(seconds=0),
    "ACCEPTED": timedelta(seconds=30),
    "PREPARING": timedelta(seconds=90),
    "OUT_FOR_DELIVERY": timedelta(seconds=150),
    "DELIVERED": timedelta(seconds=240),
}
CANCELLABLE: set[Status] = {"PLACED", "ACCEPTED"}  # until the kitchen starts

ORDERS_SHOWN = 20

# Requests

ConfirmationId = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=100, pattern=NO_NUL)
]
OrderId = Annotated[
    str, StringConstraints(strip_whitespace=True, to_upper=True, max_length=100, pattern=NO_NUL)
]


class PlaceOrderRequest(WebRequest):
    confirmation_id: ConfirmationId = Field(
        description="The ID from preview_order that the user has explicitly approved."
    )


class TrackOrderRequest(BaseModel):
    order_id: OrderId | None = Field(
        default=None, description="An ID from place_order. Left out: the latest order."
    )


class CancelOrderRequest(BaseModel):
    order_id: OrderId = Field(description="An ID from place_order or track_order.")


# Responses


class Delivery(BaseModel):
    city: str
    address: str | None = Field(description="null if the user has saved none.")


class OrderPreview(BaseModel):
    """What the user must see and approve before anything is ordered."""

    confirmation_id: str = Field(description="Needed for place_order. For this order only.")
    expires_at: datetime
    step: Literal[1, 2] = Field(description="Which confirmation this is.")
    steps: Literal[1, 2] = Field(description="How many confirmations this order needs.")
    restaurant: RestaurantInfo
    items: list[CartItemInfo]
    total: int = Field(description="Whole rupees. There are no other charges.")
    restrictions: RestrictionsInfo
    delivery: Delivery
    eta_minutes: int
    warnings: list[str] = Field(description="Tell the user about all of them.")


class OrderItemInfo(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int


class StatusChange(BaseModel):
    status: Status
    at: datetime


class OrderInfo(BaseModel):
    order_id: str
    status: Status = Field(description="Simulated, and much faster than a real delivery.")
    history: list[StatusChange]
    next_update_at: datetime | None = Field(description="null once the order is finished.")
    can_cancel: bool = Field(description="Whether cancel_order would work now.")
    restaurant: RestaurantInfo
    items: list[OrderItemInfo]
    total: int
    delivery: Delivery
    placed_at: datetime
    eta_minutes: int = Field(description="Estimated minutes from placing to delivery.")
    estimated_delivery_at: datetime | None = Field(
        description="The realistic estimate, unlike status. null if the order was cancelled."
    )
    note: str


class OrderList(BaseModel):
    orders: list[OrderInfo] = Field(description=f"The latest {ORDERS_SHOWN}, newest first.")


class PlaceOrderResult(BaseModel):
    status: Literal["placed", "second_confirmation_required"] = Field(
        description="With second_confirmation_required, nothing has been ordered yet."
    )
    order: OrderInfo | None
    message: str


# Confirmations


def _now(session: Session) -> datetime:
    """The database's clock, so that all instances of the application agree.

    Not now(), which is when the transaction started and so before any waiting for a lock.
    """
    return session.scalar(select(func.clock_timestamp()))


def fingerprint(user: User, cart: LoadedCart) -> bytes:
    """Return a hash of everything that the user agrees to by confirming.

    Placing the order calculates it again. If any part has changed, the hashes differ.
    """
    agreed = {
        "user": str(user.id),
        "city": user.city,
        "address": user.address,
        "diet": user.diet,
        "allergens": sorted(user.allergens),
        "budget": user.budget,
        "restrictions": cart.restrictions.model_dump(),
        "version": cart.row.version,
        "restaurants": sorted({line.restaurant.id for line in cart.lines}),
        "items": sorted([line.dish.id, line.quantity, line.dish.price] for line in cart.lines),
        "total": cart.total,
    }
    return hashlib.sha256(json.dumps(agreed, sort_keys=True).encode()).digest()


def preview(session: Session, user: User, restrictions: OrderRestrictions) -> OrderPreview:
    """Show the complete order and issue the ID that is needed to place it."""
    carts.lock_user(session, user)
    cart = carts.load(session, user)
    before = cart.contents
    carts.add_restrictions(cart.row, restrictions)
    carts.refuse(carts.find_checkout_problems(user, cart))
    carts.save(session, cart, before)

    now = _now(session)
    agreed = fingerprint(user, cart)
    steps = 2 if cart.total > SECOND_CONFIRMATION_ABOVE else 1
    # An approved first confirmation counts only for the same order and until it expires.
    first_id = session.scalar(
        select(OrderConfirmation.id)
        .where(
            OrderConfirmation.user_id == user.id,
            OrderConfirmation.fingerprint == agreed,
            OrderConfirmation.approved_at.is_not(None),
            OrderConfirmation.expires_at > now,
        )
        .order_by(OrderConfirmation.approved_at.desc())
        .limit(1)
    )
    confirmation = OrderConfirmation(
        id=secrets.token_hex(16),
        user_id=user.id,
        fingerprint=agreed,
        expires_at=now + CONFIRMATION_LIFETIME,
        first_id=first_id,
    )
    session.add(confirmation)

    step = 1 if first_id is None else 2
    warnings = []
    if carts.over_usual_budget(user, cart):
        warnings.append(
            f"The total of {rupees(cart.total)} is above the user's usual budget of "
            f"{rupees(user.budget)}. The user must explicitly agree to that."
        )
    if steps == 2:
        warnings.append(
            f"Orders above {rupees(SECOND_CONFIRMATION_ABOVE)} need two separate confirmations. "
            f"This is number {step}."
        )
    return OrderPreview(
        confirmation_id=confirmation.id,
        expires_at=confirmation.expires_at,
        step=step,
        steps=steps,
        restaurant=carts.describe_restaurant(cart),
        items=carts.describe_items(cart),
        total=cart.total,
        restrictions=cart.restrictions,
        delivery=Delivery(city=user.city, address=user.address),
        eta_minutes=carts.eta_minutes(user, cart),
        warnings=warnings,
    )


# Placement


def place(session: Session, user: User, confirmation_id: str) -> PlaceOrderResult:
    """Place the confirmed order, or record the first of two confirmations.

    The caller's transaction covers all of it. If anything fails, nothing is saved.
    """
    carts.lock_user(session, user)
    # A repeated request, for example after a network failure, gets the same order again.
    existing = session.scalar(
        select(Order).where(Order.confirmation_id == confirmation_id, Order.user_id == user.id)
    )
    if existing:
        return PlaceOrderResult(
            status="placed",
            order=describe(existing, _now(session)),
            message="This order was already placed. No second order was created.",
        )
    confirmation = session.scalar(
        select(OrderConfirmation).where(
            OrderConfirmation.id == confirmation_id, OrderConfirmation.user_id == user.id
        )
    )
    # Another user's ID gets the same answer as an invented one.
    if confirmation is None:
        raise CommerceError(
            "confirmation_invalid",
            "This confirmation ID is not valid. Nothing was ordered. Call preview_order, show "
            "the result to the user and use its confirmation_id after they agree.",
        )
    now = _now(session)
    if confirmation.expires_at <= now:
        raise CommerceError(
            "confirmation_expired",
            "This confirmation has expired. Nothing was ordered. Call preview_order again and "
            "ask the user to confirm the new preview.",
        )
    cart = carts.load(session, user)
    if fingerprint(user, cart) != confirmation.fingerprint:
        raise CommerceError(
            "confirmation_outdated",
            "The cart, a price or the user's profile has changed since this preview. Nothing "
            "was ordered. Call preview_order again and ask the user to confirm the new preview.",
        )
    # The hash does not cover the catalogue's allergens or opening, so check all rules again.
    carts.refuse(carts.find_checkout_problems(user, cart))

    if cart.total > SECOND_CONFIRMATION_ABOVE and confirmation.first_id is None:
        confirmation.approved_at = confirmation.approved_at or now
        return PlaceOrderResult(
            status="second_confirmation_required",
            order=None,
            message=(
                f"Nothing has been ordered yet. The total of {rupees(cart.total)} is above "
                f"{rupees(SECOND_CONFIRMATION_ABOVE)}, so the user must confirm a second time. "
                "Call preview_order again, show the result, wait for another explicit yes and "
                "then use the new confirmation_id."
            ),
        )

    order = Order(
        id=f"ORD-{secrets.token_hex(5).upper()}",
        user_id=user.id,
        confirmation_id=confirmation.id,
        restaurant_id=cart.lines[0].restaurant.id,
        restaurant_name=cart.lines[0].restaurant.name,
        city=user.city,
        address=user.address,
        total=cart.total,
        eta_minutes=carts.eta_minutes(user, cart),
        placed_at=now,
        items=[
            OrderItem(
                dish_id=line.dish.id,
                name=line.dish.name,
                unit_price=line.dish.price,
                quantity=line.quantity,
            )
            for line in sorted(cart.lines, key=lambda line: line.dish.id)
        ],
    )
    session.add(order)
    # The new version also makes every other confirmation for this cart useless.
    carts.empty(session, cart)
    return PlaceOrderResult(
        status="placed", order=describe(order, now), message="The order was placed."
    )


# After the order


def timeline(
    placed_at: datetime, cancelled_at: datetime | None, now: datetime
) -> tuple[list[StatusChange], datetime | None]:
    """Return the statuses so far and the time of the next one.

    The status follows from the time alone. Nothing has to run in the background, and every
    server instance gives the same answer, also after a restart.
    """
    changes = [
        StatusChange(status=status, at=placed_at + after) for status, after in STATUS_AFTER.items()
    ]
    if cancelled_at is not None:
        past = [change for change in changes if change.at <= cancelled_at]
        return [*past, StatusChange(status="CANCELLED", at=cancelled_at)], None
    # The first one always counts, even if two clock readings differ slightly.
    past = [changes[0], *(change for change in changes[1:] if change.at <= now)]
    return past, changes[len(past)].at if len(past) < len(changes) else None


def describe(order: Order, now: datetime) -> OrderInfo:
    history, next_update_at = timeline(order.placed_at, order.cancelled_at, now)
    status = history[-1].status
    arrival = order.placed_at + timedelta(minutes=order.eta_minutes)
    return OrderInfo(
        order_id=order.id,
        status=status,
        history=history,
        next_update_at=next_update_at,
        can_cancel=status in CANCELLABLE,
        restaurant=RestaurantInfo(restaurant_id=order.restaurant_id, name=order.restaurant_name),
        items=[
            OrderItemInfo(
                dish_id=item.dish_id,
                name=item.name,
                quantity=item.quantity,
                unit_price=item.unit_price,
                line_total=item.unit_price * item.quantity,
            )
            for item in order.items
        ],
        total=order.total,
        delivery=Delivery(city=order.city, address=order.address),
        placed_at=order.placed_at,
        eta_minutes=order.eta_minutes,
        estimated_delivery_at=None if status == "CANCELLED" else arrival,
        note=(
            "The status is a simulation that finishes within minutes. eta_minutes and "
            "estimated_delivery_at are the realistic estimate."
        ),
    )


def _find(session: Session, user: User, order_id: str | None) -> Order:
    """Return one of this user's orders. Another user's order looks like an unknown one."""
    query = select(Order).where(Order.user_id == user.id)
    if order_id is not None:
        query = query.where(Order.id == order_id)
    order = session.scalar(query.order_by(Order.placed_at.desc(), Order.id).limit(1))
    if order is None:
        message = "There is no order yet." if order_id is None else "There is no such order."
        raise CommerceError("order_not_found", message)
    return order


def track(session: Session, user: User, order_id: str | None = None) -> OrderInfo:
    return describe(_find(session, user, order_id), _now(session))


def list_orders(session: Session, user: User) -> OrderList:
    query = (
        select(Order)
        .where(Order.user_id == user.id)
        .order_by(Order.placed_at.desc(), Order.id)
        .limit(ORDERS_SHOWN)
    )
    found = session.scalars(query).all()
    now = _now(session)
    return OrderList(orders=[describe(order, now) for order in found])


def cancel(session: Session, user: User, order_id: str) -> OrderInfo:
    """Cancel an order until its preparation starts. Doing it again changes nothing."""
    carts.lock_user(session, user)
    order = _find(session, user, order_id)
    now = _now(session)
    info = describe(order, now)
    if info.status == "CANCELLED":
        return info
    if not info.can_cancel:
        raise CommerceError(
            "cancellation_closed",
            f"The order is {info.status} and can no longer be cancelled. This is possible only "
            "until its preparation starts.",
        )
    order.cancelled_at = now
    return describe(order, now)
