"""v61 flags: unity.green_minimality, unity.audit_rank, unity.strip_unstable_fields."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano.config import UnityConfig
from frognano.harness.leaf_unity import edit_guidance as eg
from frognano.harness.leaf_unity import toolbox as toolbox_module
from frognano.harness.leaf_unity.green_minimality import GreenMinimality
from frognano.harness.leaf_unity.toolbox import UnityToolbox


def test_flags_default_off_and_parse():
    off = UnityConfig.from_dict({})
    assert not off.green_minimality and not off.green_minimality_revert
    assert UnityConfig.from_dict({"green_minimality": True}).green_minimality
    assert UnityConfig.from_dict({"green_minimality_revert": True}).green_minimality_revert


# --- green_minimality ---------------------------------------------------------------

HACK, OTHER, RED = "Assets/Scripts/Hack.cs", "Assets/Scripts/Other.cs", "Assets/Prefabs/Red.prefab"
EDITED = {HACK: "a = 2", OTHER: "b = 2", RED: "m_RunSmoothTime: 5"}


def _project(tmp_path: Path) -> Path:
    assets = tmp_path / "Assets"
    (assets / "Scripts").mkdir(parents=True)
    (assets / "Prefabs").mkdir()
    (assets / "Tests").mkdir()
    (assets / "Scripts" / "Hack.cs").write_text("class Hack { int a = 1; }\n")
    (assets / "Scripts" / "Other.cs").write_text("class Other { int b = 1; }\n")
    (assets / "Prefabs" / "Red.prefab").write_text("m_RunSmoothTime: 60\n")
    (assets / "Tests" / "T.cs").write_text("class T {}\n")
    return tmp_path


def _edit_all(project: Path) -> None:
    (project / HACK).write_text("class Hack { int a = 2; }\n")
    (project / OTHER).write_text("class Other { int b = 2; }\n")
    (project / RED).write_text("m_RunSmoothTime: 5\n")


def _edited(project: Path, rel: str) -> bool:
    return EDITED[rel] in (project / rel).read_text()


def _green_when(project: Path, rule):
    """A fake test run: green when rule(edited) holds; edited(rel): the file holds its edit."""
    runs: list[dict[str, bool]] = []

    def probe(mode: str, stop_at: float) -> bool:
        runs.append({rel: _edited(project, rel) for rel in EDITED})
        return bool(rule(lambda rel: _edited(project, rel)))

    return probe, runs


def _green_if(project: Path, needed: set[str]):
    return _green_when(project, lambda edited: all(edited(rel) for rel in needed))


def _state(project: Path) -> dict[str, bytes]:
    return {
        p.relative_to(project).as_posix(): p.read_bytes()
        for p in (project / "Assets").rglob("*")
        if p.is_file()
    }


def _checker(project, probe, resync=None, **kw) -> GreenMinimality:
    kw.setdefault("sleep", lambda s: None)
    check = GreenMinimality(project, probe, resync or (lambda stop_at, **kw: None), **kw)
    check.snapshot()
    return check


def test_redundant_fix_pair_only_one_restored_and_final_state_green(tmp_path):
    project = _project(tmp_path)
    # Hack.cs and Other.cs are two fixes of the same bug: either one is enough; Red.prefab is junk.
    rule = lambda edited: edited(HACK) or edited(OTHER)  # noqa: E731
    probe, runs = _green_when(project, rule)
    check = _checker(project, probe, revert=True)
    _edit_all(project)
    agent = _state(project)
    verdict = check.check("PlayMode")
    assert verdict is not None and verdict.restored
    assert verdict.files == (HACK, RED)  # Other.cs is needed once Hack.cs is back
    assert len(runs) == 3 and runs[1] == {HACK: False, OTHER: False, RED: True}  # red: put back
    assert _edited(project, OTHER) and not _edited(project, HACK) and not _edited(project, RED)
    assert rule(lambda rel: _edited(project, rel))  # the final state is one that ran green
    assert runs[2] == {rel: _edited(project, rel) for rel in EDITED}
    assert (project / OTHER).read_bytes() == agent[OTHER]
    assert check.stats["restored"] == [HACK, RED] and check.stats["checks"] == 1


def test_redundant_pair_note_only_lists_a_set_that_is_green_together(tmp_path):
    project = _project(tmp_path)
    probe, runs = _green_when(project, lambda edited: edited(HACK) or edited(OTHER))
    check = _checker(project, probe)
    _edit_all(project)
    agent = _state(project)
    verdict = check.check("PlayMode")
    assert verdict is not None and not verdict.restored and verdict.files == (HACK, RED)
    assert _state(project) == agent  # note-only: every file back as the agent left it


def test_never_every_changed_file_reverted(tmp_path):
    project = _project(tmp_path)
    probe, runs = _green_if(project, set())  # the tests pass whatever happens
    check = _checker(project, probe, revert=True)
    _edit_all(project)
    verdict = check.check("PlayMode")
    assert verdict.files == (HACK, OTHER) and len(runs) == 2
    assert _edited(project, RED)  # the last changed file is never tried
    # two changed files: only one is ever tried
    project2 = _project(tmp_path / "two")
    probe2, runs2 = _green_if(project2, set())
    check2 = _checker(project2, probe2, revert=True)
    (project2 / HACK).write_text("class Hack { int a = 2; }\n")
    (project2 / RED).write_text("m_RunSmoothTime: 5\n")
    assert check2.check("PlayMode").files == (HACK,) and len(runs2) == 1
    assert _edited(project2, RED)


def test_one_changed_file_no_check_and_still_armed(tmp_path):
    project = _project(tmp_path)
    probe, runs = _green_if(project, {RED, HACK})
    check = _checker(project, probe)
    (project / RED).write_text("m_RunSmoothTime: 5\n")
    assert check.check("PlayMode") is None and runs == [] and not check.done
    (project / HACK).write_text("class Hack { int a = 2; }\n")
    # both are tried (either one may go while the other stays); both are red: needed
    assert check.check("PlayMode") is None and check.done and len(runs) == 2


def test_created_files_are_not_counted_or_probed(tmp_path):
    project = _project(tmp_path)
    probe, runs = _green_if(project, set())
    check = _checker(project, probe, revert=True)
    (project / "Assets/Scripts/New.cs").write_text("class New {}\n")
    (project / HACK).write_text("class Hack { int a = 2; }\n")
    assert check.check("PlayMode") is None and runs == []  # one pre-existing file changed
    (project / OTHER).write_text("class Other { int b = 2; }\n")
    assert check.check("PlayMode").files == (HACK,)
    assert (project / "Assets/Scripts/New.cs").read_text() == "class New {}\n"


def test_at_most_three_files_csharp_first(tmp_path):
    project = _project(tmp_path)
    for i in range(4):
        (project / f"Assets/Scripts/S{i}.cs").write_text("a\n")
    check = _checker(project, lambda mode, stop_at: True, revert=True)
    for i in range(4):
        (project / f"Assets/Scripts/S{i}.cs").write_text("b\n")
    (project / RED).write_text("v2\n")
    verdict = check.check("EditMode")
    assert verdict.files == ("Assets/Scripts/S0.cs", "Assets/Scripts/S1.cs", "Assets/Scripts/S2.cs")
    assert check.stats["probes"] == 3


def test_probe_exception_stops_restores_and_gives_no_verdict(tmp_path):
    project = _project(tmp_path)
    calls = {"n": 0}

    def probe(mode, stop_at):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("bridge lost")
        return True

    check = _checker(project, probe, revert=True)
    _edit_all(project)
    agent = _state(project)
    assert check.check("PlayMode") is None
    assert calls["n"] == 2 and _state(project) == agent and check.stats["errors"] == 1
    assert check.restored == []


def test_resync_failure_gives_no_verdict_and_restores(tmp_path):
    project = _project(tmp_path)
    synced = {"n": 0}

    def resync(stop_at, **kw):
        synced["n"] += 1
        raise OSError("editor gone")

    probe, runs = _green_if(project, set())
    check = _checker(project, probe, resync, revert=True)
    _edit_all(project)
    agent = _state(project)
    assert check.check("PlayMode") is None and runs == []
    assert _state(project) == agent and synced["n"] == 2  # the probe's and the final one


def test_deadline_skip_with_little_time_left(tmp_path):
    project = _project(tmp_path)
    now = {"t": 1000.0}
    probe, runs = _green_if(project, set())
    check = _checker(project, probe, revert=True, clock=lambda: now["t"])
    check.deadline = 1000.0 + 239.0
    _edit_all(project)
    agent = _state(project)
    assert check.check("PlayMode") is None and runs == []
    assert check.stats["skipped"] == "time" and check.done and _state(project) == agent


def test_budget_stops_before_a_probe(tmp_path):
    project = _project(tmp_path)
    now = {"t": 0.0}
    stops: list[float] = []

    def probe(mode, stop_at):
        stops.append(stop_at)
        now["t"] += 100.0  # each run takes 100 s
        return False

    check = _checker(project, probe, revert=True, clock=lambda: now["t"])
    check.deadline = 400.0  # remaining 400: budget min(300, 400 - 180) = 220
    _edit_all(project)
    agent = _state(project)
    verdict = check.check("PlayMode")
    # probes start at t=0 and t=100 (120 s left); at t=200 only 20 s are left (< 60)
    assert stops == [220.0, 220.0] and check.stats["stopped"] == "budget"
    assert verdict is None and _state(project) == agent


def test_default_budget_without_deadline(tmp_path):
    project = _project(tmp_path)
    stops: list[float] = []

    def probe(mode, stop_at):
        stops.append(stop_at)
        return False

    check = _checker(project, probe, clock=lambda: 50.0)
    _edit_all(project)
    assert check.check("PlayMode") is None and stops == [350.0] * 3


def test_put_back_failure_no_verdict_and_restore_failed(tmp_path, monkeypatch):
    project = _project(tmp_path)
    blocked = {"on": False}
    real = Path.write_bytes

    def write_bytes(self, data):
        if blocked["on"] and self.name == "Hack.cs":
            raise PermissionError("locked")
        return real(self, data)

    def probe(mode, stop_at):
        blocked["on"] = True  # from now on Hack.cs cannot be written
        return False

    monkeypatch.setattr(Path, "write_bytes", write_bytes)
    check = _checker(project, probe, revert=True)
    _edit_all(project)
    assert check.check("PlayMode") is None
    assert check.stats["restore_failed"] == [HACK] and check.stats["probes"] == 1


def test_turn_gate(tmp_path):
    project = _project(tmp_path)
    probe, runs = _green_if(project, set())
    revert = _checker(project, probe, revert=True)
    _edit_all(project)
    assert revert.check("PlayMode", turns_left=0) is None and revert.stats["skipped"] == "turns"
    assert runs == []
    project2 = _project(tmp_path / "b")
    note = _checker(project2, _green_if(project2, set())[0])
    _edit_all(project2)
    assert note.check("PlayMode", turns_left=3) is None and note.stats["skipped"] == "turns"
    project3 = _project(tmp_path / "c")
    ok = _checker(project3, _green_if(project3, set())[0], revert=True)
    _edit_all(project3)
    assert ok.check("PlayMode", turns_left=1) is not None
    project4 = _project(tmp_path / "d")
    ok4 = _checker(project4, _green_if(project4, set())[0])
    _edit_all(project4)
    assert ok4.check("PlayMode", turns_left=4) is not None


def test_recheck_when_the_agent_reapplies_a_restored_file(tmp_path):
    project = _project(tmp_path)
    probe, runs = _green_if(project, {RED})
    check = _checker(project, probe, revert=True)
    _edit_all(project)
    assert check.check("PlayMode").files == (HACK, OTHER) and len(runs) == 2
    # a later green run with nothing re-applied: nothing to do
    assert check.check("PlayMode") is None and len(runs) == 2 and check.checks == 1
    (project / HACK).write_text("class Hack { int a = 3; }\n")  # the agent edits it again
    again = check.check("PlayMode")
    assert again is not None and again.restored and again.files == (HACK,) and len(runs) == 3
    assert "a = 1" in (project / HACK).read_text() and check.checks == 2
    (project / HACK).write_text("class Hack { int a = 4; }\n")
    assert check.check("PlayMode") is None and len(runs) == 3  # at most two checks
    assert check.stats["restored"] == [HACK, OTHER, HACK]


def test_recheck_red_keeps_the_reapplied_file(tmp_path):
    project = _project(tmp_path)
    needed = {RED}
    probe, runs = _green_if(project, needed)
    check = _checker(project, probe, revert=True)
    _edit_all(project)
    check.check("PlayMode")
    (project / HACK).write_text("class Hack { int a = 2; }\n")
    needed.add(HACK)  # now the agent's Hack.cs edit is needed
    agent = _state(project)
    assert check.check("PlayMode") is None and _state(project) == agent and len(runs) == 3


def test_note_only_repeats_once_while_the_files_are_untouched(tmp_path):
    project = _project(tmp_path)
    probe, runs = _green_if(project, {RED})
    check = _checker(project, probe)
    _edit_all(project)
    assert check.check("PlayMode").files == (HACK, OTHER)
    again = check.check("PlayMode")
    assert again.files == (HACK, OTHER) and not again.restored and len(runs) == 2
    assert check.check("PlayMode") is None  # once
    project2 = _project(tmp_path / "b")
    probe2, _ = _green_if(project2, {RED})
    check2 = _checker(project2, probe2)
    _edit_all(project2)
    check2.check("PlayMode")
    (project2 / HACK).write_text("class Hack { int a = 1; }\n")  # the agent undid Hack.cs
    assert check2.check("PlayMode").files == (OTHER,)


def test_note_texts_use_full_paths():
    from frognano.harness.leaf_unity.green_minimality import note_for, revert_note

    assert revert_note([HACK]) == (
        "[harness] The visible tests also pass without your changes to Assets/Scripts/Hack.cs, "
        "so the harness restored that file to its original content (your edits there are gone; "
        "Read it again before editing it). Do not re-apply them."
    )
    assert (
        "Assets/Scripts/Hack.cs and Assets/Prefabs/Red.prefab, so the harness restored those files"
        in revert_note([HACK, RED])
    )
    assert "restore the original Assets/Scripts/Hack.cs" in note_for([HACK])
    assert "Assets/Scripts/Hack.cs, Assets/Prefabs/Red.prefab." in note_for([HACK, RED])


# --- the toolbox ----------------------------------------------------------------------


def _data(failed: list[dict], total: int) -> dict:
    return {
        "status": "failed" if failed else "succeeded",
        "result": {
            "summary": {"total": total, "passed": total - len(failed), "failed": len(failed)},
            "results": failed,
        },
    }


FAILING = [{"fullName": "A.T", "state": "Failed", "message": "boom"}]


def _box(monkeypatch, project, session=None, **flags):
    monkeypatch.setattr(
        toolbox_module,
        "render_test_feedback",
        lambda **kw: (
            f"PlayMode tests: {kw['passed']}/{kw['total']} passed, {kw['failed']} failed.",
            [],
        ),
    )
    monkeypatch.setattr(toolbox_module.time, "sleep", lambda s: None)
    session = session or SimpleNamespace(workspace=str(project), repo_path="/app")
    box = UnityToolbox(session, feedback="F4", **flags)
    box._get_graph = lambda: None
    box._full_run = True
    if box.minimality is not None:
        box.minimality.sleep = lambda s: None
    return box


def _pretest_then_edit(box, project, mode="PlayMode"):
    """The pretest fails on the faulted project; the snapshot follows it; the agent edits."""
    box._format_feedback_condition(mode, _data(FAILING, 2))
    box.minimality.snapshot()
    _edit_all(project)
    box.note_change("Red.prefab line 1: edited")


def test_toolbox_revert_note_full_path_and_normal_pass_note(monkeypatch, tmp_path):
    project = _project(tmp_path)
    box = _box(monkeypatch, project, green_minimality=True, green_minimality_revert=True,
               pass_note=True, new_failure_note=True)
    probe, runs = _green_if(project, {RED})
    box.minimality.probe, box.minimality.resync = probe, lambda stop_at, **kw: None
    _pretest_then_edit(box, project)
    out = box._format_feedback_condition("PlayMode", _data([], 2))
    assert (
        "[harness] The visible tests also pass without your changes to Assets/Scripts/Hack.cs and "
        "Assets/Scripts/Other.cs, so the harness restored those files to their original content"
        in out
    )
    assert out.rstrip().endswith(eg.PASS_NOTE.format(total=2)) and "finish now" in out
    assert out.index("also pass without") < out.index("All 2 visible tests pass")
    assert not _edited(project, HACK) and not _edited(project, OTHER) and _edited(project, RED)
    assert box.minimality_notes == 1 and box._dirty
    assert box.changes.pending == [
        "harness restored Assets/Scripts/Hack.cs",
        "harness restored Assets/Scripts/Other.cs",
    ]


def test_toolbox_note_only_keeps_undo_pass_note_and_every_file(monkeypatch, tmp_path):
    project = _project(tmp_path)
    box = _box(monkeypatch, project, green_minimality=True, pass_note=True)
    probe, runs = _green_if(project, {RED})
    box.minimality.probe, box.minimality.resync = probe, lambda stop_at, **kw: None
    _pretest_then_edit(box, project)
    agent = _state(project)
    out = box._format_feedback_condition("PlayMode", _data([], 2))
    assert (
        "[harness] The visible tests also pass without your changes to these files (all of them "
        "undone together): Assets/Scripts/Hack.cs, Assets/Scripts/Other.cs." in out
    )
    assert "finish now" not in out and out.rstrip().endswith(eg.PASS_NOTE_UNDO.format(total=2))
    assert _state(project) == agent and len(runs) == 2
    # the agent ignores it: the note once more, then the ordinary pass note
    box.note_change("x: edited")
    again = box._format_feedback_condition("PlayMode", _data([], 2))
    assert "also pass without" in again
    assert again.rstrip().endswith(eg.PASS_NOTE_UNDO.format(total=2))
    third = box._format_feedback_condition("PlayMode", _data([], 2))
    assert "also pass without" not in third and len(runs) == 2


def test_toolbox_no_check_without_an_earlier_failing_run_of_that_mode(monkeypatch, tmp_path):
    project = _project(tmp_path)
    box = _box(monkeypatch, project, green_minimality=True, green_minimality_revert=True)
    probe, runs = _green_if(project, set())
    box.minimality.probe, box.minimality.resync = probe, lambda stop_at, **kw: None
    box.minimality.snapshot()
    _edit_all(project)
    assert "[harness]" not in box._format_feedback_condition("PlayMode", _data([], 2))
    box._format_feedback_condition("EditMode", _data(FAILING, 2))  # another mode failed
    assert "[harness]" not in box._format_feedback_condition("PlayMode", _data([], 2))
    assert runs == [] and not box.minimality.done
    box._format_feedback_condition("PlayMode", _data(FAILING, 2))
    assert "[harness]" in box._format_feedback_condition("PlayMode", _data([], 2))


def test_toolbox_silent_when_needed_or_failing(monkeypatch, tmp_path):
    project = _project(tmp_path)
    box = _box(monkeypatch, project, green_minimality=True, green_minimality_revert=True)
    probe, _ = _green_if(project, {HACK, OTHER, RED})
    box.minimality.probe, box.minimality.resync = probe, lambda stop_at, **kw: None
    _pretest_then_edit(box, project)
    agent = _state(project)
    failing = box._format_feedback_condition("PlayMode", _data(FAILING, 2))
    assert "[harness]" not in failing and not box.minimality.done  # only green runs
    assert "[harness]" not in box._format_feedback_condition("PlayMode", _data([], 2))
    assert _state(project) == agent


def test_toolbox_hides_probe_sync_warnings(monkeypatch, tmp_path):
    project = _project(tmp_path)
    box = _box(monkeypatch, project, green_minimality=True, green_minimality_revert=True)
    probe, _ = _green_if(project, {RED})

    def resync(stop_at, **kw):
        box._sync_warning = "WARNING: Unity could not reload"

    box.minimality.probe, box.minimality.resync = probe, resync
    _pretest_then_edit(box, project)
    box._sync_warning = None
    box._dirty = False
    box._format_feedback_condition("PlayMode", _data([], 2))
    assert box._sync_warning is None and box._dirty


def _editor(idle=True, compiled_ms=10**15, playing=False):
    """An mcpforunity://editor/state reply."""
    return {
        "success": True,
        "data": {
            "editor": {"play_mode": {"is_playing": playing, "is_changing": False}},
            "compilation": {"is_compiling": not idle, "last_compile_finished_unix_ms": compiled_ms},
            "tests": {"is_running": False},
            "advice": {"ready_for_tools": idle, "blocking_reasons": [] if idle else ["compiling"]},
        },
    }


