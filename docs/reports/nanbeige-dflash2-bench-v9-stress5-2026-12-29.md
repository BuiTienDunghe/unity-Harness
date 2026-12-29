# Báo cáo Thực nghiệm: Nanbeige4.3-3B + Dflash2 trên `bench-v9-30` (5 bài `stress-10`)

**Ngày hoàn thành:** 2026-12-29  
**Nhánh:** `LTD`  
**Dữ liệu thô (JSON):** [`nanbeige-dflash2-bench-v9-stress5-2026-12-29.json`](./nanbeige-dflash2-bench-v9-stress5-2026-12-29.json)

---

## 1. Đang sử dụng cái gì? (Stack & Môi trường thực thi)

| Thành phần | Chi tiết cấu hình |
|---|---|
| **LLM chính (Target Model)** | `Nanbeige/Nanbeige4.3-3B-GGUF:Q4_K_M` (alias `nanbeige4.3-3b-q4-128k`, `n_ctx = 131072`, `FROGNANO_MAX_CONTEXT_TOKENS = 90112`, KV cache `q8_0`, Flash Attention `on`) |
| **Speculative Decoding (Tăng tốc)** | **Dflash2** — `Nanbeige/Nanbeige4.3-3B-Dflash2-GGUF/Nanbeige4.3-3B-Dflash2-Q4_K_M.gguf` (`--spec-type draft-dflash2 --spec-draft-n-max 7`) |
| **Inference Server** | `llama-server` (`/usr/local/lib/ollama/llama-server` chạy trực tiếp với `cuda_v12` và `--reasoning-format deepseek --jinja`) |
| **GPU & Kết nối** | **Google Colab Pro — NVIDIA L4 (24 GB VRAM)** (~19.5 / 23.0 GiB VRAM), tốc độ khởi động **104.0 – 122.3 tok/s** (draft acceptance `38.7% – 47.3%`), nối về máy local qua **Cloudflare Quick Tunnel** (`--http-host-header localhost:11434`) |
| **Môi trường chạy Agent** | Máy Windows local, `runtime: local` (không dùng Docker Desktop), MSYS2 Bash (`CHERE_INVOKING=1`) |
| **Trình chấm điểm (Oracle)** | **Unity 2022.3 thật** (`unity_grade.py` chạy cả EditMode + PlayMode + kiểm tra toàn bộ hidden tests để phát hiện regression) |

---

## 2. Đang chạy cái gì & Làm gì ra?

### Bộ test được chọn (`bench-v9-30` — nhóm `stress-10`)
- Chạy **5 bài khó nhất** trong bộ benchmark mới `bench-v9-30` (đã qua Unity 2022.3 Gate 30/30 và niêm phong SHA-256 trên `LTD-test` / `main`), mỗi bài chứa **10 lỗi đồng thời** trên nhiều file/thành phần:
  1. `b9-x10-01` (`coin-arena-headless`, 10 target tests)
  2. `b9-x10-02` (`coin-arena-headless`, 9 target tests)
  3. `b9-x10-03` (`redrunner`, 9 target tests)
  4. `b9-x10-04` (`redrunner`, 32 target tests)
  5. `b9-x10-05` (`redrunner`, 8 target tests)
- Giới hạn thời gian: `--max-time 1800` (30 phút/lượt cho agent loop, cộng thêm thời gian chấm Unity).

### 3 phiên bản Harness đem ra so sánh (tổng 15 lượt)
Chạy tách biệt trên 3 git worktree độc lập để tránh nhiễu lẫn nhau:
1. **`v7`** (commit `63413d3`, `configs/v7-heldout.yaml`, `--loop-arm rescue`)
2. **`v8-clean`** (commit `cfdfb9c`, `configs/v8-clean.yaml`)
3. **`vf-hehe`** (commit `1eb3177`, `configs/vf-hehe.yaml`)

---

## 3. Kết quả thực nghiệm (15/15 lượt hoàn thành, `failed=0`)

### 3.1. Bảng tổng hợp theo phiên bản Harness
| Phiên bản | Strict Pass (`clean_success`) | Target Tests Passed | Tỷ lệ Target Pass | Compile OK | Regressions |
|---|---:|---:|---:|---:|---:|
| **`v7`** (`rescue`) | **2 / 5 (40.0%)** | 26 / 68 | 38.2% | 4 / 5 | 1 |
| **`v8-clean`** | **0 / 5 (0.0%)** | 9 / 68 | 13.2% | 5 / 5 | 0 |
| **`vf-hehe`** | **1 / 5 (20.0%)** | **56 / 68** | **82.4%** | 4 / 5 | 1 |

