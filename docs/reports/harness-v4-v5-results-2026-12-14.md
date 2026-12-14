# Kết quả harness v4 và v5, so với kỳ thi và Leaf gốc (14/12/2026)

Báo cáo này gộp các lượt chạy sau kỳ thi: v4 (mục kiểm nhất quán, commit `867d8b0`) và v5 (lệnh sửa sẵn, chặn Edit YAML,
ghi chú khi chạy test, commit `391057c`), cả hai model, trên đúng 30 task test của kỳ thi, 1 seed mỗi ô.

**Trong mẫu.** Luật v4 và v5 được viết sau khi đọc log của chính 30 task này, nên số v4/v5 cao hơn số sẽ đo được trên
task mới. A0, A1, A2 là số của kỳ thi (`docs/reports/exam-analysis-2026-12-14.md`), tính lại cùng quy tắc chấm: giải =
reward 1.0 (mọi test đích qua), sạch = không hồi quy, episode Ollama dừng vì lặp token tính là không giải.

Các phiên bản:

| Nhánh | Harness | Cấu hình |
|---|---|---|
| A0 | Leaf gốc của paper, không tool Unity (chỉ chạy với Qwen theo thiết kế kỳ thi) | `exam-a0-leaf-original.yaml` |
| A1 | Leaf-Unity + F4, lớp agent tắt | `exam-a1-unity-f4.yaml` |
| A2 | Harness đầy đủ của kỳ thi (M1–M6), commit `1735579` | `exam-a2-full.yaml` |
| v4 | A2 + `consistency`, `error_hints`, `read_annotations` | `configs/v4-full.yaml` |
| v5 | v4 + `yaml_edit_guard`, `finding_fixes`, `strict_checks`, `new_failure_note`, `pass_note` | `configs/v5-full.yaml` |

Mọi tuỳ chọn mới đều là cờ `unity.*` mặc định tắt; ý nghĩa các cờ cũ không đổi.

## 1. Thông số qua các phiên bản

### Qwen3.5-4B

| Chỉ số | A0 gốc | A1 | A2 | v4 | v5 |
|---|---:|---:|---:|---:|---:|
| Giải / 30 | 6 (20%) | 14 (47%) | 20 (67%) | 26 (87%) | **27 (90%)** |
| Sạch | 6 | 14 | 19 | 24 | **27** |
| Bước TB | 28,7 | 32,5 | 30,5 | 23,8 | **15,0** |
| Bước đến khi giải (trung vị) | 11,5 | 17,5 | 19 | 13 | **7** |
| Thời gian/episode (trung vị) | 327 s | 425 s | 442 s | 344 s | 275 s |
| Thời gian LLM/episode (trung vị) | 113 s | 124 s | 118 s | 81 s | **41 s** |
| Lượt sau khi đã qua hết test (tổng) | – | 94 | 72 | 73 | **28** |
| Lượt bị cắt (vượt 8192 token hoặc lặp token) | 10 | 8 | 0 | 0 | 0 |
| Lỗi tool | 3% | 5% | 8% | 5% | 5% |
| Context đỉnh (trung vị, token) | 43432 | 47593 | 27216 | 21055 | **14250** |
| Episode trượt theo lý do dừng | vượt token/lượt 9, hết 50 bước 7, tự dừng khi chưa sửa đúng 6, đầy context 1, lặp token 1 | vượt token/lượt 8, hết 50 bước 7, tự dừng 1 | hết 50 bước 10 | hết 50 bước 4 | hết 50 bước 3 |

### FrogNano-4B

| Chỉ số | A1 | A2 | v4 | v5 |
|---|---:|---:|---:|---:|
| Giải / 30 | 17 (57%) | 21 (70%) | 28 (93%) | **29 (97%)** |
| Sạch | 17 | 20 | 27 | **28** |
| Bước TB | 42,2 | 35,8 | 28,5 | **18,7** |
| Bước đến khi giải (trung vị) | 40 | 32 | 29 | **15** |
| Thời gian/episode (trung vị) | 536 s | 538 s | 516 s | 363 s |
| Thời gian LLM/episode (trung vị) | 157 s | 215 s | 165 s | **82 s** |
| Lượt sau khi đã qua hết test (tổng) | 222 | 156 | 181 | **58** |
| Lượt bị cắt | 0 | 0 | 0 | 0 |
| Lỗi tool | 4% | 3% | 3% | 4% |
| Context đỉnh (trung vị, token) | 43528 | 39695 | 31680 | **17125** |
| Episode trượt theo lý do dừng | hết 50 bước 13 | hết 50 bước 9 | hết 50 bước 2 | hết 50 bước 1 |

Tổng thời gian chờ GPU hạ nhiệt ≤ 2 phút ở mọi lượt (mức tạm dừng: kỳ thi 82/80 °C, v4 80 °C, v5 75 °C), nên thời gian so
được giữa các lượt. Thời gian/episode gồm cả khởi động Unity Editor và chấm; A0 không mở Editor trong episode nên nhanh hơn
dù sửa mù (không chạy được test).

