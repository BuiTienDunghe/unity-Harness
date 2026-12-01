"""Runs agent episodes: model x condition x task x seed, then evaluates each one."""
from __future__ import annotations

import difflib
import json
import shutil
import tempfile
import time
from pathlib import Path

import yaml

from .agent import Agent, Trajectory
from .backends.base import Backend
from .counterexample import extract
from .evaluator import edited_locations, evaluate, localization_metrics
from .llm import OpenAIChat, ScriptedPolicy
from .localize import code_only, runtime_to_asset
from .tasks import Materialized, Task, load_tasks, materialize
from .taxonomy import labels
from .tools import Toolbox
from .unity_index import UnityIndex

REPO = Path(__file__).resolve().parents[1]


def make_backend(cfg: dict) -> Backend:
    kind = cfg.get("type", "headless")
    if kind == "unity":
        from .backends.unity import UnityBackend
        cache = cfg.get("library_cache")
        return UnityBackend(cfg.get("unity_path"), cfg.get("timeout_s", 900),
                            str(Path(cache).expanduser()) if cache else None, cfg.get("nographics", True))
    from .backends.headless import HeadlessBackend
    return HeadlessBackend(cfg.get("dotnet", "dotnet"), cfg.get("timeout_s", 300))


def make_llm(mcfg: dict):
    return OpenAIChat(mcfg["base_url"], mcfg["model"], mcfg.get("temperature", 0.2), mcfg.get("max_tokens", 2048),
                      mcfg.get("api_key", "none"), mcfg.get("timeout_s", 600), mcfg.get("extra"))


def text_diff(a: Path, b: Path) -> str:
    out = []
    for p in sorted(b.rglob("*")):
        if not p.is_file() or p.suffix not in (".cs", ".prefab", ".unity", ".asset"):
            continue
        rel = p.relative_to(b).as_posix()
        q = a / rel
        old = q.read_text(encoding="utf-8", errors="replace").splitlines() if q.exists() else []
        new = p.read_text(encoding="utf-8", errors="replace").splitlines()
        if old != new:
            out += difflib.unified_diff(old, new, f"a/{rel}", f"b/{rel}", lineterm="")
    return "\n".join(out)


def run_episode(task: Task, llm, backend: Backend, condition: str, seed: int, out_dir: Path,
                toolset: str = "leaf-unity", max_turns: int = 30, inject_turns: bool = True,
                keep_workspace: bool = False, context_tokens: int = 24000) -> dict:
    out_dir = Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    t0 = time.time()
    m = materialize(task, out_dir / "ws")
    backend.prepare(m.workspace)
    pristine = Path(tempfile.mkdtemp(prefix="pristine-")) / "ws"
    shutil.copytree(m.workspace, pristine, ignore=shutil.ignore_patterns("Library", "Temp", "Logs"))
    traj = Trajectory(out_dir / "trajectory.jsonl")
    tb = Toolbox(m.workspace, backend, condition, toolset)
    agent = Agent(llm, tb, max_turns=max_turns, inject_turns=inject_turns, seed=seed, log=traj,
                  context_tokens=context_tokens)
    ar = agent.run(task.prompt)
    traj.close()
    agent_time = time.time() - t0
    (out_dir / "final.diff").write_text(text_diff(pristine, m.workspace), encoding="utf-8")
    shutil.rmtree(pristine.parent, ignore_errors=True)
    ev = evaluate(m, backend)
    preds = edited_locations(ar.events)
    loc = localization_metrics(preds, m.fault_locations)
    shown = next((e["localized"] for e in ar.events if e.get("localized")), [])
    result = {
        "task": task.id, "kind": task.kind, "difficulty": task.difficulty,
        "model": getattr(llm, "model", "?"), "condition": condition, "seed": seed, "toolset": toolset,
        "backend": backend.name, "max_turns": max_turns,
        **{k: ev[k] for k in ("success", "clean_success", "targets", "partial_eval", "not_evaluated",
                               "regressions", "compiled", "corrupted_assets")},
        "fault_locations": m.fault_locations, "edited_locations": preds, "localization": loc,
        "feedback_localization": localization_metrics(shown, m.fault_locations) if shown else None,
        "turns": ar.turns, "stop_reason": ar.stop_reason,
        "prompt_tokens": ar.prompt_tokens, "completion_tokens": ar.completion_tokens,
        "model_time_s": round(ar.model_time_s, 2), "tool_time_s": round(ar.tool_time_s, 2),
        "agent_wall_s": round(agent_time, 2), "eval_wall_s": ev["eval_duration_s"],
        "unity_calls": sum(r.unity_calls for r in tb.test_runs) + tb.unity_op_calls + ev["eval_unity_calls"],
        "test_runs": len(tb.test_runs),
        "failure_labels": labels(task.kind, m.fault_locations,
                                 [e for e in ar.events], ev, loc, ar.stop_reason),
    }
    (out_dir / "result.json").write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    if not keep_workspace:
        shutil.rmtree(m.workspace, ignore_errors=True)
    return result