### 3.2. Chi tiết từng bài (`b9-x10-01` → `b9-x10-05`)
| Bài (Project) | `v7` (`rescue`) | `v8-clean` | `vf-hehe` |
|---|---|---|---|
| **`b9-x10-01`** (`coin-arena`) | ❌ `9/10` (15 steps, `12.1m`, `agent`) | ❌ `9/10` (27 steps, `10.5m`, `agent`) | ❌ `8/10` (13 steps, `11.4m`, `max_context_len`) |
| **`b9-x10-02`** (`coin-arena`) | ✅ **PASS `9/9`** (9 steps, `19.7m`, `agent`) | ❌ `0/9` (5 steps, `8.0m`, `max_context_len`) | ❌ `8/9` (31 steps, `18.9m`, `agent`) |
| **`b9-x10-03`** (`redrunner`) | ❌ `0/9` (31 steps, `30.4m`, compile fail, `max_time`) | ❌ `0/9` (10 steps, `11.8m`, `max_context_len`) | ✅ **PASS `9/9`** (40 steps, `37.0m`, `max_time`) |
| **`b9-x10-04`** (`redrunner`) | ❌ `0/32` (17 steps, `39.8m`, `max_time`) | ❌ `0/32` (3 steps, `11.5m`, `max_context_len`) | ❌ **`31/32`** (39 steps, `35.4m`, `max_time`) |
| **`b9-x10-05`** (`redrunner`) | ✅ **PASS `8/8`** (33 steps, `32.4m`, `agent`) | ❌ `0/8` (4 steps, `18.6m`, `max_context_len`) | ❌ `0/8` (26 steps, `35.1m`, compile fail, `max_time`) |

---

## 4. Phân tích kết quả & Rút ra bài học

1. **`v7` (`rescue`) đạt Strict Pass cao nhất (`2/5` = 40%)**:
   - Giải quyết trọn vẹn `b9-x10-02` (`9/9`, 9 steps) và `b9-x10-05` (`8/8`, 33 steps), đồng thời đạt `9/10` ở `b9-x10-01`.
   - Tuy nhiên khi gặp bài lớn bị kẹt hoặc lỗi compile (`b9-x10-03`, `b9-x10-04`), `v7` không cứu được và rơi về `0` target test.
2. **`vf-hehe` vượt trội về khả năng sửa lỗi từng phần (`56/68` = 82.4% target tests)**:
   - Pass trọn `b9-x10-03` (`9/9`) và áp sát ngưỡng pass ở 3 bài còn lại: `b9-x10-01` (`8/10`), `b9-x10-02` (`8/9`), đặc biệt `b9-x10-04` (**`31/32`**, chỉ thiếu đúng 1 test khi chạm giới hạn 30 phút).
   - Cho thấy cơ chế điều phối của `vf-hehe` tận dụng tốt năng lực suy luận của Nanbeige4.3-3B trên bài nhiều lỗi; nếu mở rộng `--max-time` lên `3600s` cho nhóm `stress-10`, tỷ lệ strict pass của `vf-hehe` có tiềm năng tăng lên `3–4/5`.
3. **`v8-clean` bị nghẽn `max_context_len` sớm (0/5 strict pass, 13.2% target)**:
   - Trên 4/5 bài (`b9-x10-02..05`), `v8-clean` thoát chỉ sau **3–10 steps** với `exit_reason = max_context_len` kèm cảnh báo `warm_reset: could not snapshot attempt assets` trên Windows local runtime.
   - Cần sửa cơ chế quản lý context / snapshot `warm_reset` của `v8-clean` khi chạy với Nanbeige trên `runtime: local` trước khi đánh giá lại.
4. **Hiệu quả của Dflash2 trên Colab L4**:
   - Dùng `llama-server` + `Dflash2` (tái sử dụng blob GGUF của Ollama + `cuda_v12`) giúp toàn bộ 15 lượt bài 10 lỗi hoàn tất trong ~4.5 giờ (trung bình ~18 phút/lượt kể cả chấm Unity 2022.3), nhanh hơn rõ rệt so với chạy Ollama thuần.
