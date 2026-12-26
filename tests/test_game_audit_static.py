"""Tests for scripts/game_audit/static on small synthetic projects."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from scripts.game_audit.static import assets as assets_checks
from scripts.game_audit.static import compile_gate, contracts, cs, messages, peers
from scripts.game_audit.static.codeindex import CodeIndex
from scripts.game_audit.static.project import Project
from scripts.game_audit.static.run import audit

TAGS = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!78 &1
TagManager:
  serializedVersion: 2
  tags:
  - Enemy
  layers:
  - Default
  - TransparentFX
  - Ignore Raycast
  -
  - Water
  - UI
  -
  -
  - Ground
"""


def guid(name: str) -> str:
    return hashlib.md5(name.encode()).hexdigest()


def write(root: Path, rel: str, text: str, meta: bool = True) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    if meta:
        (root / (rel + ".meta")).write_text(f"fileFormatVersion: 2\nguid: {guid(rel)}\n", encoding="utf-8")


def go(fid: int, name: str, comps: list[int], tag: str = "Untagged", layer: int = 0) -> str:
    cs_ = "\n".join(f"  - component: {{fileID: {c}}}" for c in comps)
    return (f"--- !u!1 &{fid}\nGameObject:\n  m_ObjectHideFlags: 0\n  m_Component:\n{cs_}\n  m_Layer: {layer}\n"
            f"  m_Name: {name}\n  m_TagString: {tag}\n  m_IsActive: 1\n")


def box(fid: int, owner: int, trigger: int = 0, enabled: int = 1) -> str:
    return (f"--- !u!61 &{fid}\nBoxCollider2D:\n  m_GameObject: {{fileID: {owner}}}\n  m_Enabled: {enabled}\n  m_IsTrigger: {trigger}\n"
            "  m_UsedByComposite: 0\n")


def mono(fid: int, owner: int, script_rel: str | None, extra: str = "", script_guid: str | None = None) -> str:
    g = script_guid or (guid(script_rel) if script_rel else None)
    sref = f"{{fileID: 11500000, guid: {g}, type: 3}}" if g else "{fileID: 0}"
    return f"--- !u!114 &{fid}\nMonoBehaviour:\n  m_GameObject: {{fileID: {owner}}}\n  m_Enabled: 1\n  m_Script: {sref}\n{extra}"


HEAD = "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n"


def make(tmp: Path, scripts: dict[str, str], assets: dict[str, str]) -> Project:
    root = tmp / "proj"
    (root / "ProjectSettings").mkdir(parents=True)
    (root / "ProjectSettings" / "TagManager.asset").write_text(TAGS, encoding="utf-8")
    for rel, t in scripts.items():
        write(root, f"Assets/Scripts/{rel}", t)
    for rel, t in assets.items():
        write(root, f"Assets/Prefabs/{rel}", HEAD + t)
    return Project(root / "Assets", root / "ProjectSettings")


def build(tmp, scripts, assets):
    p = make(tmp, scripts, assets)
    ed, _ = compile_gate.project_defines(p)
    return p, CodeIndex.build(p, ed)


def names(fs):
    return [f.detector for f in fs]


# --- C# reader ---------------------------------------------------------------------------------


def test_source_reads_methods_fields_and_directives():
    src = cs.Source("A.cs", '''using UnityEngine;
public class A : MonoBehaviour {
  [SerializeField] private Animator m_Anim;
  public int count = 3;
  void Update() { /* } */ var s = "}"; }
#if UNITY_ANDROID
  void OnlyAndroid() {}
#endif
  public IEnumerator Start() { yield return null; }
}''')
    c = src.classes[0]
    assert [m.name for m in c.methods] == ["Update", "Start"]
    assert {f.name: f.serialized for f in c.fields} == {"m_Anim": True, "count": True}
    assert cs.inactive_regions(src.raw, cs.DEFAULT_DEFINES) == [(7, 7)]


def test_if_expressions():
    t = "#if A && !B\nx\n#elif C\ny\n#else\nz\n#endif\n"
    assert cs.active_lines(t, frozenset({"A"}))[1] is True
    assert cs.active_lines(t, frozenset({"A", "B"}))[1] is False
    assert cs.active_lines(t, frozenset({"C"}))[3] is True
    assert cs.active_lines(t, frozenset())[5] is True


# --- messages ----------------------------------------------------------------------------------

MSG_CS = """using UnityEngine;
public class Foo : MonoBehaviour {
  void OnTriggerEnter2d(Collider2D c) {}
  void OnTriggerEnte2D(Collider2D c) {}
  void OnCollisionEnter2D(Collider2D c) {}
  void update() {}
  int Start() { return 0; }
  void OnTriggerExit2D(Collider2D c) {}
  void UpdateScore() {}
}
"""


