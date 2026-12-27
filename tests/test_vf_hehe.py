"""Unit tests for vf-hehe (curated unification of V7 + v8-clean + v8-final + vf8-vf12 bugfixes)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from frognano.config import UnityConfig, load_config
from frognano.harness.leaf_unity import attempt_notes, consistency, warm_start
from frognano.harness.leaf_unity.act_gate import ActGate
from frognano.harness.leaf_unity.context_view import ContextView
from frognano.harness.leaf_unity.harmful_edits import HarmfulEdits
from frognano.harness.leaf_unity.idle_note import IdleWatch
from frognano.harness.leaf_unity.note_budget import NoteBudget
from frognano.harness.leaf_unity.refuted_edits import RefutedEdits, now_lines
from frognano.harness.leaf_unity.spacing import respaced
from frognano.harness.leaf_unity.state_block import StateTracker, status_now
from frognano.harness.leaf_unity.toolbox import _editor_idle


REPO = Path(__file__).resolve().parents[1]


def test_vf_hehe_config_loads_and_preserves_v7_defaults() -> None:
    vf = load_config(REPO / "configs" / "vf-hehe.yaml")
    v7 = load_config(REPO / "configs" / "v7-heldout.yaml")

    assert vf.runtime == "docker"
    assert vf.max_steps == 50
    assert vf.model.max_tokens_per_turn == 8192
    assert vf.loop.context_view == "mask"
    assert vf.loop.obs_window == 5
    assert vf.loop.mask_from_tokens == 60000
    assert vf.loop.past_reasoning == "as_served"
    assert vf.loop.thinking_policy == "phase"

    # All vf-hehe flags enabled in vf-hehe.yaml
    assert vf.unity.note_budget == 3
    assert vf.unity.state_block is True
    assert vf.unity.edit_respace is True
    assert vf.unity.no_op_edit_guard is True
    assert vf.unity.targeted_probes is False
    assert vf.unity.harm_newest_first is True
    assert vf.unity.undo_shows_lines is True
    assert vf.unity.neutral_undo_note is True
    assert vf.unity.peers_override_only is True
    assert vf.unity.calm_idle_note is False
    assert vf.unity.idle_by_turns is True
    assert vf.unity.act_gate_tokens == 50000
    assert vf.unity.confirm_targeted is False
    assert vf.unity.untested_notes is True
    assert vf.unity.count_waits_once is True
    assert vf.unity.defer_given_up_grade is True
    assert vf.unity.grade_given_up is True
    assert vf.unity.fresh_attempt_warm is True
    assert vf.unity.fresh_attempt_max == 5
    assert vf.unity.real_editor_state is True

    # V7 config stays 100% unchanged (all new flags off by default)
    assert v7.unity.note_budget == 0
    assert v7.unity.state_block is False
    assert v7.unity.edit_respace is False
    assert v7.unity.no_op_edit_guard is False
    assert v7.unity.targeted_probes is False
    assert v7.unity.harm_newest_first is False
    assert v7.unity.undo_shows_lines is False
    assert v7.unity.neutral_undo_note is False
    assert v7.unity.peers_override_only is False
    assert v7.unity.calm_idle_note is False
    assert v7.unity.idle_by_turns is False
    assert v7.unity.act_gate_tokens == 0
    assert v7.unity.confirm_targeted is False
    assert v7.unity.untested_notes is False
    assert v7.loop.mask_from_tokens == 0
    assert v7.unity.count_waits_once is False
    assert v7.unity.defer_given_up_grade is False
    assert v7.unity.grade_given_up is False
    assert v7.unity.fresh_attempt_warm is False
    assert v7.unity.real_editor_state is False
    assert v7.loop.context_view == "off"


def test_fresh_attempt_max_is_bounded() -> None:
    cfg = UnityConfig.from_dict({"fresh_attempt_max": 5})
    assert cfg.fresh_attempt_max == 5
    capped = UnityConfig.from_dict({"fresh_attempt_max": 99})
    assert capped.fresh_attempt_max == 5


def test_note_budget_keeps_highest_tiers_in_order() -> None:
    nb = NoteBudget(max_notes=2)
    out = nb.select([
        ("consistency", "advisory note"),
        ("line_runs", "exec note"),
        ("undo_harmful", "hard note 1"),
        ("console_frames", "hard note 2"),
    ])
    assert out == ["hard note 1", "hard note 2"]
    assert nb.stats["kept"] == 2
    assert nb.stats["dropped"] == 2
    assert nb.stats["dropped_sources"] == {"consistency": 1, "line_runs": 1}


def test_state_tracker_diff_and_stale_read(tmp_path: Path) -> None:
    cs = tmp_path / "Assets" / "Scripts" / "Player.cs"
    cs.parent.mkdir(parents=True)
    cs.write_text("line1\nint speed = 5;\nline3\n", encoding="utf-8")

    tracker = StateTracker(tmp_path)
    tracker.snapshot()
    assert tracker.render() == ""

    tracker.mark_read("/app/Assets/Scripts/Player.cs")
    cs.write_text("line1\nint speed = 10;\nline3\n", encoding="utf-8")
    tracker.mark_edited("/app/Assets/Scripts/Player.cs")

    block = tracker.render(test_status="not run on these files yet")
    assert "[state] Project state vs original:" in block
    assert "Assets/Scripts/Player.cs (line 2)" in block
    assert "Changed since you last read them: Assets/Scripts/Player.cs" in block
    assert tracker.edit_order == ["Assets/Scripts/Player.cs"]

    # After re-reading, stale warning clears while modified line stays
    tracker.mark_read("Assets/Scripts/Player.cs")
    block2 = tracker.render(test_status="PlayMode tests: 13/14 passed")
    assert "Changed since you last read them" not in block2
    assert "Assets/Scripts/Player.cs (line 2)" in block2


def test_spacing_respaced_handles_indent_mismatch() -> None:
    text = "class A {\n\t\tvoid Run() {\n\t\t\tx = 1;\n\t\t}\n}\n"
    old = "void Run() {\n  x = 1;\n}"
    new = "void Run() {\n  x = 2;\n}"
    found = respaced(text, old, new)
    assert found is not None
    exact, reindented_new, span = found
    assert exact == "\t\tvoid Run() {\n\t\t\tx = 1;\n\t\t}"
    assert "\t\t\tx = 2;" in reindented_new
    assert span == (2, 4)


def test_harmful_edits_newest_first_targeted_and_neutral_shows_lines(tmp_path: Path) -> None:
    prefab = tmp_path / "Assets" / "Prefabs" / "Enemy.prefab"
    cs = tmp_path / "Assets" / "Scripts" / "Sim.cs"
    prefab.parent.mkdir(parents=True)
    cs.parent.mkdir(parents=True)
    prefab.write_text("attackCooldown: 0\n", encoding="utf-8")
    cs.write_text("int dmg = 1;\n", encoding="utf-8")

    probed_order: list[tuple[str, list[str] | None]] = []

    def fake_probe(mode: str, stop_at: float, test_names: list[str] | None = None) -> list[tuple[str, str]]:
        # When Sim.cs is reverted back to original ("int dmg = 1;"), only 1 test fails instead of 2!
        current_cs = cs.read_text(encoding="utf-8")
        probed_order.append((current_cs.strip(), test_names))
        if "dmg = 1" in current_cs:
            return [("TestA", "still fails")]
        return [("TestA", "still fails"), ("TestB", "broken by Sim.cs")]

    harm = HarmfulEdits(
        tmp_path,
        fake_probe,
        lambda *a, **kw: None,
        targeted=True,
        newest_first=True,
        show_lines=True,
        neutral=True,
    )
    # Initial baseline run: 1 failure
    assert harm.after_run("EditMode", [("TestA", "initial")]) == ""

    # Agent edits Enemy.prefab first (good), then Sim.cs second (bad -> 2 failures)
    prefab.write_text("attackCooldown: 1\n", encoding="utf-8")
    cs.write_text("int dmg = 999;\n", encoding="utf-8")
    harm.edit_order = lambda: ["Assets/Prefabs/Enemy.prefab", "Assets/Scripts/Sim.cs"]

    msg = harm.after_run("EditMode", [("TestA", "still fails"), ("TestB", "broken by Sim.cs")], turns_left=10)
    # Must probe Sim.cs FIRST (newest_first), keep Enemy.prefab intact!
    assert prefab.read_text(encoding="utf-8") == "attackCooldown: 1\n"
    assert cs.read_text(encoding="utf-8") == "int dmg = 1;\n"
    assert "Assets/Scripts/Sim.cs" in msg
    assert "part of the fix" not in msg  # neutral wording
    assert "1. int dmg = 1;" in msg  # undo_shows_lines
    # Targeted probe ran first with failing test names, then full mode probe
    assert probed_order[0][1] == ["TestA", "TestB"]
    assert probed_order[1][1] is None


def test_refuted_edits_neutral_and_shows_lines(tmp_path: Path) -> None:
    cs = tmp_path / "Assets" / "Scripts" / "Health.cs"
    cs.parent.mkdir(parents=True)
    cs.write_text("a = 1;\nb = 2;\n", encoding="utf-8")

    ref = RefutedEdits(tmp_path, lambda *a: False, lambda *a, **kw: None)
    ref.show_lines = True
    ref.neutral = True
    assert ref.after_run("EditMode", [("T1", "Violated: x")]) == ""

    cs.write_text("a = 9;\nb = 2;\n", encoding="utf-8")
    msg = ref.after_run("EditMode", [("T1", "Violated: x")], turns_left=10)
    assert cs.read_text(encoding="utf-8") == "a = 1;\nb = 2;\n"
    assert "Do not make the same change again" not in msg
    assert "The place may still be right with a different value" in msg
    assert "1. a = 1;" in msg


def test_real_editor_state_rejects_empty_snapshot() -> None:
    empty_ready = {"advice": {"ready_for_tools": True}}
    assert _editor_idle(empty_ready, strict=False) is True
    assert _editor_idle(empty_ready, strict=True) is False

    real_ready = {
        "advice": {"ready_for_tools": True},
        "editor": {"play_mode": {"is_playing": False, "is_changing": False}},
        "compilation": {"is_compiling": False, "is_domain_reload_pending": False},
        "tests": {"is_running": False},
    }
    assert _editor_idle(real_ready, strict=True) is True


def test_calm_idle_note() -> None:
    watch = IdleWatch(lambda: None, calm=True)
    note = None
    for _ in range(10):
        note = watch.record("Read", {"file_path": "a.cs"}, "content")
    assert note is not None
    assert "root-cause hypothesis" in note
    assert "wrong guess" not in note


def test_peers_override_only_skips_non_override_start(tmp_path: Path) -> None:
    scripts_dir = tmp_path / "Assets" / "Scripts"
    scripts_dir.mkdir(parents=True)
    for idx, body in enumerate(["Init();", "Init();", "Init();", "Other();"]):
        (scripts_dir / f"S{idx}.cs").write_text(
            f"public class S{idx} : BaseScreen {{\n  void Start() {{ {body} }}\n}}\n",
            encoding="utf-8",
        )
    model = consistency.ProjectModel(tmp_path)
    all_findings = consistency._override_peers(model, overrides_only=False)
    override_only = consistency._override_peers(model, overrides_only=True)
    assert len(all_findings) == 1
    assert len(override_only) == 0


def test_warm_start_restores_modified_and_deletes_created(tmp_path: Path) -> None:
    src = tmp_path / "src"
    proj = tmp_path / "proj"
    for base in (src, proj):
        (base / "Assets" / "Scripts").mkdir(parents=True)
        (base / "Assets" / "Scripts" / "A.cs").write_text("orig\n", encoding="utf-8")
        (base / "ProjectSettings").mkdir(parents=True)
        (base / "ProjectSettings" / "ProjectVersion.txt").write_text("2022.3\n", encoding="utf-8")

    start = warm_start.StartState.take(proj, src)
    (proj / "Assets" / "Scripts" / "A.cs").write_text("changed\n", encoding="utf-8")
    (proj / "Assets" / "Scripts" / "Extra.cs").write_text("junk\n", encoding="utf-8")

    count, had_script = start.restore(sleep=lambda _: None)
    assert count == 2
    assert had_script is True
    assert (proj / "Assets" / "Scripts" / "A.cs").read_text(encoding="utf-8") == "orig\n"
    assert not (proj / "Assets" / "Scripts" / "Extra.cs").exists()


def test_noop_edit_guard_blocks_identical_edit() -> None:
    from frognano.harness.leaf_unity.environment import ExtendedLeafEnvironment

    class _FakeRuntime:
        task = {"repo_path": "/app", "instruction": "fix"}

        def copy_to_container(self, *a: Any, **kw: Any) -> None:
            return None

        def run(self, *a: Any, **kw: Any) -> tuple[str, int]:
            raise AssertionError("no-op Edit should never reach runtime.run")

    env = ExtendedLeafEnvironment(_FakeRuntime(), no_op_edit_guard=True)
    out = env.execute(
        "Edit",
        {"file_path": "/app/Assets/Scripts/A.cs", "old_string": "x = 1;", "new_string": "x = 1;"},
    )
    assert "no-op Edit refused" in out
    assert env.noop_edits_refused == 1


# --- vf-hehe -------------------------------------------------------------------------------------


def _matrix():
    import importlib.util
    import sys

    sys.path.insert(0, str(REPO / "scripts"))
    spec = importlib.util.spec_from_file_location("run_matrix_hehe", REPO / "scripts" / "run_matrix.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _plan(monkeypatch, tmp_path: Path, config: str, *extra: str) -> dict[str, Any]:
    import json

    monkeypatch.setattr(
        "sys.argv",
        ["run_matrix.py", "--config", str(REPO / "configs" / config), "--out", str(tmp_path), "--models", "qwen3.5-4b"]
        + ["--conditions", "F4", "--dry-run", *extra],
    )
    out: list[str] = []
    monkeypatch.setattr("builtins.print", lambda *a, **k: out.append(" ".join(map(str, a))))
    _matrix().main()
    text = "\n".join(out)
    return json.loads(text[text.index("{") : text.rindex("}") + 1])


def test_the_command_keeps_both_the_context_cut_and_the_rescue(monkeypatch, tmp_path: Path) -> None:
    """From the command line to what the episodes get: vf-dung lost one or the other."""
    rescue = _matrix().loop_settings_for_arm("rescue", None)
    plan = _plan(monkeypatch, tmp_path, "vf-hehe.yaml")
    (cell,) = next(rows for rows in plan.values() if isinstance(rows, list) and rows and "loop" in rows[0])
    loop = cell["loop"]
    for name, value in rescue.items():
        if name not in ("context_view", "past_reasoning"):
            assert loop[name] == value, name
    assert (loop["context_view"], loop["mask_from_tokens"], loop["past_reasoning"]) == ("mask", 60000, "as_served")


def test_loop_arm_is_refused_when_it_would_replace_a_loop_section(monkeypatch, tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        _plan(monkeypatch, tmp_path, "vf-hehe.yaml", "--loop-arm", "rescue")
    monkeypatch.undo()
    _plan(monkeypatch, tmp_path, "v7-heldout.yaml", "--loop-arm", "rescue")  # v7 as before


def _history(turns: int, size: int, edits: tuple[int, ...] = ()) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": "s"}, {"role": "user", "content": "u" * 1000}]
    for n in range(turns):
        name, args = ("Edit", '{"file_path": "a.cs"}') if n in edits else ("Read", '{"file_path": "f%d.cs"}' % n)
        messages.append(
            {
                "role": "assistant",
                "content": "",
                "reasoning_content": f"thought {n} " + "t" * 500,
                "tool_calls": [{"id": f"c{n}", "function": {"name": name, "arguments": args}}],
            }
        )
        result = "Edited a.cs (1 replacement)." if n in edits else f"result {n} " + "r" * size
        messages.append({"role": "tool", "tool_call_id": f"c{n}", "content": result})
    return messages


def _starts(messages: list[dict[str, Any]]) -> list[int]:
    return [i for i, m in enumerate(messages) if m["role"] == "assistant"] + [len(messages)]


def test_context_is_untouched_below_the_size_and_cut_in_few_steps_above_it() -> None:
    view = ContextView(past_reasoning="with_results", mask_from_tokens=60000)
    short = _history(40, 1000)
    assert view.build(short) == short

    long = _history(40, 14000, edits=(2,))  # about 5,000 tokens a turn
    before, moves, last = None, 0, 0
    for end in _starts(long):
        sent, stats = view.build_with_stats(long[:end])
        assert stats.sent_chars / 2.8 <= 60000
        if stats.boundary != last:
            moves, last = moves + 1, stats.boundary
        elif before is not None:
            assert sent[: len(before)] == before  # the server can reuse what it has read
        before = sent
    assert 2 <= moves <= 8
    sent = view.build(long)
    kept = [i for i, m in enumerate(long) if m["role"] == "assistant"][last]
    assert "elided" in sent[3]["content"] and "reasoning_content" not in sent[2]
    assert sent[7]["content"].startswith("Edited")  # what changed the project stays
    assert sent[kept] == long[kept] and sent[-1] == long[-1]


def test_one_turn_above_the_size_is_still_sent() -> None:
    view = ContextView(past_reasoning="with_results", mask_from_tokens=1000)
    messages = _history(6, 20000)
    sent, stats = view.build_with_stats(messages)
    assert stats.boundary == 5 and sent[-1] == messages[-1]


def test_act_gate_pauses_reading_until_the_game_has_changed() -> None:
    state = {"turn": 1, "tokens": 10_000, "differs": False}
    gate = ActGate(
        50_000, prompt_tokens=lambda: state["tokens"], turn=lambda: state["turn"], differs=lambda: state["differs"]
    )
    edit = {"file_path": "a.cs"}
    assert gate.refuse("Read", {}) is None
    state.update(turn=9, tokens=51_000)
    said = gate.refuse("Read", {})
    assert "not a tool error" in said and "Bash that writes the file" in said and "opens" not in said and len(said) < 260
    assert gate.refuse("Bash", {"command": "grep -n x a.cs"}) == said
    assert gate.refuse("manage_prefabs", {"action": "get_info"}) == said
    for name, arguments in (("run_tests", {}), ("Edit", edit), ("manage_prefabs", {"action": "modify_contents"})):
        assert gate.refuse(name, arguments) is None
    for refused in (
        "ValueError: old_string was not found\nThe most similar lines",
        "ERROR: old_string matched 2 places in a.cs",
        "FileNotFoundError: [Errno 2] No such file",
        "Error: no-op Edit refused because old_string and new_string are identical.",
    ):
        assert gate.after("Edit", edit, refused) == refused
    gate.after("manage_components", {"action": "set_property"}, "ERROR: Some properties failed to set")
    state.update(turn=10, tokens=40_000)  # the context may have been cut meanwhile: still paused
    assert gate.refuse("Read", {}) == said
    script = {"command": "python3 -c \"open('/tmp/x','w').write(open('a.cs').read())\"; cat /tmp/x"}
    assert gate.refuse("Bash", script) is None
    held = gate.after("Bash", script, "the whole file")
    assert "the whole file" not in held and "no file of the game has changed" in held
    state.update(turn=12, differs=True)
    assert gate.after("Bash", script, "done") == "done"  # this one wrote the game's file
    assert gate.refuse("Read", {}) is None
    assert gate.stats["changed_after"] == 3 and gate.stats["withheld"] == 1


def test_act_gate_opens_after_six_turns_and_never_shuts_after_a_change() -> None:
    state = {"turn": 1}
    gate = ActGate(50_000, prompt_tokens=lambda: 60_000, turn=lambda: state["turn"])
    paused = []
    for turn in range(1, 12):
        state["turn"] = turn
        paused += [turn] * bool(gate.refuse("Read", {}))
    assert paused == [1, 2, 3, 4, 5, 6]

    changed = ActGate(50_000, prompt_tokens=lambda: 60_000, turn=lambda: 3)
    changed.after("Edit", {"file_path": "a.cs"}, "Edited a.cs (1 replacement).")
    assert changed.refuse("Read", {}) is None


def test_state_tracker_knows_whether_the_game_has_changed(tmp_path: Path) -> None:
    path = tmp_path / "Assets" / "A.cs"
    path.parent.mkdir()
    path.write_text("one", encoding="utf-8")
    tracker = StateTracker(tmp_path)
    assert tracker.differs() is False
    (tmp_path / "note.txt").write_text("x", encoding="utf-8")
    assert tracker.differs() is False
    path.write_text("two", encoding="utf-8")
    assert tracker.differs() is True


def test_idle_note_by_turns_ignores_how_many_calls_a_turn_has() -> None:
    watch, state = IdleWatch(lambda: None), {"turn": 0}
    watch.turn = lambda: state["turn"]
    seen = []
    for turn in range(1, 21):
        state["turn"] = turn
        for _ in range(3):
            if watch.record("Read", {"file_path": "a.cs"}, "content"):
                seen.append(turn)
    assert seen == [10, 20]


def _attempt(*steps: tuple[str, dict[str, Any], str]) -> dict[str, Any]:
    import json

    messages: list[dict[str, Any]] = [{"role": "user", "content": "bug"}]
    for n, (name, args, result) in enumerate(steps):
        call = {"id": f"c{n}", "function": {"name": name, "arguments": json.dumps(args)}}
        messages += [{"role": "assistant", "tool_calls": [call]}, {"role": "tool", "tool_call_id": f"c{n}", "content": result}]
    return {"messages": messages}


def test_a_change_that_did_not_compile_is_passed_on_as_untested() -> None:
    """ex-rr-02, Nanbeige, 2026-12-27: the right repair lacked two `//`; the next attempt was told not to make it again."""
    failed = "PlayMode tests: 13/14 passed, 1 failed."
    wrong = {"file_path": "/app/Assets/A.cs", "old_string": "x = 1;", "new_string": "x = 2;"}
    right = {"file_path": "/app/Assets/B.cs", "old_string": "if (a + b > c)", "new_string": "note\nif (a < b - c)"}
    trajectory = _attempt(("Edit", wrong, "Edited A.cs"), ("run_tests", {}, failed), ("Edit", right, "Edited B.cs"))
    old = attempt_notes.render([attempt_notes.describe(trajectory, 1, 1)])
    assert "NOT TESTED" not in old and "do not make the same changes again" in old

    record = attempt_notes.describe(trajectory, 1, 1, compile_errors=["Assets/B.cs(5,1): error CS1002: ; expected"])
    note = attempt_notes.render([record])
    tested, untested = note.split("NOT TESTED")[1].split("- attempt 1:")[1], note.split("NOT TESTED")[1].split("- attempt 1:")[0]
    assert "x = 2;" in tested and "x = 2;" not in untested
    assert "if (a < b - c)" in untested and "CS1002" in untested
    assert "helped" not in note  # one failing "test" is only how a compile error is counted
    assert "if (a + b > c)" in (attempt_notes.changed_lines([record]) or [])

    only = attempt_notes.render([attempt_notes.describe(_attempt(("Edit", right, "Edited B.cs")), 1, 1, compile_errors=["e"])])
    assert "do not make the same changes again" not in only and "did not fix the bug" not in only


def test_a_doubtful_short_run_is_checked_with_the_whole_mode(tmp_path: Path) -> None:
    """The short run can fail on right code with an error left over from the open scene (RedRunner, 2026-12-27)."""

    def run(confirm: bool) -> tuple[str, str]:
        root = tmp_path / str(confirm)
        good, bad = root / "Assets" / "Good.cs", root / "Assets" / "Bad.cs"
        good.parent.mkdir(parents=True)
        good.write_text("0\n", encoding="utf-8")
        bad.write_text("0\n", encoding="utf-8")

        def probe(mode: str, stop_at: float, test_names: list[str] | None = None) -> list[tuple[str, str]]:
            if test_names:
                return [(n, "MissingReferenceException: the text has been destroyed") for n in test_names]
            return [] if bad.read_text(encoding="utf-8") == "0\n" else [("TestA", "expected 1 but was 2")]

        harm = HarmfulEdits(root, probe, lambda *a, **k: None, targeted=True, confirm=confirm)
        assert harm.after_run("PlayMode", [("TestB", "wrong")]) == ""
        good.write_text("1\n", encoding="utf-8")
        bad.write_text("1\n", encoding="utf-8")
        return harm.after_run("PlayMode", [("TestA", "expected 1 but was 2")], turns_left=10), bad.read_text(encoding="utf-8")

    assert run(False) == ("", "1\n")
    note, left = run(True)
    assert "Bad.cs" in note and left == "0\n"


def test_one_known_failure_does_not_hide_a_doubtful_one(tmp_path: Path) -> None:
    good, bad = tmp_path / "Assets" / "Good.cs", tmp_path / "Assets" / "Bad.cs"
    good.parent.mkdir()
    good.write_text("0", encoding="utf-8")
    bad.write_text("0", encoding="utf-8")

    def probe(mode: str, stop_at: float, test_names: list[str] | None = None) -> list[tuple[str, str]]:
        if test_names:
            return [("T1", "still wrong"), ("T2", "MissingReferenceException: left over")]
        return [("T1", "still wrong")] + ([] if bad.read_text(encoding="utf-8") == "0" else [("T2", "wrong value")])

    harm = HarmfulEdits(tmp_path, probe, lambda *a, **k: None, targeted=True, confirm=True)
    harm.after_run("PlayMode", [("T0", "x")])
    good.write_text("1", encoding="utf-8")
    bad.write_text("1", encoding="utf-8")
    assert "Bad.cs" in harm.after_run("PlayMode", [("T1", "still wrong"), ("T2", "wrong value")], turns_left=10)


@pytest.mark.parametrize("order", [("run_tests", "Edit"), ("Edit", "run_tests")])
def test_calls_of_one_turn_are_split_at_the_test_run(order: tuple[str, str]) -> None:
    import json

    edit = {"file_path": "/app/Assets/B.cs", "old_string": "a + b", "new_string": "a - b"}
    said = {"Edit": "Edited B.cs", "run_tests": "PlayMode tests: 13/14 passed, 1 failed."}
    calls = [
        {"id": f"c{i}", "function": {"name": name, "arguments": json.dumps(edit if name == "Edit" else {})}}
        for i, name in enumerate(order)
    ]
    results = [{"role": "tool", "tool_call_id": f"c{i}", "content": said[name]} for i, name in enumerate(order)]
    trajectory = {"messages": [{"role": "assistant", "tool_calls": calls}, *results]}
    record = attempt_notes.describe(trajectory, 1, 1, compile_errors=["CS1002"])
    tested, untested = [[p["place"] for p in record[k]] for k in ("places", "untested")]
    assert (tested, untested) == (([], ["Assets/B.cs"]) if order[0] == "run_tests" else (["Assets/B.cs"], []))


def test_state_block_does_not_repeat_a_result_the_harness_has_overtaken() -> None:
    """Seen in the Unity check of 2026-12-27: "Tests: 0/14 passed" under a note that every visible test passes again."""
    from frognano.harness.leaf_unity.harmful_edits import note
    from frognano.harness.leaf_unity.refuted_edits import refuted_note, rescued_note

    red = "PlayMode tests: 0/14 passed, 14 failed."
    assert status_now(red, f"{red}\n{rescued_note('Assets/A.cs')}").startswith("every visible test passes now")
    assert status_now(red, f"{red}\n{note(['Assets/A.cs'], ['T'], [])}").startswith("every visible test passes now")
    for undone in (
        note(["Assets/A.cs"], ["T"], ["U"], neutral=True),
        note(["Assets/A.cs"], ["T"], ["U"]),
        refuted_note({"Assets/A.cs": "3"}, neutral=True),
        refuted_note({"Assets/A.cs": "3"}),
    ):
        assert status_now(red, f"{red}\n{undone}") == f"{red} (before the harness put files back, see its note)"
    assert status_now(red, red) == red


def test_state_block_warns_only_of_changes_that_are_not_the_agents_own(tmp_path: Path) -> None:
    """Five faults, 2026-12-27: 53 warnings, about 48 of them of edits the agent had just made itself."""
    path = tmp_path / "Assets" / "A.cs"
    path.parent.mkdir()
    path.write_text("one", encoding="utf-8")
    tracker = StateTracker(tmp_path)
    tracker.snapshot()
    tracker.mark_read("/app/Assets/A.cs")
    path.write_text("two", encoding="utf-8")  # the agent's Edit
    tracker.own_changes()
    assert "last read" not in tracker.render()
    path.write_text("one", encoding="utf-8")  # the harness puts it back during a test run
    assert "last read them: Assets/A.cs" in tracker.render()
    path.write_text("three", encoding="utf-8")  # an Edit without a new Read: the rest of the file may still surprise it
    tracker.own_changes()
    assert "last read them: Assets/A.cs" in tracker.render()
    tracker.mark_read("Assets/A.cs")
    assert "last read" not in tracker.render()


def test_note_on_a_harmful_change_says_only_what_was_measured() -> None:
    from frognano.harness.leaf_unity.harmful_edits import note

    text = note(["Assets/A.cs"], ["T"], ["U"], neutral=True)
    assert "keep those for now" in text and "part of the fix" not in text and "could be" not in text
