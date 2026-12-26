from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path
from typing import Any

DEFAULT_MAX_TOKENS_PER_TURN = 8192

_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*?))?\}")


def _expand(value: Any) -> Any:
    if isinstance(value, str):
        expanded = _ENV_RE.sub(
            lambda match: os.environ.get(match.group(1), match.group(2) or ""),
            value,
        )
        return os.path.expanduser(os.path.expandvars(expanded))
    if isinstance(value, list):
        return [_expand(item) for item in value]
    if isinstance(value, dict):
        return {key: _expand(item) for key, item in value.items()}
    return value


@dataclass(frozen=True)
class ModelConfig:
    name: str
    base_url: str
    api_key_env: str = "OPENAI_API_KEY"
    temperature: float = 0.6
    max_tokens_per_turn: int | None = DEFAULT_MAX_TOKENS_PER_TURN
    timeout_sec: int = 7200
    max_retries: int = 5
    parallel_tool_calls: bool = True
    extra_body: dict[str, Any] = field(default_factory=dict)
    client: str = "openai"
    # Leaf-Local: Hugging Face tokenizer id (or tiktoken name) used to count
    # context tokens when the served model name is not one, e.g. an Ollama tag.
    tokenizer: str | None = None
    # Ollama client only. At most this many requests of the run in flight at
    # once (None: no cap); see frognano/harness/leaf/ollama_client.py.
    max_concurrent_requests: int | None = None
    # Ollama client only. Send a sampling seed: the run's seed plus the
    # episode's seed index, the same in every condition.
    send_seed: bool = False
    # Ollama client only. Hold model requests while the GPU is at or above
    # gpu_temp_pause_c, until it is down to gpu_temp_resume_c (default: 10 C
    # lower). None: no hold.
    gpu_temp_pause_c: int | None = None
    gpu_temp_resume_c: int | None = None
    # Ollama client only. After rest_every_min minutes of sending requests, no
    # request starts for rest_min minutes (a scheduled cool-down). None: none.
    rest_every_min: float | None = None
    rest_min: float | None = None
    # Ollama client only. A turn that spends all of max_tokens_per_turn thinking
    # (no text, no tool call) is asked once more with thinking off, instead of
    # ending the episode; see frognano/harness/leaf/ollama_client.py.
    retry_thinking_cutoff: bool = False
    max_thinking_cutoffs: int | None = None
    abort_thinking_loop: bool = False
    thinking_budget_chars: int | None = None
    # Ollama client only (v2). A generation Ollama aborts for repeating tokens
    # (HTTP 500 "token repeat limit reached") is kept as a turn cut while
    # thinking, not retried by the SDK and then ended as llm_query_error (which
    # the runner retries as a new attempt). Off keeps the earlier behaviour.
    repeat_abort_as_cut: bool = False

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "ModelConfig":
        name = str(value.get("name") or "").strip()
        base_url = str(value.get("base_url") or "").strip()
        if not name or not base_url:
            raise ValueError("model.name and model.base_url are required")
        max_tokens = value.get("max_tokens_per_turn", DEFAULT_MAX_TOKENS_PER_TURN)
        max_cutoffs = _positive_or_none(
            value.get("max_thinking_cutoffs"), "model.max_thinking_cutoffs"
        )
        budget_chars = _positive_or_none(
            value.get("thinking_budget_chars"), "model.thinking_budget_chars"
        )
        return cls(
            name=name,
            base_url=base_url.rstrip("/"),
            api_key_env=str(value.get("api_key_env") or "OPENAI_API_KEY"),
            temperature=float(value.get("temperature", 0.6)),
            max_tokens_per_turn=(
                None if max_tokens in (None, 0, "0") else int(max_tokens)
            ),
            timeout_sec=int(value.get("timeout_sec", 7200)),
            max_retries=int(value.get("max_retries", 5)),
            parallel_tool_calls=bool(value.get("parallel_tool_calls", True)),
            extra_body=dict(value.get("extra_body") or {}),
            client=_choice(value.get("client"), "openai", ("openai", "ollama")),
            tokenizer=_optional_string(value.get("tokenizer")),
            max_concurrent_requests=(
                None
                if value.get("max_concurrent_requests") in (None, 0, "0", "")
                else int(value["max_concurrent_requests"])
            ),
            send_seed=bool(value.get("send_seed", False)),
            gpu_temp_pause_c=_optional_int(value.get("gpu_temp_pause_c")),
            gpu_temp_resume_c=_optional_int(value.get("gpu_temp_resume_c")),
            rest_every_min=_optional_float(value.get("rest_every_min")),
            rest_min=_optional_float(value.get("rest_min")),
            retry_thinking_cutoff=_flag(value.get("retry_thinking_cutoff")),
            max_thinking_cutoffs=max_cutoffs,
            abort_thinking_loop=_flag(value.get("abort_thinking_loop")),
            thinking_budget_chars=budget_chars,
            repeat_abort_as_cut=_flag(value.get("repeat_abort_as_cut")),
        )


_LOOP_PHASES = (
    "start",
    "after_nav",
    "after_edit",
    "after_test_pass",
    "after_test_fail",
    "after_compile_error",
)
_LOOP_DETECTOR_KEYS = {
    "min_chars": int,
    "duplicate_lines": int,
    "ngram_unique_below": float,
    "backtrack_markers": int,
    "backtrack_min_chars": int,
}


