"""v4 checks of a Unity project against itself (frognano/harness/leaf_unity/consistency.py).

Uses the RedRunner project under games/redrunner (no Unity): a copy of its text files, with
the faulty files of a few exam tasks laid over it. The failure messages are those of the
tasks' visible runs in the gate."""

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano.harness.leaf_unity import consistency as cs
from frognano.harness.leaf_unity import toolbox as toolbox_module
from frognano.harness.leaf_unity.toolbox import UnityToolbox

REPO = Path(__file__).resolve().parents[1]
BASE = REPO / "games" / "redrunner"
TASKS = REPO / "tasks" / "redrunner"
KEEP = (".prefab", ".unity", ".asset", ".cs", ".meta", ".anim", ".controller")

pytestmark = pytest.mark.skipif(
    not (BASE / "ProjectSettings/TagManager.asset").is_file() or not TASKS.is_dir(),
    reason="RedRunner project or tasks not present",
)


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    root = tmp_path_factory.mktemp("redrunner")
    for path in (BASE / "Assets").rglob("*"):
        if path.is_file() and path.suffix in KEEP:
            out = root / path.relative_to(BASE)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, out)
    (root / "ProjectSettings").mkdir()
    shutil.copy2(
        BASE / "ProjectSettings/TagManager.asset",
        root / "ProjectSettings/TagManager.asset",
    )
    return root


@pytest.fixture
def faulty(project):
    """Lay a task's workspace over the copy; restore the base files afterwards."""
    laid: list[Path] = []

    def apply(task: str) -> cs.ProjectModel:
        overlay = TASKS / task / "workspace"
        for path in overlay.rglob("*"):
            if path.is_file():
                rel = path.relative_to(overlay)
                shutil.copy2(path, project / rel)
                laid.append(rel)
        return cs.ProjectModel(project)

    yield apply
    for rel in laid:
        shutil.copy2(BASE / rel, project / rel)


def failure(message, test="T", stack=""):
    return cs.Failure(test, message, stack)


def test_the_clean_project_gives_no_finding_without_failures(project):
    assert cs.check(cs.ProjectModel(project), []) == []


def test_a_named_object_is_compared_with_its_peers(faulty):
    model = faulty("rr-test-a4-water-trigger")
    message = (
        'KEYPOINT_FAILED {"keypoint":"hazard_kills","expected":"dead after touching Water '
        '\'Water (18)\' at (280.32, 0.64) in the block of Middle_9","actual":"alive"}'
    )
    found = cs.check(model, [failure(message)])
    assert found and found[0].kind == "named_object"
    assert "Middle_9.prefab" in found[0].text and "Water (18)" in found[0].text
    assert "BoxCollider2D.m_IsTrigger is 0" in found[0].text


def test_the_object_with_the_named_component_is_chosen_over_a_container(faulty):
    model = faulty("rr-test-m-start-water-coin")
    message = "expected coins = 1 after touching Coin 'Coin' at (10.24, 8.64) in the block of Start"
    found = cs.check(model, [failure(message)])
    assert "'Start/Coin/Coin'" in found[0].text
    assert "Coin.m_UseOnTriggerEnter2D is 0" in found[0].text


def test_an_undefined_layer_name_is_found_through_its_constant(faulty, project):
    model = faulty("rr-test-cc-ground-layer")
    found = cs.check(
        model, [failure("character did not come to rest on the Start block")]
    )
    layer = [f for f in found if f.kind == "name_table"]
    assert layer and 'GROUND_LAYER_NAME = "Grounds"' in layer[0].text
    assert "9 Ground" in layer[0].text
    rel = "Assets/Scripts/RedRunner/Utilities/GroundCheck.cs"
    rows = (project / rel).read_text(encoding="utf-8").split("\n")
    observation = (
        rel + "\n" + "\n".join(f"{i}. {row}" for i, row in enumerate(rows, start=1))
    )
    annotated, lines = cs.annotate_read(model, observation)
    assert lines >= 1
    const_row = next(r for r in annotated.split("\n") if '"Grounds"' in r)
    assert 'no layer named "Grounds"' in const_row


def test_a_named_asset_left_out_of_its_siblings_list(faulty):
    model = faulty("rr-test-a4-generation-list")
    message = '{"keypoint":"terrain_variety","actual":"missing Middle_6","tick":300}'
    found = cs.check(model, [failure(message)])
    assert found[0].kind == "unlisted_asset"
    assert (
        "Middle_6.prefab is missing from Assets/Generation Settings.asset, m_MiddleBlocks"
        in found[0].text
    )
    # The entry points at the same kind of object as the siblings' entries (the block's root
    # component), read from Middle_6.prefab and its .meta, not from the clean project.
    assert (
        "`- {fileID: 114855586137282916, guid: 2d64712e7f51a2044b6538986806f5a7, type: 3}`"
        in found[0].text
    )


