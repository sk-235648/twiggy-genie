"""Chats with Genie: what the browser receives, what is stored, and who may send what when.

Nothing here talks to the AI model. No transaction stays open while the model answers: one
starts a message, and another one saves the result.
"""

import math
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, Field, StringConstraints, TypeAdapter, model_validator
from sqlalchemy import DateTime, case, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.cart import CartInfo, CartItemInfo, OrderRestrictions, RestaurantInfo, RestrictionsInfo
from app.config import settings
from app.models import Allergen, ChatUsage, Conversation, User
from app.orders import Delivery, OrderInfo
from app.profiles import NO_NUL, WebRequest
from app.user_text import is_approval, without_private_details

STORED_TURNS = 20
# After this time a conversation accepts messages again, even if the server has crashed.
# Longer than any answer can take, see app/genie.py.
BUSY_FOR = timedelta(seconds=90)

ChatErrorCode = Literal[
    "chat_unavailable", "conversation_not_found", "turn_conflict", "approval_outdated",
    "rate_limited",
]


class ChatError(Exception):
    """A chat request that was refused before anything happened."""

    def __init__(
        self, status: int, code: ChatErrorCode, message: str, retry_after: int | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.retry_after = retry_after


class ChatProblem(BaseModel):
    """The body of a refused chat request."""

    detail: str
    code: ChatErrorCode
    retry_after: int | None = Field(default=None, description="Seconds, with rate_limited.")


# Events. The browser receives them one by one, and later again as the history.

ApprovalAction = Literal["place_order", "add_to_cart", "cancel_order"]


class TextEvent(BaseModel):
    """A piece of Genie's answer. The pieces of one turn belong together."""

    type: Literal["text"] = "text"
    delta: str


class ProgressEvent(BaseModel):
    """What Genie does while there is nothing else to show. It is not part of the history."""

    type: Literal["progress"] = "progress"
    stage: Literal["understanding", "deciding"] = Field(
        description="understanding: the AI model reads the message. deciding: it reads results."
    )


class ToolStartedEvent(BaseModel):
    type: Literal["tool_started"] = "tool_started"
    id: int = Field(description="Number of the call within this turn.")
    tool: str
    arguments: dict[str, Any] = Field(description="Without the confirmation ID.")
    by: Literal["model", "application"] = Field(description="Who decided on this call.")


class ToolFinishedEvent(BaseModel):
    type: Literal["tool_finished"] = "tool_finished"
    id: int
    ok: bool
    summary: str
    duration_ms: int


class Option(BaseModel):
    """A dish that Genie offers. "The second one" is number 2."""

    number: int
    dish_id: str
    name: str
    restaurant_id: str
    restaurant: str
    price: int = Field(description="Whole rupees.")
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int
    allergens: list[Allergen]
    dish_rating: float
    restaurant_rating: float
    eta_minutes: int | None


class OptionsEvent(BaseModel):
    """Food cards. They replace earlier ones, because the numbers start again at 1."""

    type: Literal["options"] = "options"
    source: Literal["search", "menu"]
    options: list[Option]


class CartEvent(BaseModel):
    type: Literal["cart"] = "cart"
    cart: CartInfo


class ShownPreview(BaseModel):
    """Everything from preview_order except the confirmation ID, which stays on the server."""

    expires_at: datetime
    step: Literal[1, 2]
    steps: Literal[1, 2]
    restaurant: RestaurantInfo
    items: list[CartItemInfo]
    total: int
    restrictions: RestrictionsInfo
    delivery: Delivery
    eta_minutes: int
    warnings: list[str]


class ApprovalEvent(BaseModel):
    """Something that happens only after an explicit yes to exactly this question."""

    type: Literal["approval"] = "approval"
    approval_id: str = Field(description="Belongs on the approval button. Good for one turn.")
    action: ApprovalAction
    question: str
    preview: ShownPreview | None = Field(description="Only with place_order.")


class OrderEvent(BaseModel):
    type: Literal["order"] = "order"
    order: OrderInfo


class QuestionEvent(BaseModel):
    type: Literal["question"] = "question"
    text: str
    choices: list[str] = Field(description="Suggested answers. Can be empty.")


class ErrorEvent(BaseModel):
    type: Literal["error"] = "error"
    code: Literal[
        "busy", "quota_exhausted", "model_unavailable", "refused", "too_long",
        "outcome_unknown", "service_unavailable",
    ]
    message: str
    can_retry: bool = Field(description="Whether sending the message again makes sense.")
    retry_after: int | None = Field(default=None, description="Seconds, if known.")


class Metrics(BaseModel):
    """What this turn used. The evaluation reads it, too."""

    model: str | None = Field(description="null if the AI model was not needed.")
    model_requests: int = Field(description="All requests to the model, also failed ones.")
    failed_model_requests: int
    input_tokens: int
    output_tokens: int
    thinking_tokens: int
    tool_calls: dict[str, int] = Field(description="Calls per tool, whoever decided on them.")
    model_tool_calls: int = Field(description="How many of them the model proposed.")
    first_text_ms: int | None
    model_ms: int
    tools_ms: int
    total_ms: int


class DoneEvent(BaseModel):
    """Always the last event. Without it, the stream broke: read the conversation again."""

    type: Literal["done"] = "done"
    turn: int
    metrics: Metrics


Event = Annotated[
    TextEvent | ProgressEvent | ToolStartedEvent | ToolFinishedEvent | OptionsEvent | CartEvent
    | ApprovalEvent | OrderEvent | QuestionEvent | ErrorEvent | DoneEvent,
    Field(discriminator="type"),
]


# Requests and responses


class ChatMessage(WebRequest):
    """A message, or a click on an approval button."""

    turn: int = Field(ge=1, description="The conversation's turn plus one. Accepted only once.")
    text: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True, min_length=1, max_length=1000, pattern=NO_NUL
            ),
        ]
        | None
    ) = None
    approve: Annotated[str, StringConstraints(max_length=100)] | None = Field(
        default=None, description="The approval_id of the button that was clicked."
    )

    @model_validator(mode="after")
    def _one_of_both(self) -> Self:
        if (self.text is None) == (self.approve is None):
            raise ValueError("send either text or approve")
        return self


