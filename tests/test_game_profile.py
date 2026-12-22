"""unity.game_profile: a game's own words live in one place, and the harness's code has none."""

import ast
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano.config import UnityConfig
from frognano.harness.leaf_unity import game_profile
from frognano.harness.leaf_unity.code_asset_graph import tokenize_identifier

CORE = Path(game_profile.__file__).parent


@pytest.fixture(autouse=True)
def _restore():
    yield
    game_profile.use(game_profile.DEFAULT)


def test_config_names_the_profile():
    assert UnityConfig.from_dict({}).game_profile == "redrunner"  # what every measured version used
    game_profile.configure(SimpleNamespace(game_profile="generic"))
    assert game_profile.active() is game_profile.GENERIC
    with pytest.raises(ValueError, match="one of"):
        game_profile.use("no-such-game")


def test_words_of_a_game_act_only_under_its_profile():
    assert tokenize_identifier("RedRunner landed ahead") == ["ground", "generate"]
    game_profile.use("generic")
    assert tokenize_identifier("RedRunner landed ahead") == ["red", "runner", "land", "ahead"]
    assert tokenize_identifier("dead velocity") == ["die", "speed"]  # any game


def test_container_words():
    red, generic = game_profile.REDRUNNER, game_profile.GENERIC
    text = "a saw in block Middle_4 does not kill; the Start block is empty"
    assert [a or b for a, b in red.container_name.findall(text)] == ["Middle_4", "Start"]
    assert red.container_hint.findall("the coin in block of Middle_3") == ["Middle_3"]
    assert generic.container_name.findall(text) == []
    assert generic.container_hint.findall("the coin in prefab Enemy") == ["Enemy"]


def test_the_core_names_no_object_of_the_game():
    """Strings of the code (docstrings and examples in tool descriptions aside) hold no name of
    RedRunner's objects. New knowledge about a game goes into game_profile.py."""
    names = re.compile(r"redrunner|middle_\d|\b(saw|mace|spike|chest|coin|water)s?\b|RedCharacter|TerrainGenerat", re.I)
    allowed = {("game_profile.py", None), ("tools.py", "Coin.prefab"), ("error_hints.py", "'Coin'")}
    found = []
    for file in sorted(CORE.glob("*.py")):
        tree = ast.parse(file.read_text("utf-8"))
        docs = {
            id(n.body[0].value)
            for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef))
            and n.body and isinstance(n.body[0], ast.Expr)
        }
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            if id(node) in docs or not names.search(node.value):
                continue
            if any(file.name == f and (part is None or part in node.value) for f, part in allowed):
                continue
            found.append(f"{file.name}:{node.lineno}: {node.value[:80]!r}")
    assert not found
