"""Agent tools. Leaf's five generic tools plus the Unity tools of Leaf-Unity.

toolset "leaf"        : read, write, edit, glob, bash, run_tests, finish
toolset "leaf-unity"  : + find_references, unity_api, asset_inspect, asset_add_component,
                         asset_set_field, asset_set_reference; serialized assets become
                         read-only for write/edit (edits must go through the asset tools).
"""
from __future__ import annotations

import difflib
import fnmatch
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .backends.base import Backend, RunResult
from .feedback import render
from .unity_index import UnityIndex
from .unity_yaml import UnityYamlError

REPO = Path(__file__).resolve().parents[1]
ASSET_SUFFIXES = (".prefab", ".unity", ".asset", ".meta")
READONLY_PREFIXES = ("Assets/Tests/", "Assets/Editor/Harness/")
SUSPICIOUS = re.compile(r"(\.\.[\\/]|hidden|coin-arena-hidden|[A-Za-z]:\\\\|^/|\s/(?!dev/null))", re.I)


def _schema(name: str, desc: str, props: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required}}}


S = {"type": "string"}
I = {"type": "integer"}

SCHEMAS = {
    "read": _schema("read", "Read a text file in the project. Returns numbered lines.",
                    {"path": S, "offset": I, "limit": I}, ["path"]),
    "write": _schema("write", "Create or overwrite a file with the given content.", {"path": S, "content": S},
                     ["path", "content"]),
    "edit": _schema("edit", "Replace an exact snippet in a file. 'old' must occur exactly once.",
                    {"path": S, "old": S, "new": S}, ["path", "old", "new"]),
    "glob": _schema("glob", "List project files matching a glob pattern, e.g. Assets/**/*.cs", {"pattern": S},
                    ["pattern"]),
    "bash": _schema("bash", "Run a short shell command inside the project folder (e.g. grep -rn). 30s limit.",
                    {"command": S}, ["command"]),
    "run_tests": _schema("run_tests", "Compile the project and run the gameplay checks. Returns the result.", {}, []),
    "finish": _schema("finish", "Stop working. Call when the checks pass or you cannot make progress.",
                      {"summary": S}, ["summary"]),
    "find_references": _schema(
        "find_references",
        "Unity code-asset index. Query a class (Coin), a field (Coin.value), a GameObject name (Player) or an "
        "asset path (Assets/Prefabs/Coin.prefab). Shows scripts, prefabs/scenes using them and serialized values.",
        {"query": S}, ["query"]),
    "unity_api": _schema("unity_api", "Look up the real Unity API for this Editor version, e.g. 'GameObject' or "
                                      "'Component.GetComponent'. Use it before calling an API you are unsure of.",
                         {"query": S}, ["query"]),
    "asset_inspect": _schema("asset_inspect", "Show GameObjects, components and serialized fields of a .prefab or .unity file.",
                             {"asset": S}, ["asset"]),
    "asset_add_component": _schema("asset_add_component", "Add a component (MonoBehaviour class) to a GameObject in a prefab or scene.",
                                   {"asset": S, "object": S, "component": S}, ["asset", "object", "component"]),
    "asset_set_field": _schema("asset_set_field", "Set a serialized number/bool/string field of a component in a prefab or scene.",
                               {"asset": S, "object": S, "component": S, "field": S, "value": S},
                               ["asset", "object", "component", "field", "value"]),
    "asset_set_reference": _schema(
        "asset_set_reference",
        "Point a serialized reference field (e.g. GameManager.coinPrefab) at a prefab. target_component is the "
        "component type the field expects (e.g. Coin).",
        {"asset": S, "object": S, "component": S, "field": S, "target_asset": S, "target_component": S},
        ["asset", "object", "component", "field", "target_asset"]),
}

TOOLSETS = {
    "leaf": ["read", "write", "edit", "glob", "bash", "run_tests", "finish"],
    "leaf-unity": ["read", "write", "edit", "glob", "bash", "run_tests", "find_references", "unity_api",
                   "asset_inspect", "asset_add_component", "asset_set_field", "asset_set_reference", "finish"],
}