### Mỗi bước nâng cấp (McNemar chính xác, số task giải)

| Bước | Qwen: chỉ bản mới / chỉ bản cũ, p | Frog: chỉ bản mới / chỉ bản cũ, p |
|---|---|---|
| A0 → A1 (tool Unity + F4) | 11 / 3, p = 0,057 | – |
| A1 → A2 (lớp agent) | 7 / 1, p = 0,070 | 6 / 2, p = 0,29 |
| A2 → v4 (mục kiểm nhất quán) | 6 / 0, p = 0,031 | 9 / 2, p = 0,065 |
| v4 → v5 | 4 / 3, p = 1,0 | 2 / 1, p = 1,0 |
| A0 → v5 (Qwen), A1 → v5 (Frog) | 21 / 0, p < 0,001 | 12 / 0, p < 0,001 |

v5 so với A2 của kỳ thi: Qwen 8 / 1 (p = 0,039), Frog 9 / 1 (p = 0,021). Số bước v5 so với v4 giảm có ý nghĩa (Wilcoxon
theo cặp trên 30 task: Qwen p = 0,022, Frog p = 0,002).

**Đọc.** Tỉ lệ giải tăng chủ yếu ở A0 → A1 → A2 → v4. Từ v4 lên v5 số task giải không đổi ngoài nhiễu của 1 seed; v5 làm
cùng việc nhanh hơn: số bước, thời gian LLM và context đều giảm khoảng một nửa. Ở Leaf gốc, Qwen trượt vì nhiều lý do
(suy nghĩ vượt 8192 token, sửa mù rồi tự dừng); từ A2 trở đi mọi lần trượt đều là hết 50 bước, và số lần đó giảm dần.

## 2. v5: phần nào có tác dụng

Chia 30 task theo tiêu chí cố định **trước** khi chạy: pretest có lệnh sửa sẵn (Fix) hay không (12 task có, 18 không).

| Model | Nhóm | Giải v4 → v5 | Sạch v4 → v5 | Bước TB v4 → v5 | Wilcoxon bước, p |
|---|---|---|---|---|---|
| Qwen | có Fix (12) | 8 → 12 | 8 → 12 | 30,8 → 11,2 | 0,012 |
| Qwen | không Fix (18) | 18 → 15 | 16 → 15 | 19,1 → 17,6 | 0,53 |
| Frog | có Fix (12) | 11 → 12 | 10 → 12 | 30,7 → 16,0 | 0,004 |
| Frog | không Fix (18) | 17 → 17 | 17 → 16 | 27,1 → 20,5 | 0,12 |

- **`finding_fixes`: toàn bộ phần tăng số task giải.** Mọi episode có Fix ở pretest đều có một Edit thành công trùng
  nguyên văn lệnh Fix (Qwen 11/11, Frog 12/12) và đều giải được. Ở các task không có Fix, v5 không tốt hơn v4.
- **`pass_note`: an toàn, giảm lượt thừa.** Cả 55 episode có ghi chú này kết thúc là lời giải sạch; lượt sau khi qua hết
  test 73 → 28 (Qwen), 181 → 58 (Frog).
- **`new_failure_note`: chưa thấy lợi ích.** Bật 5 lần, không lần nào model hoàn tác đúng (2 lần thêm lại component mới
  mang giá trị mặc định, 3 lần sửa tiếp chỗ khác).
- **`yaml_edit_guard`: hầu như không được dùng** (2 lần danh sách mỗi model, 0 lần từ chối), vì lệnh Fix đã đưa model tới
  một Edit duy nhất trước khi nó thử dòng chung.
- **`strict_checks`: không có bằng chứng** theo hướng nào.

Cả 6 task trượt ở v4 đều giải ở v5: 5 nhờ lệnh Fix (Qwen `a1-groundcheck-ref`, `a4-water-trigger`, `m-chest-water`,
`m-start-water-coin`; Frog `a1-chest-coin-ref`), Frog `a5-chest-event` do lấy mẫu (không cơ chế v5 nào bật).

### Task v4 giải mà v5 trượt hoặc có hồi quy

Pretest của các episode này giống hệt v4 từng ký tự, nên với 1 seed không tách được lấy mẫu khỏi tác động của v5.

| Task | Model | Chuyện gì xảy ra |
|---|---|---|
| `c3-coin-collider` | cả hai | Lỗi trong code (`Coin.Collect`). Mục đầu của F4 là mồi "duplicate BoxCollider2D" trên `Coin Rigidbody2D.prefab`, trong khi hai collider đó là cố ý. Cả hai model xoá collider rồi không gỡ lại được. Task này đã giải ở cả 4 lượt trước |
| `a4-generation-list` | Qwen | Mục kiểm nêu đúng dòng cần thêm; model chép nhầm fileID, ghi chú sau Edit báo sai nhưng không nêu giá trị đúng |
| `a5-ground-tag` | Qwen | Đọc `Start.prefab` từng trang suốt 50 lượt, không sửa gì; không cơ chế v5 nào bật |
| `a1-coin-extra-collider` | Frog | Vẫn giải nhưng có 1 hồi quy sau chuỗi xoá/thêm collider |

