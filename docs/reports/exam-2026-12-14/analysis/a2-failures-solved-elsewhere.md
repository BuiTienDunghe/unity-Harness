# A2 failures that another arm or model solved (7 pairs)

Sources: `digests-compact\*.txt` (step numbers below), the full observations in the raw trajectories
(for the pretest text and for harness notes that the compact digests clip), task `tests\expected.json`,
`fault.patch` and `gold.patch`, `episodes.json`, `task-matrix.md`, and the clean project
`games\redrunner\Assets` (to check whether an F4 "anomaly" also holds in the unmodified game).
One seed per episode, so any single pair can be luck.

Terms: **F4** = the localization list ("Likely locations…") appended to every run_tests result. A1 has it
too. **Pretest** = the A2-only run_tests before turn 1, so in A2 the F4 list is the first thing the model reads.

## Overview

| # | Failed run vs solver | Fault (one line) | Why the A2 run failed | Did an A2 part hurt? | Root cause |
|---|---|---|---|---|---|
| 1 | Qwen-A2 vs Frog-A2 a5-ground-tag | 12 ground objects in Start.prefab retagged Ground→Untagged | Right place, incomplete fix (1 of 12 objects), then a destructive extra edit and a misread regression; budget | No (the F4 false positive is shared with A1) | F4 false positive + model; the Frog solve was partly luck |
| 2 | Qwen-A2 vs **Qwen-A1** c3-reset-event | `GameManager.Reset()` no longer raises `OnReset` | Saw "OnReset is never raised" at step 14, explored until step 48, then a near-miss edit, never tested | No; seed noise | Model (did not commit) + weak F4 on a code deletion |
| 3 | Qwen-A2 vs Frog-A2 c3-score-event | `GameManager.Update` no longer raises `OnScoreChanged` | Wrong-location edit (step 27), failure unchanged, then drift; budget | Minor: a falsely triggered value_note drew steps 41-46 | Model reasoning + weak F4 |
| 4 | Qwen-A2 vs Frog-A2 m-chest-water | Chest `m_CoinRigidbody2D` nulled + Water (28) collider `m_IsTrigger` 1→0 | Chest: wrong Unity model of the reference and a tool-format failure; water: never inspected Water (28); budget | No; tool_repair stayed silent on 7 failed manage_* calls | Model (Unity knowledge) + harness gap in tool recovery |
| 5 | Frog-A2 vs **Frog-A1** a4-chest-trigger | Middle_6 chest collider `m_IsTrigger` 1→0 | Applied the gold fix (step 18) plus a wrong code edit (step 17), giving 9 coins; never suspected its own edit | No; seed noise | Model (AnimationEvent caller unknown) + harness gap (hidden callers, regression attribution) |
| 6 | Frog-A2 vs Qwen-A2 c3-water-die | `Water.Kill` no longer calls `target.Die()` | Read Water.cs but missed the missing call; no edits; budget | F4 false positive followed (shared with A1) | Model capability (Frog-A1 fails the same way) |
| 7 | Frog-A2 vs **Frog-A1** c4-chest-ignore | `IgnoreAndEnableCollision` waits 3f instead of 0.3f | Anchored on F4 false positive "RandomForceY 10/10" from step 0, edited 6 prefabs, never touched 3f, never tested | Plausible, one trajectory: pretest timing × F4 false positive (anchoring) | F4 false positive amplified by pretest + model |

Base rate for perspective (task-matrix.md): A2 solves where A1 fails in 13 task-model cells (Qwen 7, Frog 6);
A1 solves where A2 fails in 3 (pairs 2, 5, 7).

Rescue loop control:
- Thinking cutoffs are 0 in all seven failed runs.
- The loop detector committed in only one of them: pair 4, 6 times (`leaf_extension.loop_control.commits`,
  turns 30/32/35/48/49/50 = steps 29/31/34/47/48/49; reasons duplicate_paragraph ×5, backtrack_spiral ×1).
- Two other runs carry taxonomy `loop` (pairs 3 and 5), but the detector stayed silent there. Their repetition
  is in actions (re-reads, repeated greps), not in reasoning paragraphs.

A2 does not delay the first edit attempt overall. The paired median first-edit-attempt step is 4 steps earlier
for Qwen (A2 later in 10/25 tasks) and 1 step earlier for Frog (later in 9/27). The metric counts attempts,
including failed manage_* calls, and A1 usually spends step 0 on run_tests.

---

