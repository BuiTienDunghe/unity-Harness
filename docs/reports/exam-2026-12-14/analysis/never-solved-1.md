# Never-solved tasks, part 1: why A2 failed

Tasks: `rr-test-a1-groundcheck-ref`, `rr-test-a4-generation-list`, `rr-test-a4-water-trigger`.
No arm and neither model solved these. All six A2 episodes ended with `max_turns` (50 steps) and reward 0.

Sources: task `tests/` files; `digests-compact` and `digests` (A2, plus A1/A0 for the shared-failure check);
raw trajectories `ex/{q,f}-a2/rescue/.../trajectory_seed-0.json` (first user message with pretest + F4 list,
reasoning, Edit arguments, all `[harness]` lines); `episodes.json`. Step numbers are digest steps (0-based).
The water objects were checked in the post-run snapshot of `Middle_9.prefab` from another episode
(`ex/f-a1/.../rr-test-a1-chest-coin-ref/assets_seed-0`). It is not a clean project file, but that episode did not touch
the water objects. Only their trigger flags and references were checked.

**A fact shared by all six episodes:** `harness_loc` is false at every k. The F4 "likely locations" list never
contained the fault location in the pretest or in any later run.

---

## 1. rr-test-a1-groundcheck-ref (easy, asset)

**Fault / fix.** In `Assets/Prefabs/RedRunner.prefab`, the RedCharacter field `m_GroundCheck` was set to `{fileID: 0}`.
The fix restores `{fileID: 114717820864580112}`, the GroundCheck component on the child object `RedRunner/Ground Check`.
`RedCharacter.Awake` dereferences the field at line 268 (`m_GroundCheck.OnGrounded += ...`), and `LateUpdate` does too
at line 350. Awake throws, so all 14 visible tests fail.

