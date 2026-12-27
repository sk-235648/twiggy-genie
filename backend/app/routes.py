"""REST endpoints: accounts, profiles, evaluation tokens, catalogue, carts, orders and chats."""

import uuid
from collections.abc import AsyncIterable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.security import APIKeyCookie
from fastapi.sse import EventSourceResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import auth, cart, catalogue, conversations, gemini, orders
from app.db import transaction
from app.genie import Turn
from app.models import User
from app.profiles import (
    EvaluationRequest,
    EvaluationToken,
    LoginRequest,
    McpToken,
    Profile,
    ProfileUpdate,
    SignupRequest,
)

SESSION_COOKIE = "twiggy_session"
COOKIE_OPTIONS = {"httponly": True, "secure": True, "samesite": "lax"}

SessionToken = Annotated[str | None, Depends(APIKeyCookie(name=SESSION_COOKIE, auto_error=False))]


async def no_store(response: Response) -> None:
    """Keep personal data and tokens out of every cache, including Vercel's."""
    response.headers["Cache-Control"] = "no-store"


async def same_origin_only(request: Request) -> None:
    """Refuse changes that do not provably come from our own web pages (CSRF protection).

    Browsers set Sec-Fetch-Site themselves, so other sites cannot forge it. A request
    without it is refused too, whatever its Origin header says.
    """
    if request.method != "GET" and request.headers.get("sec-fetch-site") != "same-origin":
        raise HTTPException(403, "This request must come from the Twiggy Genie website")


# Endpoints for browsers use the session cookie. The evaluation endpoint uses no cookie.
web_router = APIRouter(prefix="/api", dependencies=[Depends(no_store), Depends(same_origin_only)])
commerce_router = APIRouter(
    prefix="/api",
    dependencies=[Depends(no_store), Depends(same_origin_only)],
    responses={code: {"model": cart.CommerceProblem} for code in (404, 409)},
)
chat_router = APIRouter(
    prefix="/api/conversations", dependencies=[Depends(no_store), Depends(same_origin_only)]
)
evaluation_router = APIRouter(prefix="/api", dependencies=[Depends(no_store)])


def _signed_in_user(session: Session, token: str | None) -> User:
    user = auth.find_user(session, token, "web_session") if token else None
    if user is None:
        raise HTTPException(401, "Please log in")
    return user


def _start_session(session: Session, user_id: uuid.UUID, old_token: str | None) -> str:
    """Always create a new session, and end the one this browser had before."""
    if old_token:
        auth.revoke_token(session, old_token, "web_session")
    return auth.issue_token(session, user_id, "web_session")[0]


def _set_cookie(response: Response, token: str) -> None:
    lifetime = int(auth.LIFETIMES["web_session"].total_seconds())
    response.set_cookie(SESSION_COOKIE, token, max_age=lifetime, **COOKIE_OPTIONS)


@web_router.post("/auth/signup", status_code=201)
def signup(body: SignupRequest, response: Response, old_token: SessionToken) -> Profile:
    """Create an account and log in."""
    user = User(
        **body.model_dump(exclude={"password"}), password_hash=auth.hash_password(body.password)
    )
    try:
        with transaction() as session:
            session.add(user)
            session.flush()
            token = _start_session(session, user.id, old_token)
    except IntegrityError as error:
        # The constraint decides, so two signups at the same moment are handled too.
        if error.orig.diag.constraint_name != "uq_users_email":
            raise
        raise HTTPException(409, "This email is already registered") from None
    _set_cookie(response, token)
    return Profile.model_validate(user)


@web_router.post("/auth/login")
def login(body: LoginRequest, response: Response, old_token: SessionToken) -> Profile:
    with transaction() as session:
        user = session.scalar(select(User).where(User.email == body.email))
    # Checked between two transactions, so no connection waits for the slow hashing.
    if not auth.password_matches(body.password, user.password_hash if user else None):
        raise HTTPException(401, "Incorrect email or password")
    with transaction() as session:
        token = _start_session(session, user.id, old_token)
    _set_cookie(response, token)
    return Profile.model_validate(user)


