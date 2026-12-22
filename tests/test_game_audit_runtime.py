"""Python side of the game_audit runtime layer: trace parsing, invariant logic, peer deviance, metamorphic pairs,
before/after comparison and finding mapping. No Unity involved."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.game_audit.evidence import Finding
from scripts.game_audit.runtime import compare, invariants
from scripts.game_audit.runtime.run import compile_findings
from scripts.game_audit.runtime.trace import Trace, num, project_frame


def step(sc, f, x=10.0, y=5.0, dead=False, gr=True, coins=0, score=0.0, ts=1.0, run=True, end=False, pause=False, **kw):
    return {"k": "s", "sc": sc, "f": f, "x": x, "y": y, "vx": 4.5, "vy": 0, "dead": dead, "gr": gr, "coins": coins,
            "score": score, "ts": ts, "run": run, "scr": "", "end": end, "pause": pause, "cx": x + 2 if isinstance(x, (int, float)) else x, "cy": 9, **kw}


def trace(*records):
    t = Trace()
    for r in records:
        t.add(r)
    return t


def detectors(findings):
    return sorted(f.detector.split(".", 1)[1] for f in findings)


# --- trace parsing ----------------------------------------------------------------------------------

def test_load_skips_truncated_last_line_and_reads_records(tmp_path: Path):
    p = tmp_path / "t.jsonl"
    p.write_text(json.dumps(step("run1", 0)) + "\n" + json.dumps({"k": "meas", "sc": "motion", "key": "jump_rise", "v": 4.7}) +
                 '\n{"k":"s","sc":"run1","f":1,"x":', encoding="utf-8")
    t = Trace.load(p)
    assert len(t.steps["run1"]) == 1
    assert t.meas["motion"]["jump_rise"] == 4.7
    assert t.bad_lines == 1


def test_load_missing_file_is_empty(tmp_path: Path):
    assert Trace.load(tmp_path / "nope.jsonl").steps == {}
    assert Trace.load(None).errors == []


def test_num_reads_nonfinite_strings():
    assert num("NaN") != num("NaN")
    assert num("Infinity") == float("inf")
    assert num("-Infinity") == float("-inf")
    assert num(3) == 3.0


def test_project_frame_skips_engine_and_probe_frames():
    stack = (
        "UnityEngine.Object.Instantiate (UnityEngine.Object) (at <abc>:0)\n"
        "RedRunner.Tests.AuditRuntime.AuditRuntimeTests.Foo () (at Assets/Tests/AuditRuntime/AuditRuntime.cs:10)\n"
        "RedRunner.Collectables.Chest.Collect () (at Assets/Scripts/RedRunner/Collectables/Chest.cs:158)\n"
        "RedRunner.GameManager.Update () (at Assets/Scripts/RedRunner/GameManager.cs:171)\n"
    )
    assert project_frame(stack) == ("Assets/Scripts/RedRunner/Collectables/Chest.cs", 158, "Chest", "Collect")
    assert project_frame("nothing here") == (None, None, None, None)


# --- errors -------------------------------------------------------------------------------------------

def test_exception_becomes_error_anchored_to_first_project_frame_and_is_deduplicated():
    stack = "RedRunner.Collectables.Coin.Collect () (at Assets/Scripts/RedRunner/Collectables/Coin.cs:42)\n"
    err = {"k": "err", "sc": "run1", "f": 10, "type": "Exception", "msg": "NullReferenceException: Object reference not set", "stack": stack}
    t = trace(err, dict(err, f=11), {"k": "err", "sc": "x", "f": 1, "type": "ProbeException", "msg": "boom", "stack": ""})
    found = invariants.error_findings(t)
    errors = [f for f in found if f.severity == "error"]
    assert len(errors) == 1
    a = errors[0].anchor
    assert (a.file, a.line, a.script, a.method) == ("Assets/Scripts/RedRunner/Collectables/Coin.cs", 42, "Coin", "Collect")
    assert errors[0].evidence["count"] == 2
    assert any(f.detector == "runtime.probe_exception" and f.severity == "info" for f in found)


def test_boot_failure_is_error():
    t = trace({"k": "boot", "ok": False, "reason": "no start screen"})
    assert [f.severity for f in invariants.boot_findings(t)] == ["error"]


def test_unfinished_probe_group_is_reported():
    t = trace({"k": "phase", "name": "scenarios", "ev": "begin"}, {"k": "phase", "name": "scenarios", "ev": "end", "wall": 1.0},
              {"k": "phase", "name": "timing", "ev": "begin"})
    names = [f.evidence["group"] for f in invariants.phase_findings(t)]
    assert names == ["timing", "injection", "terrain"]


# --- generic invariants ---------------------------------------------------------------------------------

def test_nan_position_is_error():
    t = trace(step("run1", 0), step("run1", 1, x="NaN"))
    f = invariants.step_invariants(t)
    assert ("nan_position", "error") in [(x.detector.split(".")[1], x.severity) for x in f]


def test_coin_counter_decrease_and_score_decrease():
    t = trace(step("run1", 0, coins=3, score=5), step("run1", 1, coins=2, score=4))
    assert {"coin_decrease", "score_decrease"} <= set(detectors(invariants.step_invariants(t)))


def test_stuck_needs_a_full_window_on_the_ground():
    stuck = [step("run1", i, x=20.0) for i in range(invariants.STUCK_FRAMES + 5)]
    assert "stuck" in detectors(invariants.step_invariants(trace(*stuck)))
    moving = [step("run1", i, x=20.0 + i * 0.1) for i in range(invariants.STUCK_FRAMES + 5)]
    assert "stuck" not in detectors(invariants.step_invariants(trace(*moving)))
    airborne = [step("run1", i, x=20.0, gr=False) for i in range(invariants.STUCK_FRAMES + 5)]
    assert "stuck" not in detectors(invariants.step_invariants(trace(*airborne)))


def test_death_without_end_screen_and_frozen_world():
    no_end = [step("run1", i, dead=i >= 5, end=False) for i in range(400)]
    assert "death_no_end_screen" in detectors(invariants.step_invariants(trace(*no_end)))
    ok = [step("run1", i, dead=i >= 5, end=i >= 80, ts=0.0 if i >= 80 else 1.0, run=i < 80) for i in range(150)]
    assert not {"death_no_end_screen", "end_screen_not_frozen"} & set(detectors(invariants.step_invariants(trace(*ok))))
    moving = [step("run1", i, dead=i >= 5, end=i >= 80, ts=1.0, run=True) for i in range(150)]
    assert "end_screen_not_frozen" in detectors(invariants.step_invariants(trace(*moving)))


def test_forced_death_that_does_not_register_is_error():
    t = trace(step("run1", 0), step("run1", 1), {"k": "meas", "sc": "run1", "key": "forced_death", "v": True})
    f = [x for x in invariants.step_invariants(t) if x.detector.endswith("die_ignored")]
    assert f and f[0].severity == "error"


def test_pause_must_freeze_and_resume():
    frozen = [step("pause", i, x=8.0, ts=0.0, run=False, pause=True) for i in range(10, 30)]
    before = [step("pause", i) for i in range(10)]
    after = [step("pause", i, x=8.0 + (i - 30) * 0.1) for i in range(30, 50)]
    assert not invariants.step_invariants(trace(*before, *frozen, *after)) or "pause_not_freezing" not in detectors(
        invariants.step_invariants(trace(*before, *frozen, *after)))
    moving = [step("pause", i, x=8.0 + i * 0.1, ts=1.0, run=True, pause=True) for i in range(10, 30)]
    assert "pause_not_freezing" in detectors(invariants.step_invariants(trace(*before, *moving, *after)))


def test_motion_measurements():
    t = trace(*[{"k": "meas", "sc": "motion", "key": k, "v": v} for k, v in
                {"settled_grounded": True, "run_dx": 0.0, "jump_left_ground": False}.items()])
    assert {"input_ignored", "jump_ineffective"} <= set(detectors(invariants.motion_findings(t)))


def test_terrain_gap_and_object_growth():
    rows = [{"k": "tr", "step": i, "x": i * 10.0, "ahead": 100.0 if i != 7 else 5.0, "blocks": 3 if i < 25 else 60, "first_x": 0, "first": "Start",
             "tr": 500} for i in range(30)]
    t = trace(*rows)
    f = invariants.terrain_findings(t) + invariants.step_invariants(t)
    assert {"terrain_gap", "object_growth"} <= set(detectors(f))


# --- peer deviance --------------------------------------------------------------------------------------

def inj(fam, obj, block="Middle_9", **res):
    return {"k": "inj", "fam": fam, "block": block, "file": f"Assets/Prefabs/Blocks/{block}.prefab", "obj": obj,
            "hier": f"{block}(Clone)/Enemy/{obj}", "res": res}


def water(i, kills=True):
    return inj("Water", f"Water ({i})", collider=True, inside=kills, above=kills, killed=kills)


def test_one_water_that_does_not_kill_is_flagged_on_its_object_and_prefab():
    rows = [water(i) for i in range(9)] + [water(28, kills=False)]
    f = invariants.injection_findings(trace(*rows))
    assert len(f) == 1
    assert f[0].detector == "runtime.peer_outcome_deviance" and f[0].severity == "warning"
    assert (f[0].anchor.object, f[0].anchor.file) == ("Water (28)", "Assets/Prefabs/Blocks/Middle_9.prefab")
    assert "9 of 10" in f[0].message


def test_whole_family_inert_is_one_finding_without_object():
    f = invariants.injection_findings(trace(*[water(i, kills=False) for i in range(4)]))
    assert [x.detector for x in f] == ["runtime.family_inert"]


def test_small_family_never_deviates():
    f = invariants.injection_findings(trace(water(1), water(2, kills=False)))
    assert f == []


def test_spike_compares_the_killed_flag_not_only_touch():
    spikes = [inj("Spike", f"Spike {i}", collider=True, inside=False, above=True, killed=True) for i in range(5)]
    spikes.append(inj("Spike", "Spike 9", collider=True, inside=False, above=False, killed=False))
    f = invariants.injection_findings(trace(*spikes))
    assert [x.anchor.object for x in f] == ["Spike 9"]


def test_coin_rules():
    rows = [inj("Coin", "Coin 1", delta=1, total=1, hidden_after=True), inj("Coin", "Coin 2", delta=0, total=0, hidden_after=False),
            inj("Coin", "Coin 3", delta=2, total=2, hidden_after=True)]
    f = invariants.injection_findings(trace(*rows))
    assert detectors(f) == ["coin_double_count", "coin_not_counted"]


def test_chest_rules():
    ok = {"opened": True, "n": 5, "min": 4, "max": 6, "collect_tried": 2, "collect_gain": 2}
    rows = [inj("Chest", "c1", **ok), inj("Chest", "c2", **dict(ok, n=9)), inj("Chest", "c3", **dict(ok, opened=False, n=0)),
            inj("Chest", "c4", **dict(ok, collect_gain=0))]
    names = {x.detector.split(".")[1]: x.anchor.object for x in invariants.injection_findings(trace(*rows))}
    assert names == {"chest_count_out_of_range": "c2", "chest_not_opening": "c3", "chest_coins_uncollectable": "c4"}


def test_ground_tile_deviance():
    def tile(i, rest, grounded=True):
        return {"k": "surf", "block": "Middle", "file": "Assets/Prefabs/Blocks/Middle.prefab", "obj": f"Grass ({i})", "hier": f"Middle(Clone)/Grass/Grass ({i})",
                "w": 2.5, "rest": rest, "grounded": grounded, "waited": 20, "dead": False}
    rows = [tile(i, 0.7765) for i in range(10)] + [tile(11, 0.2), tile(12, 2.0, grounded=False)]
    f = invariants.surface_findings(trace(*rows))
    assert sorted(x.detector.split(".")[1] for x in f) == ["ground_tile_height", "ground_tile_not_solid"]


def test_mover_peer_deviance_is_only_info():
    rows = [{"k": "mover", "fam": "Saw", "block": "B", "file": "Assets/Prefabs/Blocks/B.prefab", "obj": f"Saw {i}", "hier": f"B/{i}",
             "d60": 1, "dend": 3.0 if i else 0.0, "path": True, "stopped": False} for i in range(6)]
    f = invariants.mover_findings(trace(*rows))
    assert len(f) == 1 and f[0].severity == "info"


# --- metamorphic -------------------------------------------------------------------------------------------

def test_same_seed_runs_must_match():
    a = [step("run1", i, x=10 + i * 0.1) for i in range(100)]
    b = [step("run1b", i, x=10 + i * 0.1) for i in range(100)]
    assert invariants.same_seed_findings(trace(*a, *b)) == []
    c = [step("run1b", i, x=10 + i * 0.1 + (1.0 if i > 50 else 0.0)) for i in range(100)]
    f = invariants.same_seed_findings(trace(*a, *c))
    assert f and f[0].evidence["frame"] == 51


def test_restart_must_equal_fresh_start():
    fresh = [step("fresh", 44, x=7.24, y=8.1)]
    same = [step("run1_restart", 44, x=7.24, y=8.1)]
    assert invariants.restart_findings(trace(*fresh, *same)) == []
    bad = [step("run1_restart", 44, x=30.0, y=8.1, score=24.0)]
    assert {"x", "score"} <= {x.evidence["field"] for x in invariants.restart_findings(trace(*fresh, *bad))}


def test_fps_independence():
    def row(sc, fps, td, te, x2=16.7, rise=0.0):
        return {"k": "fps", "sc": sc, "fps": fps, "t_death": td, "t_end": te, "x2": x2, "rise": rise}
    ok = [row("run_off_start", f, 2.9, 4.4) for f in (30, 60, 120)]
    assert invariants.fps_findings(trace(*ok)) == []
    bad = ok[:2] + [row("run_off_start", 120, 5.0, 6.5, x2=25.0)]
    f = invariants.fps_findings(trace(*bad))
    assert f and f[0].detector == "runtime.fps_dependent"
    jump = [row("standing_jump", 30, -1, -1, rise=4.7), row("standing_jump", 120, -1, -1, rise=2.0)]
    assert invariants.fps_findings(trace(*jump))


# --- compile errors and before/after ------------------------------------------------------------------------

def test_compile_errors_map_to_file_and_line():
    f = compile_findings(["Assets/Scripts/RedRunner/Collectables/Coin.cs(31,12): error CS1002: ; expected"])
    assert len(f) == 1 and f[0].severity == "error"
    assert (f[0].anchor.file, f[0].anchor.line) == ("Assets/Scripts/RedRunner/Collectables/Coin.cs", 31)
    probe = compile_findings(["Assets/Tests/AuditRuntime/AuditRuntime.cs(5,1): error CS0117: 'GameManager' does not contain 'Foo'"])
    assert probe[0].severity == "warning" and probe[0].anchor.file is None


def test_before_after_reports_changed_measurements_on_the_object():
    before = trace(inj("Water", "Water (3)", collider=True, inside=True, above=True, killed=True),
                   {"k": "meas", "sc": "motion", "key": "jump_rise", "v": 4.77})
    after = trace(inj("Water", "Water (3)", collider=True, inside=False, above=False, killed=False),
                  {"k": "meas", "sc": "motion", "key": "jump_rise", "v": 4.78})
    f = compare.compare(before, after)
    keys = {x.anchor.object for x in f}
    assert keys == {"Water (3)"}   # the jump rise moved by 0.01: inside the tolerance
    assert all(x.severity == "info" and x.detector == "runtime.changed_vs_before" for x in f)
    assert {x.evidence["key"][-1] for x in f} == {"killed"}   # inside/above are flaky and not compared


def test_before_after_reports_new_and_missing_objects_and_new_errors():
    before = trace(inj("Coin", "Coin 1", delta=1, total=1, hidden_after=True))
    err = {"k": "err", "sc": "run1", "f": 1, "type": "Exception", "msg": "boom",
           "stack": "X.Y () (at Assets/Scripts/RedRunner/X.cs:3)"}
    after = trace(inj("Coin", "Coin 2", delta=1, total=1, hidden_after=True), err)
    f = compare.compare(before, after)
    assert any("disappeared" in x.message for x in f) and any("is new" in x.message for x in f)
    new_err = [x for x in f if x.detector == "runtime.new_error_vs_before"]
    assert new_err and new_err[0].severity == "error" and new_err[0].anchor.file == "Assets/Scripts/RedRunner/X.cs"


def test_findings_are_runtime_layer_and_json_roundtrip():
    t = trace(*[water(i) for i in range(9)], water(28, kills=False))
    for f in invariants.all_findings(t):
        assert f.layer == "runtime" and f.detector.startswith("runtime.")
        assert Finding.from_json(f.to_json()).anchor == f.anchor


# --- rules added after the first mutant sweep -----------------------------------------------------------------

def test_inactive_peer_is_flagged_only_when_most_peers_are_on():
    rows = [water(i) for i in range(9)] + [inj("Water", "Water (15)", inactive=True)]
    f = invariants.injection_findings(trace(*rows))
    assert [(x.detector, x.anchor.object) for x in f] == [("runtime.peer_inactive", "Water (15)")]
    many_off = [water(i) for i in range(3)] + [inj("Water", f"Off {i}", inactive=True) for i in range(3)]
    assert invariants.injection_findings(trace(*many_off)) == []


def test_coin_that_is_never_removed_is_flagged_against_peers():
    rows = [inj("Coin", f"Coin {i}", delta=1, total=1, hidden_after=True, removed=True) for i in range(5)]
    rows.append(inj("Coin", "Coin 9", delta=1, total=1, hidden_after=True, removed=False))
    f = invariants.injection_findings(trace(*rows))
    assert [(x.detector, x.anchor.object) for x in f] == [("runtime.coin_not_removed", "Coin 9")]


def drift(i, d, fam="Mace", path=True):
    return {"k": "drift", "fam": fam, "path": path, "block": "B", "file": "Assets/Prefabs/Blocks/B.prefab", "obj": f"{fam} {i}",
            "hier": f"B/{i}", "d": d}


def test_object_that_walks_away_while_peers_stand_still():
    rows = [drift(i, 0.0) for i in range(7)] + [drift(8, 6.0)]
    f = invariants.drift_findings(trace(*rows))
    assert [x.anchor.object for x in f] == ["Mace 8"]
    assert invariants.drift_findings(trace(*[drift(i, 3.0) for i in range(6)])) == []   # the whole family moves: by design


def test_block_width_against_sprite_extent():
    def b(i, width, right):
        return {"k": "binfo", "block": f"Middle_{i}", "file": f"Assets/Prefabs/Blocks/Middle_{i}.prefab", "width": width, "left": 0.0, "right": right}
    rows = [b(i, 25.6, 25.6) for i in range(8)] + [b(9, 51.2, 25.6)]
    f = invariants.block_width_findings(trace(*rows))
    assert [x.anchor.object for x in f] == ["Middle_9"] and f[0].anchor.field == "m_Width"


def test_animator_must_follow_the_dead_flag():
    ok = [step("run1", i, dead=i >= 20, ad=i >= 20) for i in range(60)]
    assert "animator_not_dead" not in detectors(invariants.step_invariants(trace(*ok)))
    bad = [step("run1", i, dead=i >= 20, ad=False) for i in range(60)]
    assert "animator_not_dead" in detectors(invariants.step_invariants(trace(*bad)))


def test_deviant_ground_tile_is_reported_with_the_reason():
    def tile(i, **kw):
        base = {"k": "surf", "block": "Middle", "file": "Assets/Prefabs/Blocks/Middle.prefab", "obj": f"Grass ({i})", "hier": f"M/Grass/{i}", "w": 2.5,
                "rest": 0.7765, "grounded": True, "waited": 20, "dead": False, "dev": False, "layer": 9, "trig": False, "en": True, "act": True}
        return base | kw
    rows = [tile(i) for i in range(10)] + [tile(11, dev=True, trig=True, grounded=False, rest=2.0)]
    f = invariants.surface_findings(trace(*rows))
    assert [x.detector for x in f] == ["runtime.ground_tile_deviant"] and "trigger" in f[0].message


def test_errors_only_inside_unused_standalone_prefabs_are_warnings():
    stack = "RedRunner.Enemies.Saw.OnCollisionExit2D () (at Assets/Scripts/RedRunner/Enemies/Saw.cs:74)\n"
    err = {"k": "err", "f": 5, "type": "Exception", "msg": "UnassignedReferenceException: m_AudioSource", "stack": stack}
    f = invariants.error_findings(trace(dict(err, sc="standalone:Saw 1"), dict(err, sc="inject:Middle_1", msg="Other: x")))
    assert sorted(x.severity for x in f) == ["error", "warning"]


def test_dedupe_merges_repeated_findings_and_counts_them():
    one = invariants.F("x", "warning", invariants.Anchor(file="a", object="o"), "same", n=1)
    merged = invariants.dedupe([one, invariants.F("x", "warning", invariants.Anchor(file="a", object="o"), "same", n=1)])
    assert len(merged) == 1 and merged[0].evidence["count"] == 2


def test_compare_ignores_noisy_chest_fields_and_groups_a_vanished_object():
    chest = lambda gain: inj("Chest", "c", opened=True, n=5, min=4, max=6, collect_tried=2, collect_gain=gain, rep=1)
    assert compare.compare(trace(chest(2)), trace(chest(5))) == []
    before = trace(water(1), water(2))
    after = trace(water(1))
    f = compare.compare(before, after)
    assert len(f) == 1 and "disappeared" in f[0].message and f[0].anchor.object == "Water (2)"
