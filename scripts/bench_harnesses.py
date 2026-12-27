"""Bench-v9-30 with four harnesses on one model: ours (vf-hehe), the original Leaf, Pi and Claude Code. Runs on the Windows PC.

    python bench_harnesses.py plan  --work W --out O                      # the order of the runs
    python bench_harnesses.py run   --work W --out O --harness pi --task b9-s1-01
    python bench_harnesses.py grade --out O                               # Unity grades of leaf, pi and claude

The model is reached through scripts/bench_gateway.py, which gives all four the same model and sampling and counts their tokens.
ours    scripts/run_matrix.py of the frozen commit 1eb3177 with configs/vf-hehe.yaml; Unity grades it at the end of the run.
others  the container, set-up, time limit and saved files of frognano/runner.py. They have no Unity, so their files are kept and graded
        later: the GPU does not wait for the Editor. Leaf runs its own loop; Pi and Claude Code run inside the task's container
        (docker/bench-agents), whose only network holds the gateway. One attempt each, no retry when tests fail.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "scripts")]
import compare_versions as cv  # noqa: E402

BENCH, NETWORK, IMAGE = REPO / "tasks" / "bench-v9-30", "bench-int", "bench-agents:1"
EXTRA = [REPO / "tasks" / "multi-place-dev" / "mp-dev-07"]  # practice tasks that can be run by name; never part of the plan
BOX_DOOR = os.environ.get("BENCH_BOX_DOOR", "http://bench-gw:8080")  # the gateway as a container reaches it
HARNESSES = ("ours", "leaf", "pi", "claude")
DOCKER = os.environ.get("BENCH_DOCKER", "docker")
CONTEXT, TURN = 122880, 8192  # tokens; the limits of the original Leaf's config, given to all three


def layout(work: Path) -> dict[str, dict]:
    """The tasks in the folder shape the harness reads: <game>/<task>, with the base game above."""
    tasks = work / "tasks"
    if not (tasks / "games" / "redrunner").is_dir():
        shutil.copytree(REPO / "games" / "redrunner", tasks / "games" / "redrunner")
    found = {}
    for folder in [*sorted(BENCH.glob("*/b9-*")), *EXTRA]:
        expected = json.loads((folder / "tests" / "expected.json").read_text("utf-8"))
        game = "redrunner" if expected.get("game") == "redrunner" else "coin-arena-headless"
        if not (tasks / game / folder.name).is_dir():
            shutil.copytree(folder, tasks / game / folder.name)
        found[folder.name] = {"game": game, "suite": expected.get("suite", "extra"), "kind": expected.get("task_kind", "extra"), "baseline": expected["baseline_hidden_outcomes"]}
    return found


def order(tasks: dict[str, dict]) -> list[tuple[str, str]]:
    """Stress tasks first with all four, then the rest with the three; one task on every harness before the next task."""
    stress = [t for t in tasks if tasks[t]["suite"] == "stress-10"]
    repair = [t for s in ("single-1", "multi-2-3") for t in tasks if tasks[t]["suite"] == s and tasks[t]["kind"] == "repair"]
    # single and multi tasks take turns, so a stop leaves both groups filled alike
    one, many = [t for t in repair if tasks[t]["suite"] == "single-1"], [t for t in repair if tasks[t]["suite"] == "multi-2-3"]
    mixed = [t for i in range(max(len(one), len(many))) for t in one[i : i + 1] + many[i : i + 1]]
    feature = [t for t in tasks if tasks[t]["kind"] == "feature"]
    return [(h, t) for t in stress for h in HARNESSES] + [(h, t) for t in mixed + feature for h in HARNESSES[1:]]


def done(out: Path, harness: str, task: str) -> bool:
    return any((out / harness / task).rglob("trajectory_seed-0.json"))


def write_config(out: Path, work: Path, harness: str, task: str, info: dict) -> Path:
    folder = out / "configs"
    folder.mkdir(parents=True, exist_ok=True)
    baseline = folder / f"baseline-{task}.json"
    baseline.write_text(json.dumps({task: info["baseline"]}, indent=1, sort_keys=True), "utf-8")
    source = (work.parent_ours / "configs" / "vf-hehe.yaml") if harness == "ours" else (REPO / "configs" / "exam-a0-leaf-original.yaml")
    file = folder / f"{harness}-{task}.yaml"
    file.write_text(cv.make_config(harness, source.read_text("utf-8"), task, info["game"], baseline, 1), "utf-8", newline="\n")
    return file


class Outside:
    """Pi or Claude Code in the place of LeafAgent: the runner calls run() and gets a trajectory back."""

    def __init__(self, harness: str, run_id: str, seconds: int) -> None:
        self.harness, self.run_id, self.seconds = harness, run_id, seconds
        self.client = None

    def command(self) -> tuple[str, dict[str, str]]:
        door = f"{BOX_DOOR}/r/{self.run_id}"
        if self.harness == "claude":
            return "claude -p --output-format stream-json --verbose --dangerously-skip-permissions --model qwen3.5-4b", {
                "ANTHROPIC_BASE_URL": door, "ANTHROPIC_AUTH_TOKEN": "ollama", "ANTHROPIC_API_KEY": "", "IS_SANDBOX": "1",
                "ANTHROPIC_DEFAULT_HAIKU_MODEL": "qwen3.5-4b", "ANTHROPIC_DEFAULT_SONNET_MODEL": "qwen3.5-4b", "ANTHROPIC_DEFAULT_OPUS_MODEL": "qwen3.5-4b",
                "CLAUDE_CODE_SUBAGENT_MODEL": "qwen3.5-4b", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1",
                "CLAUDE_CODE_ATTRIBUTION_HEADER": "0", "CLAUDE_CODE_MAX_CONTEXT_TOKENS": str(CONTEXT), "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(TURN),
                "API_TIMEOUT_MS": "1800000", "CLAUDE_ENABLE_BYTE_WATCHDOG": "0",
            }
        models = {"providers": {"bench": {"baseUrl": door + "/v1", "api": "openai-completions", "apiKey": "ollama", "models": [
            {"id": "qwen3.5-4b", "reasoning": True, "input": ["text"], "contextWindow": CONTEXT, "maxTokens": TURN}]}}}
        return ('mkdir -p /root/.pi/agent && printf %s "$PI_MODELS" > /root/.pi/agent/models.json && '
                "pi -p --mode json --offline --no-session --provider bench --model qwen3.5-4b --thinking medium"), {
            "PI_MODELS": json.dumps(models), "PI_OFFLINE": "1"}

    def run(self, environment, *, instance_id: str, seed: int, checkpoint_callback=None, stop_event=None) -> dict:
        box = environment.runtime.pod_name
        subprocess.run([DOCKER, "network", "connect", NETWORK, box], check=True, capture_output=True, timeout=60)
        command, variables = self.command()
        arguments = [DOCKER, "exec", "-i", "-w", "/app"]
        for key, value in variables.items():
            arguments += ["-e", f"{key}={value}"]
        started, events = time.monotonic(), []
        process = subprocess.Popen([*arguments, box, "bash", "-c", f"timeout -k 15 {self.seconds} bash -c {json.dumps(command).replace('$', chr(92) + '$')} 2>/tmp/agent.err"],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        process.stdin.write(environment.instruction().encode("utf-8"))
        process.stdin.close()
        for line in process.stdout:
            text = line.decode("utf-8", "replace").rstrip("\n")
            try:
                event = json.loads(text)
            except ValueError:
                event = {"type": "text", "text": text}
            # pieces of a message that comes whole later: Pi repeats all of it for every piece, Claude Code counts its thinking tokens
            if event.get("type") in ("message_update", "tool_execution_update") or event.get("subtype") == "thinking_tokens":
                continue
            events.append({"t": round(time.monotonic() - started, 2), **event})
        code = process.wait()
        errors, _ = environment.runtime.run("tail -c 3000 /tmp/agent.err 2>/dev/null; true", timeout=60)
        steps = [e for e in events if (self.harness == "claude" and e.get("type") == "assistant") or (self.harness == "pi" and e.get("type") == "turn_end")]
        turns = len({(e.get("message") or {}).get("id") for e in steps}) if self.harness == "claude" else len(steps)
        final, problem = self.outcome(events)
        reason = "max_total_time" if code in (124, 137) else "agent"
        if reason == "agent" and (code or problem) and not turns:
            reason, problem = "llm_query_error", problem or f"exit code {code}: {errors[-600:]}"  # the runner tries once more
        return {"trajectory_format": f"{self.harness}-events", "trajectory_id": uuid.uuid4().hex, "instance_id": instance_id, "seed": seed, "harness": self.harness,
                "gateway_run": self.run_id, "events": events, "n_steps": turns, "exit_reason": reason, "exit_code": code, "error": problem, "stderr": errors[-3000:],
                "final_message": final, "elapsed_sec": time.monotonic() - started, "output_patch": "", "partial": False}

    def outcome(self, events: list[dict]) -> tuple[str, str | None]:
        if self.harness == "claude":
            last = next((e for e in reversed(events) if e.get("type") == "result"), {})
            return str(last.get("result") or ""), str(last.get("result") or last.get("subtype")) if last.get("is_error") else None
        last = next((e["message"] for e in reversed(events) if e.get("type") == "turn_end" and isinstance(e.get("message"), dict)), {})
        text = "".join(p.get("text", "") for p in last.get("content") or [] if isinstance(p, dict) and p.get("type") == "text")
        return text, last.get("errorMessage") if last.get("stopReason") == "error" else None


def run_other(harness: str, config_file: Path, out: Path, run_id: str, host_door: str) -> int:
    from dataclasses import replace

    import frognano.runner as runner
    import frognano.unity.verifier as verifier
    from frognano.config import load_config
    from frognano.unity import grading

    def keep_only(config, task, seed, runtime, extension, trajectory):
        """In the place of the Unity grade: keep the files; `grade` does the rest."""
        target = grading.assets_path(config.output_dir.expanduser(), str(task["instance_id"]), seed)
        grading.keep_final_assets(runtime, target, trajectory)
        if trajectory.get("final_assets_error"):
            raise verifier.UnityVerifierError(trajectory["final_assets_error"])
        trajectory["gateway_run"] = run_id
        return 0.0, "UNGRADED"

    verifier.unity_reward = keep_only
    config = load_config(config_file)
    config = replace(config, output_dir=out, max_workers=1, model=replace(config.model, base_url=f"{host_door}/r/{run_id}/v1", gpu_temp_pause_c=config.model.gpu_temp_pause_c if os.environ.get("BENCH_LOCAL_GPU") else None),
                     docker=replace(config.docker, binary=DOCKER), unity_grading=replace(config.unity_grading, enabled=False))
    if harness != "leaf":
        load = runner.load_dataset
        runner.load_dataset = lambda *a, **k: [{**task, "docker_image": IMAGE} for task in load(*a, **k)]
        runner._create_agent = lambda _config, leaf: Outside(harness, run_id, int(leaf.max_total_time_sec))
    runner.run_evaluation(config)
    return 0


def run_ours(config_file: Path, out: Path, run_id: str, host_door: str, ours: Path, tasks: Path) -> int:
    env = {**os.environ, "PYTHONPATH": str(ours), "FROGNANO_LOCAL_TASKS": tasks.as_posix(), "FROGNANO_MODEL_BASE_URL": f"{host_door}/r/{run_id}/v1"}
    command = [sys.executable, "scripts/run_matrix.py", "--config", str(config_file), "--out", str(out), "--models", "qwen3.5-4b", "--conditions", "F4"]
    command += ["--base-url", f"{host_door}/r/{run_id}/v1", "--tokenizer", os.environ["FROGNANO_TOKENIZER"]]
    command += [] if os.environ.get("BENCH_LOCAL_GPU") else ["--no-gpu-temp-hold"]  # the model runs on another machine
    return subprocess.run(command, cwd=ours, env=env, check=False).returncode


def grade(out: Path, work: Path, only: str | None) -> int:
    """Unity grades of every kept run that has none yet, written into its trajectory and results.jsonl."""
    from frognano.config import load_config
    from frognano.unity import grading, verifier

    bad, tasks = 0, layout(work)
    for harness in HARNESSES[1:]:
        for file in sorted((out / harness).glob("*/trajectories/*/trajectory_seed-0.json")):
            data = json.loads(file.read_text("utf-8"))
            task = data["instance_id"]
            if data.get("test_output") != "UNGRADED" or (only and only != task):
                continue
            config = load_config(out / "configs" / f"{harness}-{task}.yaml")
            folder = work / "tasks" / tasks[task]["game"] / task
            row = grading.grade_episode(grading.UnityEvaluator.from_config(config.unity_grading), file.parents[2], task, 0, data, {task: folder},
                                        grading.Baselines(grading.load_baselines(config.unity_grading.baseline)), attempts=2)
            print(f"{harness} {task}: {row.get('status')} reward {row.get('reward')} {row.get('notes') or ''}", flush=True)
            if row.get("status") != "graded":
                bad += 1
                continue
            data.update(unity_grade=row, reward=float(row["reward"]), test_output=verifier.grade_output(row))
            file.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    return 1 if bad else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=["plan", "run", "grade"])
    parser.add_argument("--work", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--ours", type=Path, help="a clean checkout of 1eb3177")
    parser.add_argument("--harness", choices=HARNESSES)
    parser.add_argument("--task")
    parser.add_argument("--door", default="http://127.0.0.1:11600", help="the gateway as this PC reaches it")
    args = parser.parse_args()
    if args.what == "grade":
        return grade(args.out, args.work, args.task)
    tasks = layout(args.work)
    if args.what == "plan":
        for harness, task in order(tasks):
            print(harness, task, "done" if done(args.out, harness, task) else "todo")
        return 0
    if done(args.out, args.harness, args.task):
        print("done before")
        return 0
    info, run_id = tasks[args.task], f"{args.harness}__{args.task}__{int(time.time())}"
    dataset = args.work / "tasks" / info["game"]
    os.environ["FROGNANO_LOCAL_TASKS"] = dataset.as_posix()
    work = argparse.Namespace(parent_ours=args.ours)
    file, target = write_config(args.out, work, args.harness, args.task, info), args.out / args.harness / args.task
    if args.harness == "ours":
        code = run_ours(file, target, run_id, args.door, args.ours, dataset)
    else:
        code = run_other(args.harness, file, target, run_id, args.door)
    print("FINISHED" if done(args.out, args.harness, args.task) else "NO RESULT", args.harness, args.task, flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
