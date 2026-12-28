# Leaf-Unity Experiment Report

Total episodes analyzed: **1**.

## 1. Repair Success (`clean_success`, 95% Task-Bootstrap CI)

| Model | Condition | Episodes | Clean Success (95% CI) | Code | Asset | Easy Floor (95% CI) | Regressions |
|---|---|---:|---|---:|---:|---|---:|
| qwen3.5-4b | F4 | 1 | 0.0% ([0.0%, 0.0%]) | – | – | 0.0% ([0.0%, 0.0%]) | 1 |

## 2. Fault Localization (`fine_hit@k`)

| Model | Condition | Agent Edit All@1 | Agent Edit All@5 | Agent Edit Asset@1 | Agent Edit Asset@5 | Harness Pushed Asset@5 |
|---|---|---:|---:|---:|---:|---:|
| qwen3.5-4b | F4 | 0.0% | 0.0% | – | – | – |

## 3. Hardware-Independent Cost & Stage Timings

| Model | Condition | Med Context Tok | Med Reasoning Chars | Med Turns | Med Unity Calls | Thinking Cutoffs | Med LLM s | Sec/Ep |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| qwen3.5-4b | F4 | 50222 | 223424 | 28 | 6 | 0 | 666.7 | 1826.1 |

## 5. Gate 2 Health & Failure Taxonomy

- Best arm: `qwen3.5-4b / F4`
- Easy floor GO: **NO-GO**
- Overall ceiling (≤ 80%) GO: **GO**
- Asset ceiling (≤ 80%) GO: **GO**
- Harness failure share (≤ 30%): **GO** (max 0.0%)
- Infrastructure error share (≤ 5%): **NO-GO** (max 100.0%)

- **qwen3.5-4b / F4** exits `{'max_tokens_per_turn': 1}` — failures: `thinking_cutoff`: 1, `wrong_location`: 1
