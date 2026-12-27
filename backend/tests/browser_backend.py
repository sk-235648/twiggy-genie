"""The real backend for the browser tests in frontend/tests/real. Not a test itself.

It uses the isolated test database and a model made of rules, never Gemini.

    python tests/browser_backend.py 8101      (press Enter to stop it and remove its data)
"""

import contextlib
import io
import sys
import threading
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(BACKEND), str(BACKEND / "tests"), str(BACKEND / "evals")]

import conftest  # noqa: E402  (first of all, because it hides the real settings from the application)
import anyio  # noqa: E402
import rehearsal  # noqa: E402
import uvicorn  # noqa: E402
from alembic import command  # noqa: E402
from database import migrate, temporary_schema  # noqa: E402
from isolation import isolated_url  # noqa: E402
from pydantic import SecretStr  # noqa: E402

from app import db, gemini, seed  # noqa: E402
from app.main import create_app  # noqa: E402


async def slow_rules(*arguments):
    await anyio.sleep(0.8)  # Gemini takes this long as well, and a test can interrupt it
    return await rehearsal.ask(*arguments)


def main(port: int) -> None:
    gemini.settings.gemini_api_key = SecretStr("not-a-key")
    gemini.settings.gemini_model = "rehearsal"
    gemini.settings.gemini_backup_model = ""
    gemini.ask = slow_rules
    with temporary_schema(isolated_url(conftest.real_settings), connections=8) as engine:
        migrate(engine, command.upgrade, "head")
        db.get_engine = lambda: engine
        with contextlib.redirect_stdout(io.StringIO()):
            assert seed.main([]) == 0
        # The frontend's server connects to "localhost", which can be either protocol version.
        server = uvicorn.Server(
            uvicorn.Config(create_app(), host="localhost", port=port, log_level="warning")
        )
        thread = threading.Thread(target=server.run)
        thread.start()
        print("ready", flush=True)
        sys.stdin.readline()
        server.should_exit = True
        thread.join(timeout=20)


if __name__ == "__main__":
    main(int(sys.argv[1]))
