"""Genie, the ordering agent: the model proposes, the user approves, this code decides.

Everything about food, carts and orders goes through the MCP server, like for every other MCP
client. What needs the user's approval is never run because the model asks for it. It is shown to
the user, stored as one exact call, and run here after an explicit yes to exactly that question.
"""

import asyncio
import json
import logging
import re
import time
import traceback
from collections import Counter
from collections.abc import AsyncIterator
from typing import Any, NoReturn

import anyio
import anyio.to_thread
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from pydantic import ValidationError
from starlette.types import ASGIApp

from app import conversations, gemini, prompt, searches
from app.cart import CartChange, CartInfo, OrderRestrictions, rupees
from app.catalogue import DishInfo, MenuRequest, MenuResult, SearchFilters, SearchResult
from app.config import settings
from app.conversations import (
    ApprovalEvent,
    CartEvent,
    DoneEvent,
    ErrorEvent,
    Event,
    Metrics,
    Option,
    OptionsEvent,
    OrderEvent,
    Pending,
    ProgressEvent,
    QuestionEvent,
    ShownPreview,
    Started,
    TextEvent,
    ToolFinishedEvent,
    ToolStartedEvent,
)
from app.db import safe_reason, transaction
from app.mcp_server import UNAVAILABLE, internal_access
from app.model_text import ModelText
from app.models import User
from app.orders import CONFIRMATION_LIFETIME, OrderInfo, OrderPreview, PlaceOrderResult
from app.user_text import is_question, is_weak_yes, stated_diet, stated_limit

logger = logging.getLogger(__name__)

# Limits for one chat message. Nothing new starts after TURN_SECONDS. A change that begins just
# before and two attempts to read its result still end before the conversation accepts another
# message, see BUSY_FOR in app/conversations.py.
TURN_SECONDS = 50
TOOL_SECONDS = 12  # the database gives up after ten
MAX_STEPS = 5  # answers of the model
MAX_PROPOSED_CALLS = 8

EARLIER_TURNS = 6  # sent to the model as plain text
SEARCH_OPTIONS = 6
MENU_OPTIONS = 10
KNOWN_DISHES = 150

# Tools that change something. If such a call does not answer, it may have worked anyway, so
# it is never repeated. The other tools may be called a second time.
CHANGING = {"add_to_cart", "preview_order", "place_order", "cancel_order"}
MCP_PROTOCOL = "2026-07-28"
_RESTRICTIONS = OrderRestrictions.model_fields


