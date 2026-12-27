"""Harness v8 (frognano/harness/leaf_unity/v8): no Unity, no model."""

import itertools
import json
import re
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano.config import UnityConfig, load_config
from frognano.harness.leaf import LeafAgent, LeafConfig
from frognano.harness.leaf.tool_runner import run_tool
from frognano.harness.leaf_unity.code_asset_graph import CodeAssetGraph
from frognano.harness.leaf_unity.v8 import compile_help, copied, edits, history, messages, place, rounds, saved_values, toolbox, toolset
from frognano.harness.leaf_unity.v8.engine import Engine
from frognano.harness.leaf_unity.v8.environment import V8ChatClient, V8Environment
from frognano.harness.leaf_unity.v8.ledger import Decision, Ledger, Result, compare, digest, log_changes, logged
from frognano.harness.leaf_unity.v8.patches import apply, describe, diff
from frognano.harness.leaf_unity.v8.spacing import respaced
from frognano.harness.leaf_unity.v8.toolbox import Measured, V8Toolbox, reference_candidates, test_details as details

REPO = Path(__file__).resolve().parents[1]

# --- patches --------------------------------------------------------------------------------

TEXT = b"one\r\ntwo\r\nthree\r\nfour\r\nfive\r\n"


def test_two_changes_to_one_file_combine_and_keep_line_ends():
    base = {"A": TEXT}
    first = diff(base, {"A": TEXT.replace(b"two", b"2")})
    second = diff(base, {"A": TEXT.replace(b"five", b"5")})
    both = apply(apply(base, first), second)
    assert both == {"A": b"one\r\n2\r\nthree\r\nfour\r\n5\r\n"}
    assert apply(both, first) == both  # already there


def test_the_same_lines_changed_twice_have_no_answer():
    base = {"A": TEXT}
    mine = apply(base, diff(base, {"A": TEXT.replace(b"two", b"2")}))
    assert apply(mine, diff(base, {"A": TEXT.replace(b"two", b"zwei")})) is None


def test_two_insertions_at_one_place_have_no_answer_and_new_files_come_and_go():
    base = {"A": TEXT}
    mine = {"A": TEXT.replace(b"two\r\n", b"two\r\nx\r\n")}
    assert apply(mine, diff(base, {"A": TEXT.replace(b"two\r\n", b"two\r\ny\r\n")})) is None
    created = diff(base, {"A": TEXT, "B": b"new\n"})
    assert apply(mine, created) == {**mine, "B": b"new\n"}
    assert apply({**mine, "B": b"new\n"}, diff({"A": TEXT, "B": b"new\n"}, base)) == mine
    assert describe(created) == "B (new file)"
    assert describe(diff(base, mine)) == "A (line 3)"


# --- ledger ---------------------------------------------------------------------------------

FAIL = (("T.Spikes", "Violated: alive\nExpected: dead\nActual: alive"),)
MOVED = (("T.Spikes", "Violated: alive\nExpected: dead\nActual: hurt"),)
OTHER = (("T.Jump", "Violated: no jump"),)


def result(failures, total=8):
    return Result(tuple(failures), total)


def test_runs_are_ordered():
    red, green = result(FAIL), result(())
    broken = Result(errors=("Assets/A.cs(1,1): error CS1513: } expected",))
    assert compare(green, red) == "better" and compare(red, red) == "same"
    assert compare(result(MOVED), red) == "moved" and compare(result(OTHER), red) == "worse"
    assert compare(broken, red) == "broken" and broken.rank > result(FAIL * 5).rank
    assert green.green and not broken.green and not Result().green


def test_a_change_made_again_after_it_was_set_aside_stays():
    ledger = Ledger({"A": b"0\n"}, result(FAIL))
    first = ledger.settle({"A": b"1\n"}, result(FAIL))
    assert first.state == {"A": b"0\n"} and len(ledger.aside) == 1
    again = ledger.settle({"A": b"1\n"}, result(FAIL))
    assert again.repeated and again.state == {"A": b"1\n"} and ledger.aside == []


# --- what the tests log ---------------------------------------------------------------------


def keypoint(state, actual="5"):
    """The message of a failing test as the games' TestKit writes it."""
    return "  KEYPOINT_FAILED " + json.dumps(
        {"keypoint": "k", "violated": "hits once", "expected": "1", "actual": actual, "state": state}, separators=(",", ":")
    ) + "\n  Expected: True\n"


def hits(state, actual="5"):
    return result((("T.Cooldown", keypoint(state, actual)),))


def test_the_logged_state_is_read_without_the_clock():
    assert logged(keypoint({"Enemy.cooldown": "0", "frame": "63", "Tick": "5"})) == (("Enemy.cooldown", "0"),)
    for text in ("", "Expected: 1", "KEYPOINT_FAILED {cut", 'KEYPOINT_FAILED {"state":[1]}', "KEYPOINT_FAILED [1]"):
        assert logged(text) == ()


def test_a_changed_log_is_an_effect_and_a_changed_clock_is_not():
    before = hits({"cooldown": "0", "frame": "63"})
    assert compare(hits({"cooldown": "1", "frame": "63"}), before) == "moved"
    assert compare(hits({"cooldown": "0", "frame": "70"}), before) == "same"
    assert compare(hits({"other": "1"}), before) == "same"  # nothing to compare with
    assert log_changes(before, hits({"cooldown": "1"})) == [("T.Cooldown", "cooldown", "0", "1")]
    # More failing tests stay worse, whatever the log says.
    more = Result((*hits({"cooldown": "1"}).failures, *OTHER), 8)
    assert compare(more, before) == "worse"


# --- engine ---------------------------------------------------------------------------------

FILES = {
    "Assets/A.cs": b"class A\n{\n  a = bad;\n  // one\n  // two\n  b = bad;\n  // three\n  // four\n  c = ok;\n}\n",
    "Assets/P.prefab": b"p: bad\n",
}


class FakeToolbox:
    """Unity as a function of the files: `rule(text of every file) -> Result`."""

    def __init__(self, project: Path, rule):
        self.session = SimpleNamespace(workspace=project, repo_path="/app")
        self.rule, self.test_timeout, self.minimality, self.line_notes = rule, 5, None, None
        self.runs, self.delay, self.names = [], 0.0, V8Toolbox.names
        self.context, self.finding_fixes, self.gate = "", False, None

    def _text(self):
        return "".join(p.read_text() for p in sorted((self.session.workspace / "Assets").rglob("*")) if p.is_file())

    def measure(self, mode, names=None, *, scripts_changed=True, started=None, record=True):
        text = self._text()
        if started:
            started()
        if self.gate is not None and record:
            self.gate.wait(5)
        time.sleep(self.delay)
        found = self.rule(text)
        self.runs.append((text, tuple(names or ()), record))
        if names and found.compiles:
            found = Result(tuple(f for f in found.failures if f[0] in names), len(names))
        items = tuple({"fullName": n, "message": m, "stackTrace": ""} for n, m in found.failures)
        return Measured(found, mode, items, 0.1)

    def compile_errors_now(self):
        return list(self.rule(self._text()).errors)

    def _call(self, name, request):
        return {"data": {"found": False}}

    def mark_dirty(self):
        pass

    def project_model(self):
        return None

    def mark_lines(self, measured):
        pass

    def facts(self, measured):
        return []

    _localize = staticmethod(lambda text: text)
    failing = V8Toolbox.failing


@pytest.fixture
def project(tmp_path):
    for rel, data in FILES.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(data)
    return tmp_path


def engine_for(project, rule, **options):
    engine = Engine(FakeToolbox(project, rule), **options)
    engine.begin()
    return engine


def edit(project, old, new, rel="Assets/A.cs"):
    path = project / rel
    text = path.read_text()
    assert text.count(old) == 1, (old, text)
    path.write_text(text.replace(old, new))


def think(engine):
    """The model thinks until the harness has nothing left to do."""
    engine.think_start()
    until = time.monotonic() + 5
    while engine._thread is not None and time.monotonic() < until:
        time.sleep(0.002)
    engine.think_end()


def closed(text):
    """A fault with two places: one repair alone shows nothing. A wrong change hides the repair."""
    good = "a = good" in text and "b = good" in text and "c = wrong" not in text
    return result(() if good else FAIL)


def inverse(text):
    """One repair alone makes it worse."""
    done = ("a = good" in text) + ("b = good" in text)
    if done == 2 and "c = wrong" not in text:
        return result(())
    return result((*FAIL, *OTHER) if done == 1 else FAIL)


def independent(text):
    failures = [] if "a = good" in text else [*FAIL]
    if "b = good" not in text or "c = wrong" in text:
        failures += OTHER
    return result(failures)


EDITS = {"A": ("a = bad", "a = good"), "B": ("b = bad", "b = good"), "W": ("c = ok", "c = wrong")}


@pytest.mark.parametrize("rule", [closed, inverse, independent])
@pytest.mark.parametrize("order", ["AB", "BA", "AWB", "BWA", "WAB", "WBA"])
@pytest.mark.parametrize("asked", [True, False])
def test_every_order_of_two_repairs_and_a_wrong_change_ends_green(project, rule, order, asked):
    engine = engine_for(project, rule)
    for step in order:
        if engine.over:
            break
        old, new = EDITS[step]
        if old not in (project / "Assets/A.cs").read_text():
            continue
        edit(project, old, new)
        if asked:
            engine.report(asked=True)
            think(engine)
        else:
            think(engine)
            engine.report(asked=False)
    assert engine.finish_round(100) and engine.over
    text = (project / "Assets/A.cs").read_text()
    assert "a = good" in text and "b = good" in text and "wrong" not in text


def cooldown(text):
    """Two places; the first one shows only in what the test logs."""
    a, b = "a = good" in text, "b = good" in text
    return result(()) if a and b and "junk" not in text else hits({"Enemy.cooldown": "1" if a else "0", "frame": "9"})


def test_a_failing_test_shows_what_it_logged(project):
    engine = engine_for(project, cooldown)
    assert "Logged when Cooldown failed: Enemy.cooldown = 0" in engine.describe(engine.current())


def test_a_change_that_only_the_log_shows_stays_and_the_model_is_told_what_changed(project):
    engine = engine_for(project, cooldown)
    edit(project, *EDITS["A"])
    note = engine.report(asked=True)
    assert "the same 1 test fails as before it. Logged values: Cooldown: Enemy.cooldown 0 -> 1. Change kept." in note
    assert "a = good" in (project / "Assets/A.cs").read_text() and engine.ledger.aside == []
    edit(project, *EDITS["B"])
    assert messages.GREEN in engine.report(asked=True)


