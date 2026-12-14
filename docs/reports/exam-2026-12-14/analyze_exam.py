"""Exam analysis (NEWPLAN section 5, lean exam of 2026-12-13).

Reads C:/Users/dungbt06/unity-harness/ex/<tag>-<arm>/.../results.jsonl and the trajectories,
and writes exam-analysis.md next to this script.

Rules fixed before the FrogNano data came in:
- rr-test-a1-groundcheck-ref was first ungradable (the exam evaluator did not expand the
  "*" target); fixed in BTD-v2 5e11273 and its episodes run again in every arm.
- An episode that ended "failed" because Ollama aborted a token-repeat loop on both attempts
  (A0/A1 have no repeat_abort_as_cut) counts as unsolved: the model looped. Any other failed
  episode is listed and left out of that pair.
- Solve = reward 1.0 (all target tests pass); clean = clean_success (also no regression).
- Paired comparison per model: exact two-sided McNemar on the tasks both arms have.
"""
from __future__ import annotations

import json
import math
import re
import statistics
import sys
from pathlib import Path

EX = Path("C:/Users/dungbt06/unity-harness/ex")
OUT = Path(__file__).with_name("exam-analysis.md")
SKIP: set[str] = set()  # groundcheck-ref graded since the grader fix (5e11273) and its rerun
ARMS = {  # arm -> (folder suffix, glob under it)
    "A2": ("a2", "rescue/*/F4"),
    "A1": ("a1", "baseline/*/F4"),
    "A0": ("a0", "*/F2"),
    "HA2": ("ha2", "rescue/*/F4"),
    "HA1": ("ha1", "baseline/*/F4"),
}
MODELS = {"q": "Qwen3.5-4B", "f": "FrogNano-4B"}
TOOL_ERROR = re.compile(r"^\s*(\w*Error\b|ERROR\b|Error\b)")
CAPS = ("value_notes", "fixation_notes", "tool_repairs", "read_outlines", "test_reminders", "edit_reindent")


def cell_dir(tag: str, arm: str) -> Path | None:
    suffix, pattern = ARMS[arm]
    hits = sorted((EX / f"{tag}-{suffix}").glob(pattern))
    return hits[0] if hits else None


def cap_count(name: str, value) -> int:
    if value is None:
        return 0
    if name == "value_notes" and isinstance(value, dict):
        return sum(int(v) for v in value.values())
    if name == "tool_repairs" and isinstance(value, dict):
        return sum(int(v) for v in value.values() if isinstance(v, (int, float)))
    if isinstance(value, list):
        return len(value)
    if isinstance(value, bool):
        return int(value)
    return int(value)


