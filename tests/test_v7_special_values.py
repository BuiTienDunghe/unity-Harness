"""unity.special_values: a -1 or 0 that the code treats as a case of its own."""

import re
from pathlib import Path

from frognano.config import UnityConfig
from frognano.harness.leaf_unity.consistency import strip_annotations
from frognano.harness.leaf_unity.special_values import SpecialValues

GUID = "a" * 32
CODE = """using UnityEngine;
public class Spawner : MonoBehaviour {
    [SerializeField]
    protected int m_Limit = -1;
    protected int m_Lives = 3;
    public int Limit { get { return m_Limit; } }
    void Update() {
        if ( made < Limit || Limit <= 0 ) Make();
        if ( m_Lives <= 0 ) Die();
    }
}
"""
ASSET = f"""MonoBehaviour:
  m_Script: {{fileID: 11500000, guid: {GUID}, type: 3}}
  m_Limit: -1
  m_Lives: 0
"""


def project(tmp_path: Path) -> Path:
    scripts = tmp_path / "Assets" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "Spawner.cs").write_text(CODE, encoding="utf-8")
    (scripts / "Spawner.cs.meta").write_text(f"fileFormatVersion: 2\nguid: {GUID}\n", encoding="utf-8")
    return tmp_path


def numbered(text: str) -> str:
    return "\n".join(f"{i}. {row}" for i, row in enumerate(text.splitlines(), 1))


def test_read_marks_only_the_value_with_a_case_of_its_own(tmp_path):
    values = SpecialValues(project(tmp_path))
    shown = values.annotate(numbered(ASSET), ASSET).splitlines()
    assert "Spawner.cs:8 has a case of its own for `Limit <= 0`" in shown[2]
    assert "[harness]" not in shown[3]  # an ordinary `<= 0` is no exception to a limit
    assert values.stats == {"lines": 1, "edits": 0}
    assert strip_annotations("\n".join(shown)) == numbered(ASSET)


def test_other_values_and_other_scripts_are_left_alone(tmp_path):
    values = SpecialValues(project(tmp_path))
    text = ASSET.replace("m_Limit: -1", "m_Limit: 5")
    assert values.annotate(numbered(text), text) == numbered(text)
    other = ASSET.replace(GUID, "b" * 32)
    assert values.annotate(numbered(other), other) == numbered(other)


def test_replacing_the_value_is_answered(tmp_path):
    values = SpecialValues(project(tmp_path))
    note = values.after_edit(ASSET, ASSET.replace("m_Limit: -1", "m_Limit: 200"))
    assert note and "m_Limit: -1" in note and "may not be the fault" in note and "do not get better" in note
    assert values.after_edit(ASSET, ASSET.replace("m_Lives: 0", "m_Lives: 3")) is None
    assert values.after_edit(ASSET, ASSET) is None


def test_the_tests_follow_a_change_of_the_code(tmp_path):
    root = project(tmp_path)
    values = SpecialValues(root)
    assert "m_Limit" in values.tests()
    path = root / "Assets" / "Scripts" / "Spawner.cs"
    path.write_text(re.sub(r"if \( made.*\n", "Make();\n", CODE), encoding="utf-8")
    assert values.tests() == {}


def test_off_by_default():
    assert UnityConfig.from_dict({}).special_values is False
    assert UnityConfig.from_dict({"special_values": True}).special_values is True


def test_says_when_the_value_alone_makes_the_condition_true():
    enough = SpecialValues._enough
    assert enough("if ( m_X < m_Settings.Length || m_Settings.Length <= 0 )") and enough("else if (a < N || N <= 0) {")
    assert not enough("if ( m_X < Length && Length <= 0 )") and not enough("if ( !( a < N || N <= 0 ) )")
    assert not enough("if ( Length <= 0 )")
