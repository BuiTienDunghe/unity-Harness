"""v6 flags: unity.track_shell_changes, unity.anomaly_peer_filter, unity.audit_cards."""

from pathlib import Path
from types import SimpleNamespace

from frognano.config import UnityConfig
from frognano.harness.leaf_unity import audit_cards
from frognano.harness.leaf_unity.code_asset_graph import CodeAssetGraph
from frognano.harness.leaf_unity.shell_changes import ShellChangeTracker

# --- config -----------------------------------------------------------------


def test_flags_default_off_and_parse():
    off = UnityConfig.from_dict({})
    assert not (off.audit_cards or off.track_shell_changes or off.anomaly_peer_filter)
    on = UnityConfig.from_dict(
        {"audit_cards": True, "track_shell_changes": True, "anomaly_peer_filter": True}
    )
    assert on.audit_cards and on.track_shell_changes and on.anomaly_peer_filter


# --- track_shell_changes ------------------------------------------------------


def _collider(i: int, trigger: int = 0) -> str:
    return (
        f"--- !u!61 &{100 + i}\nBoxCollider2D:\n  m_GameObject: {{fileID: {i}}}\n"
        f"  m_IsTrigger: {trigger}\n  m_Size: {{x: 1, y: 1}}\n"
    )


def test_tracker_reports_mass_replace_and_ignores_tests(tmp_path):
    assets = tmp_path / "Assets"
    (assets / "Tests").mkdir(parents=True)
    (assets / "Tests" / "T.cs").write_text("class T {}\n")
    prefab = assets / "A.prefab"
    prefab.write_text("%YAML 1.1\n" + "".join(_collider(i) for i in range(44)))
    tracker = ShellChangeTracker(tmp_path)
    tracker.baseline()
    # nothing changed
    assert tracker.after_bash() == ([], "")
    prefab.write_text(prefab.read_text().replace("m_IsTrigger: 0\n", "m_IsTrigger: 1\n"))
    (assets / "Tests" / "T.cs").write_text("class T { }\n")
    descriptions, warning = tracker.after_bash()
    assert descriptions == ["Bash changed A.prefab: 44 lines"]
    assert "44 places in A.prefab" in warning and "m_IsTrigger 0→1 ×44" in warning
    # the snapshot moved on: the same state is not reported twice
    assert tracker.after_bash() == ([], "")


def test_tracker_small_change_and_refresh(tmp_path):
    assets = tmp_path / "Assets"
    assets.mkdir()
    script = assets / "C.cs"
    script.write_text("a\nb\nc\n")
    tracker = ShellChangeTracker(tmp_path)
    tracker.baseline()
    script.write_text("a\nB\nc\n")
    tracker.refresh()  # an Edit by the agent: not Bash's
    assert tracker.after_bash() == ([], "")
    script.write_text("a\nB\nc\nd\n")
    descriptions, warning = tracker.after_bash()
    assert descriptions == ["Bash changed C.cs: 1 lines"] and warning == ""
    (assets / "New.cs").write_text("x\n")
    assert tracker.after_bash()[0] == ["Bash changed New.cs: 1 lines"]


def test_environment_records_bash_changes(tmp_path):
    from frognano.harness.leaf_unity.environment import ExtendedLeafEnvironment

    assets = tmp_path / "Assets"
    assets.mkdir()
    prefab = assets / "A.prefab"
    prefab.write_text("%YAML 1.1\n" + "".join(_collider(i) for i in range(20)))
    noted: list[str] = []
    toolbox = SimpleNamespace(
        session=SimpleNamespace(workspace=str(tmp_path), repo_path="/app"),
        names=(),
        note_change=noted.append,
        mark_dirty=lambda: None,
    )

    class Env(ExtendedLeafEnvironment):
        def __init__(self, flag):
            self.calls = []
            super().__init__(SimpleNamespace(), toolbox=toolbox, track_shell_changes=flag)

        def _execute_unity(self, name, arguments):
            if name == "Bash":
                prefab.write_text(prefab.read_text().replace("m_IsTrigger: 0\n", "m_IsTrigger: 1\n"))
            return "done\n[5 turns left]"

    env = object.__new__(Env)
    try:
        env.__init__(True)
    except Exception:  # the upstream constructor needs a real runtime
        pass
    if getattr(env, "shell_changes", None) is None:
        env.shell_changes = ShellChangeTracker(tmp_path)
        env.toolbox = toolbox
    out = env.execute("Bash", {"command": "python fix.py"})
    assert noted == ["Bash changed A.prefab: 20 lines"]
    assert out.splitlines()[-1] == "[5 turns left]"
    assert "[harness] This command changed 20 places" in out


# --- anomaly_peer_filter ----------------------------------------------------------