class StoredTurn(BaseModel):
    turn: int
    text: str | None = Field(description="Without private details. null for a clicked approval.")
    events: list[Event]


class ConversationInfo(BaseModel):
    id: uuid.UUID
    turn: int = Field(description="The next message needs this number plus one.")
    busy: bool = Field(description="Whether a message is being answered now.")
    approval_id: str | None = Field(
        description="The only approval that can still be given. Buttons with other IDs are old."
    )
    messages: list[StoredTurn] = Field(description=f"The latest {STORED_TURNS} turns.")


# State


class Pending(BaseModel):
    """One exact tool call that waits for the user's yes. It exists for one turn only."""

    id: str = Field(default_factory=lambda: Pending.new_id())
    tool: ApprovalAction
    arguments: dict[str, Any]
    question: str
    cart_version: int | None = None  # the cart that the question was about, for add_to_cart
    asked_at: datetime | None = None  # by the database's clock, for place_order
    then_preview: bool = False  # whether the order preview should follow

    @staticmethod
    def new_id() -> str:
        return secrets.token_urlsafe(12)


class State(BaseModel):
    """What Genie remembers between messages. Carts and orders are always read again."""

    options: list[Option] = []
    # Name and restaurant of dishes that a tool has returned. Others cannot be added to the cart.
    known_dishes: dict[str, str] = {}
    # Restrictions that the user stated but that are not stored with the cart yet.
    stated: OrderRestrictions = OrderRestrictions()
    last_search: dict[str, Any] | None = None
    last_added: str | None = None
    last_order_id: str | None = None
    pending: Pending | None = None


@dataclass
class Started:
    """An accepted message. Nobody else can answer it or use its approval."""

    conversation_id: uuid.UUID
    turn: int
    text: str | None  # without private details
    approved: Pending | None
    declined: Pending | None  # the user was asked for an approval and answered something else
    state: State
    messages: list[StoredTurn]


_turns = TypeAdapter(list[StoredTurn])


# Storage


def create(session: Session, user: User) -> ConversationInfo:
    row = Conversation(user_id=user.id, turn=0, messages=[], state={})
    session.add(row)
    session.flush()
    return ConversationInfo(id=row.id, turn=0, busy=False, approval_id=None, messages=[])


def read(session: Session, user: User, conversation_id: uuid.UUID) -> ConversationInfo:
    row = _find(session, user, conversation_id)
    busy = _is_busy(session, row)
    pending = State.model_validate(row.state).pending
    return ConversationInfo(
        id=row.id,
        turn=row.turn,
        busy=busy,
        approval_id=pending.id if pending and not busy else None,
        messages=_turns.validate_python(row.messages),
    )