@dataclass(frozen=True)
class LoopConfig:
    """Loop control (frognano/harness/leaf_unity/loop_control.py); off by default.

    thinking_policy "phase" plans every turn from what the model has just been
    shown: `phase_budget_chars` maps a phase to a thinking budget in characters
    (0: thinking off), `default_budget_chars` covers the other phases (empty:
    only max_tokens_per_turn). A budget or `detect_loops` needs `commit_on_cut`.
    With the policy on, model.thinking_budget_chars and model.abort_thinking_loop
    do not apply to planned turns; model.retry_thinking_cutoff still rescues a
    natural cut that was not committed. `commit_avoid_repeats` (needs
    commit_on_cut) asks a commit again when it repeats a call made since the
    project last changed.

    context_view "mask" elides old tool results in blocks (`obs_window`,
    `compact_every`); `past_reasoning` is as_served (P5), strip or keep_last.
    """

    thinking_policy: str = "off"
    phase_budget_chars: dict[str, int] = field(default_factory=dict)
    default_budget_chars: int | None = None
    commit_on_cut: bool = False
    commit_avoid_repeats: bool = False
    detect_loops: bool = False
    loop_detector: dict[str, float] = field(default_factory=dict)
    context_view: str = "off"
    obs_window: int = 5
    compact_every: int = 10
    past_reasoning: str = "as_served"
    keep_reasoning_turns: int = 1

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "LoopConfig":
        budgets: dict[str, int] = {}
        for phase, raw in dict(value.get("phase_budget_chars") or {}).items():
            if phase not in _LOOP_PHASES:
                raise ValueError(
                    f"loop.phase_budget_chars: unknown phase {phase!r}; "
                    f"known: {list(_LOOP_PHASES)}"
                )
            parsed = _optional_int(raw)
            if parsed is not None:
                if parsed < 0:
                    raise ValueError("loop.phase_budget_chars cannot be negative")
                budgets[phase] = parsed
        detector: dict[str, float] = {}
        for key, raw in dict(value.get("loop_detector") or {}).items():
            if key not in _LOOP_DETECTOR_KEYS:
                raise ValueError(f"loop.loop_detector: unknown setting {key!r}")
            if raw not in (None, ""):
                detector[key] = _LOOP_DETECTOR_KEYS[key](raw)
        config = cls(
            thinking_policy=_choice(
                value.get("thinking_policy"), "off", ("off", "phase")
            ),
            phase_budget_chars=budgets,
            default_budget_chars=_positive_or_none(
                value.get("default_budget_chars"), "loop.default_budget_chars"
            ),
            commit_on_cut=_flag(value.get("commit_on_cut", False)),
            commit_avoid_repeats=_flag(value.get("commit_avoid_repeats", False)),
            detect_loops=_flag(value.get("detect_loops", False)),
            loop_detector=detector,
            context_view=_choice(value.get("context_view"), "off", ("off", "mask")),
            obs_window=int(value.get("obs_window") or 5),
            compact_every=int(value.get("compact_every") or 10),
            past_reasoning=_choice(
                value.get("past_reasoning"),
                "as_served",
                ("as_served", "strip", "keep_last"),
            ),
            keep_reasoning_turns=int(value.get("keep_reasoning_turns", 1) or 0),
        )
        if config.thinking_policy == "phase":
            stops = (
                any(budgets.values())
                or config.default_budget_chars
                or config.detect_loops
            )
            if stops and not config.commit_on_cut:
                raise ValueError(
                    "loop: a thinking budget or detect_loops needs commit_on_cut, "
                    "or a stopped turn would end the episode"
                )
        if config.commit_avoid_repeats and not config.commit_on_cut:
            raise ValueError("loop.commit_avoid_repeats needs loop.commit_on_cut")
        if config.obs_window < 1 or config.compact_every < 1:
            raise ValueError("loop.obs_window and loop.compact_every must be positive")
        return config


@dataclass(frozen=True)
class KubernetesConfig:
    namespace: str = "default"
    context: str | None = None
    kubeconfig: str | None = None
    image_registry: str | None = None
    memory_limit: str | None = None
    pod_lifetime_sec: int | None = None
    service_account: str | None = None
    pull_secret: str | None = None
    pod_start_timeout_sec: int = 900
    keep_pods: bool = False
    labels: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "KubernetesConfig":
        config = cls(
            namespace=str(value.get("namespace") or "default"),
            context=value.get("context"),
            kubeconfig=value.get("kubeconfig"),
            image_registry=(
                str(value["image_registry"]).rstrip("/")
                if value.get("image_registry")
                else None
            ),
            memory_limit=_optional_string(value.get("memory_limit")),
            pod_lifetime_sec=(
                int(value["pod_lifetime_sec"])
                if value.get("pod_lifetime_sec") is not None
                else None
            ),
            service_account=value.get("service_account"),
            pull_secret=value.get("pull_secret"),
            pod_start_timeout_sec=int(value.get("pod_start_timeout_sec", 900)),
            keep_pods=bool(value.get("keep_pods", False)),
            labels={
                str(key): str(item)
                for key, item in dict(value.get("labels") or {}).items()
            },
        )
        if config.pod_lifetime_sec is not None and config.pod_lifetime_sec <= 0:
            raise ValueError("pod_lifetime_sec must be positive")
        return config