def test_a_right_change_is_not_held_back_by_a_wrong_one_in_another_file(project):
    """As in mp-dev-04: both made in one turn, no test result changed."""
    engine = engine_for(project, lambda text: closed(text.replace("p: junk", "c = wrong")))
    edit(project, *EDITS["A"])
    edit(project, "p: bad", "p: junk", rel="Assets/P.prefab")
    engine.report(asked=True)
    assert sorted(p.paths[0] for p in engine.ledger.aside) == ["Assets/A.cs", "Assets/P.prefab"]
    edit(project, *EDITS["B"])
    engine.report(asked=True)
    think(engine)
    assert engine.finish_round(100)
    assert "p: bad" in (project / "Assets/P.prefab").read_text()


def two_files(text):
    return independent(text.replace("p: junk", "c = wrong"))


@pytest.mark.parametrize("asked", [True, False])
def test_a_wrong_file_that_came_in_with_a_better_result_is_dropped(project, asked):
    """The right change turns a test green, so both files are kept; the wrong one holds back the last test."""

    def told():
        if not asked:
            think(engine)
        return engine.report(asked=asked)

    engine = engine_for(project, two_files)
    edit(project, *EDITS["A"])
    edit(project, "p: bad", "p: junk", rel="Assets/P.prefab")
    assert "7/8 visible tests pass (before: 6/8 visible tests pass). Change kept." in told() and "p: junk" in (project / "Assets/P.prefab").read_text()
    think(engine)
    edit(project, *EDITS["B"])
    told()
    think(engine)
    assert engine.finish_round(50)
    assert "p: bad" in (project / "Assets/P.prefab").read_text() and "a = good" in (project / "Assets/A.cs").read_text()
    assert engine.ledger.stats["dropped"] == 1
    assert all("Assets/P.prefab" not in patch.paths for patch in engine.ledger.aside)


def test_the_model_is_told_which_file_was_dropped_and_right_files_stay(project):
    """Three failing tests: the wrong file breaks one of them, the right one repairs another."""
    more = (("T.Coins", "Violated: no coin"),)

    def rule(text):
        failures = [] if "a = good" in text else [*FAIL, *OTHER]
        return result((*failures, *more, *((("T.Fall", "Violated: falls"),) if "p: junk" in text else ())))

    engine = engine_for(project, rule)
    edit(project, *EDITS["A"])
    edit(project, "p: bad", "p: junk", rel="Assets/P.prefab")
    engine.report(asked=True)
    think(engine)
    note = engine.report(asked=False)
    assert "without the earlier change to Assets/P.prefab (line 1)" in note and "7/8 visible tests pass" in note
    assert "a = good" in (project / "Assets/A.cs").read_text() and "p: bad" in (project / "Assets/P.prefab").read_text()


def test_dropping_files_can_be_switched_off(project):
    engine = engine_for(project, two_files, drop_files=False)
    edit(project, *EDITS["A"])
    edit(project, "p: bad", "p: junk", rel="Assets/P.prefab")
    engine.report(asked=True)
    think(engine)
    assert engine.stats["trials"] == 0


def test_a_wrong_change_that_moved_the_log_is_left_out_again(project):
    def rule(text):
        good = "a = good" in text and "b = good" in text and "p: junk" not in text
        return result(()) if good else hits({"cooldown": "7" if "p: junk" in text else "0"})

    engine = engine_for(project, rule)
    edit(project, "p: bad", "p: junk", rel="Assets/P.prefab")
    assert "cooldown 0 -> 7. Change kept." in engine.report(asked=True)
    for step in "AB":
        edit(project, *EDITS[step])
        engine.report(asked=True)
        think(engine)
    assert engine.finish_round(100)
    assert "p: bad" in (project / "Assets/P.prefab").read_text()


def test_the_message_of_a_combination_names_what_it_left_out(project):
    state = {rel: data for rel, data in FILES.items()}
    ledger = Ledger(state, hits({"cooldown": "0"}))
    ledger.settle({**state, "Assets/P.prefab": b"p: junk\n"}, hits({"cooldown": "7"}))
    changed = {**ledger.base, "Assets/A.cs": FILES["Assets/A.cs"].replace(b"a = bad", b"a = good")}
    trial = next(t for t in ledger.trials(changed, hits({"cooldown": "7"})) if t.left_out)
    note = messages.decision(ledger.win(trial, result(FAIL[:0])), hits({"cooldown": "7"}), ledger.origin_result)
    assert "without the earlier change to Assets/P.prefab (line 1)" in note


# --- everything the tests give reaches the model ---------------------------------------------


def ran(name, file, hits):
    return SimpleNamespace(name=name, file=file, hits=hits, first=min(hits), calls=hits[min(hits)])


def test_the_functions_a_test_names_are_shown_with_how_often_they_ran():
    text = keypoint({"Health": "100"}).replace('"state"', '"rules":["Rules.Damage","Health.Take","Other.Gone"],"state"')
    methods = (ran("Rules.Damage", "Assets/R.cs", {9: 1, 10: 1}), ran("Health.Take", "Assets/H.cs", {23: 0, 24: 0}))
    rows = details([{"fullName": "T.Hit", "message": text}, {"fullName": "T.Cool", "message": text}], methods)
    assert rows == [
        "Logged when Hit, Cool failed: Health = 100",
        "Functions named by Hit, Cool: Rules.Damage (Assets/R.cs:9) ran 1 time in the failing tests; "
        "Health.Take (Assets/H.cs:23) ran 0 times in the failing tests; Other.Gone.",
    ]


def test_nothing_a_test_logged_or_printed_is_left_out():
    many = {f"v{i}": str(i) for i in range(20)}
    items = [{"fullName": f"T.N{n}", "message": keypoint({**many, "n": str(n)})} for n in range(5)]
    items.append({"fullName": "T.Boom", "message": "x " * 400, "output": "\n".join(f"line {i}" for i in range(50)),
                  "stackTrace": "at A.B () in Assets/A.cs:3\nat UnityEngine.Z ()\nat C.D () in Assets/C.cs:9"})
    text = "\n".join(details(items, ()))
    assert text.count("Logged when") == 5 and "v19 = 19" in text
    assert "Whole message of Boom" in text and "Assets/C.cs:9" in text and "UnityEngine.Z" not in text
    assert "(last 40 lines, 10 before them)" in text and "line 49" in text and "line 9\n" not in text


def test_the_model_is_told_whether_the_lines_it_changed_ran(project):
    engine = engine_for(project, closed, revert=False)
    plain = engine.toolbox.measure
    hits = {3: 2, 9: 0}
    engine.toolbox.measure = lambda *a, **k: replace(plain(*a, **k), methods=(ran("A.Run", "Assets/A.cs", hits),))
    edit(project, *EDITS["A"])
    assert "[harness] Changed lines in the failing tests: Assets/A.cs:3 ran 2 times." in engine.report(asked=True)
    edit(project, *EDITS["W"])
    assert "Changed lines in the failing tests: Assets/A.cs:9 ran 0 times." in engine.report(asked=True)


# --- unity.v8_off: [revert]: only the model changes the files during a chat ---------------------


@pytest.mark.parametrize("rule", [closed, inverse, independent])
@pytest.mark.parametrize("order", ["AB", "BA", "AWB", "BWA", "WAB", "WBA"])
@pytest.mark.parametrize("asked", [True, False])
def test_without_reverting_the_files_stay_as_the_model_left_them(project, rule, order, asked):
    engine = engine_for(project, rule, revert=False)
    path = project / "Assets/A.cs"
    for step in order:
        if engine.over:
            break
        edit(project, *EDITS[step])
        mine = path.read_text()
        think(engine)
        said = engine.report(asked=asked)
        assert "reverted" not in said and "retest" not in said and "written to the files" not in said
        assert engine.over or path.read_text() == mine
    assert engine.over or engine.finish_round(100)
    assert "a = good" in path.read_text() and "b = good" in path.read_text() and "c = wrong" not in path.read_text()


def test_without_reverting_the_model_is_told_what_its_change_did(project):
    engine = engine_for(project, inverse, revert=False)
    edit(project, *EDITS["W"])
    said = engine.report(asked=True)
    assert "(line 9) was compiled and tested: 7/8 visible tests pass, the same 1 test fails as before it. No logged value changed. The change is still in the files." in said
    edit(project, *EDITS["A"])
    said = engine.report(asked=True)
    assert "(line 3): 6/8 visible tests pass (before: 7/8 visible tests pass). Difference: fails only with it: Jump." in said


def test_without_reverting_a_better_combination_is_told_and_the_next_chat_starts_from_it(project):
    def rule(text):  # the wrong change hides the first repair; another fault stays
        return result(OTHER if "a = good" in text and "c = wrong" not in text else (*FAIL, *OTHER))

    engine = engine_for(project, rule, revert=False)
    for step in "WA":
        edit(project, *EDITS[step])
        said = engine.report(asked=True)
    mine = (project / "Assets/A.cs").read_text()
    think(engine)
    said = engine.report(asked=False)
    assert "Also tested: the same files without the change to Assets/A.cs (line 9): 7/8 visible tests pass. The files were not changed." in said
    assert (project / "Assets/A.cs").read_text() == mine
    engine.finish_round(100)
    engine.next_round()
    text = (project / "Assets/A.cs").read_text()
    assert "a = good" in text and "c = ok" in text


def test_the_prompts_say_what_happens_to_an_edit():
    assert messages.system(True) == messages.SYSTEM and "Reverted" in messages.SYSTEM
    off = messages.system(False) + messages.task(True, False) + messages.task(False, False)
    assert "Your edits stay in the files" in off and off.count("your edits stay in the files") == 2
    assert "Reverted" not in off and "without risk" not in off
    assert messages.task(True, True) == messages.TASK_SHORT and messages.task(False, True) == messages.TASK


def test_green_ends_the_task_and_later_damage_is_not_handed_in(project):
    engine = engine_for(project, closed)
    edit(project, *EDITS["A"])
    edit(project, *EDITS["B"])
    assert messages.GREEN in engine.report(asked=True)
    (project / "Assets/A.cs").write_text("broken {")
    assert engine.finish_round(100)
    assert "b = good" in (project / "Assets/A.cs").read_text()


def played_on(project, rule=closed, **options):
    engine = engine_for(project, rule, revert=False, green_stop=False, **options)
    for step in "WAB":
        edit(project, *EDITS[step])
    return engine


def surplus(text):
    """Both repairs are needed; the visible tests do not see the wrong change."""
    return result(() if "a = good" in text and "b = good" in text else FAIL)