@web_router.post("/auth/logout", status_code=204)
def logout(response: Response, token: SessionToken) -> None:
    """End this browser's session. Also succeeds if there is none."""
    if token:
        with transaction() as session:
            auth.revoke_token(session, token, "web_session")
    response.delete_cookie(SESSION_COOKIE, **COOKIE_OPTIONS)


@web_router.get("/profile")
def read_profile(token: SessionToken) -> Profile:
    with transaction() as session:
        return Profile.model_validate(_signed_in_user(session, token))


@web_router.patch("/profile")
def update_profile(body: ProfileUpdate, token: SessionToken) -> Profile:
    """Change the fields that were sent. null clears the address or budget."""
    with transaction() as session:
        user = _signed_in_user(session, token)
        for name, value in body.model_dump(exclude_unset=True).items():
            setattr(user, name, value)
    return Profile.model_validate(user)


@web_router.post("/auth/mcp-token")
def create_mcp_token(session_token: SessionToken) -> McpToken:
    """Create a personal token for MCP clients. It replaces the previous one."""
    with transaction() as session:
        user = _signed_in_user(session, session_token)
        token, expires_at = auth.replace_mcp_token(session, user.id)
    return McpToken(token=token, expires_at=expires_at)


@web_router.get("/restaurants")
def search_restaurants(
    filters: Annotated[catalogue.SearchFilters, Query()], token: SessionToken
) -> catalogue.SearchResult:
    """Find restaurants in the user's city with dishes that fit the profile and all filters."""
    with transaction() as session:
        return catalogue.search(session, _signed_in_user(session, token), filters)


@web_router.get("/restaurants/{restaurant_id}/menu")
def read_menu(
    restaurant_id: catalogue.RestaurantId,
    filters: Annotated[catalogue.DishFilters, Query()],
    token: SessionToken,
) -> catalogue.MenuResult:
    """Show one menu. Dishes that conflict with the user's profile are listed separately."""
    with transaction() as session:
        user = _signed_in_user(session, token)
        menu = catalogue.get_menu(session, user, restaurant_id, filters)
    if menu is None:
        raise HTTPException(404, "Restaurant not found")
    return menu


# Carts and orders. MCP tools call the same functions, so both follow the same rules.


@commerce_router.get("/cart")
def read_cart(token: SessionToken) -> cart.CartInfo:
    """Show the cart with current prices, and everything that prevents ordering it."""
    with transaction() as session:
        return cart.view(session, _signed_in_user(session, token))


@commerce_router.post("/cart/items")
def change_cart(body: cart.CartChange, token: SessionToken) -> cart.CartInfo:
    """Add, set, remove or replace one dish. Same input as the MCP tool add_to_cart."""
    with transaction() as session:
        return cart.change_item(session, _signed_in_user(session, token), body)


@commerce_router.put("/cart/items/{dish_id}")
def set_quantity(
    dish_id: cart.DishId, body: cart.QuantityUpdate, token: SessionToken
) -> cart.CartInfo:
    """Set how many portions of a dish are in the cart. 0 removes it."""
    with transaction() as session:
        user = _signed_in_user(session, token)
        return cart.set_quantity(session, user, dish_id, body.quantity)


@commerce_router.patch("/cart")
def set_restrictions(body: cart.RestrictionsUpdate, token: SessionToken) -> cart.CartInfo:
    """Set the restrictions of this order. The user can also loosen them here."""
    with transaction() as session:
        user = _signed_in_user(session, token)
        return cart.set_restrictions(session, user, body.model_dump(exclude_unset=True))


@commerce_router.delete("/cart")
def clear_cart(token: SessionToken) -> cart.CartInfo:
    """Remove all items and restrictions."""
    with transaction() as session:
        return cart.clear(session, _signed_in_user(session, token))