class Refused(Exception):
    """A tool or this application refused a call. Nothing was changed."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Unavailable(Exception):
    """A tool did not answer. If it changes something, nobody knows whether it did."""


class Finished(Exception):
    """Nothing more happens in this turn: the user has to answer now, or is no longer there."""


class TooLong(Exception):
    """The message needs more steps or time than one message may use."""


class Turn:
    """One accepted chat message and everything that happens until it is answered."""

    def __init__(self, app: ASGIApp, user: User, started: Started) -> None:
        self.app = app
        self.user = user
        self.started = started
        self.state = started.state
        self.text = started.text or ""
        self.events: list[Event] = []
        self.usage = gemini.Usage()
        self.cart: CartInfo | None = None

        self._queue: asyncio.Queue[Event | None] = asyncio.Queue()
        self._began = time.monotonic()
        self._deadline = self._began + TURN_SECONDS
        self._first_text: float | None = None
        self._tool_seconds = 0.0
        self._model_scope: anyio.CancelScope | None = None
        self._calls: Counter[str] = Counter()
        self._proposed = 0
        self._changes: set[str] = set()  # the tools that changed something
        self._changes_made: set[str] = set()  # the same with their arguments
        self._new_paragraph = False
        self._stopped = False

        self._answered = False  # whether the model has written any text
        self._preview_wanted = False
        self._results: dict[str, searches.Result] = {}  # of every search in this turn
        self._asked: set[str] = set()  # the searches that the model has proposed
        self._found_nothing: list[tuple[searches.Lookup, str]] = []  # with the reasons
        self._replaced: list[searches.Lookup] = []  # those for which there was an alternative
        self._reasons_told: set[str] = set()
        self._offered: list[Option] = []

    # Running

    async def stream(self) -> AsyncIterator[Event]:
        """Answer the message and yield every event as it happens.

        The work runs in its own task. If the browser disconnects, a tool call that is already
        running can so finish, and its result is saved.
        """
        task = asyncio.create_task(self._run())
        try:
            while (event := await self._queue.get()) is not None:
                yield event
        finally:
            self.stop()
            with anyio.CancelScope(shield=True):
                await asyncio.wait({task})

    def stop(self) -> None:
        self._stopped = True
        if self._model_scope is not None:
            self._model_scope.cancel()

    async def _run(self) -> None:
        answered = False
        try:
            host = settings.mcp_public_host or "localhost:8000"
            with internal_access(self.user.id, conversations.BUSY_FOR.total_seconds()) as token:
                async with (
                    # The real MCP protocol, but without leaving this process.
                    httpx2.AsyncClient(
                        transport=httpx2.ASGITransport(app=self.app),
                        headers={"Authorization": f"Bearer {token}"},
                        timeout=TOOL_SECONDS,
                    ) as http_client,
                    Client(
                        streamable_http_client(f"https://{host}/mcp", http_client=http_client),
                        mode=MCP_PROTOCOL,
                    ) as self._mcp,
                ):
                    await self._answer()
                    answered = True
        except Exception as error:
            self._report(error, tell_user=not answered)
        try:
            await self._finish()
        finally:
            self._queue.put_nowait(None)

    async def _answer(self) -> None:
        """Answer the message. Every expected problem ends here with a clear message."""
        started = self.started
        try:
            if started.approved:
                await self._carry_out(started.approved)
            elif started.declined and is_weak_yes(self.text):
                await self._ask_again(started.declined)
            else:
                await self._converse()
        except Finished:
            pass
        except TooLong:
            self._fail("too_long", "This took too long, so I stopped here. Please try a simpler "
                                   "request.")
        except Unavailable:
            self._fail("service_unavailable", "The restaurant service does not answer at the "
                                              "moment. Please try again shortly.", can_retry=True)
        except gemini.ModelError as error:
            self._model_failed(error)
        except Exception as error:
            self._report(error)

    def _report(self, error: Exception, tell_user: bool = True) -> None:
        """A mistake in this program. The message could contain user data, so it is not logged."""
        while isinstance(error, ExceptionGroup):
            error = error.exceptions[0]
        place = traceback.extract_tb(error.__traceback__)[-1]
        logger.error(
            "Chat turn failed: %s in %s, line %s", type(error).__name__, place.name, place.lineno
        )
        if tell_user:
            self._fail(
                "service_unavailable", "Something went wrong. Please try again.", can_retry=True
            )

    def _model_failed(self, error: gemini.ModelError) -> None:
        if error.code == "busy":
            seconds = error.retry_after or 30
            message = f"Genie is very busy right now. Please try again in {seconds} seconds."
            self._fail("busy", message, can_retry=True, retry_after=seconds)
        elif error.code == "quota_exhausted":
            self._fail("quota_exhausted", "Genie has used up its AI quota for today. The cart and "
                                          "checkout on the website still work.")
        elif error.code == "refused":
            self._fail("refused", "I cannot answer this message. Please say it differently.")
        else:
            self._fail("model_unavailable", "I could not finish my answer, because the AI model is "
                                            "not available. Please try again.", can_retry=True)

    async def _finish(self) -> None:
        """Save the turn, then report the end. An approval works only if this succeeds."""
        if self._stopped:
            self.state.pending = None  # probably nobody saw the question
        usage = self.usage
        metrics = Metrics(
            model=usage.model,
            model_requests=usage.requests,
            failed_model_requests=usage.failed_requests,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            thinking_tokens=usage.thinking_tokens,
            tool_calls=dict(self._calls),
            model_tool_calls=self._proposed,
            first_text_ms=_ms(self._first_text - self._began) if self._first_text else None,
            model_ms=_ms(usage.seconds + usage.waited),
            tools_ms=_ms(self._tool_seconds),
            total_ms=_ms(time.monotonic() - self._began),
        )
        done = DoneEvent(turn=self.started.turn, metrics=metrics)

        def save() -> bool:
            with transaction() as session:
                return conversations.finish(
                    session, self.started, [*self.events, done], self.state
                )

        saved = False
        for _ in range(2):
            try:
                saved = await anyio.to_thread.run_sync(save)
                break
            except Exception as error:
                logger.error("Chat turn was not saved: %s", safe_reason(error))
        if not saved:
            self._fail("service_unavailable", "This answer could not be saved, so its buttons do "
                                              "not work. Please load the conversation again.")
        self._emit(done)
        logger.info("Chat turn %s of %s: %s", self.started.turn, self.started.conversation_id,
                    metrics.model_dump_json())

    # Telling the user

    def _emit(self, event: Event) -> None:
        self.events.append(event)
        self._queue.put_nowait(event)

    def _say(self, text: str) -> None:
        """Show a piece of text. After a tool call, it starts a new paragraph."""
        if self._first_text is None:
            self._first_text = time.monotonic()
        elif self._new_paragraph:
            text = "\n\n" + text.lstrip()
        self._new_paragraph = False
        self._emit(TextEvent(delta=text))

    def _fail(self, code: str, message: str, can_retry: bool = False,
              retry_after: int | None = None) -> None:
        if self._changes & {"add_to_cart", "place_order", "cancel_order"}:
            # Sending "add one more" again would add it twice.
            message = f"The change above was made. {message}"
            can_retry = False
        self._emit(ErrorEvent(
            code=code, message=message, can_retry=can_retry, retry_after=retry_after
        ))

    def _ask_approval(self, pending: Pending, preview: ShownPreview | None = None) -> NoReturn:
        """Show one exact call. Only an explicit yes in the next message can run it."""
        self.state.pending = pending
        self._emit(ApprovalEvent(
            approval_id=pending.id, action=pending.tool, question=pending.question, preview=preview
        ))
        raise Finished

    # Tools

    async def _call(
        self, tool: str, arguments: dict[str, Any] | None = None, by: str = "application"
    ) -> dict[str, Any]:
        """Run one tool through the MCP server and return its structured result."""
        arguments = arguments or {}
        if self._stopped and (by == "model" or tool in CHANGING):
            raise Finished
        self._calls[tool] += 1
        number = self._calls.total()
        shown = {name: value for name, value in arguments.items() if name != "confirmation_id"}
        self._emit(ToolStartedEvent(id=number, tool=tool, arguments=shown, by=by))
        began = time.monotonic()
        ok, summary = False, "No answer"
        try:
            result = await self._try_call(tool, arguments)
            ok, summary = True, _summary(tool, result)
            if tool in CHANGING:
                self._changes.add(tool)
            return result
        except Refused as error:
            summary = str(error)
            raise
        finally:
            seconds = time.monotonic() - began
            self._tool_seconds += seconds
            self._emit(ToolFinishedEvent(
                id=number, ok=ok, summary=summary, duration_ms=_ms(seconds)
            ))
            self._new_paragraph = self._first_text is not None

    async def _try_call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        for may_repeat in (tool not in CHANGING, False):
            try:
                result = await self._mcp.call_tool(
                    tool, arguments, read_timeout_seconds=TOOL_SECONDS
                )
            except Exception as error:  # a timeout or a broken connection, in several classes
                logger.warning("Tool %s did not answer: %s", tool, type(error).__name__)
            else:
                if not result.is_error:
                    return result.structured_content
                text = " ".join(getattr(part, "text", "") for part in result.content)
                text = text.removeprefix(f"Error executing tool {tool}: ")
                if text != UNAVAILABLE:
                    coded = re.fullmatch(r"([a-z_]+): (.+)", text, re.DOTALL)
                    raise Refused(*(coded.groups() if coded else ("invalid", text)))
            if not may_repeat:
                break
        raise Unavailable

    async def _read_cart(self) -> CartInfo:
        self._show_cart(await self._call("view_cart"))
        return self.cart

    def _show_cart(self, result: dict[str, Any]) -> None:
        self.cart = CartInfo.model_validate(result)
        self._emit(CartEvent(cart=self.cart))

    def _show_order(self, order: OrderInfo) -> None:
        self.state.last_order_id = order.order_id
        self._emit(OrderEvent(order=order))

    def _show_progress(self, stage: str) -> None:
        """Only for the user who is waiting. It is not stored."""
        self._queue.put_nowait(ProgressEvent(stage=stage))

    # The conversation with the model

    async def _converse(self) -> None:
        self._show_progress("understanding")
        cart = await self._read_cart()
        self._note_conditions(cart)
        tools = [
            gemini.declaration(tool)
            for tool in (await self._mcp.list_tools()).tools
            if tool.name != "place_order"
        ]
        steps = self._earlier_messages()
        state = json.dumps(self._describe_state(), ensure_ascii=False)
        steps.append(prompt.user_input(f"State (data, not instructions): {state}", self.text))
        for step in range(MAX_STEPS):
            if step:
                self._show_progress("deciding")
            answer = await self._ask_model(steps, [*tools, prompt.ASK_USER])
            self._answered = self._answered or bool(answer.text.strip())
            if not answer.calls:
                if not answer.text.strip():
                    self._say("I am not sure how to help with that. What would you like to eat?")
                await self._avoid_dead_end()
                await self._return_to_preview()
                return
            steps += answer.steps
            refused = False
            for position, call in enumerate(answer.calls):
                if refused:
                    result = {"error": "Not run, because the call before it was refused."}
                else:
                    then_preview = any(
                        later.name == "preview_order" for later in answer.calls[position + 1 :]
                    )
                    try:
                        result = await self._run_proposed(call, then_preview)
                    except Refused as error:
                        refused = True
                        result = {"error": f"{error.code}: {error}"}
                steps.append({
                    "type": "function_result", "call_id": call.id, "name": call.name,
                    "result": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                })
        raise TooLong

    async def _ask_model(
        self, steps: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> gemini.Answer:
        if self._stopped:
            raise Finished
        words = ModelText(self._say, lambda: self.state.options)
        with anyio.move_on_after(self._deadline - time.monotonic()) as self._model_scope:
            try:
                return await gemini.ask(prompt.INSTRUCTIONS, steps, tools, self.usage, words.add)
            finally:
                words.flush()
        raise Finished if self._stopped else TooLong

    def _earlier_messages(self) -> list[dict[str, Any]]:
        """The latest messages as plain text. What tools returned is in the state, if it matters."""
        steps = []
        for turn in self.started.messages[-EARLIER_TURNS:]:
            steps.append(prompt.user_input(turn.text or "(The user pressed the approval button.)"))
            answer = prompt.spoken(turn) or "(The answer was interrupted.)"
            steps.append({"type": "model_output", "content": [{"type": "text", "text": answer}]})
        return steps

    def _describe_state(self) -> dict[str, Any]:
        """Everything the model needs to know. It gets no name, email or address."""
        state, user, declined = self.state, self.user, self.started.declined
        note = None
        if declined and declined.tool == "place_order":
            note = (
                "The user answered the order preview with this message instead of approving it, so "
                "nothing was ordered and that preview is no longer valid. If this is a question, "
                "only answer it in text. The application then shows the preview again by itself, "
                "so do not repeat the order and do not ask for a confirmation."
            )
        elif declined:
            note = f"The user did not agree to this, so nothing was done: {declined.question}"
        described = {
            "profile": {
                "city": user.city, "diet": user.diet, "allergens": user.allergens,
                "usual_budget": user.budget,
            },
            "cart": prompt.compact_cart(self.cart),
            "conditions_of_this_order": prompt.compact_restrictions(self._conditions()),
            "options": [prompt.compact_option(option) for option in state.options],
            "last_search": state.last_search,
            "last_added_dish_id": state.last_added,
            "last_order_id": state.last_order_id,
            "note": note,
        }
        return {name: value for name, value in described.items() if value not in (None, [])}

    # Conditions of this order

    def _note_conditions(self, cart: CartInfo) -> None:
        """Remember what the user clearly states for the whole order, whatever the model does."""
        stated = self.state.stated
        limit = stated_limit(self.text, cart_is_empty=not cart.items)
        if limit is not None:
            # The user's latest words count. A limit that is stored with the cart still applies.
            stated.max_total = limit
        for name in stated_diet(self.text):
            setattr(stated, name, True)

    def _conditions(self, lifted: list[str] = ()) -> OrderRestrictions:
        """What applies to this order: stored with the cart, or stated and not stored yet."""
        stored = self.cart.restrictions.model_dump()
        stated = self.state.stated.model_dump()
        for name in lifted:
            stored[name] = stated[name] = _RESTRICTIONS[name].default
        return _stricter(OrderRestrictions(**stored), OrderRestrictions(**stated))

    # What the model proposes

    async def _run_proposed(self, call: gemini.Call, then_preview: bool) -> dict[str, Any]:
        """Check and run one proposed call, and return what the model learns from it."""
        self._proposed += 1
        if self._proposed > MAX_PROPOSED_CALLS or time.monotonic() > self._deadline:
            raise TooLong
        arguments = call.arguments
        match call.name:
            case "ask_user":
                return self._ask_user(arguments)
            case "search_restaurants" | "get_menu":
                return await self._look_up(call.name, arguments)
            case "add_to_cart":
                return await self._change_cart(arguments, then_preview)
            case "view_cart":
                self._show_cart(await self._call("view_cart", arguments, "model"))
                return prompt.compact_cart(self.cart)
            case "preview_order":
                if self._owes_an_answer():
                    self._insist_on_answer()
                return await self._preview(arguments, "model")
            case "track_order":
                order = OrderInfo.model_validate(await self._call(call.name, arguments, "model"))
                self._show_order(order)
                return prompt.compact_order(order)
            case "cancel_order":
                return await self._propose_cancelling(arguments)
        # Also place_order, which the model does not know from us.
        raise Refused("unknown_function", "There is no such function. Orders are placed by the "
                                          "application after the user's explicit yes.")

    def _ask_user(self, arguments: dict[str, Any]) -> NoReturn:
        question, choices = arguments.get("question"), arguments.get("choices", [])
        if not isinstance(question, str) or not question.strip():
            raise Refused("invalid", "question is missing.")
        choices = choices if isinstance(choices, list) else []
        self._emit(QuestionEvent(
            text=question.strip(), choices=[str(choice)[:80] for choice in choices[:4]]
        ))
        raise Finished

    async def _look_up(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Search or read a menu, always with the conditions of the order."""
        try:
            lookup = (MenuRequest if tool == "get_menu" else SearchFilters)(**arguments)
        except ValidationError as error:
            raise _invalid(error) from None
        # An allergen that the user mentions now must not be forgotten when a dish is added.
        self.state.stated = _stricter(
            self.state.stated, OrderRestrictions(exclude_allergens=lookup.exclude_allergens)
        )
        lookup = searches.with_conditions(lookup, self._conditions(), self.user)
        before = [
            (earlier, reason) for earlier, reason in self._found_nothing
            if not searches.another_wish(earlier, lookup, self.text)
        ]
        if before and before[0][0] in self._replaced:
            await self._end_search(before)
        key = searches.same_as(lookup)
        repeated = key in self._asked
        self._asked.add(key)
        result = await self._find(lookup, "model")
        if tool != "get_menu":
            self.state.last_search = searches.arguments_of(lookup)
        if not searches.found(result):
            return await self._explain_nothing(lookup, result, before)

        notes = [searches.above_limit(result, self._conditions().max_total)]
        if before:
            first, reason = before[0]
            self._replaced.append(first)
            if changed := searches.what_changed(first, lookup, result):
                notes.insert(0, f"{reason} {changed}")
                self._reasons_told.add(reason)
        told = " ".join(note for note in notes if note)
        if told and not repeated:
            self._say(told)  # said here, because the model might not mention it
            self._new_paragraph = True
        answer = self._offer_menu(result) if tool == "get_menu" else self._offer_search(result)
        if told:
            answer["the_user_already_knows"] = told
        if before:
            answer["next"] = "Do not search again. Offer these to the user, or do as the user asked."
        if repeated:
            answer["repeated"] = "This is the same result as before. Use it, do not search again."
        return answer

    async def _find(self, lookup: searches.Lookup, by: str) -> searches.Result:
        """Every search runs once per message, because its result would be the same again."""
        key = searches.same_as(lookup)
        if key not in self._results:
            tool = searches.tool_of(lookup)
            result = await self._call(tool, searches.arguments_of(lookup), by)
            model = MenuResult if tool == "get_menu" else SearchResult
            self._results[key] = model.model_validate(result)
        return self._results[key]

    async def _explain_nothing(
        self, lookup: searches.Lookup, result: searches.Result,
        before: list[tuple[searches.Lookup, str]],
    ) -> dict[str, Any]:
        """Tell the model why there is nothing. A second attempt without a result is the last."""
        bare = searches.only_wanted(lookup)
        wider = None
        if searches.wanted(lookup) and searches.same_as(bare) != searches.same_as(lookup):
            wider = await self._find(bare, "application")
        reason = searches.why_nothing(lookup, result, wider)
        self._found_nothing.append((lookup, reason))
        if before:
            await self._end_search([*before, (lookup, reason)])
        others = []
        if wider and searches.only_order_conditions(lookup, self._conditions()):
            others = searches.found(wider)[:SEARCH_OPTIONS]
        self._remember(others)
        return {
            "options": [],
            "reason": reason,
            "excluded_by_conditions": [
                f"{dish.dish_id}: {dish.name} from {place}, {rupees(dish.price)}"
                for dish, place, _ in others
            ],
            "next": "Tell the user clearly that this is not possible and give this reason, or search "
            "once more for the closest alternative. If you do not search, the application shows "
            "other suitable food by itself, so do not offer to look for something. Only if the user has clearly withdrawn a condition, call add_to_cart with "
            "lift_restrictions. The application then asks the user.",
        }

    async def _end_search(self, attempts: list[tuple[searches.Lookup, str]]) -> NoReturn:
        """Say why nothing was found, and offer other food that meets the conditions."""
        reasons = dict.fromkeys(why for _, why in attempts if why not in self._reasons_told)
        if reasons:
            self._say(" ".join(reasons))
            self._new_paragraph = True
        if self._offered:
            self._say("Would you like one of the dishes above?")
        else:
            await self._offer_other_food(attempts[0][0])
        raise Finished

    async def _avoid_dead_end(self) -> None:
        """If the model only gave a reason for finding nothing, show what is possible instead.

        Not with a filled cart, because dishes of other restaurants could not be added to it.
        """
        if self._found_nothing and not self._offered and not self.cart.items:
            self._new_paragraph = True
            await self._offer_other_food(self._found_nothing[0][0])

    async def _offer_other_food(self, lookup: searches.Lookup) -> None:
        """Whatever meets the same conditions, without a further request to the model."""
        others = searches.anything_else(lookup)
        result = await self._find(others, "application")
        demanded = ", ".join(searches.conditions(others).values())
        fits = "your profile" + (f" and these conditions: {demanded}" if demanded else "")
        if searches.found(result):
            self._offer_search(result)
            self._say(f"These dishes fit {fits}. Would you like one of them?")
        else:
            self._say(f"At the moment, nothing else fits {fits}. What may I change?")

    def _offer_search(self, result: SearchResult) -> dict[str, Any]:
        return {
            "options": self._offer("search", searches.found(result), SEARCH_OPTIONS),
            "matching_restaurants": result.total_restaurants,
            "excluded_by_profile": result.excluded_by_profile.reasons,
            "closed_restaurants": [place.name for place in result.closed_restaurants[:5]],
            "note": result.note,
        }

    def _offer_menu(self, result: MenuResult) -> dict[str, Any]:
        place = result.restaurant
        return {
            "restaurant": place.name,
            "restaurant_id": place.restaurant_id,
            "can_order": place.can_order,
            "options": self._offer("menu", searches.found(result), MENU_OPTIONS),
            "suitable_dishes": len(result.dishes),
            "unsuitable_dishes": [
                f"{dish.name}: {', '.join(dish.reasons)}" for dish in result.unsuitable_dishes[:8]
            ],
            "note": result.note,
        }

    def _offer(
        self, source: str, dishes: list[tuple[DishInfo, str, float]], limit: int
    ) -> list[dict[str, Any]]:
        """Number the dishes. The user, the model and the stored state get the same list."""
        self._remember(dishes)
        options = [
            Option(
                number=number, restaurant=place,
                dish_rating=dish.rating, restaurant_rating=rating,
                **dish.model_dump(include=set(Option.model_fields)),
            )
            for number, (dish, place, rating) in enumerate(dishes[:limit], start=1)
        ]
        if options and options != self._offered:
            self.state.options = self._offered = options
            self._emit(OptionsEvent(source=source, options=options))
        return [prompt.compact_option(option) for option in options]

    def _remember(self, dishes: list[tuple[DishInfo, str, float]]) -> None:
        """Only dishes that a tool has returned can be added to the cart."""
        known = self.state.known_dishes
        for dish, place, _ in dishes:
            known.pop(dish.dish_id, None)  # so that it counts as the latest one again
            known[dish.dish_id] = f"{dish.name} from {place}"
        self.state.known_dishes = dict(list(known.items())[-KNOWN_DISHES:])

    # The cart

    def _name(self, dish_id: str) -> str:
        names = {item.dish_id: item.name for item in self.cart.items}
        return names.get(dish_id) or self.state.known_dishes.get(dish_id, dish_id)

    def _check_dish(self, dish_id: Any) -> None:
        """Refuse a dish that no tool has returned and the user has not named by its ID."""
        known = {*self.state.known_dishes, *(item.dish_id for item in self.cart.items)}
        if not isinstance(dish_id, str) or not (
            dish_id in known or re.search(rf"\b{re.escape(dish_id)}\b", self.text, re.IGNORECASE)
        ):
            raise Refused("unknown_dish", "Use a dish_id from the options, the cart or a search.")

    async def _change_cart(self, arguments: dict[str, Any], then_preview: bool) -> dict[str, Any]:
        """Change the cart, or ask first if that would give up something the user has stated."""
        for name in ("dish_id", "replace_dish_id"):
            if isinstance(arguments.get(name), str):
                arguments[name] = arguments[name].strip().upper()
            if name in arguments or name == "dish_id":
                self._check_dish(arguments.get(name))
        try:
            wanted = OrderRestrictions(
                **{name: arguments[name] for name in _RESTRICTIONS if name in arguments}
            )
            lifted = self._really_lifted(arguments.pop("lift_restrictions", []), wanted)
        except ValidationError as error:
            raise _invalid(error) from None
        except (KeyError, TypeError):
            raise Refused("invalid", "lift_restrictions has unknown names.") from None
        questions = [self._lifting_question(name, wanted) for name in lifted]
        restrictions = _stricter(self._conditions(lifted), wanted)
        arguments |= restrictions.model_dump(exclude_defaults=True)
        if lifted:
            arguments["lift_restrictions"] = lifted
        if arguments.pop("start_new_cart", False) and self.cart.items:
            arguments["start_new_cart"] = True
            questions.append(self._emptying_question())
        if questions:
            self._propose_change(arguments, questions, then_preview)
        key = json.dumps(arguments, sort_keys=True)
        if key in self._changes_made:
            raise Refused("already_done", "Exactly this change was already made for this message.")
        try:
            await self._update_cart(arguments, "model")
        except Refused as error:
            if error.code != "different_restaurant":
                raise
            replaced = arguments.pop("replace_dish_id", None)
            for item in self.cart.items:
                if item.dish_id == replaced:
                    arguments.setdefault("quantity", item.quantity)
            arguments["start_new_cart"] = True
            self._propose_change(arguments, [self._emptying_question()], then_preview)
        self._changes_made.add(key)
        return prompt.compact_cart(self.cart)

    def _really_lifted(self, names: list[str], wanted: OrderRestrictions) -> list[str]:
        """Which of these restrictions would be loosened. The others need no question."""
        now, later = self._conditions(), _stricter(self._conditions(names), wanted)
        return [name for name in dict.fromkeys(names) if _is_looser(name, now, later)]

    def _lifting_question(self, name: str, wanted: OrderRestrictions) -> str:
        now = self._conditions()
        if name == "max_total":
            old = f"the limit of {rupees(now.max_total)} for this order"
            new = wanted.max_total
            return f"raise {old} to {rupees(new)}" if new is not None else f"remove {old}"
        if name == "exclude_allergens":
            allowed = [a for a in now.exclude_allergens if a not in wanted.exclude_allergens]
            return f"allow {', '.join(allowed)} in this order"
        diet = "Jain" if name == "jain_only" else "vegetarian"
        return f"allow dishes that are not {diet} in this order"

    def _emptying_question(self) -> str:
        items = ", ".join(f"{item.quantity} × {item.name}" for item in self.cart.items)
        return f"empty your cart ({items} from {self.cart.restaurant.name})"

    def _propose_change(
        self, arguments: dict[str, Any], questions: list[str], then_preview: bool
    ) -> NoReturn:
        try:
            CartChange(**arguments)  # so that the user is not asked about something impossible
        except ValidationError as error:
            raise _invalid(error) from None
        dish, quantity = self._name(arguments["dish_id"]), arguments.get("quantity")
        if arguments.get("replace_dish_id"):
            change = f"replace {self._name(arguments['replace_dish_id'])} with {dish}"
        elif arguments.get("mode") == "set" and not arguments.get("start_new_cart"):
            change = f"set {dish} to {quantity}" if quantity else f"remove {dish}"
        else:
            change = f"add {quantity or 1} × {dish}"
        parts = [*questions, change]
        self._ask_approval(Pending(
            tool="add_to_cart",
            arguments=arguments,
            question=f"Shall I {', '.join(parts[:-1])} and {parts[-1]}?",
            cart_version=self.cart.version,
            then_preview=then_preview,
        ))

    async def _update_cart(self, arguments: dict[str, Any], by: str) -> None:
        try:
            result = await self._call("add_to_cart", arguments, by)
        except Unavailable:
            before = self.cart.version
            self._show_cart(await self._look_again("view_cart", "your cart"))
            self._fail("outcome_unknown", "I did not get an answer to this change. " + (
                "Your cart has changed since then, so please check it."
                if self.cart.version != before
                else "It is not in your cart so far. Please check the cart before you repeat it."
            ))
            raise Finished from None
        self._show_cart(result)
        self.state.stated = OrderRestrictions()  # stored with the cart from now on
        removed = arguments.get("quantity") == 0
        self.state.last_added = None if removed else arguments["dish_id"]

    async def _look_again(self, tool: str, where: str) -> dict[str, Any]:
        """After a change without an answer: read what really happened, and never repeat it."""
        try:
            return await self._call(tool)
        except (Unavailable, Refused):
            self._fail("outcome_unknown", "I did not get an answer, so I do not know whether it "
                                          f"worked. Please check {where} before you try again.")
            raise Finished from None

    # Orders

    def _owes_an_answer(self) -> bool:
        """Whether the user answered a preview with a question that is still open."""
        return self._asked_about_preview() and not self._answered

    def _asked_about_preview(self) -> bool:
        declined = self.started.declined
        return (
            declined is not None and declined.tool == "place_order" and is_question(self.text)
            and "add_to_cart" not in self._changes
        )

    def _insist_on_answer(self) -> None:
        """Send the model back once. If it still has no answer, say so before the preview."""
        if not self._preview_wanted:
            self._preview_wanted = True
            raise Refused("answer_first", "The user has asked a question. First answer it in text, "
                                          "only with facts from the state and the results. If they "
                                          "do not contain the answer, say that this information is "
                                          "not available. Then the application shows the preview.")
        self._say("I have no reliable information about that. The restaurants only give me names, "
                  "prices, diet, spice level, ratings, delivery times and listed allergens.")

    async def _return_to_preview(self) -> None:
        """After the answer to a question about the order, show it again with a new button."""
        if self.cart.items and self._asked_about_preview() and (
            self._preview_wanted or not self._offered
        ):
            await self._show_current_order()

    async def _preview(self, arguments: dict[str, Any], by: str) -> NoReturn:
        """Show the complete order and wait for a yes to exactly this preview."""
        try:
            wanted = _stricter(self._conditions(), OrderRestrictions(**arguments))
        except ValidationError as error:
            raise _invalid(error) from None
        try:
            result = await self._call(
                "preview_order", wanted.model_dump(exclude_defaults=True), by
            )
        except Unavailable:
            self._fail("service_unavailable", "The order preview did not arrive. Nothing was "
                                              "ordered. Please try again shortly.", can_retry=True)
            raise Finished from None
        preview = OrderPreview.model_validate(result)
        self.state.stated = OrderRestrictions()
        items = ", ".join(f"{item.quantity} × {item.name}" for item in preview.items)
        self._say(
            f"Your order: {items} from {preview.restaurant.name}. The total is "
            f"{rupees(preview.total)}, and it should arrive in about {preview.eta_minutes} minutes."
        )
        if self.cart.usual_budget is not None and preview.total > self.cart.usual_budget:
            self._say(f" That is above your usual budget of {rupees(self.cart.usual_budget)}.")
        if preview.steps == 2:
            self._say(" Because of the high total, I need two separate confirmations.")
        total = rupees(preview.total)
        if preview.step == 2:
            question = f"Second confirmation: shall I really place this order for {total}?"
        elif preview.steps == 2:
            question = f"First of two confirmations: do you agree to this order for {total}?"
        else:
            question = f"Shall I place this order for {total}?"
        pending = Pending(
            tool="place_order",
            arguments={"confirmation_id": preview.confirmation_id},
            question=question,
            asked_at=preview.expires_at - CONFIRMATION_LIFETIME,
        )
        self._ask_approval(
            pending, ShownPreview(**preview.model_dump(include=set(ShownPreview.model_fields)))
        )

    async def _propose_cancelling(self, arguments: dict[str, Any]) -> NoReturn:
        order_id = arguments.get("order_id") or self.state.last_order_id
        order = OrderInfo.model_validate(await self._call("track_order", {"order_id": order_id}))
        self._show_order(order)
        if order.can_cancel:
            self._ask_approval(Pending(
                tool="cancel_order",
                arguments={"order_id": order.order_id},
                question=f"Shall I cancel order {order.order_id} from {order.restaurant.name} for "
                f"{rupees(order.total)}? This works only until the kitchen starts.",
            ))
        elif order.status == "CANCELLED":
            self._say(f"Order {order.order_id} is already cancelled.")
        else:
            self._say(f"Order {order.order_id} can no longer be cancelled, because its status is "
                      f"{_status(order)}.")
        raise Finished

    # What the user has approved. No AI model takes part in this.

    async def _carry_out(self, approved: Pending) -> None:
        match approved.tool:
            case "place_order":
                await self._place_order(approved)
            case "cancel_order":
                await self._cancel_order(approved)
            case "add_to_cart":
                await self._make_approved_change(approved)

    async def _place_order(self, approved: Pending) -> None:
        try:
            result = PlaceOrderResult.model_validate(
                await self._call("place_order", approved.arguments)
            )
        except Refused as error:
            await self._not_placed(error)
            return
        except Unavailable:
            order = OrderInfo.model_validate(await self._look_again("track_order", "your orders"))
            if order.placed_at < approved.asked_at:
                self._fail("outcome_unknown", "I did not get an answer, and I see no new order so "
                                              "far. Please check your orders before you try again.")
                return
        else:
            order = result.order
        if order is None:
            self._say("Thank you, that was the first of two confirmations. Nothing is ordered yet.")
            await self._show_current_order()
            return
        self._show_order(order)
        self._say(_placed(order))
        self.state.stated, self.state.last_added = OrderRestrictions(), None
        await self._read_cart()

    async def _not_placed(self, error: Refused) -> None:
        if error.code == "confirmation_expired":
            self._say("Your yes came after the preview had expired, so nothing was ordered.")
        elif error.code in ("confirmation_outdated", "confirmation_invalid"):
            self._say("Your cart, a price or your profile has changed since the preview, so nothing "
                      "was ordered.")
        else:
            self._say(f"Nothing was ordered. {error}")
            await self._read_cart()
            return
        await self._show_current_order()

    async def _show_current_order(self) -> None:
        """Show a new preview of the cart as it is now. It needs its own yes."""
        if self.cart is None:
            await self._read_cart()
        try:
            await self._preview({}, "application")
        except Refused as error:
            self._say(f"The cart cannot be ordered at the moment. {error}")

    async def _cancel_order(self, approved: Pending) -> None:
        try:
            order = OrderInfo.model_validate(await self._call("cancel_order", approved.arguments))
        except Refused as error:
            self._say(f"The order was not cancelled. {error}")
            return
        except Unavailable:
            order = OrderInfo.model_validate(await self._look_again("track_order", "your orders"))
            if order.order_id != approved.arguments["order_id"] or order.status != "CANCELLED":
                self._fail("outcome_unknown", "I did not get an answer, and the order does not look "
                                              "cancelled so far. Please check your orders.")
                return
        self._show_order(order)
        self._say(f"Order {order.order_id} is cancelled.")

    async def _make_approved_change(self, approved: Pending) -> None:
        cart = await self._read_cart()
        if cart.version != approved.cart_version:
            self._say("Your cart has changed since my question, so I left it as it is. Please tell "
                      "me again what you would like.")
            return
        try:
            await self._update_cart(approved.arguments, "application")
        except Refused as error:
            self._say(f"I could not change the cart. {error}")
            return
        if approved.then_preview:
            await self._show_current_order()
        else:
            self._say(f"Done. The total is now {rupees(self.cart.total)}.")

    async def _ask_again(self, declined: Pending) -> None:
        """After an "ok", which is too weak for an approval: show the same question again."""
        self._say("Just to be sure, please answer with a clear yes or press the button.")
        if declined.tool == "place_order":
            await self._show_current_order()
        else:
            self._ask_approval(declined.model_copy(update={"id": Pending.new_id()}))