def test_without_green_stop_the_model_goes_on_and_its_own_cleanup_is_handed_in(project):
    """mp-dev-03: the task ended at 8/8 with a wrong line still in the files."""
    engine = played_on(project, surplus)
    said = engine.report(asked=True)
    assert "8/8 visible tests pass (before: 7/8 visible tests pass). Change kept." in said
    assert messages.GREEN not in said and not engine.over
    assert "c = wrong" in (project / "Assets/A.cs").read_text()  # the harness takes nothing out
    edit(project, "c = wrong;", "c = ok;")
    said = engine.report(asked=True)
    assert "(line 9) was compiled and tested: 8/8 visible tests pass, as before it. The change is still in the files." in said
    assert engine.finish_round(100)
    text = (project / "Assets/A.cs").read_text()
    assert "c = ok" in text and "a = good" in text and "b = good" in text


def test_without_green_stop_the_last_state_that_passed_is_handed_in_when_the_model_ends_red(project):
    engine = played_on(project, surplus)
    engine.report(asked=True)
    edit(project, "c = wrong;", "c = ok;")
    engine.report(asked=True)
    edit(project, "a = good;", "a = worse;")
    engine.report(asked=True)
    think(engine)
    assert "a = worse" in (project / "Assets/A.cs").read_text()
    assert engine.finish_round(100)
    text = (project / "Assets/A.cs").read_text()
    assert "a = good" in text and "c = ok" in text


def test_without_green_stop_a_combination_that_passes_is_told_and_not_written(project):
    engine = played_on(project, lambda text: result(() if "c = wrong" not in text and "b = good" in text else FAIL))
    engine.report(asked=True)
    edit(project, "// one", "// 1")
    engine.report(asked=True)
    mine = (project / "Assets/A.cs").read_text()
    think(engine)
    engine.report(asked=False)
    assert (project / "Assets/A.cs").read_text() == mine and not engine.over


def test_without_green_stop_no_new_chat_starts_on_a_project_that_passes(project, monkeypatch, tmp_path_factory):
    chat = [[change(project, "A"), change(project, "B")], [("run_tests", {})], [LOOK]]
    engine, models, trajectory, _ = play(project, monkeypatch, closed, [chat], tmp_path_factory, revert=False, green_stop=False)
    assert len(models) == 1 and len(models[0].seen) == 4 and trajectory["final_message"] == "done"
    assert trajectory["fresh_attempt"]["records"][0]["failing"] == 0 and engine.record()["green_sec"] is not None


def test_green_from_the_start_says_nothing(project):
    engine = engine_for(project, lambda text: result(()))
    assert not engine.over
    edit(project, *EDITS["A"])
    assert messages.GREEN not in engine.report(asked=True) and not engine.over


def test_nothing_is_told_while_the_model_keeps_editing_and_edits_do_not_wait_for_the_run(project):
    engine = engine_for(project, closed)
    toolbox = engine.toolbox
    toolbox.gate = threading.Event()
    edit(project, *EDITS["W"])
    engine.think_start()
    until = time.monotonic() + 2
    while engine._importing or engine._thread is None or not engine._thinking:
        assert time.monotonic() < until
        time.sleep(0.002)
    time.sleep(0.02)
    engine.wait_to_edit("Assets/A.cs")  # the tests are running, the files are read
    assert engine._thread is not None
    edit(project, "c = wrong", "c = ok2")
    assert engine.report(asked=False) == ""
    toolbox.gate.set()
    think(engine)
    note = engine.report(asked=False)
    assert "Change reverted, queued for a retest with later edits." in note and "c = ok;" in (project / "Assets/A.cs").read_text()


def test_the_models_files_are_back_after_a_combination_that_fails(project):
    engine = engine_for(project, lambda text: result(FAIL if "p: good" in text else FAIL))
    edit(project, *EDITS["A"])
    engine.report(asked=True)
    edit(project, *EDITS["W"])
    before = (project / "Assets/A.cs").read_bytes()
    think(engine)
    assert engine.stats["trials"] >= 1
    assert (project / "Assets/A.cs").read_bytes() == before


def test_a_better_state_is_kept_when_the_next_change_spoils_it(project):
    engine = engine_for(project, independent)
    edit(project, *EDITS["A"])
    think(engine)  # 1 failure left; the model edits on without looking
    edit(project, "a = good", "a = worse")
    note = engine.report(asked=True)
    assert "a = good" in (project / "Assets/A.cs").read_text()
    assert "7/8 visible tests pass" in note


def broken_rule(text):
    if "{{" in text:
        return Result(errors=("Assets/A.cs(3,3): error CS0103: The name 'q' does not exist in the current context",))
    return closed(text)


def test_code_that_does_not_compile_is_told_at_once_and_goes_back_after_three_tries(project):
    engine = engine_for(project, broken_rule)
    edit(project, *EDITS["A"])
    assert engine.after_edits() == ""  # compiles: this is the state to go back to
    for number in range(3):
        edit(project, "// one", f"// one {{{{{number}") if number == 0 else edit(project, f"{{{{{number - 1}", f"{{{{{number}")
        note = engine.after_edits()
        assert "Compile errors (tests not run)" in note and "No script of the project declares `q`" in note
    assert "Files restored to the last version that compiles." in note
    text = (project / "Assets/A.cs").read_text()
    assert "a = good" in text and "{{" not in text


def test_a_lost_run_is_not_a_result(project):
    engine = engine_for(project, closed)
    engine.toolbox.measure = lambda *a, **k: None
    edit(project, *EDITS["A"])
    assert engine.report(asked=True).startswith("ERROR")
    assert "a = good" in (project / "Assets/A.cs").read_text()


def test_nothing_changed_since_the_last_run(project):
    engine = engine_for(project, closed)
    runs = len(engine.toolbox.runs)
    assert "The files are the same as in the last test run, so the result is the same: 7/8" in engine.report(asked=True)
    assert len(engine.toolbox.runs) == runs


# --- tools ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name, arguments, meant",
    [
        ("read_file", {"path": "A.cs"}, ("Read", {"file_path": "A.cs"})),
        ("Read", {"file_path": "A.cs", "start_line": 5, "end_line": 9}, ("Read", {"file_path": "A.cs", "offset": 5, "limit": 5})),
        ("Glob", {"pattern": "**/*.cs"}, ("Search", {"query": "**/*.cs"})),
        ("grep", {"pattern": "Die", "path": "Assets"}, ("Search", {"query": "Die", "path": "Assets"})),
        ("Bash", {"command": 'cd /app && run_tests(mode="EditMode")'}, ("run_tests", {})),
        ("Bash", {"command": "cd /app && run_tests --mode PlayMode 2>&1 | tail"}, ("run_tests", {})),
        ("Bash", {"command": "cd /app && git diff"}, ("Changes", {})),
        ("run_tests", {"mode": "PlayMode"}, ("run_tests", {})),
        ("manage_prefabs", {"action": "get_info"}, None),
    ],
)
def test_a_call_by_another_name_is_understood(name, arguments, meant):
    assert toolset.understand(name, arguments) == meant


def test_a_shell_search_for_the_tests_is_still_a_shell_command():
    command = {"command": "grep -rn run_tests Assets"}
    assert toolset.understand("Bash", command) == ("Bash", command)


PREFAB = """%YAML 1.1
--- !u!1 &10
GameObject:
  m_Component:
  - component: {fileID: 11}
  m_Name: Spike Up
--- !u!60 &11
PolygonCollider2D:
  m_GameObject: {fileID: 10}
  m_IsTrigger: 1
"""


def test_search_names_the_object_a_line_belongs_to(project):
    from frognano.harness.leaf_unity.consistency import ProjectModel

    (project / "Assets/Spike.prefab").write_text(PREFAB)
    model = ProjectModel(project)
    found = toolset.search(model, {"query": "m_IsTrigger"}, "/app")
    assert "Assets/Spike.prefab:10: m_IsTrigger: 1   ('Spike Up', PolygonCollider2D)" in found
    assert "Assets/Spike.prefab" in toolset.search(model, {"query": "spike"}, "/app")
    assert toolset.search(model, {"query": "*.cs"}, "/app") == "Assets/A.cs"
    assert "1 matching line" in toolset.search(model, {"query": r"a = b\|zzz", "path": "/app/Assets/A.cs"}, "/app")
    assert "is outside" in toolset.search(model, {"query": "x", "path": "../.."}, "/app")
    assert "Nothing in" in toolset.search(model, {"query": "q(("}, "/app")


SCENE = """%YAML 1.1
--- !u!114 &290
MonoBehaviour:
  m_Script: {fileID: 11500000, guid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa, type: 3}
  m_Hero: {fileID: 0}
--- !u!114 &292 stripped
MonoBehaviour:
  m_Script: {fileID: 11500000, guid: bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb, type: 3}
"""


def test_an_empty_reference_lists_the_objects_of_its_type(project):
    from frognano.harness.leaf_unity.consistency import ProjectModel

    for name, guid, text in [
        ("Manager", "a" * 32, "class Manager : MonoBehaviour { private Hero m_Hero; }"),
        ("Hero", "c" * 32, "abstract class Hero : MonoBehaviour { }"),
        ("RedHero", "b" * 32, "class RedHero : Hero { }"),
    ]:
        (project / f"Assets/{name}.cs").write_text(text)
        (project / f"Assets/{name}.cs.meta").write_text(f"guid: {guid}\n")
    (project / "Assets/Play.unity").write_text(SCENE)
    offer = reference_candidates(ProjectModel(project), "Manager", "m_Hero", "Assets/Play.unity")
    assert "{fileID: 292} (RedHero)" in offer and "290" not in offer


def test_the_hint_of_an_exception_does_not_send_the_model_elsewhere(monkeypatch):
    """mp-dev-05: LFM3 copied "its cause can be somewhere else" and searched 14 steps for code that did not exist."""
    from frognano.harness.leaf_unity.v8 import toolbox as v8_toolbox

    finding = SimpleNamespace(kind="exception_frame", text="NullReferenceException is thrown in A.Start.", template="")
    monkeypatch.setattr(v8_toolbox.consistency, "check", lambda *a, **k: [finding])
    box = SimpleNamespace(
        project_model=lambda: None, context="", finding_fixes=False, strict_checks=False, checks={}, _localize=lambda text: text
    )
    found = Measured(result(FAIL), "PlayMode", ({"fullName": "T.Spikes", "message": "m", "stackTrace": ""},), 0.1)
    assert V8Toolbox.facts(box, found) == ["NullReferenceException is thrown in A.Start."]


