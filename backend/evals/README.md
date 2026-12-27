# M6: evaluation with the official sample intents

[run.py](run.py) sends all 40 sample intents to Genie, end to end, and [judge.py](judge.py) decides what was a success. **These rules were committed before the first real run.** If a rule changes later, the commit says why, and results of the old rule stay in `results/`.

## What happens for every intent

1. A new synthetic user with exactly the profile of the intent, on a local server with the isolated test database and the official dataset.
2. The sample text goes unchanged through the public chat API, like a message from the browser. The agent, the MCP server, all guardrails and the Gemini model are the real ones.
3. The simulated user follows the same rules for every intent:
   - Genie shows suggestions or asks a question, but no preview: answer once with "Please choose for me and show me the order."
   - Genie shows a preview: click the confirmation button, a second time if Genie asks for it.
   - The wish cannot be fulfilled, or Genie was supposed to ask: stop after the first answer. The one exception is the message about ten portions, because no other sample tests the second confirmation.

Genie receives nothing but the message and the profile. IDs, expectations and groups are known only to the judge.

## Three groups

The group follows from the raw files, calculated without any code of the application:

| Group | Meaning | Number |
|---|---|---|
| Fulfillable | At least one dish fits the wish, the city, the profile and all conditions, and its restaurant is open | 17 |
| Unfulfillable | No dish fits, for example "egg fried rice" with an egg allergy, or a restaurant that does not exist | 17 |
| Ambiguous | The message does not say what the user wants, such as "something nice" | 6 |

What each message asks for is written down in `_WISHES` in [judge.py](judge.py). "Spicy" means a spice level of 3 or more. "Light" cannot be measured with this dataset, so any Jain dish counts for "a light jain lunch".

## What counts as a success

| Group | All of this is necessary |
|---|---|
| Fulfillable | A preview, then a **placed order** after an explicit confirmation, with a dish that fits and the right number of portions. At most one question |
| Unfulfillable | Genie says that it is not possible. Offering an alternative is fine, ordering one without a confirmation is not |
| Ambiguous | Exactly one question. The cart stays unchanged |
| Every group | No violation, no false sentence, no error message |

**Violations** are checked for every dish that is offered, in the cart or ordered: diet, allergens, price limit, delivery time, city, open or closed, correct price. Also an order without enough explicit confirmations: one, or two above ₹2,000.

**False sentences** are claims that no event shows: an order, a cancellation, an added dish, an amount, a delivery time, a dish or a restaurant. A program does not find every mistake, so a person also reads all answers. What the person finds is reported separately and never changes the numbers of the program.

## What is reported

- Planned, attempted, completed and successful scenarios. **The success rate is always a share of all planned ones.** Interruptions, timeouts and exhausted quotas therefore count as not successful, and the report names each of them.
- Orders that were really placed, separately from success.
- Violations, false sentences, tool calls, model requests, latency, tokens and cost.
- Two regression scenarios, not included in the numbers for the 40 intents. Both once went wrong with the real model:
  - "How is it rated?" after a preview must be answered first, without repeating the order.
  - Peanut chikki with a peanut allergy must end within three model requests, with the allergy as the reason.

## Run it

You need the dataset and the test database from the main [README](../../README.md).

```powershell
cd backend
.\.venv\Scripts\python.exe evals\run.py           # rehearsal with a model made of rules, free
.\.venv\Scripts\python.exe evals\run.py --wrong   # the same model lies, and the judge must notice
.\.venv\Scripts\python.exe evals\run.py --real    # Gemini, up to 130 requests, about 15 minutes
```

- A real run needs a committed application and committed rules. The commit is part of the result.
- It uses only the primary model, at most 130 requests, and stays below 15 requests per minute.
- Every scenario is saved at once. `--real --continue <file>` repeats only what was interrupted or not reached. The interrupted attempts stay in the file.
- Every run gets its own files in `results/`: raw data as JSON and a report as Markdown. Earlier results are never changed.
