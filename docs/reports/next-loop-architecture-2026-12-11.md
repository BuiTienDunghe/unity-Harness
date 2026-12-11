# Kiến trúc vòng lặp tiếp theo, sau loop pilot Qwen (2026-12-11)

Nguồn số liệu:

- loop pilot Qwen: `baseline` so với `cap_p95`, F2 + C1/C2, 36 cặp, trong `phase0/runs/loop-pilot-dev/`;
- P5, G5, và các báo cáo `mask-v2-offline`, `c1c2-edit-feedback`, `reread-notes-finetune-directions`;
- các script trong `phase0/runs/rescue-calibration-2026-12-11/`:
  - `calibrate_loop_detector.py` → `calibration.json`;
  - `fixation_audit.py`.

Không gọi model. Phần Spark của pilot chưa chạy, nên code harness trên BTD vẫn khoá. Mọi thay đổi nằm ở nhánh
`BTD-rescue-only` (worktree `unity-Harness-rescue`), chưa commit.

## 1. Điều dữ liệu nói (đo được)

**Điều khiển nghĩ theo từng lượt gây hại trong vòng lặp thật.**

`cap_p95` dừng nghĩ rồi chốt 107 lần, tức 7,9% số lượt. So với baseline:

- task asset giải được giảm từ 6/18 xuống 2/18;
- số episode hết lượt tăng từ 10 lên 20;
- thời gian model tăng thêm 85 s mỗi episode.

Lượt chốt (hỏi lại với nghĩ tắt) lặp lại một lời gọi đã có kể từ lần sửa project gần nhất với tần suất cao hơn hẳn lượt
thường:

| Loại lượt | Lặp lại lời gọi cũ |
|---|---|
| Chốt sau bộ phát hiện lặp | 12/18 (67%) |
| Chốt vì vượt ngân sách | 12/87 (14%) |
| Lượt thường | 3,6% |

Phát lại một lượt (G5) không thấy được điều này: chỉ số `acted` tính mọi hành động là tốt, kể cả hành động lặp.

**Baseline còn 18/36 episode thất bại:**

| | Hết 50 lượt | Lượt nghĩ bị cắt | Giải được |
|---|---|---|---|
| Task asset (18) | 8 | 4 | 6 |
| Task code (18) | 2 | 4 | 12 |

**Phần lớn các lần hết lượt ở task asset là bám chết một file.** Nhóm này có 7/8 episode, với 6–11 lần chạy test fail liên
tiếp mà không lần nào pass:

| Task | Số lần sửa vào file sửa nhiều nhất | File |
|---|---|---|
| a3-max-override, 3 seed | 18/18, 16/16, 22/22 | `RedCharacter.cs` |
| a2-jump-prefab, a3-jump-override | 4–11 trên 9–13 lần sửa | `RedRunner.prefab` |

**Lượt bị cắt (8 lượt) đều là cắt khi đang nghĩ thuần**, chưa ra chữ hay lời gọi tool nào, nên cơ chế cứu ở mục 3 phủ được
hết. Trần lợi ích quan sát được nhỏ: trong 8 cặp mà baseline bị cắt, nhánh cap chỉ giải được 2.

**Bộ phát hiện lặp không cần chỉnh** (`calibration.json`):

- `min_chars` gần như không ảnh hưởng gì, vì vòng lặp chỉ lộ ra sau khoảng 6–18k ký tự.
- Với ngưỡng mặc định, trên baseline pilot bộ phát hiện:
  - dừng nhầm 1/1 207 lượt bình thường (0,08%);
  - bắt được 7/8 lượt bị cắt, ở trung vị 18k ký tự.

**Một quy tắc phát hiện bám chết phân biệt tốt** (`fixation_audit.py`):

- Quy tắc kích hoạt khi 3 lần test gần nhất đều fail, và từ lần đầu trong 3 lần đó, ≥ 70% số lần sửa rơi vào một file.
- Số episode kích hoạt:

  | | Thất bại | Giải được | Lượt kích hoạt đầu tiên |
  |---|---|---|---|
  | Pilot baseline (dữ liệu dùng để thiết kế quy tắc) | 8/18 | **0/18** | 11–35 |
  | P5 Qwen (dữ liệu kiểm, không dùng để thiết kế) | 6/21 | 1/15 | 17–47 |
  | P5 Spark | 0/23 | 0/13 | Spark thất bại vì bị cắt trước khi kịp sửa |

## 2. Nguyên tắc thiết kế

1. **Không đụng vào lượt bình thường.** Chỉ can thiệp khi chắc chắn hỏng: lượt bị cắt, vòng lặp thật, hoặc chuỗi lượt
   không tiến triển.
2. **Điều khiển theo episode, không theo lượt.** Thất bại còn lại là một chuỗi sửa → test → fail lặp lại, không phải một
   lượt nghĩ dài. Đây là dạng đuôi nặng ở cấp episode: lý thuyết khởi động lại của Luby áp dụng ở cấp này, không ở cấp
   lượt.
3. **Ràng buộc của thí nghiệm:**
   - trung lập theo điều kiện F, chỉ chép lại điều mà tool của chính model đã cho nó thấy;
   - không thêm tool;
   - ghi chú gắn vào kết quả tool cuối cùng, không thêm tin nhắn user, để giữ prompt cache.
4. **Kiểm trước khi chạy dài:** audit offline → phát lại hoặc kiểm nhiều bước → episode nhắm vào đúng task → toàn bộ tập dev.

