"""v7: several attempts inside one time limit, and the repeated-call cut."""

from __future__ import annotations

import json
from types import SimpleNamespace

from frognano.config import UnityConfig
from frognano.harness.leaf_unity import fresh_attempt
from frognano.harness.leaf_unity.fresh_attempt import Rounds
from frognano.harness.leaf_unity.stall import RepeatWatch


class Ext:
    def __init__(self, failing):
        self.failing = failing

    def visible_failures(self, stop_at):
        return self.failing


def ended(elapsed, steps=50):
    return {"elapsed_sec": elapsed, "n_steps": steps, "exit_reason": "max_turns"}


def test_flags_default_off_and_are_bounded():
    assert UnityConfig().fresh_attempt_max == 1 and UnityConfig().repeat_cut == 0
    assert UnityConfig().fresh_attempt_restart_sec == 0
    cfg = UnityConfig.from_dict({"fresh_attempt_max": 99, "repeat_cut": -2, "fresh_attempt_restart_sec": 150})
    assert (cfg.fresh_attempt_max, cfg.repeat_cut, cfg.fresh_attempt_restart_sec) == (5, 0, 150)
    unity = SimpleNamespace(enabled=True, fresh_attempt=True, fresh_attempt_max=3, fresh_attempt_restart_sec=150)
    rounds = Rounds.for_config(SimpleNamespace(unity=unity))
    assert rounds.enabled and rounds.max_extra == 3 and rounds.restart_sec == 150
    old = Rounds.for_config(SimpleNamespace(unity=SimpleNamespace(enabled=True, fresh_attempt=True)))
    assert old.max_extra == 1 and old.restart_sec == 0  # v6.3 as it was


def test_attempts_go_on_until_the_time_limit_or_the_count():
    clock = iter(range(0, 10_000, 30)).__next__  # every check of the tests takes 30 s
    rounds, ext = Rounds(True, max_extra=3, restart_sec=150), Ext(2)
    assert rounds.wants_another(ext, ended(400), 1800, clock)  # 400 + 30 + 150 = 580 used
    assert rounds.time_left(1800) == 1220 and rounds.seed_shift() == fresh_attempt.SEED_STEP
    assert rounds.wants_another(ext, ended(400), 1800, clock)  # 1160 used
    assert rounds.seed_shift() == 2 * fresh_attempt.SEED_STEP
    # third attempt ends: 1160 + 400 + 30 = 1590, and 150 more to start again leaves under 300 s
    assert not rounds.wants_another(ext, ended(400), 1800, clock)
    assert rounds.started == 2 and rounds.records[-1]["decision"] == fresh_attempt.KEPT_NO_TIME
    final = ended(400)
    rounds.annotate(final)
    assert final["fresh_attempt"]["second_attempts"] == 2
    assert final["fresh_attempt"]["steps_all_attempts"] == 150


def test_the_count_stops_short_attempts():
    clock = iter(range(0, 10_000, 10)).__next__
    rounds, ext = Rounds(True, max_extra=3, restart_sec=150), Ext(1)
    assert [rounds.wants_another(ext, ended(60, 20), 1800, clock) for _ in range(4)] == [True, True, True, False]
    assert rounds.started == 3


def test_a_green_attempt_is_kept_whatever_the_count():
    rounds = Rounds(True, max_extra=3)
    assert not rounds.wants_another(Ext(0), ended(60), 1800)
    assert rounds.records[-1]["decision"] == fresh_attempt.KEPT_GREEN and rounds.started == 0


def test_repeat_watch_counts_only_exact_repeats_in_a_row():
    watch = RepeatWatch(3)
    edit = ("Edit", {"file_path": "a.cs", "old_string": "x", "new_string": "y"}, "Error: No such file")
    assert not watch.saw(*edit) and not watch.saw(*edit)
    assert not watch.saw("Read", {"file_path": "a.cs"}, "text")  # another call breaks the run
    assert not watch.saw(*edit) and not watch.saw(*edit)
    assert not watch.saw(edit[0], edit[1], "ok: edited")  # same call, another result
    assert not watch.saw(*edit) and not watch.saw(*edit)
    assert watch.saw(*edit)
    assert watch.stats == {"limit": 3, "longest_run": 3, "cut_at_call": 9}
    assert not watch.saw(*edit)  # said once


def test_repeat_watch_ignores_what_is_added_at_the_end_of_a_result():
    watch = RepeatWatch(3)
    body = "x" * 500
    assert [watch.saw("Bash", {"command": "ls"}, body + f" turns left {n}") for n in (9, 8, 7)] == [False, False, True]
    assert not RepeatWatch(0).saw("Bash", {}, "a") and not RepeatWatch(1).saw("Bash", {}, "a")


