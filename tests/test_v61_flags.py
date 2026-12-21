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
    assert not off.green_minimality
    assert UnityConfig.from_dict({"green_minimality": True}).green_minimality


# --- green_minimality ---------------------------------------------------------------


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
    (project / "Assets/Scripts/Hack.cs").write_text("class Hack { int a = 2; }\n")
    (project / "Assets/Scripts/Other.cs").write_text("class Other { int b = 2; }\n")
    (project / "Assets/Prefabs/Red.prefab").write_text("m_RunSmoothTime: 5\n")


def _green_if(project: Path, needed: set[str]):
    """A fake test run: green when every file in `needed` holds its edited text."""
    edited = {
        "Assets/Scripts/Hack.cs": "a = 2",
        "Assets/Scripts/Other.cs": "b = 2",
        "Assets/Prefabs/Red.prefab": "m_RunSmoothTime: 5",
    }
    runs: list[str] = []

    def probe(mode: str) -> bool:
        runs.append(mode)
        return all(edited[rel] in (project / rel).read_text() for rel in needed)

    return probe, runs


def _state(project: Path) -> dict[str, bytes]:
    return {
        p.relative_to(project).as_posix(): p.read_bytes()
        for p in (project / "Assets").rglob("*")
        if p.is_file()
    }


def test_minimality_lists_the_unneeded_file_and_restores(tmp_path):
    project = _project(tmp_path)
    probe, runs = _green_if(project, {"Assets/Prefabs/Red.prefab"})
    synced: list[int] = []
    check = GreenMinimality(project, probe, lambda: synced.append(1))
    check.snapshot()
    _edit_all(project)
    after = _state(project)
    assert check.check("PlayMode") == ["Assets/Scripts/Hack.cs", "Assets/Scripts/Other.cs"]
    assert runs == ["PlayMode"] * 3 and _state(project) == after and synced
    assert check.check("PlayMode") == [] and len(runs) == 3  # once per episode


def test_minimality_silent_when_every_file_is_needed(tmp_path):
    project = _project(tmp_path)
    probe, _ = _green_if(project, {"Assets/Scripts/Hack.cs", "Assets/Scripts/Other.cs", "Assets/Prefabs/Red.prefab"})
    check = GreenMinimality(project, probe, lambda: None)
    check.snapshot()
    _edit_all(project)
    after = _state(project)
    assert check.check("PlayMode") == [] and _state(project) == after


def test_minimality_silent_with_one_changed_file_then_still_armed(tmp_path):
    project = _project(tmp_path)
    probe, runs = _green_if(project, {"Assets/Prefabs/Red.prefab", "Assets/Scripts/Hack.cs"})
    check = GreenMinimality(project, probe, lambda: None)
    check.snapshot()
    (project / "Assets/Prefabs/Red.prefab").write_text("m_RunSmoothTime: 5\n")
    assert check.check("PlayMode") == [] and runs == [] and not check.done
    (project / "Assets/Scripts/Hack.cs").write_text("class Hack { int a = 2; }\n")
    # the second changed file arms it; the probe is red, so nothing is unneeded
    assert check.check("PlayMode") == [] and check.done and len(runs) == 2


def test_minimality_restores_after_an_exception(tmp_path):
    project = _project(tmp_path)
    calls = {"n": 0}

    def probe(mode):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("bridge lost")
        return True

    check = GreenMinimality(project, probe, lambda: None)
    check.snapshot()
    _edit_all(project)
    after = _state(project)
    found = check.check("PlayMode")
    assert found == ["Assets/Scripts/Hack.cs", "Assets/Prefabs/Red.prefab"]  # the 2nd probe raised
    assert _state(project) == after and check.stats["errors"] == 1


def test_minimality_restores_when_resync_fails(tmp_path):
    project = _project(tmp_path)

    def resync():
        raise OSError("editor gone")

    check = GreenMinimality(project, lambda mode: True, resync)
    check.snapshot()
    _edit_all(project)
    after = _state(project)
    assert check.check("PlayMode") == []
    assert _state(project) == after


