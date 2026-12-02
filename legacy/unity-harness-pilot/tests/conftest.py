import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))


@pytest.fixture
def game(tmp_path):
    ws = tmp_path / "ws"
    shutil.copytree(REPO / "games/coin-arena", ws)
    return ws


def has_dotnet():
    return shutil.which("dotnet") is not None
