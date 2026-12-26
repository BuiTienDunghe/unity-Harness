"""Runtime layer of game_audit.

    python scripts/game_audit/runtime/run.py --assets <Assets dir> --out <findings.jsonl> [--before <Assets dir>]
    python scripts/game_audit/runtime/run.py --trace <trace.jsonl> --out <findings.jsonl> [--before-trace <trace.jsonl>]

One batchmode Editor runs every probe on an Assets folder (about one minute); the verdicts are made in Python over
the trace (`invariants.py`, `compare.py`), so they can be re-run on a saved trace without Unity.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts.game_audit.evidence import Anchor, Finding, write_jsonl  # noqa: E402
from scripts.game_audit.runtime import compare, invariants  # noqa: E402
from scripts.game_audit.runtime.trace import Trace  # noqa: E402

_COMPILE = re.compile(r"^(?P<file>.+?)\.cs\((?P<line>\d+),\d+\): error (?P<code>CS\d+): (?P<msg>.*)$")


def compile_findings(errors: list[str]) -> list[Finding]:
    out = []
    for e in errors:
        m = _COMPILE.match(e)
        if not m:
            continue
        file = m.group("file").replace("\\", "/") + ".cs"
        probe = "/Tests/AuditRuntime/" in file
        out.append(Finding(
            "runtime.probe_not_compiled" if probe else "runtime.compile_error", "runtime", "warning" if probe else "error",
            Anchor(file=None if probe else file, line=None if probe else int(m.group("line")), script=Path(file).stem),
            (f"The game no longer offers an API the runtime probe uses: {m.group('msg')}" if probe
             else f"C# compile error {m.group('code')}: {m.group('msg')}")[:240],
            {"raw": e, "file": file, "line": int(m.group("line"))}))
    return out


def process_run(run, label: str) -> tuple[Trace, list[Finding]]:
    """Findings that come from the Editor run itself (compile errors, hang, no output)."""
    out = compile_findings(run.compile_errors)
    trace = Trace.load(run.trace)
    if run.compile_errors and not any(f.detector == "runtime.compile_error" for f in out) and not trace.phases:
        pass
    if run.timed_out:
        out.append(Finding("runtime.editor_timeout", "runtime", "warning", Anchor(),
                           "The Unity run did not finish in time; the game may hang in play mode.",
                           {"seconds": run.seconds, "phases": {k: v for k, v in trace.phases.items()}}))
    elif not run.compile_errors and not trace.phases:
        out.append(Finding("runtime.no_trace", "runtime", "warning", Anchor(),
                           "The runtime probe produced no output; the project may fail to import or load.",
                           {"returncode": run.returncode, "log_tail": run.log_tail[-600:]}))
    return trace, out


def audit(assets: Path | None, trace_path: Path | None, keep: Path | None, timeout: int):
    from scripts.game_audit.runtime import unity_run

    if trace_path is not None:
        t = Trace.load(trace_path)
        return t, invariants.all_findings(t), {"seconds": 0.0}
    run = unity_run.run_probe(assets, "audit", timeout=timeout, keep=keep)
    t, out = process_run(run, "after")
    if not run.compile_errors:
        out += invariants.all_findings(t)
    return t, out, {"seconds": run.seconds, "timed_out": run.timed_out, "compile_errors": len(run.compile_errors)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--assets", type=Path)
    ap.add_argument("--before", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--trace", type=Path, help="analyse a saved trace instead of running Unity")
    ap.add_argument("--before-trace", type=Path)
    ap.add_argument("--keep", type=Path, help="folder that receives trace.jsonl / editor.log of the audited run")
    ap.add_argument("--timeout", type=int, default=700)
    args = ap.parse_args(argv)
    if args.assets is None and args.trace is None:
        ap.error("give --assets or --trace")
    trace, findings, info = audit(args.assets, args.trace, args.keep, args.timeout)
    if args.before or args.before_trace:
        if args.before_trace:
            bt = Trace.load(args.before_trace)
        else:
            from scripts.game_audit.runtime import unity_run

            run = unity_run.run_probe(args.before, "before", timeout=args.timeout,
                                      keep=(args.keep / "before") if args.keep else None)
            bt, _ = process_run(run, "before")
        findings += compare.compare(bt, trace)
    n = write_jsonl(invariants.dedupe(findings), args.out)
    print(f"{n} findings -> {args.out} ({info.get('seconds')} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