def test_minimality_created_files_count_but_are_not_probed(tmp_path):
    project = _project(tmp_path)
    probe, runs = _green_if(project, set())
    check = GreenMinimality(project, probe, lambda: None)
    check.snapshot()
    (project / "Assets/Scripts/New.cs").write_text("class New {}\n")
    (project / "Assets/Scripts/Hack.cs").write_text("class Hack { int a = 2; }\n")
    assert check.check("PlayMode") == ["Assets/Scripts/Hack.cs"]
    assert (project / "Assets/Scripts/New.cs").read_text() == "class New {}\n"
    assert len(runs) == 1


def test_minimality_at_most_three_files_csharp_first(tmp_path):
    project = _project(tmp_path)
    for i in range(4):
        (project / f"Assets/Scripts/S{i}.cs").write_text("a\n")
    (project / "Assets/Prefabs/Red.prefab").write_text("v1\n")
    check = GreenMinimality(project, lambda mode: True, lambda: None)
    check.snapshot()
    for i in range(4):
        (project / f"Assets/Scripts/S{i}.cs").write_text("b\n")
    (project / "Assets/Prefabs/Red.prefab").write_text("v2\n")
    found = check.check("EditMode")
    assert found == [f"Assets/Scripts/S{i}.cs" for i in range(3)]


def _data(failed: list[dict], total: int) -> dict:
    return {
        "status": "failed" if failed else "succeeded",
        "result": {
            "summary": {"total": total, "passed": total - len(failed), "failed": len(failed)},
            "results": failed,
        },
    }


def _box(monkeypatch, project, **flags):
    monkeypatch.setattr(
        toolbox_module,
        "render_test_feedback",
        lambda **kw: (
            f"PlayMode tests: {kw['passed']}/{kw['total']} passed, {kw['failed']} failed.",
            [],
        ),
    )
    session = SimpleNamespace(workspace=str(project), repo_path="/app")
    box = UnityToolbox(session, feedback="F4", **flags)
    box._get_graph = lambda: None
    box._full_run = True
    return box


def _fail_then_edit(box, project):
    box._format_feedback_condition(
        "PlayMode", _data([{"fullName": "A.T", "state": "Failed", "message": "boom"}], 2)
    )
    if box.minimality is not None:
        box.minimality.snapshot()
    _edit_all(project)
    box.note_change("Red.prefab line 1: edited")


def test_toolbox_note_and_reworded_pass_note(monkeypatch, tmp_path):
    project = _project(tmp_path)
    box = _box(monkeypatch, project, green_minimality=True, pass_note=True)
    probe, runs = _green_if(project, {"Assets/Prefabs/Red.prefab"})
    box.minimality.probe, box.minimality.resync = probe, lambda: None
    # the pretest failed; the snapshot is the faulted project
    box.minimality.snapshot()
    box._format_feedback_condition(
        "PlayMode", _data([{"fullName": "A.T", "state": "Failed", "message": "boom"}], 2)
    )
    _edit_all(project)
    box.note_change("Red.prefab line 1: edited")
    after = _state(project)
    out = box._format_feedback_condition("PlayMode", _data([], 2))
    assert (
        "[harness] The visible tests also pass without your changes to each of these files "
        "(tried one at a time): Hack.cs, Other.cs." in out
    )
    assert "finish now" not in out
    assert "undo the changes listed above, run the tests again, then finish." in out
    assert out.index("also pass without") < out.index("All 2 visible tests pass")
    assert box.minimality_notes == 1 and box.pass_notes == 1 and _state(project) == after
    # once per episode: the next green run gets the ordinary pass note
    box.note_change("x: edited")
    again = box._format_feedback_condition("PlayMode", _data([], 2))
    assert "also pass without" not in again and len(runs) == 3


