"""Static layer entry point.

    python scripts/game_audit/static/run.py --assets <Assets dir> --out <findings.jsonl> [--project-settings <dir>]
                                            [--skip compile,peers,...] [--timings]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

if __package__ in (None, ""):          # allow `python scripts/game_audit/static/run.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    __package__ = "scripts.game_audit.static"

from ..evidence import Anchor, Finding, write_jsonl  # noqa: E402
from . import assets as assets_checks  # noqa: E402
from . import codesmells, compile_gate, contracts, messages, peers  # noqa: E402
from .codeindex import CodeIndex  # noqa: E402
from .project import SKIP_DIRS, Project  # noqa: E402

CHECKS = ("compile", "messages", "assets", "contracts", "codesmells", "peers")


ALL = frozenset(CHECKS)


def run_checks(project: Project, ix: CodeIndex, names: set[str], only_assets: set[str] | None = None,
               timings: dict[str, float] | None = None) -> list[Finding]:
    """The one list of checks; `audit` and the mutant evaluation both go through here."""
    timings = timings if timings is not None else {}
    findings: list[Finding] = []

    def step(name: str, fn):
        if name not in names:
            return []
        t = time.time()
        try:
            res = fn()
        except Exception as exc:   # a broken check must not hide the others
            res = [Finding("static.not_covered", "static", "info", Anchor(file="Assets"),
                           f"Static check '{name}' crashed ({type(exc).__name__}: {exc}); its results are missing.",
                           {"reason": "check crashed", "check": name})]
        timings[name] = time.time() - t
        return res

    findings += step("compile", lambda: compile_gate.compile_all(project).findings)
    findings += step("messages", lambda: messages.check(ix))
    findings += step("assets", lambda: assets_checks.check(project, ix, only_assets))
    findings += step("contracts", lambda: contracts.check(project, ix))
    findings += step("codesmells", lambda: codesmells.check(ix) + codesmells.disabled_scripts(project, ix))
    findings += step("peers", lambda: peers.check(project, ix))
    return findings


def audit(assets: Path, project_settings: Path | None = None, skip: set[str] | None = None,
          timings: dict[str, float] | None = None) -> list[Finding]:
    timings = timings if timings is not None else {}
    t0 = time.time()
    project = Project(assets, project_settings)
    ed, _pl = compile_gate.project_defines(project)
    ix = CodeIndex.build(project, ed)
    timings["load"] = time.time() - t0
    findings = run_checks(project, ix, set(ALL) - (skip or set()), None, timings)
    findings.append(Finding("static.not_covered", "static", "info", Anchor(file="Assets"),
                            "Prefab instances in scenes are not expanded, and demo/test folders are skipped: " + ", ".join(SKIP_DIRS) + ".",
                            {"reason": "scope", "skipped": list(SKIP_DIRS)}))
    if project.settings is None or project.tags is None:
        findings.append(Finding("static.not_covered", "static", "info", Anchor(file="ProjectSettings/TagManager.asset"),
                                "No ProjectSettings/TagManager.asset found (pass --project-settings): tag and layer name checks were skipped "
                                "and the project's own scripting defines were not applied.", {"reason": "no ProjectSettings"}))
    findings.append(Finding("static.not_covered", "static", "info", Anchor(file="ProjectSettings/Physics2DSettings.asset"),
                            "Physics2D layer collision matrix vs code expectations is not checked.", {"reason": "check not implemented"}))
    return findings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--assets", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--project-settings", type=Path)
    ap.add_argument("--before", type=Path, help="accepted for the common layer contract; unused by the static layer")
    ap.add_argument("--skip", default="", help="comma list of: " + ",".join(CHECKS))
    ap.add_argument("--timings", action="store_true")
    a = ap.parse_args(argv)
    timings: dict[str, float] = {}
    t = time.time()
    fs = audit(a.assets, a.project_settings, {s for s in a.skip.split(",") if s}, timings)
    n = write_jsonl(fs, a.out)
    sev = {k: sum(1 for f in fs if f.severity == k) for k in ("error", "warning", "info")}
    print(f"static: {n} findings {sev} in {time.time() - t:.1f}s -> {a.out}")
    if a.timings:
        print({k: round(v, 1) for k, v in timings.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
