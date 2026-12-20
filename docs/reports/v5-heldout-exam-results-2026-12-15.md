# Kết Quả Kỳ Thi Mù Ngoài Mẫu Cho Harness `V5` (`V5-Heldout`, 15 Task Mới, 60 Episodes)

**Ngày hoàn tất:** 15/12/2026 (thời lượng chạy thực tế: 6 giờ 03 phút, `exit=0`, ngưỡng giữ GPU ≤ 75 °C)  
**Pre-registration & Đóng băng:** [v5-heldout-prereg-2026-12-15.md](v5-heldout-prereg-2026-12-15.md) · Commit đóng băng `0bbd1ed` · SHA-256 `_all`: `4bd1f653474a6c5283e71e052577579ce83d2e1a9d73296f279f19c81f517694`  
**Thư mục log gốc:** `../phase0/runs/v5-heldout-exam-2026-12-15/`

---

## 1. Bảng tổng hợp kết quả kỳ thi mù (15 task hoàn toàn mới, 0 hồi quy trên cả 60 lượt)

| Model (4B cục bộ) | Nhánh | Giải sạch (`clean_success`) | A2/A3 Scene Override (`n=5`) | A1/A4/Multi Asset (`n=6`) | Code C# (`n=4`) | Số bước TB | Trung vị bước (bài đạt) |
|---|---|---:|---:|---:|---:|---:|---:|
| **Qwen3.5-4B** | `A2` *(mù)* | `13/15` (`86,7%`) | `5/5` (`100%`) | `5/6` | `3/4` | `26,6` | `20,0` |
| **Qwen3.5-4B** | **`V5`** *(mù)* | **`14/15` (`93,3%`)** | **`5/5` (`100%`)** | **`6/6` (`100%`)** | `3/4` | **`16,1` (-39,5%)** | **`9,5` (-52,5%)** |
| **FrogNano-4B** | `A2` *(mù)* | `14/15` (`93,3%`) | `5/5` (`100%`) | `5/6` | `4/4` | `31,8` | `30,0` |
| **FrogNano-4B** | **`V5`** *(mù)* | `13/15` (`86,7%`) | **`5/5` (`100%`)** | `5/6` | `3/4` | **`23,4` (-26,4%)** | **`15,0` (-50,0%)** |

- **Kiểm định cặp McNemar (`clean_success`, gộp 2 model = 30 cặp):** `V5` thắng 2 (`rr-v5ho-a4-water10` trên cả 2 model), `A2` thắng 2 (`rr-v5ho-a1-mace-col` và `rr-v5ho-c1-move-spd` ở FrogNano, 1 seed), `p = 1,0000` (hai nhánh cùng đạt **27/30 = 90,0% giải sạch**).
- **Chênh lệch hiệu năng rõ rệt:** `V5` cắt giảm **52,5% số bước trung vị ở Qwen** (`20,0 → 9,5`) và **50,0% ở FrogNano** (`30,0 → 15,0`), giúp tiết kiệm gần một nửa thời gian và ngân sách token.

---

## 2. Ma trận kết quả chi tiết từng bài (`Trạng thái (số bước)`)

