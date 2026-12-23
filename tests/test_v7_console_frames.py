"""unity.console_frames (v7): where the game's own exceptions happened."""

import json

from frognano.harness.leaf_unity import console_frames as cf
from frognano.harness.leaf_unity.toolbox import UnityToolbox

GUID = "0123456789abcdef0123456789abcdef"
NRE = "NullReferenceException: Object reference not set to an instance of an object"


def _project(tmp_path, enabled=1, active=1, in_scene=True):
    scripts = tmp_path / "Assets" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "Hub.cs").write_text(
        "public class Hub : MonoBehaviour {\n    static Hub s_Instance;\n"
        "    public static Hub Instance { get { return s_Instance; } }\n    public int coins;\n"
        "    void Awake() {\n        s_Instance = this;\n    }\n}\n", "utf-8")
    (scripts / "Hub.cs.meta").write_text(f"fileFormatVersion: 2\nguid: {GUID}\n", "utf-8")
    (scripts / "Hud.cs").write_text("class Hud {\n  void Start() {\n    label.text = Hub.Instance.coins.ToString();\n  }\n}\n", "utf-8")
    (scripts / "Mover.cs").write_text("class Mover {\n  void Update() {\n    if (!Hub.Instance.running) return;\n  }\n}\n", "utf-8")
    scene = tmp_path / "Assets" / "Scenes"
    scene.mkdir()
    body = "%%YAML 1.1\n--- !u!1 &10\nGameObject:\n  m_Name: Level Hub\n  m_IsActive: %d\n" % active
    if in_scene:
        body += ("--- !u!114 &11\nMonoBehaviour:\n  m_GameObject: {fileID: 10}\n  m_Enabled: %d\n"
                 "  m_Script: {fileID: 11500000, guid: %s, type: 3}\n" % (enabled, GUID))
    (scene / "Main.unity").write_text(body, "utf-8")
    return tmp_path


def _entries():
    hud = {"type": "Error", "message": NRE, "stackTrace": "Hud.Start () (at Assets/Scripts/Hud.cs:3)\nUnityEngine.Foo ()"}
    mover = {"type": "Error", "message": NRE,
             "stackTrace": "  at Mover.Update () [0x0007a] in C:\\w\\p\\Assets\\Scripts\\Mover.cs:3 \n"}
    return [hud, mover, dict(mover), dict(mover), {"type": "Error", "message": "MCP-FOR-UNITY: noise", "stackTrace": ""},
            {"type": "Error", "message": "Something else, no frame", "stackTrace": ""}]


def test_entries_are_grouped_by_place_and_counted():
    rows = cf.sites(_entries(), ("MCP-FOR-UNITY",))
    assert [(r["path"], r["line"], r["count"]) for r in rows] == [
        ("Assets/Scripts/Hud.cs", 3, 1), ("Assets/Scripts/Mover.cs", 3, 3), (None, None, 1)]


CITES = "at Hud.Start in Assets/Scripts/Hud.cs:3\nMover.Update () (at Assets/Scripts/Mover.cs:3)"


def test_only_exceptions_that_a_failing_test_reports_are_shown(tmp_path):
    project = _project(tmp_path, enabled=0)
    rows = cf.sites(_entries(), ("MCP-FOR-UNITY",))
    assert cf.reported(rows[0], CITES) and not cf.reported(rows[0], "at Hud.Start in Assets/Scripts/Hud.cs:31")
    assert not cf.reported(rows[2], CITES)  # an entry without a place
    section, record = cf.run_section(_entries(), project, ("MCP-FOR-UNITY",), "Mover.Update () (at Assets/Scripts/Mover.cs:3)")
    assert "Mover.cs:3" in section and "Hud.cs:3" not in section and "Something else" not in section
    assert record["sites"] == 2 and record["reported"] == 1
    # With no failing test naming a place, only what the files themselves say is left.
    alone, record = cf.run_section(_entries(), project, ("MCP-FOR-UNITY",), "Expected: 3 But was: 0")
    assert "Exceptions the game itself" not in alone and record["reported"] == 0 and record["instances"] == 1


def test_a_static_member_is_resolved_to_where_it_is_set_and_to_the_component(tmp_path):
    section, record = cf.run_section(_entries(), _project(tmp_path, enabled=0), ("MCP-FOR-UNITY",), CITES)
    assert "[logged 3 times]" in section and "3: if (!Hub.Instance.running) return;" in section
    assert "On this line the null value can be `Hub.Instance`." in section
    assert "`Hub.Instance` gets its value in Hub.Awake (Assets/Scripts/Hub.cs:6)." in section  # the field behind the property
    assert "In the project: Assets/Scenes/Main.unity: the Hub component on GameObject 'Level Hub' is disabled (m_Enabled: 0)." in section
    assert cf.LIFECYCLE in section and record["shared"] and record["facts"]