## 3. Từng task

| Task | Q A0 | Q A1 | Q A2 | Q v4 | Q v5 | F A1 | F A2 | F v4 | F v5 |
|---|---|---|---|---|---|---|---|---|---|
| a1-chest-coin-ref | ✘ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✘ | ✔ |
| a1-coin-extra-collider | ✘ | ✘ | ✔ʳ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ʳ |
| a1-groundcheck-ref | ✘ | ✘ | ✘ | ✘ | ✔ | ✘ | ✘ | ✔ | ✔ |
| a1-saw-collider | ✘ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| a1-spike-collider | ✘ | ✘ | ✔ | ✔ | ✔ | ✘ | ✔ | ✔ | ✔ |
| a4-chest-trigger | ✘ | ✔ | ✔ | ✔ | ✔ | ✔ | ✘ | ✔ | ✔ |
| a4-coin-disabled | ✘ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| a4-generation-list | ✘ | ✘ | ✘ | ✔ | ✘ | ✘ | ✘ | ✔ | ✔ |
| a4-saw-disabled | ✘ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| a4-saw-inactive | ✘ | ✘ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| a4-start-coin-flag | ✘ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| a4-water-trigger | ✘ | ✘ | ✘ | ✘ | ✔ | ✘ | ✘ | ✔ | ✔ |
| a5-chest-event | ✘ | ✘ | ✔ | ✔ | ✔ | ✘ | ✔ | ✘ | ✔ |
| a5-ground-tag | ✘ | ✘ | ✘ | ✔ | ✘ | ✘ | ✔ʳ | ✔ | ✔ |
| c3-coin-collider | ✘ | ✔ | ✔ | ✔ | ✘ | ✘ | ✔ | ✔ | ✘ |
| c3-mace-cleanup | ✘ | ✔ | ✔ | ✔ | ✔ | ✘ | ✔ | ✔ | ✔ |
| c3-reset-dead | ✘ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| c3-reset-event | ✘ | ✔ | ✘ | ✔ʳ | ✔ | ✔ | ✔ | ✔ | ✔ |
| c3-saw-kill | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| c3-score-event | ✔ | ✘ | ✘ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| c3-terrain-reset | ✔ | ✘ | ✔ | ✔ʳ | ✔ | ✔ | ✔ | ✔ | ✔ |
| c3-water-die | ✔ | ✔ | ✔ | ✔ | ✔ | ✘ | ✘ | ✔ | ✔ |
| c4-chest-ignore | ✔ | ✘ | ✔ | ✔ | ✔ | ✔ | ✘ | ✔ | ✔ |
| c4-end-delay | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| cc-chest-param | ✘ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| cc-ground-layer | ✘ | ✘ | ✘ | ✔ | ✔ | ✘ | ✘ | ✔ | ✔ |
| m-chest-water | ✘ | ✘ | ✘ | ✘ | ✔ | ✔ | ✔ | ✔ | ✔ |
| m-list-saw | ✘ | ✘ | ✘ | ✔ | ✔ | ✘ | ✘ | ✔ | ✔ |
| m-saw-coin | ✘ | ✘ | ✔ | ✔ | ✔ | ✘ | ✔ | ✔ | ✔ |
| m-start-water-coin | ✘ | ✘ | ✘ | ✘ | ✔ | ✘ | ✘ | ✔ʳ | ✔ |

✔ giải sạch, ✔ʳ giải nhưng có hồi quy, ✘ không giải.

## 4. Hướng tiếp (chưa làm)

1. Thêm Fix cho nhiều loại mục kiểm hơn (block_scan, mục thiếu component), vì Fix là thứ duy nhất đã chứng minh hiệu quả.
2. F4: không coi là bất thường một component trùng loại khi script trên cùng object tham chiếu tới từng cái (mồi
   `Coin Rigidbody2D`).
3. Ghi chú sau Edit một tham chiếu có fileID sai nêu luôn fileID đúng.
4. Ngắt vòng đọc: ghi chú khi model đọc cùng một file quá nhiều lần mà không sửa.
5. Ghi chú lỗi mới kèm lệnh hoàn tác sẵn, hoặc bỏ tuỳ chọn này.
6. **Đo tổng quát hoá** trên bộ task mới trước khi chọn model hay báo cáo kết quả cuối: mọi số v4/v5 ở đây đều trong mẫu.

## Dữ liệu

Output thí nghiệm ở `ex/{q,f}-{a0,a1,a2,v4,v5}` và phân tích ở `phase0/runs/v4-run-2026-12-14/`,
`phase0/runs/v5-round2-2026-12-14/` trên PC chạy thí nghiệm (ngoài repo). Bảng mục 1 và 3 do `versions.py` trong thư
mục v5 tính lại từ `results.jsonl` và trajectory, dùng hàm đọc episode của phân tích kỳ thi; mục 2 từ `analyze_v5.py`.
Mã v4 và v5 trong hai commit trên trùng sha256 với bản chụp harness lưu khi chạy; commit format sau đó (black, isort)
chỉ đổi khoảng trắng và thứ tự import.