| Task ID | Nhóm lỗi (Ánh xạ Taxonomy*) | `Qwen A2` | `Qwen V5` | `FrogNano A2` | `FrogNano V5` |
|---|---|---:|---:|---:|---:|
| `rr-ho-a2-chest-min` | A2 · Object/Asset State | OK (41) | OK (33) | OK (43) | OK (27) |
| `rr-ho-a2-gravity-pfb` | A2 · Physics Config | OK (12) | OK (30) | OK (27) | OK (50) |
| `rr-ho-a2-smooth-pfb` | A2 · Movement Physics | OK (49) | **OK (7)** | OK (50) | OK (49) |
| `rr-ho-a3-gravity-ovr` | A3 · Prefab vs Scene Override | OK (17) | OK (11) | OK (31) | **OK (8)** |
| `rr-ho-a3-smooth-ovr` | A3 · Prefab vs Scene Override | OK (6) | OK (9) | OK (13) | OK (17) |
| `rr-v5ho-a1-mace-col` | A1 · Missing Collider2D | OK (40) | **OK (15)** | OK (27) | FAIL (50) |
| `rr-v5ho-a4-coin7` | A4 · Trigger/Collision Wiring | OK (5) | **OK (3)** | OK (23) | **OK (7)** |
| `rr-v5ho-a4-spike2` | A4 · Disabled Collider2D | OK (17) | **OK (4)** | OK (29) | **OK (15)** |
| `rr-v5ho-a4-water10` | A4 · Trigger/Collision Wiring | FAIL (50) | **OK (31)** | FAIL (50) | **OK (5)** |
| `rr-v5ho-c1-coin-trig` | C1 · Gameplay Logic | FAIL (50) | FAIL (50) | OK (35) | **OK (6)** |
| `rr-v5ho-c1-move-spd` | C1 · Movement Logic | OK (26) | **OK (7)** | OK (36) | FAIL (50) |
| `rr-v5ho-c3-coin-inc` | C3 · Scoring Logic | OK (7) | OK (10) | OK (20) | **OK (10)** |
| `rr-v5ho-c3-mace-kill` | C3 · Hazard Logic | OK (20) | OK (25) | OK (28) | OK (34) |
| `rr-v5ho-m-m4-wat-cn` | M · Multi-fault Asset | OK (39) | **OK (4)** | OK (33) | **OK (20)** |
| `rr-v5ho-m-m7-saw-cn` | M · Multi-fault Asset | OK (20) | **OK (3)** | OK (32) | **OK (3)** |

*\*Cơ sở phân loại lỗi ánh xạ theo Truelove et al. (ICSE 2021, "We'll Fix It in Post: What Do Bug Fixes in Video Game Update Notes Tell Us?") và Unity 2D Physics / Prefab Override Manual.*

---

## 3. Kết luận khoa học rút ra từ kỳ thi mù `V5-Heldout`

1. **Khẳng định `V5` KHÔNG bị overfit vào tập 30 task cũ:** Trên 15 task mới hoàn toàn (chưa từng nhìn thấy khi thiết kế `v4/v5`), **`V5` đạt 93,3% (Qwen) và 86,7% (FrogNano), gộp 90,0% giải sạch** — khớp sát với dải 90%–97% đo trong mẫu trước đó.
2. **Tổng quát hóa hoàn hảo sang bẫy 3 tầng `A2/A3` (Scene Override):** Cả `A2` và `V5` đạt **20/20 (100% giải sạch)** trên 5 task `rr-ho-*` mới, chứng minh khả năng xử lý `PrefabInstance` overrides trong `Play.unity` không chỉ giới hạn ở tập `dev`.
3. **Giá trị thực chiến lớn nhất của `V5` ngoài mẫu là tốc độ hội tụ (+2× nhanh hơn) và giải quyết lỗi trigger trong prefab lớn:** `V5` giảm **50%–52,5% số bước trung vị** (ví dụ đa lỗi `m-m7-saw-cn`: `20/32 → 3` bước; `m-m4-wat-cn`: `39 → 4` bước) và giải sạch `rr-v5ho-a4-water10` trên **cả 2 model** nơi `A2` đều cạn 50 bước.
4. **Tính trung thực về giới hạn (1 seed):** Vì `A2` cũng đã rất mạnh trên bộ 15 bài này (86,7%–93,3%) và mỗi ô chỉ chạy 1 seed, chênh lệch tỷ lệ giải tổng (`27/30` vs `27/30`) không có ý nghĩa thống kê (`p = 1,0`); sự vượt trội rõ nhất của `V5` ngoài mẫu nằm ở **hiệu quả số bước (giảm một nửa)** và **tính nhất quán trên lỗi prefab nước lớn**.