def test_an_edit_that_leaves_a_reference_pointing_at_nothing(project):
    model = cs.ProjectModel(project)
    rel = "Assets/Generation Settings.asset"
    before = (project / rel).read_text(encoding="utf-8")
    right = "  - {fileID: 114855586137282916, guid: 2d64712e7f51a2044b6538986806f5a7, type: 3}\n"
    wrong = right.replace("114855586137282916", "1234567")
    assert cs.edit_check(model, rel, before, before.replace(right, wrong)).startswith(
        cs.MARK
    )
    assert "Middle_6.prefab has no object with fileID 1234567" in cs.edit_check(
        model, rel, before, before.replace(right, wrong)
    )
    assert cs.edit_check(model, rel, before.replace(right, ""), before) == ""
    local = "Assets/Prefabs/Blocks/Middle_9.prefab"
    text = (project / local).read_text(encoding="utf-8")
    broken = text.replace("m_GameObject: {fileID: ", "m_GameObject: {fileID: 9", 1)
    assert "is not in this file" in cs.edit_check(model, local, text, broken)
    assert cs.edit_check(model, "Assets/Scripts/A.cs", "", "{fileID: 5}") == ""


def test_a_unity_format_frame_and_the_empty_field_it_uses(faulty):
    model = faulty("rr-test-a1-groundcheck-ref")
    stack = "RedRunner.Characters.RedCharacter.Awake () (at Assets/Scripts/RedRunner/Characters/RedCharacter.cs:268)\n"
    assert cs.project_frame(stack) == (
        "RedRunner.Characters.RedCharacter.Awake",
        "Assets/Scripts/RedRunner/Characters/RedCharacter.cs",
        268,
    )
    message = "Unhandled log message: '[Exception] NullReferenceException: Object reference not set'"
    found = cs.check(model, [failure(message, stack=stack)])
    assert found[0].kind == "exception_frame"
    assert "RedCharacter.cs:268" in found[0].text
    assert "m_GroundCheck is {fileID: 0} (empty)" in found[0].text
    assert "RedRunner.prefab:" in found[0].text


def test_frames_under_assets_tests_are_skipped():
    stack = (
        "RedRunner.TestKit.Keypoint.Check () (at Assets/Tests/TestKit/Keypoint.cs:10)\n"
        "RedRunner.Coin.Collect () (at Assets/Scripts/RedRunner/Coin.cs:5)\n"
    )
    assert cs.project_frame(stack)[1] == "Assets/Scripts/RedRunner/Coin.cs"
    assert cs.project_frame("at Foo.Bar () (at <abc>:0)") is None


def test_an_event_that_nothing_raises(faulty):
    model = faulty("rr-test-c3-reset-event")
    found = [f for f in cs.check(model, []) if f.kind == "event_never_raised"]
    assert len(found) == 1 and "GameManager.OnReset" in found[0].text


def test_a_method_that_skips_what_its_siblings_call(faulty):
    model = faulty("rr-test-c3-water-die")
    found = [
        f
        for f in cs.check(model, [], "Bug report: Water no longer kills the runner.")
        if f.kind == "code_peers"
    ]
    assert len(found) == 1
    assert found[0].text.startswith(
        "Water.Kill (Assets/Scripts/RedRunner/Enemies/Water.cs:"
    )
    assert (
        "does not call Die()" in found[0].text
        and "3 of the 3 other Enemy subclasses" in found[0].text
    )


def test_code_peer_findings_need_words_of_the_report_or_failure(project):
    model = cs.ProjectModel(project)
    # The clean project has two UIScreen.Start methods unlike their siblings: shown only
    # when the report is about those screens.
    assert [
        f
        for f in cs.check(model, [], "The runner cannot jump.")
        if f.kind == "code_peers"
    ] == []
    shown = [
        f
        for f in cs.check(model, [], "The end screen does not start.")
        if f.kind == "code_peers"
    ]
    assert any("EndScreen.Start" in f.text for f in shown)


def test_a_subscriber_that_never_unsubscribes(tmp_path):
    # RedRunner's OnReset subscribers mostly stay subscribed, so the rule is shown on a
    # small project of its own: four enemies unsubscribe in OnDestroy, the fifth does not.
    scripts = tmp_path / "Assets" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "Game.cs").write_text(
        "public class Game : MonoBehaviour { public static event System.Action OnReset;"
        " void R() { OnReset(); } }",
        encoding="utf-8",
    )
    for name in ("Saw", "Spike", "Water", "Mace", "Eye"):
        off = "" if name == "Eye" else "void OnDestroy() { Game.OnReset -= Reset; }"
        (scripts / f"{name}.cs").write_text(
            f"public class {name} : Enemy {{\n void Awake() {{ Game.OnReset += Reset; }}\n {off}\n"
            " void Reset() {} }",
            encoding="utf-8",
        )
    model = cs.ProjectModel(tmp_path)
    found = [
        f
        for f in cs.check(model, [], "The eye keeps old state after a reset.")
        if f.kind == "code_peers"
    ]
    assert len(found) == 1 and found[0].text.startswith("Eye subscribes to OnReset")
    assert "4 of the 4 other subscribers do" in found[0].text
    assert [
        f
        for f in cs.check(model, [], "Coins are not counted.")
        if f.kind == "code_peers"
    ] == []