class _Unity:
    """A fake MCP session: answers by tool name from lists of replies (the last one repeats);
    the editor state from `states` (default: idle)."""

    def __init__(self, project, states=None, **replies):
        import json

        self.workspace = str(project)
        self.repo_path = "/app"
        self.replies = {k: [json.dumps(v) for v in vs] for k, vs in replies.items()}
        self.replies.setdefault("refresh_unity", [json.dumps({"success": True, "data": {}})])
        self.states = [json.dumps(v) for v in (states or [_editor()])]
        self.calls: list[tuple[str, dict]] = []

    def call(self, name, arguments, *, timeout):
        import json

        self.calls.append((name, dict(arguments)))
        key = "clear_stuck" if name == "run_tests" and "clear_stuck" in arguments else name
        answers = self.replies.get(key)
        if not answers:
            return json.dumps({"success": True, "data": []})
        return answers.pop(0) if len(answers) > 1 else answers[0]

    def read(self, uri, *, timeout):
        if uri == "mcpforunity://editor/state":
            self.calls.append(("editor_state", {}))
            return self.states.pop(0) if len(self.states) > 1 else self.states[0]
        return "{}"


OK = {"success": True, "data": []}
COMPILE = {"success": True, "data": ["Assets/Scripts/Hack.cs(1,1): error CS1002: ; expected"]}