def test_two_calls_that_take_turns_end_the_attempt_too():
    watch = RepeatWatch(3)
    there, back = ("Edit", {"old_string": "<", "new_string": ">"}, "Edited"), ("Edit", {"old_string": ">", "new_string": "<"}, "Edited")
    assert [watch.saw(*call) for call in (there, back, there, back, there, back)] == [False] * 5 + [True]
    watch = RepeatWatch(3)
    calls = [("Edit", {"n": n}, "Edited") if n % 2 else ("run_tests", {}, "1 failed") for n in range(12)]
    assert not any(watch.saw(*call) for call in calls)  # another edit each time


def test_the_environment_and_the_agent_end_a_stalled_attempt():
    from frognano.harness.leaf_unity.environment import ExtendedLeafEnvironment

    env = ExtendedLeafEnvironment.__new__(ExtendedLeafEnvironment)
    for name in ("compensation", "shell_changes", "no_effect", "toolbox"):
        setattr(env, name, None)
    env.repeat_watch, env.attempt_over = RepeatWatch(3), None
    env._no_effect_code = env._yaml_before = lambda *a: None
    env._bash_before = lambda name: None
    env._locate_note = lambda *a: ""
    env._execute_unity = lambda name, arguments: "Error: No such file"
    for _ in range(2):
        env.execute("Edit", {"file_path": "a.cs"})
        assert env.attempt_over is None
    env.execute("Edit", {"file_path": "a.cs"})
    assert env.attempt_over == "repeated_call"


def _agent_run(env, steps=10):
    from frognano.harness.leaf.agent import LeafAgent, LeafConfig

    class Client:
        def complete(self, messages, tools):
            call = SimpleNamespace(id="c1", function=SimpleNamespace(name="Edit", arguments='{"file_path": "a.cs"}'))
            message = SimpleNamespace(content=None, tool_calls=[call])
            usage = SimpleNamespace(total_tokens=10, prompt_tokens=8, completion_tokens=2)
            return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="tool_calls")], usage=usage)

    config = LeafConfig(model="gpt-4o", base_url="http://h/v1", api_key="k", max_steps=steps)
    return LeafAgent(config, client=Client()).run(env, instance_id="t", seed=0)


class _Env:
    def __init__(self, watch):
        self.watch, self.attempt_over = watch, None

    def instruction(self):
        return "fix it"

    def execute(self, name, arguments):
        if self.watch is not None and self.watch.saw(name, arguments, "Error: No such file"):
            self.attempt_over = "repeated_call"
        return "Error: No such file"

    def patch(self):
        return ""


def test_the_agent_loop_stops_a_stalled_attempt_and_no_other():
    cut = _agent_run(_Env(RepeatWatch(3)))
    assert cut["exit_reason"] == "stalled" and cut["n_steps"] == 3
    plain = _agent_run(_Env(None))  # Leaf's own environment has no such signal
    assert plain["exit_reason"] == "max_turns" and plain["n_steps"] == 10


def test_waits_for_the_model_server_are_not_charged_with_the_flag():
    """Same attempts, 300 s of each spent waiting: with the flag a third attempt still fits."""
    def run(exclude):
        ticks = iter(range(0, 10_000, 30))
        rounds = Rounds(True, max_extra=3, restart_sec=150, exclude_waits=exclude)
        ext = type("E", (), {"visible_failures": lambda self, stop_at=None: 2})()
        traj = {"elapsed_sec": 700.0, "exit_reason": "max_turns", "n_steps": 50}
        return [rounds.wants_another(ext, dict(traj), 1800, lambda: next(ticks), waited_sec=300.0) for _ in range(3)], rounds
    off, r_off = run(False)
    on, r_on = run(True)
    assert off == [True, False, False]          # 700 + 30 + 150 = 880 used; the next 700 leaves 220 < 300
    assert on == [True, True, False]            # 400 + 30 + 150 = 580 each
    assert r_off.records[0]["waited_sec_not_charged"] == 0.0 and r_on.records[0]["waited_sec_not_charged"] == 300.0


def _traj(calls):
    """A trajectory whose assistant made `calls` = [(tool, arguments, result)]."""
    import json as _json
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    for i, (name, args, result) in enumerate(calls):
        messages.append({"role": "assistant", "tool_calls": [{"id": f"c{i}", "function": {"name": name, "arguments": _json.dumps(args)}}]})
        messages.append({"role": "tool", "tool_call_id": f"c{i}", "content": result})
    return {"messages": messages, "elapsed_sec": 400.0, "exit_reason": "max_turns", "n_steps": len(calls)}