@dataclass(frozen=True)
class DockerConfig:
    binary: str = "docker"
    memory_limit: str | None = None
    start_timeout_sec: int = 900
    keep_containers: bool = False
    labels: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "DockerConfig":
        return cls(
            binary=str(value.get("binary") or "docker"),
            memory_limit=_optional_string(value.get("memory_limit")),
            start_timeout_sec=int(value.get("start_timeout_sec", 900)),
            keep_containers=bool(value.get("keep_containers", False)),
            labels={
                str(key): str(item)
                for key, item in dict(value.get("labels") or {}).items()
            },
        )


@dataclass(frozen=True)
class UnityConfig:
    """Leaf-Unity: a host Unity Editor reachable through MCP for Unity.

    The package and server are pinned to one release; change both together.
    """

    enabled: bool = False
    editor_path: str | None = None
    workspace_root: Path = Path("~/frognano-unity-workspaces")
    # An imported Library/ copied into each episode's project; saved from the
    # first episode if missing. `{project}` in the path is replaced by the
    # task's project name (its base project, or else its task set), so each
    # project gets its own seed: frognano/datasets/workspace.py.
    library_seed: Path | None = None
    package_url: str = (
        "https://github.com/CoplayDev/unity-mcp.git?path=/MCPForUnity#v10.3.0"
    )
    server_command: str = "uvx"
    server_args: tuple[str, ...] = (
        "--from",
        "mcpforunityserver==10.3.0",
        "mcp-for-unity",
    )
    open_scene: str | None = None
    start_timeout_sec: int = 300
    tool_timeout_sec: int = 120
    test_timeout_sec: int = 300
    keep_workspace: bool = False
    # Absolute paths deleted from the task container before the agent starts
    # (a test command baked into the image that this arm must not offer). The
    # verifier runs later in the same container, so list nothing it needs.
    container_remove: tuple[str, ...] = ()
    # Copy the episode's final Assets/ next to its trajectory, so the result
    # can be graded again later (for example by a real Unity Editor).
    keep_assets: bool = True
    # Structured feedback condition for run_tests: None (legacy/P5 output), or
    # one of F0, F1, F2, F3, F4 (PLAN.md, Experimental Design).
    feedback: str | None = None
    localize_top_k: int = 5
    # After an Edit of a file under Assets/, show the edited lines (or, when it
    # fails, where the file is closest to old_string). Off keeps the P5 output;
    # the same in every feedback condition (docs/reports/c1c2-edit-feedback-2026-12-10.md).
    edit_feedback: bool = False
    # When an Edit's old_string differs from exactly one place in the file only
    # in its indentation (one constant shift), apply it there with new_string
    # shifted the same way, and say so (R5, docs/reports/failure-analysis-
    # remedies-2026-12-12.md). Off keeps Leaf's refusal.
    edit_reindent: bool = False
    # Call run_tests once before the first turn and put its result, rendered in
    # the episode's feedback condition, under the task instruction (R1). Off
    # keeps the agent's first test run as its own choice.
    pretest: bool = False
    # v3 (2026-12-13, harness-improvement track): after a C# change naming a
    # serialized field, or manage_prefabs on a prefab, say where prefabs,
    # scenes and scene overrides set the values (value_notes.py); after three
    # failing test runs with most changes in one file, say so (fixation.py).
    value_notes: bool = False
    fixation_note: bool = False
    # v3 M2: manage_prefabs argument repair (prefab_fields.py): a component
    # given as target object, a missing prefab path, an unknown property.
    tool_repair: bool = False
    # v3 M4: a whole-file Read of a large Unity YAML asset that Leaf would
    # truncate returns an outline instead (read_outline.py).
    read_outline: bool = False
    # v3 M3b: after three project changes in a row without run_tests, say so
    # (fixation.py, UntestedChangeReminder).
    test_reminder: bool = False
    # v4 P2 (2026-12-14): repair hints for the manage_* errors the exam saw most,
    # which tool_repair does not match: a reference value Unity cannot convert,
    # an object manage_components cannot find in the open scene (it lives in a
    # prefab), a component or object path given as a type, a component missing
    # on the target, a call that fails argument validation (error_hints.py).
    # Separate from tool_repair so that the exam's A2 settings keep their meaning.
    error_hints: bool = False
    # v4 P1/P3/P4 (2026-12-14): under a failing test run, checks of the project
    # against itself (consistency.py): the exception's first project frame and the
    # empty fields on that line, the objects a failure names compared with their
    # peers, a named asset left out of its siblings' list, layer and tag names the
    # TagManager does not define, events nothing raises, dangling fileIDs. The
    # Unity-format frame also seeds F4.
    consistency: bool = False
    # v4 P4: Reads of Unity YAML show each GUID's asset file and each m_Layer's
    # name; Reads of C# flag a layer or tag name the TagManager does not define.
    read_annotations: bool = False
    # v5 (2026-12-14, after the v4 runs of both models; edit_guidance.py), each off by default:
    # an Edit of a prefab or scene whose old_string occurs in several places is answered with
    # what each place is (owner, component, whether it differs from its peers) and a ready Edit
    # for one place; a replace_all that would mostly change places agreeing with their peers is
    # refused once (sent again, it runs).
    yaml_edit_guard: bool = False
    # v5: a check finding about one field also gives the value to write (the peers' value, or
    # the only object of the field's C# type in the same file) as a ready Edit. Needs consistency.
    finding_fixes: bool = False
    # v5: the checks show an object's further differences only at 95 % agreement, skip a
    # prefab's own root when copies of the named object exist, and keep a code-peer finding
    # only when its class shares a word with the bug report. Needs consistency.
    strict_checks: bool = False
    # v5: a full test run that shows a failure not seen in earlier runs (the pretest included)
    # lists the agent's changes since the previous run.
    new_failure_note: bool = False
    # v5: a full test run where every visible test passes says so and asks to finish.
    pass_note: bool = False
    # 2026-12-20 (phase0/runs/nlp-localize-2026-12-20): F4's text processing fixed: methods
    # without an access modifier are indexed, "speed" is not stemmed to "spe", a float
    # Min == Max pair is not flagged as an empty range, and equal scores are ordered by node id.
    localize_text_fixes: bool = False
    # v6: up to four cards from the static audit (scripts/game_audit/static) under the first prompt.
    audit_cards: bool = False
    pretest_retry: bool = False
    # v6: files under Assets/ changed by a Bash call are recorded in the change log, and a mass
    # replace in one file is reported in that Bash call's result.
    track_shell_changes: bool = False
    # v6: a duplicate-collider / odd-component anomaly is not flagged when many name-stem peers
    # show the same pattern (F4 Likely locations).
    anomaly_peer_filter: bool = False
    # v61: on a full run where every visible test passes, after a failing full run of the same
    # mode, with at least two pre-existing files changed, the harness re-runs the tests with
    # changed files put back to their original text, cumulatively (at most 3, C# first, never the
    # last changed file), and says which edits the green run does not need.
    green_minimality: bool = False
    # v61: with green_minimality, the files found unneeded stay restored to their original text
    # (the note says so and the pass note says "finish now"); without it the harness only asks
    # the agent to undo them.
    green_minimality_revert: bool = False
    # v61: find_gameobjects / manage_components results drop, for an Animator only, runtime
    # fields that hold garbage memory (numbers over 1e30, NaN/Inf) and its runtime-state keys (bodyRotation,
    # bodyPosition, deltaPosition, deltaRotation, velocity, angularVelocity), so that two runs
    # with the same seed and prompt see the same text.
    strip_unstable_fields: bool = False
    # v61: with audit_cards, the cards are ordered by word overlap (IDF-weighted) with the pretest
    # failure text and the bug report before the (severity, detector) order; four cards, 600 chars.
    audit_rank: bool = False
    # v61-peer: a second collider of one type on one object that a script field points to
    # (Coin.m_SecondCollider2D) is not reported as a duplicate in F4's Likely locations.
    referenced_duplicate_filter: bool = False
    # v61-peer: a check that says a component is missing where its peers have one also shows
    # one peer's serialized values of that component (points, offset, size), to copy.
    peer_component_template: bool = False
    # v61-peer: on the first all-green full run, if an edit changed a number by more than 30 %,
    # the harness names values on the same object that are outliers for the project.
    compensation_note: bool = False
    # A note when the agent looks at or changes an asset no scene of the game uses, or adds an
    # input name the project does not declare (no_effect.py).
    no_effect_note: bool = False
    # A tool that finds nothing or too much says where the thing is, and a colour or field the
    # Editor tool refuses is sent again in the form it accepts (locate.py).
    locate_answers: bool = False
    # After a full test run that still fails, edits that changed no test result go back, and a
    # worse run after edits in several files is tried again without one of them (refuted_edits.py).
    undo_refuted: bool = False
    # An attempt that ends with failing visible tests is followed by one more, from the task's
    # original project, with an empty chat and another sampling seed, inside the same time limit
    # (fresh_attempt.py; the runner starts it).
    fresh_attempt: bool = False
    # v7: how many more attempts may follow the first (1 = the one second attempt of v6.3), and
    # the seconds of the time limit that each of them is charged for starting the Editor again.
    fresh_attempt_max: int = 1
    fresh_attempt_restart_sec: int = 0
    # v7: the time an attempt's model requests waited (queue at the shared server, temperature hold)
    # is not charged to the attempt budget, so the number of attempts does not depend on machine load.
    fresh_attempt_exclude_waits: bool = False
    # v7: the next attempt is told which places the given-up attempts changed without fixing the
    # visible tests (attempt_notes.py).
    attempt_notes: bool = False
    # v7: console entries and failing runs show where the game's own exceptions happened, and what
    # several null-reference lines have in common (console_frames.py).
    console_frames: bool = False
    # v7: an attempt ends ("stalled") when one call has given one result this many times in a
    # row; 0 = never (stall.py).
    repeat_cut: int = 0
    # v7: a Read of an asset, and an Edit that replaces the value, say where the code has a case of
    # its own for a -1 or 0 (special_values.py).
    special_values: bool = False
    # v7: which lines of the game's scripts ran during the visible tests (line_runs.py): shown on a Read
    # of a script and under a failing run.
    line_runs: bool = False
    # v7: a changed file without whose changes fewer visible tests fail goes back (harmful_edits.py).
    undo_harmful: bool = False
    # v7: no saved-value note for a field that only holds a reference to an asset, and what the harness put back is
    # not listed among the agent's own changes.
    clear_notes: bool = False
    # v7: after ten calls without a change or a test run, one line about the place still open (idle_note.py).
    idle_note: bool = False
    # v8-clean: reuse the running Unity Editor + container across fresh_attempt retries by restoring
    # Assets/ in place and refreshing, avoiding the ~150s cold restart (warm_reset.py).
    fresh_attempt_warm_reset: bool = False
    # v8-clean: intermediate undo_harmful probes run only the currently failing tests first before
    # confirming with a full-mode run.
    targeted_probes: bool = False
    # v8-clean: cap simultaneous [harness] notes per run_tests observation to the top-N highest
    # evidence-tier signals (0 = unlimited; note_budget.py).
    note_budget: int = 0
    # v8-clean: protect coupled multi-file edits from premature undo_refuted reversion and track a
    # best-state checkpoint (fewest failing tests seen so far).
    multi_file_safe: bool = False
    # v8-clean: replace reckless guess-prompting in idle_note and add a concise root-cause diff
    # verification gate on pass_note to cut test-gaming / fake fixes.
    semantic_diff_gate: bool = False
    # The words of one game that the matching may use (game_profile.py); "generic": none.
    game_profile: str = "redrunner"
    # Demo only (off by default): open the Unity Editor with a visible GUI window
    # instead of -batchmode -nographics so a live or replayed episode can be watched.
    gui: bool = False

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "UnityConfig":
        default = cls()
        seed = _optional_string(value.get("library_seed"))
        feedback_raw = _optional_string(value.get("feedback"))
        feedback = feedback_raw.upper() if feedback_raw else None
        if feedback is not None and feedback not in ("F0", "F1", "F2", "F3", "F4"):
            raise ValueError(
                f"unity.feedback must be one of F0..F4 or empty, got {feedback_raw!r}"
            )
        config = cls(
            enabled=bool(value.get("enabled", False)),
            editor_path=_optional_string(value.get("editor_path")),
            workspace_root=Path(
                str(value.get("workspace_root") or default.workspace_root)
            ),
            library_seed=Path(seed) if seed else None,
            package_url=str(value.get("package_url") or default.package_url),
            server_command=str(value.get("server_command") or default.server_command),
            server_args=tuple(
                str(item) for item in value.get("server_args") or default.server_args
            ),
            open_scene=_optional_string(value.get("open_scene")),
            start_timeout_sec=int(value.get("start_timeout_sec", 300)),
            tool_timeout_sec=int(value.get("tool_timeout_sec", 120)),
            test_timeout_sec=int(value.get("test_timeout_sec", 300)),
            keep_workspace=bool(value.get("keep_workspace", False)),
            container_remove=tuple(
                str(item) for item in value.get("container_remove") or ()
            ),
            keep_assets=bool(value.get("keep_assets", True)),
            feedback=feedback,
            localize_top_k=int(value.get("localize_top_k", default.localize_top_k)),
            edit_feedback=bool(value.get("edit_feedback", False)),
            edit_reindent=bool(value.get("edit_reindent", False)),
            pretest=bool(value.get("pretest", False)),
            value_notes=bool(value.get("value_notes", False)),
            fixation_note=bool(value.get("fixation_note", False)),
            tool_repair=bool(value.get("tool_repair", False)),
            read_outline=bool(value.get("read_outline", False)),
            test_reminder=bool(value.get("test_reminder", False)),
            error_hints=bool(value.get("error_hints", False)),
            consistency=bool(value.get("consistency", False)),
            read_annotations=bool(value.get("read_annotations", False)),
            yaml_edit_guard=bool(value.get("yaml_edit_guard", False)),
            finding_fixes=bool(value.get("finding_fixes", False)),
            strict_checks=bool(value.get("strict_checks", False)),
            new_failure_note=bool(value.get("new_failure_note", False)),
            pass_note=bool(value.get("pass_note", False)),
            localize_text_fixes=bool(value.get("localize_text_fixes", False)),
            audit_cards=bool(value.get("audit_cards", False)),
            pretest_retry=bool(value.get("pretest_retry", False)),
            track_shell_changes=bool(value.get("track_shell_changes", False)),
            anomaly_peer_filter=bool(value.get("anomaly_peer_filter", False)),
            green_minimality=bool(value.get("green_minimality", False)),
            green_minimality_revert=bool(value.get("green_minimality_revert", False)),
            strip_unstable_fields=bool(value.get("strip_unstable_fields", False)),
            audit_rank=bool(value.get("audit_rank", False)),
            referenced_duplicate_filter=bool(value.get("referenced_duplicate_filter", False)),
            peer_component_template=bool(value.get("peer_component_template", False)),
            compensation_note=bool(value.get("compensation_note", False)),
            no_effect_note=bool(value.get("no_effect_note", False)),
            locate_answers=bool(value.get("locate_answers", False)),
            undo_refuted=bool(value.get("undo_refuted", False)),
            fresh_attempt=bool(value.get("fresh_attempt", False)),
            fresh_attempt_max=min(5, max(1, int(value.get("fresh_attempt_max") or 1))),
            fresh_attempt_restart_sec=max(0, int(value.get("fresh_attempt_restart_sec") or 0)),
            fresh_attempt_exclude_waits=bool(value.get("fresh_attempt_exclude_waits", False)),
            attempt_notes=bool(value.get("attempt_notes", False)),
            console_frames=bool(value.get("console_frames", False)),
            repeat_cut=max(0, int(value.get("repeat_cut") or 0)),
            special_values=bool(value.get("special_values", False)),
            line_runs=bool(value.get("line_runs", False)),
            undo_harmful=bool(value.get("undo_harmful", False)),
            clear_notes=bool(value.get("clear_notes", False)),
            idle_note=bool(value.get("idle_note", False)),
            fresh_attempt_warm_reset=bool(value.get("fresh_attempt_warm_reset", False)),
            targeted_probes=bool(value.get("targeted_probes", False)),
            note_budget=max(0, int(value.get("note_budget") or 0)),
            multi_file_safe=bool(value.get("multi_file_safe", False)),
            semantic_diff_gate=bool(value.get("semantic_diff_gate", False)),
            game_profile=str(value.get("game_profile") or "redrunner"),
            gui=_flag(value.get("gui", False)),
        )
        for name in (
            "start_timeout_sec",
            "tool_timeout_sec",
            "test_timeout_sec",
            "localize_top_k",
        ):
            if getattr(config, name) <= 0:
                raise ValueError(f"unity.{name} must be positive")
        for path in config.container_remove:
            if not path.startswith("/") or path.rstrip("/") == "":
                raise ValueError(
                    f"unity.container_remove needs absolute paths, got {path!r}"
                )
        return config


