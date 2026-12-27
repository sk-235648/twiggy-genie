"""What the application itself reads from a chat message, without the AI model.

Approvals and limits must not depend on a model, and private details should not reach one.
"""

import re

# Approvals. A message counts only if every word is on these lists and at least one is clear.
# Listing what is allowed is safer than listing what is not: any other word, such as "but",
# "wait" or a dish, means that the message is about something else.
_CLEAR = {"yes", "yep", "yeah", "yup", "haan", "ha", "confirm", "confirmed", "approve", "approved",
          "proceed"}
_CLEAR_PHRASES = ("go ahead", "do it")
_CLEAR_FOR = {"place_order": {"place"}, "cancel_order": {"cancel"}, "add_to_cart": set()}
_FILLER = {"ok", "okay", "sure", "please", "pls", "thanks", "thank", "you", "genie", "ji", "i", "it",
           "this", "that", "the", "my", "order", "now", "and", "go", "ahead", "do", "to"}
_WEAK = {"ok", "okay", "sure"}


def is_approval(text: str, tool: str) -> bool:
    """Whether the user clearly agrees to the pending call of this tool, and says nothing else."""
    if "?" in text:
        return False
    words = _words(text)
    clear = _CLEAR | _CLEAR_FOR[tool]
    return bool(words) and set(words) <= clear | _FILLER and (
        not clear.isdisjoint(words)
        or any(f" {phrase} " in f" {' '.join(words)} " for phrase in _CLEAR_PHRASES)
    )


def is_weak_yes(text: str) -> bool:
    """Whether the user probably agrees, but not clearly enough. Then the question comes again."""
    words = _words(text)
    if not words:
        return text.strip().startswith("👍")
    return "?" not in text and set(words) <= _FILLER and not _WEAK.isdisjoint(words)


_ASKING = {"what", "which", "who", "where", "when", "why", "how", "is", "are", "was", "does", "do",
           "did", "has", "have", "can", "could", "will", "would", "should", "kya", "kitna", "kitne",
           "kitni", "kab", "kaise"}


def is_question(text: str) -> bool:
    """Whether the user asks something, so that an answer has to come before anything else."""
    return "?" in text or not _ASKING.isdisjoint(_words(text)[:1])


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:['’][^\W_]+)*", text.casefold())


# Limits, such as "under 300". The model passes them on, too. This only makes sure that one is
# not forgotten, so it leaves out everything that might mean something else.
_LIMIT = re.compile(
    r"""\b(?:(?P<below>under|below|less\s+than|cheaper\s+than)
       |within|up\s?to|at\s+most|max(?:imum)?(?:\s+of)?|not?\s+more\s+than
       |(?:budget|limit)(?:\s+(?:is|of))?)
    \s+(?P<currency>₹|rs\.?|inr)?\s*
    (?P<amount>\d[\d,]*+)(?P<thousand>k\b)?+(?!\.?\d)
    (?P<unit>\s*(?:₹|/-|rs\b\.?|inr\b|rupees?\b|bucks\b))?+
    (?!\s*(?:-\s*)?(?:m\b|min|hour|hr|km|kilo|star|%|cal|gram|g\b|people|person|portion|each\b
              |apiece|per\b|a\s+(?:dish|plate|piece|portion|person)|/\s*[a-z]))""",
    re.IGNORECASE | re.VERBOSE,
)
_NEGATED = re.compile(
    r"(?:\bnot|n['’]t|\bnever|\bno longer|\bforget|\bignore)\b[\w\s]{0,20}$", re.IGNORECASE
)
_SEVERAL = re.compile(r"\b(?:each|dishes|options|items|things|places|restaurants)\b", re.IGNORECASE)
_IN_TOTAL = re.compile(r"\b(?:total|altogether|overall|budget|everything|whole)\b", re.IGNORECASE)


def stated_limit(text: str, cart_is_empty: bool) -> int | None:
    """The most that the whole order may cost in rupees, if the user clearly states it."""
    # With a filled cart, "add a lassi under 100" is about one dish only.
    if _SEVERAL.search(text) or not (cart_is_empty or _IN_TOTAL.search(text)):
        return None
    limits = []
    for match in _LIMIT.finditer(text):
        if _NEGATED.search(text[: match.start()]):
            continue
        amount = int(match["amount"].replace(",", "")) * (1000 if match["thousand"] else 1)
        # Without a currency, a small number is more likely a time, as in "within 30".
        if match["currency"] or match["unit"] or amount >= 50:
            limits.append(max(0, amount - 1) if match["below"] else amount)
    return min(limits, default=None)


# A diet for the whole order. "A veg biryani and a chicken biryani" is not one.
_DIET = re.compile(
    r"""\b(?:
        (?:i['’]?m|i\s+am|we['’]?re|we\s+are|only|pure(?:ly)?|strictly|everything|all
           |make\s+(?:it|this|them|everything|the\s+order))
        \s+(?:(?:a|an|all|both|pure(?:ly)?|strict(?:ly)?|completely)\s+)*
        (?P<diet>veg|veggie|vegetarians?|jain)
        |(?<!non[-\s])(?<!not\s)(?P<before>veg|vegetarian|jain)
            \s+(?:only|food|meals?|breakfast|lunch|dinner|order)
        |no\s+(?P<none>meat|non[-\s]?veg)
    )\b""",
    re.IGNORECASE | re.VERBOSE,
)


def stated_diet(text: str) -> set[str]:
    """Which of vegetarian_only and jain_only the user clearly states for the whole order."""
    return {
        "jain_only" if (match["diet"] or match["before"] or "").casefold() == "jain"
        else "vegetarian_only"
        for match in _DIET.finditer(text)
    }


# Private details. Genie needs none of these, so they are removed before anything is stored or
# sent to Google. This recognizes common forms only. A name or an unusual address stays.
_PRIVATE = (
    ("email", re.compile(r"[^\s@,;:<>()]+@[^\s@,;:<>()]+")),  # also UPI IDs
    (
        "password",
        re.compile(
            r"\b(?:password|passcode|otp|cvv|pin)\s*(?:is\b|:|=)\s*\S+", re.IGNORECASE
        ),
    ),
    ("number", re.compile(r"(?<![\w-])\+?\d(?:[\s().-]?\d){7,}(?!\w)")),  # phones and cards
    (
        "address",
        re.compile(
            r"""\b(?:(?:flat|house|door|plot|apartment|apt)\s*(?:no\.?|number|\#)?\s*)?
            \d+[a-z]?(?:[/-]\d+)?,?\s+
            (?:(?!(?:from|and|or|for|with|of|the|no|under|please)\b)[a-z.'0-9]+,?\s+){0,4}?
            (?:road|rd|street(?!\s+food)|lane|marg|nagar|layout|colony|apartments?)\b\.?""",
            re.IGNORECASE | re.VERBOSE,
        ),
    ),
    ("postcode", re.compile(r"(?<![\w₹.,-])[1-9]\d{2}\s?\d{3}(?![\w.,-]*\d)(?!\s*(?:rs|rupees))",
                            re.IGNORECASE)),
)


def without_private_details(text: str, *known: str | None) -> str:
    """Replace private details, among them the user's own saved ones, with a short note."""
    for value in known:
        if value:
            words = r"[\s,]+".join(re.escape(word) for word in re.split(r"[\s,]+", value) if word)
            text = re.sub(rf"(?<!\w){words}(?!\w)", "[removed]", text, flags=re.IGNORECASE)
    for name, pattern in _PRIVATE:
        text = pattern.sub(f"[{name} removed]", text)
    return text