def test_toolbox_refresh_failure_no_verdict_and_bytes_restored(monkeypatch, tmp_path):
    project = _project(tmp_path)
    unity = _Unity(project, refresh_unity=[{"success": False, "error": "refresh_failed: boom"}])
    box = _box(monkeypatch, project, session=unity, green_minimality=True,
               green_minimality_revert=True, pass_note=True)
    box.open_scene = "Assets/Scenes/Play.unity"
    _pretest_then_edit(box, project)
    agent = _state(project)
    out = box._format_feedback_condition("PlayMode", _data([], 2))
    assert "also pass without" not in out and out.rstrip().endswith(eg.PASS_NOTE.format(total=2))
    assert _state(project) == agent and box.minimality.stats["errors"] == 1
    assert not any(name == "run_tests" for name, _ in unity.calls)  # no verdict from a stale Editor
    assert box._dirty


def test_resync_raises_on_scene_reload_failure_and_retries_busy_refresh(monkeypatch, tmp_path):
    project = _project(tmp_path)
    unity = _Unity(
        project,
        refresh_unity=[{"success": False, "error": "tests_running"}, {"success": True, "data": {}}],
        manage_scene=[{"success": False, "error": "unsaved changes"}],
    )
    box = _box(monkeypatch, project, session=unity, open_scene="Assets/Scenes/Play.unity")
    with pytest.raises(RuntimeError, match="could not reload"):
        box._resync_now(None)
    names = [name for name, _ in unity.calls if name != "editor_state"]
    assert names == ["refresh_unity", "refresh_unity", "manage_scene"]
    assert box._dirty
    gone = _Unity(project, refresh_unity=[{"success": False, "error": "tests_running"}])
    with pytest.raises(RuntimeError, match="refresh_unity failed"):
        _box(monkeypatch, project, session=gone)._resync_now(None)
    assert sum(name == "refresh_unity" for name, _ in gone.calls) == 4  # bounded retries
    # a tool error as plain text is not a success
    text = _Unity(project)
    text.replies["refresh_unity"] = ["Error executing tool refresh_unity: boom"]
    with pytest.raises(RuntimeError, match="refresh_unity failed"):
        _box(monkeypatch, project, session=text)._resync_now(None)


