"""Pilot reports: verifier validation and agent results, with paired bootstrap CIs."""
from __future__ import annotations

import json
import random
import statistics
from collections import Counter, defaultdict
from pathlib import Path


def _pct(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:.0f}%"


def _rate(vals: list) -> float | None:
    vals = [v for v in vals if v is not None]
    return sum(bool(v) for v in vals) / len(vals) if vals else None


def verifier_markdown(rows: list[dict], backend: str) -> str:
    L = [f"# Verifier validation ({backend} backend)", "",
         "Measured without any language model. `null` = agent does nothing, `oracle` = gold fix, "
         "`altN` = an alternative correct fix. Target tests marked *not evaluated* need the Unity backend.", "",
         "| task | kind | visible catches mutant | null rejected | oracle accepted | alt accepted | not evaluated here |",
         "|---|---|---|---|---|---|---|"]
    for r in rows:
        alts = [r[k]["success"] for k in r if k.startswith("alt")]
        L.append(f"| {r['task']} | {r['kind']} | {'yes' if r['visible_caught'] else '**no**'} | "
                 f"{'yes' if not r['null']['success'] else '**no**'} | {'yes' if r['oracle']['success'] else '**no**'} | "
                 f"{', '.join('yes' if a else '**no**' for a in alts) or '–'} | {', '.join(r['oracle']['not_evaluated']) or '–'} |")
    n = len(rows)
    caught = sum(r["visible_caught"] for r in rows)
    null_rej = sum(not r["null"]["success"] for r in rows)
    orc = sum(r["oracle"]["success"] for r in rows)
    alts = [r[k]["success"] for r in rows for k in r if k.startswith("alt")]
    L += ["", f"Mutants caught by the visible verifier: {caught}/{n}. Null fix rejected by the hidden evaluator: "
              f"{null_rej}/{n}. Gold fix accepted: {orc}/{n}. Alternative correct fixes accepted: "
              f"{sum(alts)}/{len(alts)} (false rejections: {len(alts) - sum(alts)}).", "",
          "## Localizer quality on the unfixed mutant (no agent)", "",
          "Hit@k = one of the first k locations returned is in the task's valid fault set. *fine* = method for code, "
          "GameObject+component(+field) for assets.", "",
          "| task | kind | F3 hit@1 | F3 hit@5 | F4 hit@1 | F4 hit@5 | F3 asset hit@5 | F4 asset hit@5 |", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        a, b = r["localizer_F3"], r["localizer_F4"]
        f = lambda v: "–" if v is None else ("yes" if v else "no")
        L.append(f"| {r['task']} | {r['kind']} | {f(a['hit@1_fine'])} | {f(a['hit@5_fine'])} | {f(b['hit@1_fine'])} | "
                 f"{f(b['hit@5_fine'])} | {f(a['hit@5_fine_asset'])} | {f(b['hit@5_fine_asset'])} |")
    for kind in ("code", "asset", "feature"):
        rs = [r for r in rows if r["kind"] == kind]
        if rs:
            L.append(f"\n{kind}: F3 hit@1 {_pct(_rate([r['localizer_F3']['hit@1_fine'] for r in rs]))}, "
                     f"hit@5 {_pct(_rate([r['localizer_F3']['hit@5_fine'] for r in rs]))}; "
                     f"F4 hit@1 {_pct(_rate([r['localizer_F4']['hit@1_fine'] for r in rs]))}, "
                     f"hit@5 {_pct(_rate([r['localizer_F4']['hit@5_fine'] for r in rs]))} (n={len(rs)})")
    return "\n".join(L) + "\n"


def bootstrap_ci(per_task: dict[str, list[float]], iters: int = 2000, seed: int = 0) -> tuple[float, float, float]:
    """Mean over tasks of the per-task success rate; tasks are resampled."""
    rng = random.Random(seed)
    keys = list(per_task)
    if not keys:
        return (float("nan"),) * 3
    means = [statistics.mean(per_task[k]) for k in keys]
    point = statistics.mean(means)
    boots = sorted(statistics.mean(rng.choice(means) for _ in keys) for _ in range(iters))
    return point, boots[int(0.025 * iters)], boots[int(0.975 * iters) - 1]


def paired_diff_ci(a: dict[str, list[float]], b: dict[str, list[float]], iters: int = 2000, seed: int = 0):
    keys = sorted(set(a) & set(b))
    if not keys:
        return None
    rng = random.Random(seed)
    d = [statistics.mean(b[k]) - statistics.mean(a[k]) for k in keys]
    boots = sorted(statistics.mean(rng.choice(d) for _ in keys) for _ in range(iters))
    return statistics.mean(d), boots[int(0.025 * iters)], boots[int(0.975 * iters) - 1], len(keys)


def load_results(runs_dir: Path) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(runs_dir).rglob("result.json"))]