def test_unity_message_checks(tmp_path):
    _, ix = build(tmp_path, {"Foo.cs": MSG_CS}, {})
    fs = messages.check(ix)
    by = {(f.detector, f.anchor.method): f.severity for f in fs}
    assert by[("static.unity_message_misspelled", "OnTriggerEnter2d")] == "error"
    assert by[("static.unity_message_misspelled", "OnTriggerEnte2D")] == "warning"
    assert by[("static.unity_message_signature", "OnCollisionEnter2D")] == "warning"
    assert by[("static.unity_message_misspelled", "update")] == "error"
    assert ("static.unity_message_signature", "Start") in by
    assert not any(f.anchor.method in ("OnTriggerExit2D", "UpdateScore") for f in fs)


# --- asset structure ---------------------------------------------------------------------------


def test_missing_script_dangling_and_parse_error(tmp_path):
    scripts = {"Foo.cs": "public class Foo : UnityEngine.MonoBehaviour {}"}
    prefab = (go(10, "A", [11, 12]) + mono(11, 10, None, script_guid="deadbeef" * 4)
              + mono(12, 10, "Assets/Scripts/Foo.cs", "  m_Other: {fileID: 999}\n"))
    p, ix = build(tmp_path, scripts, {"A.prefab": prefab})
    write(p.root, "Assets/Prefabs/Bad.prefab", HEAD + "--- !u!1 &5\nGameObject:\n  m_Name: [unclosed\n  m_X: 1\n")
    p2 = Project(p.assets, p.settings)
    fs = assets_checks.check(p2, ix)
    d = names(fs)
    assert "static.missing_script" in d
    assert "static.dangling_file_id" in d
    assert "static.yaml_parse_error" in d


def test_unityevent_target_method_missing(tmp_path):
    scripts = {"Foo.cs": "public class Foo : UnityEngine.MonoBehaviour { public void Go() {} }"}
    ev = ("  m_OnClick:\n    m_PersistentCalls:\n      m_Calls:\n      - m_Target: {fileID: 11}\n"
          "        m_TargetAssemblyTypeName: Foo, Assembly-CSharp\n        m_MethodName: Gone\n        m_Mode: 1\n"
          "      - m_Target: {fileID: 11}\n        m_TargetAssemblyTypeName: Foo, Assembly-CSharp\n        m_MethodName: Go\n        m_Mode: 1\n")
    prefab = go(10, "A", [11]) + mono(11, 10, "Assets/Scripts/Foo.cs", ev)
    p, ix = build(tmp_path, scripts, {"A.prefab": prefab})
    fs = [f for f in assets_checks.check(p, ix) if f.detector == "static.unityevent_missing_method"]
    assert len(fs) == 1 and "Gone" in fs[0].message


# --- contracts ---------------------------------------------------------------------------------

WATER = """using UnityEngine;
public class Water : MonoBehaviour {
  void OnTriggerEnter2D(Collider2D o) { if (o.CompareTag("Playr")) {} }
  void Start() { LayerMask.NameToLayer("Lava"); }
}
"""


def test_trigger_mismatch_and_names(tmp_path):
    prefab = go(10, "Water", [11, 12]) + box(11, 10, trigger=0) + mono(12, 10, "Assets/Scripts/Water.cs")
    p, ix = build(tmp_path, {"Water.cs": WATER}, {"W.prefab": prefab})
    fs = contracts.check(p, ix)
    d = names(fs)
    assert "static.trigger_callback_mismatch" in d
    f = next(x for x in fs if x.detector == "static.trigger_callback_mismatch")
    assert f.anchor.field == "m_IsTrigger" and f.anchor.file_id == "11" and f.anchor.object == "Water"
    assert "static.undefined_tag" in d and "static.undefined_layer" in d


def test_trigger_ok_and_disabled_collider(tmp_path):
    ok = go(10, "Water", [11, 12]) + box(11, 10, trigger=1) + mono(12, 10, "Assets/Scripts/Water.cs")
    off = go(20, "Water2", [21, 22]) + box(21, 20, trigger=1, enabled=0) + mono(22, 20, "Assets/Scripts/Water.cs")
    p, ix = build(tmp_path, {"Water.cs": WATER}, {"W.prefab": ok, "V.prefab": off})
    d = names(contracts.check(p, ix))
    assert d.count("static.trigger_callback_mismatch") == 0
    assert "static.callback_collider_disabled" in d


