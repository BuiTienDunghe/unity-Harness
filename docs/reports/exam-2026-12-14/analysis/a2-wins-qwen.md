# Why A2 solved seven tasks that A1 failed (Qwen3.5-4B, one seed)

Tasks: c4-chest-ignore, a5-chest-event, a4-saw-inactive, a1-coin-extra-collider,
a1-spike-collider, m-saw-coin, c3-terrain-reset.

Sources and conventions
- Step numbers are the digest step numbers (`digests-compact\Qwen-A1|A2-<task>.txt`).
- The pretest result is **not in the digests**. It is appended to the instruction, so the quotes
  below come from `messages[1]` of each A2 trajectory
  (`ex\q-a2\rescue\qwen3.5-4b\F4\trajectories\rr-test-<task>\trajectory_seed-0.json`).
- Rescue/loop-control events come from `leaf_extension.loop_control` of the same trajectories
  (its `turn` = digest step + 1). The `thinking_cutoffs` counter in `episodes.json` is 0 for all
  14 episodes, including the four A1 runs that ended on a ~32-36k-char reasoning cut and the A2 run
  with five rescued cuts, so that counter does not count these events.
- The F4 "Likely locations" list is the same in both arms (A1 gets it after its own run_tests).

## Summary

Cause class of the A1 failure: M = model (reasoning, Unity/C# knowledge, anchoring),
H = harness did not give it (information, tool help, recovery), T = task/budget.

| Task | A1 failure mode | Cause class | Decisive in A2 | Conf. |
|---|---|---|---|---|
| c4-chest-ignore | wrong location (coin particle duration), saw the real line at step 3 and dismissed it; reasoning cut step 43 | M (dismissed the right line), H minor (test result late) | pretest put Chest.cs in front of it before it formed a hypothesis; edit_reindent applied the fix | low-medium |
| a5-chest-event | never saw the real error; wrong place (Chest.cs code), wrong fix broke compile; reasoning cut step 38 | H (error string only in a test run, never fetched), then M | pretest showed the exact console error + F4 pointed at Open.anim | high |
| a4-saw-inactive | never ran tests; misread "missing" as a Generation Settings list problem; 50 steps, 0 edits | H (no test result) + T (ambiguous report) | pretest named the object and block; F4 #3 = `m_IsActive = 0` | high |
| a1-coin-extra-collider | wrong location (Coin Rigidbody2D prefab), toggled m_IsTrigger, broke compile; 50 steps | M (ignored F4 #1 at step 18) + T (50-step budget) | rescue loop control kept the run alive through 5 looping turns (steps 28-33); fix itself is a code-guard workaround with a hidden regression | low-medium |
| a1-spike-collider | blind code edit to Spike.cs before any test (wrong location), then blamed its own edit; reasoning cut step 22 | H (test result only after the edit) + M (anchoring) | pretest gave "no Collider2D on Spike 'Spike Up'" + Middle.prefab before the first edit | medium-high |
| m-saw-coin | never ran tests; layer hypothesis on generic prefabs; out of 50 steps | H (no test result; F4 would have fine-hit both faults) | pretest F4 #1 and #2 were exactly the two faults | high |
| c3-terrain-reset | reasoning loop (m_StartScoreX) cut at step 11, no edit | M (degenerate reasoning); H (no recovery from the cut) | no decisive component: A2 simply did not loop; edit_reindent applied the 18-line fix | low (luck) |

## Per task

### 1. c4-chest-ignore (code, medium)
1. Fault: `Chest.IgnoreAndEnableCollision` waits `WaitForSeconds (3f)` instead of `0.3f`
   (Chest.cs:180), so chest coins ignore the runner for 3 s.
2. A1: Globbed all .cs (step 0), read Coin.cs first (step 1) and formed a particle-duration
   hypothesis (step 2). It read Chest.cs at step 2 and at step 3 wrote "This coroutine ignores
   collision for 3 seconds (line 180 ...)" then "But this is about collision, not about pickup
   timing." Then wrong location: `lengthInSec` 1 -> 0.3 in Coin.prefab (four whitespace-failed
   Edits, steps 10-15, applied at 16), Coin Rigidbody2D (18) and three chest prefabs (36-38).
   First test only at step 19; F4 top-3 were the false-positive `m_RandomForceY 10..10 "inverted/
   empty range"` leads, which it chased in steps 29-43. Exit: reasoning cut at step 43
   (33,626 chars, no tool call). Model reasoning/Unity-knowledge failure plus anchoring.
3. A2: pretest quote: "ChestCoins_CanBeCollected: Violated: a coin dropped by a chest cannot be
   collected ... 4. Assets/Scripts/RedRunner/Collectables/Chest.cs:162 Chest.OnChestOpened".
   Step 0 reads Chest.cs first; step 1 "Now I see the issue! In the `IgnoreAndEnableCollision`
   method ... there's a 3-second delay". Step 2 Edit had wrong indentation and was saved by edit_reindent:
   "[old_string] matched lines 177-182 only with different indentation; it was applied there".
   Tests pass at step 3.
4. Confidence low-medium. Pretest added no new fact (F4 did not fine-hit and ranked Chest.cs #4);
   it changed reading order, so the coroutine was read before the particle hypothesis existed.
   A1 saw the same line and dismissed it, Qwen A0 (no tests) solved this task and Frog A2 failed it
   (task-matrix.md), so sampling variance is large. edit_reindent saved retries only (A1 recovered
   from a whitespace failure on its own at step 16).

### 2. a5-chest-event (asset, medium)
1. Fault: AnimationEvent in `Assets/Animations/Chest Big/Open.anim` calls `OnChestOpen`; the
   receiver is `Chest.OnChestOpened`.
2. A1: started with read_console, which only showed stale "NullReferenceException" (steps 0, 19);
   the AnimationEvent error appears only when a chest opens (tests). Went to Chest.cs code
   (9-24), rewrote `Instantiate<CoinRigidbody2D>` at step 26 (right file family, wrong place,
   wrong fix) -> CS0029 compile error (27, 29). Steps 30-38 assumed Unity was "using a cached
   version", searched for obj/temp folders; reasoning cut at step 38 (36,462 chars). First
   run_tests only at step 29, after breaking compile.
3. A2: pretest quote: "Unhandled log message: '[Error] 'Chest Big' AnimationEvent 'OnChestOpen'
   on animation 'Open' has no receiver!'" and F4 "5. Assets/Animations/Chest Big/Open.anim ...
   AnimationClip.functionName = OnChestOpen (... AnimationEvent functionName 'OnChestOpen' matches
   no C# method)". Step 0 reads Open.anim + Chest.cs, step 1 Edit, step 2 14/14.
4. High. The decisive fact (the error string) only exists in a test run; A1 could have called
   run_tests but did not until it had broken the build. Harness-gave-info case.

### 3. a4-saw-inactive (asset, hard)
1. Fault: GameObject `Saw 512 With Circle (2)` in Middle_12.prefab has `m_IsActive: 0`.
2. A1: never called run_tests in 50 steps and made no edit (exit max_turns, 102k context).
   find_gameobjects found no saw in the scene (1, 15); it read the terrain-generation scripts
   (4-8) and read "missing from its terrain section" as "saw prefab missing from Generation
   Settings" (step 32: "The Saw.prefab guid ... is NOT in the Generation Settings.asset! This is
   the bug"), then spent steps 33-49 grepping GUIDs. Wrong hypothesis from an ambiguous report.
3. A2: pretest quote: "Expected: dead after touching Saw 'Saw 512 With Circle (2)' at (119.04,
   5.76) in the block of Middle_12" and F4 "3. ... GameObject.m_IsActive = 0 (in failing block
   'Middle_12'; GameObject is inactive (m_IsActive=0))". Step 0 manage_prefabs get_info shows
   "line 20977: active 0". manage_components failed twice (steps 1-2, "Target GameObject ... not
   found") with **no tool_repair note**; scene searches 3-9; Read at offset 20970 (10), Edit
   (11), 14/14 at step 13.
4. High. Same mechanism as a5: A1 never fetched the test result.

### 4. a1-coin-extra-collider (asset, hard) - a win with caveats
1. Fault: Coin (39) in Middle_8.prefab got a second, identical trigger BoxCollider2D
   (fileID 61930931244250257); the gold fix deletes it.
2. A1: went to Coin Rigidbody2D.prefab (which legitimately has two colliders), set its second
   collider to trigger (13-16), first test at 18 (F4 #1 was "Middle_8.prefab > GameObject
   'Coin (39)' ... duplicate BoxCollider2D attached", ignored), toggled m_IsTrigger back and forth
   (30-31, 47), deleted `Coin.OnCollisionEnter2D` -> CS0534 (41-42), re-added it empty (44).
   Never opened Middle_8. Out of 50 steps.
3. A2: also never touched Coin (39). Step 0 pretest showed the same F4 list; at step 18 it picked
   #2: "The second hint is more helpful - it directly identifies the Coin Rigidbody2D prefab".
   Removed a collider there (19) -> ArgumentNullException in chest tests (25). Then **rescue loop
   control**: at steps 28, 29, 31, 32, 33 the turn's reasoning was stopped early as repetitive
   (8,227-12,355 chars, finish `length`, loop-detector reason `duplicate_paragraph`; A2 config sets
   `repeat_abort_as_cut: true`) and the harness asked for a no-think "commit" action instead of
   ending the run (these steps have no `think:` in the digest; step 28's first commit repeated and
   was re-asked). A1 has no such path: a looping turn runs to the 8,192-token cap and the episode
   ends with exit `max_tokens_per_turn` (A1 c3 step 11, c4 43, a5 38, spike 22: 32-36k chars). The commits at 31 (set m_Collider2D) and 33 (`m_UseOnTriggerEnter2D: 0`) repaired the
   chest regression: step 34 13/14. The final fix is an idempotence guard `m_CollectCalled` in
   `Coin.Collect`: six Edits failed on whitespace that edit_reindent could not repair (36-42),
   so it used Write (43) -> 14/14 at 44. Other notes: edit_reindent applied at 23, 28, 29;
   value_note at 29 ("CoinRigidbody2D.m_SecondCollider2D is set in: ... Coin Rigidbody2D.prefab:158"),
   test_reminder at 38; neither changed the course.
4. Low-medium. Rescue is necessary inside A2's own run: without it a looping turn at step 28
   would have ended the episode as in A1, and at step 28 the project still failed. But the A1/A2
   difference in strategy (guard flag vs m_IsTrigger toggling) is sampling. The win is a
   workaround that masks the extra collider: hidden regression `BlockChest_DropsCoins("Middle_6")`
   (task-matrix ✔ʳ), caused by `m_CollectCalled` declared in both Coin and CoinRigidbody2D; the
   last run_tests (step 49) shows "[Error] The same field name is serialized multiple times in the
   class or its parent class. This is not supported: Base(MonoBehaviour) m_CollectCalled". Exit
   max_turns.

### 5. a1-spike-collider (asset, easy)
1. Fault: the PolygonCollider2D of `Spike Up` in Middle.prefab was deleted; `Spike.m_Collider2D`
   still points at fileID 60026447803561488.
2. A1: read Spike.cs and Spike Up.prefab (the enemy prefab, which has its collider) at steps 1-2,
   decided the contact-normal check was inverted and edited Spike.cs blind at step 7 (wrong
   location; it causes 6 hidden regressions in other blocks). The first test (step 8) gave the
   real clue, but step 9 says "The test is failing, which suggests my change broke the expected
   behavior". Steps 12-21 re-checked the enemy prefab and test kit; reasoning cut at step 22
   (34,979 chars).
3. A2: pretest quote: "Violated: a hazard has nothing to touch / Expected: a Collider2D on Spike
   'Spike Up' at (8.96, 1.92) in the block / Actual: none" and F4 "2. Assets/Prefabs/Blocks/
   Middle.prefab > GameObject 'Spike Up' > MonoBehaviour:Spike.m_Collider2D = {fileID:
   60026447803561488}". Step 2 get_info on Middle.prefab target showed "m_Collider2D: {fileID:
   60026447803561488} -> not in this file" (manage_prefabs output, a tool A1 also had but never
   called on this target). manage_components failed at 5-6 with no tool_repair note; read_outline
   at 9 showed Play.unity holds only the RedRunner prefab instance, which sent it back to
   Middle.prefab (10). Added the collider via manage_prefabs modify_contents (12), fixed the
   reference with Edit (20), 14/14 at 21.
4. Medium-high. Same information reached A1 at step 8, but after a committed wrong edit that it
   then blamed; pretest delivered it before any hypothesis. read_outline contributed, not decisive.

### 6. m-saw-coin (asset, hard, two faults)
1. Fault: in Middle_8.prefab, Coin (39) `m_UseOnTriggerEnter2D: 0` and the PolygonCollider2D of
   `Saw Semicircular Right (3)` `m_Enabled: 0`.
2. A1: never ran tests. find_gameobjects found nothing (0-1, 25-27); it built a layer-mismatch
   theory on the generic Saw/Coin/RedRunner prefabs (14-23, 37-46) and only edited at step 49
   (Saw.prefab `m_Layer: 0 -> 10`, wrong file). Exit max_turns.
3. A2: pretest F4 quotes: "1. ... 'Coin (39)' > MonoBehaviour:Coin.m_UseOnTriggerEnter2D = 0
   (... unique outlier (0) among 72 live instances (peers: 1))" and "2. ... 'Saw Semicircular
   Right (3)' > PolygonCollider2D.m_Enabled = 0 (... component disabled (m_Enabled=0); unique
   outlier (0) among 69 live instances (peers: 1))". grep to the lines (4-11), two Edits (12-13),
   14/14 at step 14. No harness note fired.
4. High. F4 fine-hit both faults; the only difference is that A2 saw it at turn 0.

### 7. c3-terrain-reset (code, hard)
1. Fault: `m_CurrentX = 0f;` removed from `TerrainGenerator.Reset`.
2. A1: read GameManager first (1) and anchored on `m_StartScoreX` (steps 2-7); called an unknown
   tool `Run_tests` (7), then run_tests at 10 (same F4 list as A2's pretest, with
   TerrainGenerator.Reset at #4). Step 11 reasoning looped: 31,927 chars, `m_StartScoreX` 31 times,
   the same "Let me check if there's an issue with the order of operations" paragraph 13 times,
   cut -> exit max_tokens_per_turn with no edit. Model failure (degenerate reasoning).
3. A2: read TerrainGenerator.cs first (step 0, because F4 named it) but did not see the bug
   (step 1); detoured into Start.prefab for steps 3-16 (misled by F4 #1 "Start.prefab > 'GrassMid
   (1)' ... duplicate BoxCollider2D attached"; read_outline at 5, no effect); read GameManager
   (19) and at step 20 traced OnReset -> Reset: "m_CurrentX is not reset! This is the bug." The
   18-line Edit used spaces against a tab file and applied only through edit_reindent: "old_string
   matched lines 89-106 only with different indentation; it was applied there". 14/14 at 21.
   No reasoning cut happened, so rescue never acted.
4. Low. A2 reached the fix through the same GameManager file A1 anchored on; the decisive
   difference is that A2's reasoning did not loop. Qwen A0 solved this task blind
   (task-matrix.md). edit_reindent probably saved several retries on the winning edit (compare
   A1 c4 steps 10-16, A2 coin-extra 36-42).

## Count by decisive component
- pretest (test result + F4 list at turn 0): **5** - a5-chest-event, a4-saw-inactive, m-saw-coin
  (high), a1-spike-collider (medium-high), c4-chest-ignore (low-medium).
- rescue loop control: **1** - a1-coin-extra-collider (low-medium; workaround with regression).
- no component / sampling: **1** - c3-terrain-reset (edit_reindent contributing).
- edit_reindent: 0 decisive; on the winning edit in c4 (step 2) and c3 (step 20).
- value_notes, fixation_note, tool_repair, test_reminder, read_outline: 0 decisive.

## Cross-task observations
- Pretest = timing of information A1 also had. A1 had run_tests and the same F4. It never ran
  tests in a4-saw-inactive and m-saw-coin, and first ran them after a wrong edit in c4 (19),
  coin-extra (18), spike (8) and a5 (29, after breaking compile). In c3 it ran them before any
  edit (10) but was already anchored. Forcing the test result before turn 1 is the main gain.
- A1's four reasoning cuts (c4 43, a5 38, spike 22, c3 11) ended runs with no tool call. Only c3's
  cut came before the model was lost; the other three were already at a wrong location, so rescue
  alone would likely not have saved them.
- tool_repair never fired in these seven runs, although failed calls occurred: manage_components
  "Target GameObject ... not found" for a prefab child (a4 steps 1-2, spike 5-6) and manage_prefabs
  modify_contents failures setting an object reference ("type not found" for 'MonoBehaviour
  (Spike)' at spike 14; "Failed to convert value for serialized field 'm_Collider2D' to type
  'Collider2D'" at spike 15-17 and coin-extra 27). The model recovered by Edit on the YAML (a4 11,
  spike 20) or by trial (coin-extra 31). Harness gap: object-reference values and prefab-child
  targets are exactly where a repair note belongs.
- F4 false positives are shared by both arms and cost steps: Chest `m_RandomForceY 10..10
  "inverted/empty range"` (top-3 in c4 and a5; A1 c4 steps 29-43), "duplicate BoxCollider2D" on
  Coin Rigidbody2D (both arms in coin-extra) and on Start.prefab GrassMid (1) (A2 c3 steps 3-16).
- Context: A2 peak 7-45k tokens vs A1 42-102k (episodes.json). A1 often opened with a Glob of
  `Assets/**/*` (~48k chars: a4, coin-extra, spike, c3) and/or a whole-scene Read of Play.unity
  (c4 step 5, a4 12, coin-extra 10, m-saw 2). That is a result of having no target, not an
  independent cause.
- One seed per task. Qwen A0 solved c4 and c3, Frog A1 solved c4, a4-saw-inactive,
  coin-extra-collider and c3, and Frog A2 failed c4 (task-matrix.md). Read the low-confidence rows
  as variance; the strong signal is the three tasks where A1 never saw a test result before it
  committed (a4-saw-inactive, m-saw-coin, a5-chest-event).