def test_a_healthy_component_gets_the_place_but_no_claim(tmp_path):
    section, record = cf.run_section(_entries(), _project(tmp_path), (), CITES)
    assert "`Hub.Instance` gets its value in Hub.Awake" in section
    assert "In the project" not in section and cf.LIFECYCLE not in section and "probably" not in section
    assert record["facts"] is False and record["instances"] == 0
    assert cf.null_note(cf.sites(_entries()), tmp_path) == ""  # read_console: nothing against it, nothing said
    assert cf.run_section([{"message": "no frame", "stackTrace": ""}], tmp_path, (), CITES)[0] == ""


def test_an_engine_expression_says_nothing(tmp_path):
    project = _project(tmp_path)
    (project / "Assets" / "Scripts" / "Mover.cs").write_text(
        "class Mover {\n  void Update() {\n    y += Time.deltaTime * transform.position.x;\n  }\n}\n", "utf-8")
    section, record = cf.run_section(_entries(), project, (), CITES)
    assert "Mover.cs:3" in section and "3: y += Time.deltaTime" in section and record["sites"] == 2
    assert "Time.deltaTime`" not in section and "transform" not in section.split("3: y +=")[1].split("\n", 1)[1]


def _hero(tmp_path, active=1, hero="{fileID: 21}"):
    """A field of the failing class whose member is set by a derived class, in a prefab."""
    project = _project(tmp_path)
    scripts = project / "Assets" / "Scripts"
    (scripts / "Game.cs").write_text(
        "public class Game : MonoBehaviour {\n    [SerializeField]\n    private Actor m_Hero;\n"
        "    public Flag m_Ready = new Flag();\n"
        "    void Start()\n    {\n        m_Hero.IsDead.Add(OnDead);\n        m_Ready.Value.ToString();\n    }\n}\n", "utf-8")
    (scripts / "Game.cs.meta").write_text("fileFormatVersion: 2\nguid: " + "a" * 32 + "\n", "utf-8")
    (scripts / "Actor.cs").write_text(
        "public abstract class Actor : MonoBehaviour {\n    public virtual Flag IsDead { get; set; }\n}\n", "utf-8")
    (scripts / "Knight.cs").write_text(
        "public class Knight : Actor\n{\n    void Awake ()\n    {\n        if (x)\n        {\n            y = 1;\n        }\n"
        "        IsDead = new Flag();\n    }\n}\n", "utf-8")
    (scripts / "Knight.cs.meta").write_text("fileFormatVersion: 2\nguid: " + "b" * 32 + "\n", "utf-8")
    (project / "Assets" / "Knight.prefab").write_text(
        "%%YAML 1.1\n--- !u!1 &20\nGameObject:\n  m_Name: Knight\n  m_IsActive: %d\n"
        "--- !u!114 &21\nMonoBehaviour:\n  m_GameObject: {fileID: 20}\n  m_Enabled: 1\n"
        "  m_Script: {fileID: 11500000, guid: %s, type: 3}\n" % (active, "b" * 32), "utf-8")
    scene = project / "Assets" / "Scenes" / "Main.unity"
    scene.write_text(scene.read_text("utf-8") + (
        "--- !u!1 &30\nGameObject:\n  m_Name: Rules\n  m_IsActive: 1\n"
        "--- !u!114 &31\nMonoBehaviour:\n  m_GameObject: {fileID: 30}\n  m_Enabled: 1\n"
        "  m_Script: {fileID: 11500000, guid: %s, type: 3}\n  m_Hero: %s\n" % ("a" * 32, hero)), "utf-8")
    entry = {"type": "Error", "message": NRE, "stackTrace": "Game.Start () (at Assets/Scripts/Game.cs:7)"}
    return project, [entry] * 4, "at Game.Start in Assets/Scripts/Game.cs:7"


