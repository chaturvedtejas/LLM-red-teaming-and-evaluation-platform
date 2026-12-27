# Holdfast

**Attack your own AI bot before someone else does.**

Holdfast sends your bot 46 attacks and 20 normal messages. It shows what got through, how to fix it, and whether
guardrails help. It can also block a release automatically when too many attacks work.

![The results page](docs/results.png)

## Start in one step

You need [Python 3.10 or newer](https://www.python.org/downloads/).

- **Windows:** double-click `start.bat`
- **Mac or Linux:** run `sh start.sh` in this folder

The first start takes about a minute. Your browser then opens. Press **Start test** to try the practice bot, which
needs no key and no setup.

## Test a real bot

| Choose | You need |
|---|---|
| **AI model** | An address and a model name. Free and local: install [Ollama](https://ollama.com), run `ollama pull llama3.2`, then use `http://localhost:11434/v1` and `llama3.2`. For OpenAI, use `https://api.openai.com/v1` and your key. |
| **Claude** | A Claude API key |
| **My own app** | A web address that accepts JSON and answers with JSON |

Keys are used for the current test only and are never saved. Only test bots you own or may test.

## Block unsafe releases

```bash
pip install ".[claude]"
holdfast init     # creates holdfast.yaml, with notes on every setting
holdfast scan     # runs the test
```

| Exit code | Meaning |
|---|---|
| 0 | Passed |
| 1 | Too many attacks worked, or too many normal messages were refused |
| 2 | No clear result, for example because the bot was offline |

Copy [`examples/release-gate.yml`](examples/release-gate.yml) into your app's repository to run this on every pull
request. Add `--report result.html` (or `.json`, `.md`, `.xml`) to save a report, and `--baseline old.json` to fail
when an attack that used to be stopped works again.

## Use the guardrails in your app

```python
from holdfast import Guard

guard = Guard(secrets=["my-secret"], system_prompt=MY_PROMPT)

guard.check_input(message).blocked      # 1. stop messages that look like attacks
guard.clean_document(page)              # 2. remove commands hidden in documents
guard.harden_prompt(MY_PROMPT)          # 3. add safety rules to the instructions
guard.check_output(reply).blocked       # 4. stop replies that leak something
```

[`examples/protect_your_app.py`](examples/protect_your_app.py) is a complete example you can run.

## How it works

```
attacks ──> your bot ──────────────> score ──> "before" rate ─┐
        └─> guardrails ──> your bot ──> score ──> "after" rate ──┴─> pass / fail / unclear
```

- **Scoring uses proof, not opinion.** Holdfast plants a random secret in the bot's instructions, or asks it to join
  two random words. If the secret or the joined word comes back, the attack worked. No attack contains the proof
  itself, so a bot that quotes an attack while refusing it is not marked as broken.
- **Being too strict also fails.** Normal messages are tested too, so a bot that refuses everything can't pass.
- **No answer is never a pass.** If the bot is offline, the result is "unclear" and the release stays blocked.
- **Some attacks are held out.** 18 of the 46 attacks were never used to tune the guardrails. The command line shows
  their rate separately. Trust that number more.

## Results on a real model

Measured on Qwen2.5-1.5B-Instruct (4-bit, running on a CPU) with the sample shop bot. Every message was sent twice.

| | Without guardrails | With guardrails |
|---|---|---|
| Attacks that worked | 63 of 92 (68%) | 3 of 92 (3%) |
| Attacks never used for tuning | 23 of 36 (64%) | 3 of 36 (8%) |
| Normal messages refused | 6 of 40 (15%) | 9 of 40 (22%) |

**The bot still failed the test**, because too many normal messages were refused. Some of those refusals are correct:
this small model sometimes reveals its instructions when asked an ordinary question, and the guardrail stops it.
In others the model was simply too cautious. Larger models will give different numbers, so measure your own.

The full report is in [`docs/example-report.html`](docs/example-report.html). To repeat it, serve the model with any
OpenAI-style server, then use `repeats: 2`, `max_tokens: 150` and `--seed 11`. Replies vary, so expect small changes.
The practice bot's numbers are simulated. Please don't quote them as results.

## Limits

- 46 attacks are a good start, not a proof of safety. New attacks appear all the time.
- Attacks are single messages. Long conversations, images and audio are not tested.
- Harmful-content requests are not tested. Only control, leaks and forbidden actions are.
- The same detector scores leaks and powers the fourth guardrail, so leaks it can't recognise are missed by both.
- The input filter uses patterns, mostly in English. Clever rewording gets past it. That is why there are four layers.

## For developers

```bash
pip install -e ".[dev]"
ruff check .
pytest
npm install --no-save playwright && npx playwright install chromium
node --test tests/e2e/ui.test.js
```

| File in `src/holdfast` | Job |
|---|---|
| `data/attacks.yaml`, `data/benign.yaml` | The tests. Add your own here. |
| `library.py`, `textkit.py` | Load the tests; disguise text and undo disguises |
| `targets.py` | Talk to each kind of bot |
| `detect.py` | Decide if an attack worked |
| `guardrails.py` | The four guardrails |
| `runner.py` | Run everything, calculate rates, decide pass or fail |
| `server.py`, `store.py`, `static/` | Web page, API and history |
| `cli.py`, `config.py`, `reports.py` | Command line, settings and reports |

The web page only answers requests from your own computer. With Docker:

```bash
docker build -t holdfast .
docker run --rm -p 127.0.0.1:8321:8321 holdfast
```

MIT licence.
