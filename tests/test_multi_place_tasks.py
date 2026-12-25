"""scripts/multi_place_tasks.py: the shape of a fault from its test results, and the built task folders."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import multi_place_tasks as mp  # noqa: E402


def said(**tests: str) -> list[tuple[str, str]]:
    return [(name, f"Expected: ok\nActual: {value}") for name, value in tests.items()]


A, B = said(t="1"), said(t="1", u="2")


@pytest.mark.parametrize(
    ("buggy", "first", "second", "shape"),
    [
        (A, A, A, "closed"),
        (A, said(t="2"), A, "cascade"),  # another message of the same test counts as progress
        (B, A, B, "cascade"),
        (A, B, A, "inverse"),
        (B, said(t="1"), said(u="2"), "independent"),
        (A, said(t="2"), said(t="3"), "mixed"),
    ],
)
def test_shape(buggy, first, second, shape):
    assert mp.shape_of({(): buggy, (0,): first, (1,): second, (0, 1): []}) == shape


def test_closed_needs_every_partial_fix_to_look_the_same():
    visible = {s: A for s in mp.subsets(3)}
    visible[(0, 1, 2)] = []
    assert mp.shape_of(visible) == "closed"
    visible[(0, 1)] = said(t="9")
    assert mp.shape_of(visible) != "closed"


def test_verdict_names_a_partial_fix_that_passes():
    task = mp.tasks("dev")[0]
    results = {(): A, (0,): A, (1,): [], (0, 1): []}
    wrong = mp.verdict(task, results, results, {s: True for s in results})
    assert any("fixed-2: no hidden test fails" in w for w in wrong)


@pytest.mark.parametrize("task", mp.tasks("dev"), ids=lambda t: t.id)
def test_repairing_every_place_gives_the_clean_game(task):
    n = len(task.places)
    files, broken = mp.state(task, tuple(range(n)))
    assert not broken
    assert all(body == mp.clean_file(task.game, rel) for rel, body in files.items())
    bodies = [json.dumps(mp.state(task, s)[0], sort_keys=True) for s in mp.subsets(n)]
    assert len(set(bodies)) == len(bodies)  # every place changes something of its own


def test_built_tasks_match_the_specs(tmp_path):
    task = next(t for t in mp.tasks("dev") if t.game == "coin-arena")
    expected = mp.build_task(task, tmp_path, ["X"])
    assert expected["target_tests"] == ["X"] and len(expected["places"]) == len(task.places)
    folder = tmp_path / task.id
    for rel, body in mp.state(task, ())[0].items():
        assert mp._read(folder / "workspace" / rel) == body
        assert mp._read(folder / "solution" / "files" / rel) == mp.clean_file(task.game, rel)
    assert task.report in (folder / "instruction-unity.md").read_text("utf-8")
