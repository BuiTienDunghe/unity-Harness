# Đăng Ký Trước (Pre-Registration): Kỳ Thi Mù Ngoài Mẫu Cho Harness `V5` (C1)

**Ngày chốt & đóng băng:** 15/12/2026  
**Commit harness đóng băng:** `0bbd1ed933328e5e5e660a32f1dc9fe158853608` (nhánh `BTD`)  
**Bộ task mù:** `tasks/redrunner-heldout-v5` (`15` task, `9` Asset + `6` Code/Multi)  
**SHA-256 tổng (`HASHES.json -> _all`):** `4bd1f653474a6c5283e71e052577579ce83d2e1a9d73296f279f19c81f517694`  
**Cổng kiểm toán Verifier Gate:** **15/15 PASS** (`fault` FAIL đúng target tests, `visible` FAIL, `gold`/`alt` PASS sạch, `near-miss` FAIL; log tại `../phase0/runs/v5-heldout-gate` & `v5-heldout-gate-fix`).

---

## 1. Cam kết chống rò rỉ dữ liệu
1. Từ thời điểm chốt file này, **không sửa bất kỳ dòng code nào của `frognano/harness/`** trước khi hoàn tất đủ 60 episodes của kỳ thi mù.
2. Toàn bộ 15 task mới đều nằm trên các **block prefab (`Middle_1`, `Middle_2`, `Middle_4`, `Middle_7`, `Middle_10`)**, **field (`m_RunSmoothTime`, `m_GravityScale`, `m_MinimumCoins`)** và **dòng code C#** chưa từng xuất hiện trong 12 bài `dev` hay 30 bài `test` cũ.
3. Chạy đúng **1 lần duy nhất**, báo cáo nguyên vẹn số liệu đạt được dù `V5` cao hơn, ngang bằng hay thấp hơn `A2`.

## 2. Danh sách 15 task mù (`tasks/redrunner-heldout-v5`)

| # | Task ID | Họ lỗi | Phân loại | Tệp lỗi gốc (rời với 42 bài cũ) |
|---:|---|---|---|---|
| 1 | `rr-ho-a2-chest-min` | A2 | Asset | `Middle_9.prefab` (`m_MinimumCoins=5`) |
| 2 | `rr-ho-a2-gravity-pfb` | A2 | Asset | `RedRunner.prefab` (`Rigidbody2D.m_GravityScale=4`) |
| 3 | `rr-ho-a2-smooth-pfb` | A2 | Asset | `RedRunner.prefab` (`m_RunSmoothTime=60`) |
| 4 | `rr-ho-a3-gravity-ovr` | A3 | Asset (Scene override) | `Play.unity` (`m_GravityScale=4` override) |
| 5 | `rr-ho-a3-smooth-ovr` | A3 | Asset (Scene override) | `Play.unity` (`m_RunSmoothTime=60` override) |
| 6 | `rr-v5ho-a1-mace-col` | A1 | Asset | `Middle_1.prefab` (xóa collider `Mace`) |
| 7 | `rr-v5ho-a4-coin7` | A4 | Asset | `Middle_7.prefab` (`Coin` #2 `m_UseOnTriggerEnter2D=0`) |
| 8 | `rr-v5ho-a4-spike2` | A4 | Asset | `Middle_2.prefab` (`Spike` #1 collider `m_Enabled=0`) |
| 9 | `rr-v5ho-a4-water10` | A4 | Asset | `Middle_10.prefab` (`Water` #1 `m_IsTrigger=0`) |
| 10 | `rr-v5ho-c1-coin-trig` | C1 | Code C# | `Coin.cs` (đảo điều kiện `OnTriggerEnter2D`) |
| 11 | `rr-v5ho-c1-move-spd` | C1 | Code C# | `RedCharacter.cs` (`Move` dùng `m_RunSpeed` thay `m_CurrentRunSpeed`) |
| 12 | `rr-v5ho-c3-coin-inc` | C3 | Code C# | `Coin.cs` (`m_Coin.Value += 2` thay `++`) |
| 13 | `rr-v5ho-c3-mace-kill` | C3 | Code C# | `Mace.cs` (xóa `Kill(character)` trong `OnCollisionEnter2D`) |
| 14 | `rr-v5ho-m-m4-wat-cn` | M | Multi-fault (Asset) | `Middle_4.prefab` (`Water` #0 trigger=0 + `Coin` #3 flag=0) |
| 15 | `rr-v5ho-m-m7-saw-cn` | M | Multi-fault (Asset) | `Middle_7.prefab` (`Saw` #1 inactive + `Coin` #0 collider disabled) |

## 3. Thiết kế chạy & Chỉ số báo cáo
- **Ma trận:** 2 nhánh (`A2` theo `configs/v5-heldout-a2.yaml` vs `V5` theo `configs/v5-heldout-v5.yaml`) × 2 model (`qwen3.5-4b`, `frognano-4b`) × 15 task × 1 seed = **60 episodes**.
- **Chỉ số chính:** Tỷ lệ **giải sạch (`clean_success`)** tổng, tách riêng **Asset (11 bài gồm 2 Multi-Asset)** vs **Code C# (4 bài)**, số bước trung vị, và thời gian suy luận LLM.
- **Lệnh chạy 1 bước:**
  ```powershell
  .\scripts\run_v5_heldout_exam.ps1
  ```