def episodes(tag: str, arm: str) -> dict[str, dict]:
    d = cell_dir(tag, arm)
    if d is None or not (d / "results.jsonl").is_file():
        return {}
    rows: dict[str, dict] = {}
    for line in (d / "results.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        rows[r["instance_id"]] = r
    out = {}
    for task, r in rows.items():
        if task in SKIP:
            continue
        err = str(r.get("error") or "")
        # attempt > 1: the first attempt failed (in A0/A1 mostly a token-repeat abort) and the
        # whole episode ran again, a second chance A2 does not get (it keeps the cut in-episode).
        ep = {"status": r["status"], "solved": r.get("reward") == 1.0, "error": err,
              "retried": int(r.get("attempt") or 1) > 1}
        if r["status"] != "completed":
            ep["usable"] = "token repeat limit" in err
            ep["solved"] = False
            ep["cause"] = "repeat-loop" if ep["usable"] else err[:80]
        else:
            ep["usable"] = True
        traj = Path(r.get("trajectory") or "")
        if traj.is_file():
            t = json.loads(traj.read_text(encoding="utf-8"))
            le = t.get("leaf_extension") or {}
            reqs = le.get("model_requests") or []
            ep["steps"] = t.get("n_steps")
            ep["context"] = t.get("context_tokens")
            # A0 (original Leaf) records no model_requests: leave its reasoning unknown, not 0.
            ep["reasoning_chars"] = sum(q.get("reasoning_chars") or 0 for q in reqs) if reqs else None
            ep["completion_tokens"] = sum(q.get("completion_tokens") or 0 for q in reqs) if reqs else None
            ep["clean"] = bool((t.get("unity_grade") or {}).get("clean_success"))
            ep["exit"] = t.get("exit_reason")
            calls = errs = 0
            for s in t.get("steps") or []:
                for o in s.get("observations") or []:
                    calls += 1
                    errs += bool(TOOL_ERROR.match(str(o.get("observation", ""))))
            ep["tool_calls"], ep["tool_errors"] = calls, errs
            ep["cuts"] = len(le.get("thinking_cutoffs") or []) + (t.get("exit_reason") == "max_tokens_per_turn")
            ep["caps"] = {c: cap_count(c, le.get(c)) for c in CAPS if c in le}
        if r["status"] != "completed" and ep["usable"]:
            ep["cuts"] = ep.get("cuts", 0) + 1
        out[task] = ep
    return out


def mcnemar(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2**n)


def med(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 1) if xs else "-"


def main() -> None:
    lines = ["# Kết quả kỳ thi (bản gọn, 1 seed)", ""]
    data = {(m, a): episodes(m, a) for m in MODELS for a in ARMS}
    lines += ["## Tổng hợp theo nhánh", "",
              "| Model | Nhánh | Task | Giải | Sạch (không hồi quy) | Bước TB | Bước đến khi giải (trung vị) | Lượt bị cắt | Chạy lại cả episode (giải được) | Lỗi tool | Reasoning chars (trung vị) | Context đỉnh (trung vị) |",
              "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for m, mname in MODELS.items():
        for a in ARMS:
            eps = {k: v for k, v in data[(m, a)].items() if v["usable"]}
            if not eps:
                continue
            n = len(eps)
            solved = sum(v["solved"] for v in eps.values())
            clean = sum(v.get("clean", False) and v["solved"] for v in eps.values())
            steps = [v.get("steps") for v in eps.values()]
            sts = [v.get("steps") for v in eps.values() if v["solved"]]
            cuts = sum(v.get("cuts", 0) for v in eps.values())
            calls = sum(v.get("tool_calls", 0) for v in eps.values())
            errs = sum(v.get("tool_errors", 0) for v in eps.values())
            mean_steps = round(statistics.mean([s for s in steps if s is not None]), 1) if any(steps) else "-"
            lines.append(
                f"| {mname} | {a} | {n} | {solved} ({solved/n:.0%}) | {clean} | {mean_steps} | {med(sts)} | {cuts} | "
                f"{sum(v['retried'] for v in eps.values())} ({sum(v['retried'] and v['solved'] for v in eps.values())}) | "
                f"{errs}/{calls} ({(errs/calls if calls else 0):.0%}) | {med([v.get('reasoning_chars') for v in eps.values()])} | "
                f"{med([v.get('context') for v in eps.values()])} |"
            )
    lines += ["", "## So sánh cặp (McNemar chính xác, hai phía)", "",
              "| Model | So sánh | Cặp | Chỉ nhánh đầu giải | Chỉ nhánh sau giải | p |", "|---|---|---:|---:|---:|---:|"]
    pairs = [("A2", "A1"), ("A2", "A0"), ("A1", "A0"), ("HA2", "HA1")]
    pooled = {}
    for m, mname in MODELS.items():
        for x, y in pairs:
            ex, ey = data[(m, x)], data[(m, y)]
            common = [k for k in ex if k in ey and ex[k]["usable"] and ey[k]["usable"]]
            if not common:
                continue
            b = sum(ex[k]["solved"] and not ey[k]["solved"] for k in common)
            c = sum(ey[k]["solved"] and not ex[k]["solved"] for k in common)
            pb, pc, pn = pooled.get((x, y), (0, 0, 0))
            pooled[(x, y)] = (pb + b, pc + c, pn + len(common))
            lines.append(f"| {mname} | {x} vs {y} | {len(common)} | {b} | {c} | {mcnemar(b, c):.4f} |")
    for (x, y), (b, c, n) in pooled.items():
        lines.append(f"| Gộp 2 model | {x} vs {y} | {n} | {b} | {c} | {mcnemar(b, c):.4f} |")
    lines += ["", "## Thành phần lớp agent trong A2 (bật bao nhiêu lần, tỉ lệ giải khi bật / không bật)", "",
              "| Model | Thành phần | Episode có bật | Tổng lần bật | Giải khi bật | Giải khi không bật |", "|---|---|---:|---:|---:|---:|"]
    for m, mname in MODELS.items():
        for arm in ("A2", "HA2"):
            eps = [v for v in data[(m, arm)].values() if v["usable"] and "caps" in v]
            for cap in CAPS:
                on = [v for v in eps if v["caps"].get(cap, 0) > 0]
                off = [v for v in eps if v["caps"].get(cap, 0) == 0]
                if not eps:
                    continue
                f = lambda g: f"{sum(v['solved'] for v in g)}/{len(g)}" if g else "-"
                lines.append(f"| {mname} {arm} | {cap} | {len(on)}/{len(eps)} | {sum(v['caps'].get(cap, 0) for v in eps)} | {f(on)} | {f(off)} |")
    lines += ["", "Cột \"giải khi bật\" là tương quan, không phải tác động: ghi chú lặp mục tiêu, nhắc chạy test hay sửa lời gọi tool"
              " chỉ bật khi agent đang gặp khó, nên episode có bật thường là episode khó hơn.", "",
              "## Episode không hoàn tất", ""]
    for (m, a), eps in data.items():
        for k, v in eps.items():
            if v["status"] != "completed":
                lines.append(f"- {MODELS[m]} {a} `{k}`: {v.get('cause')} ({'tính là không giải' if v['usable'] else 'loại khỏi cặp'})")
    lines += ["", "Chạy lại sau khi sửa bộ chấm (BTD-v2 `5e11273`, 14/12 04:19–04:58): `rr-test-a1-groundcheck-ref`"
              " ở Qwen A2/A1/A0 và FrogNano A2/A1 (đích \"*\" trước đó không chấm được), `rr-ho-a3-gravity-ovr` ở FrogNano HA1"
              " (thư mục chấm sót lại). Chỉ các episode có lỗi chứa \"reference solution\" được chạy lại."]
    if SKIP:
        lines.append(f"Bỏ khỏi mọi nhánh: {', '.join(sorted(SKIP))}.")
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(OUT.read_text(encoding="utf-8"))


if __name__ == "__main__":
    sys.exit(main())
