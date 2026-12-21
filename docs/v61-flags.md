# v61 flags (2026-12-22)

Three new `unity.*` flags in `frognano/config.py`, default off. Configs: `configs/v61-full.yaml`
(v6-full plus the three) and `configs/v61-heldout.yaml` (v6-heldout-v6 plus the three). Not run yet.
No new tools; the harness only appends text to results or acts on the host workspace.
Tests: `tests/test_v61_flags.py`.

## unity.green_minimality

Evidence: v6 held-out `rr-ho-a2-smooth-pfb`. Both models fixed the real bug (prefab
`m_RunSmoothTime` 60 to 5) but left earlier C# hacks in `RedCharacter.cs`; the visible tests went
green, the pass note said "finish now", the hidden Strong suite failed (`Scenario_PlaysAsRecorded`).

Behaviour (`green_minimality.py`, wired in `toolbox._run_notes`):
- When the toolbox is prepared it snapshots the bytes of the text files under `Assets/` (not
  `Assets/Tests`; `.cs .prefab .unity .asset .anim .mat .controller .shader .asmdef .json ...`),
  so Edit, Write, Bash and manage_* changes are all seen.
- At the first full run (whole mode) where every visible test passes and at least two files differ
  from the snapshot, it takes at most 3 files that existed at the start (C# first, then others,
  sorted) and for each: writes the original bytes, re-imports (`refresh_unity`, scene reload),
  runs the whole mode again (compile errors or any error count as "not green"), and puts the
  agent's bytes back in a `finally`. Files created by the agent count towards "two files" but are
  not probed. One check per episode (later green runs get nothing); a run with fewer than two
  changed files does not use up the check.
- If the tests still pass without F's edits the result gets
  `[harness] The visible tests also pass without your changes to <F>. Those changes are not needed: undo them (restore the original <F>) before you finish.`
  (several files: one line listing them). With `pass_note`, the pass note then ends "undo the changes
  listed above, run the tests again, then finish" instead of "finish now".
- Any error: no note; workspace bytes are verified on restore. Probing stops after 900 s.
- Cost: up to 3 extra PlayMode runs once per episode (minutes each).

Risks: Unity rewriting a file on its own would show up as a "changed" file; a file whose edit is
needed together with another one is judged alone (restoring one of two interdependent edits fails
compilation or tests, so it is reported as needed: safe direction); the agent may ignore the note;
it can undo a change that was needed for a hidden test but not a visible one (the principle is a
minimal fix, so this is by design). Not covered: ProjectSettings changes.

## unity.audit_rank

`audit_cards.select` ordered findings by (severity, detector) and cut to 4. With `audit_rank`
(needs `audit_cards`) they are ordered by the sum of IDF weights (over the findings list,
`log(1 + N/df)`) of the tokens shared with the context = bug report + the pretest result text under
the instruction (`extension.rank_context`). Tokens: anchor object/component/script/field, file stem,
message words; CamelCase and snake_case split, lowercased, stopwords and words under 3 letters
dropped, plural "s" removed. Ties and zero overlap keep (severity, detector). Caps unchanged
(4 cards, 600 chars).

Offline check (`scripts/audit_rank_eval.py`; the 45 audit outputs of `audit-v6/out`, the
pretest text from recorded v5 trajectories, gold = `fault_locations` files of `expected.json`;
no Unity, no GPU):

| set | tasks | located unranked | located ranked | wrong cards (both) | first correct card position |
|---|---|---|---|---|---|
| dev (`redrunner/rr-test-*`) | 30 | 15 | 15 | 0 | 1.00 / 1.00 |
| held-out v5 (`redrunner-heldout-v5`, scored once) | 15 | 6 | 6 | 0 | 1.00 / 1.00 |

Result: no change. After the noise filter no RedRunner task has more than 3 kept findings (24 of
45 have none, 8 one, 10 two, 3 three), so the 4-card cap never cuts anything; ranking reordered the
cards on 4 tasks but the correct card was already first. The flag only matters on projects whose
audit gives more than 4 findings. Nothing was tuned on the held-out tasks. Risk: the ranking can
push a high-severity unrelated error below a weakly related warning.

## unity.strip_unstable_fields

Evidence: recorded trajectories (e.g. `phase0/runs/free/free-h-jump-high/.../qwen3.5-4b/F4`) show
the `find_gameobjects` line `UnityEngine.Animator: {... "bodyRotation":{"x":1.1227963689642457e+38,
"y":7.244713060559304e-43,"z":4.058366997241796e-22,"w":7.244713060559304e-43} ...}`: a vector
of denormal and huge values (uninitialised memory), different on every run; `bodyPosition`,
`deltaPosition`, `deltaRotation`, `velocity`, `angularVelocity` sit next to it. Keys are as listed
in the task; the values are `{x,y,z[,w]}` dicts.

With the flag on, `find_gameobjects` (after `_serialized_fields`) and the `manage_components`
result drop numbers (and number vectors, dicts or lists) with abs > 1e30, NaN or Inf, and, for an
Animator only (component type or `typeName` ends in `Animator`), the six runtime-state keys at any
depth. Rigidbody2D `velocity` and other components are untouched.

Risk: a field that really is huge (e.g. 1e31 set on purpose) is hidden from the agent; Animator
runtime fields are no longer visible (they were noise).
