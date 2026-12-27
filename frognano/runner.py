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
from dataclasses import asdict
from pathlib import Path
from typing import Any

from frognano.config import EvalConfig
from frognano.datasets import load_dataset
from frognano.datasets.harbor import apply_image_digest_lock
from frognano.harness.leaf import LeafAgent, LeafConfig
from frognano.harness.leaf.environment import LeafEnvironment
from frognano.harness.leaf_unity.extension import LeafExtension
from frognano.harness.leaf_unity.fresh_attempt import Rounds
from frognano.harness.leaf_unity.warm_start import Handover
from frognano.runtimes import KubernetesTaskRuntime
from frognano.token_counter import configure_token_counter
from frognano.wandb import WandbTracker

logger = logging.getLogger(__name__)


def run_evaluation(config: EvalConfig) -> dict[str, Any]:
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
    # Wall-clock seconds per stage of the last attempt, in results.jsonl (the
    # teardown is only known after the trajectory file is written).
    timings: dict[str, float] = {}
    # unity.fresh_attempt: an attempt that ends with failing visible tests is followed by one
    # more from the task's original project (fresh_attempt.py). That is not a retry after an
    # infrastructure error, so it does not use up one of max_attempts.
    fresh = Rounds.for_config(config)
    # vf-hehe (unity.fresh_attempt_warm): running Editor handed from a given-up attempt.
    warm: Handover | None = None
    attempt = 0
    attempts_allowed = config.max_attempts
    while attempt < attempts_allowed:
        attempt += 1
        if stop_event is not None and stop_event.is_set():
            _close_handover(warm)
            return _cancelled_result(task, seed, attempt)
        last_exit_reason = "infrastructure_error"
        runtime: KubernetesTaskRuntime | None = None
        extension: LeafExtension | None = None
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
            environment = None
            if warm is not None:
                given, warm = warm, None
                extension, runtime, environment = _start_warm(
                    given, config, task, run_id, max_total_time, fresh
                )
                max_total_time = fresh.time_left(time_limit)
                clock.lap("editor_sec")
            if environment is None:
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
            agent = _create_agent(config, leaf_config)
            if config.model.send_seed and hasattr(agent.client, "set_sampling_seed"):
                agent.client.set_sampling_seed(
                    config.seed + seed + fresh.seed_shift()
                )
            if extension:
                extension.attach(agent)
            trajectory = agent.run(
                environment,
                instance_id=instance_id,
                seed=seed,
                checkpoint_callback=lambda value: _write_json(
                    task_dir / f"trajectory_seed-{seed}.partial.json",
                    value,
                ),
                stop_event=stop_event,
            )
            clock.lap("agent_sec")
            client = getattr(agent, "client", None)
            timings["llm_sec"] = round(float(getattr(client, "llm_sec", 0.0)), 2)
            timings["queue_wait_sec"] = round(
                float(getattr(client, "queue_wait_sec", 0.0)), 2
            )
            timings["thermal_wait_sec"] = round(
                float(getattr(client, "thermal_wait_sec", 0.0)), 2
            )
            if extension:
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
                # queue_wait_sec already includes thermal_wait_sec (ollama_client._request).
                waited_sec=timings["queue_wait_sec"]
                + (
                    0.0
                    if getattr(config.unity, "count_waits_once", False)
                    else timings["thermal_wait_sec"]
                ),
            ):
                if getattr(config.unity, "fresh_attempt_warm", False) and extension is not None:
                    warm = extension.hand_over()
                    if warm is None:
                        fresh.started_in(0.0, False, "the start of the project was not recorded")
                _keep_first_attempt(
                    config, task, seed, runtime, extension, trajectory, task_dir,
                    fresh, unity_verified, environment=environment, warm=warm,
                )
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
                "second_attempts": fresh.started,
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


def _close_handover(warm: Handover | None) -> None:
    if warm is None:
        return
    try:
        warm.session.close()
    except Exception:  # noqa: BLE001
        logger.exception("Unity session did not close cleanly")


def _start_warm(
    given: Handover,
    config: EvalConfig,
    task: dict[str, Any],
    run_id: str,
    max_total_time: int,
    fresh: Rounds,
) -> tuple[Any, Any, Any]:
    """unity.fresh_attempt_warm: start the next attempt on the running Editor, or fall back cleanly."""
    began = time.monotonic()
    extension: LeafExtension | None = None
    runtime: Any = None
    try:
        extension = LeafExtension.open(config, task, run_id, warm=given)
        assert extension is not None
        if fresh.notes:
            extension.attempt_records = list(fresh.notes)
        runtime = _create_runtime(
            {**task, "agent_timeout_sec": max_total_time, **extension.task_overrides()},
            config,
            run_id=run_id,
        )
        environment = extension.environment(runtime)
        fresh.started_in(time.monotonic() - began, True)
        return extension, runtime, environment
    except Exception as exc:  # noqa: BLE001
        logger.warning("fresh_attempt_warm: a new Editor is needed: %s", exc, exc_info=True)
        if extension is not None:
            extension.close()
        else:
            _close_handover(given)
        if runtime is not None:
            runtime.close()
        fresh.started_in(time.monotonic() - began, False, f"{type(exc).__name__}: {exc}"[:200])
        return None, None, None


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
    warm: Handover | None = None,
) -> None:
    """unity.fresh_attempt: record a given-up attempt cleanly without losing Coin Arena grades."""
    number = fresh.started  # 1 for the first attempt
    try:
        if warm is not None:
            if unity_verified:
                trajectory["reward"] = None
                trajectory["grade_deferred"] = True
            elif environment is not None and getattr(config.unity, "grade_given_up", False):
                try:
                    trajectory["reward"], trajectory["test_output"] = environment.compute_reward()
                except Exception as exc:  # noqa: BLE001
                    trajectory["reward"] = None
                    trajectory["grade_error"] = f"{type(exc).__name__}: {exc}"
            warm.session._save_assets(task_dir / f"assets_seed-{seed}.attempt{number}")
        elif unity_verified and getattr(config.unity, "defer_given_up_grade", False):
            if extension is not None and getattr(extension, "session", None) is not None:
                extension.session._save_assets(task_dir / f"assets_seed-{seed}.attempt{number}")
                extension.session.assets_snapshot = None
                extension.close()
            trajectory["reward"] = None
            trajectory["grade_deferred"] = True
        elif unity_verified:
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
        else:
            if environment is not None and getattr(config.unity, "grade_given_up", False):
                try:
                    reward, test_output = environment.compute_reward()
                    trajectory["reward"] = reward
                    trajectory["test_output"] = test_output
                except Exception as exc:  # noqa: BLE001
                    trajectory["reward"] = None
                    trajectory["grade_error"] = f"{type(exc).__name__}: {exc}"
            if extension is not None:
                extension.close()
        fresh.records[-1]["reward"] = trajectory.get("reward")
        trajectory["fresh_attempt"] = {"given_up": True, **fresh.records[-1]}
        _write_json(task_dir / f"trajectory_seed-{seed}.attempt{number}.json", trajectory)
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
) -> KubernetesTaskRuntime:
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
