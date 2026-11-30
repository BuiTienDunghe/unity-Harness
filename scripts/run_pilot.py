"""Run the pilot (or any experiment config) and write the report.

  python scripts/run_pilot.py configs/pilot.yaml
  python scripts/run_pilot.py configs/pilot.yaml --tasks c2-damage-zero --dry
"""
import argparse
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness.report import load_results, pilot_markdown  # noqa: E402
from harness.runner import REPO, run_config  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("config")
ap.add_argument("--tasks", nargs="*")
ap.add_argument("--models", nargs="*")
ap.add_argument("--dry", action="store_true")
a = ap.parse_args()
run_config(Path(a.config), a.tasks, a.models, a.dry)
cfg = yaml.safe_load(Path(a.config).read_text(encoding="utf-8"))
if not a.dry:
    res = load_results(REPO / cfg.get("runs_dir", "runs") / cfg["name"])
    out = REPO / "reports" / f"{cfg['name']}_report.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text(pilot_markdown(res, cfg.get("gonogo")), encoding="utf-8")
    print(f"report: {out}")
