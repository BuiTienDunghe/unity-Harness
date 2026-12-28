# bench-v9-30 with Qwen3.5-4B on an L4: four harnesses, 2026-12-28

Logs of one Colab L4 session (`gs-20261227-1938`). The model is Qwen3.5-4B (Q4_K_M). Each harness played each task once, 95 counted runs in all.
The result page, in Vietnamese, is [official.md](official.md).

| Harness | Runs | Fully repaired, tasks with 1 to 3 faults | Faults repaired, tasks with 10 faults | New features done |
|---|---:|---:|---:|---:|
| `ours` (vf-hehe) | 5 | not measured | 22/50 | not measured |
| `leaf` (original Leaf) | 30 | 8/22 | 15/50 | 2/3 |
| `pi` | 30 | 9/22 | 2/50 | 3/3 |
| `claude` (Claude Code) | 30 | 8/22 | 2/50 | 2/3 |

`ours` played only the 5 tasks with 10 faults, so this session does not compare it on the other 25 tasks.

"Fully repaired" means that all target tests pass and no other test breaks. `reward` in a trajectory looks at the target tests only.
The two differ in one run: `pi` on `b9-m23-08` has `reward` 1.0 but broke 6 other tests, so the table does not count it.

## Files

- `runs/<harness>/<task>/`: the counted runs. `trajectory_seed-0.json` holds the whole chat or event stream and the grade.
  `attempt1`, `attempt2`, `attempt3` are earlier attempts of `ours` in the same run. `before-regrade` is the file before the grade was run again.
  `assets_seed-0/` holds the `Assets/` files after the run. If it has a `.frognano-assets-diff.json`, it holds only the files that the run changed.
  `unity-grade` holds the Unity log and the test results.
- `runs/configs/`: the settings file of each run, and `baseline-<task>.json`, the test results of the task before any repair.
- `rows-qwen.json`: one row per counted run: grade, steps, minutes, tokens.
- `invalid/`: runs that do not count. `WHY.txt` gives the reason.
- `driver/`: the console output of each run, the grades in order (`grades.log`), and one line per model request (`gateway-requests.jsonl`).
- `colab/`: the logs of the L4 session: waiting for the machine, tunnel, run order, and its row of the ledger.

## Changed

- Hidden in all files: the Unity machine id and serial, the computer name, its IP addresses (`<redacted>`, `<pc>`, `<ip>`), and the user name in paths (`user`).
