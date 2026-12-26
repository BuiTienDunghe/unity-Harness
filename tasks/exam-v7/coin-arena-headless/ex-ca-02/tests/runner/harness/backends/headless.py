"""Headless backend: runs the Unity-independent part of the test suites with dotnet + NUnit.

What it covers: everything in Assets/Scripts/Core (pure C#), the keypoint tests, and the
asset-driven configuration (read from the serialized YAML by `extract_asset_config`, which
mirrors AssetConfigLoader.Build). What it does NOT cover: PlayMode tests, MonoBehaviour
lifecycle, code changes inside the UnityEngine layer, and Unity's own import/compile. Those
need the Unity backend. Results from this backend are a proxy and are labelled as such.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from ..unity_yaml import REF, UnityFile, UnityYamlError
from . import asset_ops
from .base import Backend, RunResult, TestResult, parse_compile_errors

SHIM = Path(__file__).parent / "headless_shim" / "HeadlessTestConfig.cs"
CACHE = Path(os.environ.get("LEAF_UNITY_CACHE", Path.home() / ".cache" / "leaf-unity"))

SUITES = {
    "visible": ["Assets/Tests/Support", "Assets/Tests/Visible/EditMode"],
    "hidden": ["Assets/Tests/Support", "Assets/Tests/Hidden/EditMode"],
}
UNITY_USING = re.compile(r"^\s*using\s+Unity(Engine|Editor)\b", re.M)

CSPROJ = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
    <Nullable>disable</Nullable>
    <IsPackable>false</IsPackable>
    <EnableDefaultCompileItems>false</EnableDefaultCompileItems>
    <TreatWarningsAsErrors>false</TreatWarningsAsErrors>
    <NoWarn>CS0162;CS0649;CS0414;CS8632</NoWarn>
    <LangVersion>9.0</LangVersion>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.11.1" />
    <PackageReference Include="NUnit" Version="3.14.0" />
    <PackageReference Include="NUnit3TestAdapter" Version="4.6.0" />
  </ItemGroup>
  <ItemGroup>
{items}
  </ItemGroup>
</Project>
"""


class HeadlessBackend(Backend):
    name = "headless"

    def __init__(self, dotnet: str = "dotnet", timeout_s: int = 300):
        self.dotnet = dotnet
        self.timeout_s = timeout_s
        self.template = CACHE / "headless-template"

    # ---------------------------------------------------------------------------------
    def _ensure_template(self) -> None:
        """Restore NuGet packages once into a cached project so each run only builds."""
        marker = self.template / "obj" / "project.assets.json"
        if marker.exists():
            return
        self.template.mkdir(parents=True, exist_ok=True)
        (self.template / "Headless.csproj").write_text(CSPROJ.format(items=""))
        p = subprocess.run([self.dotnet, "restore"], cwd=self.template, capture_output=True, text=True,
                           timeout=self.timeout_s)
        if p.returncode != 0:
            raise RuntimeError("dotnet restore failed:\n" + p.stdout[-3000:] + p.stderr[-3000:])

    def run_tests(self, workspace: Path, suites: list[str]) -> RunResult:
        t0 = time.time()
        workspace = Path(workspace).resolve()
        self._ensure_template()
        files: list[Path] = sorted((workspace / "Assets/Scripts/Core").rglob("*.cs"))
        skipped = []
        for s in suites:
            for d in SUITES[s]:
                for f in sorted((workspace / d).rglob("*.cs")):
                    if f in files:
                        continue
                    if UNITY_USING.search(f.read_text(encoding="utf-8", errors="replace")):
                        skipped.append(f.relative_to(workspace).as_posix())
                        continue
                    files.append(f)
        work = Path(tempfile.mkdtemp(prefix="headless-"))
        try:
            shutil.copytree(self.template / "obj", work / "obj")
            items = [f'    <Compile Include="{f}" Link="{f.relative_to(workspace).as_posix()}" />' for f in files]
            items.append(f'    <Compile Include="{SHIM.resolve()}" Link="Shim/HeadlessTestConfig.cs" />')
            (work / "Headless.csproj").write_text(CSPROJ.format(items="\n".join(items)))
            cfg_path = work / "asset_config.json"
            cfg_path.write_text(json.dumps(extract_asset_config(workspace), indent=1))
            env = dict(os.environ, HARNESS_ASSET_CONFIG=str(cfg_path), DOTNET_CLI_TELEMETRY_OPTOUT="1",
                       DOTNET_NOLOGO="1")
            cmd = [self.dotnet, "test", "--no-restore", "--logger", "trx;LogFileName=results.trx",
                   "--results-directory", str(work / "results")]
            try:
                p = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True, timeout=self.timeout_s)
                log = p.stdout + p.stderr
            except subprocess.TimeoutExpired as e:
                log = f"TIMEOUT after {self.timeout_s}s\n{e.stdout or ''}"
            res = RunResult(self.name, log=log)
            res.compile_errors = parse_compile_errors(log, workspace)
            trx = work / "results" / "results.trx"
            if trx.exists():
                res.tests = parse_trx(trx)
            if skipped:
                res.skipped_note = "not run headless (uses UnityEngine/UnityEditor): " + ", ".join(skipped)
            res.duration_s = time.time() - t0
            return res
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def asset_op(self, workspace: Path, op: dict) -> str:
        return asset_ops.apply(Path(workspace), op)


