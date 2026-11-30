"""Validate the instrument before trusting it (pilot GO/NO-GO criterion "Verifier").

For every task: does the visible verifier catch the mutant? Does the hidden evaluator reject
doing nothing, accept the gold fix, and accept alternative correct fixes? How well do the
F3/F4 localizers rank the true fault location? No language model is involved.

  python scripts/validate_verifier.py --backend headless
  python scripts/validate_verifier.py --backend unity --unity-path "C:/Program Files/Unity/Hub/Editor/2022.3.62f1/Editor/Unity.exe"
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness.report import verifier_markdown  # noqa: E402
from harness.runner import REPO, make_backend, validate_verifier  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--backend", default="headless", choices=["headless", "unity"])
ap.add_argument("--unity-path")
ap.add_argument("--tasks", default="tasks/pilot")
ap.add_argument("--out", default="runs/verifier")
a = ap.parse_args()
backend = make_backend({"type": a.backend, "unity_path": a.unity_path,
                        "library_cache": "~/.cache/leaf-unity/Library-coin-arena"})
rows = validate_verifier(REPO / a.tasks, backend, REPO / a.out / a.backend)
rep = REPO / "reports"
rep.mkdir(exist_ok=True)
(rep / f"verifier_{a.backend}.json").write_text(json.dumps(rows, indent=1))
(rep / f"verifier_{a.backend}.md").write_text(verifier_markdown(rows, a.backend), encoding="utf-8")
print((rep / f"verifier_{a.backend}.md").read_text(encoding="utf-8"))
