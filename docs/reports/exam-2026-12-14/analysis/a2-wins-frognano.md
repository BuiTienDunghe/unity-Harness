# FrogNano-4B: six tasks A2 solved and A1 failed

Scope: tasks a1-spike-collider, a5-chest-event, a5-ground-tag, c3-coin-collider, c3-mace-cleanup and m-saw-coin.
Same model, one seed per task. Sources: `digests-compact` and `digests` (Frog-A1/A2-<task>.txt), each task's
`tests\expected.json` and `tests\fault.patch`, `episodes.json`, and the trajectory JSON (first user message for
the pretest text, Write-call arguments).

Every A1 episode ended at `max_turns` with no reasoning cut (`thinking_cutoffs: 0`). Two A2 wins also ended at
`max_turns` (ground-tag, mace-cleanup), but the fix was already on disk.

A component gets credit only if its note appears before the step where the two runs diverge, and the next action
uses that note. Five of the six A1 runs called `run_tests` at step 0, so A1 saw the same failure text and the same
F4 list that A2 got from the pretest. Pretest is therefore a candidate only where A1 never ran the tests
(m-saw-coin).

Per-run counts (from the full digests):

| task | A1 test runs / edits / failed Edits | A2 test runs / edits / failed Edits | A2 notes fired |
|---|---|---|---|
| a1-spike-collider | 1 / 0 Edit (sed + manage_prefabs) / 0 | 3 / 3 / 0 | read_outline 1, test_reminder 1 |
| a5-chest-event | 2 / 4 / 2 | 2 / 1 / 0 | read_outline 3, test_reminder 2 |
| a5-ground-tag | 1 / 5 / 2 | **0** / 4 / 0 | tool_repair 1, read_outline 1, test_reminder 1, edit_reindent 1, value_note 1 |
| c3-coin-collider | 3 / 16 / 3 | 3 / 11 / 2 | edit_reindent 3, value_note 2, read_outline 2, test_reminder 2 |
| c3-mace-cleanup | 1 / **0** / 0 | 2 / 2 / 0 | edit_reindent 2, value_note 2 |
| m-saw-coin | **0** / 0 / 0 | 2 / 2 (manage_prefabs) / 0 | read_outline 1 |

---

## 1. a1-spike-collider (A2 reward 1, exit agent, 36 steps)

**Fault.** `Middle.prefab` › `Spike Up`: the `PolygonCollider2D` component and its document were removed.
`Spike.m_Collider2D` was left pointing at the missing fileID 60026447803561488.

**A1 (50 steps).**
- Step 0, `run_tests`: "Expected: a Collider2D on Spike 'Spike Up' at (8.96, 1.92) in the block … Actual: none".
  F4 rank 1 was the prefab asset `Enemies/Spike Up.prefab`.
- Step 1 read that asset in full; it has a collider and a Rigidbody2D. Steps 2-10 built a physics hypothesis:
  OnCollisionStay2D, layers (step 7), and collision detection mode (steps 16-21).
- Step 6 read `Middle.prefab` (the fault file) whole. It came back as 20,000 characters of particle-system YAML and
  `[truncated 178774 chars]`. Step 7: "This Middle.prefab is quite large. Let me search for Spike Up within it
  specifically. But first, let me look at the layer assignments." It never came back to it.
- Step 19, `get_hierarchy`, showed `Middle/Enemy/Spike Up` (the fault object). Step 20 still went back to the
  asset's Rigidbody2D.
- Step 21 was a failed manage_prefabs call ("Target 'Rigidbody2D' not found"). The model fixed the call itself at
  step 22 and set `collisionDetectionMode` on the asset.
- Step 35, `components_to_remove Rigidbody2D`, reported success, but the component was still there (step 36).
- Step 37 ran `sed` over every prefab: `m_CollisionDetection: 0` → `1`. Wrong location and wrong hypothesis.
- Steps 43-49 searched for a `Spawn` function.
- It never grepped `Middle.prefab` for colliders and never edited `Middle.prefab`. Taxonomy: loop, wrong_location.

**A2: the decisive difference.**
- Step 0 used `get_info` (not Read) on the asset, which listed `PolygonCollider2D`. Step 1 think: "The Spike Up
  prefab shows it has a PolygonCollider2D, but the test says there's no Collider2D". It then read `Middle.prefab`.
