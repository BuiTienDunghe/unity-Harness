# Verifier validation (headless backend)

Measured without any language model. `null` = agent does nothing, `oracle` = gold fix, `altN` = an alternative correct fix. Target tests marked *not evaluated* need the Unity backend.

| task | kind | visible catches mutant | null rejected | oracle accepted | alt accepted | not evaluated here |
|---|---|---|---|---|---|---|
| a1-player-missing-health | asset | yes | yes | yes | – | SceneStartsAndSpawnsPlayerWithHealth |
| a2-coin-prefab-unassigned | asset | yes | yes | yes | – | WalkingOntoCoinScoresInScene |
| a3-coin-value-zero | asset | yes | yes | yes | – | WalkingOntoCoinScoresInScene |
| c1-collision-inverted | code | yes | yes | yes | yes | – |
| c2-damage-zero | code | yes | yes | yes | yes | – |
| c3-win-check-removed | code | yes | yes | yes | yes | – |
| c4-health-negative | code | yes | yes | yes | yes | – |
| c5-cooldown-not-reset | code | yes | yes | yes | – | – |
| f1-coin-scoring | feature | yes | yes | yes | – | – |
| f2-dead-cannot-attack | feature | yes | yes | yes | yes | – |

Mutants caught by the visible verifier: 10/10. Null fix rejected by the hidden evaluator: 10/10. Gold fix accepted: 10/10. Alternative correct fixes accepted: 5/5 (false rejections: 0).

## Localizer quality on the unfixed mutant (no agent)

Hit@k = one of the first k locations returned is in the task's valid fault set. *fine* = method for code, GameObject+component(+field) for assets.

| task | kind | F3 hit@1 | F3 hit@5 | F4 hit@1 | F4 hit@5 | F3 asset hit@5 | F4 asset hit@5 |
|---|---|---|---|---|---|---|---|
| a1-player-missing-health | asset | yes | yes | yes | yes | no | yes |
| a2-coin-prefab-unassigned | asset | no | no | yes | yes | no | yes |
| a3-coin-value-zero | asset | no | no | yes | yes | no | yes |
| c1-collision-inverted | code | yes | yes | yes | yes | – | – |
| c2-damage-zero | code | no | yes | no | yes | – | – |
| c3-win-check-removed | code | no | yes | no | yes | – | – |
| c4-health-negative | code | yes | yes | yes | yes | – | – |
| c5-cooldown-not-reset | code | no | yes | no | yes | – | – |
| f1-coin-scoring | feature | no | yes | no | yes | – | – |
| f2-dead-cannot-attack | feature | yes | yes | yes | yes | – | – |

code: F3 hit@1 40%, hit@5 100%; F4 hit@1 40%, hit@5 100% (n=5)

asset: F3 hit@1 33%, hit@5 33%; F4 hit@1 100%, hit@5 100% (n=3)

feature: F3 hit@1 50%, hit@5 100%; F4 hit@1 50%, hit@5 100% (n=2)
