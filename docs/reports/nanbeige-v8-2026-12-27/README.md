# Nanbeige4.3-3B with harness v8, 2026-12-27

Logs of the model `nanbeige4.3-3b-q4-128k` on 10 practice tasks. One counted run per task, so the results can change in a new run.

- `readable/<run>/<task>.md`: the whole chat, with the thinking, the tool calls and the results.
- `runs/<run>/<game>/trajectories/<task>/trajectory_seed-0*.json`: the same data as the harness wrote it.

| Run | What it is |
|---|---|
| `nanbeige-v8-mf10` | 2 multi-fault tasks, without the draft model |
| `nanbeige-v8-mp8` | stopped after 4 turns of `mp-dev-06`; not a result |
| `nanbeige-v8-df-mf10` | 2 multi-fault tasks, with the draft model Dflash2 |
| `nanbeige-v8-df-mp8` | 8 multi-place tasks, with Dflash2 |

## Results with Dflash2: 7 of 10 tasks, 21 of 34 faults

| Task | Passed | Faults | Repaired | Model time (min) |
|---|---|---:|---:|---:|
| `mf-ca-7` | yes | 7 | 7 | 4.7 |
| `mp-dev-01` | yes | 2 | 2 | 5.8 |
| `mp-dev-02` | yes | 2 | 2 | 7.8 |
| `mp-dev-03` | yes | 2 | 2 | 27.3 |
| `mp-dev-05` | yes | 2 | 2 | 7.5 |
| `mp-dev-07` | yes | 2 | 2 | 5.8 |
| `mp-dev-08` | yes | 2 | 2 | 9.5 |
| `mp-dev-04` | no, time limit | 3 | 2 | 32.4 |
| `mp-dev-06` | no, time limit | 2 | 0 | 31.5 |
| `mf-rr-10` | no, time limit | 10 | 0 | 30.9 |

## `mp-dev-01` and `mp-dev-06`

Their files are `.partial.json` and hold no grade: the list of target tests was empty, so the grader failed and the harness
played each task a second time. The files here are that second attempt. The table counts the first attempt:

- `mp-dev-01`: 15 turns, 349 s. Its code was rebuilt from the saved chat and graded with Unity afterwards: 52/52 hidden tests.
  The second attempt also gets 52/52.
- `mp-dev-06`: 36 turns, 1893 s, no edit, so the task as given: 50/52. The second attempt repaired 1 of 2 faults: 51/52.