## Pair 1: a5-ground-tag (Qwen-A2 failed, Frog-A2 solved)

1. **Fault and fix.** `m_TagString: Ground` → `Untagged` on 12 grass/dirt objects in `Start.prefab`. GroundCheck
   raycasts need the tag "Ground", so the runner is never grounded. Fix: retag all 12 as Ground.
2. **Divergence.** Both runs found the tag mismatch: Qwen at steps 22-23 (Middle's GrassMid (2) has tag Ground,
   Start's GrassMid (1) has Untagged), Frog at step 18 (`grep -rn "m_TagString: Ground"` shows Middle* tagged and
   Start not). Frog then retagged every object in the file (`replace_all`, 27 replacements, step 42), which
   covers all 12. Qwen retagged only GrassMid (1) (step 26), the single object the F4 list named, which is the
   listed "one-ground" near-miss.
   Frog's solve is not clean. It also ran `replace_all "y: 0"→"y: 10.24"` (122 replacements, step 43), hacked
   `GroundCheck.IsGrounded` (steps 48-49), never ran tests, ended on max_turns with one regression.
   Attributing its pass to the bulk retag is an inference, since three untested changes landed. The IsGrounded
   setter cannot be the cause: `GroundCheck.Update` (line 59) overwrites `m_IsGrounded` every frame.
3. **Why Qwen failed.** Right place, incomplete fix, then a harmful extra fix. Steps 27-46 pursued the F4 tag
   "duplicate BoxCollider2D attached" (pretest item 1). The edit at step 28 failed because the model pasted
   Read line numbers into old_string. Python rewrites at steps 35-44 deleted 5 BoxCollider2D documents but left
   their `- component:` references, giving 0/14 tests with a NullReferenceException at step 47. Step 48 read that
   as progress ("ground detection is working now"). It did not run tests between the tag edit (26) and step 47,
   and the test reminder at step 28 was ignored.
4. **A2 parts.** The red herring is F4, not A2. Qwen-A1 also removed the "duplicate" colliders on this task
   (its step 24), and Frog-A1 cited them (its step 6). The six colliders on GrassMid (1) are original: fault.patch changes
   only tags. edit_reindent (step 26) helped.
5. **Root cause.** Harness, F4: a false-positive anomaly, and it named only 1 of the 12 faulty objects. Model: no
   test after the real fix, misread a regression. Sampling decided the outcome: Frog's blanket replace.
6. **Harness changes.**
   - (a) After a field edit on one object, add a sibling note: "11 more objects in Start.prefab with the same
     layer and components still have m_TagString: Untagged; the matching objects in Middle*.prefab have Ground."
     Confidence medium.
   - (b) When a test run drops below the previous pass count (7/14 → 0/14), list the edits made since the last
     run and say the new failures came from them. Confidence medium.
   - (c) After a Bash/Write rewrite of a Unity YAML file, run an integrity check for dangling `fileID`
     references. Confidence high that it catches this case.

## Pair 2: c3-reset-event (Qwen-A2 failed, Qwen-A1 solved; the old harness won)

1. **Fault and fix.** `GameManager.Reset()` lost `if (OnReset != null) OnReset();`, so the runner stays dead after
   restart. Fix: raise `OnReset` again (or `OnReset?.Invoke()`).
2. **Divergence.** Both runs first chose the near-miss `RespawnMainCharacter()` inside `Reset()` (A1 step 9,
   A2 step 48).
   - A1 found EndScreen.cs fast (Glob `*Screen*.cs`, steps 6-8) and edited at step 9. It lost steps 9-22 to
     whitespace edit failures, which A2's edit_reindent would remove. It ran tests at step 23, and the new
     failure ("does not go back to the start, expected x = 7.24, actual 1.28") sent it to Spec/tests
     (steps 24-32). At step 33 it switched to `OnReset()`: 14/14 at step 38.
   - A2 had the key fact at step 14 ("The OnReset event is only set to null… It's not fired anywhere"). It then
     hunted an existing invoker for 32 steps (grep at 15/24/25/27/28, scene YAML and buttons at 29-46). It made
     its first edit at step 48 (the same near-miss) and never tested.
3. **Why it failed.** 50-step budget and analysis paralysis (no-edit streak 48), ending on a near-miss fix.
4. **A2 parts.** Nothing in A2 hurt. The only notes were one read_outline (step 20, a 2-step detour). The
   pretest has the same failure text as A1's own step-0 test and a near-identical F4 list: items 4-5 differ,
   all of them run-speed fields. A2 had an edge A1 lacked (edit_reindent). Same model, same
   information, so this is sampling noise. What separated the runs was A1's early edit plus test feedback; the
   changed failure message carried the information.
