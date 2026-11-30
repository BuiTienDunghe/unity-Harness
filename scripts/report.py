"""Rebuild a report from finished episodes:  python scripts/report.py configs/pilot.yaml"""
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness.report import load_results, pilot_markdown  # noqa: E402
from harness.runner import REPO  # noqa: E402

cfg = yaml.safe_load(Path(sys.argv[1]).read_text(encoding="utf-8"))
res = load_results(REPO / cfg.get("runs_dir", "runs") / cfg["name"])
print(pilot_markdown(res, cfg.get("gonogo")))
