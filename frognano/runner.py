from __future__ import annotations

import json
import logging
import os
import random
import signal
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from frognano.config import EvalConfig
from frognano.datasets import load_dataset
from frognano.datasets.harbor import apply_image_digest_lock
from frognano.harness.leaf import LeafAgent, LeafConfig
from frognano.harness.leaf.environment import LeafEnvironment
from frognano.harness.leaf.live_text import LiveText
from frognano.harness.leaf_unity.extension import LeafExtension
from frognano.harness.leaf_unity.fresh_attempt import Rounds
from frognano.runtimes import KubernetesTaskRuntime
from frognano.token_counter import configure_token_counter
from frognano.wandb import WandbTracker

logger = logging.getLogger(__name__)


def run_evaluation(
    config: EvalConfig, stop_event: threading.Event | None = None
) -> dict[str, Any]:
    """Run every job. A caller that passes `stop_event` can cancel the run by setting it."""
    api_key = os.environ.get(config.model.api_key_env)
    if not api_key:
        raise ValueError(
            f"model API key environment variable is unset: "
            f"{config.model.api_key_env}"
        )
    token_counter = configure_token_counter(config.model)
    output_dir = config.output_dir.expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)
    results_path = output_dir / "results.jsonl"
    _write_json(output_dir / "config.json", _config_dict(config))

    tasks = load_dataset(
        config.dataset,
        cache_dir=config.cache_dir,
        image_registry=config.kubernetes.image_registry,
        task_ids=config.task_ids,
        limit=None,
    )
    random.Random(config.seed).shuffle(tasks)
    if config.num_tasks is not None:
        tasks = tasks[: config.num_tasks]
    if config.image_digest_lock is not None:
        tasks = apply_image_digest_lock(tasks, config.image_digest_lock)
    jobs = [(task, seed) for task in tasks for seed in range(config.seeds_per_task)]
    expected_jobs = {(str(task["instance_id"]), seed) for task, seed in jobs}
    latest_results = (
        {
            key: result
            for key, result in _latest_results(results_path).items()
            if key in expected_jobs
        }
        if config.resume
        else {}
    )
    processed = (
        _processed_jobs(
            results_path,
            retry_error_contains=config.resume_retry_error_contains,
        )
        if config.resume
        else set()
    )
    tracker = (
        WandbTracker(
            config.wandb,
            run_config=_config_dict(config),
            output_dir=output_dir,
            jobs_total=len(jobs),
            seeds_per_task=config.seeds_per_task,
            initial_results=latest_results,
        )
        if config.wandb is not None
        else None
    )
    jobs = [
        (task, seed)
        for task, seed in jobs
        if (str(task["instance_id"]), seed) not in processed
    ]
    if config.resume_retry_error_contains is not None:
        logger.info(
            "Resume failure filter %r: scheduling %d task-seed jobs",
            config.resume_retry_error_contains,
            len(jobs),
        )

    write_lock = threading.Lock()
    if stop_event is None:
        stop_event = threading.Event()
    previous_handlers = _install_stop_handlers(stop_event)
    started = time.time()
    try:
        with ExitStack() as stack:
            if config.max_workers_per_seed is None:
                pool = stack.enter_context(
                    ThreadPoolExecutor(max_workers=config.max_workers)
                )
                pools = [pool] * config.seeds_per_task
            else:
                pools = [
                    stack.enter_context(
                        ThreadPoolExecutor(max_workers=config.max_workers_per_seed)
                    )
                    for _ in range(config.seeds_per_task)
                ]
            futures = {
                pools[seed].submit(
                    _run_job,
                    config,
                    task,
                    seed,
                    api_key,
                    stop_event,
                ): (
                    str(task["instance_id"]),
                    seed,
                )
                for task, seed in jobs
            }
            for future in as_completed(futures):
                instance_id, seed = futures[future]
                try:
                    result = future.result()
                except Exception as exc:
                    result = {
                        "instance_id": instance_id,
                        "seed": seed,
                        "status": "failed",
                        "reward": 0.0,
                        "exit_reason": "internal_error",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                with write_lock:
                    with results_path.open("a", encoding="utf-8") as stream:
                        stream.write(json.dumps(result, default=str) + "\n")
                    if tracker is not None:
                        tracker.update(result)
    finally:
        _restore_stop_handlers(previous_handlers)

    results = [
        row
        for key, row in _latest_results(results_path).items()
        if key in expected_jobs
    ]
    completed = [row for row in results if row.get("status") == "completed"]
    resolved = sum(float(row.get("reward") or 0) >= 1 for row in completed)
    jobs_total = len(expected_jobs)
    summary = {
        "dataset": config.dataset,
        "tasks_selected": len(tasks),
        "jobs_total": jobs_total,
        "jobs_recorded": len(results),
        "jobs_completed": len(completed),
        "jobs_failed": len(results) - len(completed),
        "resolved": resolved,
        "unresolved": len(completed) - resolved,
        "resolve_rate": resolved / jobs_total if jobs_total else 0.0,
        "error_rate": (
            (jobs_total - len(completed)) / jobs_total if jobs_total else 0.0
        ),
        "duration_sec": time.time() - started,
        "token_counter": token_counter,
    }
    _write_json(output_dir / "summary.json", summary)
    if config.unity_grading.enabled and not stop_event.is_set():
        # Once per run, after every agent's Editor has stopped. Never raises.
        from frognano.unity.grading import grade_run

        ran = {(str(task["instance_id"]), seed) for task, seed in jobs}
        summary.update(grade_run(config, tasks, results, ran=ran))
        _write_json(output_dir / "summary.json", summary)
    summary.update(_throughput(results, jobs, time.time() - started))
    _write_json(output_dir / "summary.json", summary)
    if tracker is not None:
        tracker.finish(summary)
    return summary


def _run_job(
    config: EvalConfig,
    task: dict[str, Any],
    seed: int,
    api_key: str,
    stop_event: threading.Event | None = None,
) -> dict[str, Any]:
    instance_id = str(task["instance_id"])
    task_dir = config.output_dir.expanduser() / "trajectories" / instance_id
    task_dir.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    last_exit_reason = "infrastructure_error"
    # The text of the turn being generated, for a viewer (FROGNANO_LIVE_TEXT=0: off).
    live = (
        None
        if os.environ.get("FROGNANO_LIVE_TEXT", "1").strip() == "0"
        else LiveText(task_dir / f"trajectory_seed-{seed}.live.json")
    )
    # Wall-clock seconds per stage of the last attempt, in results.jsonl (the
    # teardown is only known after the trajectory file is written).
    timings: dict[str, float] = {}
    # unity.fresh_attempt: an attempt that ends with failing visible tests is followed by one
    # more from the task's original project (fresh_attempt.py). That is not a retry after an
    # infrastructure error, so it does not use up one of max_attempts.
    fresh = Rounds.for_config(config)
    attempt = 0
    attempts_allowed = config.max_attempts
    warm_runtime: KubernetesTaskRuntime | None = None
    warm_extension: LeafExtension | None = None
    while attempt < attempts_allowed:
        attempt += 1
        if stop_event is not None and stop_event.is_set():
            if warm_extension is not None:
                warm_extension.close()
            if warm_runtime is not None:
                warm_runtime.close()
            return _cancelled_result(task, seed, attempt)
        last_exit_reason = "infrastructure_error"
        runtime: KubernetesTaskRuntime | None = warm_runtime
        extension: LeafExtension | None = warm_extension
        warm_runtime = None
        warm_extension = None
        keep_warm_for_next = False
        timings.clear()
        clock = _StageClock(timings)
        try:
            time_limit = (
                config.max_total_time_sec
                if config.max_total_time_sec is not None
                else int(task["agent_timeout_sec"])
            )
            # A second attempt gets what the first left of the time limit.
            max_total_time = fresh.time_left(time_limit)
            run_id = f"{seed}-{attempt}-{uuid.uuid4().hex[:6]}"
            if runtime is not None and extension is not None:
                # v8-clean warm_reset: reuse the running container + Unity Editor.
                clock.lap("setup_sec")
                environment = extension.warm_reset(runtime, list(fresh.notes))
                warm_sec = clock.lap("editor_sec") or timings.get("editor_sec", 0.0)
                fresh.charge_warm_reset(float(timings.get("editor_sec", 0.0)))
            else:
                # None unless unity.enabled or turns_left is set in the config.
                extension = LeafExtension.open(config, task, run_id)
                if extension is not None and fresh.notes:
                    # unity.attempt_notes: what the given-up attempts changed, under the first prompt.
                    extension.attempt_records = list(fresh.notes)
                runtime = _create_runtime(
                    {
                        **task,
                        "agent_timeout_sec": max_total_time,
                        **(extension.task_overrides() if extension else {}),
                    },
                    config,
                    run_id=run_id,
                )
                clock.lap("setup_sec")  # container and task files
                environment = (
                    extension.environment(runtime)
                    if extension
                    else LeafEnvironment(runtime)
                )
                clock.lap("editor_sec")  # Unity Editor start (Leaf-Unity only)
            leaf_config = LeafConfig(
                model=config.model.name,
                base_url=config.model.base_url,
                api_key=api_key,
                temperature=config.model.temperature,
                max_tokens_per_turn=config.model.max_tokens_per_turn,
                timeout_sec=config.model.timeout_sec,
                max_retries=config.model.max_retries,
                parallel_tool_calls=config.model.parallel_tool_calls,
                max_steps=config.max_steps,
                max_context_tokens=config.max_context_tokens,
                max_total_time_sec=max_total_time,
                extra_body=config.model.extra_body,
            )
            clients: list[Any] = []

            def make_agent(seconds: int, seed_shift: int) -> LeafAgent:
                agent = _create_agent(
                    config, replace(leaf_config, max_total_time_sec=seconds)
                )
                if config.model.send_seed and hasattr(
                    agent.client, "set_sampling_seed"
                ):
                    agent.client.set_sampling_seed(config.seed + seed + seed_shift)
                # Before extension.attach, which wraps the client.
                raw_client = getattr(agent, "client", None)
                if live is not None and hasattr(raw_client, "live"):
                    raw_client.live = live
                if stop_event is not None and hasattr(raw_client, "cancelled"):
                    raw_client.cancelled = stop_event.is_set
                if extension:
                    extension.attach(agent)
                clients.append(getattr(agent, "client", None))
                return agent

            run_arguments: dict[str, Any] = {
                "instance_id": instance_id,
                "seed": seed,
                "checkpoint_callback": lambda value: _write_json(
                    task_dir / f"trajectory_seed-{seed}.partial.json",
                    value,
                ),
                "stop_event": stop_event,
            }
            v8 = extension is not None and getattr(extension, "engine", None) is not None
            if v8:
                # unity.v8: several rounds in this Editor (frognano/harness/leaf_unity/v8).
                trajectory = extension.run_rounds(
                    runtime,
                    make_agent,
                    limit=max_total_time,
                    folder=task_dir,
                    **run_arguments,
                )
            else:
                trajectory = make_agent(max_total_time, fresh.seed_shift()).run(
                    environment, **run_arguments
                )
            clock.lap("agent_sec")
            for name in ("llm_sec", "queue_wait_sec", "thermal_wait_sec"):
                timings[name] = round(
                    sum(float(getattr(client, name, 0.0)) for client in clients), 2
                )
            if extension and not v8:
                extension.annotate(trajectory)
            if trajectory["exit_reason"] == "cancelled":
                return _cancelled_result(task, seed, attempt)
            if trajectory["exit_reason"] in {
                "llm_query_error",
                "tool_error",
                "unknown",
            }:
                last_exit_reason = trajectory["exit_reason"]
                raise RuntimeError(
                    "retryable Leaf failure: "
                    f"{trajectory['exit_reason']}: {trajectory.get('error')}"
                )
            unity_verified = task.get("verifier_kind") == "unity"
            if fresh.wants_another(
                extension, trajectory, time_limit,
                waited_sec=timings["queue_wait_sec"] + timings["thermal_wait_sec"],
            ):
                can_warm = (
                    fresh.warm_reset
                    and extension is not None
                    and getattr(extension, "can_warm_reset", lambda: False)()
                )
                _keep_first_attempt(
                    config, task, seed, runtime, extension, trajectory, task_dir,
                    fresh, unity_verified, environment=environment, keep_open=can_warm,
                )
                if can_warm:
                    warm_runtime = runtime
                    warm_extension = extension
                    keep_warm_for_next = True
                attempts_allowed += 1
                continue
            if unity_verified:
                # Graded on the host once the Editor has stopped; no grade at
                # all raises, and the attempt fails. frognano/unity/verifier.py
                from frognano.unity.verifier import unity_reward

                reward, test_output = unity_reward(
                    config, task, seed, runtime, extension, trajectory
                )
            else:
                reward, test_output = environment.compute_reward()
            clock.lap("grade_sec")  # with a Unity verifier: Editor stop, grade
            trajectory["timings"] = dict(timings)
            trajectory["reward"] = reward
            trajectory["test_output"] = test_output
            trajectory["attempt"] = attempt
            fresh.annotate(trajectory)
            if (
                config.unity_grading.enabled
                and not config.unity.enabled
                and not unity_verified  # kept already, to be graded
            ):
                # Leaf-Unity keeps Assets/ through its session. Never raises.
                from frognano.unity.grading import keep_final_assets

                keep_final_assets(runtime, task_dir / f"assets_seed-{seed}", trajectory)
            _write_json(
                task_dir / f"trajectory_seed-{seed}.json",
                trajectory,
            )
            (task_dir / f"trajectory_seed-{seed}.partial.json").unlink(missing_ok=True)
            patch = str(trajectory.get("output_patch") or "")
            if patch:
                (task_dir / f"generated_seed-{seed}.patch").write_text(
                    patch,
                    encoding="utf-8",
                    newline="\n",
                )
            return {
                "instance_id": instance_id,
                "seed": seed,
                "attempt": attempt,
                "second_attempts": (
                    trajectory["fresh_attempt"]["second_attempts"]
                    if v8
                    else fresh.started
                ),
                "status": "completed",
                "reward": reward,
                "exit_reason": trajectory["exit_reason"],
                "trajectory": str(task_dir / f"trajectory_seed-{seed}.json"),
                "source": task["source"],
                "timings": timings,
            }
        except Exception as exc:
            errors.append(f"attempt {attempt}: {type(exc).__name__}: {exc}")
            logger.exception(
                "Evaluation failed for %s seed %s attempt %s",
                instance_id,
                seed,
                attempt,
            )
        finally:
            if live is not None:
                live.clear()
            if not keep_warm_for_next:
                if extension is not None:
                    extension.close()
                if runtime is not None:
                    runtime.close()
            clock.lap("teardown_sec")
            timings["total_sec"] = round(clock.total(), 2)
    return {
        "instance_id": instance_id,
        "seed": seed,
        "attempt": attempt,
        "status": "failed",
        "reward": 0.0,
        "exit_reason": last_exit_reason,
        "error": "\n".join(errors),
        "source": task["source"],
        "timings": timings,
    }


def _throughput(
    results: list[dict[str, Any]], jobs: list[Any], wall_sec: float
) -> dict[str, Any]:
    """Time per episode for the time budget (docs/go-no-go-proposal.md).

    `sec_per_episode` is this invocation's wall clock, post-run grading
    included, over the episodes it ran; the median is of single episodes.
    """
    totals = sorted(
        float(row["timings"]["total_sec"])
        for row in results
        if isinstance(row.get("timings"), dict) and "total_sec" in row["timings"]
    )
    median = None
    if totals:
        middle = len(totals) // 2
        median = (
            totals[middle]
            if len(totals) % 2
            else (totals[middle - 1] + totals[middle]) / 2
        )
    return {
        "wall_sec_with_grading": round(wall_sec, 1),
        "episodes_run": len(jobs),
        "sec_per_episode": round(wall_sec / len(jobs), 1) if jobs else None,
        "episode_sec_median": None if median is None else round(median, 1),
    }


class _StageClock:
    """Records the wall-clock seconds between laps into a dict."""

    def __init__(self, into: dict[str, float]) -> None:
        self.into = into
        self.started = self.last = time.monotonic()

    def lap(self, name: str) -> None:
        now = time.monotonic()
        self.into[name] = round(now - self.last, 2)
        self.last = now

    def total(self) -> float:
        return time.monotonic() - self.started


def _keep_first_attempt(
    config: EvalConfig,
    task: dict[str, Any],
    seed: int,
    runtime: Any,
    extension: Any,
    trajectory: dict[str, Any],
    task_dir: Path,
    fresh: Rounds,
    unity_verified: bool,
    *,
    environment: Any | None = None,
    keep_open: bool = False,
) -> None:
    """unity.fresh_attempt: the record of an attempt that is given up for a second one. Its
    grade is for the record only (the decision was made before, from the visible tests): what
    one attempt alone would have scored. Its trajectory goes to trajectory_seed-<n>.attempt<k>.json
    and its kept Assets to assets_seed-<n>.attempt<k>. Never raises."""
    number = fresh.started  # 1 for the first attempt
    try:
        if unity_verified and not keep_open:
            from frognano.unity.verifier import unity_reward

            try:
                reward, test_output = unity_reward(
                    config, task, seed, runtime, extension, trajectory
                )
                trajectory["reward"] = reward
                trajectory["test_output"] = test_output
            except Exception as exc:  # noqa: BLE001 - a record, not a result
                trajectory["reward"] = None
                trajectory["grade_error"] = f"{type(exc).__name__}: {exc}"
        elif not unity_verified and environment is not None:
            # Fix (v8-clean): grade Docker-verified tasks (e.g. Coin Arena) on their given-up
            # first attempt so ex-ca-09 / ex-ca-12 have valid recorded scores.
            try:
                reward, test_output = environment.compute_reward()
                trajectory["reward"] = reward
                trajectory["test_output"] = test_output
            except Exception as exc:  # noqa: BLE001 - a record, not a result
                trajectory["reward"] = None
                trajectory["grade_error"] = f"{type(exc).__name__}: {exc}"
            if extension is not None and not keep_open:
                extension.close()
        elif extension is not None and not keep_open:
            extension.close()
        if keep_open and extension is not None and getattr(extension, "session", None) is not None:
            # Copy Assets/ for the record without stopping the Unity Editor.
            from frognano.unity.kept_assets import keep_assets

            target = task_dir / f"assets_seed-{seed}.attempt{number}"
            try:
                keep_assets(Path(str(extension.session.workspace)), target)
            except Exception:  # noqa: BLE001
                logger.warning("warm_reset: could not snapshot attempt %s assets", number)
        fresh.records[-1]["reward"] = trajectory.get("reward")
        trajectory["fresh_attempt"] = {"given_up": True, **fresh.records[-1]}
        _write_json(task_dir / f"trajectory_seed-{seed}.attempt{number}.json", trajectory)
        if not keep_open:
            kept = task_dir / f"assets_seed-{seed}"
            if kept.is_dir():
                target = task_dir / f"assets_seed-{seed}.attempt{number}"
                if target.exists():
                    import shutil

                    shutil.rmtree(target, ignore_errors=True)
                kept.rename(target)
    except Exception:  # noqa: BLE001
        logger.exception("fresh_attempt: could not keep the first attempt's record")


def _create_runtime(
    task: dict[str, Any],
    config: EvalConfig,
    *,
    run_id: str,
) -> Any:
    if config.runtime == "local":
        from frognano.runtimes.local import LocalHostRuntime

        return LocalHostRuntime(task, run_id=run_id)
    if config.runtime == "docker":
        from frognano.runtimes.docker import DockerTaskRuntime

        return DockerTaskRuntime(task, config.docker, run_id=run_id)
    return KubernetesTaskRuntime(task, config.kubernetes, run_id=run_id)


def _create_agent(config: EvalConfig, leaf_config: LeafConfig) -> LeafAgent:
    if config.model.client == "ollama":
        from frognano.harness.leaf.ollama_client import OllamaChatClient

        return LeafAgent(
            leaf_config,
            client=OllamaChatClient(
                leaf_config,
                max_concurrent_requests=config.model.max_concurrent_requests,
                gpu_temp_pause_c=config.model.gpu_temp_pause_c,
                gpu_temp_resume_c=config.model.gpu_temp_resume_c,
                rest_every_min=config.model.rest_every_min,
                rest_min=config.model.rest_min,
                retry_thinking_cutoff=config.model.retry_thinking_cutoff,
                max_thinking_cutoffs=config.model.max_thinking_cutoffs,
                abort_thinking_loop=config.model.abort_thinking_loop,
                thinking_budget_chars=config.model.thinking_budget_chars,
                repeat_abort_as_cut=config.model.repeat_abort_as_cut,
            ),
        )
    return LeafAgent(leaf_config)


def _cancelled_result(
    task: dict[str, Any],
    seed: int,
    attempt: int,
) -> dict[str, Any]:
    return {
        "instance_id": str(task["instance_id"]),
        "seed": seed,
        "attempt": attempt,
        "status": "failed",
        "reward": 0.0,
        "exit_reason": "cancelled",
        "error": "evaluation cancelled",
        "source": task["source"],
    }


def _install_stop_handlers(
    stop_event: threading.Event,
) -> dict[signal.Signals, Any]:
    if threading.current_thread() is not threading.main_thread():
        return {}
    previous = {}
    signal_count = 0

    def handle_signal(signum: int, _frame: Any) -> None:
        nonlocal signal_count
        signal_count += 1
        if signal_count == 1:
            stop_event.set()
            return
        for signal_name, handler in previous.items():
            if handler is not None:
                signal.signal(signal_name, handler)
        raise KeyboardInterrupt

    for signum in (signal.SIGINT, signal.SIGTERM):
        previous[signum] = signal.getsignal(signum)
        signal.signal(signum, handle_signal)
    return previous


def _restore_stop_handlers(previous: dict[signal.Signals, Any]) -> None:
    for signum, handler in previous.items():
        if handler is not None:
            signal.signal(signum, handler)


def _processed_jobs(
    path: Path,
    *,
    retry_error_contains: str | None = None,
) -> set[tuple[str, int]]:
    return {
        key
        for key, row in _latest_results(path).items()
        if row.get("status") == "completed"
        or (
            retry_error_contains is not None
            and row.get("status") == "failed"
            and row.get("exit_reason") != "cancelled"
            and retry_error_contains not in str(row.get("error") or "")
        )
    }


def _latest_results(path: Path) -> dict[tuple[str, int], dict[str, Any]]:
    latest: dict[tuple[str, int], dict[str, Any]] = {}
    for row in _read_results(path):
        key = (str(row["instance_id"]), int(row.get("seed", 0)))
        latest[key] = row
    return latest


def _read_results(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(
        json.dumps(value, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _config_dict(config: EvalConfig) -> dict[str, Any]:
    value = asdict(config)
    value["output_dir"] = str(config.output_dir)
    value["cache_dir"] = str(config.cache_dir)
    if config.image_digest_lock is not None:
        value["image_digest_lock"] = str(config.image_digest_lock)
    return value