5. **Root cause.** Model: read "subscribed but never raised" as a puzzle, not as the bug. Harness gap: F4 top-5
   was useless (EmitRunParticle and run-speed fields matched on "run" from "Restart_RestoresRun";
   harness file_hit@5 False), and nothing reacts to a long no-edit streak.
6. **Harness changes.**
   - (a) Stall note after ~15 steps without an edit: "N steps without an edit, K left: make the smallest edit
     consistent with what you found and run_tests; the failure message changes when you are close." Confidence
     medium.
   - (b) F4 code heuristic "event declared and subscribed by N handlers but never raised", which would rank
     `GameManager.OnReset` first. Confidence medium-high for this fault class.

## Pair 3: c3-score-event (Qwen-A2 failed, Frog-A2 solved)

1. **Fault and fix.** `GameManager.Update` sets `m_Score` but no longer raises `OnScoreChanged`. The test reads
   the score through that event. Fix: re-add `OnScoreChanged(m_Score, m_HighScore, m_LastScore)` after the
   update.
2. **Divergence.** Frog read the fixture (step 13) and saw that the test's `Score` is set only in its
   `OnScoreChanged` handler. Its grep showed the event raised only in `DeathCrt` (step 14), and it fixed at step
   26 (14/14 at step 30). Qwen saw the same evidence: fixture at step 7 and the handler lines at step 30, the
   same grep at step 33. At step 34 it even wrote "OnScoreChanged is only fired in DeathCrt… but the test is
   passing (not dying)", yet it did not draw the conclusion. It had already made a wrong edit at step 27
   (dropping the `m_StartScoreX` guard). The failure was unchanged at step 28, and steps 29-49 drifted to
   `m_GameRunning`, the start position and scene references.
3. **Why it failed.** Wrong location, then failure to conclude from correct evidence; budget.
4. **A2 parts.** One traceable cost. The value_note at step 27 fired on a method-body edit (no initializer
   changed) and listed "GameManager.m_MainCharacter is set in Assets/Scenes/Play.unity:51725 = {fileID: 292}".
   Steps 41-46 chase exactly that (grep m_MainCharacter, fileID 292, script guid). It came after the run had
   already stalled (steps 28-34), so it was a distraction, not the cause.
5. **Root cause.** Model reasoning, largely sampling: Frog-A2 solved it with the same pretest, and Qwen-A0
   (no F4, no notes) also solved it. Harness gaps: F4 top-5 was noise (ExampleSaveCustom, UI text colours; harness file_hit@5 False),
   and value_notes misfire.
6. **Harness changes.**
   - (a) In F4, trace the test observable: the failure says "score", the fixture's `Score` is assigned in a
     handler of `GameManager.OnScoreChanged`, so list that event's raise sites (`GameManager.cs:161 DeathCrt`
     only). Confidence medium.
   - (b) When a failure is identical before and after an edit, add: "Your edit did not change this failure
     (Actual still 0); the value the test reads is unaffected. Consider reverting." Confidence low-medium.
   - (c) Fire value_notes only when a serialized initializer actually changed. Confidence high that it removes
     the distraction, low that it would have solved the task.

## Pair 4: m-chest-water (Qwen-A2 failed, Frog-A2 solved)

1. **Fault and fix.** In Middle_14.prefab, `Chest Big (2)` has `Chest.m_CoinRigidbody2D` set to `{fileID: 0}`
   (should reference `Coin Rigidbody2D.prefab`), and the BoxCollider2D on `Water (28)` has `m_IsTrigger` 0
   (should be 1). Fix both values.
2. **Divergence.**
   - Chest: Frog looked for an asset of the needed type (steps 13-17, found
     `Assets/Prefabs/Collectables/Coin Rigidbody2D.prefab`) and set the field to that path (step 22). Qwen read
     the null as a missing component. It tried to add Rigidbody2D/CoinRigidbody2D to the chest (steps 1, 6,
     10, 16, 20) and succeeded at step 24, which made the chest count as a coin ("coin=1" at step 47). It passed
     fileIDs and "X on Y" strings (steps 16, 20, 26, 27: "Failed to convert value… to type 'CoinRigidbody2D'"),
     then hacked `Chest.cs` with `?? GetComponent` (step 31).
   - Water: Frog inspected `Water (28)` in Middle_14, the object the failure names (step 5), and saw
     `m_IsTrigger 0` vs `OnTriggerEnter2D` (step 6). Qwen never inspected Water (28). It looked at Water.cs
     (step 0), the scene (steps 36-46: find_gameobjects cannot see prefab-only objects) and the base
     Water.prefab (step 39, trigger 1).