def start(
    session: Session, user: User, conversation_id: uuid.UUID, message: ChatMessage
) -> Started:
    """Accept a message, or refuse it before anything happens.

    Each turn number is accepted once. So a repeated request, a second click or an answer to an
    outdated page does nothing. The waiting approval is used up here, whatever the message says.
    """
    row = _find(session, user, conversation_id, lock=True)
    if message.turn != row.turn + 1 or _is_busy(session, row):
        raise ChatError(
            409, "turn_conflict",
            "This conversation has changed, or a message is still being answered. Load it again.",
        )
    state = State.model_validate(row.state)
    pending, state.pending = state.pending, None
    if message.approve is not None:
        # The ID ties a button to the question next to it. An old button approves nothing.
        if pending is None or not secrets.compare_digest(
            pending.id.encode(), message.approve.encode()
        ):
            raise ChatError(
                409, "approval_outdated", "This is no longer the current question. Nothing was done."
            )
        approved = pending
    else:
        approved = pending if pending and is_approval(message.text, pending.tool) else None
    if approved is None:
        _count_message(session, user)

    row.turn = message.turn
    # The database adds this up itself. Asking it for the time first takes two more round trips.
    row.busy_until = func.clock_timestamp(type_=DateTime(timezone=True)) + BUSY_FOR
    row.state = state.model_dump(mode="json")
    text = message.text
    return Started(
        conversation_id=row.id,
        turn=message.turn,
        text=text and without_private_details(text, user.email, user.address),
        approved=approved,
        declined=None if approved else pending,
        state=state,
        messages=_turns.validate_python(row.messages),
    )


def finish(session: Session, started: Started, events: list[BaseModel], state: State) -> bool:
    """Store the answer, unless a newer message was accepted because this one took too long."""
    turn = StoredTurn(turn=started.turn, text=started.text, events=_joined(events))
    messages = [*started.messages, turn][-STORED_TURNS:]
    result = session.execute(
        update(Conversation)
        .where(Conversation.id == started.conversation_id, Conversation.turn == started.turn)
        .values(
            messages=_turns.dump_python(messages, mode="json"),
            state=state.model_dump(mode="json"),
            busy_until=None,
            updated_at=func.now(),
        )
    )
    return result.rowcount == 1


def _joined(events: list[BaseModel]) -> list[BaseModel]:
    """Turn neighbouring pieces of text into one."""
    joined: list[BaseModel] = []
    for event in events:
        if isinstance(event, TextEvent) and joined and isinstance(joined[-1], TextEvent):
            joined[-1] = TextEvent(delta=joined[-1].delta + event.delta)
        else:
            joined.append(event)
    return joined


def _find(
    session: Session, user: User, conversation_id: uuid.UUID, lock: bool = False
) -> Conversation:
    query = select(Conversation).where(
        Conversation.id == conversation_id, Conversation.user_id == user.id
    )
    row = session.scalar(query.with_for_update() if lock else query)
    if row is None:  # another user's conversation looks the same
        raise ChatError(404, "conversation_not_found", "There is no such conversation.")
    return row


def _is_busy(session: Session, row: Conversation) -> bool:
    return row.busy_until is not None and row.busy_until > session.scalar(
        select(func.clock_timestamp())
    )


def _count_message(session: Session, user: User) -> None:
    """Refuse the message if the user has sent too many. A refused one does not count.

    One row per user is enough, and the database makes simultaneous messages wait for each
    other, so this works across all server instances.
    """
    now = func.clock_timestamp()
    new = insert(ChatUsage).values(
        user_id=user.id,
        minute=func.date_trunc("minute", now), minute_count=1,
        day=func.date_trunc("day", now, "UTC"), day_count=1,
    )
    values = {
        "minute": new.excluded.minute,
        "minute_count": case(
            (ChatUsage.minute == new.excluded.minute, ChatUsage.minute_count + 1), else_=1
        ),
        "day": new.excluded.day,
        "day_count": case((ChatUsage.day == new.excluded.day, ChatUsage.day_count + 1), else_=1),
    }
    usage = session.execute(
        new.on_conflict_do_update(index_elements=["user_id"], set_=values).returning(
            ChatUsage.minute_count, ChatUsage.day_count,
            func.extract("epoch", ChatUsage.minute + timedelta(minutes=1) - now),
            func.extract("epoch", ChatUsage.day + timedelta(days=1) - now),
        )
    ).one()
    minute_count, day_count, minute_left, day_left = usage
    for count, limit, seconds, period in (
        (day_count, settings.chat_messages_per_day, day_left, "today"),
        (minute_count, settings.chat_messages_per_minute, minute_left, "in the last minute"),
    ):
        if count > limit:
            raise ChatError(
                429, "rate_limited",
                f"You have sent too many messages {period}. The cart and checkout still work.",
                retry_after=max(1, math.ceil(seconds)),
            )
