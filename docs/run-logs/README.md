# Run logs: the 78-fault set

What the model (Qwen3.5-4B) thought and did in each run, one file per fault. Every attempt is included.
Each step shows the model's reasoning, the tool call and the tool's result. Reasoning and answers are
complete; calls and results longer than 1200 characters are shortened in the middle.

| Folder | Harness | Faults | Passed all tests |
|---|---|---|---|
| `leaf-original` | original Leaf | 78 | 28 |
| `a2-a2plus` | A2+ (A2 is its first attempt) | 76 graded + 2 without a grade | 58 (A2: 50) |
| `v7` | v7 | 78 | 73 |
| `v7.1` | v7.1, on 37 faults only | 37 | 30 |

- `ex-rr-*` faults are in the game RedRunner, `ex-ca-*` faults in Coin Arena.
- "Passed all tests" means the visible and the hidden tests. It is not the same as a real repair: a change
  can pass every test without being the right fix.
- `ex-ca-09` and `ex-ca-12` have no counted A2+ run: the grade of the attempt that was given up was not
  recorded. Both set-aside runs of each are here as `.lost1` and `.lost2`.
- v7.1 was tried after the faults had been studied, so its numbers are development numbers.
- User names and home folders in paths are replaced by `<user>` and `<home>`.

`make_logs.py` writes these files from the raw trajectories, which are not in the repository.
