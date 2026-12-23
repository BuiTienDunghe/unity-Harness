"""unity.line_runs: the record of which lines ran, and what is said about it."""

import json
from pathlib import Path

from frognano.config import UnityConfig
from frognano.harness.leaf_unity.consistency import strip_annotations
from frognano.harness.leaf_unity.line_notes import LineNotes, load, source_name
from frognano.unity import line_runs

FILE = "Assets/Scripts/Spawner.cs"
CODE = """class Spawner {
    void Awake ()
    {
        if ( s_Instance == null )
        {
            Destroy ( gameObject );
            return;
        }
        s_Instance = this;
        m_Items = new List<Item> ();
    }
    void Unused ()
    {
        Go ();
    }
    public int Size {
        get {
            return m_Size;
        }
    }
    void Resume ()
    {
        Time.timeScale = 0f;
    }
}
"""
AWAKE = [3, 4, 5, 6, 7, 9, 10, 11]


def row(passed, awake, *, at_end=0, resume=0):
    methods = [
        [FILE, "Game.Spawner.Awake", [x for pair in zip(AWAKE, awake) for x in pair]],
        [FILE, "Game.Spawner.Unused", [13, 0, 14, 0, 15, 0]],
        [FILE, "Game.Spawner.get_Size", [17, 0, 18, 0, 19, 0]],
        [FILE, "Game.Spawner.Resume", [22, resume, 23, resume, 24, resume]],
    ]
    return {"test": "T", "passed": passed, "frames": 50, "stopped": at_end, "stoppedAtEnd": at_end, "methods": methods}


LEFT = [1, 1, 1, 1, 1, 0, 0, 1]
WHOLE = [1, 1, 0, 0, 0, 1, 1, 1]


def notes(tmp_path: Path, rows) -> LineNotes:
    script = tmp_path / FILE
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(CODE, encoding="utf-8")
    record = tmp_path / "lines.jsonl"
    record.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    return LineNotes(tmp_path, record)


def numbered(text: str) -> str:
    return "\n".join(f"{i}. {line}" for i, line in enumerate(text.splitlines(), 1))


def test_a_method_left_early_every_time_is_said_with_its_condition(tmp_path):
    lines = notes(tmp_path, [row(False, LEFT), row(False, LEFT), row(True, WHOLE)])
    assert lines.take()
    said = lines.section([FILE])
    assert "Spawner.Awake (Assets/Scripts/Spawner.cs:3) ran 2 times" in said
    assert "left at line 7 `return;` all 2 times, because line 4 `if ( s_Instance == null )` was true all 2 times" in said
    assert "lines 9-10 never ran (they start with `s_Instance = this;`)" in said
    assert "timeScale" not in said


def test_nothing_is_said_when_the_method_ran_through_or_the_script_is_not_likely(tmp_path):
    lines = notes(tmp_path, [row(False, WHOLE)])
    assert lines.take() and lines.section([FILE]) == ""
    lines = notes(tmp_path, [row(False, LEFT)])
    assert lines.take() and lines.section(["Assets/Scripts/Other.cs"]) == ""


def test_an_exit_that_every_test_takes_is_said_for_any_script(tmp_path):
    lines = notes(tmp_path, [row(False, LEFT), row(True, LEFT), row(True, LEFT)])
    assert lines.take()
    said = lines.section(["Assets/Scripts/Other.cs"])
    assert "Spawner.Awake" in said and "In the passing tests it is the same." in said
    assert said.count("Spawner.Awake") == 1 and lines.section([FILE]).count("Spawner.Awake") == 1
    assert lines.open_place().startswith("`if ( s_Instance == null )`")


def test_a_skipped_block_in_most_passing_tests_is_ordinary(tmp_path):
    script = "class A {\n void Go ()\n {\n  if ( m_Extra > 0 )\n  {\n" + "".join(f"   Step{i} ();\n" for i in range(6)) + "  }\n }\n}\n"
    lines = notes(tmp_path, [])
    (tmp_path / "Assets/Scripts/A.cs").write_text(script, encoding="utf-8")
    points = [3, 1, 4, 1, 5, 0, *[x for i in range(6, 12) for x in (i, 0)], 12, 0, 13, 1]
    rows = [{"test": "T", "passed": p, "methods": [["Assets/Scripts/A.cs", "A.Go", points]]} for p in (False, True, True)]
    lines.record.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    assert lines.take() and lines.section(["Assets/Scripts/A.cs"]) == ""
    lines.record.write_text("\n".join(json.dumps(r) for r in rows[:1]), encoding="utf-8")
    assert lines.take() and "A.Go" in lines.section(["Assets/Scripts/A.cs"])


def test_two_forms_of_a_generic_class_are_one_method(tmp_path):
    name = "Property+<>c__DisplayClass20_0.<ChangeValue>b__0"
    record = tmp_path / "r.jsonl"
    record.write_text(json.dumps({"test": "T", "passed": False, "methods": [["Assets/P.cs", name, [5, 2]], ["Assets/P.cs", name, [5, 3]]]}), encoding="utf-8")
    [method] = load(record).methods
    assert method.name == "Property.ChangeValue" and method.hits == {5: 5}


