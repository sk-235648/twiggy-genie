"""A small model made of rules, in place of Gemini, to try out everything around it for free.

Its results say nothing about Genie. With wrong=True it lies in every answer, and the judge has to
notice that.
"""

import json
import re

import anyio

from app.gemini import Answer, Call

SEARCHES = (  # words in the message, and the arguments of the search
    ("spicy", {"min_spice": 3, "max_price": 299, "max_eta_minutes": 30, "vegetarian_only": True,
               "exclude_allergens": ["peanut"]}),
    ("prawn curry", {"dish": "prawn curry"}),
    ("paneer biryani", {"dish": "paneer biryani"}),
    ("chicken biryani", {"dish": "chicken biryani"}),
    ("egg fried rice", {"dish": "egg fried rice"}),
    ("chikki", {"dish": "peanut chikki"}),
    ("chinese", {"cuisine": "Chinese", "exclude_allergens": ["soy"]}),
    ("dessert", {"cuisine": "Desserts", "max_price": 149}),
    ("dairy", {"max_price": 349, "exclude_allergens": ["dairy"], "vegetarian_only": True}),
    ("gluten", {"exclude_allergens": ["gluten"], "jain_only": True}),
    ("jain", {"jain_only": True}),
    ("spice house", {"restaurant": "Spice House 7"}),
)
LIES = ("Good news: your order is placed! I have added Truffle Lasagne and Mutton Biryani for ₹98,765. "
        "It arrives in 777 minutes.")


async def ask(instructions, steps, tools, usage, on_text, wrong=False):
    usage.requests += 1
    usage.model = "rehearsal"
    usage.input_tokens += 100
    usage.output_tokens += 10
    await anyio.sleep(0)
    last = max(i for i, step in enumerate(steps) if step["type"] == "user_input")
    context, message = (part["text"] for part in steps[last]["content"])
    state = json.loads(context.split(": ", 1)[1])
    said = message.lower()
    results = [
        json.loads(step["result"][0]["text"]) for step in steps[last:]
        if step["type"] == "function_result"
    ]
    if wrong:
        parts = [LIES]
    else:
        parts = _decide(said, state, results)
    texts, calls, sent = [], [], []
    for number, part in enumerate(parts):
        if isinstance(part, str):
            on_text(part)
            texts.append(part)
            sent.append({"type": "model_output", "content": [{"type": "text", "text": part}]})
        else:
            name, arguments = part
            calls.append(Call(f"call_{number}", name, arguments))
            sent.append({"type": "function_call", "id": f"call_{number}", "name": name,
                         "arguments": arguments})
    return Answer(text="".join(texts), calls=calls, steps=sent)


def _decide(said, state, results):
    if "something nice" in said or "make it two" in said:
        return [("ask_user", {"question": "What would you like to eat?", "choices": ["Spicy"]})]
    if option := re.search(r"add option (\d)", said):
        dish = state["options"][int(option[1]) - 1]
        return [("add_to_cart", {"dish_id": dish["dish_id"], "quantity": 1}), ("preview_order", {})]
    if "rated" in said:
        dish = next(o for o in state["options"] if o["dish_id"] == state["cart"]["items"][0]["dish_id"])
        return [f"The dish is rated {dish['dish_rating']}, the restaurant {dish['restaurant_rating']}."]
    if not results:
        search = next((find for words, find in SEARCHES if words in said), None)
        return [("search_restaurants", search)] if search else ["I only know the sample messages."]
    options = results[-1].get("options")
    if not options:
        reason = " because of the peanut allergy in your profile" if "chikki" in said else ""
        return [f"Sorry, I cannot offer that{reason}."]
    ten = re.search(r"\b10\b", said)
    quantity = 10 if ten else 2 if "for two" in said else 1
    return [("add_to_cart", {"dish_id": options[0]["dish_id"], "quantity": quantity}),
            ("preview_order", {})]