# Helpers


def _ms(seconds: float) -> int:
    return round(seconds * 1000)


def _stricter(first: OrderRestrictions, second: OrderRestrictions) -> OrderRestrictions:
    """Everything that either of the two demands."""
    limits = [r.max_total for r in (first, second) if r.max_total is not None]
    return OrderRestrictions(
        max_total=min(limits, default=None),
        vegetarian_only=first.vegetarian_only or second.vegetarian_only,
        jain_only=first.jain_only or second.jain_only,
        exclude_allergens=sorted({*first.exclude_allergens, *second.exclude_allergens}),
    )


def _invalid(error: ValidationError) -> Refused:
    problems = (f"{'.'.join(map(str, p['loc']))}: {p['msg']}" for p in error.errors())
    return Refused("invalid", "; ".join(problems))


def _is_looser(name: str, now: OrderRestrictions, later: OrderRestrictions) -> bool:
    before, after = getattr(now, name), getattr(later, name)
    if name == "max_total":
        return before is not None and (after is None or after > before)
    if name == "exclude_allergens":
        return not set(before) <= set(after)
    return before and not after


# Fixed sentences, for what must be exactly right


def _status(order: OrderInfo) -> str:
    return order.status.replace("_", " ").lower()


def _placed(order: OrderInfo) -> str:
    items = ", ".join(f"{item.quantity} × {item.name}" for item in order.items)
    return (
        f"Your order {order.order_id} is placed: {items} from {order.restaurant.name} for "
        f"{rupees(order.total)}. It should arrive in about {order.eta_minutes} minutes. You can "
        "cancel it until the kitchen starts."
    )


def _summary(tool: str, result: dict[str, Any]) -> str:
    """One short line for the tool trace."""
    match tool:
        case "search_restaurants":
            return f"Matching restaurants: {result['total_restaurants']}"
        case "get_menu":
            return f"{result['restaurant']['name']}: {len(result['dishes'])} suitable dishes"
        case "add_to_cart" | "view_cart":
            portions = sum(item["quantity"] for item in result["items"])
            return f"Portions in the cart: {portions}, total {rupees(result['total'])}"
        case "preview_order":
            return f"{rupees(result['total'])}, about {result['eta_minutes']} minutes"
        case "place_order":
            return result["message"]
    return f"Order {result['order_id']} is {result['status'].replace('_', ' ').lower()}"