# --- compile help ---------------------------------------------------------------------------


def test_a_static_member_shows_the_right_call():
    error = (
        "Assets/G.cs(2,5): error CS0176: Member 'Object.FindObjectOfType<Character>()' cannot be accessed with an "
        "instance reference; qualify it with a type name instead"
    )
    text = compile_help.explain([error], {"Assets/G.cs": "a\nx.FindObjectOfType<Character>();"}, lambda **_: {})
    assert "line 2: x.FindObjectOfType<Character>();" in text
    assert "`UnityEngine.Object.FindObjectOfType<Character>()`" in text


def test_lookups():
    scripts = {"Assets/G.cs": "class G\n{\n  private Character m_Main;\n}"}
    known = {
        "get_type": {"found": True, "members": {"methods": ["AddForce", "MovePosition"], "properties": ["velocity"]}},
        "get_member": {"found": True, "overloads": [{"signature": "void AddForce(Vector2 force)"}]},
    }

    def explain(text):
        return compile_help.explain([f"Assets/X.cs(1,1): error {text}"], scripts, lambda **r: known[r["action"]])

    assert "declared in Assets/G.cs:3 (private)" in explain("CS0103: The name 'm_Main' does not exist in the current context")
    assert "similar name: velocity" in explain("CS1061: 'Rigidbody2D' does not contain a definition for 'velocty' and no")
    assert "AddForce(Vector2 force)" in explain("CS1501: No overload for method 'Rigidbody2D.AddForce' takes 3 arguments")
    assert "`transform` is an instance member of `Component`" in explain("CS0120: An object reference is required for the non-static field 'Component.transform'")
    count = compile_help.explain(["Assets/X.cs(1,1): error CS1513: } expected"], {"Assets/X.cs": 'class X { void A() { s = "}"; '}, None)
    assert "2 `{` and 0 `}`" in count


# --- the whole loop, with a scripted model ----------------------------------------------------


class Runtime:
    """The container's tools, run on the project folder."""

    logger = None

    def __init__(self, project, monkeypatch):
        self.project, self.task = project, {"repo_path": str(project), "instruction": "Bug report: spikes."}
        monkeypatch.chdir(project)

    def copy_to_container(self, source, target):
        if str(target).endswith(".json"):
            self.request = json.loads(Path(source).read_text(encoding="utf-8"))

    def run(self, command, timeout, workdir):
        return run_tool(self.request["tool"], self.request["args"]), 0

    def get_patch(self):
        return ""

    def get_task_instruction(self):
        return self.task["instruction"]


class Model:
    def __init__(self, turns, pause=0.05):
        self.turns, self.pause, self.seen = list(turns), pause, []

    def complete(self, messages_, *, tools):
        assert [t["function"]["name"] for t in tools] == ["Read", "Search", "Edit", "run_tests"]
        self.seen.append(json.loads(json.dumps(messages_)))
        time.sleep(self.pause)
        calls = [
            SimpleNamespace(id=f"c{i}", function=SimpleNamespace(name=n, arguments=json.dumps(a)))
            for i, (n, a) in enumerate(self.turns.pop(0) if self.turns else [])
        ]
        message = SimpleNamespace(content="" if calls else "done", tool_calls=calls or None)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason="stop")], usage=SimpleNamespace(total_tokens=10)
        )


def change(project, step):
    old, new = EDITS[step]
    return ("Edit", {"file_path": str(project / "Assets/A.cs"), "old_string": old, "new_string": new})


def play(project, monkeypatch, rule, chats, tmp_path_factory, **options):
    engine = engine_for(project, rule, **options)
    engine.toolbox.session.repo_path = str(project)
    monkeypatch.setattr("frognano.harness.leaf_unity.v8.toolset.search", lambda *a: "found")
    runtime, models = Runtime(project, monkeypatch), []

    def run(instruction, seconds, shift):
        environment = V8Environment(runtime, engine=engine, instruction=instruction, repeat_cut=3)
        model = Model(chats[len(models)] if len(models) < len(chats) else [])
        models.append(model)
        agent = LeafAgent(LeafConfig(model="m", base_url="x", api_key="x", max_steps=20), client=model)
        agent.client = V8ChatClient(model, environment=environment)
        return agent.run(environment, instance_id="t", seed=0), 0.0

    folder = tmp_path_factory.mktemp("out")
    trajectory = rounds.run_rounds(
        engine, run, lambda: rounds.instruction(engine, "Bug report: spikes.", "/app"), limit=600, most=3, folder=folder, seed=0
    )
    return engine, models, trajectory, folder


LOOK = ("Search", {"query": "Die"})


def test_half_a_repair_is_set_aside_and_comes_back_with_the_other_half(project, monkeypatch, tmp_path_factory):
    chat = [[change(project, "A")], [LOOK], [LOOK], [change(project, "B")], [LOOK], [LOOK], [LOOK]]
    engine, models, trajectory, _ = play(project, monkeypatch, closed, [chat], tmp_path_factory)
    assert engine.over and len(models) == 1 and trajectory["exit_reason"] == "agent"
    told = models[0].seen[2][-1]["content"]  # after the first turn without an edit
    assert "Test run after your last edit:" in told and "With your change to Assets/A.cs (line 3): 7/8 visible tests pass. Without it: 7/8" in told
    assert "Difference: no test result or logged value changed. Change reverted" in told
    assert "[harness] Assets/A.cs now:\n1. class A\n2. {\n3.   a = bad;" in told
    assert engine.stats["combined"] == 1 and len(models[0].seen) < 7
    assert trajectory["final_message"] == messages.GREEN
    text = (project / "Assets/A.cs").read_text()
    assert "a = good" in text and "b = good" in text


@pytest.mark.parametrize("breaks", [False, True])
def test_a_project_that_passes_from_the_start_keeps_what_the_model_made(project, monkeypatch, tmp_path_factory, breaks):
    """A wish that no test measures: a request typed by a person, or a message after a run that passed."""
    def rule(text):
        return result(FAIL if breaks and "a = good" in text else ())

    chat = [[change(project, "A")], [("run_tests", {})]]
    _, models, trajectory, _ = play(project, monkeypatch, rule, [chat], tmp_path_factory, green_stop=False, revert=False)
    assert "a = good" in (project / "Assets/A.cs").read_text()
    assert len(models) == 1 and trajectory["exit_reason"] == "agent"


def test_without_best_the_last_state_is_handed_in_even_when_tests_fail(project, monkeypatch, tmp_path_factory):
    def rule(text):
        return result((*FAIL, *OTHER) if "a = good" in text else FAIL)

    options = {"green_stop": False, "revert": False, "best": False}
    _, models, trajectory, _ = play(project, monkeypatch, rule, [[[change(project, "A")]]], tmp_path_factory, **options)
    assert "a = good" in (project / "Assets/A.cs").read_text() and len(models) == 1
    assert trajectory["fresh_attempt"]["records"][0]["failing"] == len((*FAIL, *OTHER))


def test_a_cancelled_run_ends_without_tests_and_keeps_the_files(project, tmp_path_factory):
    engine = engine_for(project, independent)
    engine.begin()
    path, before = project / "Assets/A.cs", engine.stats["runs"]
    edited = path.read_text() + "// half an idea\n"

    def run(instruction, seconds, shift):
        path.write_text(edited)
        return {"exit_reason": "cancelled", "n_steps": 1}, 0.0

    trajectory = rounds.run_rounds(engine, run, lambda: "", limit=600, most=3, folder=tmp_path_factory.mktemp("out"), seed=0)
    assert engine.stats["runs"] == before and path.read_text() == edited
    assert trajectory["fresh_attempt"]["second_attempts"] == 0


def test_the_next_round_goes_on_from_the_best_state(project, monkeypatch, tmp_path_factory):
    chats = [[[change(project, "A")], [LOOK]], [[change(project, "B")], [("run_tests", {})]]]
    engine, models, trajectory, folder = play(project, monkeypatch, independent, chats, tmp_path_factory)
    assert engine.over and len(models) == 2
    second = models[1].seen[0][1]["content"]
    assert f"---\n{messages.NOTEBOOK_HEAD}\nChanges kept (6/8 visible tests pass before, 7/8 visible tests pass now):" in second
    assert f"\n---\n{messages.TEST_RESULT_HEAD}\n" in second
    assert "- Assets/A.cs line 3: `a = bad;` -> `a = good;`" in second and "Changes tested earlier" not in second
    assert "Work on" not in second and "keeps the best version of the project" in second and "four tools" not in second
    assert trajectory["fresh_attempt"]["second_attempts"] == 1
    assert json.loads((folder / "trajectory_seed-0.attempt1.json").read_text())["round"]["failing"] == 1


def test_a_round_without_success_starts_again_from_the_given_project(project, monkeypatch, tmp_path_factory):
    engine, models, trajectory, _ = play(project, monkeypatch, closed, [[[change(project, "W")]]], tmp_path_factory)
    assert not engine.over and len(models) == 3
    assert {rel: (project / rel).read_bytes() for rel in FILES} == FILES
    second = models[1].seen[0][1]["content"]
    assert "Changes tested earlier" not in second and messages.NOTEBOOK_HEAD not in second
    assert f"\n---\n{messages.TEST_RESULT_HEAD}\n" in second
    assert "Changes tested earlier" not in models[0].seen[0][1]["content"]
    assert models[1].seen[0][0] == {"role": "system", "content": messages.SYSTEM}


def test_several_edits_in_one_turn_are_compiled_once(project, monkeypatch, tmp_path_factory):
    chat = [[change(project, "A"), change(project, "B")], [LOOK]]
    engine, _, _, _ = play(project, monkeypatch, closed, [chat], tmp_path_factory)
    assert engine.over and engine.stats["compile_checks"] == 1


# --- text copied from what the tools print ------------------------------------------------------

BLOCK = "--- !u!60 &1\n  m_IsTrigger: 1\n  m_Offset: 0\n--- !u!61 &2\n  m_IsTrigger: 1\n  m_Size: 3\n"


def owner(line):
    return "'Spike Up', PolygonCollider2D" if line < 4 else "'Coin', BoxCollider2D"


