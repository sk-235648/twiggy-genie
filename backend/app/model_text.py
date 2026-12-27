"""The model's own words on their way to the page."""

import re
from collections.abc import Callable

from app.conversations import Option

# "1. ", "2) " or "**3.** " at the beginning of a line, and everything that can still become that.
_NUMBERED = re.compile(r"\s*\**\d{1,2}[.)]\**\s+")
_UNDECIDED = re.compile(r"\s*\**\d{0,2}([.)]\**)?")


class ModelText:
    """Passes the answer on piece by piece, but lets only the application number the dishes.

    The model likes to number its own selection, although "the second one" means the second card.
    So the number of such a line becomes the number of the card it talks about. If that is not
    clear, it becomes a bullet. Only these lines have to wait until they are complete.
    """

    def __init__(self, say: Callable[[str], None], options: Callable[[], list[Option]]) -> None:
        self._say = say
        self._options = options
        self._held: str | None = ""  # the beginning of a line, or None in the middle of one

    def add(self, text: str) -> None:
        ready = ""
        for part in re.findall(r"[^\n]*\n|[^\n]+", text):
            if self._held is not None:
                part, self._held = self._held + part, None
                if not part.endswith("\n") and (
                    _UNDECIDED.fullmatch(part) or _NUMBERED.match(part)
                ):
                    self._held = part
                    break  # nothing can follow, because only the last part has no line break
                part = self._renumber(part)
            ready += part
            if part.endswith("\n"):
                self._held = ""
        if ready:
            self._say(ready)

    def flush(self) -> None:
        """The answer has ended, so nothing can be waiting any more."""
        held, self._held = self._held, ""
        if held:
            self._say(self._renumber(held))

    def _renumber(self, line: str) -> str:
        options = self._options()
        if not options or not _NUMBERED.match(line):
            return line
        words = _NUMBERED.sub("", line, count=1).replace("**", "")
        number = _card(words, options)
        return f"{number}. {words}" if number else f"• {words}"


def _card(words: str, options: list[Option]) -> int | None:
    """The number of the only card that these words can mean."""
    words = words.casefold()
    named = [option for option in options if option.name.casefold() in words]
    if not named:
        return None
    # "Idli (Large)" also contains "Idli".
    longest = max((option.name.casefold() for option in named), key=len)
    if any(option.name.casefold() not in longest for option in named):
        return None
    same = [option for option in named if option.name.casefold() == longest]
    if len(same) > 1:
        same = [option for option in same if option.restaurant.casefold() in words]
    return same[0].number if len(same) == 1 else None