def _tile(go: int, name: str, colliders: int, size: str = "1") -> str:
    comps = [go + 1] + [go + 10 + k for k in range(colliders)]
    text = (
        f"--- !u!1 &{go}\nGameObject:\n  m_Component:\n"
        + "".join(f"  - component: {{fileID: {c}}}\n" for c in comps)
        + f"  m_Layer: 0\n  m_Name: {name}\n  m_TagString: Untagged\n  m_IsActive: 1\n"
        + f"--- !u!114 &{go + 1}\nMonoBehaviour:\n  m_GameObject: {{fileID: {go}}}\n"
        "  m_Script: {fileID: 11500000, guid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa, type: 3}\n"
    )
    for k in range(colliders):
        text += (
            f"--- !u!61 &{go + 10 + k}\nBoxCollider2D:\n  m_GameObject: {{fileID: {go}}}\n"
            f"  m_IsTrigger: 0\n  m_Size: {{x: {size}, y: 1}}\n"
        )
    return text


def _project(tmp_path: Path, tiles: str) -> Path:
    assets = tmp_path / "Assets"
    (assets / "Prefabs").mkdir(parents=True)
    (assets / "Scripts").mkdir()
    (assets / "Scripts" / "Mover.cs").write_text(
        "using UnityEngine;\npublic class Mover : MonoBehaviour { public float speed = 1f; }\n"
    )
    (assets / "Scripts" / "Mover.cs.meta").write_text(
        "fileFormatVersion: 2\nguid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n"
    )
    (assets / "Prefabs" / "Start.prefab").write_text("%YAML 1.1\n" + tiles)
    return tmp_path


def _dup(graph) -> list[str]:
    return sorted(
        n.object_name
        for n in graph.nodes.values()
        if n.subkind == "game_object" and "duplicate" in (n.anomaly_why or "")
    )


def test_peer_filter_drops_a_stack_of_identical_colliders(tmp_path):
    tiles = "".join(_tile(1000 + 100 * i, f"Tile ({i})", 1) for i in range(1, 10))
    tiles += _tile(5000, "Tile (10)", 4)  # one tile with 4 identical colliders
    tiles += _tile(6000, "Odd", 2, "2")  # two colliders: kept
    project = _project(tmp_path, tiles)
    off = CodeAssetGraph(project, shared_anomalies=True)
    on = CodeAssetGraph(project, shared_anomalies=True, anomaly_peer_filter=True)
    assert "Tile (10)" in _dup(off)
    assert "Tile (10)" not in _dup(on)
    assert "Odd" in _dup(off) and "Odd" in _dup(on)  # a single added collider stays flagged


# --- audit_cards ------------------------------------------------------------------


def _finding(detector, severity, file, obj="", field="", message="m", evidence=None):
    return SimpleNamespace(
        detector=detector,
        severity=severity,
        message=message,
        evidence=evidence or {},
        anchor=SimpleNamespace(file=file, object=obj, field=field, script=None),
    )


def test_audit_cards_filter_and_render():
    findings = [
        _finding("static.not_covered", "warning", "Assets"),
        _finding("static.dangling_file_id", "info", "Assets/A.prefab"),
        _finding("static.missing_asset_ref", "warning", "Assets/S.asset", "o", "m_Sprite"),
        _finding("static.missing_script", "warning", "Assets/Start Screen.controller"),
        _finding("static.trigger_flag_mismatch", "warning", "Assets/Prefabs/Coin.prefab", "Coin", "m_IsTrigger", "trigger off"),
        _finding("static.dangling_file_id", "error", "Assets/Prefabs/Chest.prefab", "Chest", "m_GroundCheck", "null"),
    ]
    text = audit_cards.render(findings)
    lines = text.splitlines()
    assert len(lines) == 2 and lines[0].startswith("[audit] Prefabs/Chest.prefab Chest.m_GroundCheck: null")
    assert "Coin.m_IsTrigger" in lines[1]
    assert audit_cards.render([]) == ""


def test_audit_cards_prompt_and_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(audit_cards, "run_audit", lambda ws, timeout=0: [
        _finding("static.dangling_file_id", "error", "Assets/X.prefab", "X", "m_F", "bad")
    ])
    text, record = audit_cards.with_audit_cards("Fix it.", tmp_path)
    assert text.startswith("Fix it.\n\n[audit] X.prefab X.m_F: bad") and record["cards"] == 1
    monkeypatch.setattr(audit_cards, "run_audit", lambda ws, timeout=0: [])
    assert audit_cards.with_audit_cards("Fix it.", tmp_path)[0] == "Fix it."
    # a real failure (no Assets dir) is swallowed
    monkeypatch.undo()
    assert audit_cards.render(audit_cards.run_audit(tmp_path / "nope", timeout=60)) == ""


def test_pretest_retry_busy():
    from frognano.harness.leaf_unity.extension import with_pretest

    class Box:
        def __init__(self, answers):
            self.answers = list(answers)

        def execute(self, name, args):
            return self.answers.pop(0)

    ok = "FAIL Jump_ReachesDesignHeight\nLikely locations ..."
    text, rec = with_pretest("Fix it.", Box(["ERROR: could not start tests: busy", ok]), retry_busy=True, wait_sec=0)
    assert rec["shown"] and ok in text
    warn = "WARNING: x\nERROR: could not start tests: busy"
    text, rec = with_pretest("Fix it.", Box([warn] * 4), retry_busy=True, wait_sec=0)
    assert not rec["shown"] and text == "Fix it."
    text, rec = with_pretest("Fix it.", Box([warn]), retry_busy=False)
    assert rec["shown"]  # off: unchanged v5 behaviour