def test_animator_name_mismatch(tmp_path):
    code = ("using UnityEngine;\npublic class Hero : MonoBehaviour {\n  [SerializeField] Animator m_Animator;\n"
            "  void Update() { m_Animator.SetBool(\"Run\", true); m_Animator.SetBool(\"Jum\", true); }\n}\n")
    ctrl = ("--- !u!91 &9100000\nAnimatorController:\n  m_Name: C\n  m_AnimatorParameters:\n"
            "  - m_Name: Run\n    m_Type: 4\n  - m_Name: Jump\n    m_Type: 4\n")
    anim = (f"--- !u!95 &13\nAnimator:\n  m_GameObject: {{fileID: 10}}\n  m_Controller: {{fileID: 9100000, guid: {guid('Assets/Prefabs/C.controller')}, type: 2}}\n")
    prefab = go(10, "Hero", [11, 13]) + mono(11, 10, "Assets/Scripts/Hero.cs", "  m_Animator: {fileID: 13}\n") + anim
    p, ix = build(tmp_path, {"Hero.cs": code}, {"H.prefab": prefab, "C.controller": ctrl})
    fs = [f for f in contracts.check(p, ix) if f.detector == "static.animator_name_mismatch"]
    assert len(fs) == 1 and "Jum" in fs[0].message and fs[0].anchor.line == 4


def test_null_field_dereferenced(tmp_path):
    code = ("using UnityEngine;\npublic class Hero : MonoBehaviour {\n  [SerializeField] Rigidbody2D m_Body;\n"
            "  void Awake() { m_Body.velocity = Vector2.zero; }\n}\n")
    prefab = go(10, "Hero", [11]) + mono(11, 10, "Assets/Scripts/Hero.cs", "  m_Body: {fileID: 0}\n")
    p, ix = build(tmp_path, {"Hero.cs": code}, {"H.prefab": prefab})
    fs = [f for f in contracts.check(p, ix) if f.detector == "static.null_field_dereferenced"]
    assert len(fs) == 1 and fs[0].severity == "warning" and fs[0].anchor.field == "m_Body"


# --- peers -------------------------------------------------------------------------------------


def test_peer_deviance(tmp_path):
    body = ""
    for i in range(10):
        gid, cid = 100 + i * 2, 101 + i * 2
        body += go(gid, f"Water ({i})", [cid]) + box(cid, gid, trigger=0 if i == 3 else 1)
    p, ix = build(tmp_path, {}, {"P.prefab": body})
    fs = [f for f in peers.check(p, ix) if f.detector == "static.peer_field_deviance"]
    assert len(fs) == 1
    assert fs[0].anchor.object == "Water (3)" and fs[0].anchor.field == "m_IsTrigger"


# --- compile gate ------------------------------------------------------------------------------

needs_toolchain = pytest.mark.skipif(compile_gate.find_csc() is None or compile_gate.find_unity_data(Path(".")) is None,
                                     reason="needs .NET SDK and a Unity install")


@needs_toolchain
def test_compile_gate_reports_error_line_and_not_covered(tmp_path):
    code = ("using UnityEngine;\npublic class Bad : MonoBehaviour {\n  void Update() {\n    int x = \"s\";\n"
            "    Debug.Log(y);\n  }\n#if UNITY_ANDROID\n  void A() {}\n#endif\n}\n")
    p = make(tmp_path, {"Bad.cs": code}, {})
    res = compile_gate.compile_all(p)
    errs = sorted((f.anchor.file, f.anchor.line) for f in res.findings if f.detector == "static.compile_error")
    assert errs == [("Assets/Scripts/Bad.cs", 4), ("Assets/Scripts/Bad.cs", 5)]
    nc = [f for f in res.findings if f.detector == "static.not_covered" and f.anchor.line == 8]
    assert nc


@needs_toolchain
def test_compile_gate_clean_project_and_full_run(tmp_path):
    p = make(tmp_path, {"Ok.cs": "using UnityEngine;\npublic class Ok : MonoBehaviour { void Update() { transform.Translate(0, 1, 0); } }\n"}, {})
    fs = audit(p.assets, p.settings, {"peers"})
    assert not [f for f in fs if f.severity in ("error", "warning")]


# --- cross-reference smells ---------------------------------------------------------------------


def test_event_never_raised_and_disabled_script(tmp_path):
    from scripts.game_audit.static import codesmells
    code = ("using UnityEngine;\npublic class Hub : MonoBehaviour {\n  public static event System.Action OnDone;\n"
            "  void Update() { }\n}\npublic class Sub : MonoBehaviour {\n  void Start() { Hub.OnDone += Go; }\n  void Go() { }\n}\n")
    prefab = go(10, "Hub", [11]) + mono(11, 10, "Assets/Scripts/Hub.cs").replace("m_Enabled: 1", "m_Enabled: 0")
    p, ix = build(tmp_path, {"Hub.cs": code}, {"H.prefab": prefab})
    d = names(codesmells.check(ix))
    assert "static.event_never_raised" in d
    off = codesmells.disabled_scripts(p, ix)
    assert [f.anchor.field for f in off] == ["m_Enabled"] and off[0].severity == "info"