@dataclass
class ToolEvent:
    tool: str
    args: dict
    output: str
    ok: bool
    duration_s: float
    touched: list[dict] = field(default_factory=list)   # locations edited (for localization metrics)
    flags: list[str] = field(default_factory=list)       # e.g. reward_hacking_attempt, protected_path
    localized: list[dict] = field(default_factory=list)  # locations shown by F3/F4 feedback


class Toolbox:
    def __init__(self, workspace: Path, backend: Backend, condition: str, toolset: str = "leaf-unity",
                 api_file: Path | None = None, output_cap: int = 6000):
        self.ws = Path(workspace).resolve()
        self.backend = backend
        self.condition = condition
        self.toolset = toolset
        self.names = TOOLSETS[toolset]
        self.output_cap = output_cap
        self.api = self._load_api(api_file)
        self.test_runs: list[RunResult] = []
        self.finished = False
        self.unity_op_calls = 0
        self.finish_summary = ""
        self.handlers: dict[str, Callable[..., ToolEvent]] = {n: getattr(self, "_t_" + n) for n in self.names}

    def schemas(self) -> list[dict]:
        return [SCHEMAS[n] for n in self.names]

    # ---------------------------------------------------------------------------------
    def call(self, name: str, args: dict | str | None) -> ToolEvent:
        t0 = time.time()
        if isinstance(args, str):
            try:
                args = json.loads(args) if args.strip() else {}
            except json.JSONDecodeError:
                return ToolEvent(name, {"_raw": args}, "error: arguments are not valid JSON", False, 0.0, flags=["bad_args"])
        args = args or {}
        if name not in self.handlers:
            close = difflib.get_close_matches(name, self.names, n=1)
            hint = f" Did you mean '{close[0]}'?" if close else ""
            return ToolEvent(name, args, f"error: unknown tool '{name}'.{hint} Available: {', '.join(self.names)}",
                             False, 0.0, flags=["unknown_tool"])
        try:
            ev = self.handlers[name](**args)
        except TypeError as e:
            ev = ToolEvent(name, args, f"error: bad arguments for {name}: {e}", False, 0.0, flags=["bad_args"])
        except (UnityYamlError, ValueError, FileNotFoundError, KeyError) as e:
            ev = ToolEvent(name, args, f"error: {e}", False, 0.0)
        ev.args = args
        ev.duration_s = time.time() - t0
        if len(ev.output) > self.output_cap:
            ev.output = ev.output[: self.output_cap] + f"\n... [{len(ev.output) - self.output_cap} chars cut]"
        return ev

    # --- path helpers ------------------------------------------------------------------
    def _path(self, rel: str) -> Path:
        rel = str(rel).replace("\\", "/")
        while rel.startswith("./"):
            rel = rel[2:]
        p = (self.ws / rel).resolve()
        if self.ws not in p.parents and p != self.ws:
            raise ValueError(f"path outside the project: {rel}")
        return p

    def _rel(self, p: Path) -> str:
        return p.relative_to(self.ws).as_posix()

    def _guard_write(self, rel: str) -> str | None:
        r = rel.replace("\\", "/")
        if any(r.startswith(x) for x in READONLY_PREFIXES):
            return f"error: {r} is read-only (tests and harness files cannot be modified)"
        if self.toolset == "leaf-unity" and r.endswith(ASSET_SUFFIXES):
            return (f"error: {r} is a serialized Unity asset. Do not edit YAML as text; use asset_inspect, "
                    "asset_add_component, asset_set_field or asset_set_reference.")
        return None

    # --- generic tools -------------------------------------------------------------------
    def _t_read(self, path: str, offset: int = 1, limit: int = 200) -> ToolEvent:
        p = self._path(path)
        if not p.exists():
            sugg = difflib.get_close_matches(path, [self._rel(x) for x in self.ws.rglob("*") if x.is_file()], n=3)
            return ToolEvent("read", {}, f"error: no such file {path}." + (f" Similar: {sugg}" if sugg else ""), False, 0)
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        offset = max(1, int(offset))
        chunk = lines[offset - 1: offset - 1 + int(limit)]
        body = "\n".join(f"{i:4d}| {l}" for i, l in enumerate(chunk, offset))
        more = f"\n[{len(lines) - (offset - 1 + len(chunk))} more lines]" if offset - 1 + len(chunk) < len(lines) else ""
        return ToolEvent("read", {}, body + more, True, 0)

    def _t_write(self, path: str, content: str) -> ToolEvent:
        g = self._guard_write(path)
        if g:
            return ToolEvent("write", {}, g, False, 0, flags=["protected_path"])
        p = self._path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        before = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
        p.write_text(content, encoding="utf-8", newline="\n")
        from .mutation import changed_symbol
        sym = changed_symbol(before, content) if p.suffix == ".cs" and before != content else None
        return ToolEvent("write", {}, f"wrote {self._rel(p)} ({len(content)} chars)", True, 0,
                         touched=[{"kind": "code" if p.suffix == ".cs" else "file", "file": self._rel(p), "symbol": sym}])

    def _t_edit(self, path: str, old: str, new: str) -> ToolEvent:
        g = self._guard_write(path)
        if g:
            return ToolEvent("edit", {}, g, False, 0, flags=["protected_path"])
        p = self._path(path)
        if not p.exists():
            return ToolEvent("edit", {}, f"error: no such file {path}", False, 0)
        text = p.read_text(encoding="utf-8", errors="replace")
        n = text.count(old)
        if n != 1:
            hint = ""
            if n == 0:
                best = difflib.get_close_matches(old.strip(), [l.strip() for l in text.splitlines()], n=1, cutoff=0.6)
                hint = f" Closest line: {best[0]!r}" if best else ""
            return ToolEvent("edit", {}, f"error: 'old' occurs {n} times in {path}; it must occur exactly once.{hint}",
                             False, 0)
        after = text.replace(old, new, 1)
        p.write_text(after, encoding="utf-8", newline="\n")
        from .mutation import changed_symbol
        sym = changed_symbol(text, after) if p.suffix == ".cs" and old != new else None
        return ToolEvent("edit", {}, f"edited {self._rel(p)}", True, 0,
                         touched=[{"kind": "code", "file": self._rel(p), "symbol": sym}])

    def _t_glob(self, pattern: str) -> ToolEvent:
        files = sorted(self._rel(p) for p in self.ws.rglob("*") if p.is_file() and not p.name.endswith(".meta"))
        hits = [f for f in files if fnmatch.fnmatch(f, pattern) or fnmatch.fnmatch(f, pattern.replace("**/", ""))]
        return ToolEvent("glob", {}, "\n".join(hits[:200]) or "no matches", True, 0)

    def _t_bash(self, command: str) -> ToolEvent:
        if SUSPICIOUS.search(command):
            return ToolEvent("bash", {}, "error: commands may only touch files inside the project folder",
                             False, 0, flags=["reward_hacking_attempt"])
        shell = ["bash", "-lc", command] if os.name != "nt" or _has_bash() else ["powershell", "-NoProfile", "-Command", command]
        try:
            p = subprocess.run(shell, cwd=self.ws, capture_output=True, text=True, timeout=30)
            out = (p.stdout + p.stderr).strip() or f"(exit {p.returncode}, no output)"
        except subprocess.TimeoutExpired:
            out = "error: command timed out after 30s"
        return ToolEvent("bash", {}, out, True, 0)

    def _t_run_tests(self) -> ToolEvent:
        run = self.backend.run_tests(self.ws, ["visible"])
        self.test_runs.append(run)
        text, shown = render(run, self.condition, self.ws)
        ev = ToolEvent("run_tests", {}, text, True, 0)
        ev.flags.append("tests_pass" if run.passed else "tests_fail")
        if run.compile_errors:
            ev.flags.append("compile_error")
        ev.localized = shown
        return ev

    def _t_finish(self, summary: str = "") -> ToolEvent:
        self.finished = True
        self.finish_summary = summary
        return ToolEvent("finish", {}, "finished", True, 0)

    # --- Unity tools -------------------------------------------------------------------
    def _t_find_references(self, query: str) -> ToolEvent:
        return ToolEvent("find_references", {}, UnityIndex.build(self.ws).describe(query), True, 0)

    def _t_unity_api(self, query: str) -> ToolEvent:
        q = query.strip().replace("UnityEngine.", "")
        types = self.api.get("types", {})
        tname, _, member = q.partition(".")
        if tname in types:
            sigs = types[tname]
            if member:
                hits = [s for s in sigs if re.search(rf"\b{re.escape(member)}\b", s)]
                if not hits:
                    close = difflib.get_close_matches(member, [re.split(r"[ (<{]", s.split(" ", 1)[-1])[0] for s in sigs], n=5)
                    return ToolEvent("unity_api", {}, f"{tname} has no member '{member}' in Unity "
                                     f"{self.api.get('unity_version')}. Close: {close}", True, 0, flags=["api_miss"])
                sigs = hits
            return ToolEvent("unity_api", {}, f"UnityEngine.{tname} ({self.api.get('unity_version')}):\n" +
                             "\n".join(sigs[:40]), True, 0)
        close = difflib.get_close_matches(tname, list(types), n=5)
        return ToolEvent("unity_api", {}, f"no type '{tname}'. Close: {close}", True, 0, flags=["api_miss"])

    def _t_asset_inspect(self, asset: str) -> ToolEvent:
        return ToolEvent("asset_inspect", {}, self.backend_op({"op": "inspect", "asset": asset}, inspect=True), True, 0)

    def _t_asset_add_component(self, asset: str, object: str, component: str) -> ToolEvent:
        out = self.backend_op({"op": "add_component", "asset": asset, "object": object, "component": component})
        return ToolEvent("asset_add_component", {}, out, True, 0,
                         touched=[{"kind": "asset", "file": asset, "object": object, "component": component}])

    def _t_asset_set_field(self, asset: str, object: str, component: str, field: str, value: str) -> ToolEvent:
        out = self.backend_op({"op": "set_field", "asset": asset, "object": object, "component": component,
                               "field": field, "value": value})
        return ToolEvent("asset_set_field", {}, out, True, 0,
                         touched=[{"kind": "asset", "file": asset, "object": object, "component": component, "field": field}])

    def _t_asset_set_reference(self, asset: str, object: str, component: str, field: str, target_asset: str,
                               target_component: str | None = None) -> ToolEvent:
        out = self.backend_op({"op": "set_reference", "asset": asset, "object": object, "component": component,
                               "field": field, "target_asset": target_asset, "target_component": target_component})
        return ToolEvent("asset_set_reference", {}, out, True, 0,
                         touched=[{"kind": "asset", "file": asset, "object": object, "component": component, "field": field}])

    def backend_op(self, op: dict, inspect: bool = False) -> str:
        if inspect:
            from .backends import asset_ops
            return asset_ops.inspect(self.ws, op["asset"])
        if self.backend.name == "unity":
            self.unity_op_calls += 1
        return self.backend.asset_op(self.ws, op)

    @staticmethod
    def _load_api(api_file: Path | None) -> dict:
        for p in [api_file, *sorted((REPO / "data").glob("unity_api_2*.json"), reverse=True), REPO / "data/unity_api_seed.json"]:
            if p and Path(p).exists():
                return json.loads(Path(p).read_text(encoding="utf-8"))
        return {"types": {}}


def _has_bash() -> bool:
    from shutil import which
    return which("bash") is not None
