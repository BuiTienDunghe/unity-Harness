"""Builds a throwaway Unity project around an Assets folder, runs the audit probe in one batchmode Editor
and returns the trace file. One Editor at a time; the project is deleted afterwards."""

from __future__ import annotations

import hashlib
import os
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
UNITY_SRC = Path(__file__).resolve().parent / "unity"
ASSEMBLY = "RedRunner.Tests.Audit.Runtime"
WORKSPACE = Path.home() / "audit-rt"
SEED = Path.home() / "frognano-unity-workspaces" / "eval" / "_library-seed-redrunner"
FALLBACK_PROJECT = REPO / "games" / "redrunner"


def probe_hash() -> str:
    """Identifies the C# probe, so rows of one sweep can be checked to come from one probe."""
    h = hashlib.sha1()
    for p in sorted(UNITY_SRC.glob("*")):
        if p.suffix in (".cs", ".asmdef"):
            h.update(p.read_bytes())
    return h.hexdigest()[:10]


@dataclass
class UnityRun:
    trace: Path | None = None
    compile_errors: list[str] = field(default_factory=list)
    timed_out: bool = False
    returncode: int | None = None
    seconds: float = 0.0
    log_tail: str = ""
    xml: Path | None = None


def build_project(assets: Path, project: Path) -> None:
    """Packages and ProjectSettings from the Assets' own project (or games/redrunner), Assets without
    its test folders, plus the probe assembly."""
    from frognano.datasets.workspace import copy_library_seed

    assets = assets.resolve()
    base = assets.parent if (assets.parent / "ProjectSettings").is_dir() else FALLBACK_PROJECT
    project.mkdir(parents=True)
    for name in ("Packages", "ProjectSettings"):
        shutil.copytree(base / name, project / name)
    shutil.copytree(assets, project / "Assets", ignore=shutil.ignore_patterns("Tests", "Tests.meta"))
    dest = project / "Assets" / "Tests" / "AuditRuntime"
    dest.mkdir(parents=True)
    for p in UNITY_SRC.iterdir():
        if p.suffix in (".cs", ".asmdef"):
            shutil.copy2(p, dest / p.name)
    if SEED.is_dir():
        copy_library_seed(SEED, project / "Library")


def run_probe(assets: Path, tag: str, timeout: int = 700, keep: Path | None = None) -> UnityRun:
    """Runs the probe on `assets`. `keep` is a folder that receives trace.jsonl, results.xml and editor.log."""
    from frognano.unity.evaluator import HiddenAssembly, UnityEvaluator, compile_errors
    from frognano.unity.session import remove_path

    WORKSPACE.mkdir(parents=True, exist_ok=True)
    tag = f"{tag}-{uuid.uuid4().hex[:6]}"
    project = WORKSPACE / f"p-{tag}"
    xml = WORKSPACE / f"r-{tag}.xml"
    log = WORKSPACE / f"l-{tag}.log"
    trace = WORKSPACE / f"t-{tag}.jsonl"
    result = UnityRun()
    started = time.monotonic()
    try:
        build_project(assets, project)
        ev = UnityEvaluator(workspace_root=WORKSPACE, library_seed=SEED, timeout_sec=timeout)
        os.environ["AUDIT_OUT"] = str(trace)
        code, timed_out = ev._run_editor(project, HiddenAssembly(ASSEMBLY, "PlayMode"), xml, log)
        result.returncode, result.timed_out = code, timed_out
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        result.compile_errors = compile_errors(text, project)
        result.log_tail = text[-1500:]
        if trace.exists():
            result.trace = trace
        if xml.exists():
            result.xml = xml
        if keep is not None:
            keep.mkdir(parents=True, exist_ok=True)
            for src, name in ((trace, "trace.jsonl"), (xml, "results.xml"), (log, "editor.log")):
                if src.exists():
                    shutil.copy2(src, keep / name)
            if result.trace is not None:
                result.trace = keep / "trace.jsonl"
                remove_path(trace, attempts=3)
    finally:
        remove_path(project)
        for p in (xml, log):
            if p.exists():
                remove_path(p, attempts=6)
    result.seconds = round(time.monotonic() - started, 1)
    return result