def parse_trx(path: Path) -> list[TestResult]:
    ns = {"t": "http://microsoft.com/schemas/VisualStudio/TeamTest/2010"}
    root = ET.parse(path).getroot()
    out = []
    for r in root.iterfind(".//t:UnitTestResult", ns):
        name = r.get("testName", "")
        outcome = {"Passed": "passed", "Failed": "failed", "NotExecuted": "skipped"}.get(r.get("outcome"), "error")
        msg = r.findtext(".//t:ErrorInfo/t:Message", default="", namespaces=ns) or ""
        # present emulated Unity exceptions the way Unity's test runner prints them
        msg = re.sub(r"^CoinArena\.Tests\.HeadlessUnityException : (UnityEngine\.\w+): ", r"\1 : ", msg)
        stack = r.findtext(".//t:ErrorInfo/t:StackTrace", default="", namespaces=ns) or ""
        dur = r.get("duration", "00:00:00")
        h, m, s = dur.split(":")
        out.append(TestResult(name.split(".")[-2] + "." + name.split(".")[-1] if name.count(".") else name,
                              outcome, msg.strip(), stack.strip(), int(h) * 3600 + int(m) * 60 + float(s)))
    return out


# ------------------------------------------------------------------------------------------
# Mirror of AssetConfigLoader.Build over serialized YAML
# ------------------------------------------------------------------------------------------
def _guid_map(ws: Path) -> dict[str, str]:
    out = {}
    for meta in (ws / "Assets").rglob("*.meta"):
        for line in meta.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("guid:"):
                out[line.split(":", 1)[1].strip()] = meta.with_suffix("").relative_to(ws).as_posix()
                break
    return out


def _class_of(ws: Path, gmap: dict[str, str], guid: str | None) -> str | None:
    if not guid or guid not in gmap:
        return None
    p = ws / gmap[guid]
    if p.suffix != ".cs":
        return None
    m = re.search(r"\bclass\s+(\w+)", p.read_text(encoding="utf-8", errors="replace"))
    return m.group(1) if m else None


def _line_of(ws: Path, rel: str, needle: str) -> int:
    p = ws / rel
    if not p.exists():
        return 0
    for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if needle in line:
            return i
    return 0


def _error(ws: Path, type_: str, message: str, needle: str) -> dict:
    line = _line_of(ws, "Assets/Scripts/AssetConfigLoader.cs", needle)
    stack = (f"  at CoinArena.AssetConfigLoader.Build (CoinArena.GameManager gm) (at Assets/Scripts/AssetConfigLoader.cs:{line})\n"
             f"  at CoinArena.Tests.TestConfig.Load () (at Assets/Tests/Support/TestConfig.cs:22)")
    return {"error": {"type": "UnityEngine." + type_, "message": message, "stack": stack}}


def _num(v: str | None, default: float) -> float:
    try:
        return float(v) if v is not None else default
    except ValueError:
        return default


def _vec(v: str) -> dict:
    m = re.search(r"x: (-?[\d.eE+-]+), y: (-?[\d.eE+-]+)", v)
    return {"x": float(m.group(1)), "y": float(m.group(2))} if m else {"x": 0.0, "y": 0.0}


