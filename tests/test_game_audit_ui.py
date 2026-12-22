"""Python side of scripts/game_audit/ui: scene index, row -> Finding conversion, screen-graph analysis."""

from scripts.game_audit.evidence import Finding
from scripts.game_audit.ui import run as ui

SCENE = """%YAML 1.1
--- !u!1 &10
GameObject:
  m_Name: Canvas
--- !u!224 &11
RectTransform:
  m_GameObject: {fileID: 10}
  m_Father: {fileID: 0}
--- !u!1 &20
GameObject:
  m_Name: Play Button
--- !u!224 &21
RectTransform:
  m_GameObject: {fileID: 20}
  m_Father: {fileID: 11}
--- !u!1 &30
GameObject:
  m_Name: Play Button
--- !u!224 &31
RectTransform:
  m_GameObject: {fileID: 30}
  m_Father: {fileID: 11}
--- !u!1 &40
GameObject:
  m_Name: Exit Button
--- !u!224 &41
RectTransform:
  m_GameObject: {fileID: 40}
  m_Father: {fileID: 21}
"""


def row(**kw):
    base = {"detector": "ui.offscreen", "severity": "warning", "object": "Pause Button",
            "path": "Canvas/Pause Button", "component": "Button", "field": "m_AnchoredPosition",
            "message": "Pause Button is partly outside the screen.", "state": "IN_GAME", "res": "1920x1080", "evidence": {}}
    base.update(kw)
    return base


def test_scene_index_resolves_unique_paths_and_drops_ambiguous():
    idx = ui.scene_index(SCENE)
    assert idx["Canvas"] == "10"
    assert idx["Canvas/Play Button/Exit Button"] == "40"
    assert "Canvas/Play Button" not in idx   # two objects share that path


def test_rows_merge_across_resolutions_and_keep_highest_severity():
    rows = [row(res="1920x1080"), row(res="1280x960", severity="error"), row(res="1920x1080", state="PAUSE")]
    out = ui.to_findings(rows, {"Canvas/Pause Button": "77"})
    assert len(out) == 2
    ig = next(f for f in out if f.evidence["state"] == "IN_GAME")
    assert ig.severity == "error" and ig.layer == "ui"
    assert ig.evidence["resolutions"] == ["1920x1080", "1280x960"]
    assert ig.anchor.file == "Assets/Scenes/Play.unity" and ig.anchor.file_id == "77"
    assert ig.anchor.object == "Pause Button" and ig.anchor.component == "Button"


def test_exception_rows_anchor_to_the_script_line():
    r = row(detector="ui.exception_during_action", severity="error", object=None, path=None, component=None,
            file="Assets/Scripts/RedRunner/GameManager.cs", line=42, res="native")
    (f,) = ui.to_findings([r], {})
    assert f.anchor.file.endswith("GameManager.cs") and f.anchor.line == 42 and f.anchor.script == "GameManager"
    assert "resolutions" not in f.evidence


def edge(frm, to, name, **kw):
    e = {"from": frm, "to": to, "button": f"Canvas/{frm} Screen/{name}", "name": name, "changed": ["x"]}
    e.update(kw)
    return e


def test_graph_without_dead_ends_gives_no_findings():
    g = {"edges": [edge("START", "IN_GAME", "Play"), edge("IN_GAME", "PAUSE", "Pause"),
                   edge("PAUSE", "IN_GAME", "Resume"), edge("PAUSE", "START", "Home"),
                   edge("END", "IN_GAME", "Reset")]}
    out = ui.graph_findings(g, {})
    assert [f.detector for f in out] == []


def test_end_screen_without_way_back_is_a_dead_end():
    g = {"edges": [edge("START", "IN_GAME", "Play"), edge("IN_GAME", "PAUSE", "Pause"),
                   edge("PAUSE", "IN_GAME", "Resume"),
                   edge("END", "END", "Reset", changed=[]), edge("END", "END", "Home", changed=[])]}
    out = ui.graph_findings(g, {})
    assert [f.detector for f in out] == ["ui.dead_end_state"]
    assert out[0].anchor.object == "END Screen" and "END" in out[0].message


def test_click_ending_in_a_screenless_state_is_stuck():
    g = {"edges": [edge("START", "NONE", "Play"), edge("IN_GAME", "PAUSE", "Pause"), edge("PAUSE", "IN_GAME", "Resume")]}
    out = ui.graph_findings(g, {})
    assert "ui.stuck_state" in {f.detector for f in out}
    assert "ui.dead_end_state" in {f.detector for f in out}   # the start screen no longer starts the game


def test_skipped_edges_are_ignored_and_findings_are_valid_records():
    g = {"edges": [edge("START", "IN_GAME", "Play"), edge("START", "START", "Share", skipped="opens a web page")]}
    out = ui.graph_findings(g, {})
    assert {f.detector for f in out} <= {"ui.state_not_reached"}
    f = Finding.from_json(ui.to_findings([row()], {})[0].to_json())
    assert f.detector == "ui.offscreen"