**What the agents were given (pretest).** All 14 tests failed with the same line:
`Unhandled log message: '[Exception] NullReferenceException: Object reference not set to an instance of an object'`.
The line carries **no stack trace**. `read_console` has no stack-trace option and returns only the message text.
This was verified in the raw messages: across the pretest, every `read_console` result and every run_tests result in both
episodes, the only `.cs:<line>` reference is F4's `Chest.cs:148`. No frame of `RedCharacter` appears. The F4 list
pointed elsewhere:
1. the `Play.unity` scene override `RedCharacter.m_OnCharacterDead...m_ObjectArgument = {fileID: 0}` ("matches failure
   terms (object, die)")
2. the same event's `m_ObjectArgumentAssemblyTypeName`
3. and 4. `Chest.m_RandomForceYMaximum = 10` in `Middle_14` / `Middle_6` ("inverted/empty range")
5. `Chest.cs:148`

None of these is the fault. Candidate 1 is a standing value in the clean project. The same candidate also appears in the
water-trigger pretest list.

### Qwen A2
- **Q2 (fault found?).** The agent **saw it but dismissed it.** At step 3 the `tool_repair` note on `get_info target=RedCharacter`
  printed `m_GroundCheck: {fileID: 0} -> none`. That is the only null reference among RedCharacter's 12 object fields.
  The step-2 hierarchy had already shown a `RedRunner/Ground Check` child. At step 4 the agent wrote "I see that
  `m_GroundCheck` is null (fileID 0). This could be an issue, but let me look more at the Chest prefabs". At step 17 it
  read all of `RedCharacter.cs`, including Awake line 268, but it was looking for `m_OnCharacterDead`. It never
  connected the two facts. It worked the F4 list in order instead:
  - Chest prefabs at steps 4-13.
  - The `m_OnCharacterDead` UnityEvent at steps 14-37 (`UIScreen`, `UIManager`, `UIWindow`, fileID 713917016).
  - Chest again at steps 42-45.
  - The duplicate BoxCollider2D on `Coin Rigidbody2D` at steps 46-49.
- **Q3 (what changed, why it failed).** It made four edits, all on F4 candidates:
  - step 38: Edit the `Play.unity` override `m_ObjectArgument` to `{fileID: 13}`
  - steps 39, 40, 45: set `m_RandomForceYMinimum` to -10 on the chests in Middle_14, Middle_6 and Middle_9 (`modify_contents`)

  Each edit hit the wrong object, so the step-41 run still showed 0/14. The episode then ran out of steps.
- **Q4 (harness notes).**
  - `tool_repair` (step 3) helped: it put the fault value on screen. The model ignored it.
  - `edit_reindent` (step 38) only made a wrong edit apply.
  - `test_reminder` (step 40) was followed at step 41, but the run carried no new information: the same exception line
    with no location.
  - F4 (pretest, step 41) misled. At step 41 it still ranked the agent's own edited override
    (`m_ObjectArgument = {fileID: 13}`) at #1 and added two new red herrings (Coin Rigidbody2D collider, Middle_9 chest).
  - No value or fixation notes fired (the edits hit different objects).
- **Q5 (root cause).**
  - **(b) Harness gap, dominant:** the exception location was missing and F4 misdirected.
  - **(a) Model capability, secondary:** the model had the null value (step 3) and the dereferencing line (step 17) and did
    not link them.
  - (d) The step budget is a consequence.
- **Q6 (proposed change).** Add an **exception-origin note**. When a run_tests failure or console entry is an exception, append
  its first project stack frame from the Editor log, e.g. `NullReferenceException first thrown in RedCharacter.Awake
  (RedCharacter.cs:268): m_GroundCheck.OnGrounded += ...`. For a NullReferenceException, also list that component's
  serialized reference fields that are `{fileID: 0}` in its prefab/scene, plus any object in the same prefab that
  holds a component of the field's type (`m_GroundCheck = none; RedRunner/Ground Check has a GroundCheck`). Seed F4
  with the result. **Confidence: medium** (would be high if the Editor log yields the frame). The model already suspected the field at step 4. The open question is
  whether the bridge can fetch the stack trace, which the current `read_console` strips.

### Frog A2
- **Q2 (fault found?).** No. Step 2 (`find_gameobjects RedRunner`) printed `"GroundCheck":null`, and step 4 read
  `RedCharacter.cs`. GroundCheck appears in none of Frog's 50 reasoning blocks (checked in the raw trajectory). Step 0
  re-ran the pretest (a wasted step). From then on Frog worked F4 #1:
  - `m_OnCharacterDead` / `OpenScreen` / End Screen fileIDs at steps 3-30 and again at 45-49.
  - F4 #3/#4, the chest ranges, at steps 31-43.
  - F4 #5, `Chest.cs`, at step 44.
- **Q3 (what changed, why it failed).**
  - It edited `m_RandomForceYMaximum` from 10 to 20 in Middle_14 (step 38) and Middle_6 (step 43). Wrong object.
  - It never ran tests after editing. Only 2 changes were made, so `test_reminder` did not fire.
  - It ran out of steps while still on the scene override.
- **Q4 (harness notes).** No agent-layer note fired (counters are all 0). Pretest/F4 misled, as above.
- **Q5 (root cause).** **(b) dominant** (no exception location, F4 misdirection). (a): it did not register a null
  reference shown at step 2. (d) is a consequence.
- **Q6 (proposed change).** The same exception-origin and null-field note. **Confidence: medium.** Frog never looked at the
  null itself, so it needs the note to name the field and the frame together.

**Shared failure?** Yes. Frog A1 edited the scene override and six chest prefabs. Qwen A1 also saw `m_GroundCheck:
null` (digest line 199) and edited chest prefabs. Qwen A0 added null guards to the UI screens (the listed near-miss).

---

## 2. rr-test-a4-generation-list (medium, asset)

**Fault / fix.** In `Assets/Generation Settings.asset` (a TerrainGenerationSettings ScriptableObject), entry 7 of
`m_MiddleBlocks` was deleted: `{fileID: 114855586137282916, guid: 2d64712e..., type: 3}`. That is the DefaultBlock component of `Middle_6.prefab`. The fix re-inserts it.
Appending it at the end is an accepted alternative.

**Pretest.** The failure text was `Actual: missing Middle_6`. The F4 list:
1. `TerrainGenerator.cs:128 Generate`
2. `TerrainGenerator.cs:89 Reset`
3. to 5. disabled `GrassLeft`/`GrassRight` BoxCollider2D in Middle_14/Middle_9 (standing values)

The settings asset was not listed.

### Qwen A2
- **Q2 (fault found?).** No. It searched for the asset by class name with the wrong tools and patterns:
  - step 1: `find_gameobjects by_component TerrainGenerationSettings` (a ScriptableObject, not a scene component)
  - steps 2 and 4: Glob `**/TerrainGenerationSettings*.yaml`, `**/Settings*.yaml` (wrong extension and name)
  - steps 22-24: grep `TerrainGenerationSettings` (an asset's YAML names its script only by guid)
  - steps 25-28: a nonexistent `TerrainGenerator.prefab`

  At step 18 the Play.unity outline listed `51666 MonoBehaviour (DefaultTerrainGenerator)`, but Qwen read the
  GameObject header at line 786 instead (steps 19-21). At step 40 a value note said `TerrainGenerator.m_Settings is set
  in Play.unity:51678 = {fileID: 11400000, guid: 594767ce...}`, the exact pointer, but **only as a guid**. At step 44
  Qwen restated it ("references a TerrainGenerationSettings asset with guid 594767ce...") and moved on to
  `m_DestroyRange`. It never mapped the guid to a path. Frog found the path in one call at step 24
  (`find_gameobjects by_component TerrainGenerator`), which Qwen never tried. Everything else needed for the fix was
  on screen by step 34: the Middle_6 guid (step 33) and the DefaultBlock fileID 114855586137282916 (step 34).
- **Q3 (what changed, why it failed).** Two C# edits in correct code:
  - step 40: reordered the operands of an `||` in `Generate` (a no-op)
  - step 48: changed the `m_GeneratedMiddleBlocksCount++` condition (no effect on block choice)

  The runs at steps 41 and 49 were unchanged. A wrong hypothesis about the `m_MiddleBlocksCount = -1` C# initializer
  (step 7) drove both edits.
- **Q4 (harness notes).**
  - `read_outline` (steps 3, 18): neutral. The step-18 outline contained the right line, but the model did not use it.
  - `tool_repair` (steps 34, 46): useful, it exposed the DefaultBlock fileID.
  - `edit_reindent` (step 40): applied a no-op edit.
  - **value_note (step 40) pointed exactly at the asset.** Qwen followed it, reading Play.unity at line 51670 (step 43),
    then dead-ended on the unresolved guid (step 44).
  - **fixation_note fired only at step 49, the last step.** Its text reads: 3 failing runs, and 2 of 2 changes went to
    one file. As worded, that condition could only be met after the second C# edit (step 48). The trigger is late for an
    agent that edits rarely. This is inferred from the note text; the harness source was not read.
- **Q5 (root cause).**
  - **(b) Harness gap, dominant:** F4 never named the asset, and the value note gave a guid, not a path.
  - **(a) Model:** it fixated on code, and it did not know a ScriptableObject is found by guid or .meta, or through the
    component that references it.
  - **(c) Task property:** an absence fault; nothing in any file looks wrong.
  - (d) The step budget is a consequence.
- **Q6 (proposed change).** Add **named-entity localization for "missing X" failures**. When the failure names a
  missing asset, F4 reports the asset fields that list its siblings and states that X is absent:
  `Middle, Middle_1..Middle_5, Middle_7..Middle_15 are listed in Assets/Generation Settings.asset m_MiddleBlocks;
  Middle_6 (guid 2d64712e..., DefaultBlock fileID 114855586137282916) is referenced nowhere`.
  A cheaper partial step: resolve every guid in harness notes to its path (the step-40 note would have read
  `-> Assets/Generation Settings.asset`). **Confidence: high** for localization. It is medium for a solve, because Qwen still has to
  edit a 16-entry list correctly.

### Frog A2
- **Q2 (fault found?).** Yes, late. Name-based searches failed at steps 8, 9, 10 and 14, and `find_gameobjects` failed at
  steps 17-18. At **step 24**, `find_gameobjects by_component TerrainGenerator` showed `"m_Settings": "Assets/Generation
  Settings.asset"` (the tool resolved the reference). Frog then drifted for 15 steps:
  - step 25: `manage_prefabs get_info` on the `.asset` failed with no repair note
  - step 28: a python `yaml` import failed
  - steps 30-32, 38-39: `unity_reflect`
  - steps 34-37: probability checks on Middle prefabs

  It read the asset at step 40 and confirmed at step 41 that the Middle_6 guid is absent. That diagnosis (step 42) is
  correct.
- **Q3 (what changed, why it failed).** At step 46 Frog appended
  `- {fileID: 1858859343836892, guid: 2d64712e..., type: 3}`. The position (end of list) is accepted, but **the fileID
  is that of the GameObject `Middle_6`**, not its DefaultBlock component `114855586137282916`. Both IDs were in the
  same step-27 `tool_repair` dump. All 15 neighbouring entries start with `114...` (MonoBehaviour).
  - Steps 47-49 went on verification greps with broken patterns. **No test run after the edit.**
  - Final result: the target failed and **51 regressions** appeared. Step 46 was the episode's only write.
  - The cause is solid: step 46 was the only write. The mechanism is unverified, because the grade record has no
    per-test messages. Probably the GameObject reference in a `Block[]` loads as a null element, and `ChooseFrom`
    dereferences `blocks[i].Probability`, so terrain generation breaks for every test.
- **Q4 (harness notes).**
  - `tool_repair` (steps 27, 34-37): helped, because it surfaced the right fileID. The model copied the wrong one.
  - No repair note at step 25.
  - No value note or reference check after the `.asset` Edit.
  - No `test_reminder`: one change only.
- **Q5 (root cause).**
  - **(a) Model, dominant for the final error:** Unity serialization, i.e. a list element references a component
    fileID, not a GameObject.
  - **(d) Budget:** 40 steps to reach the asset left 3 after the edit, with no test run.
  - (b): no validation of a written reference, and no repair for a prefab tool called on an `.asset`.
- **Q6 (proposed change).** Add a **post-edit reference check**. After an Edit/Write to Unity YAML, resolve each added or
  changed `{fileID, guid}` and report the target object and type. Flag a mismatch with the field's declared type or
  with sibling entries: `new entry -> GameObject 'Middle_6'; the other 15 entries -> DefaultBlock components; Middle_6's
  DefaultBlock is fileID 114855586137282916`. **Confidence: high.** The edit was otherwise correct and accepted, and
  one more step was available to apply the correction.

**Shared failure?** Yes.
- Qwen A1 found the asset but blamed `m_LevelLength: -1` and exited `agent`.
- Frog A1 read the asset but never edited.
- Qwen A0 looped searching the scene (18 duplicate calls).

---

## 3. rr-test-a4-water-trigger (medium, asset)

**Fault / fix.** In `Assets/Prefabs/Blocks/Middle_9.prefab`, the BoxCollider2D (61633837780423084) of object `Water (18)` has
`m_IsTrigger` set from 1 to 0. The fix sets it back to 1.
- In the unfaulted prefab, all 9 `Water*` objects in Middle_9 have trigger colliders (checked).
- Middle_9 holds **no instance of `Water.prefab`** (0 references to guid d4ca9e2a...), so the water objects are
  standalone copies. The `Water.prefab` template is clean and is a decoy.

**Pretest.** The failure **named the object**:
`Expected: dead after touching Water 'Water (18)' at (280.32, 0.64) in the block of Middle_9; Actual: alive`.
The F4 list held:
- `Water.cs:30 Water.Kill`
- `Eye.cs:91`
- two `m_OnCharacterDead` scene overrides (the same standing candidate as in groundcheck)
- `Mace.cs:86`

Neither Middle_9 nor `Water (18)` was in it.

### Qwen A2
- **Q2 (fault found?).** No; it never opened Middle_9.
  - steps 0-6: code (`Water.cs`, `Character.cs`, `RedCharacter.cs`, with a missing file at step 2)
  - step 7: `manage_prefabs Assets/Prefabs/Water.prefab` failed. The `tool_repair` note pointed to
    `Assets/Prefabs/Enemies/Water.prefab`, a correct repair that leads to the template.
  - steps 8-11: the template has `m_IsTrigger: 1`, which Qwen judged "correct"
  - steps 13-14: `find_gameobjects Water` (by_tag, by_component) found nothing, because blocks are spawned at runtime.
    No repair note.
  - steps 12, 16-49: a layer collision-matrix hypothesis. It grepped `Layer`/`Physics2D`/`LayerSettings`/`!u!700` in
    `Play.unity` (17-19, 31, 34, 39-44; steps 40 and 43 are identical). It globbed for `Physics2DSettings.asset` under
    `Assets/` (30, 32), but that file lives in `ProjectSettings/`. It hunted RedRunner's layer (21-29, 35, 45-47) and
    re-read Water.prefab (48).

  The step-38 test run repeated "Water (18) ... block of Middle_9". The model never used it.
- **Q3 (what changed, why it failed).** It never edited anything (taxonomy `loop, no_edits`) and ran out of steps.
- **Q4 (harness notes).**
  - `tool_repair` (step 7): a correct repair that steered to the template, not the fault.
  - `read_outline` (step 15): neutral.
  - `tool_repair` (step 29): neutral.
  - **No note on 50 steps without an edit or on repeated near-identical searches.** The loop detector watches reasoning
    text only.
  - The fixation note and `test_reminder` cannot fire without edits.
- **Q5 (root cause).**
  - **(b) Harness gap, dominant:** the failure already held a mechanically resolvable pointer that F4 ignored; an empty
    scene search got no repair; there was no no-progress control.
  - **(a) Model:** a wrong hypothesis (layers), and it ignored a named object.
  - **(c) Task property:** a hard-to-see fault, 1 of 9 water copies in a 61,584-line prefab, with a clean template.
- **Q6 (proposed change).** Add **named-object resolution in run_tests output and F4**. Parse quoted object names and
  "block of X" / asset names from failure lines and resolve them to file > object > line. Show that object's serialized
  values that differ from same-type siblings in the same file and from the similarly named prefab:
  `Middle_9.prefab:5797 'Water (18)': BoxCollider2D.m_IsTrigger = 0; the other 8 Water objects in Middle_9 and
  Water.prefab have 1`. Put it at F4 #1. **Confidence: high** for localization. It is also high for a solve, since
  Qwen A2 solved the analogous `a4-chest-trigger`.

### Frog A2
- **Q2 (fault found?).** Only at the last steps.
  - steps 0-3: code
  - steps 4-6: scene search found nothing; it then found the template `Water.prefab`
  - steps 7-10: template `m_IsTrigger: 1`
  - steps 22-24: a new hypothesis that `m_IncludeLayers m_Bits: 0` stops the trigger
  - step 47: grep lists `Middle_9.prefab` among the prefabs that contain "Water"
  - step 48: the `read_outline` of Middle_9 lists `Middle_9/Enemy/Water (18)`
  - step 49: grep for BoxCollider2D, then the episode ended
- **Q3 (what changed, why it failed).**
  - `modify_contents` on IncludeLayers failed twice with LayerMask conversion errors (steps 31, 42).
  - Step 43: Edit `Water.prefab` `m_IncludeLayers` bits to 4294967295. **Wrong object and wrong field.**
    - Wrong object: the template reaches no instance in Middle_9.
    - Wrong field: IncludeLayers 0 means "no extra layers", not "no layers".
  - The step-44 test run was unchanged. The episode ran out of steps on reaching the right file (step 48).
- **Q4 (harness notes).**
  - `read_outline` (step 48): helpful but too late.
  - No repair note on the failed `modify_contents` calls (31, 42) or the empty `find_gameobjects` (4, 45, 46).
  - No value note after the step-43 prefab edit. A note that this prefab has no instances would have exposed the decoy.
- **Q5 (root cause).**
  - **(b) and (a) equal:** F4 ignored the named object and there was no edit-reach information; the model made a Unity
    knowledge error (IncludeLayers) and assumed a template edit propagates.
  - **(c):** the decoy template.
  - **(d):** the right file was reached at step 48.
- **Q6 (proposed change).** The same named-object resolution. Add as a cheap companion an **edit-reach note** after any
  prefab edit: `Water.prefab is instanced by 0 prefabs/scenes; objects named Water in Middle_9.prefab are separate
  copies`. **Confidence: medium.**

**Shared failure?** Yes. Qwen A1 also looped with no edits. Frog A1 grepped `Water (18)` at Middle_9.prefab:5797 (step 28), then read
`Play.unity` at line 5797 instead (wrong file) and never fixed it. Even a found name needs to be resolved to file and
line for these models.

---

## Recurring root causes

1. **F4 misdirection (all 6 episodes, harness).**
   - The top-5 never contained the fault.
   - It ranks standing anomalies by keyword overlap: `m_ObjectArgument = {fileID: 0}` (matched on "object", "die") appears
     in both the groundcheck and water lists, alongside equal chest ranges and disabled grass colliders.
   - It ignores the most specific tokens in the failure: `'Water (18)'`, `block of Middle_9`, `missing Middle_6`.
   - It re-ranks the agent's own edit at #1 (Qwen groundcheck, step 41).
   - Both models treat the list as a work queue: in 3 of the 5 episodes with edits, every edit landed on an F4 candidate
     or the F4 #1 code file.
2. **Information the harness holds but does not show (harness):**
   - the exception stack frame (groundcheck)
   - guid-to-path mapping in notes and YAML reads (generation-list)
   - where a named object lives, when it exists only inside block prefabs (water)
   - which instances a prefab edit reaches (water)

   The last three are lookups over the asset graph that F4 already builds. The stack frame needs the Editor's log
   entry, which the current `read_console` strips.
3. **Missing recovery and loop control (harness):**
   - no repair for empty `find_gameobjects` results, `manage_prefabs` on an `.asset`, or `modify_contents` type errors
   - no no-progress note (Qwen water: 50 steps, 0 edits)
   - the fixation note at step 49
   - no check of a written reference
4. **Unity serialization knowledge (model):**
   - component fileID vs GameObject fileID
   - IncludeLayers semantics
   - ProjectSettings location
   - ScriptableObject assets found via a referencing component or .meta guid
   - also, failing to act on evidence already shown (Qwen groundcheck, step 4)
5. **Step budget** is a consequence, not a cause: misdirection used 24-48 steps before the right file (Frog
   generation-list at step 24, Frog water at step 48), or the right file was never reached.

## Proposed harness changes (notes and observations only; ranked)

| # | Change | Tasks | Confidence |
|---|---|---|---|
| 1 | **Named-entity resolution** in run_tests output and F4. Resolve quoted object names, "block of X" and "missing X" to file > object > line. Show values that differ from same-type siblings, or the asset fields that list X's siblings. | water, generation-list (also Frog A1 water) | high (localization) |
| 2 | **Exception-origin note.** Add the first project stack frame for exception failures and console entries, plus null `{fileID: 0}` reference fields on that component with a same-type candidate in the prefab. Use it as the F4 seed. | groundcheck | medium |
| 3 | **Reference resolution and validation.** Map every guid in harness notes and YAML reads to its path. After a YAML edit, resolve new references and flag a type mismatch with siblings or the field type. | generation-list (both models) | high for Frog |
| 4 | **Edit-reach note** after a prefab edit: how many prefab/scene instances inherit it. | water (Frog) | medium |
| 5 | **No-progress note.** After about 15 steps without an edit, or on repeated near-identical searches, restate the failure's named entities and the F4 seeds not yet opened. Also let the fixation note fire on unchanged failures across runs, instead of requiring 2 edits to one file. | water (Qwen), generation-list (Qwen) | medium |
| 6 | **F4 hygiene.** Down-rank candidates whose only evidence is overlap with generic exception words ("object", "reference"), and candidates the agent has already edited. | groundcheck, water | medium |