def test_toolbox_single_file_note_text(monkeypatch, tmp_path):
    project = _project(tmp_path)
    box = _box(monkeypatch, project, green_minimality=True)
    probe, _ = _green_if(project, {"Assets/Scripts/Other.cs", "Assets/Prefabs/Red.prefab"})
    box.minimality.probe, box.minimality.resync = probe, lambda: None
    box.minimality.snapshot()
    _edit_all(project)
    out = box._format_feedback_condition("PlayMode", _data([], 2))
    assert (
        "[harness] The visible tests also pass without your changes to Hack.cs. Those changes "
        "are not needed: undo them (restore the original Hack.cs) before you finish." in out
    )


def test_toolbox_silent_when_needed_or_failing(monkeypatch, tmp_path):
    project = _project(tmp_path)
    box = _box(monkeypatch, project, green_minimality=True)
    probe, _ = _green_if(project, {"Assets/Scripts/Hack.cs", "Assets/Scripts/Other.cs", "Assets/Prefabs/Red.prefab"})
    box.minimality.probe, box.minimality.resync = probe, lambda: None
    box.minimality.snapshot()
    _edit_all(project)
    failing = box._format_feedback_condition(
        "PlayMode", _data([{"fullName": "A.T", "state": "Failed", "message": "boom"}], 2)
    )
    assert "[harness]" not in failing and not box.minimality.done  # only green runs
    assert "[harness]" not in box._format_feedback_condition("PlayMode", _data([], 2))


def test_toolbox_probe_error_gives_no_note(monkeypatch, tmp_path):
    project = _project(tmp_path)
    box = _box(monkeypatch, project, green_minimality=True)

    def boom(mode):
        raise RuntimeError("x")

    box.minimality.probe, box.minimality.resync = boom, lambda: None
    box.minimality.snapshot()
    _edit_all(project)
    after = _state(project)
    assert "[harness]" not in box._format_feedback_condition("PlayMode", _data([], 2))
    assert _state(project) == after


def test_flag_off_is_the_old_behaviour(monkeypatch, tmp_path):
    project = _project(tmp_path)
    on = _box(monkeypatch, project, pass_note=True)
    assert on.minimality is None
    on.note_change("a")
    on._format_feedback_condition(
        "PlayMode", _data([{"fullName": "A.T", "state": "Failed", "message": "boom"}], 2)
    )
    on.note_change("b: edited")
    out = on._format_feedback_condition("PlayMode", _data([], 2))
    assert out.endswith(eg.PASS_NOTE.format(total=2))
    assert "also pass without" not in out


def test_probe_green_reads_a_test_job(tmp_path):
    project = _project(tmp_path)
    answers = {"n": 0}

    class Session:
        workspace = str(project)
        repo_path = "/app"

        def call(self, name, arguments, *, timeout):
            import json

            if name == "read_console":
                return json.dumps({"success": True, "data": []})
            if name == "run_tests":
                return json.dumps({"success": True, "data": {"job_id": "j"}})
            if name == "get_test_job":
                answers["n"] += 1
                return json.dumps({"success": True, "data": _data([], 3)})
            return json.dumps({"success": True})

    box = UnityToolbox(Session(), green_minimality=True)
    assert box._probe_green("PlayMode") is True
    bad = _data([{"fullName": "A.T", "state": "Failed"}], 3)
    Session.call = lambda self, name, arguments, *, timeout: __import__("json").dumps(
        {"success": True, "data": bad if name == "get_test_job" else {"job_id": "j", "items": []}}
    )
    assert box._probe_green("PlayMode") is False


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
    # not an Animator: runtime keys stay; only the garbage vector goes
    other = toolbox_module.strip_unstable(_ANIMATOR, "UnityEngine.Rigidbody2D")
    assert "velocity" in other and "deltaPosition" in other and "bodyRotation" not in other
    # NaN, Inf, big scalars and lists, in nested data
    value = {"a": float("nan"), "b": float("inf"), "c": 2e30, "d": [1.0, 1e31], "e": 3.0,
             "n": {"x": -1e35, "y": 1}, "ok": {"x": 1e29}}
    assert toolbox_module.strip_unstable(value) == {"e": 3.0, "ok": {"x": 1e29}}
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
