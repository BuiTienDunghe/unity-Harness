# v61 flags (2026-12-22)

New `unity.*` flags in `frognano/config.py`, default off: `green_minimality`,
`green_minimality_revert`, `audit_rank`, `strip_unstable_fields`. Configs: `configs/v61-full.yaml`
(v6-full plus the flags) and `configs/v61-heldout.yaml` (v6-heldout-v6 plus the flags); both set
`green_minimality`, `green_minimality_revert` and `strip_unstable_fields` on and `audit_rank` off
(zero measured gain, see below; it reorders the cards on 4 tasks, which would change the first
prompt against v6). Not run yet. No new tools; the harness only appends text to results or acts on
the host workspace. Tests: `tests/test_v61_flags.py`. With every flag off the toolbox gives the
same outputs and Unity calls as v6 (`cc22a3e`; checked on scripted run sequences).

## unity.green_minimality (+ unity.green_minimality_revert)

Evidence: v6 held-out `rr-ho-a2-smooth-pfb`. Both models fixed the real bug (prefab
`m_RunSmoothTime` 60 to 5) but left earlier C# hacks in `RedCharacter.cs`; the visible tests went
green, the pass note said "finish now", the hidden Strong suite failed (`Scenario_PlaysAsRecorded`).
In the 30 v6 held-out episodes the check would fire on about 6 (green with two or more changed
files): 3 broken in the hidden suite (FrogNano smooth-pfb, FrogNano gravity-pfb, Qwen mace-col)
and 3 clean (chest-min with both models: `Chest.cs` + `Middle_9.prefab`; FrogNano mace-col).
Time is not scarce there (episodes 35-806 s of 1800 s, a PlayMode run 17-38 s); turns are (the
first green run is often two turns before the 50-turn end).

Behaviour (`green_minimality.py`, wired in `toolbox._run_notes`):
- Originals: after the pretest (`extension.environment`, so files Unity rewrites during the first
  PlayMode run are not counted as the agent's), the bytes of the text files under `Assets/` (not
  `Assets/Tests`; `.cs .prefab .unity .asset .anim .mat .controller .shader .asmdef .json ...`),
  so Edit, Write, Bash and manage_* changes are all seen.
- When: a full run (whole mode) where every visible test passes, after an earlier full run of the
  same mode with a failing test in this episode (the pretest counts), with at least two files that
  existed at the start changed or deleted. Created files do not count and are never touched
  (`.meta` files and guids are left alone); deleted files are never probed.
- Gates: the episode deadline is set in `LeafExtension.attach()` from `max_total_time_sec` (the
  runner's value, else the task's `agent_timeout_sec`); with less than 240 s left there is no
  check (`skipped: "time"`). The probing may use `min(300, remaining - 180)` s, and each probe
  starts only with 60 s of that left (`stopped: "budget"`); each test run waits at most until
  then. Turns: `ExtendedChatClient.turns` counts model turns, the toolbox gets `max_steps - turns`
  (the turns after the current one); auto-revert needs 1, note-only 4 (`skipped: "turns"`).
- Probing, cumulative: candidates are the changed pre-existing files that still exist, C# first,
  then sorted, at most 3. For each: write the original bytes, resync (`_resync_now`: waits until
  `mcpforunity://editor/state` shows an idle Editor on two reads in a row (not compiling,
  reloading, refreshing, running tests or in play mode; the Editor may still be leaving play mode
  after the agent's run), its own `refresh_unity` (retried while the Editor answers busy /
  tests_running / timeout; a plain-text tool error is not a success), the same idle wait again,
  for a C# file a script compile that finished after the write
  (`compilation.last_compile_finished_unix_ms`; the server reports a refresh cut by a domain
  reload as a success, so the reply alone does not prove an import), then the scene reload;
  raises if any of it fails), run the whole mode (`_probe_green`). Green: the file stays
  original and the next one is tried on top of that state. Red: the agent's bytes go back at once.
  A file is never tried when it is the only remaining changed pre-existing file, so the agent's
  work is never undone entirely. Every state the probing ends in has thus been run green.
- `_probe_green`: up to 5 starts: compile errors in the console → red; "running" → `clear_stuck`
  and again; "busy" → wait 10 s and again (if the budget allows). After a green run the console is
  read again: compile errors then → red (Unity may have run stale assemblies). Test total 0 → red.
  A lost job or one still running at the stop time raises.
- Any error (resync or probe raises, or a file cannot be written back after 10 tries with backoff:
  `restore_failed`) stops the probing, every probed file gets the agent's bytes back, a final
  resync, no note.
- After the check the toolbox restores its `_sync_warning` (probe warnings do not leak into the
  agent's result) and sets `_dirty`, so the agent's next Unity tool call syncs again.
- With `green_minimality_revert` (v61 configs): the unneeded files stay restored to their original
  bytes, a final resync, `note_change("harness restored Assets/...")` for each (the ChangeLog of
  `new_failure_note` lists them under the next run) and the result gets
  `[harness] The visible tests also pass without your changes to Assets/Scripts/RedCharacter.cs, so the harness restored that file to its original content (your edits there are gone; Read it again before editing it). Do not re-apply them.`
  followed by the normal pass note ("finish now").
- Without it (note-only): every file gets the agent's bytes back, the note asks the agent to undo
  the listed files (full `Assets/...` paths; several files: "all of them undone together") and the
  pass note ends "undo the changes listed above, run the tests again, then finish".
- Later green runs (at most 2 checks per episode, same gates): revert mode compares bytes only and
  probes a restored file again (once) if it differs from its original again (the agent re-applied
  its edits). Note-only mode repeats the note once for flagged files the agent has not touched.
- Stats in the trajectory (`leaf_extension.green_minimality`): checked, checks, changed_files,
  probes, unneeded, restored, repeats, errors, skipped, stopped, restore_failed, notes.
- Cost: up to 3 extra runs of the mode plus a recompile per C# file, within 300 s, once (twice
  with a re-check) per episode.

Risks and limits: Unity rewriting a file on its own after the pretest would show up as a changed
file; a file whose edit is needed together with another one is kept (restoring one of two
interdependent edits fails compilation or tests: safe direction); revert mode removes an edit that
a hidden test needed but no visible test did (the principle is a minimal fix, so this is by
design); a flaky green probe can revert a needed file. Not covered: unneeded edits inside a file
that also holds the needed fix (same-file minimality, e.g. `coin-trig`), created files (a new
script stays), ProjectSettings changes.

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
result drop, for an Animator only (component type, or a dict's `typeName`, ending in `Animator`,
and everything under it), numbers (and number vectors, dicts or lists) with abs > 1e30, NaN or
Inf, and the six runtime-state keys at any depth. Other components are untouched: Rigidbody2D
`velocity` stays, and so do real sentinels such as `float.MaxValue` or `Infinity`.

Risk: an Animator field that really is huge (e.g. 1e31 set on purpose) is hidden from the agent; Animator
runtime fields are no longer visible (they were noise).
