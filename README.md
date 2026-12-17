# Campaign Desk

Campaign Desk helps a marketing agency decide where to spend what is left of each client's campaign budget: which
ads to fund, where to run them and how much to spend, judged by the client's goal, the metric it has to protect and
the evidence that existed on the decision date.

You ask in plain language. A language model reads the question and picks typed tools; code reads the records and
computes every figure, and each figure in an answer links to its records.

## Quick start

Python 3.12, from the repository root:

```bash
python -m venv .venv
.venv/Scripts/activate            # Windows; source .venv/bin/activate on macOS and Linux
pip install -r code/requirements.txt
cp code/.env.example code/.env    # then add your model endpoint and key
```

The desk opens on a finished batch run. Make one without a model (free), check it, and start the desk on it:

```bash
python code/main.py --dry-run
python code/evaluation/main.py --output code/runs/marketing_requests-dry/output.csv --traces code/runs/marketing_requests-dry
python code/scripts/serve_ui.py --output code/runs/marketing_requests-dry/output.csv --runs-dir code/runs/marketing_requests-dry --allow-live --open
```

Each question you type is a paid model call. `python code/main.py` without `--dry-run` plans every open request with
the model and writes `output.csv`; it is also paid.

To see the interface without data or a key:

```bash
python code/scripts/build_demo.py --out dist/index.html    # then open dist/index.html
```

## What is here

| Folder | Contents |
|---|---|
| `code/` | The application, its evaluator and tests. Setup details and commands are in [`code/README.md`](code/README.md). |
| `dataset/` | Campaign briefs, ads, delivery and result records, and marketing requests. Read-only. |
| `examples/` | Static pages that explain how the agent works, using one campaign. |

## Tests

```bash
cd code && python -m pytest -q    # no network: live model calls are switched off
```