@pytest.mark.parametrize(
    "old, new",
    [
        ("  m_IsTrigger: 1   ('Spike Up', PolygonCollider2D)", "  m_IsTrigger: 0   ('Spike Up', PolygonCollider2D)"),
        ("m_IsTrigger: 1   ('Spike Up', PolygonCollider2D)", "m_IsTrigger: 0"),
        ("   m_IsTrigger: 1\n   ('Spike Up', PolygonCollider2D)".replace("   m_", "  m_"), "  m_IsTrigger: 0\n   ('Spike Up', PolygonCollider2D)"),
        ("     m_IsTrigger: 1   ('Spike Up', PolygonCollider2D)", "     m_IsTrigger: 0   ('Spike Up', PolygonCollider2D)"),
        ("Assets/P.prefab:2: m_IsTrigger: 1   ('Spike Up', PolygonCollider2D)", "m_IsTrigger: 0"),
    ],
)
def test_a_line_copied_from_search_changes_the_object_it_names(old, new):
    meant = copied.as_in_file(BLOCK, old, new, owner)
    assert meant is not None and BLOCK.count(meant[0]) == 1
    assert BLOCK.replace(*meant) == BLOCK.replace("m_IsTrigger: 1", "m_IsTrigger: 0", 1)


def test_a_named_object_without_that_line_is_not_another_object():
    """mp-dev-02, chat 3: 'Spike Up' was repaired already, and the coin was changed in its place."""
    text = BLOCK.replace("m_IsTrigger: 1", "m_IsTrigger: 0", 1)
    with pytest.raises(copied.NotThere, match=r"line 5 is in 'Coin', BoxCollider2D"):
        copied.as_in_file(text, "m_IsTrigger: 1 ('Spike Up', PolygonCollider2D)", "m_IsTrigger: 0", owner)


def test_an_edit_that_changes_only_the_copied_name_changes_nothing():
    with pytest.raises(copied.NotThere, match="nothing to change"):
        copied.as_in_file(BLOCK, "m_Size: 3   ('Coin', BoxCollider2D)", "m_Size: 3   ('Coin', CircleCollider2D)", owner)


def test_line_numbers_copied_from_read_are_taken_off():
    text = "a(\n    b\n  })\n}\n"
    assert copied.as_in_file(text, "2.     b\n3.   })", "2.     b\n3.   });", owner) == ("    b\n  })", "    b\n  });")


def test_text_of_the_file_and_unclear_text_are_left_alone():
    code = "x = f   ('a', b)\n1. item\n"
    assert copied.as_in_file(code, "x = f   ('a', b)", "y", owner) is None
    assert copied.as_in_file(code, "1. item", "2. item", owner) is None
    assert copied.as_in_file(code, "nothing like it", "y", owner) is None
    # Several places and no name: the edit is refused later, as before.
    assert copied.as_in_file(BLOCK, "2.   m_IsTrigger: 1", "2.   m_IsTrigger: 0", owner) == ("  m_IsTrigger: 1", "  m_IsTrigger: 0")


def test_search_finds_a_name_in_any_letter_case_the_exact_one_first(project):
    from frognano.harness.leaf_unity.consistency import ProjectModel

    (project / "Assets/E.prefab").write_text("attackCooldown: 0\n")
    (project / "Assets/Z.cs").write_text("float AttackCooldown;\n")
    found = toolset.search(ProjectModel(project), {"query": "AttackCooldown"}, "/app")
    assert "2 matching lines" in found and found.index("Assets/Z.cs:1") < found.index("Assets/E.prefab:1")


# --- what a change that is taken out did, and half repairs across chats -------------------------


def test_the_numbers_of_a_change_that_is_taken_out_are_shown(project):
    """As in mp-dev-08: the model saw the old speed again and never what its change had done."""

    def rule(text):
        if "c = wrong" in text:
            return result((("T.Run", keypoint({"vx": "7.385"}, actual="7.385")), *OTHER))
        return result((("T.Run", keypoint({"vx": "4.503"}, actual="4.503")),))

    engine = engine_for(project, rule)
    edit(project, *EDITS["W"])
    note = engine.report(asked=True)
    assert "6/8 passed, 2 failed" in note and "7.385" in note
    assert "With your change to Assets/A.cs (line 9): 6/8 visible tests pass. Without it: 7/8 visible tests pass." in note
    assert "fails only with it: Jump; Run: vx 4.503 -> 7.385" in note
    assert "9.   c = ok;" in note and "c = ok;" in (project / "Assets/A.cs").read_text()


def test_a_half_repair_that_had_an_effect_is_still_there_in_the_next_chat(project, monkeypatch, tmp_path_factory):
    """As in mp-dev-02: the second chat spent its 50 steps on making the first half again."""
    chats = [[[change(project, "A")], [("run_tests", {})]], [[change(project, "B")], [("run_tests", {})]]]
    engine, models, _, _ = play(project, monkeypatch, cooldown, chats, tmp_path_factory)
    assert engine.over and len(models) == 2
    second = models[1].seen[0][1]["content"]
    assert "Changes in the files, no additional test passed:" in second and "- Assets/A.cs line 3: `a = bad;` -> `a = good;`" in second
    assert "Enemy.cooldown = 1" in second and "Changes tested earlier" not in second
    assert "c = ok" in (project / "Assets/A.cs").read_text()


def test_a_change_kept_only_because_it_was_made_twice_does_not_go_to_the_next_chat(project):
    engine = engine_for(project, closed)
    for _ in range(2):
        edit(project, *EDITS["W"])
        engine.report(asked=True)
    assert "c = wrong" in (project / "Assets/A.cs").read_text()
    engine.finish_round(0)
    engine.next_round()
    assert "c = ok" in (project / "Assets/A.cs").read_text() and engine.ledger.moved == []


# --- files on disk that are not the model's -------------------------------------------------------


def test_tests_asked_for_during_a_combination_are_of_the_models_files(project):
    """mp-dev-02, chat 3: run_tests came while a combination was on disk, and its files were taken for the model's."""
    engine = engine_for(project, cooldown)
    edit(project, *EDITS["A"])
    engine.report(asked=True)  # an effect: it stays
    edit(project, *EDITS["W"])
    mine = (project / "Assets/A.cs").read_bytes()
    engine.report(asked=True)  # nothing more: set aside
    edit(project, "// four", "// other")
    mine = (project / "Assets/A.cs").read_bytes()
    engine.toolbox.delay = 0.15
    engine.think_start()
    until = time.monotonic() + 5
    while not engine._trying or (project / "Assets/A.cs").read_bytes() == mine:
        assert time.monotonic() < until
        time.sleep(0.001)
    seen = []
    measure = engine._measure
    engine._measure = lambda state, **k: seen.append(state["Assets/A.cs"]) or measure(state, **k)
    engine.report(asked=True)
    assert seen == [mine]


def test_a_look_at_the_files_before_a_turn_waits_for_the_combination(project, monkeypatch):
    engine = engine_for(project, closed)
    environment = V8Environment(Runtime(project, monkeypatch), engine=engine, instruction="x")
    order = []
    engine.wait = lambda *, whole: order.append(("wait", whole))
    state = engine.state
    engine.state = lambda: order.append("state") or state()
    environment.turn_starts([])
    assert order[:2] == [("wait", False), "state"]


def test_the_scene_unity_makes_for_a_test_run_is_not_a_change(project):
    engine = engine_for(project, closed)
    scene = project / "Assets/InitTestScene639338814316916783.unity"
    scene.write_text("temporary")
    assert not any("InitTestScene" in rel for rel in engine.state())
    engine.write(engine.ledger.base)
    assert scene.exists()  # Unity is using it


# --- the notebook of a new chat ---------------------------------------------------------------


def test_the_notebook_says_what_was_changed_and_what_the_run_said():
    start = {"A": b"a\nb\nc\n", "B": b"x\n"}
    ledger = Ledger(start, hits({"cooldown": "0"}))
    ledger.settle({**start, "B": b"y\n"}, hits({"cooldown": "0"}))
    ledger.settle({**start, "A": b"a\nb\nq\n"}, Result((*hits({}).failures, *OTHER), 8))
    ledger.settle({**start, "A": b"a\n2\nc\n"}, hits({"cooldown": "1"}))
    ledger.note(diff(start, {**start, "A": b"{\nb\nc\n"}), "broken", ledger.base_result, Result(errors=("A(1,1): error CS1513: } expected",)))
    state = ledger.next_round()
    assert state == {**start, "A": b"a\n2\nc\n"}  # what had an effect stays for the next chat
    ledger.start_from(state, hits({"cooldown": "1"}))
    text = messages.notebook(diff(ledger.origin, ledger.best), ledger)
    assert "Changes in the files, no additional test passed:" in text
    assert "`b` -> `2`. Result: same tests failed; logged values: Cooldown: cooldown 0 -> 1." in text
    assert "Changes tested earlier" not in text and "`x` -> `y`" not in text and "`c` -> `q`" not in text and "`a` -> `{`" not in text
    assert "Changes kept" not in text


def test_the_notebook_lists_a_change_once_and_stays_short():
    gap = "\n.\n.\n.\n.\n"
    start = {"A": gap.join(("a", "b", "c", "d", "e")).encode() + b"\n"}
    ledger = Ledger(start, hits({"v": "0"}))
    # Same half-repair applied, moved away via an unrelated line, then applied again (as in mp-dev-02): listed once.
    ledger.settle({"A": start["A"].replace(b"a", b"1")}, hits({"v": "1"}))
    ledger.settle({"A": start["A"].replace(b"b", b"x")}, hits({"v": "0"}))
    ledger.settle({"A": start["A"].replace(b"a", b"1").replace(b"b", b"x")}, hits({"v": "1"}))
    ledger.settle({"A": start["A"].replace(b"a", b"1")}, hits({"v": "1"}))
    assert len(ledger.halves()) == 2
    note = messages.notebook(diff(start, start), ledger)
    assert note.count("`a` -> `1`") == 1
    # More than MAX_KEPT distinct halves: keep only the most recent MAX_KEPT unique ones.
    for n, old_ch in enumerate(("b", "c", "d", "e"), 2):
        ledger.settle({"A": ledger.base["A"].replace(old_ch.encode(), str(n).encode())}, hits({"v": str(n)}))
    note = messages.notebook(diff(start, start), ledger)
    rows = note.splitlines()
    assert len(rows) == 1 + messages.MAX_KEPT and "`e` -> `5`" in note and "`a` -> `1`" not in note


def test_a_change_that_is_in_the_project_is_not_listed_as_tried():
    start = {"A": b"a\n", "B": b"b\n"}
    ledger = Ledger(start, result(FAIL))
    ledger.settle({**start, "A": b"1\n"}, result(FAIL))
    trial = next(ledger.trials({**start, "B": b"1\n"}, result(FAIL)))
    ledger.win(trial, result(()))
    note = messages.notebook(diff(ledger.origin, ledger.base), ledger)
    assert "Changes tested earlier" not in note and "- A line 1: `a` -> `1`" in note and "- B line 1: `b` -> `1`" in note