def test_an_animator_parameter_no_controller_defines(faulty):
    model = faulty("rr-test-cc-chest-param")
    found = [f for f in cs.check(model, []) if f.kind == "name_table"]
    assert (
        len(found) == 1
        and 'SetBool("IsOpen")' in found[0].text
        and "Open" in found[0].text
    )


def test_a_dangling_reference_after_a_removed_component(faulty):
    model = faulty("rr-test-m-start-water-coin")
    found = [f for f in cs.check(model, []) if f.kind == "dangling_reference"]
    assert (
        found
        and "Start.prefab" in found[0].text
        and "61238218146003414" in found[0].text
    )


def test_guids_and_layers_are_annotated_in_yaml_reads(project):
    model = cs.ProjectModel(project)
    rows = (
        (project / "Assets/Generation Settings.asset")
        .read_text(encoding="utf-8")
        .split("\n")
    )
    observation = "Assets/Generation Settings.asset\n" + "\n".join(
        f"{i}. {row}" for i, row in enumerate(rows, start=1)
    )
    annotated, lines = cs.annotate_read(model, observation)
    assert lines > 10 and "# [harness] Middle_6.prefab" in annotated
    assert "# [harness] TerrainGenerationSettings.cs" in annotated
    # An Edit copied from the annotated Read is matched against the file without the notes.
    assert cs.strip_annotations(annotated.split("\n", 1)[1]).count("[harness]") == 0
    row = next(r for r in annotated.split("\n") if "Middle_6.prefab" in r)
    assert cs.strip_annotations(row).endswith("type: 3}")
    same, none = cs.annotate_read(
        model, "notes.txt\n1. guid: 2d64712e7f51a2044b6538986806f5a7"
    )
    assert none == 0 and same.endswith("2d64712e7f51a2044b6538986806f5a7")


def test_render_caps_the_section():
    findings = [cs.Finding("named_object", 1, "x" * 500) for _ in range(10)]
    text = cs.render(findings)
    assert text.startswith(cs.HEADER) and text.count("\n- ") <= 4
    assert cs.render([]) == ""


def test_the_toolbox_shows_the_section_only_when_asked(monkeypatch, project):
    monkeypatch.setattr(
        toolbox_module,
        "render_test_feedback",
        lambda **kw: (
            "PlayMode tests: 0/1 passed, 1 failed.\n- T: boom\nLikely locations across code and assets (most likely first):\n  1. x",
            [],
        ),
    )
    data = {
        "status": "failed",
        "result": {
            "summary": {"total": 1, "passed": 0, "failed": 1},
            "results": [
                {
                    "fullName": "Tests.T",
                    "state": "Failed",
                    "message": "boom",
                    "stackTrace": "RedRunner.Characters.RedCharacter.Awake () (at Assets/Scripts/RedRunner/Characters/RedCharacter.cs:268)",
                }
            ],
        },
    }
    session = SimpleNamespace(workspace=str(project), repo_path="/app")
    off = UnityToolbox(session, feedback="F4")
    off._get_graph = lambda: None
    assert cs.HEADER not in off._format_feedback_condition("PlayMode", data)
    on = UnityToolbox(session, feedback="F4", consistency=True)
    on._get_graph = lambda: None
    out = on._format_feedback_condition("PlayMode", data)
    assert out.index(cs.HEADER) < out.index("Likely locations")
    assert on.check_runs == 1 and on.checks == {"exception_frame": 1}
    assert on._clip_extra > 0


def test_f4_drops_an_anomaly_most_peers_share(project):
    from frognano.harness.leaf_unity.code_asset_graph import CodeAssetGraph

    def chest_range(graph):
        return [
            n.anomaly
            for n in graph.nodes.values()
            if n.field == "m_RandomForceYMaximum"
            and cs._STEM.sub("", n.object_name or "") == "Chest Big"
        ]

    v1 = CodeAssetGraph(project, open_scene="Assets/Scenes/Play.unity")
    v4 = CodeAssetGraph(
        project, open_scene="Assets/Scenes/Play.unity", shared_anomalies=True
    )
    try:
        assert any(
            a > 0 for a in chest_range(v1)
        )  # every big chest has minimum = maximum
        assert chest_range(v4) and all(a == 0 for a in chest_range(v4))
    finally:
        v1.close()
        v4.close()
