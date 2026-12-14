# Context for the exam failure analysis (read first)

Project: an agent harness that lets 4B LLMs (Qwen3.5-4B, FrogNano-4B, served by Ollama) repair
injected bugs in a Unity 2D game (RedRunner). Each task = one injected fault (C# code, or a
serialized value/reference in a prefab, scene or asset). The agent gets an instruction, works
for at most 50 steps, then hidden Unity tests grade the project (reward 1 = all target tests
pass). One seed per task.

## Arms (same model settings, same tasks)
- **A0, original Leaf**: generic coding tools only (Read/Edit/Write/Bash/Grep style), no Unity
  tools, never sees test results; edits blind.
- **A1, Leaf-Unity v1 + F4**: A0 plus 7 fixed Unity tools (run_tests, manage_prefabs,
  manage_components, scene/object inspection, etc.) and F4 feedback: after a test run the
  harness appends "localized" candidate locations (code + asset graph, seeds + PageRank).
  No agent layer. An Ollama "token repeat limit" abort or a reasoning-length cut ends the
  turn badly (A1 episodes may end with exit `max_tokens_per_turn`).
- **A2, our full harness (v3)** = A1 plus an agent layer, all appended to tool results as
  "[harness] ..." notes, never new tools:
  - pretest: the visible tests run once before turn 1, result shown.
  - edit_reindent: an Edit whose old_string fails only on whitespace is re-indented and applied.
  - value_notes: after a C# initializer or prefab edit, lists saved prefab / scene-override
    values that win over the C# initializer (Unity value layers: C# < prefab < scene override).
  - fixation_note: once per target, when the last 3+ edits hit the same object.
  - tool_repair: a failed manage_prefabs/manage_components call gets the objects that hold
    the component, scene prefab-instance overrides, similar prefab names, serialized field names.
  - read_outline: a truncated whole-file YAML Read is replaced by an outline (GameObjects,
    prefab instances with override counts, project scripts).
  - test_reminder: after 3 changes without a test run.
  - rescue loop control: a reasoning cut or repeat abort is kept in-episode as a "cut" and the
    model is asked to commit to an action; a loop detector flags repetitive reasoning.

## Files
- Digests: `C:\Users\dungbt06\unity-harness\phase0\runs\exam-configs\digests-compact\<Model>-<Arm>-<task>.txt`
  (fuller text in `...\digests\` with the same names). Header: fault location(s), keypoints,
  fault.patch (what was broken), the instruction. Then per step: `think:` (reasoning, clipped),
  `CALL tool args`, `OBS[tool] ...` (clipped). Harness notes are inside OBS as `[harness] ...`.
  Footer: final exit, reward, target outcomes.
- Task files: `C:\Users\dungbt06\unity-harness\unity-Harness-v2\tasks\redrunner\<rr-test-...>\tests\`
  (`expected.json`, `fault.patch`, `gold.patch` = the reference fix).
- Per-episode metrics: `C:\Users\dungbt06\unity-harness\phase0\runs\exam-configs\episodes.json`;
  solve matrix: `...\exam-configs\task-matrix.md`.

## Rules
Read only. Write nothing except your own output file under
`C:\Users\dungbt06\unity-harness\phase0\runs\exam-configs\analysis\`. Do not run Unity, models
or the harness. Cite step numbers as evidence. Be concrete and short; no speculation without
a step reference. Separate what the model could not do (reasoning, Unity/C# knowledge) from what
the harness did not give it (information, tool, recovery) and from task/budget properties.