@commerce_router.post("/orders/preview")
def preview_order(token: SessionToken) -> orders.OrderPreview:
    """Show the order and issue the confirmation ID that is needed to place it."""
    with transaction() as session:
        user = _signed_in_user(session, token)
        return orders.preview(session, user, cart.OrderRestrictions())


@commerce_router.post("/orders")
def place_order(body: orders.PlaceOrderRequest, token: SessionToken) -> orders.PlaceOrderResult:
    """Place the confirmed order. Orders above ₹2,000 need two confirmations."""
    with transaction() as session:
        user = _signed_in_user(session, token)
        return orders.place(session, user, body.confirmation_id)


@commerce_router.get("/orders")
def list_orders(token: SessionToken) -> orders.OrderList:
    with transaction() as session:
        return orders.list_orders(session, _signed_in_user(session, token))


@commerce_router.get("/orders/{order_id}")
def read_order(order_id: orders.OrderId, token: SessionToken) -> orders.OrderInfo:
    with transaction() as session:
        return orders.track(session, _signed_in_user(session, token), order_id)


@commerce_router.post("/orders/{order_id}/cancel")
def cancel_order(order_id: orders.OrderId, token: SessionToken) -> orders.OrderInfo:
    """Cancel an order before its preparation starts. Repeating this changes nothing."""
    with transaction() as session:
        return orders.cancel(session, _signed_in_user(session, token), order_id)


@chat_router.post("", status_code=201)
def start_conversation(token: SessionToken) -> conversations.ConversationInfo:
    """Start a new chat with Genie. The cart belongs to the user, so it stays as it is."""
    with transaction() as session:
        return conversations.create(session, _signed_in_user(session, token))


@chat_router.get("/{conversation_id}", responses={404: {"model": conversations.ChatProblem}})
def read_conversation(
    conversation_id: uuid.UUID, token: SessionToken
) -> conversations.ConversationInfo:
    """Return the history, and which approval button still works."""
    with transaction() as session:
        return conversations.read(session, _signed_in_user(session, token), conversation_id)


def _accept_message(
    conversation_id: uuid.UUID,
    body: conversations.ChatMessage,
    request: Request,
    token: SessionToken,
) -> Turn:
    """Runs before the stream starts, so a refused message gets a normal error response."""
    if body.approve is None and not gemini.is_configured():
        raise conversations.ChatError(
            503, "chat_unavailable", "Genie is not available. The cart and checkout still work."
        )
    with transaction() as session:
        user = _signed_in_user(session, token)
        started = conversations.start(session, user, conversation_id, body)
    return Turn(request.app, user, started)


@chat_router.post(
    "/{conversation_id}/messages",
    response_class=EventSourceResponse,
    # Refused messages are JSON. With "model", they would be described as event streams.
    responses={
        code: {
            "description": "The message was not accepted. Nothing has happened.",
            "content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/ChatProblem"}}
            },
        }
        for code in (404, 409, 429, 503)
    },
)
async def send_message(
    turn: Annotated[Turn, Depends(_accept_message)],
) -> AsyncIterable[conversations.Event]:
    """Answer a message, or carry out the approved action, as a stream of events.

    Every event has a type. The last one is always "done". If it is missing, the connection
    broke: read the conversation again, and do not send the same message again.
    """
    async for event in turn.stream():
        yield event


@evaluation_router.post("/eval/token")
def create_evaluation_token(body: EvaluationRequest) -> EvaluationToken:
    """Create a new user with this profile and return an MCP token for it.

    The assessment defines this contract. The user has no email or password, so nobody
    can log in as them.
    """
    user = User(**body.model_dump())
    with transaction() as session:
        session.add(user)
        session.flush()
        token, _ = auth.issue_token(session, user.id, "mcp")
    return EvaluationToken(token=token)