def test_a_stopped_clock_names_the_lines_that_set_it(tmp_path):
    lines = notes(tmp_path, [row(False, WHOLE, at_end=40, resume=1), row(False, WHOLE, at_end=40, resume=1)])
    assert lines.take()
    said = lines.section([])
    assert "Time.timeScale was 0" in said and "2 of the 2 failing tests" in said
    assert "Spawner.Resume (Assets/Scripts/Spawner.cs:23) `Time.timeScale = 0f;`, ran 2 times" in said


def test_a_read_shows_the_facts_and_they_are_stripped_from_an_edit(tmp_path):
    lines = notes(tmp_path, [row(False, LEFT)])
    lines.take()
    assert lines.annotate(FILE, numbered(CODE)) == numbered(CODE)  # only what the run's section said
    lines.section([FILE])
    shown = lines.annotate(FILE, numbered(CODE)).splitlines()
    assert "true every time in the failing tests (1 of 1)" in shown[3]
    assert "lines 9-10 never ran" in shown[8]
    assert sum("[harness]" in line for line in shown) == 2
    assert strip_annotations("\n".join(shown)) == numbered(CODE)


def test_after_an_edit_only_unchanged_lines_are_marked(tmp_path):
    lines = notes(tmp_path, [row(False, LEFT)])
    lines.take()
    lines.section([FILE])
    changed = "// new first line\n" + CODE.replace("if ( s_Instance == null )", "if ( s_Instance != null )")
    (tmp_path / FILE).write_text(changed, encoding="utf-8")
    shown = lines.annotate(FILE, numbered(changed)).splitlines()
    assert "[harness]" not in shown[4]
    assert "lines 9-10 never ran" in shown[9]


def test_a_passing_run_or_no_record_gives_nothing(tmp_path):
    assert load(tmp_path / "missing.jsonl") is None
    lines = notes(tmp_path, [row(True, WHOLE)])
    assert lines.take() is False
    assert lines.annotate(FILE, numbered(CODE)) == numbered(CODE)


def test_names_of_coroutines_and_nested_classes():
    assert source_name("Game.Player.Jump") == "Player.Jump"
    assert source_name("Game.Player+<Die>d__4.MoveNext") == "Player.Die"
    assert source_name("Game.Player+<>c.<Awake>b__0_0") == "Player.Awake"
    assert source_name("Game.Player..ctor") == "Player.Player"


def test_the_recorder_goes_into_the_harness_package_only(tmp_path):
    line_runs.install(tmp_path / "boot")
    made = sorted(p.name for p in (tmp_path / "boot" / "Lines").iterdir())
    assert made == ["FrogNano.LeafUnity.Lines.asmdef", "LineRuns.cs"]
    assert UnityConfig.from_dict({}).line_runs is False
    assert UnityConfig.from_dict({"line_runs": True}).line_runs is True


def test_a_named_condition_that_was_passed_over_is_insisted_on(tmp_path):
    lines = notes(tmp_path, [row(False, LEFT)])
    assert lines.take() and "still stop at the same place" not in lines.section([FILE])
    lines.saw_edit(CODE, CODE.replace("m_Items = new List<Item> ();", ""))  # another line
    assert lines.take()
    said = lines.section([FILE])
    assert "your edits have never changed `if ( s_Instance == null )`" in said and "Spawner.Awake" in said
    lines.saw_edit(CODE, CODE.replace("s_Instance == null", "s_Instance != null"))
    assert lines.take() and "still stop at the same place" not in lines.section([FILE])


def test_a_later_attempt_hears_what_the_earlier_ones_never_changed(tmp_path):
    from frognano.harness.leaf_unity import attempt_notes

    def said(old):
        lines = notes(tmp_path, [row(False, LEFT)])
        records = [{"places": [{"replaced": attempt_notes._replaced({"old_string": old, "new_string": "x"})}]}]
        lines.earlier = attempt_notes.changed_lines(records)
        assert lines.take()
        return lines.section([FILE])

    assert "the earlier attempts never changed `if ( s_Instance == null )`" in said("m_Speed = 3;")
    assert "never changed" not in said("    if ( s_Instance == null )  // [harness] true every time in the failing tests (2 of 2)\n    {")
    assert attempt_notes.changed_lines([]) is None


def test_an_optional_reference_is_not_insisted_on():
    from frognano.harness.leaf_unity.line_notes import _OPTIONAL

    assert _OPTIONAL.match("\t\tif ( m_Target != null )") and not _OPTIONAL.match("if ( m_Target == null )")
    assert not _OPTIONAL.match("if ( block != null && Ready )")


def test_the_open_place_is_the_named_condition_until_it_is_changed(tmp_path):
    lines = notes(tmp_path, [row(False, LEFT)])
    assert lines.open_place() is None
    lines.take(), lines.section([FILE])
    assert lines.open_place() == "`if ( s_Instance == null )` (Spawner.Awake, Assets/Scripts/Spawner.cs:4)"
    lines.saw_edit(CODE, CODE.replace("s_Instance == null", "s_Instance != null"))
    assert lines.open_place() is None