3. **Why it failed.** Water: never found the location. Chest: wrong fix plus a tool-format failure. It tested
   only at step 47.
4. **A2 parts.** None hurt. Two observations:
   - The value_note at step 31 did list the gold value. Raw observation: "Middle_6.prefab:8110 Chest Big
     (Chest) = {fileID: 114112487321861638, guid: 9d671a82…}", the same for Middle_9. The model ignored it and
     moved to Water at step 32. So for the chest the harness gave the answer late (step 31 of 50, as a guid),
     and the model did not use it.
   - tool_repair never fired (tool_repairs = 0) on 7 failed manage_components/manage_prefabs calls
     (steps 1, 6, 10, 16, 20, 26, 27), and fixation_note did not fire on the four identical conversion
     failures. That is a coverage gap.
   - This is the only failed run where the loop detector committed: 6 times (steps 29, 31, 34, 47, 48, 49),
     after 13-15k-character repetitive reasoning at steps 27-28. The committed actions were reads, the Chest.cs
     hack (step 31) and the first test run (step 47). It turned loops into actions but could not rescue a run
     that never looked at Water (28). There is no sign that it hurt.
5. **Root cause.** Model (Unity knowledge: an object reference to a prefab asset, prefab vs scene) plus a harness
   recovery gap.
6. **Harness changes.**
   - (a) tool_repair on "Failed to convert value for <reference field> of type T": list assets whose root has a
     T component (`Coin Rigidbody2D.prefab`), the value the same field holds in sibling instances, and the
     accepted format (asset path). Confidence high.
   - (b) F4 anomaly "a script handling only OnTriggerEnter2D on an object whose Collider2D has m_IsTrigger 0",
     the counterpart of the existing chest conflict check, plus ranking the object named in the failure
     message (`Water (28)`) first. Confidence medium-high.
   - (c) When find_gameobjects finds nothing in the scene but the name exists in a prefab, say so and point to
     manage_prefabs. Confidence medium.

## Pair 5: a4-chest-trigger (Frog-A2 failed, Frog-A1 solved; the old harness won)

1. **Fault and fix.** In Middle_6.prefab, the BoxCollider2D on `Chest Big` has `m_IsTrigger` 1→0. Fix: set it
   back to 1. The accepted alternative keeps the solid collider and uses the collision path in code.
2. **Divergence.** Both runs saw the same F4 list (A1 at step 0, A2 in the pretest). Item 2 was
   "m_UseOnTriggerEnter2D=1 conflicts with Collider2D.m_IsTrigger=0".
   - A1 acted on it with the alternative code fix (step 6) and tested immediately: 14/14 at step 7.
   - A2 had the right fix in mind at step 4 and applied it at step 18. At step 17 it also added
     `OnChestOpened()` to `Chest.Collect()`, because grep found no C# caller (steps 6-8, 14; step 15: "never
     called anywhere! This is clearly a bug"). `OnChestOpened` is called by an AnimationEvent in
     `Animations/Chest Big/Open.anim`, so the chest now drops coins twice: "Expected 4..5, Actual 9" at
     step 28. The final regressions, `BlockChest_DropsCoins("Middle_14")` and `("Middle_9")`, confirm that
     the global Chest.cs edit, not the Middle_6 prefab edit, caused the double drop. Steps 29-49 investigated
     Spec, prefabs and validate_script but never suspected its own Chest.cs edit.
3. **Why it failed.** Right place with an extra wrong fix (a regression the model created), 7 edit calls
   before the first test (steps 17-21, 23, 25; the reminder at step 18 was ignored), and no attribution of the
   new failure.