def test_resync_waits_for_an_idle_editor_and_a_compile(monkeypatch, tmp_path):
    import time as _time

    project = _project(tmp_path)
    unity = _Unity(
        project,
        states=[_editor(playing=True), _editor(), _editor(), _editor(idle=False), _editor()],
        refresh_unity=[{"success": True, "message": "Refresh recovered after Unity disconnect/retry",
                        "data": {"recovered_from_disconnect": True}}],
    )
    box = _box(monkeypatch, project, session=unity)
    box._resync_now(None, compiled_since_ms=1)
    names = [name for name, _ in unity.calls]
    # leaving play mode, idle twice, refresh, compiling, idle twice
    assert names == ["editor_state"] * 3 + ["refresh_unity"] + ["editor_state"] * 3
    # a C# change but no compile since: no verdict
    stale = _Unity(project, states=[_editor(compiled_ms=int(_time.time() * 1000) - 60_000)])
    with pytest.raises(RuntimeError, match="no script compile"):
        _box(monkeypatch, project, session=stale)._resync_now(None, compiled_since_ms=int(_time.time() * 1000))
    # never idle: raises (bounded)
    busy = _Unity(project, states=[_editor(idle=False)])
    with pytest.raises(RuntimeError, match="did not become idle"):
        _box(monkeypatch, project, session=busy)._resync_now(None)
    assert not any(name == "refresh_unity" for name, _ in busy.calls)


