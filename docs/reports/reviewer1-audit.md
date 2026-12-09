# Reviewer-1 Audit Report — 42 RedRunner Tasks (12 dev + 30 test)

> Kiểm tra tự động rò rỉ đáp án (tên file `.cs`/`.prefab`/`.asset`, tên Component, tên SerializedField từ `tests/expected.json`) trên toàn bộ 42 file `instruction-unity.md`, kèm tóm tắt triệu chứng để Reviewer-1 ký duyệt.
**Tổng kết:** `42/42` tasks **PASS** (0 rò rỉ file `.cs`/`.prefab`/component/field).


| # | Task | Split | Kind | Family | Leak Check | Tóm tắt triệu chứng (`instruction-unity.md`) |
|---:|---|---|---|---|---|---|
| 1 | `rr-dev-a2-chest-narrow` | dev | asset | A2 | **PASS** | Bug report: One of the chests in the levels always drops exactly 4 coins. Chests are meant to drop 4 or 5. |
| 2 | `rr-dev-a2-generate-range` | dev | asset | A2 | **PASS** | Bug report: During a run, the level is generated only about 100 units ahead of the runner (watch the Scene vie |
| 3 | `rr-dev-a2-jump-prefab` | dev | asset | A2 | **PASS** | Bug report: The runner's jump has become much lower. It barely leaves the ground and can no longer clear the g |
| 4 | `rr-dev-a3-jump-override` | dev | asset | A3 | **PASS** | Bug report: The runner's jump has become much lower. It barely leaves the ground and can no longer clear the g |
| 5 | `rr-dev-a3-max-override` | dev | asset | A3 | **PASS** | Bug report: The runner never speeds up during a run. It should accelerate from its starting speed towards its  |
| 6 | `rr-dev-a3-run-override` | dev | asset | A3 | **PASS** | Bug report: The runner starts every run far too fast, faster than its top speed of 9. |
| 7 | `rr-dev-c1-air-jump` | dev | code | C1 | **PASS** | Bug report: The runner can jump again in mid-air, so pressing Jump repeatedly lets it climb into the sky. |
| 8 | `rr-dev-c1-no-jump` | dev | code | C1 | **PASS** | Bug report: Pressing Jump does nothing: the runner never leaves the ground. |
| 9 | `rr-dev-c1-spike-normal` | dev | code | C1 | **PASS** | Bug report: Landing on spikes no longer kills the runner. |
| 10 | `rr-dev-c2-chest-range` | dev | code | C2 | **PASS** | Bug report: The chests placed in the levels sometimes drop 6 coins. A chest is meant to drop 4 or 5. |
| 11 | `rr-dev-c2-fall-threshold` | dev | code | C2 | **PASS** | Bug report: Falling off the level no longer ends the run: the runner keeps falling below the level instead of  |
| 12 | `rr-dev-c2-generate-range` | dev | code | C2 | **PASS** | Bug report: During a run, the level is generated only about 100 units ahead of the runner (watch the Scene vie |
| 13 | `rr-test-a1-chest-coin-ref` | test | asset | A1 | **PASS** | Bug report: Touching one of the chests in the levels logs an error and no coins come out. |
| 14 | `rr-test-a1-coin-extra-collider` | test | asset | A1 | **PASS** | Bug report: Some coins count twice when the runner collects them. |
| 15 | `rr-test-a1-groundcheck-ref` | test | asset | A1 | **PASS** | Bug report: Pressing Play fills the console with NullReferenceExceptions, and the runner cannot play. |
| 16 | `rr-test-a1-saw-collider` | test | asset | A1 | **PASS** | Bug report: The runner can run straight through one of the saws without being harmed. |
| 17 | `rr-test-a1-spike-collider` | test | asset | A1 | **PASS** | Bug report: The runner can stand on one of the spike strips without dying. |
| 18 | `rr-test-a4-chest-trigger` | test | asset | A4 | **PASS** | Bug report: One chest no longer opens when the runner touches it. |
| 19 | `rr-test-a4-coin-disabled` | test | asset | A4 | **PASS** | Bug report: One coin in the levels cannot be collected. |
| 20 | `rr-test-a4-generation-list` | test | asset | A4 | **PASS** | Bug report: One kind of terrain section never appears in the game any more. |
| 21 | `rr-test-a4-saw-disabled` | test | asset | A4 | **PASS** | Bug report: One saw no longer harms the runner: the runner passes straight through it. |
| 22 | `rr-test-a4-saw-inactive` | test | asset | A4 | **PASS** | Bug report: One of the saws is missing from its terrain section. |
| 23 | `rr-test-a4-start-coin-flag` | test | asset | A4 | **PASS** | Bug report: One of the first coins of every run cannot be collected: the runner passes through it and the coin |
| 24 | `rr-test-a4-water-trigger` | test | asset | A4 | **PASS** | Bug report: One stretch of water no longer kills the runner; the runner can even stand on it. |
| 25 | `rr-test-a5-chest-event` | test | asset | A5 | **PASS** | Bug report: Chests open their lid but never release any coins, and the console shows an error each time. |
| 26 | `rr-test-a5-ground-tag` | test | asset | A5 | **PASS** | Bug report: At the start of every run the runner cannot jump; the game acts as if the runner were in the air. |
| 27 | `rr-test-c3-coin-collider` | test | code | C3 | **PASS** | Bug report: Coins can be collected more than once: touching a coin that was already collected counts it again. |
| 28 | `rr-test-c3-mace-cleanup` | test | code | C3 | **PASS** | Bug report: Restarting after a long run logs MissingReferenceException errors in the console. |
| 29 | `rr-test-c3-reset-dead` | test | code | C3 | **PASS** | Bug report: After a game over, pressing restart does not start a new run: the runner is still dead. |
| 30 | `rr-test-c3-reset-event` | test | code | C3 | **PASS** | Bug report: After a game over, pressing restart does not start a new run: the runner is still dead. |
| 31 | `rr-test-c3-saw-kill` | test | code | C3 | **PASS** | Bug report: Saws no longer kill the runner. |
| 32 | `rr-test-c3-score-event` | test | code | C3 | **PASS** | Bug report: The score never changes during a run. |
| 33 | `rr-test-c3-terrain-reset` | test | code | C3 | **PASS** | Bug report: After a restart the level does not begin again from its first section. |
| 34 | `rr-test-c3-water-die` | test | code | C3 | **PASS** | Bug report: Water no longer kills the runner. |
| 35 | `rr-test-c4-chest-ignore` | test | code | C4 | **PASS** | Bug report: Coins dropped by a chest cannot be picked up for several seconds after they come out. They should  |
| 36 | `rr-test-c4-end-delay` | test | code | C4 | **PASS** | Bug report: After the runner dies, the end screen appears after only half a second. It should appear after a 1 |
| 37 | `rr-test-cc-chest-param` | test | code | CC | **PASS** | Bug report: Chests no longer open when the runner touches them. |
| 38 | `rr-test-cc-ground-layer` | test | code | CC | **PASS** | Bug report: The runner can never jump: the game always treats it as being in the air. |
| 39 | `rr-test-m-chest-water` | test | asset | M | **PASS** | Bug report: In one section, touching the chest logs an error instead of dropping coins, and the water there do |
| 40 | `rr-test-m-list-saw` | test | asset | M | **PASS** | Bug report: One kind of terrain section never appears any more, and in another section a saw is missing. |
| 41 | `rr-test-m-saw-coin` | test | asset | M | **PASS** | Bug report: In one section of the level, a saw does not harm the runner and a coin there cannot be collected. |
| 42 | `rr-test-m-start-water-coin` | test | asset | M | **PASS** | Bug report: Right at the start of a run, the water does not kill the runner and one of the first coins cannot  |
