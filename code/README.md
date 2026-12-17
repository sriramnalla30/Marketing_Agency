# Campaign agent

Reads each marketing request, gathers the evidence that existed on its date, and writes one row of
`output.csv`: what to fund, the metrics behind it, creative suggestions, comparisons, cited records and a
short rationale.

One rule shapes the design: **code computes every number; the model reads wording, chooses between options and
writes prose.** A number the model states that nobody computed is removed before it can reach the output.

## Setup

Python 3.12. From this folder:

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows;  source .venv/bin/activate on macOS and Linux
pip install -r requirements.txt
cp .env.example .env          # then fill it in
```

| Variable | Meaning |
|---|---|
| `OPENAI_API_KEY`, `OPENAI_BASE_URL` | Any OpenAI-compatible endpoint (AIRouter was used). Set both here: a key left in the shell is otherwise sent to the endpoint named in `.env` |
| `LLM_MODEL_TEXT` | Model that reads requests and reviews plans |
| `LLM_MODEL_VISION` | Model that looks at images and video frames (default: the text model) |
| `LLM_MODEL_ESCALATE` | Model tried after two rejected plans (default: the text model) |
| `LLM_MAX_CONCURRENCY`, `LLM_TIMEOUT_S`, `LLM_TEMPERATURE` | Defaults 6, 60, 0 |
| `PRICE_INPUT_PER_1M_USD`, `PRICE_OUTPUT_PER_1M_USD` | Only needed when the endpoint returns no cost and the model is not in `campaign_agent/llm/models.py` |

## Reproduce `output.csv`

```bash
python main.py --dataset-dir /path/to/dataset --output output.csv --no-cache
```

`--dataset-dir` is the supplied `dataset/` folder, media included. Exit code 0 means every case was planned;
1 means some cases were withheld after an error, or planned without a model answer (they are listed); 2 means the
run did not start, was stopped or crashed. `output.csv` is only replaced by a run with no such case, unless
`--accept-partial` is given; the run folder always holds the partial file.

A run that stops (for example when the endpoint is out of credit) is finished with the same command plus
`--resume`: cases already planned by the same code, prompts, models and data are kept.

| Flag | Effect |
|---|---|
| `--dry-run` | No model and no key: the drafted plans only. Proves the path end to end. |
| `--resume` | Keep the finished cases of an interrupted run and plan the rest |
| `--no-cache` | Ask the model again instead of reading `cache/` |
| `--accept-partial` | Write `output.csv` even if some cases were withheld or degraded |
| `--requests FILE` | Plan another request file (same columns) |
| `--cases case_101,case_102`, `--limit N` | Part of the file |
| `--concurrency N`, `--run-id NAME`, `--runs-dir DIR` | How and where the run is recorded |

Each case leaves a trace in `runs/<run-id>/cases/`, and the run leaves `summary.json`. The traces of the
bundled batch run are in [`traces/`](traces/).

## How a case is planned

1. **Evidence** (`data/`): every time-aware read takes the request's `as_of` date, so later reports cannot be seen.
2. **Request reading** (model): the question and booking notes become rules. Code keeps a rule only when its
   quote and numbers are really in the source. A restrictive rule that cannot be read withholds its booking.
3. **Metrics and limits** (`metrics/`, `planning/constrain.py`): cost per outcome or net value, the secondary
   limit, caps, capacity and prices decide what may be funded and how much.
4. **Plan review** (model): picks and orders placements from the drafted plan and writes the prose. Guards check
   the answer, send it back twice if needed, and otherwise keep the draft.
5. **Creative and comparisons** (`creative/`): see below.

## How creative conditions are checked

- Images are read as they are; videos as sampled frames of the stretches that played, plus whether the sound track
  is audible, silent or absent (measured with ffmpeg).
- When several versions of one placement must meet the same condition and all pass, or all fail, they are read
  together in one call, so that a difference between them is not missed.
- A condition that cannot be checked withholds the booking; it is never assumed met.

## How comparison results are used

- A completed A/B test that the request concerns is reported from the records, arm by arm: spend, outcomes,
  primary metric, secondary metric against the limit, what varied, what was held fixed, and whether delivery was
  randomised. The model adds only its interpretation.
- The planner is shown those results when it orders the placements. Amounts still come from code, and an ad that
  misses the secondary limit is not funded however well it did on the primary metric.
- When a follow-up test is asked for, the model designs it (arms, one change, decision rule). Code adds the
  secondary limit to the rule and computes cost, the money left after the rollout and whether results arrive by
  the deadline. When a price or a date is missing, the rationale says it was not checked.

## How the evaluator reviews decisions

```bash
python evaluation/main.py --output output.csv --requests /path/to/dataset/marketing_requests.csv --dataset-dir /path/to/dataset --report --traces runs/marketing_requests
python evaluation/main.py --self-test --dataset-dir /path/to/dataset
```

`--report` needs `--traces` (the run folder that wrote the file). `--samples FILE` scores a run of
`sample_marketing_requests.csv` against the worked answers, and `--report-dir` writes the two reports elsewhere.
A case fails on any error; warnings are listed per case. Exit code 1 means there are errors.

| Level | Question it answers |
|---|---|
| L1 contract | Is the file and every field in the required shape? |
| L2 invariants | Is the decision inside the client's limits: budget, scope caps, booking limits, eligibility, the secondary limit? Is every cited record real and visible on the date? |
| L3 grounding and evidence | Is every number and ID in the prose backed, does each funded placement and analysed comparison cite its records, and is a cause claimed only next to a randomised comparison? (Warnings.) |
| Terms audit | Do the allocations respect the rules read from the wording: prices, shared caps, booking counts, creative conditions? |
| L4 recompute | Are the metrics, the comparison arm figures and the test cost the ones the records give? (Written separately from the planner's engine.) |
| L5 sample score | How close is the sample run to `sample_output.csv`? |

It writes [`evaluation/evaluation.md`](evaluation/evaluation.md) (one verdict per case) and
[`evaluation/usage_report.md`](evaluation/usage_report.md) (calls, tokens and cost, built from the traces).
`--self-test` breaks copies of the samples on purpose and checks that each break is caught.

## Campaign Desk

### The page (read-only)

A single HTML file that shows the output, each case's evidence and agent trace, the evaluator's findings and the
cost. It opens straight from disk, needs no server or network, and writes nothing back. Run from `code/`:

```bash
python evaluation/main.py --output ../output.csv --traces runs/marketing_requests
python scripts/build_ui.py            # then open runs/ui/index.html
```

The builder takes `--output`, `--runs-dir`, `--eval-json`, `--dataset-dir`, `--requests`, `--samples` and `--out`;
the defaults are the batch run. The built page holds campaign data, so it is not committed or packaged.

### Ask (local server, the model agent)

```bash
python scripts/serve_ui.py --allow-live --open     # http://127.0.0.1:8765/#/ask, Ctrl+C stops it
```

A chat over the same data. Type any question about the campaigns, in any wording or language mix. A model
(`LLM_MODEL_TEXT`) reads it, calls typed tools that read the records and compute every figure, asks one question back
when the answer depends on a choice that is yours, and writes the reply with a mark beside each figure that opens its
value, formula and records. "How I got this" lists the tools that ran, with their arguments and the records read.
**Each typed question is a paid call** (about $0.001 to $0.003 on `openai/gpt-6-luna` in the last measured run).

Things to ask:

- Which Starbucks ads ran in Boston?
- In the completed Boston comparison, which ad generated cheaper orders?
- Can we fund the Seattle text ad today?
- Split our $180. Then: what if we only had evidence up to June 4?
- Where did viewers drop off in the videos?

How an answer is made:

1. **Tools** (`campaign_agent/agent/tools/`): fifteen of them, with typed arguments. They read only what existed on
   the decision's date, never count a delivery twice when decisions are pooled, and never fund a competitor's ad.
2. **Loop** (`campaign_agent/agent/loop.py`): the model picks tools until it can answer, or must ask. When a tool
   says the choice is yours and the model goes on without asking, the loop makes it ask. A question back that
   cannot be shown returns to the model with the reason; after two it goes on with a stated assumption.
   "Which ad is best?" with no decision named is answered from all history, counting each record once.
3. **Wording and check**: a second call writes the reply from the facts. Code removes any figure no tool produced:
   one rewrite, then the facts alone. It checks that each number exists, not that a sentence compares two of them
   correctly. A further call reads the reply for "there is no such data" statements; one stands only when a lookup
   of that turn came back empty, else the answer is marked partial and says what was not retrieved.
4. **No word rules.** Nothing matches keywords or patterns in what you type; a wrong reading is fixed in a tool
   description or a prompt. A test keeps it that way.

You do not have to name a case. A card for each campaign, built from its brief, is in the model's fixed
instructions. Before the model reads a word, code compares your message with the recorded question of every decision;
`search_catalog` and `find_cases` search by the same word likeness, by meaning (a further model call) and by the
exact figures and dates you wrote. A minimum such as "at least 11 confirmed outcomes" is passed to the planner and
enforced. When several decisions fit equally, each is planned, the plans are shown side by side, and you are asked
which you meant. "Not in the data" is said only after two ways of searching both ran and found nothing; otherwise the
answer is "not matched" and lists the closest.

Without `--allow-live` the server answers no typed question. You can still browse, replay a recorded request (planned
from the booking rules saved in `traces/`, no model) and change its budget, date or limit. Other options:
`--port`, `--dry-run`, and those of `build_ui.py`. It listens on 127.0.0.1 only; the key stays in the server.
Conversations are kept in `runs/live/desk.sqlite`; `output.csv`, the batch run's traces and the reports are never
written.

Under each answer are small buttons: copy, thumbs up and down (saved with the chat), ask again (a new paid call), and
a menu to copy the whole chat for sharing, export it as Markdown or JSON, or branch from that answer. The count of
sources in the line above them opens the records.

The **Evaluator** tab lists every chat as a session, one row each, with a column for evals (none is written yet).
Opening a row shows that chat as it happened, without calling the model. The standalone page has no list, because
the sessions are read from the desk server. The checks on the batch run stay on each request's own page.

Limits are set in `.env` (`AGENT_MAX_STEPS`, `AGENT_TURN_CAP_USD`, `AGENT_THREAD_CAP_USD`, `AGENT_DAY_CAP_USD`,
`AGENT_MAX_OUTPUT_TOKENS`). Money caps are off until you write one. The conversation and day caps also cover
replayed requests and changed values when they are planned live, and one question runs at most 16 tool calls. Questions
running at the same moment in different conversations can overshoot a day cap.

### Testing the agent

```bash
python -m evaluation.agent_eval --set golden --name mine        # paid: 22 questions
python -m evaluation.agent_eval --set paraphrases --name mine   # paid: the same, typed badly, in Hinglish, casually
python -m evaluation.agent_eval --set heldout --name mine       # paid: 5 questions on a client no prompt mentions
python -m evaluation.recall_eval --name mine                    # paid: every recorded question, no case or brand
```

The recall run asks each recorded question with nothing else and counts whether its decision was found, whether a
written budget and minimum were honoured, and whether anything was wrongly called missing (that must be none). A
question it fails is saved in `evaluation/golden_recall.json` with its trace in `evaluation/failures/`; run them again
with `--set recall`. A turn the provider refused is "not run", not a failure: `--resume` with the same `--name` asks only
those again.

A question passes when the expected tools ran, the expected values are among the facts, every number in the reply is
backed, the turn was the expected kind (answer, question, no match) and nothing forbidden happened. Code scores it;
no model judges. Results go to `runs/agent_eval/`.

### Public demo (no data, no key)

```bash
python code/scripts/build_demo.py --out dist/index.html   # from the repository root; then open dist/index.html
```

One file with a fictional brand (Harbor Bean) and precomputed answers. It reads no dataset, calls nothing and labels
every answer as a precomputed example.

## Cost and nondeterminism

Model calls, tokens and cost of the batch run are in [`evaluation/usage_report.md`](evaluation/usage_report.md).

Amounts, metrics and limits are computed by code, but what a model reads can differ between runs even at
temperature 0: how a request is classified (for example whether it asks for a follow-up test), the wording, and
the judgement of what a picture shows. A rerun can therefore differ from an earlier `output.csv` in those places.
Prompt versions and model names are recorded in every trace.

## Known limitations

- Conditions about what an image or video shows are judged by a model, and there is no reference answer for the
  open requests that carry them.
- Objective `max_confirmed_outcomes` does not yet check projected outcomes against remaining fulfilment capacity
  unless the request states a booking price. No supplied case depends on it.
- The evaluator checks numbers, IDs, limits and recorded results. It cannot prove that a free-text explanation
  is the best one.

## Tests

```bash
DATASET_DIR=/path/to/dataset python -m pytest -q        # no network: live model calls are switched off
```

## Layout

```
main.py  campaign_agent/  evaluation/  prompts/  scripts/  tests/  traces/  demo/
```

`python scripts/package.py` builds `campaign-desk.zip` from a finished run and checks that it works from a clean folder. It
refuses while a case has no sound trace, a row of `output.csv` is not the one its trace wrote, or a report is empty or
older than the output.