- That same Read (step 1) returned the outline instead of a truncated dump: "[harness] Too long to read whole …
  this is an outline … 5688 MonoBehaviour (Spike) on Middle/Enemy/Spike Up".
- Steps 2-8 stayed on that object:
  - step 3, grep `Spike Up` → line 5615;
  - step 7, grep `PolygonCollider2D` → no match;
  - step 8, `get_info target Spike Up` showed `m_Collider2D` "not in this file".
- Steps 11-29 were 19 steps of fumbling: adding and removing a PolygonCollider2D, a fileID conversion error at
  step 13, and a cross-file fileID at steps 15 and 23. It finally added a BoxCollider2D and pointed `m_Collider2D`
  at it (steps 26-28). Tests passed 14/14 at step 30.
- The step-18 test_reminder was ignored; the next test run was at step 30.

**Model, harness or task.**
- The harness lever is `read_outline`. A1's step-6 truncation is the moment A1 dropped the fault file. In A2 the
  outline came back at the same decision point, and the next actions targeted that object.
- The outline was not used literally (step 2 read the wrong offset, step 3 fell back to grep). A1 had also been in
  a physics frame since step 2.
- Budget mattered: A2 needed 19 repair steps after finding the fault, so A1 could not have finished from step 19.

**Confidence: medium** that read_outline (not luck) made the difference.

---

## 2. a5-chest-event (A2 reward 1, exit agent, 20 steps)

**Fault.** The `Chest Big/Open.anim` event `functionName` was changed from `OnChestOpened` to `OnChestOpen`, so it
had no receiver.

**A1 (50 steps).**
- Step 0 saw the failure plus the console error "AnimationEvent 'OnChestOpen' … has no receiver". F4 rank 5 was the
  exact field.