def test_attempt_note_lists_what_was_changed_and_points_elsewhere():
    from frognano.harness.leaf_unity import attempt_notes

    traj = _traj([
        ("Read", {"file_path": "Assets/Scripts/A.cs"}, "..."),
        ("Edit", {"file_path": "Assets/Scripts/A.cs", "old_string": "x", "new_string": "y"}, "Edited Assets/Scripts/A.cs (1 replacement).\nLines 22-42 after the edit:"),
        ("Edit", {"file_path": "Assets/Scripts/B.cs", "old_string": "x", "new_string": "y"}, "ERROR: old_string not found"),
        ("Edit", {"file_path": "/app/Assets/Scripts/A.cs", "old_string": "p", "new_string": "q"}, "Edited Assets/Scripts/A.cs (1 replacement).\nLines 60-70 after the edit:"),
        ("manage_components", {"action": "get_components", "target": "Runner"}, "..."),
    ])
    record = attempt_notes.describe(traj, 14, 1)
    assert [p["place"] for p in record["places"]] == ["Assets/Scripts/A.cs"]  # the failed Edit and the read-only call are not places
    note = attempt_notes.render([record])
    assert "Assets/Scripts/A.cs: `x` was made `y`; `p` was made `q`" in note and "14 visible test(s) still failing" in note
    assert "B.cs" not in note and "No earlier attempt opened" not in note  # it did use an object tool
    asset = attempt_notes.describe(_traj([("manage_components", {"action": "set_property", "target": "Runner"}, "ok")]), 3, 2)
    both = attempt_notes.render([record, asset])
    assert "2 earlier attempts" in both and "Runner (through manage_components)" in both
    code_only = attempt_notes.describe(_traj([("Read", {"file_path": "Assets/Scripts/A.cs"}, "...")]), 2, 1)
    assert code_only["looked_at"] == ["code"] and "No earlier attempt opened a scene or a prefab" in attempt_notes.render([code_only])
    asset_only = attempt_notes.describe(_traj([("Read", {"file_path": "Assets/Scenes/Main.unity"}, "...")]), 2, 1)
    assert "No earlier attempt opened a code file" in attempt_notes.render([asset_only])
    assert attempt_notes.render([]) == ""
    better = dict(record, failing=3, failing_before=14)
    text = attempt_notes.render([better])
    assert "14 before, 3 after" in text and "probably part of the fix" in text and "do not make the same changes again" not in text
    same = attempt_notes.describe({**traj, "leaf_extension": {"localized_runs": [{"failed": 14}, {"failed": 14}]}}, 14, 1)
    assert same["failing_before"] == 14 and "do not make the same changes again" in attempt_notes.render([same])
    assert "changed nothing" in attempt_notes.render([attempt_notes.describe(_traj([]), 5, 1)])


def test_rounds_keep_a_record_per_given_up_attempt_only_with_the_flag():
    ticks = iter(range(0, 10_000, 30))
    ext = type("E", (), {"visible_failures": lambda self, stop_at=None: 2})()
    off = Rounds(True, max_extra=3)
    assert off.wants_another(ext, _traj([]), 1800, lambda: next(ticks)) and off.notes == []
    on = Rounds(True, max_extra=3)
    on.carry = True
    assert on.wants_another(ext, _traj([("Write", {"file_path": "Assets/X.prefab", "content": "c"}, "Wrote")]), 1800, lambda: next(ticks))
    assert on.notes[0]["attempt"] == 1 and on.notes[0]["failing"] == 2 and on.notes[0]["places"][0]["kind"] == "asset"
    unity = type("U", (), {"enabled": True, "fresh_attempt": True, "fresh_attempt_max": 3, "attempt_notes": True})()
    assert Rounds.for_config(type("C", (), {"unity": unity})()).carry is True
    unity.attempt_notes = False
    assert Rounds.for_config(type("C", (), {"unity": unity})()).carry is False


def test_the_note_quotes_what_was_changed_without_harness_comments():
    from frognano.harness.leaf_unity import attempt_notes as notes

    call = {
        "id": "1",
        "function": {
            "name": "Edit",
            "arguments": json.dumps(
                {
                    "file_path": "/app/Assets/A.cs",
                    "old_string": "  if ( a > 0 )  // [harness] true every time in the failing tests (2 of 2)\n  return;",
                    "new_string": "  if ( a >= 0 )\n  return;",
                }
            ),
        },
    }
    trajectory = {
        "messages": [
            {"role": "assistant", "tool_calls": [call]},
            {"role": "tool", "tool_call_id": "1", "content": "Edited /app/Assets/A.cs\nLines 3-9 after the edit:"},
        ]
    }
    said = notes.render([notes.describe(trajectory, 2, 1)])
    assert "Assets/A.cs: `if ( a > 0 )` was made `if ( a >= 0 )`" in said
    assert "[harness]" not in said
    assert "that line needs a different change" in said
