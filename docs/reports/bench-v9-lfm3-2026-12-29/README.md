# Kết quả `LFM3 1.7B` + Harness `unity.v8` trên `bench-v9-30` (29/12/2026)

Báo cáo thực nghiệm chạy đủ **30/30 bài** của bộ benchmark chống overfit `tasks/bench-v9-30` bằng mô hình siêu nhỏ **`LFM3 1.7B`** kết hợp Harness **`unity.v8`**.

> **Đính chính (29/12/2026): chấm lại được 19/30, không phải 21/30.**
> Code cuối cùng của cả 30 bài được chấm lại bằng `scripts/unity_grade.py regrade --force` trên một máy khác (Unity 2022.3.62f3, không chạy lại model).
>
> | | Bảng bên dưới | Chấm lại |
> |---|---:|---:|
> | Qua hết test ẩn, 30 bài | 21 | **19** |
> | Qua hết test ẩn, 22 bài sửa lỗi | 19 | **17** |
> | Số lỗi sửa được, 89 lỗi | 56 | **52** |
> | Năm bài `stress-10` | 24/50 lỗi, 0 bài trọn | 24/50 lỗi, 0 bài trọn |
>
> - Hai bài đổi kết quả là `b9-m23-06` (prefab vẫn còn `attackRange: 0`) và `b9-m23-07` (prefab vẫn còn `speed: 0`).
> - Trước khi model sửa gì, 10/30 bài báo ít test hỏng hơn `visible_failing_on_buggy`: `b9-m23-04`, `05`, `06`, `10`, `b9-s1-11`, `b9-x10-01` đến `05`. `b9-m23-07` sau đó báo 15/15 dù lỗi trong prefab còn nguyên. Vậy ít nhất 11 bài đã đưa phản hồi sai cho model.
> - Nguyên nhân chưa rõ, có thể Unity dùng lại thư mục `Library` cũ (`_seed-*`). Chưa nên dùng lượt này để xếp hạng; muốn có số chính thức thì tìm nguyên nhân rồi chạy lại cả 30 bài.
>
> Các bảng và `bench_v9_score.json` bên dưới giữ nguyên như lúc chạy.

## 1. Cấu hình thực nghiệm

- **Model:** `lfm3-1.7b-q8-128k` (tạo từ `lfm3:1.7b-q8_0`, `num_ctx = 131072`, `temperature = 0.6`, `top_p = 0.95`, `top_k = 20`, `min_p = 0`, `repeat_penalty = 1`, `presence_penalty = 0`).
- **Phục vụ model:** Ollama `0.40.19` trên Google Colab Pro (`NVIDIA L4`, 23 GB VRAM, `100% GPU`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`).
- **Tokenizer:** `huggingface:LiquidAI/LFM3-1.7B`.
- **Harness:** `unity.v8` ([configs/v8-multi-place.yaml](../../../configs/v8-multi-place.yaml)), `feedback = F4`, loop arm `rescue`, `seed = 42`, giới hạn `1800 s/bài`, `max_steps = 50`, `v8_rounds = 8`.
- **Unity Editor & Chấm điểm:** Unity `2022.3.62f3` trên Windows + Docker `leaf-unity-headless:3`, chấm bằng `scripts/score_bench_v9.py` sử dụng `baseline_hidden_outcomes` của từng bài.

## 2. Kết quả tổng hợp (`bench_v9_score.json`)

- **Tổng 30 bài:** **`21 / 30` (`70,0%`)** qua hết test ẩn không hồi quy (`clean_success`), trung bình tỷ lệ qua test mục tiêu **`81,2%`**, tổng số lỗi sửa được **`56 / 89` (`62,9%`)**, định vị file **`loc_recall = 0,812`**, **`loc_f1 = 0,845`**, **`fake_fix = 2`**.
- **22 bài sửa lỗi chính (`single-1` 12 bài repair + `multi-2-3` 10 bài):** **`19 / 22` (`86,4%`)** qua hết test ẩn.

| Nhóm bài | Số bài | Qua hết test ẩn (`clean_success`) | Số lỗi sửa được (`resolved_faults`) | `loc_f1` | `fake_fix` |
|---|---:|---:|---:|---:|---:|
| **`single-1` (sửa 1 lỗi: `b9-s1-01..12`)** | 12 | **11 / 12 (91,7%)** | 11 / 12 | — | 1 (`b9-s1-10`) |
| **`single-1` (thêm tính năng: `b9-s1-13..15`)** | 3 | **2 / 3 (66,7%)** | 2 / 3 | — | 1 (`b9-s1-15`) |
| **→ Tổng `single-1`** | **15** | **13 / 15 (86,7%)** | **13 / 15 (86,7%)** | — | **2** |
| **`multi-2-3` (`b9-m23-01..10`)** | **10** | **8 / 10 (80,0%)** | **19 / 24 (79,2%)** | — | **0** |
| **`stress-10` (`b9-x10-01..05`)** | **5** | **0 / 5 (0,0%)** | **24 / 50 (48,0%)** | — | **0** |
| **TỔNG CỘNG** | **30** | **21 / 30 (70,0%)** | **56 / 89 (62,9%)** | **0,845** | **2** |

## 3. Chi tiết từng bài chưa pass và lưu ý kiểm tra tay

- **Tất cả 30/30 lượt mới nhất đều có `status = completed`, 0 lỗi hạ tầng, 0 lỗi Unity/MCP.**
- **`b9-s1-10`** (`exit = agent`, 9 bước, 2,1 phút): dừng sớm khi test nhìn thấy xanh nhưng trượt test ẩn (`fake_fix`).
- **`b9-s1-15`** (`exit = agent`, 38 bước, 10,5 phút): tính năng mới đạt (`reward = 1.0`) nhưng gây 1 regression (`regs = 1`) nên không tính `clean_success`.
- **`b9-s1-02`** (`exit = agent`, 30 bước, 5,5 phút): pass hết test ẩn (`regs = 0`), nhưng `loc_f1 = 0.00` — cần đọc tay diff để xác nhận mức độ sửa đúng gốc.
- **`b9-m23-01`** (`max_time`, 32,9 phút) và **`b9-m23-10`** (`agent`, 29,6 phút): chạm gần trần 30 phút.
- **5 bài `stress-10`** (`b9-x10-01..05`): đều chạm trần 30 phút / 50 bước trong giới hạn `1800 s`, sửa từng phần được **24/50 lỗi** (`x10-01`: 8/10, `x10-02`: 1/10, `x10-03`: 3/10, `x10-04`: 6/10, `x10-05`: 6/10).

## 4. Cấu trúc thư mục

- `bench_v9_score.json`: kết quả chấm 4 chỉ số từ `scripts/score_bench_v9.py`.
- `runs/<suite>-<game>/`: chứa `results.jsonl`, `summary.json`, `config.json` (đã ẩn URL tunnel và đường dẫn máy cá nhân), cùng `trajectories/<task>/trajectory_seed-0.json`, `generated_seed-0.patch`, và `assets_seed-0/`.
- Đã loại bỏ các file tạm (`.partial.json`, `.live.json`), ẩn đường dẫn người dùng và URL tunnel trước khi đưa lên repo công khai.