def run_config(cfg_path: Path, only_tasks: list[str] | None = None, only_models: list[str] | None = None,
               dry: bool = False) -> list[dict]:
    cfg = yaml.safe_load(Path(cfg_path).read_text(encoding="utf-8"))
    backend = make_backend(cfg.get("backend", {}))
    tasks = load_tasks(REPO / cfg["tasks"], only_tasks or cfg.get("task_ids"))
    runs = REPO / cfg.get("runs_dir", "runs") / cfg["name"]
    results = []
    plan = [(mc, c, t, s) for mc in cfg["models"] if not only_models or mc["name"] in only_models
            for c in cfg["conditions"] for t in tasks for s in cfg["seeds"]]
    print(f"{len(plan)} episodes -> {runs}")
    for i, (mc, cond, task, seed) in enumerate(plan, 1):
        out = runs / mc["name"] / cond / task.id / f"s{seed}"
        if (out / "result.json").exists() and not cfg.get("overwrite", False):
            results.append(json.loads((out / "result.json").read_text()))
            print(f"[{i}/{len(plan)}] skip (done) {mc['name']} {cond} {task.id} s{seed}")
            continue
        if dry:
            print(f"[{i}/{len(plan)}] would run {mc['name']} {cond} {task.id} s{seed}")
            continue
        llm = make_llm(mc)
        r = run_episode(task, llm, backend, cond, seed, out, cfg.get("toolset", "leaf-unity"),
                        cfg.get("max_turns", 30), cfg.get("inject_turns", True), cfg.get("keep_workspace", False),
                        cfg.get("context_tokens", 24000))
        results.append(r)
        print(f"[{i}/{len(plan)}] {mc['name']} {cond} {task.id} s{seed}: success={r['success']} "
              f"turns={r['turns']} wall={r['agent_wall_s']}s labels={r['failure_labels']}", flush=True)
    return results


# --------------------------------------------------------------------------------------------
def validate_verifier(task_dir: Path, backend: Backend, out_dir: Path) -> list[dict]:
    """Null / oracle / alternative-fix policies through the full agent pipeline, plus localizer
    hit@k on the first failing run. No LLM involved: these numbers measure the instrument."""
    rows = []
    for task in load_tasks(task_dir):
        row: dict = {"task": task.id, "kind": task.kind}
        # mutant detection and localizer quality on the untouched mutant
        tmp = Path(tempfile.mkdtemp(prefix="vv-"))
        m = materialize(task, tmp / "ws")
        backend.prepare(m.workspace)
        vis = backend.run_tests(m.workspace, ["visible"])
        row["visible_caught"] = not vis.passed
        ces, _ = extract(vis)
        idx = UnityIndex.build(m.workspace)
        row["localizer_F3"] = localization_metrics([l.to_dict() for l in code_only(ces, m.workspace, idx)], m.fault_locations)
        row["localizer_F4"] = localization_metrics([l.to_dict() for l in runtime_to_asset(ces, m.workspace, idx)], m.fault_locations)
        shutil.rmtree(tmp, ignore_errors=True)
        for policy, calls in [("null", []), ("oracle", None)] + [(f"alt{i}", a) for i, a in enumerate(task.alt_fixes)]:
            if calls is None:
                calls = materialize(task, Path(tempfile.mkdtemp()) / "ws").gold_fix
            r = run_episode(task, ScriptedPolicy(calls, policy), backend, "F2", 0, out_dir / task.id / policy)
            row[policy] = {"success": r["success"], "partial_eval": r["partial_eval"],
                           "not_evaluated": r["not_evaluated"], "regressions": r["regressions"],
                           "wall_s": r["agent_wall_s"] + r["eval_wall_s"]}
        rows.append(row)
        print(json.dumps({k: (v if not isinstance(v, dict) or "success" in v else "...") for k, v in row.items()}), flush=True)
    return rows
