# Never-solved tasks, part 2: why A2 failed cc-ground-layer, m-list-saw, m-start-water-coin

Scope: the A2 episodes (full harness v3) of Qwen3.5-4B and FrogNano-4B, one seed each. All six have reward 0 and exit max_turns.
Evidence: digests (compact and full), the raw trajectories (`ex/{q,f}-a2/rescue/.../trajectory_seed-0.json`, read for the full pretest and the clipped observations), the task files and the harness code (`unity-Harness-v2/frognano/harness/leaf_unity/`). "Step N" is the digest's `## step N`. "F4 list" is the "Likely locations" block appended to run_tests output. "Pretest" is that output shown before step 0.

**Check made for this report.** The unfaulted project (`unity-harness/redrunner/Assets`) already contains every decoy the localizer ranks highly:
- Start.prefab GrassMid (1) carries 6 BoxCollider2D.
- The Middle_14 GrassLeft (83) collider has `m_Enabled: 0`.
- The Middle_13 saw has PathFollower `m_Speed: 2` and Saw `targetRotation: {fileID: 0}`.

These are therefore standing benign anomalies, not faults.

## Summary

| Task | Model | Faults fixed | Where the run ended (step 49) | Dominant cause |
|---|---|---|---|---|
| cc-ground-layer | Qwen | 0/1 | grepping "Grounds" in Assets/ | harness: layer names never shown; F4 #1 is a decoy |
| cc-ground-layer | Frog | 0/1 | trying to remove the decoy colliders | same; the model also dropped the right hypothesis at step 26 |
| m-list-saw | Qwen | 1/2 (saw, step 40) | reasoning about `m_MiddleBlocksCount: -1` | harness: the list holds guids only and F4 never names it; 20 steps lost to tool errors |
| m-list-saw | Frog | 0/2 | `grep m_IsActive` | F4 decoys; never found the asset (xargs split the file name on its space) |
| m-start-water-coin | Qwen | 1/2 (coin, step 23), plus 2 regressions | setting `m_Collider2D` through tools | harness: no peer-diff after the collider add, a misleading F4 #1, no repair for the tool errors |
| m-start-water-coin | Frog | 1/2 (coin, step 32) | preparing a YAML insert | harness: no flag for the dangling reference; steps went on manual fileID tracing, so the budget ran out |

---

## 1. rr-test-cc-ground-layer (code, easy, 1 fault)

**Fault and fix.** In GroundCheck.cs, line 16 reads `GROUND_LAYER_NAME = "Grounds"`. The project's layer 9 is named "Ground" (`ProjectSettings/TagManager.asset`). `LayerMask.GetMask("Grounds")` silently returns 0, so the three raycasts (lines 39/43/47) never hit and the runner is never grounded. Fix: `"Ground"`.