def test_toolbox_editor_never_idle_or_no_compile_no_verdict_bytes_restored(monkeypatch, tmp_path):
    import time as _time

    for states in ([_editor(idle=False)], [_editor(compiled_ms=int(_time.time() * 1000) - 60_000)]):
        project = _project(tmp_path / str(len(list(tmp_path.iterdir()))))
        unity = _Unity(project, states=states)
        box = _box(monkeypatch, project, session=unity, green_minimality=True,
                   green_minimality_revert=True, pass_note=True)
        _pretest_then_edit(box, project)
        agent = _state(project)
        out = box._format_feedback_condition("PlayMode", _data([], 2))
        assert "also pass without" not in out and _state(project) == agent
        assert box.minimality.stats["errors"] == 1
        assert not any(name == "run_tests" for name, _ in unity.calls)


def test_probe_green_busy_then_compile_error_is_red(monkeypatch, tmp_path):
    project = _project(tmp_path)
    unity = _Unity(
        project,
        read_console=[OK, COMPILE],
        run_tests=[{"success": False, "error": "busy"}, {"success": True, "data": {"job_id": "j"}}],
    )
    box = _box(monkeypatch, project, session=unity)
    assert box._probe_green("PlayMode", None) is False
    assert [name for name, _ in unity.calls] == ["read_console", "run_tests", "read_console"]



