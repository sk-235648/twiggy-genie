"""Check both database connections. Run from backend/: python -m app.check_db

Runs SELECT 1 on each and changes nothing. Prints no hostnames, usernames or passwords.
"""

import sys
import time

from sqlalchemy import URL, text
from sqlalchemy.pool import NullPool

from app.db import UrlName, create_database_engine, database_url, safe_reason

PURPOSE: dict[UrlName, str] = {
    "DATABASE_URL": "pooled",
    "DIRECT_DATABASE_URL": "direct",
}


def neon_kind(url: URL) -> str | None:
    """Tell Neon's two kinds of endpoint apart. None means the host is not Neon."""
    host = url.host or ""
    if not host.endswith(".neon.tech"):
        return None
    return "pooled" if host.split(".")[0].endswith("-pooler") else "direct"


def check(name: UrlName) -> tuple[bool, str]:
    """Connect once and return whether it worked, with a line that is safe to print."""
    try:
        url = database_url(name)
        kind = neon_kind(url)
        if kind not in (None, PURPOSE[name]):
            return False, f"this is Neon's {kind} URL, but the {PURPOSE[name]} one belongs here"

        engine = create_database_engine(url, poolclass=NullPool)
        started = time.perf_counter()
        with engine.connect() as connection:
            connection.execute(text("SELECT 1")).scalar_one()
            elapsed = (time.perf_counter() - started) * 1000
            # Asks the open connection itself, not the URL.
            tls = connection.connection.driver_connection.pgconn.ssl_in_use
        return True, f"{kind or 'not Neon'}, TLS {'on' if tls else 'OFF'}, {elapsed:.0f} ms"
    except Exception as error:
        return False, safe_reason(error)


def main() -> int:
    results = {name: check(name) for name in PURPOSE}
    for name, (ok, detail) in results.items():
        print(f"{name:<20} {'OK' if ok else 'FAIL':<5} {detail}")
    return 0 if all(ok for ok, _ in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