## 3. Kiến trúc: ba tầng quanh vòng lặp Leaf không đổi

```
LeafAgent (không đổi)
 └─ ExtendedChatClient
     ├─ Tầng 1  Turn guard: cứu lượt hỏng           [đã code: BTD-rescue-only]
     ├─ Tầng 2  Progress monitor: sổ tiến độ + phát hiện bám chết   [mới]
     └─ Tầng 3  Fold-on-stall: gấp chu trình hỏng   [tùy chọn, sau Tầng 2]
 └─ ExtendedLeafEnvironment: C1/C2 (đã có)
```

| Tầng | Nhắm vào (baseline pilot) | Cơ chế | Trung lập F | Trạng thái và cách kiểm |
|---|---|---|---|---|
| 1. Turn guard | 8 episode bị cắt (4 asset, 4 code) | Nhánh `cut_only`: chỉ chốt lượt bị cắt thật, hỏi y như P5 cho tới lúc đó. Nhánh `rescue`: thêm bộ phát hiện lặp mặc định. Cả hai hỏi lại khi lượt chốt lặp một lời gọi kể từ lần sửa gần nhất | Có (chỉ đụng tới nghĩ) | **Đã code và test** (12 test mới). Kiểm: phát lại 17 trạng thái `pre_cut` Qwen và 20 trạng thái Spark, xem `repeats_call` |
| 2. Progress monitor | 8 episode hết lượt ở asset + 2 ở code | Sổ tất định chép từ output tool: số lần sửa mỗi file, chuỗi trạng thái test. Khi quy tắc bám chết kích hoạt, gắn một ghi chú vào kết quả tool cuối, chỉ nêu sự kiện ("3 lần test fail liên tiếp sau 4 lần sửa, đều vào X") cùng một câu chiến lược chung, giống hệt nhau ở mọi F | Có, nếu ghi chú chỉ dùng sự kiện model đã thấy và không nêu vị trí nào khác | **Giả thuyết.** Audit offline đã có (mục 1). Kiểm: episode trên các task kích hoạt, 3 seed. Episode không kích hoạt thì giống baseline, nên kiểm "không hại" rất rẻ |
| 3. Fold-on-stall | Bám chết vẫn còn sau ghi chú | Gấp chu trình hỏng (Read, Edit, kết quả test lặp lại) thành dòng tóm tắt trong sổ, giống context folding hay khởi động lại có nhớ | Có, như Tầng 2 | **Giả thuyết, ưu tiên thấp.** Mask theo chu kỳ không phải đòn bẩy cho Qwen (`mask-v2-offline`). Chỉ gấp khi bám chết, nên hiếm |

**Đo lường đi kèm:**

- **Chỉ số theo episode:**
  - `repeats_call` (đã thêm vào replay);
  - mức tập trung của các lần sửa;
  - chuỗi test fail dài nhất;
  - lượt kích hoạt.
- **Ghép cặp sạch hơn.** Trong pilot, chỉ 12/21 cặp còn giống nhau tới lần can thiệp đầu tiên, và 4/15 cặp không có can thiệp
  nào giống hệt nhau. Cần:
  - chuẩn hoá các phần output tool không tất định (thời gian, timestamp);
  - đo nhiễu nền bằng một lượt A/A.

## 4. Không làm, và lý do

| Hướng | Lý do |
|---|---|
| Trần nghĩ theo lượt (`cap_p95`) | Pilot thua: asset 6/18 → 2/18, thời gian +85 s/ep |
| Mask v1/v2, strip | `mask-v2-offline`; G5 |
| Chốt mềm | Mỗi lần chốt chỉ tốn khoảng 6,9 s trên L4, tổng khoảng 20 s/ep; lượt kế tiếp không phải đọc lại prompt |
| Chặn chạy test thừa | Chỉ 0–1 lần mỗi episode trong pilot |
| Tool tìm asset | Thêm tool bị cấm; định vị là việc của F3/F4, tức chính biến của thí nghiệm |
| Đổi Leaf thành quy trình cố định (kiểu Agentless) | Đổi đối tượng nghiên cứu |

## 5. Thứ tự

1. Chạy xong phần Spark của pilot trên harness đã khoá.
2. Gộp `BTD-rescue-only` (cần duyệt commit). Phát lại `cut_only` và `rescue` trên các trạng thái `pre_cut`, khoảng 20–40
   phút trên L4.
3. Code Tầng 2: sổ tiến độ, quy tắc bám chết, ghi chú, unit test. Audit lại quy tắc trên mọi run đã có.
4. Chạy episode nhắm vào các task kích hoạt; sau đó chạy toàn bộ dev, ghép cặp, kèm A/A.
5. Tầng 3 chỉ làm nếu Tầng 2 còn để sót bám chết.

## Nguồn

- Shinn et al., *Reflexion* (NeurIPS 2023): https://arxiv.org/abs/2303.11366
- Yang et al., *SWE-agent: Agent-Computer Interfaces* (NeurIPS 2024): https://arxiv.org/abs/2405.15793
- Xia et al., *Agentless* (2024): https://arxiv.org/abs/2407.01489
- Sun et al., *Context-Folding* (ICML 2026): https://arxiv.org/abs/2510.11967
- Gloaguen et al., *Coding Agents Don't Know When to Act* (ICML 2026): https://arxiv.org/abs/2605.07769
- Luby, Sinclair, Zuckerman, *Optimal speedup of Las Vegas algorithms* (IPL 1993)
