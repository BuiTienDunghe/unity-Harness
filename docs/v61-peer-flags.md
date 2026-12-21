# v61-peer flags (2026-12-22)

Three `unity.*` flags, all default off, all on in `configs/v61-heldout.yaml` and
`configs/v61-full.yaml`. They come from the failure catalogue of 19 non-real-clean episodes
(v5 test-30, v5 held-out, v6+r held-out; Qwen3.5-4B and FrogNano-4B): localisation is not the
bottleneck, repair is. No new tools; the harness only adds text to existing results. Nothing
reads the original game, solutions, gold patches or Strong tests at run time.

Plumbing: the flags are set once per episode by `LeafExtension.environment` through
`frognano/harness/leaf_unity/peer_flags.py` (`peer_flags.configure(unity)`), and read where
they act (the F4 graph, the checks, the environment). `toolbox.py` is unchanged. Every
episode of a run has the same config, so the module-level values are the same for all
threads (`max_workers: 2` in v61-full).

## unity.referenced_duplicate_filter (code_asset_graph.py)

F4's "Likely locations" ranked "duplicate BoxCollider2D attached" on `Coin Rigidbody2D.prefab`
first in several failures. That second collider is by design: `Coin.m_SecondCollider2D`
points to it. With the flag, a duplicate collider type on an object is not flagged when every
collider of that type on the object is the target of an in-file `{fileID: N}` in a
MonoBehaviour field of the file. A collider added by a fault is not referenced, so
`Coin (39)` in `rr-test-a1-coin-extra-collider` stays flagged.

`Start.prefab` GrassMid (1): its six BoxCollider2D are identical and none is referenced; this
flag does not cover it. The v6 `anomaly_peer_filter` (stack of 3+ identical colliders) does,
and it is already on in v61; offline, no `Start.prefab` duplicate is in any top-5.

Offline (no Unity; `PYTHONHASHSEED=0`; v61 F4 setting `shared_anomalies` +
`anomaly_peer_filter`; failure inputs parsed from the recorded pretest blocks; gold =
`expected.json` fault locations; script in the session scratchpad, `eval_a.py`):

| set | tasks | rank better | worse | same | decoy in top-5 before -> after |
|---|---|---|---|---|---|
| dev + test (tasks/redrunner) | 42 | 7 | 0 | 35 | 14 -> 0 |
| held-out (ho + v5ho) | 15 | 3 | 0 | 12 | 6 -> 0 |

Rank changes (before -> after): dev-c2-chest-range 4->3, test-a1-groundcheck-ref 4->3,
test-a4-chest-trigger 19->18, test-c3-coin-collider 2->1, test-c4-chest-ignore 19->18,
test-cc-chest-param 12->11, test-cc-ground-layer 190->189; held-out v5ho-a4-water10 43->42,
v5ho-c1-coin-trig 5->4, v5ho-c3-coin-inc 2->1. The genuine `Coin (39)` duplicate is still in
the top-5 of coin-extra-collider (rank 1 both). c3-terrain-reset: 3 -> 3 (its live decoy was
GrassMid, see above).

## unity.peer_component_template (peer_template.py, consistency.py)

`rr-v5ho-a1-mace-col`: the PolygonCollider2D of a Mace in Middle_1.prefab was removed. The
checks already said that 9 of 9 Mace peers point to an object in their file; Qwen re-added a
PolygonCollider2D whose default points (traced from the sprite) differ from the hand-made
shape, and the hazard test still failed. With the flag, under the first shown check of the
shapes "Class.field is a fileID that is not in the file", "... points to fileID N, which is
not in the file" or "has no <Type>" (peers have one), the harness shows the component the
peers have there: from peers with the same object name ("Mace 256", not the larger "Mace")
if any, else the most common body among at least 2 peers. Bookkeeping, physics-layer,
sprite-tiling and m_AutoTiling fields are left out. A GameObject, Transform, RectTransform or
MonoBehaviour target is never shown. A body over 25 lines / 1200 chars is not shown in part;
only the file is named. The template is outside the 2200-char checks budget and adds no
`- ` finding line.

Offline (57 tasks with recorded failures, checks with `finding_fixes` + `strict_checks`
as in v61, `eval_b.py`): the template appears on 4 faulted tasks (test-a1-saw-collider,
test-a1-spike-collider, test-m-start-water-coin, v5ho-a1-mace-col; under a "has no <Type>"
finding for the first three, under the "Mace.m_Collider2D is a fileID that is not in the
file" finding for mace-col). Compared with the removed component in the clean game (offline
only), the shown values are equal in all 4 once m_AutoTiling is left out on both sides: for
mace-col the 8-point "Mace 256" shape of `Prefabs/Enemies/Mace 256.prefab`, not the 11-point
shape that 8 of the 9 Mace peers have. For spike-collider and start-water-coin the removed
component had m_AutoTiling 1 (a tiled sprite in a block) and the shown peer, the prefab under
Prefabs/Enemies, has 0; the template leaves the field out, so the model keeps whatever the
re-added component gets. Risk: both tasks were already solved by both models; the template
changes their prompt. The same failures on the clean project: 0
templates. The flag never removes or changes a line of the section (57 of 57).

## unity.compensation_note (compensation.py, environment.py)

`rr-ho-a2-gravity-pfb` (4 of the 19 failures): the fault set `m_GravityScale` 1.5 -> 4 on the
runner's Rigidbody2D; the models raised `RedCharacter.m_JumpStrength` 12 -> 20 instead. With
the flag, the YAML files under Assets/ (not Tests) are snapshot before the agent's first tool
call. At the first all-green run of a whole mode (no `test_names`), each top-level number
that changed by more than 30 % is looked at: numbers on other components of the same
GameObject that the agent left alone and that lie beyond the range of that field on at least
5 other components of the type (by more than half of max(range, |bound|)) are named, at most
two lines:

    [harness] You changed RedCharacter.m_JumpStrength a lot (12 -> 20) to make the tests pass.
    Rigidbody2D.m_GravityScale = 4 on the same object (Assets/Prefabs/RedRunner.prefab) is
    unusual in this project (the other 31 Rigidbody2D components have 0 to 1). If that value
    is the real defect, fix it and undo your change to m_JumpStrength.

Enum, flag and id fields (m_BodyType, m_Constraints, m_Layer, ...) and 0/1 toggles are
skipped. Changes made in C# (a default value) are not seen. The hook is in
`ExtendedLeafEnvironment.execute`, after the run_tests result.

Offline on the final states (kept assets) of the 150 recorded episodes of the failure
analysis (`eval_c.py`): fires in 0 of 118 real-clean episodes (5 of them have a >30 % change,
no outlier next to it), in 5 of 6 gravity-pfb episodes (all broken), and in no other
episode. The sixth gravity-pfb episode (FrogNano, v5-HO) also set m_GravityScale 4 -> 1 (not
back to 1.5), so no outlier was left. The final state stands in for the state at the first green run.

## Not done

- A `manage_components` add result does not get the template (would need toolbox.py).
- No live run.