def test_the_new_prompt_and_the_notebook_can_be_switched_off(project, monkeypatch, tmp_path_factory):
    from frognano.harness.leaf.tools import SYSTEM_PROMPT

    chat = [[change(project, "W")]]
    _, models, _, _ = play(project, monkeypatch, closed, [chat], tmp_path_factory, notebook=False, system_prompt=False)
    system, first = models[1].seen[0][:2]
    assert system["content"] == SYSTEM_PROMPT and "You have four tools" in first["content"]
    assert "Changes tested earlier, not in the files, queued for a retest" in first["content"]


# --- settings -------------------------------------------------------------------------------


def test_off_by_default_and_the_config_differs_from_v7_only_in_the_turn_limit_and_under_unity(monkeypatch):
    assert not UnityConfig().v8 and not UnityConfig.from_dict({}).v8
    v7, v8 = (load_config(REPO / "configs" / name) for name in ("v7-heldout.yaml", "v8-multi-place.yaml"))
    assert v8.unity.v8 and v8.unity.v8_think_sec == 0 and v8.unity.v8_off == ("revert", "green_stop") and not v8.unity.undo_refuted and not v8.unity.fresh_attempt
    for name in ("seed", "max_steps", "max_total_time_sec", "unity_grading", "loop", "max_attempts"):
        assert getattr(v7, name) == getattr(v8, name), name
    # 2026-12-26: a v8 turn is limited to 15,000 tokens; history and one turn fit the model's 131,072.
    assert v8.model.max_tokens_per_turn == v8.model.extra_body["max_tokens"] == 15000
    assert v8.max_context_tokens + v8.model.max_tokens_per_turn <= 131072
    same = {"max_tokens_per_turn": 0, "extra_body": {**v8.model.extra_body, "max_tokens": 0}}
    assert replace(v7.model, **{**same, "extra_body": {**v7.model.extra_body, "max_tokens": 0}}) == replace(v8.model, **same)


def test_every_order_of_the_two_halves_costs_few_runs(project):
    worst = 0
    for order in itertools.permutations("ABW"):
        for rel, data in FILES.items():
            (project / rel).write_bytes(data)
        engine = engine_for(project, closed)
        for step in order:
            if engine.over or EDITS[step][0] not in (project / "Assets/A.cs").read_text():
                continue
            edit(project, *EDITS[step])
            engine.report(asked=True)
            think(engine)
        assert engine.over, order
        worst = max(worst, engine.stats["trials"])
    assert worst <= 4
    assert digest(engine.state())


# --- messages: measurements only (2026-12-26) ---------------------------------------------------

ADVICE = re.compile(
    r"do not make|another place|work on |keep it\b|keep them|not complete|something else is needed|may still be|instead, |try to|"
    r"should|most likely|where a fault|to change only this place|edit the place you mean|set them back|\bFix \(",
    re.I,
)


def test_no_message_says_where_or_how_to_repair():
    start = {"A": b"a\nb\nc\n", "B": b"x\n"}
    change = diff(start, {**start, "A": b"a\n2\nc\n"})
    one, two = hits({"cooldown": "0"}), Result((*hits({"cooldown": "1"}).failures, *OTHER), 8)
    said = [messages.returned(change), messages.returned(), messages.unchanged(one)]
    for kind, result_ in itertools.product(("better", "moved", "same", "worse", "broken"), (one, two)):
        for more in ({}, {"stays": True}, {"undone": True}, {"undone": True, "ago": 3}, {"again": ((change, 2),)}, {"repeated": True, "again": ((change, 2),)}, {"repeated": True}, {"combined": True, "used": (change,), "left_out": (change,)}):
            said.append(messages.decision(Decision(kind, start, result_, change, **more), one, one, two))
    ledger = Ledger(start, one)
    ledger.settle({**start, "B": b"y\n"}, one)
    ledger.settle({**start, "A": b"a\n2\nc\n"}, hits({"cooldown": "1"}))
    said += [messages.notebook(change, ledger), messages.next_round(change, [change], two, one)]
    said += [messages.NOTEBOOK_HEAD, messages.TEST_RESULT_HEAD, messages.NO_OP_EDIT]
    broke = edits.script_edit("Assets/A.cs", 2, "{ }", "{ { }")
    said += [messages.compile_state(("Assets/A.cs(1,2): error CS1513: } expected",), broke, 5), messages.braces(broke)]
    said.append(edits.first_difference("int a = b;\nint c = d;\n", "int a = q;\nint c = d;"))
    for text in said:
        assert text and not ADVICE.search(text), text


def test_advice_of_the_shared_modules_is_taken_out():
    text = (
        "ERROR: old_string matched 2 places. [harness] What each place is:\n"
        "- 1 place(s) differ from their peers (where a fault would be):\n"
        "  line 5 is 1; 12 of 12 have 0.\n"
        "    To change only this place: Edit {\"file_path\": \"A\"}\n"
        "- 1 place(s) agree with their peers ('Coin'); changing them would make them differ.\n"
        "Edit the place you mean with an old_string that occurs once (include the lines around it)."
    )
    assert ADVICE.search("Edit the place you mean with an old_string that occurs once (include the lines around it).")
    out = messages.technical(text)
    assert not ADVICE.search(out) and "Edit {" not in out and "make them differ" not in out
    assert "  line 5 is 1; 12 of 12 have 0.\n- 1 place(s) agree with their peers ('Coin').\n" + place.CHOOSE in out
    allowed = (
        "Edited Assets/P.prefab (4 replacements).\n"
        "[harness] 3 of the 4 places agreed with their peers before this edit and now differ: "
        "'Coin 1' line 10, 'Coin 2' line 20, 'Coin 3' line 30. If they should not have changed, set them back one by one."
    )
    assert ADVICE.search(allowed)
    cleaned = messages.technical(allowed)
    assert not ADVICE.search(cleaned)
    assert cleaned.endswith("'Coin 1' line 10, 'Coin 2' line 20, 'Coin 3' line 30.")
    outline = "[harness] Too long. Read with offset and limit, or grep, for the part you need."
    assert messages.technical(outline).endswith("Read with offset and limit, or Search, for the part you need.")
    assert messages.technical("1. // or grep (where a fault would be)") == "1. // or grep (where a fault would be)"


def _peer_prefab(coins: int = 14, spikes: int = 4) -> str:
    """A prefab where Spike (1) has m_IsTrigger: 1 (other Spikes have 0) and every Coin has m_IsTrigger: 1."""
    chunks = ["%YAML 1.1"]
    fid = 100
    for kind, count, triggers in (("Spike", spikes, lambda i: 1 if i == 1 else 0), ("Coin", coins, lambda i: 1)):
        for i in range(1, count + 1):
            go, col = fid, fid + 1
            fid += 2
            chunks.append(
                f"--- !u!1 &{go}\nGameObject:\n  m_Component:\n  - component: {{fileID: {col}}}\n  m_Name: {kind} ({i})\n"
                f"--- !u!61 &{col}\nBoxCollider2D:\n  m_GameObject: {{fileID: {go}}}\n  m_IsTrigger: {triggers(i)}"
            )
    return "\n".join(chunks) + "\n"


def test_refused_replace_all_lists_line_numbers_and_has_no_advice(project, monkeypatch):
    from frognano.harness.leaf_unity.consistency import ProjectModel

    (project / "Assets/Block.prefab").write_text(_peer_prefab(coins=14, spikes=4))
    engine = engine_for(project, closed)
    engine.toolbox.session.repo_path = str(project)
    engine.toolbox.project_model = lambda: ProjectModel(project)
    environment = V8Environment(Runtime(project, monkeypatch), engine=engine, instruction="x", yaml_edit_guard=True)
    call = {**edit_call(project, "  m_IsTrigger: 1", "  m_IsTrigger: 0", "Assets/Block.prefab")[1], "replace_all": True}
    refused = environment._edit("Edit", call)
    assert not ADVICE.search(refused)
    assert refused.startswith("ERROR: not applied: replace_all would change 15 places in Assets/Block.prefab, and 14 of them agree with their peers.")
    lines = refused.splitlines()
    listed_rows = [row for row in lines if row.startswith("- line ")]
    assert len(listed_rows) == place.MAX_LISTED
    assert listed_rows[0] == "- line 10: BoxCollider2D.m_IsTrigger of 'Spike (1)' is 1; 3 of 3 objects named 'Spike...' have 0"
    assert listed_rows[1] == "- line 46: 'Coin (1)', BoxCollider2D"
    assert any(row.startswith("- 3 more places, at lines ") for row in lines)
    assert lines[-1] == place.CHOOSE
    # Repeating the same replace_all is allowed by the guard and carries only the measurement note.
    allowed = environment._edit("Edit", call)
    assert allowed.startswith("Edited ") and "agreed with their peers before this edit and now differ:" in allowed
    assert not ADVICE.search(allowed) and "set them back" not in allowed


def test_the_config_gives_no_ready_made_repairs(monkeypatch):
    unity = load_config(REPO / "configs/v8-multi-place.yaml").unity
    assert unity.finding_fixes is False and unity.peer_component_template is False


# --- code that does not compile, undone and repeated changes (2026-12-26, run v8-tech) -----------


def braces(text):
    """Compiles while the braces are in balance."""
    if text.count("{") != text.count("}"):
        return Result(errors=("Assets/A.cs(9,2): error CS1513: } expected",))
    return cooldown(text)


def edit_call(project, old, new, rel="Assets/A.cs"):
    return ("Edit", {"file_path": str(project / rel), "old_string": old, "new_string": new})


def last(model, turn):
    """The last thing the model had been told before its turn number `turn` (from 1)."""
    return model.seen[turn - 1][-1]["content"]


def test_a_turn_on_code_that_does_not_compile_says_so(project, monkeypatch, tmp_path_factory):
    chat = [[edit_call(project, "a = bad;", "a = bad; {")], [LOOK], [LOOK], [edit_call(project, "a = bad; {", "a = bad;")], [LOOK]]
    _, models, _, _ = play(project, monkeypatch, braces, [chat], tmp_path_factory, state_block=False)
    first = last(models[0], 2)
    assert "Compile errors (tests not run)" in first and first.endswith("Last edit (lines 3): `{` +1, `}` +0.")
    assert "[harness] Compile:" not in first  # the errors themselves are there
    assert last(models[0], 3) == "found\n[harness] Compile: failing since the edit of A.cs 1 step ago. A.cs(9,2): CS1513."
    assert "A.cs 2 steps ago." in last(models[0], 4)
    assert "Compile" not in last(models[0], 5) and "Compile" not in last(models[0], 6)