def extract_asset_config(ws: Path, scene: str = "Assets/Scenes/Main.unity") -> dict:
    ws = Path(ws)
    gmap = _guid_map(ws)
    try:
        sf = UnityFile.load(ws / scene)
    except (UnityYamlError, FileNotFoundError, UnicodeDecodeError) as e:
        return {"error": {"type": "UnityException", "message": f"Scene could not be loaded: {e}", "stack": ""}}
    gm = None
    for d in sf.docs:
        if d.class_id == 114 and _class_of(ws, gmap, sf.script_guid(d)) == "GameManager":
            gm = d
            break
    if gm is None:
        return {"error": {"type": "MissingReferenceException", "message": f"No GameManager found in {scene}",
                          "stack": "  at CoinArena.Tests.TestConfig.Load () (at Assets/Tests/Support/TestConfig.cs:19)"}}

    def resolve(field: str, want: str):
        v = gm.get(field) or "{fileID: 0}"
        m = REF.search(v)
        if not m or int(m.group(1)) == 0 or not m.group(2) or m.group(2) not in gmap:
            return None, None
        try:
            pf = UnityFile.load(ws / gmap[m.group(2)])
        except (UnityYamlError, FileNotFoundError):
            return None, None
        comp = pf.by_id(int(m.group(1)))
        if comp is None or _class_of(ws, gmap, pf.script_guid(comp)) != want:
            return None, None
        return pf, comp

    for field, want in (("playerPrefab", "PlayerController"), ("coinPrefab", "Coin"), ("enemyPrefab", "Enemy")):
        pf, _ = resolve(field, want)
        if pf is None:
            msg = (f"The variable {field} of GameManager has not been assigned.\n"
                   f"You probably need to assign the {field} variable of the GameManager script in the inspector.")
            return _error(ws, "UnassignedReferenceException", msg, f'Unassigned("{field}")')

    def sibling(pf: UnityFile, comp, cls: str):
        go_ref = REF.search(comp.get("m_GameObject") or "")
        go = pf.by_id(int(go_ref.group(1))) if go_ref else None
        if go is None:
            return None, "?"
        for c in pf.components_of(go):
            if _class_of(ws, gmap, pf.script_guid(c)) == cls:
                return c, go.get("m_Name")
        return None, go.get("m_Name")

    ppf, pc = resolve("playerPrefab", "PlayerController")
    cpf, cc = resolve("coinPrefab", "Coin")
    epf, ec = resolve("enemyPrefab", "Enemy")
    ph, pname = sibling(ppf, pc, "Health")
    if ph is None:
        return _error(ws, "MissingComponentException",
                      f"There is no 'Health' attached to the \"{pname}\" game object, but a script is trying to access it.",
                      "var playerHealth")
    eh, ename = sibling(epf, ec, "Health")
    if eh is None:
        return _error(ws, "MissingComponentException",
                      f"There is no 'Health' attached to the \"{ename}\" game object, but a script is trying to access it.",
                      "var enemyHealth")
    cfg = {
        "PlayerMaxHp": int(_num(ph.get("maxHp"), 100)), "PlayerArmor": int(_num(ph.get("armor"), 0)),
        "PlayerAttack": int(_num(pc.get("attack"), 10)), "PlayerSpeed": _num(pc.get("speed"), 5),
        "PlayerRadius": _num(pc.get("radius"), 0.5), "PlayerAttackRange": _num(pc.get("attackRange"), 1.5),
        "PlayerCooldown": _num(pc.get("attackCooldown"), 0.5),
        "CoinValue": int(_num(cc.get("value"), 1)), "CoinRadius": _num(cc.get("radius"), 0.3),
        "EnemyMaxHp": int(_num(eh.get("maxHp"), 30)), "EnemyArmor": int(_num(eh.get("armor"), 0)),
        "EnemyAttack": int(_num(ec.get("attack"), 5)), "EnemySpeed": _num(ec.get("speed"), 2),
        "EnemyRadius": _num(ec.get("radius"), 0.5), "EnemyCooldown": _num(ec.get("attackCooldown"), 1),
        "TargetScore": int(_num(gm.get("targetScore"), 3)), "PlayerStart": _vec(gm.get("playerStart") or ""),
        "CoinPositions": [_vec(x) for x in gm.get_block("coinPositions")],
        "EnemyPositions": [_vec(x) for x in gm.get_block("enemyPositions")],
    }
    return {"config": cfg}