def test_a_field_is_followed_to_the_derived_class_that_sets_its_member(tmp_path):
    project, entries, cites = _hero(tmp_path, active=0)
    section, record = cf.run_section(entries, project, (), cites)
    assert "On this line the null value can be `m_Hero` or `m_Hero.IsDead`." in section
    assert "`m_Hero.IsDead` gets its value in Knight.Awake (Assets/Scripts/Knight.cs:9)." in section
    assert "In the project: Assets/Knight.prefab: the Knight component is on GameObject 'Knight', which is inactive (m_IsActive: 0)." in section
    assert cf.LIFECYCLE in section and record["facts"] and "m_Ready" not in section
    healthy = cf.run_section(entries, _hero(tmp_path / "ok")[0], (), cites)[0]
    assert "Knight.Awake" in healthy and "In the project" not in healthy


def test_an_empty_serialized_reference_is_named(tmp_path):
    project, entries, cites = _hero(tmp_path, hero="{fileID: 0}")
    section, _ = cf.run_section(entries, project, (), cites)
    assert "the field m_Hero of the Game component on GameObject 'Rules' is not assigned ({fileID: 0})" in section
    assert cf.LIFECYCLE not in section  # nothing about a component that cannot run


def test_a_value_given_where_the_member_is_declared_is_not_a_candidate(tmp_path):
    project, _, _ = _hero(tmp_path)
    found = cf.null_candidates(cf.Project(project), "Assets/Scripts/Game.cs", "m_Ready.Value.ToString();")
    assert [item["expr"] for item in found] == []
    text = (project / "Assets" / "Scripts" / "Knight.cs").read_text("utf-8")
    assert cf._assignment(text, "IsDead") == (9, "Awake") and cf._assignment(text, "y") == (7, "Awake")
    assert cf._assignment("class A {\n  int n = 3;\n}\n", "n") == (2, None)


def test_a_static_instance_that_cannot_run_is_named_without_any_exception(tmp_path):
    section, record = cf.run_section([], _project(tmp_path / "a", enabled=0), (), "Expected: 3 But was: 0")
    assert "Hub keeps itself in a static field for other scripts to use (`s_Instance = this`, Assets/Scripts/Hub.cs:6)" in section
    assert "is disabled (m_Enabled: 0)" in section and record["instances"] == 1
    assert "which is inactive (m_IsActive: 0)" in cf.run_section([], _project(tmp_path / "b", active=0))[0]
    assert cf.run_section([], _project(tmp_path / "c")) [0] == ""
    assert cf.run_section([], _project(tmp_path / "d", in_scene=False))[0] == ""  # may be added from code


class _Session:
    repo_path = "/app"

    def __init__(self, workspace):
        self.workspace, self.calls = str(workspace), []

    def read(self, uri, *, timeout):
        return "{}"

    def call(self, name, arguments, *, timeout):
        self.calls.append((name, dict(arguments)))
        if name == "read_console" and arguments.get("format") == "json":
            return json.dumps({"success": True, "data": _entries()})
        if name == "read_console":
            return json.dumps({"success": True, "data": [NRE, NRE]})
        return json.dumps({"success": True})


def test_read_console_shows_places_only_with_the_flag(tmp_path):
    project = _project(tmp_path, enabled=0)
    off = UnityToolbox(_Session(project), open_scene="Assets/Scenes/Main.unity")
    off._sync = lambda: None
    assert off.execute("read_console", {}) == f"- {NRE}\n- {NRE}"
    on = UnityToolbox(_Session(project), open_scene="Assets/Scenes/Main.unity")
    on._sync = lambda: None
    on.console_frames = True
    out = on.execute("read_console", {"count": 5})
    assert "Assets/Scripts/Hud.cs:3" in out and "[logged 3 times]" in out and "is disabled (m_Enabled: 0)" in out
    assert cf.NOT_REPORTED not in out  # no failing run yet: nothing to compare with
    sent = [a for n, a in on.session.calls if n == "read_console"][-1]
    assert sent["include_stacktrace"] is True and sent["format"] == "json"
    assert on.console_frame_stats["reads"] == 1
    assert on._game_exceptions() == ""  # nothing was read after a run
    on._run_console = on._console_error_rows()
    got = on._game_exceptions("Mover.Update () (at Assets/Scripts/Mover.cs:3)")
    assert got.startswith("Exceptions the game itself logged during the failing tests") and on._run_console is None
    assert on.console_frame_stats["unreported"] == 1 and on.console_frame_stats["facts"] == 1
    on._failures_text = "Mover.Update () (at Assets/Scripts/Mover.cs:3)"
    out = on.execute("read_console", {"count": 5})
    hud, mover = out.split("- ")[1], out.split("- ")[2]
    assert "Hud.cs:3" in hud and cf.NOT_REPORTED in hud and "Mover.cs:3" in mover and cf.NOT_REPORTED not in mover
