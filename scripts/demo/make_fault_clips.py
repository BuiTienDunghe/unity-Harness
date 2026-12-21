"""Record one before/after video per fault of a RedRunner task, offline, with a batchmode Editor.

    python -m scripts.demo.make_fault_clips --task rr-test-m-chest-water
    python -m scripts.demo.make_fault_clips --task rr-test-m-chest-water \
        --after-assets ../ex/f-v5/rescue/frognano-4b/F4/trajectories/rr-test-m-chest-water/assets_seed-0

The broken project is the task workspace; the fixed one is the gold solution (default) or a
model's final assets (`assets_seed-*`). Output: <out>/<task>/<fault id>/{before,after}/clip.mp4
(+ stills and manifest.json) and <out>/<task>/faults.json, which the demo page reads.

The Editor runs in batchmode *with* graphics (cameras must render), on a private copy of the
project under --workspace-root; one Editor at a time, removed afterwards unless --keep.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from frognano.datasets.workspace import copy_library_seed, task_workspace
from scripts.demo import fault_clips as fc

logger = logging.getLogger("make_fault_clips")

REPO = Path(__file__).resolve().parents[2]
DEFAULT_EDITOR = Path(r"C:\Program Files\Unity 2022.3.62f3\Editor\Unity.exe")
DEFAULT_SEED = Path(r"C:\Users\dungbt06\uw\s\_seed-redrunner")
DEFAULT_ROOT = Path(r"C:\Users\dungbt06\uw\vid")
GENERATED = {"Library", "Temp", "Logs", "obj", "UserSettings", ".git", ".vs", ".idea", "DemoSnapshots"}


def find_task(task: str) -> Path:
    for split in ("redrunner", "redrunner-heldout-v5", "redrunner-heldout"):
        d = REPO / "tasks" / split / task
        if d.is_dir():
            return d
    raise SystemExit(f"task not found: {task}")


def copy_project(src: Path, dest: Path, seed: Path | None) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest, ignore=lambda d, names: [n for n in names if Path(d) == src and n in GENERATED])
    if seed and seed.is_dir():
        copy_library_seed(seed, dest / "Library")


def overlay(files: dict[str, Path], dest: Path) -> None:
    for rel, path in files.items():
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def deleted_from(assets_dir: Path) -> list[str]:
    marker = assets_dir / ".frognano-assets-diff.json"
    if not marker.is_file():
        return []
    try:
        return [f"Assets/{p}" for p in json.loads(marker.read_text(encoding="utf-8")).get("deleted") or []]
    except json.JSONDecodeError:
        return []


def gpu_temp() -> int | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10,
        ).stdout.strip()
        return int(out.splitlines()[0])
    except Exception:  # noqa: BLE001
        return None


def run_editor(editor: Path, ws: Path, tag: str, timeout: float) -> int:
    log = ws.parent / f"{ws.name}.{tag}.editor.log"
    results = ws.parent / f"{ws.name}.{tag}.results.xml"
    cmd = [
        str(editor), "-batchmode", "-projectPath", str(ws), "-runTests", "-testPlatform", "PlayMode",
        "-testFilter", fc.CLIP_TEST, "-testResults", str(results), "-logFile", str(log),
    ]
    logger.info("Unity %s: %s", tag, " ".join(cmd))
    proc = subprocess.Popen(cmd)
    start = time.monotonic()
    hot = False
    while proc.poll() is None:
        time.sleep(5)
        t = gpu_temp()
        if t is not None and t >= 80 and not hot:
            logger.warning("GPU at %s °C: stopping the recording Editor", t)
            hot = True
            proc.kill()
        if time.monotonic() - start > timeout:
            logger.error("Editor timed out after %.0f s", timeout)
            proc.kill()
    logger.info("Unity %s exited %s after %.0f s", tag, proc.returncode, time.monotonic() - start)
    return proc.returncode if not hot else 99


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", required=True)
    ap.add_argument("--after-assets", type=Path, help="model final assets (assets_seed-*); default: gold solution")
    ap.add_argument("--after-label", default="", help="how the page names the fixed state, e.g. 'bản sửa của Qwen v5'")
    ap.add_argument("--trajectory", type=Path, help="trajectory json, for the model's own summary")
    ap.add_argument("--out", type=Path, default=REPO.parent / "demo-fault-clips")
    ap.add_argument("--workspace-root", type=Path, default=DEFAULT_ROOT)
    ap.add_argument("--editor", type=Path, default=Path(os.environ.get("UNITY_EDITOR_PATH") or DEFAULT_EDITOR))
    ap.add_argument("--library-seed", type=Path, default=DEFAULT_SEED)
    ap.add_argument("--frames", type=int, default=350, help="game frames per clip (0.02 s each)")
    ap.add_argument("--only", default="", help="comma list of fault ids to record (f1,f2)")
    ap.add_argument("--phases", default="before,after")
    ap.add_argument("--timeout", type=float, default=1500)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--dry", action="store_true", help="print the scenes and stop")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    task_dir = find_task(args.task)
    expected_path = task_dir / "tests" / "expected.json"
    expected = json.loads(expected_path.read_text(encoding="utf-8")) if expected_path.is_file() else None
    broken = task_workspace(task_dir).path
    if args.after_assets:
        fixed = fc.fixed_files_from(args.after_assets, assets_relative=True)
        after_label = args.after_label or f"bản sửa của model ({args.after_assets.parent.name})"
        removed = deleted_from(args.after_assets)
    else:
        fixed = fc.fixed_files_from(task_dir / "solution" / "files", assets_relative=False)
        after_label = args.after_label or "lời giải đúng của task (gold solution)"
        removed = []
    guids = fc._guid_classes(broken)
    locations = fc.merge_locations(fc.metadata_locations(expected), fc.diff_locations(broken, fixed, guids))
    scenes = fc.build_scenes(locations, expected)
    if args.only:
        keep = set(args.only.split(","))
        scenes = [s for s in scenes if s["id"] in keep]
    for s in scenes:
        logger.info("%s %s: %s %s %s | %s", s["id"], s["label"], s["scenario"], s["block"], s["obj"], s["where"])
    if args.dry or not scenes:
        return 0

    out = args.out / args.task
    out.mkdir(parents=True, exist_ok=True)
    ws = args.workspace_root / f"vid-{args.task}"[:40]
    args.workspace_root.mkdir(parents=True, exist_ok=True)
    t0 = gpu_temp()
    if t0 is not None and t0 >= 75:
        logger.error("GPU at %s °C, not starting", t0)
        return 2
    copy_project(broken, ws, args.library_seed)
    fc.install_recorder(ws)
    codes = {}
    phases = [p for p in args.phases.split(",") if p]
    for phase in phases:
        if phase == "after":
            overlay(fixed, ws)
            for rel in removed:
                p = ws / rel
                if p.is_file():
                    p.unlink()
        phase_dir = out / "_runs" / phase
        if phase_dir.exists():
            shutil.rmtree(phase_dir)
        fc.write_spec(ws, fc.unity_spec(scenes, phase, phase_dir, frames=args.frames))
        codes[phase] = run_editor(args.editor, ws, phase, args.timeout)

    trajectory = None
    if args.trajectory and args.trajectory.is_file():
        trajectory = json.loads(args.trajectory.read_text(encoding="utf-8"))
    faults = []
    for s in scenes:
        entry = {k: v for k, v in s.items() if k != "location"}
        entry["location"] = s["location"]
        for phase in phases:
            src = out / "_runs" / phase / s["id"]
            dst = out / s["id"] / phase
            if dst.exists():
                shutil.rmtree(dst)
            if src.is_dir():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
            m = dst / "manifest.json"
            entry[phase] = json.loads(m.read_text(encoding="utf-8")) if m.is_file() else None
            if entry[phase]:
                entry[phase].pop("log", None)
        faults.append(entry)
    shutil.rmtree(out / "_runs", ignore_errors=True)
    summary = {
        "task": args.task,
        "symptom": fc.symptom(expected),
        "after_source": after_label,
        "model_claim": fc.model_claim(trajectory),
        "editor_exit": codes,
        "faults": faults,
    }
    (out / "faults.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    logger.info("wrote %s", out / "faults.json")
    if not args.keep:
        shutil.rmtree(ws, ignore_errors=True)
    return 0 if all(c == 0 for c in codes.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