@dataclass(frozen=True)
class UnityGradingConfig:
    """Grade every episode with a Unity Editor in batchmode, after the run.

    When enabled, each episode's final Assets/ is kept beside its trajectory
    (trajectories/<task>/assets_seed-<n>/), and once every job has finished the
    hidden tests, EditMode and PlayMode, are run on it by the evaluator in
    frognano/unity/evaluator.py. The rows go to unity_grades.jsonl and the
    counts to summary.json; the verifier's reward in results.jsonl is kept as
    it is. Nothing the agent sees changes. Off by default.

    A task whose verifier is Unity (`[verifier] kind = "unity"`) is graded with
    these settings as soon as its episode ends, whether or not `enabled` is
    set, and that grade is its reward: frognano/unity/verifier.py.
    """

    enabled: bool = False
    workspace_root: Path = Path("~/frognano-unity-workspaces/eval")
    # The imported Library/ of the evaluator's project (not the one of the
    # Leaf-Unity Editor: that project also has the MCP package). Saved from the
    # first good grade if the folder does not exist yet. None: none is used.
    # `{project}` is replaced as in UnityConfig.library_seed.
    library_seed: Path | None = None
    editor_path: str | None = None
    # Seconds per hidden test assembly.
    timeout_sec: int = 300
    # baseline.json from `scripts/unity_grade.py oracle`. None: grade each
    # task's reference solution once, cached in <output_dir>/unity_baseline.json.
    baseline: Path | None = None
    # Unity grades that may run at once in a process (one Editor each), for a
    # task whose verifier is Unity: episodes that end together are graded
    # together. 3 Editors at once gave the same results as one at a time in
    # the P3 gate (2026-12-05).
    workers: int = 1

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "UnityGradingConfig":
        default = cls()
        seed = _optional_string(value.get("library_seed"))
        baseline = _optional_string(value.get("baseline"))
        config = cls(
            enabled=bool(value.get("enabled", False)),
            workspace_root=Path(
                str(value.get("workspace_root") or default.workspace_root)
            ),
            library_seed=Path(seed) if seed else None,
            editor_path=_optional_string(value.get("editor_path")),
            timeout_sec=int(value.get("timeout_sec", default.timeout_sec)),
            baseline=Path(baseline) if baseline else None,
            workers=int(value.get("workers", default.workers)),
        )
        if config.timeout_sec <= 0:
            raise ValueError("unity_grading.timeout_sec must be positive")
        if config.workers <= 0:
            raise ValueError("unity_grading.workers must be positive")
        return config