def test_refused_edits_on_broken_code_bring_the_last_good_version_back(project, monkeypatch, tmp_path_factory):
    """mp-dev-04: nine refused Edits in a row on a file that did not compile, until the time was over."""
    wrong = edit_call(project, "a = baad;", "a = good;")
    chat = [[edit_call(project, "// one", "// 1")], [edit_call(project, "a = bad;", "a = bad; {")], [wrong], [LOOK], [wrong], [LOOK]]
    engine, models, _, _ = play(project, monkeypatch, braces, [chat], tmp_path_factory)
    assert "Files restored" not in last(models[0], 4) and "Compile: failing since" in last(models[0], 4)
    assert "Files restored to the last version that compiles. Assets/A.cs now:" in last(models[0], 6)
    assert "Compile" not in last(models[0], 7)
    assert engine.ledger.stats["broken_returned"] == 1


def test_refused_edits_on_code_that_compiles_change_nothing(project, monkeypatch, tmp_path_factory):
    wrong = edit_call(project, "a = baad;", "a = good;")
    engine, models, _, _ = play(project, monkeypatch, braces, [[[edit_call(project, "// one", "// 1")], *[[wrong]] * 4]], tmp_path_factory)
    assert "broken_returned" not in engine.ledger.stats
    assert "First difference, line 3: `baad` in old_string, `bad` in the file." in last(models[0], 3)


def test_the_version_that_comes_back_does_not_have_a_change_that_was_taken_out(project):
    def rule(text):
        found = braces(text)
        return found if found.errors or "c = wrong" not in text else Result((*found.failures, *OTHER), 8)

    engine = engine_for(project, rule)
    edit(project, *EDITS["W"])
    assert engine.after_edits() == ""  # it compiles
    assert "Change reverted" in engine.report(asked=True)
    for old, new in (("// one", "// one {"), ("one {", "one {{"), ("one {{", "one {{{")):
        edit(project, old, new)
        note = engine.after_edits()
    text = (project / "Assets/A.cs").read_text()
    assert "Files restored" in note and "c = ok" in text and "one {" not in text


def test_a_change_that_is_taken_back_is_called_undone(project):
    """mp-dev-02: "Change kept" was said to the right change, to its reverse and to the change again."""
    engine = engine_for(project, cooldown)
    engine.at_step(3)
    edit(project, "a = bad", "a = good")
    assert "Change kept." in engine.report(asked=True)
    engine.at_step(8)
    edit(project, "a = good", "a = bad")
    note = engine.report(asked=True)
    assert "[harness] Files identical to those at the start of this chat: 7/8 visible tests pass. The changes made since then are undone." in note
    assert engine.ledger.moved == [] and engine.ledger.halves() == [] and engine.ledger.aside == []
    engine.at_step(12)
    edit(project, "a = bad", "a = good")
    note = engine.report(asked=True)
    assert "[harness] Files identical to those in the test run 9 steps ago: 7/8 visible tests pass." in note
    assert [p.paths for p in engine.ledger.moved] == [["Assets/A.cs"]]
    engine.finish_round(0)
    engine.next_round()
    assert "a = good" in (project / "Assets/A.cs").read_text()  # still a half repair for the next chat
    assert "Changes in the files, no additional test passed:" in rounds.instruction(engine, "x", "/app")


def test_a_change_that_was_tested_before_is_named(project):
    engine = engine_for(project, closed)
    engine.at_step(2)
    edit(project, *EDITS["W"])
    edit(project, "p: bad", "p: junk", rel="Assets/P.prefab")
    assert "tested" not in engine.report(asked=True)
    engine.at_step(7)
    edit(project, *EDITS["W"])
    assert "The same change to Assets/A.cs (line 9) was tested 5 steps ago. Change reverted" in engine.report(asked=True)
    engine.at_step(9)
    edit(project, *EDITS["W"])
    assert "With your change to Assets/A.cs (line 9), the same as 2 steps ago: 7/8 visible tests pass. Change kept." in engine.report(asked=True)


@pytest.mark.parametrize(
    ("old", "said"),
    [
        ("if (enemy.ColdownRemaining > 0f)\n{\n    Hit();\n}", "First difference, line 2: `ColdownRemaining` in old_string, `CooldownRemaining` in the file."),
        ("if (enemy.CooldownRemaining > 0f)\n{\n    Hit(1);\n}", "First difference, line 4: old_string has `1`, the file does not."),
        ("if (enemy.CooldownRemaining > 0f)\n{\n    ();\n}", "First difference, line 4: the file has `Hit`, old_string does not."),
        ("nothing like it", ""),
    ],
)
def test_the_first_difference_of_a_refused_edit(old, said):
    text = "void A() {\n  if (enemy.CooldownRemaining > 0f)\n  {\n    Hit();\n  }\n}\n"
    assert edits.first_difference(text, old) == said


def test_a_call_is_sent_again_while_the_editor_is_away(monkeypatch):
    """v8-tech: the Editor drops its connection while it loads changed scripts."""
    clock = [0.0]
    monkeypatch.setattr(toolbox, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s), time=time.time))
    gone = {"success": False, "error": "No Unity Editor instances found. Please ensure Unity is running with MCP for Unity bridge."}
    back = [0.0]
    sent = []

    def call(self, name, arguments, *, timeout=None):
        sent.append(name)
        return {"success": True, "data": {}} if clock[0] >= back[0] else dict(gone)

    monkeypatch.setattr(toolbox.UnityToolbox, "_call", call)
    box = V8Toolbox.__new__(V8Toolbox)
    back[0] = 30.0
    assert box._call("refresh_unity", {})["success"] is True and clock[0] == 30.0 and box.reconnects == 1
    back[0] = 1e9
    assert box._call("refresh_unity", {})["success"] is False and clock[0] == 150.0
    assert box._call("refresh_unity", {})["success"] is False and clock[0] == 160.0  # it stayed away: no long wait again
    back[0] = 0.0
    count = len(sent)
    assert box._call("run_tests", {})["success"] is True and len(sent) == count + 1 and not box._away


# --- an old_string that differs only in white space ---------------------------------------------

SCRIPT = "class A\n{\n        public static bool Can(bool alive)\n        {\n            return alive;\n        }\n}\n"


@pytest.mark.parametrize("indent", ["    ", "            "])  # as LFM3 wrote it: the first line starts in the middle
def test_a_copy_that_starts_in_the_middle_of_a_line_is_matched(indent):
    old = f"public static bool Can(bool alive)\n{indent}{{\n{indent}    return alive;\n{indent}}}"
    new = old.replace("return alive;", f"if (!alive)\n{indent}        return false;\n{indent}    return true;")
    exact, wanted, where = respaced(SCRIPT, old, new)
    assert where == (3, 6) and SCRIPT.replace(exact, wanted) == SCRIPT.replace(
        "            return alive;", "            if (!alive)\n                return false;\n            return true;"
    )


def test_spaces_for_tabs_are_written_as_tabs():
    text = "{\n\t\t\tRun = 1;\n\t\t\tif ( x )\n\t\t\t{\n\t\t\t\tRun = 2;\n\t\t\t}\n}\n"
    old = "Run = 1;\n            if ( x )\n            {\n                Run = 2;\n            }"
    exact, wanted, _ = respaced(text, old, old.replace("Run = 2;", "Run = 3;\n                Stop ();"))
    assert text.replace(exact, wanted) == text.replace("\t\t\t\tRun = 2;", "\t\t\t\tRun = 3;\n\t\t\t\tStop ();")


def test_other_text_and_several_places_are_not_matched():
    old = "public static bool Can(bool alive)\n  {\n    return alive;\n  }"
    assert respaced(SCRIPT + SCRIPT, old, "x") is None
    assert respaced(SCRIPT, old.replace("return alive", "return !alive"), "x") is None
    assert respaced(SCRIPT, "return alive;", "x") is None  # there as it is


def test_an_edit_with_other_spacing_is_carried_out_in_scripts_only(project, monkeypatch):
    engine = engine_for(project, closed)
    engine.toolbox.session.repo_path = str(project)
    environment = V8Environment(Runtime(project, monkeypatch), engine=engine, instruction="x", edit_reindent=True, edit_feedback=True)
    said = environment._edit("Edit", edit_call(project, "a = bad;\n      // one\n   // two", "a = good;\n      // one\n   // two")[1])
    assert said.startswith("Edited ") and "matched lines 3-5 only with different indentation" in said
    assert (project / "Assets/A.cs").read_bytes() == FILES["Assets/A.cs"].replace(b"a = bad", b"a = good")
    (project / "Assets/P.prefab").write_text("p:\n  a: 1\n  b: 2\n")
    said = environment._edit("Edit", edit_call(project, "p:\n   a: 1\n    b: 2", "p:\n   a: 1\n    b: 3", "Assets/P.prefab")[1])
    assert "not found" in said and "b: 2" in (project / "Assets/P.prefab").read_text()


# --- what the model is sent besides the answers of its tools --------------------------------------


def call(name, identity="c1", **arguments):
    return {"id": identity, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}


def refused_chat(said, name="Edit", old="int a = 1;\nint b = 2;"):
    return [
        {"role": "user", "content": "fix"},
        {"role": "assistant", "content": "", "reasoning_content": "I think", "tool_calls": [call(name, file_path="/app/Assets/A.cs", old_string=old, new_string="int a = 9;")]},
        {"role": "tool", "tool_call_id": "c1", "content": said},
    ]


def test_a_refused_edit_is_sent_as_a_read_of_the_lines_it_printed():
    said = "ValueError: old_string was not found\nThe most similar lines in the file are 7-8:\n7. int a = 0;\n8. int b = 2;\nFirst difference, line 7: `1` in old_string, `0` in the file."
    chat = refused_chat(said)
    before = json.dumps(chat)
    sent, count = history.without_refused_edits(chat)
    assert count == 1 and json.dumps(chat) == before  # the trajectory keeps what happened
    made = sent[1]["tool_calls"][0]
    assert made["id"] == "c1" and made["function"]["name"] == "Read" and sent[1]["reasoning_content"] == "I think"
    assert json.loads(made["function"]["arguments"]) == {"file_path": "/app/Assets/A.cs", "offset": 7, "limit": 2}
    assert sent[2]["content"].startswith("[harness] In place of your Edit of /app/Assets/A.cs, which was refused: its old_string (2 lines) is not in the file.\nThe most similar lines")
    assert "8. int b = 2;" in sent[2]["content"] and "int a = 9" not in json.dumps(sent)
    more = [*chat, {"role": "assistant", "content": "", "tool_calls": [call("Read", "c2", file_path="x")]}, {"role": "tool", "tool_call_id": "c2", "content": "1. x"}]
    assert history.without_refused_edits(more)[0][:3] == sent  # the prompt cache stays good


