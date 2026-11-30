"""Task specs and workspace materialization.

A workspace is a fresh copy of the game project with the task's mutation applied. Hidden tests
live in a separate directory and are never copied into the workspace while the agent runs.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .mutation import FaultLocation, mutate_asset, mutate_code

REPO = Path(__file__).resolve().parents[1]
IGNORE = shutil.ignore_patterns("Library", "Temp", "Logs", "obj", "UserSettings", "*.csproj", "*.sln")


@dataclass
class Task:
    id: str
    kind: str                      # code | asset | feature
    game: str
    prompt: str
    mutations: list[dict]
    target_tests: list[str]
    difficulty: str = "easy"
    extra_locations: list[dict] = field(default_factory=list)
    alt_fixes: list[list[dict]] = field(default_factory=list)
    source: Path | None = None

    @classmethod
    def load(cls, path: Path) -> "Task":
        d = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return cls(id=d["id"], kind=d["kind"], game=d["game"], prompt=d["prompt"].strip(),
                   mutations=d["mutations"], target_tests=d["target_tests"],
                   difficulty=d.get("difficulty", "easy"), extra_locations=d.get("extra_locations", []),
                   alt_fixes=d.get("alt_fixes", []), source=Path(path))

    def game_dir(self) -> Path:
        return REPO / "games" / self.game

    def hidden_dir(self) -> Path:
        return REPO / "games" / f"{self.game}-hidden"


@dataclass
class Materialized:
    task: Task
    workspace: Path
    fault_locations: list[dict]
    gold_fix: list[dict]           # tool calls that undo the mutation
    snapshot: dict[str, str]       # rel path -> sha1 right after mutation


def load_tasks(task_dir: Path | str, ids: list[str] | None = None) -> list[Task]:
    tasks = [Task.load(p) for p in sorted(Path(task_dir).glob("*.yaml"))]
    if ids:
        tasks = [t for t in tasks if t.id in ids]
    return tasks


def materialize(task: Task, dest: Path) -> Materialized:
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(task.game_dir(), dest, ignore=IGNORE)
    locs: list[dict] = []
    gold: list[dict] = []
    for m in task.mutations:
        if m["kind"] == "code":
            loc, snip = mutate_code(dest, m)
            gold.append({"tool": "edit", "args": {"path": snip["file"], "old": snip["mutated"], "new": snip["original"]}})
        else:
            loc, inverse = mutate_asset(dest, m)
            gold.append(_asset_call(inverse))
        locs.append(loc.to_dict())
    locs += task.extra_locations
    return Materialized(task, dest, locs, gold, snapshot(dest))


def _asset_call(op: dict) -> dict:
    kind = op["op"]
    args = {k: v for k, v in op.items() if k != "op" and v is not None}
    return {"tool": {"add_component": "asset_add_component", "set_field": "asset_set_field",
                     "set_reference": "asset_set_reference"}[kind], "args": args}


def snapshot(ws: Path) -> dict[str, str]:
    out = {}
    for p in sorted(Path(ws).rglob("*")):
        if p.is_file() and not any(part in ("Library", "Temp", "Logs", "obj") for part in p.parts):
            out[p.relative_to(ws).as_posix()] = hashlib.sha1(p.read_bytes()).hexdigest()
    return out


def changed_files(before: dict[str, str], after: dict[str, str]) -> list[str]:
    keys = set(before) | set(after)
    return sorted(k for k in keys if before.get(k) != after.get(k) and not k.endswith(".meta"))


def install_hidden_tests(task: Task, ws: Path) -> None:
    src = task.hidden_dir() / "Assets"
    for p in src.rglob("*"):
        if p.is_file():
            target = ws / "Assets" / p.relative_to(src)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)


def dump(m: Materialized, path: Path) -> None:
    path.write_text(json.dumps({"task": m.task.id, "fault_locations": m.fault_locations, "gold_fix": m.gold_fix},
                               indent=1))