4. **A2 parts.** Nothing in A2 drove the bad edit. The pretest content is identical to A1's step-0 output.
   tool_repair at steps 22/24 helped. The RandomForceY edits (steps 18-25, an F4 false positive) cost steps but
   not correctness: Frog-A1 made the same six edits and passed clean. This is seed noise, with one shared
   harness gap: F4 already detects AnimationEvent callers (the c3-reset-event pretest says "AnimationEvent calls
   EmitRunParticle") but the OnChestOpened entry (item 5) carried no such note.
5. **Root cause.** Model (Unity knowledge: animation events), sampling, and a harness gap (hidden callers, no
   regression attribution).
6. **Harness changes.**
   - (a) Hidden-caller note: when a grep for a C# method finds only its declaration, add "[harness]
     OnChestOpened is also called from assets: Animations/Chest Big/Open.anim (AnimationEvent)…". Do the same
     for UnityEvent persistent calls. Confidence high for this pair.
   - (b) Failure diff between consecutive test runs, plus the edits made since ("Chest.cs Collect():
     +OnChestOpened(); Middle_6 m_IsTrigger 0→1; 6 RandomForceY edits"), with a prompt to revert edits that are
     not needed. Confidence medium.

## Pair 6: c3-water-die (Frog-A2 failed, Qwen-A2 solved)

1. **Fault and fix.** `Water.Kill` lost `target.Die();`. Fix: re-add it (`Die(false)` is equivalent).
2. **Divergence.** Qwen read `Mace.Kill` first (step 3, prompted by F4 item 5 "Mace.Kill"), then Water.cs
   (step 5). The comparison showed at step 6 that `Water.Kill` has no `Die()`; it edited at step 25 (14/14 at
   step 26). Frog read Water.cs (step 4) and Mace.cs (step 7), but at step 8 concluded "Water uses
   OnTriggerEnter2D and also calls Kill directly. So Water should be killing the character" without looking
   inside Kill. In the same step it followed F4 item 1 ("The hint mentions 'duplicate BoxCollider2D
   attached'", steps 8-11), then decoded the layer collision matrix (steps 14-49). It made no edits.
3. **Why it failed.** It looked at the location but did not recognise the missing statement; no edits; budget.
4. **A2 parts.** The pretest F4 false positive gave Frog a path to follow, but this is not an arm effect:
   Frog-A1 fails the same way (no edits; reads Water.cs and accepts "calls Kill(character)"). Qwen solves it in
   A0, A1 and A2, and the same pretest helped Qwen through item 5.
5. **Root cause.** Model capability (Frog).
   Inference, flagged as such: F4 lists Water.Kill in the m-chest-water pretest ("matches failure terms (die,
   water)") but not here (harness file_hit@5 False). The deleted `Die()` call was probably the matching term.
6. **Harness change.** F4 sibling-override check: overrides of `Enemy.Kill` in Mace/Saw/Spike call
   `target.Die(...)` and `Water.Kill` does not, so flag it. Also rank scripts on the object type named in the
   failure ("Water") first. Confidence medium.

## Pair 7: c4-chest-ignore (Frog-A2 failed, Frog-A1 solved; the old harness won)

1. **Fault and fix.** `Chest.IgnoreAndEnableCollision` waits `3f` instead of `0.3f`. Fix: `0.3f`.
2. **Divergence.**
   - A1 explored code first: it saw the 3f coroutine at steps 2 and 7 and ran tests only at step 13, where it
     got the same F4 list headed by "inverted/empty range (m_RandomForceYMinimum=10, m_RandomForceYMaximum=10)".
     At step 36 it dismissed that ("same value… shouldn't cause delay") and edited 3f→0.3f at step 37
     (14/14 at step 38).
   - A2 read that same F4 list before turn 1. Its step-0 reasoning already cites "Maximum = 10 which seems to
     have an inverted/empty range", although its step-0 Read showed `WaitForSeconds (3f)` at line 180. At step
     23 it decided "There it is! m_RandomForceYMinimum: 10… That's the issue!". Steps 31-49 edited RandomForceY
     in 6 prefabs; it never touched 3f and never ran tests (the reminder at step 38 was ignored).
3. **Why it failed.** Wrong location (anchored on a false positive); no test run; budget.
4. **A2 parts.** This is the one pair where the pretest plausibly cost the solve. The F4 anomaly is false:
   min = max = 10 is the original value in every chest of the clean project. The pretest only changes when the
   model sees it: before reading any code (A2) versus after it had seen the coroutine (A1 step 13).
   - For a real cost: the explicit step-0 and step-23 quotes, and A1's dismissal of the same hint at step 36.
   - Against: one seed. Frog-A1 also doubted for 37 steps. Qwen-A2 solved this task at step 2 with an
     identical pretest (checked: the same 5 F4 items, RandomForceY first). Across all episodes, edits of
     m_RandomForceYMinimum to -10 appear in Frog 7 (A2) vs 6 (A1) and Qwen 4 vs 1, so the counts give no
     support to a Frog-specific pretest effect.

   Verdict: plausible anchoring, resting on this one trajectory (step-0 and step-23 quotes vs A1's dismissal at
   step 36). It is not a demonstrated systematic A2 defect.
5. **Root cause.** Harness (the F4 false positive, amplified by the pretest's position) plus the model.
6. **Harness changes.**
   - (a) Demote an F4 anomaly whose value holds for every instance of that component in the project (6/6 chest
     components have 10/10; GrassMid-like multi-collider objects recur), or word it as "unusual but shared by
     all N chests". Confidence high that it removes this red herring, medium that it flips the pair.
   - (b) In the pretest, label the list "unverified candidates" and put the failing test's own text first.
     Confidence low.

---

## Does any A2 component show a real cost?

- **Base rate.** A2 still wins 13 task-model cells against A1's 3. Pairs 2 and 5 look like seed noise.
- **Pretest.** One plausible cost (pair 7, anchoring on an F4 false positive; one trajectory), with
  counter-evidence (Qwen-A2 solved the same task with an identical pretest). In pairs 2 and 5 the A1 solver ran
  tests at step 0, so the pretest changed nothing.
- **value_notes.** A real but small misfire. In pair 3 it fired on a method-body edit and steps 41-46 chased its
  content. In pair 4 it carried the gold value (step 31), which the model ignored.
- **tool_repair.** A gap, not a cost: silent on 7 failed manage_* calls in pair 4.
- **edit_reindent, read_outline, test_reminder.** No harm seen. The test_reminder fired in 4 of the failing runs
  (pair 1 step 28, pair 4 step 31, pair 5 step 18, pair 7 step 38) and was ignored every time.
- **Rescue loop control.** No cuts. The loop detector committed 6 times in pair 4 only, with no visible harm
  or rescue. It stayed silent in pairs 3 and 5, whose taxonomy says `loop`: action-level repetition is not
  detected.
- **fixation_note.** Never fired, not even on pair 4's four identical failed conversions.

The F4 false positives ("duplicate BoxCollider2D attached", "inverted/empty range 10/10") belong to F4, which
A1 has too. Runs acted on them in pairs 1, 4, 5, 6 and 7, and the result was fatal in 1 and 7. Over all
digests, 21 episodes edited RandomForceY (15 still solved): the false positive mostly costs steps, sometimes
the solve.

## Recurring root causes

1. **F4 false-positive anomalies**, seen first in the A2 pretest (pairs 1, 5, 6, 7; pair 4 minor).
2. **Weak F4 localization on code-deletion faults.** Harness file_hit@5 is False for reset-event, score-event and
   water-die (pairs 2, 3, 6): the list matches failure words ("run", "score", "die"), not code paths.
3. **No test after edits, batched edits, and regressions not attributed or reverted** (pairs 1, 4, 5, 7). The
   test reminder alone does not change behaviour.
4. **Long no-edit exploration that exhausts the 50-step budget** (pair 2: 48 steps; pair 6: 50).
5. **Unity knowledge gaps:** AnimationEvent callers (pair 5), prefab-asset references (pair 4), prefab-only
   objects searched in the scene (pairs 4 and 6).

## Harness changes, ranked (notes, observations, recovery and loop control only)

1. Demote F4 anomalies that hold for every instance of their type. Confidence high (pairs 1, 7; helps 5, 6).
2. Hidden-caller note for AnimationEvent and UnityEvent targets after a C# grep finds no caller. Confidence high
   (pair 5).
3. tool_repair for reference-field conversion errors: candidate assets of type T, sibling values, value format.
   Also make tool_repair fire on all manage_* target and convert errors. Confidence high (pair 4).
4. Failure diff between consecutive test runs, plus the edits made since and a prompt to revert. Confidence
   medium (pairs 1, 5; pair 3 for unchanged failures).
5. No-edit stall note with steps left. Confidence medium (pairs 2, 6).
6. F4 code heuristics: "event subscribed but never raised", "raise sites of the event the test fixture
   observes", "override missing a call that all sibling overrides make". Confidence medium (pairs 2, 3, 6).
7. Sibling-value note after a prefab field edit ("N matching objects still have the old value"). Confidence
   medium (pair 1).
8. Integrity check (dangling fileIDs) after a raw YAML rewrite by Bash/Write. Confidence high for detection
   (pair 1).
9. Fire value_notes only when a serialized initializer actually changed. Confidence high that it removes noise
   (pair 3).