def test_probe_green_compile_error_after_the_run_is_red(monkeypatch, tmp_path):
    project = _project(tmp_path)
    unity = _Unity(
        project,
        read_console=[OK, COMPILE],
        run_tests=[{"success": True, "data": {"job_id": "j"}}],
        get_test_job=[{"success": True, "data": _data([], 3)}],
    )
    box = _box(monkeypatch, project, session=unity)
    assert box._probe_green("PlayMode", None) is False
    green = _Unity(project, run_tests=[{"success": True, "data": {"job_id": "j"}}],
                   get_test_job=[{"success": True, "data": _data([], 3)}])
    assert _box(monkeypatch, project, session=green)._probe_green("PlayMode", None) is True
    red = _Unity(project, run_tests=[{"success": True, "data": {"job_id": "j"}}],
                 get_test_job=[{"success": True, "data": _data(FAILING, 3)}])
    assert _box(monkeypatch, project, session=red)._probe_green("PlayMode", None) is False
    empty = _Unity(project, run_tests=[{"success": True, "data": {"job_id": "j"}}],
                   get_test_job=[{"success": True, "data": _data([], 0)}])
    assert _box(monkeypatch, project, session=empty)._probe_green("PlayMode", None) is False


def test_probe_green_running_clears_stuck_and_lost_or_late_runs_raise(monkeypatch, tmp_path):
    import time as _time

    project = _project(tmp_path)
    unity = _Unity(
        project,
        run_tests=[{"success": False, "error": "a test run is already running"},
                   {"success": True, "data": {"job_id": "j"}}],
        get_test_job=[{"success": True, "data": _data([], 3)}],
    )
    box = _box(monkeypatch, project, session=unity)
    assert box._probe_green("PlayMode", None) is True
    assert unity.calls[2][0] == "run_tests" and "clear_stuck" in unity.calls[2][1]
    lost = _Unity(project, run_tests=[{"success": True, "data": {"job_id": "j"}}],
                  get_test_job=[{"success": False, "error": "no such job"}])
    with pytest.raises(RuntimeError, match="lost"):
        _box(monkeypatch, project, session=lost)._probe_green("PlayMode", None)
    late = _Unity(project, run_tests=[{"success": True, "data": {"job_id": "j"}}],
                  get_test_job=[{"success": True, "data": {"status": "running"}}])
    with pytest.raises(TimeoutError):
        _box(monkeypatch, project, session=late)._probe_green("PlayMode", _time.monotonic() - 1)
    # still busy with no time left to wait: red (could not start)
    busy = _Unity(project, run_tests=[{"success": False, "error": "busy"}])
    box = _box(monkeypatch, project, session=busy)
    assert box._probe_green("PlayMode", _time.monotonic() + 5) is False


def test_toolbox_end_to_end_with_fake_unity(monkeypatch, tmp_path):
    """The real _probe_green and _resync_now against a fake Editor: a run is green while
    Red.prefab holds its edit."""
    import json

    project = _project(tmp_path)

    class Editor(_Unity):
        def call(self, name, arguments, *, timeout):
            self.calls.append((name, dict(arguments)))
            if name == "run_tests":
                return json.dumps({"success": True, "data": {"job_id": "j"}})
            if name == "get_test_job":
                failed = [] if _edited(project, RED) else FAILING
                return json.dumps({"success": True, "data": _data(failed, 2)})
            if name == "refresh_unity":
                return json.dumps({"success": True, "data": {"refresh_triggered": True}})
            return json.dumps(OK)

    unity = Editor(project)
    box = _box(monkeypatch, project, session=unity, green_minimality=True,
               green_minimality_revert=True, pass_note=True, open_scene="Assets/Scenes/Play.unity")
    box.turns_left = lambda: 5
    _pretest_then_edit(box, project)
    out = box._format_feedback_condition("PlayMode", _data([], 2))
    assert "restored those files" in out and "finish now" in out
    assert not _edited(project, HACK) and not _edited(project, OTHER) and _edited(project, RED)
    names = [name for name, _ in unity.calls]
    assert names.count("get_test_job") == 2 and names.count("refresh_unity") == 3
    assert names.count("manage_scene") == 3
    stats = box.minimality.stats
    assert stats["restored"] == [HACK, OTHER] and stats["errors"] == 0


def test_flag_off_is_the_old_behaviour(monkeypatch, tmp_path):
    project = _project(tmp_path)
    on = _box(monkeypatch, project, pass_note=True)
    assert on.minimality is None
    on.note_change("a")
    on._format_feedback_condition("PlayMode", _data(FAILING, 2))
    on.note_change("b: edited")
    _edit_all(project)
    out = on._format_feedback_condition("PlayMode", _data([], 2))
    assert out.endswith(eg.PASS_NOTE.format(total=2))
    assert "also pass without" not in out


def test_prepare_no_longer_snapshots(tmp_path):
    project = _project(tmp_path)
    box = UnityToolbox(_Unity(project), green_minimality=True)
    box.prepare()
    assert box.minimality.originals is None


def test_attach_sets_deadline_and_turns_left(tmp_path):
    import time as _time

    from frognano.harness.leaf_unity.extension import LeafExtension

    project = _project(tmp_path)

    def extension(task, flag=True):
        ext = LeafExtension.__new__(LeafExtension)
        ext.config, ext.task, ext.budget = SimpleNamespace(loop=None), task, None
        ext.toolbox = UnityToolbox(_Unity(project), green_minimality=flag)
        return ext

    inner = SimpleNamespace(complete=lambda messages, tools: "reply")
    ext = extension({"agent_timeout_sec": 999})
    agent = SimpleNamespace(client=inner, config=SimpleNamespace(max_total_time_sec=1800, max_steps=50))
    before = _time.monotonic()
    ext.attach(agent)
    assert before + 1800 <= ext.toolbox.minimality.deadline <= _time.monotonic() + 1800
    assert ext.toolbox._turns_left() == 50
    agent.client.complete([], tools=[])  # turn 1: its tool calls run with 49 turns after it
    assert ext.toolbox._turns_left() == 49
    for _ in range(60):
        agent.client.complete([], tools=[])
    assert ext.toolbox._turns_left() == 0
    # no max_total_time_sec: the task's agent timeout
    ext2 = extension({"agent_timeout_sec": 900})
    ext2.attach(SimpleNamespace(client=inner, config=SimpleNamespace(max_total_time_sec=None, max_steps=50)))
    assert ext2.toolbox.minimality.deadline <= _time.monotonic() + 900
    # flag off: nothing set
    ext3 = extension({}, flag=False)
    ext3.attach(SimpleNamespace(client=inner, config=SimpleNamespace(max_total_time_sec=1800, max_steps=50)))
    assert ext3.toolbox.turns_left is None


