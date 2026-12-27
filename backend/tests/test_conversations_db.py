"""Who may send which chat message when, on the isolated test database. No AI model is involved."""

import uuid

import pytest
from sqlalchemy import event

from app import conversations, db
from app.config import settings
from app.conversations import (
    ChatError,
    ChatMessage,
    Pending,
    State,
    TextEvent,
    create,
    finish,
    read,
    start,
)
from app.models import User
from commerce import at_the_same_time, new_user, run, sql

ORDER = {
    "tool": "place_order", "arguments": {"confirmation_id": "f" * 32}, "question": "Shall I order?",
}


@pytest.fixture(autouse=True)
def plenty(monkeypatch):
    monkeypatch.setattr(settings, "chat_messages_per_minute", 1000)
    monkeypatch.setattr(settings, "chat_messages_per_day", 1000)


@pytest.fixture
def user(kitchens):
    return new_user()


def say(user, chat, turn, text=None, **options):
    """Accept a message, or return the error."""
    try:
        return run(start, user, chat, ChatMessage(turn=turn, text=text, **options))
    except ChatError as error:
        return error


def answer(started, text="Fine.", pending=None):
    with db.transaction() as session:
        state = State(pending=pending)
        return finish(session, started, [TextEvent(delta=piece) for piece in text], state)


def waiting_chat(user, **pending):
    """A conversation in which one question waits for a yes."""
    chat = run(create, user).id
    question = Pending(**ORDER | pending)
    assert answer(say(user, chat, 1, "order it"), pending=question)
    return chat, question


def test_each_turn_is_accepted_once_and_in_order(user):
    chat = run(create, user).id

    first = say(user, chat, 1, "hello")
    assert (first.turn, first.text, first.approved, first.declined) == (1, "hello", None, None)
    # The same message again, the next one too early, and one from the past
    for turn in (1, 2, 3):
        assert say(user, chat, turn, "hello").code == "turn_conflict"
    assert run(read, user, chat).busy

    assert answer(first, "Hi there.")
    info = run(read, user, chat)
    assert (info.turn, info.busy, info.approval_id) == (1, False, None)
    assert [(turn.turn, turn.text) for turn in info.messages] == [(1, "hello")]
    assert info.messages[0].events == [TextEvent(delta="Hi there.")]  # the pieces are joined
    assert say(user, chat, 1, "hello").code == "turn_conflict"
    assert say(user, chat, 3, "hello").code == "turn_conflict"
    assert say(user, chat, 2, "and now?").messages == info.messages


def test_accepting_a_message_takes_few_round_trips(kitchens, user):
    """Each one costs time before the user sees anything, in particular if the database is far."""
    chat = run(create, user).id
    statements = []

    def count(connection, cursor, statement, *_):
        statements.append(statement.split()[0])

    with db.transaction() as session:
        person = session.get_one(User, user)
        event.listen(kitchens, "before_cursor_execute", count)
        try:
            start(session, person, chat, ChatMessage(turn=1, text="hello"))
            session.flush()
        finally:
            event.remove(kitchens, "before_cursor_execute", count)

    assert statements == ["SELECT", "INSERT", "UPDATE"]
    [(seconds,)] = sql(
        "SELECT extract(epoch FROM busy_until - now()) FROM conversations WHERE id = :id", id=chat
    )
    assert 60 < seconds <= conversations.BUSY_FOR.total_seconds()


def test_only_one_of_several_simultaneous_messages_is_accepted(kitchens, user):
    chat, question = waiting_chat(user)

    results = at_the_same_time(
        kitchens, *[lambda: say(user, chat, 2, approve=question.id) for _ in range(4)]
    )

    accepted = [result for result in results if not isinstance(result, ChatError)]
    assert len(accepted) == 1
    assert accepted[0].approved == question
    assert {r.code for r in results if isinstance(r, ChatError)} == {"turn_conflict"}


def test_a_button_approves_only_the_question_it_belongs_to(user):
    chat, old = waiting_chat(user)
    assert run(read, user, chat).approval_id == old.id
    # The next answer shows a new preview.
    new = Pending(**ORDER)
    assert answer(say(user, chat, 2, "make it two"), pending=new)

    # The old button is refused, whatever turn number the tab sends, and uses nothing up.
    for turn in (2, 3):
        assert say(user, chat, turn, approve=old.id).code in ("turn_conflict", "approval_outdated")
    assert say(user, chat, 3, approve=old.id).code == "approval_outdated"
    assert say(user, chat, 3, approve="é").code == "approval_outdated"
    assert run(read, user, chat).approval_id == new.id
    assert say(user, chat, 3, approve=new.id).approved == new

    # It is used up as soon as the message is accepted, even if the server then crashes.
    assert run(read, user, chat).approval_id is None
    sql("UPDATE conversations SET busy_until = now() WHERE id = :id", id=chat)
    assert say(user, chat, 4, approve=new.id).code == "approval_outdated"


def test_buttons_do_not_work_in_other_conversations_or_for_other_users(user):
    chat, question = waiting_chat(user)
    other_chat, _ = waiting_chat(user)
    stranger = new_user()

    assert say(user, other_chat, 2, approve=question.id).code == "approval_outdated"
    for unknown in (chat, uuid.uuid4()):
        assert say(stranger, unknown, 2, approve=question.id).code == "conversation_not_found"
        with pytest.raises(ChatError) as refused:
            run(read, stranger, unknown)
        assert refused.value.status == 404
    assert run(read, user, chat).approval_id == question.id


