# Starbucks data dashboards

Four pages that teach the Starbucks campaign (`campaign_03`) from the project dataset, and show what the agent works from.
They open straight from disk: double-click `index.html`. No server, no internet, no libraries.

| Page | What it shows |
|---|---|
| `index.html` | The brief, the campaign's own success path with real totals, how the data connects, and where each number comes from and how the agent uses it |
| `ads.html` | The 8 Starbucks ads plus the Dunkin' comparison ad: words, video, where and when each ran, results, viewers, booking limits, head-to-head tests |
| `performance.html` | Conversion, cost per first order over time, uninstalls against the limit, spend, results that were revised later (filters for city and eligibility) |
| `questions.html` | The 19 requests with their settings, what the agent could see at each cutoff, and the plan it wrote |

## Files

- `data/` Starbucks-only rows, one CSV per dataset table, plus the brief. `delivery_records.csv` has the results already joined on (latest report per record).
- `media/` the two Starbucks videos and the Dunkin' picture.
- `assets/` the page code (`style.css`, `lib.js`, `pages.js`) and `data.js`, the same rows as one JavaScript object.
- `build_dashboards.py` rebuilds `data/`, `media/` and `assets/data.js` from the dataset. Standard library only:

      python build_dashboards.py
      python build_dashboards.py --repo PATH/TO/this-repo

## How to read the numbers

- The dataset is read-only here; nothing in the repository's data is changed.
- Every request carries its own slice of evidence and many overlap, so totals describe the shape of the data, not one campaign's lifetime results. Exact repeats across requests are counted once unless you switch "Count repeated records" on.
- Results are running totals; the latest report per record is used. Eight were revised after their first report (see the Performance page). A request may only use reports dated on or before its own cutoff.
- Answers to open requests on `questions.html` come from the batch output file `output.csv`; sample answers come from `dataset/sample_output.csv`.
- Colour means the same everywhere: blue is the pickup-time video, orange the rewards video, aqua the text-only ad. Shape is the city; a hollow mark is a record the request marks not eligible. Every chart has a Table view.