def test_v61_configs_load():
    from frognano.config import load_config

    for name in ("configs/v61-heldout.yaml", "configs/v61-full.yaml"):
        config = load_config(Path(__file__).resolve().parents[1] / name)
        unity = config.unity
        assert unity.green_minimality and unity.green_minimality_revert
        assert not unity.audit_rank and unity.strip_unstable_fields


# --- strip_unstable_fields ---------------------------------------------------------------


def test_strip_unstable_flag_parses():
    assert not UnityConfig.from_dict({}).strip_unstable_fields
    assert UnityConfig.from_dict({"strip_unstable_fields": True}).strip_unstable_fields


_ANIMATOR = {
    "isInitialized": True,
    "deltaPosition": {"x": 0.0, "y": 0.0, "z": 0.0},
    "velocity": {"x": 0.0, "y": 0.0, "z": 0.0},
    "rootPosition": {"x": 7.24, "y": 12.59, "z": 0.0},
    "bodyRotation": {
        "x": 1.1227963689642457e38,
        "y": 7.244713060559304e-43,
        "z": 4.058366997241796e-22,
        "w": 7.244713060559304e-43,
    },
    "layerCount": 1,
}


def test_strip_unstable_animator_and_garbage():
    out = toolbox_module.strip_unstable(_ANIMATOR, "UnityEngine.Animator")
    assert out == {
        "isInitialized": True,
        "rootPosition": {"x": 7.24, "y": 12.59, "z": 0.0},
        "layerCount": 1,
    }
    # not an Animator: kept as it is (real sentinels such as float.MaxValue stay)
    other = toolbox_module.strip_unstable(_ANIMATOR, "UnityEngine.Rigidbody2D")
    assert other == _ANIMATOR
    sentinel = {"maxDistance": 3.4028234663852886e38, "speed": float("inf")}
    assert toolbox_module.strip_unstable(sentinel, "MyScript") == sentinel
    assert toolbox_module.strip_unstable(sentinel) == sentinel
    # Animator: NaN, Inf, big scalars and lists, in nested data
    value = {"a": float("nan"), "b": float("inf"), "c": 2e30, "d": [1.0, 1e31], "e": 3.0,
             "n": {"x": -1e35, "y": 1}, "ok": {"x": 1e29}}
    assert toolbox_module.strip_unstable(value, "Animator") == {"e": 3.0, "ok": {"x": 1e29}}
    # nested under an Animator found by typeName
    nested = {"typeName": "UnityEngine.Animator", "properties": {"bodyRotation": {"x": 1e38}, "x": 1e31, "k": 2}}
    assert toolbox_module.strip_unstable(nested) == {"typeName": "UnityEngine.Animator", "properties": {"k": 2}}
    # typeName inside the data marks an Animator
    wrapped = {"data": {"components": [{"typeName": "UnityEngine.Animator", "velocity": {"x": 0}, "speed": 1}]}}
    assert toolbox_module.strip_unstable(wrapped) == {"data": {"components": [{"typeName": "UnityEngine.Animator", "speed": 1}]}}
    assert wrapped["data"]["components"][0]["velocity"] == {"x": 0}  # a copy


def _fake_session(project, components):
    import json

    class Session:
        workspace = str(project)
        repo_path = "/app"

        def call(self, name, arguments, *, timeout):
            if name == "find_gameobjects":
                return json.dumps({"success": True, "data": {"instanceIDs": [7], "totalCount": 1}})
            if name == "manage_components":
                return json.dumps({"success": True, "message": "ok", "data": components})
            return json.dumps({"success": True})

        def read(self, uri, *, timeout):
            if uri.endswith("/components"):
                return json.dumps({"data": {"components": [
                    {"typeName": "UnityEngine.Animator", "properties": _ANIMATOR},
                    {"typeName": "UnityEngine.Rigidbody2D", "properties": {"velocity": {"x": 0.0, "y": 1.5}}},
                ]}})
            return json.dumps({"data": {"path": "Red/Body"}})

    return Session()


def test_toolbox_strips_in_find_gameobjects_and_manage_components(tmp_path):
    project = _project(tmp_path)
    on = UnityToolbox(_fake_session(project, _ANIMATOR), strip_unstable_fields=True)
    off = UnityToolbox(_fake_session(project, _ANIMATOR))
    shown = on.execute("find_gameobjects", {"search_term": "Body"})
    assert "bodyRotation" not in shown and "deltaPosition" not in shown
    assert '"y":1.5' in shown and '"layerCount":1' in shown  # Rigidbody2D velocity stays
    old = off.execute("find_gameobjects", {"search_term": "Body"})
    assert "1.1227963689642457e+38" in old and "bodyRotation" in old
    args = {"action": "set_property", "target": "Body", "component_type": "Animator",
            "property": "speed", "value": 1}
    assert "bodyRotation" not in on.execute("manage_components", args)
    assert "bodyRotation" in off.execute("manage_components", args)


# --- audit_rank -----------------------------------------------------------------------