def test_a_typed_yes_approves_and_any_other_message_drops_the_question(user):
    chat, question = waiting_chat(user)
    accepted = say(user, chat, 2, "yes please")
    assert (accepted.approved, accepted.declined) == (question, None)
    assert accepted.state.pending is None

    for text in ("how long will it take?", "yes, but make it two", "ok"):
        chat, question = waiting_chat(user)
        accepted = say(user, chat, 2, text)
        assert (accepted.approved, accepted.declined) == (None, question)
        assert answer(accepted)
        # A later yes has nothing to approve. It is an ordinary message.
        assert say(user, chat, 3, "yes").approved is None


def test_a_crash_blocks_a_conversation_only_for_a_while(user):
    chat = run(create, user).id
    crashed = say(user, chat, 1, "hello")
    assert say(user, chat, 2, "hello?").code == "turn_conflict"

    [(seconds,)] = sql(
        "SELECT extract(epoch FROM busy_until - now()) FROM conversations WHERE id = :id", id=chat
    )
    assert 60 < seconds <= conversations.BUSY_FOR.total_seconds()
    sql("UPDATE conversations SET busy_until = now() WHERE id = :id", id=chat)

    assert say(user, chat, 2, "hello?").turn == 2
    # The first answer comes too late and must not overwrite anything.
    assert not answer(crashed)
    assert run(read, user, chat).busy


def test_history_is_limited_and_free_of_private_details(user, monkeypatch):
    monkeypatch.setattr(conversations, "STORED_TURNS", 2)
    with db.transaction() as session:
        account = session.get_one(User, user)
        account.email, account.address = f"{uuid.uuid4().hex}@example.com", "Rose Villa, Hill View"
        account.password_hash = "not used here"
        email = account.email
    chat = run(create, user).id
    for turn in (1, 2, 3):
        text = f"{turn}: I am {email}, at rose villa hill view, call +91 98765 43210"
        assert answer(say(user, chat, turn, text))

    info = run(read, user, chat)

    assert [stored.turn for stored in info.messages] == [2, 3]
    assert info.messages[-1].text.endswith(
        "I am [removed], at [removed], call [number removed]"
    )
    [(stored,)] = sql("SELECT messages::text FROM conversations WHERE id = :id", id=chat)
    for private in (email, "villa", "98765"):
        assert private not in stored.casefold()


def test_the_rate_limit_covers_all_conversations_of_one_user(user, monkeypatch):
    monkeypatch.setattr(settings, "chat_messages_per_minute", 2)
    # Not in the last second of a minute, where the count could start again meanwhile.
    sql("SELECT pg_sleep(CASE WHEN extract(second FROM clock_timestamp()) > 45 THEN "
        "61 - extract(second FROM clock_timestamp()) ELSE 0 END)")
    chats = [run(create, user).id for _ in range(3)]
    assert say(user, chats[0], 1, "one").turn == 1
    assert say(user, chats[1], 1, "two").turn == 1

    refused = say(user, chats[2], 1, "three")
    assert (refused.status, refused.code) == (429, "rate_limited")
    assert 1 <= refused.retry_after <= 60
    # Nothing was accepted or counted, and another user is not affected.
    assert run(read, user, chats[2]).turn == 0
    assert sql("SELECT minute_count, day_count FROM chat_usage WHERE user_id = :id", id=user) == [
        (2, 2)
    ]
    stranger = new_user()
    assert say(stranger, run(create, stranger).id, 1, "hello").turn == 1

    # The next minute starts at zero, but the day goes on.
    sql("UPDATE chat_usage SET minute = minute - interval '1 minute' WHERE user_id = :id", id=user)
    assert say(user, chats[2], 1, "three").turn == 1
    assert sql("SELECT minute_count, day_count FROM chat_usage WHERE user_id = :id", id=user) == [
        (1, 3)
    ]


def test_the_daily_limit_does_not_stop_an_approval(user, monkeypatch):
    chat, question = waiting_chat(user)
    second_chat, _ = waiting_chat(user)
    monkeypatch.setattr(settings, "chat_messages_per_day", 2)

    refused = say(user, chat, 2, "make it two")
    assert refused.code == "rate_limited"
    assert 1 <= refused.retry_after <= 24 * 60 * 60
    # The refused message did not drop the question, so the user can still approve it.
    assert say(user, chat, 2, approve=question.id).approved == question
    assert say(user, second_chat, 2, "yes").approved is not None

    sql("UPDATE chat_usage SET day = day - interval '1 day' WHERE user_id = :id", id=user)
    assert say(user, run(create, user).id, 1, "good morning").turn == 1


def test_simultaneous_messages_cannot_exceed_the_limit(kitchens, user, monkeypatch):
    monkeypatch.setattr(settings, "chat_messages_per_day", 2)
    chats = [run(create, user).id for _ in range(5)]

    results = at_the_same_time(
        kitchens, *[lambda chat=chat: say(user, chat, 1, "hello") for chat in chats]
    )

    refused = [result for result in results if isinstance(result, ChatError)]
    assert [error.code for error in refused] == ["rate_limited"] * 3