- Steps 3-4 found the mismatch (`Chest Big/Open.anim:98 functionName: OnChestOpen` vs `Chest.cs:162 OnChestOpened`).
- Step 5 formed a wrong extra hypothesis: "It only sets the bool. It should also call OnChestOpened()".
- Step 8 and step 10 Edits to `Chest.Collect` failed on whitespace ("old_string was not found … different
  whitespace"). Step 13 rewrote the whole file with `Write`; the trajectory confirms it added `OnChestOpened ();`
  inside `Collect()`.
- Step 14 then made the correct anim fix, the same Edit A2 made.
- Step 31 tests: 13/14, "a chest drops the wrong number of coins … Expected: 4..5". Step 32 notes 8 coins.
  This is consistent with OnChestOpened running twice (8 = 2 × 4): once from the `Collect()` call added at step 13,
  and once from the animation event fixed at step 14.
- Steps 32-49 chased `Random.Range`, `CoinRange`, `Spec.cs` and the prefab coin counts. It never suspected or
  reverted its own `Collect` edit.
- Final: 1/4 targets.

**A2: the decisive difference.**
- Step 0 read `Chest.cs` and `Open.anim`. Step 3 made only the anim Edit.
- Steps 6-16 also set `m_RandomForceYMinimum` to -10 in 6 chest prefabs. This was unnecessary but harmless.
- Tests passed 14/14 at step 9.
- No harness note comes before step 3. The read_outlines (step 4) and test_reminders (steps 7, 16) came after the
  fix.
- edit_reindent would not have helped A1: it would have applied A1's harmful `Collect` edit sooner.

**Model, harness or task.** This is the model's reasoning. A1 made a redundant edit that caused a regression and
then failed to attribute the new failure to it. A2 simply did not make that edit. No A2 component addresses
"revert your own regression".

**Confidence: low** that a component made the difference. This looks like sampling luck.

---

## 3. a5-ground-tag (A2 reward 1, exit **max_turns**, `clean=False`, regression `BlockCoins_CollectedOnce("Start")`)

**Fault.** Twelve ground tiles in `Start.prefab` were changed from `m_TagString: Ground` to `Untagged`.
`GroundCheck` tests the "Ground" tag.

**A1 (50 steps).**
- Step 0 failure: "character did not come to rest on the Start block … not grounded".
- Steps 1-31 looked at the character, GroundCheck, positions and the scene. Steps 13 and 18 were truncated whole-file
  Reads of `Play.unity` (1.89M chars) and `RedRunner.prefab`.
- Steps 16, 32, 38, 41 and 44 used the JSON-style grep pattern `'"TagString": "Ground"'`. It can never match Unity
  YAML, so all five came back empty.
- Step 40 (`grep TagString` on Start.prefab) showed every object `Untagged`, which is the fault in view. But
  step 45 concluded "No "Ground" tag anywhere!", so it edited code instead:
  - step 33: hard-coded reset y = 2.56;
  - step 34: `m_RayDistance` 0.5 → 2.0;
  - steps 47 and 49: Edits failed on whitespace;
  - step 48: `LayerMask.GetMask (GROUND_LAYER_NAME)` → `LayerMask.defaultMask`, which caused the compile
    regression. `unity_grade.compile_errors` confirms it: "GroundCheck.cs(39,97): error CS0117: 'LayerMask' does not
    contain a definition for 'defaultMask'", plus two more like it.
- Final: every target `missing`, regressions `['<compile>']`.

**A2: the decisive difference.**
- Step 18 used the correct YAML pattern: `grep -rn "m_TagString: Ground" Assets/Prefabs/` → Middle.prefab and
  Middle_1.prefab do have Ground. Step 19: "Start.prefab doesn't have any Ground tag! That's the bug!"
- Step 42: `Edit replace_all "m_TagString: Untagged" → "m_TagString: Ground"` (27 replacements). This restores the
  12 faulted tags and also retags 15 objects that were never ground (coins, water, …).
- Harness notes along the way did not cause the divergence:
  - step 0, tool_repair ("[harness] Prefabs with a similar name: - Assets/Prefabs/RedRunner.prefab") saved one step;
  - step 29, read_outline of Start.prefab, was not used for the fix.
- **This win is dirty.**
  - Step 43: `replace_all "y: 0" → "y: 10.24"` (122 replacements) corrupted Start.prefab and was never reverted
    (steps 44-47 failed to restore it). The test_reminder at step 43 was ignored.
  - Step 31: `manage_prefabs components_to_remove BoxCollider2D` on `GrassMid (1)` stripped some of its 8
    duplicate colliders (8 → 5 listed). It was never reverted.
  - Steps 48-49: added a `GroundCheck.IsGrounded` setter and `m_GroundCheck.IsGrounded = true` on reset. The
    step-49 Edit landed only through edit_reindent ("old_string matched lines 513-517 only with different
    indentation; it was applied there"); a value_note followed.
    - The hack is effectively inert. `GroundCheck.Update` (read at step 5, lines 51-59) recomputes
      `m_IsGrounded = grounded` from the tag-checked raycasts every frame. A1's step-47 old_string confirms the
      method is `void Update ()`.
    - So grounding depends on the step-42 retag, which reverses all 12 faulted tags. edit_reindent is not credited
      here.
  - It ran **zero** tests in the episode. It passed the hidden targets at the step limit with one regression
    (taxonomy `right_place_wrong_fix`).
  - Candidate causes of the regression are the step-42 over-broad retag, the step-31 collider removal and the
    step-43 y-corruption. The digest cannot separate them.

**Model, harness or task.** This is the model's search skill: the correct grep pattern plus a comparison with peer
prefabs. A1's failure is a wrong grep pattern trusted five times. No harness component explains the step-18
divergence.

**Confidence: low** that a component made the difference. Sampling, and a lucky final state.

---

## 4. c3-coin-collider (A2 reward 1, exit agent, 45 steps)

**Fault.** `Coin.Collect` no longer runs `m_Collider2D.enabled = false`.

**A1 (50 steps).**
- Step 0 had two failures: `Coins_CollectedOnce` (2 vs 1) and `ChestCoins_CanBeCollected` (3 vs 4). F4 listed
  "Coin Rigidbody2D.prefab … duplicate BoxCollider2D attached" and empty-range `m_RandomForceY` chests.
- Steps 8-15 inspected the duplicate collider. At steps 14-15 it dismissed it ("only one is a trigger").
- Steps 16-21 added an `m_IsCollected` flag. Steps 17, 18 and 20 were failed Edits ("different whitespace" on a
  mixed-indent line); step 21 used Write.
- Step 22: 13/14, and `ChestCoins_CanBeCollected` was still failing.
- Steps 23-49 edited `m_RandomForceY` in 6 chest prefabs (ending at min -10) and read the test kit. ChestCoins still
  failed at step 30.
- Final: 15/16 targets; `ChestCoins_CanBeCollected` failed. The flag alone is close to the "hide-only" near miss.

**A2: the decisive difference.**
- The same path at first. Steps 14 and 17 were failed Edits. Step 16 (adding the field) landed via edit_reindent.
  Steps 18/20 rewrote `Collect` with Write; the trajectory shows a `Collect` body identical to A1's.
- Step 21 had the same 13/14. Steps 26-28 made the same RandomForceY change.
- **Divergence:** at steps 29-42 A2 acted on the F4 "duplicate BoxCollider2D" hint that A1 had dismissed.
  - Step 30: null-guard in `CoinRigidbody2D.Collect`, applied by edit_reindent ("old_string matched lines 23-27 only
    with different indentation; it was applied there"), plus a value_note ("CoinRigidbody2D.m_SecondCollider2D is set
    in: … Coin Rigidbody2D.prefab:204 … = {fileID: 61681886728854472}").
  - Step 39: Python deleted the second (non-trigger) BoxCollider2D and pointed its references at the trigger
    collider.
  - Step 42: removed the disable line (edit_reindent again).
- Step 43: 14/14.
- The RandomForceY edits are ruled out as the fix: A1 ended with the same min -10 and still failed. The digest does
  not show why removing the solid collider makes the chest coins collectable; the only evidence is 13/14 → 14/14.

**Model, harness or task.**
- The decisive choice was the model's: follow an F4 hint both arms saw.
- edit_reindent applied 3 Edits first time (steps 16, 30, 42). For the same kind of failure A1 spent steps 17-21.
  A2 finished at step 44 of 50, so the saved steps helped the budget. But the step-30/42 code edits were not needed
  for the logic: after step 39, `m_SecondCollider2D` pointed at the trigger collider.

**Confidence: low** that a component made the difference. Mostly sampling; edit_reindent was a budget helper.

---

## 5. c3-mace-cleanup (A2 reward 1, exit **max_turns**, `clean=True`)

**Fault.** `Mace.OnDestroy` no longer unsubscribes `GameManager.OnReset -= Reset`.

**A1 (50 steps).**
- Step 0: "MissingReferenceException : The object of type 'Animator' has been destroyed … Your script should either
  check if it is null … at RedRunner.Enemies.Mace.Reset … Mace.cs:45". F4 rank 3 was "Mace.cs:38 Mace.OnDestroy (in
  failing stack trace)", the exact fault.
- Step 5 even noted that Mace subscribes to OnReset without unsubscribing.
- Steps 6-37 traced how Mace is spawned and destroyed, the scene, DontDestroyOnLoad, and `m_OnCharacterDead`.
- Step 38 proposed a null check. Step 39 talked itself out of it ("none of them check for null … Unity must
  guarantee").
- Steps 40-49 searched for `GameManager.Reset` callers.
- **Zero edits in 50 steps** (taxonomy `no_edits`, longest no-edit streak 50). Nothing in A1 reacts to a run with
  no edits.

**A2: the decisive difference.**
- Step 17 committed to a null-guard in `Mace.Reset`. `expected.json` records that this alternative passes: "guarding
  the animator call also removes the errors". The Edit's indentation was wrong (`\t` vs `\t\t`) and landed only via
  edit_reindent: "old_string matched lines 43-47 only with different indentation; it was applied there, with
  new_string indented the same way."
- Step 23 guarded `Kill` the same way (edit_reindent again).
- Step 24: 14/14.
- Steps 25-49 kept exploring console NullReferenceExceptions without breaking anything, and the run hit
  `max_turns`.
- No test_reminder or fixation note fired. The value notes came after the edit.

**Model, harness or task.**
- The divergence is the model's commitment to an edit (A2 step 17 vs A1 never). edit_reindent made A2's first edit
  land at once.
- Without it, the A1 pattern elsewhere (chest-event steps 8-13, coin-collider steps 17-21) is 2-3 failed retries and
  then a Write, about 4-5 steps. A2 had 33 steps left, so it would probably still have succeeded.

**Confidence: low** that a component made the difference. edit_reindent was enabling, not decisive.

---

## 6. m-saw-coin (A2 reward 1, exit agent, 24 steps)

**Fault.** `Middle_8.prefab` had two faults:
- `Saw Semicircular Right (3)`: `PolygonCollider2D.m_Enabled` 1 → 0.
- `Coin (39)`: `m_UseOnTriggerEnter2D` 1 → 0.

**A1 (50 steps).**
- **Never called `run_tests`** in the episode, so it never saw a failing test or the F4 list.
- Step 0: `find_gameobjects` for saw and coin in the open scene (none; blocks are spawned at runtime).
- Step 1: Read `Play.unity`, `[truncated 1893051 chars]`.
- Steps 2-34 and 40-46 grepped the scene for saw, coin, Coin script GUIDs and Rigidbody2D. All empty or irrelevant.
- Steps 35-37 looked at Middle_10, the wrong block. Steps 38-39 and 47-49 looked at layers and Coin.prefab.
- It never touched Middle_8 (agent_localization all false). Taxonomy: loop, no_edits.

**A2: the decisive difference.**
- **The pretest.** The first user message contained: "Before your first turn, run_tests was called once … Expected:
  coins = 5 after touching Coin 'Coin (39)' … in the block of Middle_8 … Expected: dead after touching Saw 'Saw
  Semicircular Right (3)' … in the block of Middle_8". F4 rank 1 was "Middle_8.prefab > GameObject 'Coin (39)' >
  MonoBehaviour:Coin.m_UseOnTriggerEnter2D = 0 (… unique outlier (0) among 72 live instances)". Rank 2 was
  "… 'Saw Semicircular Right (3)' > PolygonCollider2D.m_Enabled = 0 (… unique outlier (0) among 69 live instances)".
- Step 0 went straight to `Middle_8.prefab`. Steps 2-3 ran `get_info` on both objects. Steps 4-5 fixed both with
  `modify_contents`. Step 16: 14/14.

**Model, harness or task.** This is a harness information gap in A1. The tool to get the localization existed, but
the model never called it, and A1 has no pretest or test_reminder. Two-fault task (family M): without the test
naming the block, the scene search could not succeed, because the objects are not in the open scene.

**Confidence: high** that the pretest made the difference.

---

## Tally of decisive components

| task | A1 failure mode | decisive A2 factor | confidence |
|---|---|---|---|
| a1-spike-collider | wrong frame (physics); fault-file Read truncated at step 6; never searched or edited Middle.prefab | read_outline (step 1) | medium |
| a5-chest-event | self-inflicted regression (extra `OnChestOpened()` call, step 13), never reverted | none; A2 did not make the extra edit | low (luck) |
| a5-ground-tag | wrong grep pattern ×5 → "no Ground tag anywhere" → code edits → compile error | none; correct grep at step 18 (dirty win, 0 tests, regression) | low (luck) |
| c3-coin-collider | dismissed the duplicate-collider hint; flag-only fix stuck at 15/16 | none; model acted on the F4 hint (edit_reindent saved steps) | low |
| c3-mace-cleanup | analysis paralysis, 0 edits in 50 steps | none decisive; model committed at step 17 (edit_reindent made it land) | low |
| m-saw-coin | never ran tests; searched the open scene | pretest (turn 0) | high |

Counts:
- **pretest 1** (m-saw-coin).
- **read_outline 1** (a1-spike-collider).
- **edit_reindent: enabling in 2** (mace-cleanup, coin-collider), **decisive in 0**. In ground-tag it applied an edit
  that has no effect (step 49).
- **no decisive component 4** (chest-event, ground-tag, coin-collider, mace-cleanup).
- value_notes, tool_repair, fixation_note and test_reminder: decisive in 0.
  - test_reminder: in chest-event a test run followed within 2 steps (steps 7→9 and 16→18), but the fix was already
    in at step 3. In coin-collider, step 17→21 came 4 steps later. Spike step 18, coin step 28 and ground-tag step
    43 were followed by more edits, and ground-tag never ran tests.
  - tool_repair fired once (ground-tag step 0) and saved one step.
  - fixation_note never fired.
- Rescue loop control: never triggered (0 cuts in all 12 episodes).

Caveats:
- One seed per task. In four of six, the A2 win depends on a different model choice at a point where both arms had
  the same information.
- The arm difference on this set is about 2 tasks with a mechanism (pretest, outline) plus about 4 of sampling
  variance. That variance is in A2's favour here; it can go the other way on other tasks.
- ground-tag counts as reward 1 but is `clean=False`, with a corrupted Start.prefab.
