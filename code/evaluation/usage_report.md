# Token usage and cost

Run `marketing_requests_fresh`: 500 requests, 500 traced. Built from the run's traces and summary; the models are called through an OpenAI-compatible endpoint (AIRouter).

## Models

| provider | model | calls | input tokens | output tokens | cost (USD) |
|---|---|---|---|---|---|
| openai | openai/gpt-6-luna | 1398 | 2616591 | 530394 | $0.5044 |

## Calls by purpose

| purpose | calls | input tokens | output tokens | cost (USD) |
|---|---|---|---|---|
| spec | 500 | 898252 | 198268 | $0.1422 |
| planner | 500 | 1317844 | 234552 | $0.2820 |
| spec_retry | 5 | 12343 | 3230 | $0.0020 |
| media_check | 83 | 124180 | 26553 | $0.0238 |
| media_pair | 3 | 5078 | 855 | $0.0009 |
| media_describe | 282 | 185046 | 57229 | $0.0468 |
| repair | 25 | 73848 | 9707 | $0.0066 |

## Totals

- model calls: 1398
- calls with pictures (vision): 368
- answered from the response cache (cache hits): 0
- input tokens: 2,616,591
- output tokens: 530,394
- total tokens: 3,146,985
- average tokens per request: 6,294
- estimated total cost (every call at its original price): $0.5044
- billed by this run: $0.5044
- estimated cost per request: mean $0.0010, p95 $0.0021
- wall time: 785.72 s

Cost is the endpoint's reported `total_cost` where it sends one, else tokens at the configured price per million.

## Why these models and how cost stays low

- Code computes every number; a model only reads booking rules, chooses and orders pairs, judges creative conditions and writes prose. A small model is enough for that.
- One call reads the request and one reviews the drafted plan; a repair or escalation runs only when a guard rejects the plan.
- Pictures are looked at only where a booking condition or a creative question needs them, downscaled and at low detail.
- Identical calls are answered from a disk cache. No call was answered from the cache.
