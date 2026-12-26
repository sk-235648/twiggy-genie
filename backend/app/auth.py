"""Passwords and access tokens.

The MCP server will identify its users with find_user() too, using the purpose "mcp".
"""

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from pydantic import SecretStr
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import AccessToken, TokenPurpose, User

LIFETIMES: dict[TokenPurpose, timedelta] = {
    "web_session": timedelta(days=7),
    "mcp": timedelta(days=90),
}

# Passwords. These functions are slow on purpose: call them outside a transaction.

# OWASP's minimum for Argon2id. The library's default of 64 MiB per hash could use up a
# server's memory when many people log in at the same time.
_hasher = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1)
_UNUSED_HASH = _hasher.hash(secrets.token_urlsafe())


def hash_password(password: SecretStr) -> str:
    return _hasher.hash(password.get_secret_value())


def password_matches(password: SecretStr, password_hash: str | None) -> bool:
    """Check a password. Without a hash the answer is always no, after the same amount of work."""
    try:
        _hasher.verify(password_hash or _UNUSED_HASH, password.get_secret_value())
    except VerifyMismatchError:
        return False
    return password_hash is not None


# Tokens. Only hashes are stored. Unlike passwords, tokens are 256 random bits that nobody
# can guess, so a fast hash is enough.


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def issue_token(
    session: Session, user_id: uuid.UUID, purpose: TokenPurpose
) -> tuple[str, datetime]:
    """Create a token and return it with its expiry. This never affects other tokens."""
    token = secrets.token_urlsafe(32)
    row = AccessToken(
        token_hash=_digest(token),
        user_id=user_id,
        purpose=purpose,
        expires_at=func.now() + LIFETIMES[purpose],
    )
    session.add(row)
    session.flush()
    return token, row.expires_at


def replace_mcp_token(session: Session, user_id: uuid.UUID) -> tuple[str, datetime]:
    """Issue a personal MCP token and delete the user's previous one."""
    # Without this lock, two requests at the same time could both leave a token behind.
    session.execute(select(User.id).where(User.id == user_id).with_for_update())
    session.execute(
        delete(AccessToken).where(AccessToken.user_id == user_id, AccessToken.purpose == "mcp")
    )
    return issue_token(session, user_id, "mcp")


def revoke_token(session: Session, token: str, purpose: TokenPurpose) -> None:
    """Delete a token. A deleted token is simply unknown, so no check can forget about it."""
    session.execute(
        delete(AccessToken).where(
            AccessToken.token_hash == _digest(token), AccessToken.purpose == purpose
        )
    )


def find_user(session: Session, token: str, purpose: TokenPurpose) -> User | None:
    """Return the token's user with the current profile.

    Returns None if the token is unknown, revoked, expired or meant for another purpose.
    """
    return session.scalar(
        select(User)
        .join(AccessToken, AccessToken.user_id == User.id)
        .where(
            AccessToken.token_hash == _digest(token),
            AccessToken.purpose == purpose,
            AccessToken.expires_at > func.now(),
        )
    )