@dataclass(frozen=True)
class ContextManagementConfig:
    """Multi-turn context management (observation masking + reasoning pruning)."""

    enabled: bool = False
    mask_window_turns: int = 4
    min_mask_chars: int = 300
    prune_old_reasoning: bool = True
    pin_latest_test: bool = True
    inject_working_memory: bool = True

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "ContextManagementConfig":
        default = cls()
        config = cls(
            enabled=_flag(value.get("enabled", default.enabled)),
            mask_window_turns=int(
                value.get("mask_window_turns") or default.mask_window_turns
            ),
            min_mask_chars=int(
                value.get("min_mask_chars")
                if value.get("min_mask_chars") not in (None, "")
                else default.min_mask_chars
            ),
            prune_old_reasoning=_flag(
                value.get("prune_old_reasoning", default.prune_old_reasoning)
            ),
            pin_latest_test=_flag(
                value.get("pin_latest_test", default.pin_latest_test)
            ),
            inject_working_memory=_flag(
                value.get("inject_working_memory", default.inject_working_memory)
            ),
        )
        if config.mask_window_turns <= 0:
            raise ValueError("context_management.mask_window_turns must be positive")
        if config.min_mask_chars < 0:
            raise ValueError("context_management.min_mask_chars cannot be negative")
        return config


