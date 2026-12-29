# Leaf-Unity Experiment Report

Total episodes analyzed: **1**.

## 1. Repair Success (`clean_success`, 95% Task-Bootstrap CI)

| Model | Condition | Episodes | Clean Success (95% CI) | Code | Asset | Easy Floor (95% CI) | Regressions |
|---|---|---:|---|---:|---:|---|---:|
| nanbeige4.3-3b-q4-128k | F4 | 1 | 0.0% ([0.0%, 0.0%]) | – | – | 0.0% ([0.0%, 0.0%]) | 0 |

## 2. Fault Localization (`fine_hit@k`)

| Model | Condition | Agent Edit All@1 | Agent Edit All@5 | Agent Edit Asset@1 | Agent Edit Asset@5 | Harness Pushed Asset@5 |
|---|---|---:|---:|---:|---:|---:|
| nanbeige4.3-3b-q4-128k | F4 | 0.0% | 0.0% | – | – | – |

## 3. Hardware-Independent Cost & Stage Timings

| Model | Condition | Med Context Tok | Med Reasoning Chars | Med Turns | Med Unity Calls | Thinking Cutoffs | Med LLM s | Sec/Ep |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| nanbeige4.3-3b-q4-128k | F4 | 175278 | 40962 | 13 | 15 | 0 | 463.7 | 672.4 |

## 5. Gate 2 Health & Failure Taxonomy

- Best arm: `nanbeige4.3-3b-q4-128k / F4`
- Easy floor GO: **NO-GO**
- Overall ceiling (≤ 80%) GO: **GO**
- Asset ceiling (≤ 80%) GO: **GO**
- Harness failure share (≤ 30%): **GO** (max 0.0%)
- Infrastructure error share (≤ 5%): **GO** (max 0.0%)

- **nanbeige4.3-3b-q4-128k / F4** exits `{'max_context_len': 1}` — failures: `passes_visible_fails_hidden`: 1, `wrong_location`: 1, `max_context_len`: 1