def _finding(detector, severity, file, obj="", field="", message="m", component=""):
    return SimpleNamespace(
        detector=detector,
        severity=severity,
        message=message,
        evidence={},
        anchor=SimpleNamespace(file=file, object=obj, field=field, script=None, component=component),
    )


def _synthetic():
    return [
        _finding("static.dangling_file_id", "error", "Assets/Prefabs/Blocks/Middle_5.prefab", "Saw Left", "m_Collider2D", "'Saw Left' points to a fileID not in the file"),
        _finding("static.dangling_file_id", "error", "Assets/Prefabs/Blocks/Middle_6.prefab", "Spike Up", "m_Collider2D", "'Spike Up' points to a fileID not in the file"),
        _finding("static.trigger_flag_mismatch", "warning", "Assets/Prefabs/Blocks/Middle_7.prefab", "Chest Big", "m_IsTrigger", "Chest.m_UseOnTriggerEnter2D is on but none of its colliders is a trigger"),
        _finding("static.callback_collider_disabled", "warning", "Assets/Prefabs/Blocks/Middle_8.prefab", "Coin (65)", "m_Enabled", "has Coin callbacks but all its 2D colliders are disabled"),
        _finding("static.zz_null_field", "warning", "Assets/Prefabs/RedRunner.prefab", "RedRunner", "m_GroundCheck", "leaves RedCharacter.m_GroundCheck empty", "RedCharacter"),
        _finding("static.not_covered", "warning", "Assets"),
    ]


def test_audit_rank_flag_parses():
    assert not UnityConfig.from_dict({}).audit_rank
    assert UnityConfig.from_dict({"audit_rank": True}).audit_rank


def test_tokens_split_camel_snake_and_drop_noise():
    from frognano.harness.leaf_unity.audit_cards import tokens

    assert tokens("m_GroundCheck RedCharacter.Awake") == {"ground", "check", "red", "character", "awake"}
    assert tokens("the Coins are 12 in a go") == {"coin"}  # stopwords, numbers, short words dropped
    assert "http" in tokens("HTTPServer") and "server" in tokens("HTTPServer")


def test_rank_puts_the_finding_that_overlaps_the_failure_first():
    from frognano.harness.leaf_unity import audit_cards as ac

    findings = _synthetic()
    plain = ac.select(findings)
    assert [f.anchor.object for f in plain] == ["Saw Left", "Spike Up", "Coin (65)", "Chest Big"]
    context = "Pressing Play fills the console with NullReferenceException in RedCharacter.Awake: m_GroundCheck is empty"
    ranked = ac.select(findings, context, rank=True)
    assert ranked[0].anchor.object == "RedRunner"  # was cut off by the 4-card cap
    assert len(ranked) == ac.MAX_CARDS
    # flag off: the context changes nothing
    assert ac.select(findings, context, rank=False) == plain


def test_rank_without_overlap_keeps_todays_order_and_caps():
    from frognano.harness.leaf_unity import audit_cards as ac

    findings = _synthetic()
    assert ac.select(findings, "zebra quartz", rank=True) == ac.select(findings)
    assert ac.select(findings, "", rank=True) == ac.select(findings)
    text = ac.render(findings, "RedCharacter m_GroundCheck", rank=True)
    assert text.splitlines()[0].startswith("[audit] Prefabs/RedRunner.prefab RedRunner.m_GroundCheck")
    assert len(text) <= ac.MAX_CHARS and len(text.splitlines()) <= ac.MAX_CARDS
    assert ac.render(findings) == ac.render(findings, "RedCharacter", rank=False)


def test_rank_idf_weights_rare_words_higher():
    from frognano.harness.leaf_unity import audit_cards as ac

    # "collider" is in every finding (weak); "chest" only in one (strong)
    findings = [
        _finding("static.a", "warning", "Assets/A.prefab", "Saw", "m_Collider", "collider off"),
        _finding("static.b", "warning", "Assets/B.prefab", "Spike", "m_Collider", "collider off"),
        _finding("static.c", "warning", "Assets/C.prefab", "Chest", "m_Collider", "collider off"),
    ]
    ranked = ac.select(findings, "collider chest", rank=True)
    assert ranked[0].anchor.object == "Chest"
    assert [f.anchor.object for f in ac.select(findings, "collider", rank=True)] == ["Saw", "Spike", "Chest"]


def test_with_audit_cards_passes_context(monkeypatch, tmp_path):
    from frognano.harness.leaf_unity import audit_cards as ac

    monkeypatch.setattr(ac, "run_audit", lambda ws, timeout=0: _synthetic())
    on, _ = ac.with_audit_cards("Fix it.", tmp_path, context="RedCharacter m_GroundCheck", rank=True)
    off, _ = ac.with_audit_cards("Fix it.", tmp_path, context="RedCharacter m_GroundCheck")
    assert on.splitlines()[2].startswith("[audit] Prefabs/RedRunner.prefab")
    assert off.splitlines()[2].startswith("[audit] Prefabs/Blocks/Middle_5.prefab")


def test_rank_context_is_bug_report_plus_pretest():
    from frognano.harness.leaf_unity.extension import rank_context, with_pretest

    class Box:
        def execute(self, name, args):
            return "PlayMode tests: 0/2 passed.\n- T: NullReferenceException in RedCharacter.Awake"

    text, _ = with_pretest("Bug report: runner cannot play.\n\nMore boilerplate.", Box())
    context = rank_context("Bug report: runner cannot play.", text)
    assert context.startswith("Bug report: runner cannot play.\nBefore your first turn")
    assert "RedCharacter.Awake" in context and "boilerplate" not in context
    assert rank_context("Bug report.", "no pretest here") == "Bug report."