**Pretest F4 list.**
1. Start.prefab GrassMid (1): "duplicate BoxCollider2D attached". This is a baseline decoy.
2. Eye.SetupPupil.
3. Generation Settings `m_StartBlocks`.
4. TerrainGenerator (#4 and #5).

GroundCheck.cs is not in the list, although the failure reads "Expected: grounded … Actual: not grounded".

### Qwen

1. **Fault/fix:** as above.
2. **Found it?** Partly, and too late.
   - It read GroundCheck.cs at step 3, with the faulty line on screen, and moved on to F4 #1 (its step-0 reasoning: "The duplicate BoxCollider2D might be causing issues with ground detection").
   - It came back only at steps 44-49: "The start block is on layer 9 … The GroundCheck looks for the 'Grounds' layer" (44, 47). It grepped for LayerMask (48), then grepped for "Grounds" in `Assets/` .cs/.asset files (49). Only the constant itself matched.
   - It never looked in ProjectSettings. The reasons:
     - get_info prints the layer as a bare number ("layer 9, tag Ground" at steps 5, 17, 43, 44).
     - The instruction says "Prefabs, scenes and other assets are Unity YAML files under Assets/".
     - F4 pointed elsewhere.
3. **Changes, and why they failed.** All of its edits hit the wrong place:
   - modify_contents removed one decoy collider (step 6).
   - `sed -i '12035,12214d'` on Start.prefab (16) deleted 4 collider documents. It left 4 dangling `m_Component` entries ("component …: not in this file", step 17), which the model read as success.
   - It set `m_RayDistance` on the scene's RedRunner/Ground Check to 5, then 15 (steps 40-41, scene saved). That is the wrong object, and the value would itself break Jump_OnlyFromGround (see Frog-A1 below).
   - It never edited GroundCheck.cs and ran out of steps.
4. **Harness notes:**
   - tool_repair at step 8 (similar prefab names): accurate, but it led to a detour into Grounds/Dirt.prefab (9-11).
   - read_outline at step 12: accurate; it took the model to line 11901, which is the decoy.
   - test_reminder at step 15: followed at 18. The F4 list from that test again lacked GroundCheck.
   - The pretest misled steps 0-18.
5. **Root cause:**
   - (b) harness gap, dominant: the layer index→name mapping was never surfaced, and the localization was misleading.
   - (c) task property: a one-literal fault that raises no runtime error.
   - (a) model: did not think of ProjectSettings; made a destructive sed edit.
   - (d) budget: it reached the right question at steps 44-49.
6. **Proposed change: check Unity name-keyed lookups.**
   - (i) Every observation that shows a layer, tag or sorting layer also shows its name from TagManager.asset: "layer 9 (Ground)".
   - (ii) After a Read or grep of a C# file, check string literals passed to `LayerMask.GetMask`/`NameToLayer`, `CompareTag`/`tag ==` or `SortingLayer.NameToID` against TagManager, whether passed directly or through a const in the same file. Flag the undefined ones and list the defined names, e.g. "[harness] 'Grounds' (GROUND_LAYER_NAME, used at lines 39/43/47) is not a layer of this project; layers: 0 Default … 9 Ground, 10 Characters …".
   - Would fire at step 3 (Read) and step 5 (get_info).
   - **Confidence: medium-high.**

### Frog

1. **Fault/fix:** as above.
2. **Found it?** Yes, then abandoned it.
   - Step 3: read GroundCheck.cs. Step 4: "checking for colliders with tag 'Ground' and layer 'Grounds'".
   - Steps 18-26 searched exactly for where layer "Grounds" is defined:
     - grep with a typo, `-include` (18);
     - guesses at an `Assets/Layers*` file (19-22; Read of Assets/Layers.asset gave FileNotFound at 21);
     - grep: "Grounds" occurs only in GroundCheck.cs (23);
     - `unity_reflect search "Grounds"` (24), which searches types, not layers;
     - "check if layer 9 is the Grounds layer" (25).
   - At 26 it dropped the hypothesis for TerrainGenerator LevelLength and block Y positions (27-43). It never looked in ProjectSettings.
3. **Changes:** one, on the decoy. modify_contents removed a BoxCollider2D from GrassMid (1) (step 44); the tool's echo confused it (45-46). manage_components on GrassMid (1) in the scene returned not found (49). It never edited GroundCheck.cs and never ran tests.
4. **Harness notes:** read_outline at step 0 (neutral). No test_reminder fired: there was only one change. The F4 decoy misled steps 8-11 and 39-49.
5. **Root cause:**
   - (b), dominant: the same missing information. Its finding at step 23 (the name exists nowhere else) was the answer, but without the layer list it could not confirm it.
   - (a): it gave up the right hypothesis instead of trying the one-line edit and a test run.
   - (d).
   - **Cross-arm evidence (one seed):** Frog-A1 guessed "Ground" with no evidence at its step 30 and made the gold edit, which already passed 10/12 targets. It then changed `m_RayDistance` (0.5 at 33, 10 at 45-47) without running tests. Jump_OnlyFromGround and Jump_ReachesDesignHeight failed, which is consistent with those edits. So the model can make the fix once it commits. The blockers are the missing name and untested follow-up edits.
6. **Proposed change:** the same name-keyed lookup check.
   - Part (ii) fires at step 3.
   - Part (i) alone would not reach Frog: it read objects as raw YAML (`m_Layer: 9` at steps 8, 10, 42) and called get_info only on the Start root (38). So Read of raw YAML would also need the annotation (`m_Layer: 9  # Ground`).
   - **Confidence: medium-high.** The remaining risk is untested follow-up edits, as in Frog-A1.

---

## 2. rr-test-m-list-saw (asset, medium, 2 faults)

**Faults and fix.**
1. Generation Settings.asset `m_MiddleBlocks` lost item 3, `{fileID: 114362099631458554, guid: b57aef71f258b074c9241d85be4936fb, type: 3}` (Middle_2's DefaultBlock), so Middle_2 is never generated. Fix: put it back, at any position.
2. Middle_13.prefab "Saw 512 With Circle (3)" has `m_IsActive: 0` (line 23). Fix: `1`.

**Pretest.** Both failures name their object: "dead after touching Saw 'Saw 512 With Circle (3)' … in the block of Middle_13" and "Actual: missing Middle_2". The F4 list:
1. `Saw.targetRotation {fileID: 0}`: decoy.
2. `m_IsActive = 0`: the real fault.
3. `PathFollower.m_Speed = 2`, "unique outlier": decoy.
4. Middle_14 GrassLeft (83) collider disabled: decoy.
5. TerrainGenerator.Generate.

Generation Settings.asset is not in the list.

**Corroboration (task-matrix.md).** Two single-fault tasks with the same fault types split the blame:
- a4-saw-inactive (a saw set inactive, in Middle_12) was solved by Qwen A2, Frog A2 and Frog A1.
- a4-generation-list (a different Middle block removed from the same list) was solved by no arm or model.

The list fault is the blocker, not the fact that there are two faults.

### Qwen (fixed 1 of 2: the saw)

1. **Faults/fix:** as above.
2. **Found them?**
   - **Saw:** found via F4 #2; get_info at step 3 shows "active 0".
   - **Middle_2:** not found. It had Middle_2's guid `b57aef71…` from step 1 (get_info on Middle_2.prefab). It read Generation Settings.asset three times (steps 19, 46, 48): 15 raw `{fileID, guid}` entries with no names. It never matched the guid, and never counted 15 entries against 16 blocks. It suspected `m_MiddleBlocksCount: -1` and `m_LevelLength: -1` instead (20, 29, 47-49), and the block probabilities (29, 31).
3. **Changes:**
   - **Saw, about 20 steps** trying to set "active" through tools:
     - 20: component_properties passed as a string, so a validation error.
     - 21, 22, 33: object path used as the component key, so "type not found".
     - 23-24: manage_components on the scene: not found.
     - 25-28: scene searches.
     - 30: run_tests with no change made.
     - 35-39: Reads at guessed offsets, then grep, to find line 23.
     - 40: Edit `m_IsActive: 0`→`1`. Fixed; the target passed.
   - **Decoy edit** at 44-45: Middle_14 `m_Enabled: 0`→`1` with replace_all (2 replacements). Harmless.
   - The list was never edited; out of steps.
4. **Harness notes:**
   - read_outline at 28 (scene) and 31 (Middle_2): neutral.
   - test_reminder at 45: ignored; no test followed the edits at 40 and 45.
   - **tool_repair did not fire on steps 20-24 or 33.** `_prefab_error_hint` matches only "No prefab asset found" and "SerializedProperty … not found on component" (toolbox.py 493-505).
5. **Root cause:**
   - (b), dominant: a guid-only list is unreadable to the model, F4 never named the list, and there is no recovery for the "set active" errors (about 20 steps).
   - (a): it never compared the guids.
   - (c): an absence fault, plus a second fault.
   - (d).
6. **Proposed change: a referrer note in F4.**
   - For every asset a failure names, show who references it. If nothing does, show where its name-siblings are referenced, and the item that would be added. For example: "[harness] Middle_2.prefab is referenced by no asset. Middle, Middle_1, Middle_3 … Middle_15 are items of Assets/Generation Settings.asset > m_MiddleBlocks (15 items, line 21); Middle_2's entry would be `- {fileID: 114362099631458554, guid: b57aef71f258b074c9241d85be4936fb, type: 3}`".
   - Fires at the pretest. Qwen acted on F4 items directly (steps 0-5).
   - The note must state the absence and give the entry, not just point at the file. Frog-A1 read the asset at its steps 13-14 and miscounted the 15 entries as "16 MiddleBlocks".
   - **Confidence: medium.**
   - A cheap complement: annotate guid references in a Read of YAML with the asset name (`# Middle_3.prefab`). That would have exposed the gap at step 19.

### Frog (fixed 0 of 2)

1. **Faults/fix:** as above.
2. **Found them?**
   - **Saw:** seen at steps 2-3 ("active 0" and `targetRotation` none). At 14 it planned "activate, set targetRotation, fix m_Speed", but then chased the decoys first. Steps 14-31 were a peer search for m_Speed/targetRotation: greps across Middle_*, Saw.cs (27), PathFollower.cs (30).
   - **Middle_2:** it never found the asset:
     - 6: `cat TerrainGenerationSettings.asset`, the wrong name.
     - 7: `find *TerrainGenerationSettings*`.
     - 8: `find /app/Assets -name "*.asset" | xargs grep -l MiddleBlocks 2>/dev/null` came back empty. Both .asset files under Assets have a space in their names ("Generation Settings.asset", "New Post-Processing Profile.asset"), xargs split them, and stderr was discarded.
     - 37: the same pipeline with `xargs ls`, also empty.
     - Conclusion at 31: "I don't have direct access to the settings asset data". It checked that every `m_Probability` is 1 (36).
3. **Changes:** none succeeded.
   - Steps 43-47: modify_contents to set `targetRotation` (plus `m_Speed`). 43 failed with "Object reference must contain 'instanceID', 'guid', 'path', or 'name'"; 44, 46 and 47 with "Failed to convert value … to type 'Transform'".
   - 49: `grep m_IsActive` found line 23; out of steps.
   - No test runs.
4. **Harness notes:**
   - read_outline at step 1: helped; it located the saw at line 3.
   - tool_repair at 14 (twice) and 22 (object lists), and at 48 (component used as target): accurate, but they served the decoy hunt. Nothing fired on 43-47.
   - The F4 decoys #1 and #3 misled about 25 steps.
5. **Root cause:**
   - (b), dominant: decoys ranked above and below the real #2, no referrer note, and no repair for the reference-format errors.
   - (a): put the decoys ahead of "inactive", which on its own explains a hazard that cannot kill; brittle shell pipeline.
   - (c).
   - (d).
6. **Proposed change:** the same referrer note. It fires at the pretest and gives Frog the file it never found. The saw stays at risk because of the decoy chase. **Confidence: low-medium.**

---

## 3. rr-test-m-start-water-coin (asset, easy, 2 faults)

**Faults and fix (both in Start.prefab).**
1. Coin (Start/Coin/Coin): `m_UseOnTriggerEnter2D` 0 → 1 (line 11377).
2. Water (Start/Enemy/Water) lost its BoxCollider2D. Both the document `--- !u!61 &61238218146003414` (trigger, offset (0,-0.22), size 2.56×2.1, `m_AutoTiling: 1`) and its `m_Component` entry were deleted. `Water.m_Collider2D` still points to 61238218146003414, so it dangles. Fix: restore both; a new trigger collider with another fileID is also accepted.

**Pretest.**
- The coin failure names "the block of Start".
- The water failure: "a hazard has nothing to touch. Expected: a Collider2D on Water 'Water' at (21.76, 0.64) in the block. Actual: none". It gives no block name.

The F4 list:
1. `Coin.m_UseOnTriggerEnter2D`: the real fault.
2. `Coin.m_Collider2D`.
3. Coin Rigidbody2D.prefab: duplicate colliders.
4. GrassMid (1): duplicate colliders (decoy).
5. Coin.Collect.

There is no Water candidate. F4 flags `{fileID: 0}` but not a dangling id: it ranked `Water.m_Collider2D` #1 only after Unity rewrote the id to 0 (step 41).

### Qwen (fixed the coin; 2 regressions)

1. **Faults/fix:** as above.
2. **Found them?** Both by step 23.
   - Coin: F4 #1 plus get_info (step 5).
   - Water, the long way:
     - scene searches (3, 6, 12-14, including `cat Play.unity`, which returned 1.4 MB, truncated);
     - the standalone Enemies/Water.prefab, which does have a collider (7-11);
     - grep located Start's Water (17);
     - a Read showed no collider in its `m_Component` list (22-23).
3. **Changes:**
   - **Coin:** Edit at step 23. Passed.
   - **Water:**
     - 25: put the Coin's collider id 61325951535586636 into Water's `m_Component` list. Wrong object: that component belongs to the Coin.
     - 29: replaced it with 61421774863607778, an id from Water.prefab that does not exist in this file.
     - 33, 35, 37, 39: Edits to insert a BoxCollider2D document copied from Water.prefab (trigger, 2.56×2.1, `m_GameObject` = Water). Refused 4 times because the `--- !u!` header and the block were indented 2 spaces. At 36 the old_string also matched 3 places.
     - 40: manage_prefabs `components_to_add BoxCollider2D` added a default collider (`m_IsTrigger: 0`, 2.56×2.56). Unity dropped the dangling entry and reset `m_Collider2D` to `{fileID: 0}` (seen at 42).
     - 41: run_tests. The water still does not kill, and Death_OpensEndScreenAfterDelay and Restart_RestoresRun now fail too, because the collider is solid.
     - 43: one modify_contents setting both `m_IsTrigger` and the reference. "type not found" for 'MonoBehaviour (Water)', no changes saved, so `m_IsTrigger` was lost as well and never resent.
     - 44-47: the reference passed as "BoxCollider2D", as an int and as an id string; each failed with "Failed to convert value … to type 'Collider2D'".
     - 48-49: manage_components on the scene: not found.
   - **Final:** coin passed, water failed, 2 regressions.
4. **Harness notes:**
   - test_reminder at 29; the test came at 41.
   - Edit feedback "different whitespace at lines 11661-11662" at 33-39 was correct but did not help. edit_reindent declined because the shift was 0 on the first line and −2 on the header line, and `reindented()` needs one uniform shift (edit_reindent.py 63-75).
   - No tool_repair on 43-49: these error patterns are not covered.
   - **The F4 list after step 41 misled.** Its #1 was `Water.m_Collider2D = {fileID: 0}`, and steps 43-47 went into setting that field. The kill does not seem to depend on it:
     - Water.cs kills in `OnTriggerEnter2D` without reading `m_Collider2D`.
     - At step 41 the failure changed from "nothing to touch" to "does not kill" while the field was still `{fileID: 0}`, so the test found the collider without it.
     - The evidence suggests the only missing piece after step 40 was `m_IsTrigger: 1`, which the failing call at 43 also dropped.
   - No fixation or loop note, despite 5 failed Edits (33, 35-37, 39; four of them with the same whitespace cause) and 5 failed modify_contents calls (43-47).
5. **Root cause:**
   - (b), dominant: recovery and observation. Edit could not normalize YAML structure, modify_contents errors got no repair, no note said how the added component differs from its peers, and the F4 #1 after step 41 pointed at a field the kill does not use.
   - (a): wrong references (25, 29); bundling a safe change with an unsure one (43); no fallback to the two one-line YAML Edits it had already shown it could make (23).
   - (c): a deleted component (an absence) that F4 does not localize.
   - (d): out of steps at 49.
6. **Proposed change: a peer-diff value note after a component is added.**
   - This extends value_notes. After `components_to_add`, compare the new component with the same component on peer objects (the Water objects in Middle_* and in Water.prefab), for example: "[harness] the added BoxCollider2D has m_IsTrigger 0, m_AutoTiling 0, size 2.56×2.56, offset (0,0); on the other Water objects it is m_IsTrigger 1, m_AutoTiling 1, size 2.56×2.1, offset (0,-0.22) (line N)".
   - Fires at step 40, before the regressing test. It names the one field that mattered, so the step-41 F4 #1 (`m_Collider2D`) is less likely to take over.
   - It also fits Frog-A1, which ended the same way: `components_to_add` at its step 47, then the same 2 regressions.
   - **Confidence: medium-low.** Qwen still had 9 steps and had shown it can set a single field (step 23). The logs cannot show whether a collider without auto-tiling passes the hidden Death/Restart tests.
   - **Second choice: reindent aware of Unity YAML structure.** In old_string and new_string, a line starting with `--- !u!` and the type line after it go to column 0, and the document body is dedented by the same amount. It would fire at step 33. The copied block would then have applied: a trigger, 2.56×2.1, on Water, with the id that the `m_Component` entry from step 29 already points to. That is close to the accepted alternative fix, with the same auto-tiling caveat.

### Frog (fixed the coin)

1. **Faults/fix:** as above.
2. **Found them?**
   - **Coin:** diagnosed by step 5 (get_info on Start, target Coin, at 4).
   - **Water:** found piece by piece, too late to edit:
     - scene searches (1, 21) and a scene Read (2);
     - grep in Prefabs (6-7) and Reads of Start's Water (8, 11);
     - saw the dangling `m_Collider2D` at 12 and grepped it (12-14);
     - the standalone Water.prefab (18-20);
     - after the coin fix, confirmed at 39-41 that 61238218146003414 is not among the `!u!61` documents;
     - traced fileIDs by hand (42-46);
     - at 47-48 noticed that Water has no collider in `m_Component` and planned to copy Water.prefab's;
     - out of steps at 49.
3. **Changes:**
   - **Coin, steps 22-32:**
     - 22: modify_contents with no properties, a no-op.
     - 23: `{"Coin": {...}}` with target "Coin" failed: "Coin: not found on 'Coin'". Two objects are named Coin; the call apparently hit the parent Start/Coin.
     - 24-25: scene searches.
     - 26-27: unity_reflect (the member is `UseOnTriggerEnter2D`).
     - 28-31: found the line again in the YAML.
     - 32: Edit. Passed.
   - Steps 33-38 re-checked the other coins.
   - No water edit, and no test after the pretest.
4. **Harness notes:** read_outline at 2 (scene, neutral). No tool_repair at 23. No test_reminder (one change).
5. **Root cause:**
   - (d) is the proximate cause: it found every piece and ran out before the water edit. The steps went to (b) and (a).
   - (b), dominant: F4 has no dangling-reference detector, no repair fired for the ambiguous target, and scene misses gave no pointer to the prefab. This cost about 22 steps tracing an id that F4 could have flagged (6-21, 39-46), plus steps 22-31 on the coin.
   - (a): redundant checks (33-38, 6 steps).
6. **Proposed change: detect dangling references.** In F4, and as a note on a Read of YAML: "Start.prefab > Water > Water.m_Collider2D = {fileID: 61238218146003414}: no such object in this file (deleted component?)".
   - Fires at the pretest, replacing steps 6-21 and 39-48 (about 25 steps).
   - **Confidence: low.** Frog still has to insert the collider, and Frog-A1 ended with the same 2 regressions after `components_to_add`.

---

## Recurring root causes

1. **Localization misses absence faults and ranks baseline decoys first.**
   - The three "absence" faults appear in no pretest top 5: an undefined layer name, a missing list item and a deleted component.
   - Both visible-value faults (`m_IsActive`, `m_UseOnTriggerEnter2D`) ranked #1 or #2. They were found in all four M-task episodes and fixed in three. Frog list-saw saw `m_IsActive: 0` at steps 2-3 but chased the decoys.
   - Decoys sit at the top: ground-layer #1; list-saw #1, #3 and #4; water-coin #4. All are present in the clean project.
   - No agent fixed any absence fault. The single-fault list task a4-generation-list is unsolved by every arm.
2. **Tool-error repair does not cover edit errors.**
   - On the get_info path, repairs fired 5 times and were accurate: Qwen ground-layer 8; Frog list-saw 14 (twice), 22, 48.
   - For modify_contents, `_prefab_error_hint` handles only "No prefab asset found" and "SerializedProperty … not found".
   - manage_components and find_gameobjects have no repair branch at all (toolbox.py 394-409 and 510-553), although CONTEXT.md lists manage_components under tool_repair.

   The uncovered errors seen here:
   - "type not found" when an object path or "MonoBehaviour (X)" is used as the component key (Qwen list-saw 21, 22, 33; Qwen water-coin 43);
   - "X: not found on 'X'" on an ambiguous target (Frog water-coin 23);
   - "Failed to convert value … to type T" and "Object reference must contain …" (Frog list-saw 43-47; Qwen water-coin 44-47);
   - a pydantic validation error (Qwen list-saw 20).

   In total there were about 20 failed manage_* steps, plus the steps spent around them.
3. **Scene versus prefab.** Block objects exist only in prefabs (instantiated at runtime), yet the agents searched for them in the open scene. find_gameobjects misses on prefab-only objects, by episode:

   | Episode | Steps | Count |
   |---|---|---|
   | Qwen ground-layer | 26, 28, 29 | 3 |
   | Qwen list-saw | 0, 7, 25, 26, 27, 34 | 6 |
   | Frog list-saw | 3, 39, 40 | 3 |
   | Qwen water-coin | 3, 6, 12 | 3 |
   | Frog water-coin | 1, 21, 24, 25 | 4 |

   That makes 19 steps, plus 5 manage_components misses already counted under cause 2. No miss got a pointer to the prefab that holds the object.
4. **No control of repeated failures.** fixation_notes is 0 in all six episodes; the loop detector watches reasoning text, not repeated identical errors. Cases: Qwen water-coin (5 failed Edits at 33-39, then 5 failed modify_contents calls at 43-47), Frog list-saw (4 at 43-47), Qwen list-saw (6 at 20-24 and 33).
5. **Testing.** Frog A2 ran no test after the pretest in any of the three episodes. Qwen ran one test per episode (18; 30, before any change; 41). test_reminder counts changes (it fires at 3), so it never fires for an agent that makes 1-2 changes. Frog-A1 ground-layer shows the cost: a correct fix spoiled by untested follow-up edits.
6. **Budget.** All six hit max_turns, and four ended on or next to a fault (Qwen ground 49, Frog list 49, Frog water 49, Qwen water 49). The budget runs out because of causes 1-4.

## Harness changes, ranked by reach (notes and recovery only; no new tools)

| # | Change | Would fire in | Confidence |
|---|---|---|---|
| A | Absence-aware F4: undefined layer/tag literals in code; dangling local references; assets named in a failure that nothing references, with their siblings' referrer | all 3 tasks, both models, at the pretest | medium for localization; the fix still needs B/D |
| B | Repair for modify_contents/manage_components errors: list the component types on the target; resolve ambiguous targets; for reference and conversion errors give the YAML line and fileID to Edit; say "nothing was saved"; on a scene miss, name the prefabs that hold the object | 5 of 6 episodes | medium |
| C | Layer/tag names: in observations, and checked against literals in C# | ground-layer (step 3 for both) | medium-high |
| D | Peer-diff value note after `components_to_add` | Qwen water-coin step 40; Frog-A1 water-coin step 47 | medium-low |
| D2 | Reindent aware of Unity YAML structure (`--- !u!` headers at column 0) | Qwen water-coin, step 33 | medium-low |
| E | Loop note on the same error 3 times: "switch method; Edit line N" | Qwen water-coin, Frog list-saw, Qwen list-saw | low-medium |
| F | Test reminder after the first successful edit at an F4/fault candidate, not after 3 changes | all 3 Frog episodes; Frog-A1 ground-layer | low |
