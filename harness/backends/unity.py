"""Unity backend: real Unity Editor in batchmode (Unity Test Runner + Editor asset ops).

Each call starts an Editor process (cold start). Keeping an Editor warm through MCP for Unity
is the planned optimisation once the pilot has measured how much time cold starts cost.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from .base import Backend, RunResult, TestResult, parse_compile_errors

SUITE_ASSEMBLIES = {
    "visible": [("EditMode", "CoinArena.Tests.Visible")],
    "hidden": [("EditMode", "CoinArena.Tests.Hidden"), ("PlayMode", "CoinArena.Tests.HiddenPlayMode")],
}


def find_unity(explicit: str | None = None) -> str | None:
    cands = [explicit, os.environ.get("UNITY_EDITOR_PATH")]
    hub = [Path(r"C:/Program Files/Unity/Hub/Editor"), Path("/Applications/Unity/Hub/Editor"),
           Path.home() / "Unity/Hub/Editor"]
    for h in hub:
        if h.exists():
            for v in sorted(h.iterdir(), reverse=True):
                for exe in (v / "Editor/Unity.exe", v / "Unity.app/Contents/MacOS/Unity", v / "Editor/Unity"):
                    cands.append(str(exe))
    for c in cands:
        if c and Path(c).exists():
            return c
    return None


class UnityBackend(Backend):
    name = "unity"

    def __init__(self, unity_path: str | None = None, timeout_s: int = 900, library_cache: str | None = None,
                 nographics: bool = True):
        self.unity = find_unity(unity_path)
        if not self.unity:
            raise RuntimeError("Unity Editor not found. Set UNITY_EDITOR_PATH or backend.unity_path in the config.")
        self.timeout_s = timeout_s
        self.library_cache = Path(library_cache) if library_cache else None
        self.nographics = nographics

    def _base(self, ws: Path, log: Path) -> list[str]:
        cmd = [self.unity, "-batchmode", "-projectPath", str(ws), "-logFile", str(log)]
        if self.nographics:
            cmd.insert(2, "-nographics")
        return cmd

    def prepare(self, workspace: Path) -> None:
        """Seed Library/ from cache: the first import of a project takes minutes, later ones seconds."""
        if self.library_cache and self.library_cache.exists() and not (workspace / "Library").exists():
            shutil.copytree(self.library_cache, workspace / "Library")

    def save_library_cache(self, workspace: Path) -> None:
        if self.library_cache and (workspace / "Library").exists() and not self.library_cache.exists():
            shutil.copytree(workspace / "Library", self.library_cache)

    def run_tests(self, workspace: Path, suites: list[str]) -> RunResult:
        t0 = time.time()
        ws = Path(workspace).resolve()
        out_dir = ws.parent / "_unity"
        out_dir.mkdir(exist_ok=True)
        res = RunResult(self.name)
        logs = []
        for suite in suites:
            for platform, asm in SUITE_ASSEMBLIES[suite]:
                stamp = f"{suite}-{platform}-{int(time.time() * 1000)}"
                xml = out_dir / f"{stamp}.xml"
                log = out_dir / f"{stamp}.log"
                cmd = self._base(ws, log) + ["-runTests", "-testPlatform", platform, "-assemblyNames", asm,
                                             "-testResults", str(xml)]
                try:
                    subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout_s)
                except subprocess.TimeoutExpired:
                    logs.append(f"[{platform}] TIMEOUT after {self.timeout_s}s")
                res.unity_calls += 1
                text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
                logs.append(_trim_log(text))
                errs = parse_compile_errors(text, ws)
                if errs:
                    res.compile_errors.extend(e for e in errs if e not in res.compile_errors)
                    break  # same compile errors would repeat for the next platform
                if xml.exists():
                    res.tests.extend(parse_nunit3(xml))
                elif not errs:
                    res.tests.append(TestResult(f"{asm}.<run>", "error", "Unity produced no test results; see log"))
        res.log = "\n".join(logs)
        res.duration_s = time.time() - t0
        return res

    def asset_op(self, workspace: Path, op: dict) -> str:
        ws = Path(workspace).resolve()
        out_dir = ws.parent / "_unity"
        out_dir.mkdir(exist_ok=True)
        stamp = int(time.time() * 1000)
        cmd_file, result_file, log = out_dir / f"op-{stamp}.json", out_dir / f"op-{stamp}.result", out_dir / f"op-{stamp}.log"
        payload = {k: ("" if v is None else str(v)) for k, v in op.items() if k != "fields"}
        payload["object"] = str(op.get("object", ""))
        payload["result_path"] = str(result_file)
        cmd_file.write_text(json.dumps(payload))
        cmd = self._base(ws, log) + ["-executeMethod", "CoinArena.HarnessBridge.HarnessAssetOps.Run",
                                     "-harnessCmd", str(cmd_file), "-quit"]
        subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout_s)
        if not result_file.exists():
            errs = parse_compile_errors(log.read_text(errors="replace") if log.exists() else "", ws)
            if errs:
                return "ERROR project does not compile, fix compile errors first: " + "; ".join(
                    f"{e.file}:{e.line} {e.code} {e.message}" for e in errs[:5])
            return "ERROR Unity did not run the asset operation; see " + str(log)
        text = result_file.read_text()
        if text.startswith("ERROR"):
            raise ValueError(text[6:])
        return text[3:]

    def dump_api(self, workspace: Path, out: Path) -> None:
        ws = Path(workspace).resolve()
        log = ws.parent / "_unity" / "apidump.log"
        log.parent.mkdir(exist_ok=True)
        cmd = self._base(ws, log) + ["-executeMethod", "CoinArena.HarnessBridge.HarnessApiDump.Run",
                                     "-apiOut", str(Path(out).resolve()), "-quit"]
        subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout_s)


def parse_nunit3(path: Path) -> list[TestResult]:
    root = ET.parse(path).getroot()
    out = []
    for tc in root.iter("test-case"):
        result = tc.get("result", "")
        outcome = {"Passed": "passed", "Failed": "failed", "Skipped": "skipped", "Inconclusive": "skipped"}.get(result, "error")
        if result == "Failed" and tc.get("label") == "Error":
            outcome = "error"
        name = tc.get("fullname", tc.get("name", ""))
        parts = name.split(".")
        short = ".".join(parts[-1:]) if len(parts) >= 1 else name
        msg = (tc.findtext("failure/message") or "").strip()
        stack = (tc.findtext("failure/stack-trace") or "").strip()
        out.append(TestResult(short, outcome, msg, stack, float(tc.get("duration", 0) or 0)))
    return out


def _trim_log(text: str, keep: int = 200) -> str:
    """Unity logs are long; keep error/exception lines plus the tail."""
    lines = text.splitlines()
    important = [l for l in lines if "error" in l.lower() or "exception" in l.lower()]
    return "\n".join(important[:keep] + ["..."] + lines[-40:])