@dataclass(frozen=True)
class LoopGuardConfig:
    """Inter-turn action/tool-call loop detector."""

    enabled: bool = False
    repeat_threshold: int = 2
    stuck_test_threshold: int = 3

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "LoopGuardConfig":
        default = cls()
        config = cls(
            enabled=_flag(value.get("enabled", default.enabled)),
            repeat_threshold=int(
                value.get("repeat_threshold") or default.repeat_threshold
            ),
            stuck_test_threshold=int(
                value.get("stuck_test_threshold") or default.stuck_test_threshold
            ),
        )
        if config.repeat_threshold < 2:
            raise ValueError("loop_guard.repeat_threshold must be at least 2")
        if config.stuck_test_threshold < 2:
            raise ValueError("loop_guard.stuck_test_threshold must be at least 2")
        return config


@dataclass(frozen=True)
class WandbConfig:
    entity: str
    project: str
    base_url: str = "https://api.wandb.ai"
    api_key_env: str = "WANDB_API_KEY"
    name: str | None = None
    group: str | None = None
    run_id: str | None = None
    tags: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "WandbConfig":
        entity = str(value.get("entity") or "").strip()
        project = str(value.get("project") or "").strip()
        if not entity or not project:
            raise ValueError("wandb.entity and wandb.project are required")
        return cls(
            entity=entity,
            project=project,
            base_url=str(value.get("base_url") or "https://api.wandb.ai").rstrip("/"),
            api_key_env=str(value.get("api_key_env") or "WANDB_API_KEY"),
            name=_optional_string(value.get("name")),
            group=_optional_string(value.get("group")),
            run_id=_optional_string(value.get("run_id")),
            tags=tuple(str(tag) for tag in value.get("tags") or ()),
        )