def test_a_refused_edit_without_similar_lines_and_other_answers():
    sent, _ = history.without_refused_edits(refused_chat("ValueError: old_string was not found", name="str_replace", old="protocol: 2"))
    assert json.loads(sent[1]["tool_calls"][0]["function"]["arguments"]) == {"file_path": "/app/Assets/A.cs"}
    assert sent[2]["content"].endswith("its old_string (1 line) is not in the file. The file is not shown here.")
    for other in ("Edited Assets/A.cs (1 replacement).\n3. old_string was not found", "ValueError: old_string matched 2 times"):
        chat = refused_chat(other)
        assert history.without_refused_edits(chat) == (chat, 0)


def test_the_state_block_is_at_the_end_of_one_request_and_not_in_the_chat(project, monkeypatch, tmp_path_factory):
    chat = [[LOOK], [change(project, "A")], [LOOK], [("run_tests", {})], [LOOK]]
    engine, models, trajectory, _ = play(project, monkeypatch, closed, [chat], tmp_path_factory, revert=False, green_stop=False)
    seen = models[0].seen
    assert "[state]" not in json.dumps(seen[0]) + json.dumps(seen[1])  # nothing is changed yet
    block = last(models[0], 3)
    assert "[state] The project now, compared with the project as given:" in block
    assert "- Changed: Assets/A.cs line 3: `a = bad;` -> `a = good;`" in block
    for request in seen[2:]:
        assert json.dumps(request).count("[state]") == 1 and "[state]" in request[-1]["content"]
    assert "[state]" not in json.dumps(trajectory["messages"])
    assert engine.record()["state_log"][0]["text"] in block


def test_the_state_block_names_failing_tests_and_files_changed_after_they_were_read(project):
    engine = engine_for(project, closed)
    read = {"Assets/A.cs": engine.state()["Assets/A.cs"], "Assets/P.prefab": engine.state()["Assets/P.prefab"]}
    assert engine.state_note(read, just_told=False) == ""
    edit(project, *EDITS["A"])
    note = engine.state_note(read, just_told=False)
    assert "- Tests: not run on these files yet." in note and note.endswith("- Changed after you last read it: Assets/A.cs")
    engine.report(asked=True)
    edit(project, *EDITS["A"]) if "a = bad" in (project / "Assets/A.cs").read_text() else None  # it was set aside
    note = engine.state_note(read, just_told=False)
    assert "- Tests: 7/8 visible tests pass; failing: Spikes." in note
    assert "Tests:" not in engine.state_note(read, just_told=True)
    assert Engine(FakeToolbox(project, closed), state_block=False).state_note(read, just_told=False) == ""


UNITY = {
    "Assets/Scripts/Enemy.cs": "using UnityEngine;\npublic class Enemy : MonoBehaviour\n{\n    public float speed = 2f;\n    public int attack = 5;\n    public GameObject target;\n}\n",
    "Assets/Scripts/Enemy.cs.meta": "guid: 0123456789abcdef0123456789abcdef\n",
    "Assets/Scripts/Plain.cs": "public static class Plain\n{\n    public static int One() { return 1; }\n}\n",
    "Assets/Prefabs/Enemy.prefab": "%YAML 1.1\n--- !u!1 &100\nGameObject:\n  m_Component:\n  - component: {fileID: 200}\n  m_Name: Enemy\n--- !u!114 &200\nMonoBehaviour:\n  m_GameObject: {fileID: 100}\n  m_Script: {fileID: 11500000, guid: 0123456789abcdef0123456789abcdef, type: 3}\n  speed: 2\n  attack: 0\n  target: {fileID: 0}\n",
}


def test_the_values_saved_for_a_script_are_told_with_their_places(tmp_path):
    for rel, text in UNITY.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    graph = CodeAssetGraph(tmp_path)
    assert saved_values.note(graph, "Assets/Scripts/Enemy.cs") == (
        f"{saved_values.HEADER}\n- Assets/Prefabs/Enemy.prefab 'Enemy' (Enemy): speed = 2 [line 11]; attack = 0 (script: 5) [line 12]"
    )
    assert saved_values.note(graph, "Assets/Scripts/Plain.cs") == ""


def test_the_new_texts_give_no_advice_and_can_be_switched_off(project, monkeypatch, tmp_path_factory):
    start = {"A.cs": b"a\nb\n"}
    note = history.state(diff(start, {"A.cs": b"a\nc\n"}), "7/8 visible tests pass", ["T"] * 9, ["A.cs", "B.cs"])
    assert "and 3 more" in note
    sent, _ = history.without_refused_edits(refused_chat("ValueError: old_string was not found"))
    for text in (note, sent[2]["content"], saved_values.HEADER):
        assert not ADVICE.search(text), text
    wrong = edit_call(project, "a = baad;", "a = good;")
    options = {"state_block": False, "short_refusals": False, "saved_values": False}
    _, models, _, _ = play(project, monkeypatch, closed, [[[change(project, "A")], [wrong], [LOOK]]], tmp_path_factory, revert=False, **options)
    assert "[state]" not in json.dumps(models[0].seen) and "a = baad;" in json.dumps(models[0].seen[2])


# --- an old_string that is in the file several times ----------------------------------------------


def chosen(text, old, new, line=None, facts=None):
    """The text after the Edit, as the environment asks for the place."""
    line = line or place.copied_line(text, old)
    old, new = copied.as_in_file(text, old, new, owner) or (old, new)
    pair = place.choose(text, old, new, line, owner, lambda first: facts or {})
    return text.replace(*(pair or (old, new)))


@pytest.mark.parametrize(
    "old, line",
    [
        ("5.   m_IsTrigger: 1", None),  # as LFM3 copied it from Read
        ("Assets/P.prefab:5: m_IsTrigger: 1", None),  # from Search
        ("  m_IsTrigger: 1", 5),
        ("    m_IsTrigger: 1", 5),  # other spacing
        ("  m_IsTrigger: 1\n  m_Size: 3", None),  # there once
    ],
)
def test_the_line_number_chooses_the_place(old, line):
    after = chosen(BLOCK, old, old.replace("m_IsTrigger: 1", "m_IsTrigger: 0"), line)
    assert after.split("\n")[4] == "  m_IsTrigger: 0" and after.split("\n")[1] == "  m_IsTrigger: 1"
    assert len(after) == len(BLOCK)


def test_without_a_number_each_place_is_named_and_nothing_is_changed():
    with pytest.raises(copied.NotThere) as said:
        chosen(BLOCK, "   m_IsTrigger: 1", "   m_IsTrigger: 0", facts={2: "PolygonCollider2D.m_IsTrigger of 'Spike Up' is 1; 11 of 12 have 0"})
    assert str(said.value) == (
        "old_string is in 2 places (with other spacing):\n"
        "- line 2: PolygonCollider2D.m_IsTrigger of 'Spike Up' is 1; 11 of 12 have 0\n"
        "- line 5: 'Coin', BoxCollider2D\n"
        "Give the number as `line` to edit one of them."
    )
    assert not ADVICE.search(str(said.value))
    with pytest.raises(copied.NotThere, match="Line 3 is not one of them. Give the number"):
        chosen(BLOCK, "  m_IsTrigger: 1", "  m_IsTrigger: 0", 3)


def test_an_edit_call_with_a_line_number(project, monkeypatch):
    (project / "Assets/P.prefab").write_text(BLOCK)
    engine = engine_for(project, closed)
    engine.toolbox.session.repo_path = str(project)
    monkeypatch.setattr("frognano.harness.leaf_unity.v8.toolset._owner", lambda model, rel, line: owner(line))
    environment = V8Environment(Runtime(project, monkeypatch), engine=engine, instruction="x", edit_reindent=True)
    ask = lambda old, new, rel="Assets/P.prefab", **more: environment._edit("Edit", {**edit_call(project, old, new, rel)[1], **more})  # noqa: E731
    said = ask("   m_IsTrigger: 1", "   m_IsTrigger: 0")
    assert "nothing was changed" in said and "- line 5: 'Coin', BoxCollider2D" in said and (project / "Assets/P.prefab").read_text() == BLOCK
    assert ask("   m_IsTrigger: 1", "   m_IsTrigger: 0", line=5).startswith("Edited ")
    assert (project / "Assets/P.prefab").read_text() == BLOCK.replace("m_IsTrigger: 1\n  m_Size", "m_IsTrigger: 0\n  m_Size")
    (project / "Assets/A.cs").write_text("class A\n{\n  x = 1;\n  y = 2;\n  x = 1;\n}\n")
    said = ask("  x = 1;", "  x = 3;", "Assets/A.cs")
    assert "old_string matched 2 times" in said and said.endswith("Give the number as `line` to edit one of them.")
    assert ask("  x = 1;", "  x = 3;", "Assets/A.cs", line=5).startswith("Edited ")
    assert (project / "Assets/A.cs").read_text() == "class A\n{\n  x = 1;\n  y = 2;\n  x = 3;\n}\n"
    assert toolset.understand("edit_file", {"path": "p", "old": "a", "new": "b", "line_number": 7})[1]["line"] == 7


def test_an_edit_with_identical_old_and_new_string_is_refused(project, monkeypatch):
    engine = engine_for(project, braces)
    engine.toolbox.session.repo_path = str(project)
    environment = V8Environment(Runtime(project, monkeypatch), engine=engine, instruction="x")
    before = (project / "Assets/A.cs").read_text()
    said = environment._edit("Edit", edit_call(project, "  a = bad;", "  a = bad;")[1])
    assert said == f"ERROR: {messages.NO_OP_EDIT}" and (project / "Assets/A.cs").read_text() == before
    # Copied line number stripped leaving identical old and new: refused with the same message.
    said = environment._edit("Edit", edit_call(project, "3.   a = bad;", "  a = bad;")[1])
    assert said == f"ERROR: {messages.NO_OP_EDIT}" and (project / "Assets/A.cs").read_text() == before
    # On broken code, a no-op Edit does not claim "Edited" and still surfaces the compile state.
    environment._execute_unity("Edit", edit_call(project, "a = bad;", "a = bad; {")[1])
    again = environment._execute_unity("Edit", edit_call(project, "a = bad; {", "a = bad; {")[1])
    assert again.startswith(f"ERROR: {messages.NO_OP_EDIT}") and "Compile: failing" in again
