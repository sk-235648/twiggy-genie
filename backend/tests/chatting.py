"""Helpers to chat with Genie over HTTP, with a scripted model in place of Gemini."""

import copy
import json
import uuid
from collections import deque

import anyio
import httpx2

from app import auth, db
from app.gemini import Answer, Call
from app.models import User
from commerce import new_user


class ScriptedModel:
    """Answers as each test says, and keeps everything that Google would have received.

    One answer is a list of texts and of calls, which are (name, arguments). It can also be an
    error to raise, or a function that receives the results so far and returns the list.
    """

    def __init__(self):
        self.answers = deque()
        self.requests = []

    def will(self, *answers):
        self.answers.extend(answers)

    async def ask(self, instructions, steps, tools, usage, on_text):
        self.requests.append(copy.deepcopy({"steps": steps, "tools": tools}))
        usage.requests += 1
        usage.model = "scripted"
        answer = self.answers.popleft()
        if callable(answer):
            answer = answer(results(steps))
        if isinstance(answer, Exception):
            usage.failed_requests += 1
            raise answer
        texts, calls, sent = [], [], []
        for number, part in enumerate(answer):
            if isinstance(part, str):
                half = len(part) // 2
                for piece in (part[:half], part[half:]):
                    on_text(piece)
                    await anyio.sleep(0)
                texts.append(part)
                sent.append({"type": "model_output", "content": [{"type": "text", "text": part}]})
            else:
                name, arguments = part
                calls.append(Call(f"call_{number}", name, copy.deepcopy(arguments)))
                sent.append({"type": "function_call", "id": f"call_{number}", "name": name,
                             "arguments": arguments})
        return Answer(text="".join(texts), calls=calls, steps=sent)

    def state(self, request=-1):
        """The state that the model received with a request."""
        for step in self.requests[request]["steps"][::-1]:
            if step["type"] == "user_input" and len(step["content"]) == 2:
                return json.loads(step["content"][0]["text"].split(": ", 1)[1])

    def everything(self):
        return json.dumps(self.requests, ensure_ascii=False)


def results(steps):
    """The results of the functions that were called in this turn."""
    return [
        json.loads(step["result"][0]["text"]) for step in steps if step["type"] == "function_result"
    ]


class Chat:
    """One conversation of one signed-in user, seen from the browser."""

    def __init__(self, url, user_id=None, **profile):
        if user_id is None:
            user_id = new_user(
                **{
                    "email": f"{uuid.uuid4().hex}@example.com", "password_hash": "not used here",
                    "address": "12 Secret Garden Road",
                }
                | profile
            )
        self.user_id = user_id
        with db.transaction() as session:
            token = auth.issue_token(session, user_id, "web_session")[0]
            self.email = session.get_one(User, user_id).email
        self.http = httpx2.Client(
            base_url=url, timeout=60,
            headers={"Cookie": f"twiggy_session={token}", "Sec-Fetch-Site": "same-origin"},
        )
        response = self.http.post("/api/conversations")
        assert response.status_code == 201, response.text
        self.path = f"/api/conversations/{response.json()['id']}"
        self.turn = 0

    def post(self, turn=None, **body):
        return self.http.post(f"{self.path}/messages", json={"turn": turn or self.turn + 1} | body)

    def send(self, text=None, **body):
        """Send a message that must be accepted, and return its events."""
        response = self.post(**({"text": text} if text is not None else {}) | body)
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("text/event-stream")
        self.turn += 1
        events = Events(parse(response.text))
        assert events[-1]["type"] == "done" and events[-1]["turn"] == self.turn
        return events

    def approve(self, events):
        return self.send(approve=events.one("approval")["approval_id"])

    def history(self):
        response = self.http.get(self.path)
        assert response.status_code == 200
        return response.json()


class Events(list):
    def all(self, kind):
        return [event for event in self if event["type"] == kind]

    def one(self, kind):
        [event] = self.all(kind)
        return event

    @property
    def text(self):
        return "".join(event["delta"] for event in self.all("text"))

    @property
    def tools(self):
        return [event["tool"] for event in self.all("tool_started")]

    @property
    def cart(self):
        return self.all("cart")[-1]["cart"]


def parse(stream):
    """Read the events like a browser does: each is one "data:" line, and comments are ignored."""
    return [
        json.loads(line.removeprefix("data: "))
        for line in stream.splitlines()
        if line.startswith("data: ")
    ]
