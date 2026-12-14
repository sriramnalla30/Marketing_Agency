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
submitted run are in [`traces/`](traces/).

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
the defaults are the scored run. The built page holds campaign data, so it is not committed or packaged.

### Ask your own question (local server)

```bash
python scripts/serve_ui.py --open     # http://127.0.0.1:8765/#/ask, Ctrl+C stops it
```

The same page plus an "Ask" screen. Pick a request to start from (it brings the campaign, places and guardrail), write
your question, change the budget, dates or limit, and read the plan, its evidence and the evaluator's findings. It
takes the same options as `build_ui.py`, and `--port` and `--dry-run`.

- It listens on 127.0.0.1 only. A question calls the model through the same `.env` as a run (about $0.001);
  `--dry-run` calls none and shows the drafted plan, made without a model reading your question.
- Questions are recorded under `runs/live/`, never in `output.csv`, the scored traces or the reports.
- It plans budgets; it is not a general chat, and it keeps no memory of earlier questions.
- A restriction that names an ad or scope ID ("fund only ad_13") is held by code once the model has read it. Looser
  ones ("only Boston") rest on the model, so check the booking.

## Cost and nondeterminism

Model calls, tokens and cost of the submitted run are in [`evaluation/usage_report.md`](evaluation/usage_report.md).

Amounts, metrics and limits are computed by code, but what a model reads can differ between runs even at
temperature 0: how a request is classified (for example whether it asks for a follow-up test), the wording, and
the judgement of what a picture shows. A rerun can therefore differ from the submitted file in those places.
Prompt versions and model names are recorded in every trace.

## Known limitations

- Conditions about what an image or video shows are judged by a model, and there is no reference answer for the
  scored cases that carry them.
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
main.py  campaign_agent/  evaluation/  prompts/  scripts/  tests/  traces/
```

`python scripts/package.py` builds `code.zip` from a finished run and checks that it works from a clean folder. It
refuses while a case has no sound trace, a row of `output.csv` is not the one its trace wrote, or a report is empty or
older than the output.