def pilot_markdown(results: list[dict], gonogo: dict | None = None) -> str:
    if not results:
        return "# Pilot report\n\nNo episodes found.\n"
    gonogo = gonogo or {}
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in results:
        groups[(r["model"], r["condition"])].append(r)
    L = ["# Pilot report", "", f"Episodes: {len(results)}. Backend: {', '.join(sorted({r['backend'] for r in results}))}.", ""]
    if any(r["partial_eval"] for r in results):
        L.append("Some target tests were not evaluated on this backend (PlayMode needs Unity); success counts only "
                 "the evaluated targets.\n")
    L += ["## Repair success", "",
          "| model | condition | success (95% CI over tasks) | clean success | code | asset | feature | median wall s/episode | p90 wall s | median turns | regression rate |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    per_group_task: dict[tuple, dict[str, list[float]]] = {}
    for key, rs in sorted(groups.items()):
        per_task: dict[str, list[float]] = defaultdict(list)
        for r in rs:
            per_task[r["task"]].append(float(r["success"]))
        per_group_task[key] = per_task
        p, lo, hi = bootstrap_ci(per_task)
        walls = sorted(r["agent_wall_s"] + r["eval_wall_s"] for r in rs)
        kinds = {k: _rate([r["success"] for r in rs if r["kind"] == k]) for k in ("code", "asset", "feature")}
        L.append(f"| {key[0]} | {key[1]} | {_pct(p)} ({_pct(lo)}–{_pct(hi)}) | {_pct(_rate([r['clean_success'] for r in rs]))} | "
                 f"{_pct(kinds['code'])} | {_pct(kinds['asset'])} | {_pct(kinds['feature'])} | "
                 f"{statistics.median(walls):.0f} | {walls[min(len(walls) - 1, int(0.9 * len(walls)))]:.0f} | "
                 f"{statistics.median(r['turns'] for r in rs):.0f} | {_pct(_rate([bool(r['regressions']) for r in rs]))} |")
    conds = sorted({c for _, c in groups})
    models = sorted({m for m, _ in groups})
    if len(conds) > 1:
        L += ["", "## Paired condition differences (same tasks, success rate difference, 95% bootstrap CI)", ""]
        for m in models:
            for c1 in conds:
                for c2 in conds:
                    if c1 < c2 and (m, c1) in per_group_task and (m, c2) in per_group_task:
                        d = paired_diff_ci(per_group_task[(m, c1)], per_group_task[(m, c2)])
                        if d:
                            L.append(f"- {m}: {c2} − {c1} = {d[0]:+.2f} ({d[1]:+.2f} to {d[2]:+.2f}), n={d[3]} tasks")
    L += ["", "## Localization of the agent's edits (hit@5, fine level)", "", "| model | condition | all | code faults | asset faults |", "|---|---|---|---|---|"]
    for key, rs in sorted(groups.items()):
        L.append(f"| {key[0]} | {key[1]} | {_pct(_rate([r['localization']['hit@5_fine'] for r in rs]))} | "
                 f"{_pct(_rate([r['localization']['hit@5_fine_code'] for r in rs]))} | "
                 f"{_pct(_rate([r['localization']['hit@5_fine_asset'] for r in rs]))} |")
    L += ["", "## Failure labels (failed episodes only; heuristic, check a sample by hand)", ""]
    for key, rs in sorted(groups.items()):
        c = Counter(l for r in rs for l in r["failure_labels"])
        L.append(f"- {key[0]} / {key[1]}: " + (", ".join(f"{k} {v}" for k, v in c.most_common()) or "none"))
    L += ["", "## Cost", "", "| model | condition | median prompt tok | median completion tok | median model s | median tool s | median Unity calls |", "|---|---|---|---|---|---|---|"]
    for key, rs in sorted(groups.items()):
        med = lambda f: statistics.median(f(r) for r in rs)
        L.append(f"| {key[0]} | {key[1]} | {med(lambda r: r['prompt_tokens']):.0f} | {med(lambda r: r['completion_tokens']):.0f} | "
                 f"{med(lambda r: r['model_time_s']):.0f} | {med(lambda r: r['tool_time_s']):.0f} | {med(lambda r: r['unity_calls']):.0f} |")
    L += ["", "## GO / NO-GO", "", "Thresholds come from `gonogo` in the config and must be fixed before the run. "
          "Empty threshold = not decided yet; the measured value is shown anyway.", "",
          "| criterion | measured | threshold | verdict |", "|---|---|---|---|"]
    easy = [r for r in results if r["difficulty"] == "easy"]
    floor = _rate([r["success"] for r in easy])
    walls = sorted(r["agent_wall_s"] + r["eval_wall_s"] for r in results)
    med_wall = statistics.median(walls)
    fails = [r for r in results if not r["success"]]
    lab = Counter(l for r in fails for l in r["failure_labels"])
    harness_share = (lab["looping"] + lab["hallucinated_api"]) / max(1, sum(lab.values()))

    def verdict(val, th, higher_better=True):
        if th is None or val is None:
            return "chưa chốt ngưỡng"
        return "GO" if (val >= th if higher_better else val <= th) else "NO-GO"
    L.append(f"| Điểm sàn: success on easy tasks | {_pct(floor)} | {gonogo.get('min_easy_success')} | {verdict(floor, gonogo.get('min_easy_success'))} |")
    L.append(f"| Thời gian: median s/episode | {med_wall:.0f} | {gonogo.get('max_median_episode_s')} | {verdict(med_wall, gonogo.get('max_median_episode_s'), False)} |")
    L.append(f"| Nguyên nhân thất bại: share looping+hallucinated API | {_pct(harness_share)} | {gonogo.get('max_harness_failure_share')} | {verdict(harness_share, gonogo.get('max_harness_failure_share'), False)} |")
    return "\n".join(L) + "\n"