def test_class_wide_peer_deviance(tmp_path):
    code = "using UnityEngine;\npublic class Btn : MonoBehaviour { public int m_Interactable; }\n"
    body = ""
    for i in range(8):
        gid, cid = 100 + i * 2, 101 + i * 2
        body += go(gid, f"Button{i}x", [cid]) + mono(cid, gid, "Assets/Scripts/Btn.cs", f"  m_Interactable: {0 if i == 5 else 1}\n")
    p, ix = build(tmp_path, {"Btn.cs": code}, {"B.prefab": body})
    fs = [f for f in peers.check(p, ix) if f.anchor.field == "m_Interactable"]
    assert len(fs) == 1 and fs[0].anchor.object == "Button5x"


# --- seeded defects in a copy of the real game ---------------------------------------------------

REAL = Path(__file__).resolve().parents[1] / "games" / "redrunner"


def _edit(path: Path, old: str, new: str, nth: int = 1) -> int:
    raw = path.read_bytes().decode("utf-8")
    idx = -1
    for _ in range(nth):
        idx = raw.index(old, idx + 1)
    line = raw.count("\n", 0, idx) + 1
    path.write_bytes((raw[:idx] + new + raw[idx + len(old):]).encode("utf-8"))
    return line


@needs_toolchain
@pytest.mark.skipif(not (REAL / "Assets").is_dir(), reason="needs games/redrunner")
def test_seeded_defects_in_real_game(tmp_path):
    import shutil
    root = tmp_path / "rr"
    shutil.copytree(REAL / "Assets", root / "Assets",
                    ignore=shutil.ignore_patterns("*.png", "*.wav", "*.mp3", "*.ogg", "*.tga", "*.psd", "*.jpg", "*.ttf", "*.otf", "Tests"))
    shutil.copytree(REAL / "ProjectSettings", root / "ProjectSettings")
    A = root / "Assets"
    water = A / "Scripts/RedRunner/Enemies/Water.cs"
    l_syntax = _edit(water, "Kill (character);", "Kill (character)")
    l_msg = _edit(water, "void OnTriggerEnter2D", "void OnTriggerEnter2d")
    touch = A / "Standard Assets/CrossPlatformInput/Scripts/TouchPad.cs"
    l_player = _edit(touch, "#if !UNITY_EDITOR\n", "#if !UNITY_EDITOR\n\t\t\tint seededPlayerOnly = \"text\";\n", nth=2) + 1
    save = A / "SaveGameFree/Scripts/SaveGame.cs"
    raw = save.read_text(encoding="utf-8")
    cls = raw.index("class SaveGame")
    brace = raw.index("{", cls)
    save.write_text(raw[:brace + 1] + "\n static int seededDependencyError = \"x\";" + raw[brace + 1:], encoding="utf-8")
    l_dep = raw.count("\n", 0, brace) + 2
    (A / "Scripts/RedRunner/Enemies/Eye.cs.meta").unlink()
    spike = A / "Prefabs/Enemies/Spike Up.prefab"
    _edit(spike, "- component: {fileID: 4096079710366836}", "- component: {fileID: 99999}")
    saw = A / "Scripts/RedRunner/Enemies/Saw.cs"
    l_tag = _edit(saw, 'CompareTag ("Player")', 'CompareTag ("Playr")')
    rc = A / "Scripts/RedRunner/Characters/RedCharacter.cs"
    l_anim = _edit(rc, '"VelocityY"', '"VelocityZ"')

    fs = audit(A, root / "ProjectSettings", {"peers"})

    def has(det, file_part, line=None, sev=None):
        return any(f.detector == det and file_part in (f.anchor.file or "") and (line is None or f.anchor.line == line)
                   and (sev is None or f.severity == sev) for f in fs)

    assert has("static.compile_error", "Enemies/Water.cs", l_syntax, "error")
    assert has("static.unity_message_misspelled", "Enemies/Water.cs", l_msg + 0) or has("static.unity_message_misspelled", "Enemies/Water.cs")
    assert has("static.compile_error", "TouchPad.cs", l_player, "error")
    assert has("static.compile_error", "SaveGame.cs", l_dep, "error")
    assert has("static.missing_script", "Prefabs/", None, "error")
    assert has("static.dangling_file_id", "Spike Up.prefab", None, "error")
    assert has("static.undefined_tag", "Enemies/Saw.cs", l_tag, "error")
    assert has("static.animator_name_mismatch", "RedCharacter.cs", l_anim, "error")
    # a dependency's error must not flood unrelated files with 'type not found'
    cascade = [f for f in fs if f.detector == "static.compile_error" and f.evidence.get("code") in ("CS0246", "CS0234")]
    assert not cascade, [f.message for f in cascade[:3]]