@dataclass(frozen=True)
class EvalConfig:
    dataset: str
    output_dir: Path
    model: ModelConfig
    kubernetes: KubernetesConfig
    image_digest_lock: Path | None = None
    task_ids: tuple[str, ...] = ()
    num_tasks: int | None = None
    seed: int = 42
    seeds_per_task: int = 1
    max_workers: int = 1
    max_workers_per_seed: int | None = None
    max_attempts: int = 2
    max_steps: int = 100
    max_context_tokens: int = 65536
    max_total_time_sec: int | None = None
    resume: bool = True
    resume_retry_error_contains: str | None = None
    cache_dir: Path = Path("~/.cache/frognano/harbor").expanduser()
    wandb: WandbConfig | None = None
    runtime: str = "kubernetes"
    docker: DockerConfig = field(default_factory=DockerConfig)
    # Leaf-Unity (both off by default, which leaves upstream Leaf untouched).
    # turns_left is separate from the Unity tools so each can be ablated alone.
    unity: UnityConfig = field(default_factory=UnityConfig)
    turns_left: bool = False
    # Outer verifier, also off by default; it changes nothing the agent sees.
    unity_grading: UnityGradingConfig = field(default_factory=UnityGradingConfig)
    context_management: ContextManagementConfig = field(
        default_factory=ContextManagementConfig
    )
    loop_guard: LoopGuardConfig = field(default_factory=LoopGuardConfig)
    # Loop control (thinking plans, context view); off by default.
    loop: LoopConfig = field(default_factory=LoopConfig)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "EvalConfig":
        dataset = str(value.get("dataset") or "").strip()
        if not dataset:
            raise ValueError("dataset is required")
        num_tasks = value.get("num_tasks")
        max_workers_per_seed = value.get("max_workers_per_seed")
        max_total_time = value.get("max_total_time_sec")
        resume_retry_error_contains = value.get("resume_retry_error_contains")
        if resume_retry_error_contains is not None and (
            not isinstance(resume_retry_error_contains, str)
            or not resume_retry_error_contains.strip()
        ):
            raise ValueError("resume_retry_error_contains must be a non-empty string")
        wandb = value.get("wandb")
        config = cls(
            dataset=dataset,
            output_dir=Path(str(value.get("output_dir") or "eval-results")),
            model=ModelConfig.from_dict(dict(value.get("model") or {})),
            kubernetes=KubernetesConfig.from_dict(dict(value.get("kubernetes") or {})),
            image_digest_lock=(
                _resolve_image_digest_lock(str(value["image_digest_lock"]))
                if value.get("image_digest_lock")
                else None
            ),
            task_ids=tuple(str(item) for item in value.get("task_ids") or ()),
            num_tasks=None if num_tasks is None else int(num_tasks),
            seed=int(value.get("seed", 42)),
            seeds_per_task=int(value.get("seeds_per_task", 1)),
            max_workers=int(value.get("max_workers", 1)),
            max_workers_per_seed=(
                None if max_workers_per_seed is None else int(max_workers_per_seed)
            ),
            max_attempts=int(value.get("max_attempts", 2)),
            max_steps=int(value.get("max_steps", 100)),
            max_context_tokens=int(value.get("max_context_tokens", 65536)),
            max_total_time_sec=(
                None if max_total_time is None else int(max_total_time)
            ),
            resume=bool(value.get("resume", True)),
            resume_retry_error_contains=resume_retry_error_contains,
            cache_dir=Path(str(value.get("cache_dir") or "~/.cache/frognano/harbor")),
            wandb=(
                WandbConfig.from_dict(dict(wandb)) if isinstance(wandb, dict) else None
            ),
            runtime=_choice(
                value.get("runtime"), "kubernetes", ("kubernetes", "docker", "local")
            ),
            docker=DockerConfig.from_dict(dict(value.get("docker") or {})),
            unity=UnityConfig.from_dict(dict(value.get("unity") or {})),
            turns_left=bool(value.get("turns_left", False)),
            unity_grading=UnityGradingConfig.from_dict(
                dict(value.get("unity_grading") or {})
            ),
            context_management=ContextManagementConfig.from_dict(
                dict(value.get("context_management") or {})
            ),
            loop_guard=LoopGuardConfig.from_dict(
                dict(value.get("loop_guard") or {})
            ),
            loop=LoopConfig.from_dict(dict(value.get("loop") or {})),
        )
        if config.unity.enabled and config.runtime not in ("docker", "local"):
            raise ValueError("unity.enabled requires runtime: docker or local")
        # Several Leaf-Unity episodes may run at once. The first try (check of
        # 2026-12-07, phase0/runs/parallel-2026-12-07) reached the wrong Editor:
        # both bridges started on port 6400. Each Editor now has its own port
        # and status folder, and a session checks that its MCP server reaches
        # its own project (frognano/unity/session.py).
        if (
            config.unity_grading.enabled
            and config.unity.enabled
            and not config.unity.keep_assets
        ):
            # With the Editor attached, the session's snapshot is what is kept.
            raise ValueError(
                "unity_grading.enabled with unity.enabled needs unity.keep_assets"
            )
        for name in (
            "seeds_per_task",
            "max_workers",
            "max_attempts",
            "max_steps",
        ):
            if getattr(config, name) <= 0:
                raise ValueError(f"{name} must be positive")
        if config.max_workers_per_seed is not None:
            if config.max_workers_per_seed <= 0:
                raise ValueError("max_workers_per_seed must be positive")
            if config.max_workers_per_seed * config.seeds_per_task > config.max_workers:
                raise ValueError(
                    "max_workers must be at least "
                    "max_workers_per_seed * seeds_per_task"
                )
        if config.num_tasks is not None and config.num_tasks < 0:
            raise ValueError("num_tasks cannot be negative")
        if (
            config.max_total_time_sec is not None
            and not 60 <= config.max_total_time_sec <= 10800
        ):
            raise ValueError("max_total_time_sec must be between 60 and 10800")
        if config.resume_retry_error_contains is not None and not config.resume:
            raise ValueError("resume_retry_error_contains requires resume: true")
        return config


def _choice(value: Any, default: str, allowed: tuple[str, ...]) -> str:
    text = str(value or default).strip().lower()
    if text not in allowed:
        raise ValueError(f"expected one of {allowed}, got {value!r}")
    return text


def _optional_string(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None


def _optional_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    return int(value)


def _positive_or_none(value: Any, field_name: str) -> int | None:
    if value in (None, "", 0, "0"):
        return None
    parsed = int(value)
    if parsed <= 0:
        raise ValueError(f"{field_name} must be positive when set")
    return parsed


def _flag(value: Any) -> bool:
    """A boolean that may come from an environment variable (a string)."""
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("", "0", "false", "no", "off"):
            return False
        if text in ("1", "true", "yes", "on"):
            return True
        raise ValueError(f"not a boolean: {value!r}")
    return bool(value)


def _optional_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    return float(value)


def _resolve_image_digest_lock(value: str) -> Path:
    path = Path(value)
    if path.is_file() or path.is_absolute() or path.parent != Path(".") or path.suffix:
        return path
    packaged = files("frognano.configs.eval.image_locks").joinpath(f"{value}.json")
    return Path(str(packaged)) if packaged.is_file() else path


def load_config(path: str | Path) -> EvalConfig:
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError("PyYAML is required; install FrogNano") from exc
    raw = yaml.safe_load(_read_config(path))
    if not isinstance(raw, dict):
        raise ValueError("evaluation config must be a YAML object")
    return EvalConfig.from_dict(_expand(raw))


def _read_config(path: str | Path) -> str:
    candidate = Path(path)
    if candidate.is_file():
        return candidate.read_text(encoding="utf-8")
    name = str(path)
    if candidate.name == name:
        filename = name if name.endswith(".yaml") else f"{name}.yaml"
        packaged = files("frognano.configs.eval").joinpath(filename)
        if packaged.is_file():
            return packaged.read_text(encoding="utf-8")
    raise FileNotFoundError(f"evaluation config does not exist: {path}")
