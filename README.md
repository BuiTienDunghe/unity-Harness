> **Fork của nhóm: Unity-EvoHarness.** Repo này là fork của microsoft/FrogNano dùng cho đề tài harness
> coding agent dưới 6B sửa lỗi game Unity (`RedRunner`). Kế hoạch và trạng thái: [PLAN.md](PLAN.md),
> báo cáo kỳ thi ngoài mẫu: [docs/reports/exam-forensic-summary-2026-12-14.md](docs/reports/exam-forensic-summary-2026-12-14.md),
> báo cáo tiến độ tổng hợp: [docs/reports/Unity-EvoHarness-Progress-Report.pdf](docs/reports/Unity-EvoHarness-Progress-Report.pdf).
> Phần Leaf-Local (Docker thay Kubernetes, adapter Ollama) nằm trong `frognano/runtimes/docker.py`,
> `frognano/harness/leaf/ollama_client.py` và `frognano/datasets/local_harbor.py`; FrogNano gốc ở nhánh
> `upstream-main` (commit `880dc67`). README gốc của upstream giữ nguyên bên dưới.

## Unity-EvoHarness: Kết quả chính & Demo Studio thời gian thực

### Kết quả mới nhất (29/12/2026): So sánh `v7` vs `v8-clean` vs `vf-hehe` với **Nanbeige4.3-3B + Dflash2** trên 5 bài khó nhất `bench-v9-30` (`stress-10`)

- **Đang sử dụng gì:** Model chính `Nanbeige/Nanbeige4.3-3B-GGUF:Q4_K_M` (`nanbeige4.3-3b-q4-128k`, `128k` ctx, KV `q8_0`, Flash Attention `on`) kết hợp **Speculative Decoding Dflash2** (`Nanbeige4.3-3B-Dflash2-Q4_K_M.gguf`, `--spec-type draft-dflash2 --spec-draft-n-max 7`) chạy qua `llama-server` (`cuda_v12`) trên **Google Colab Pro NVIDIA L4 (24 GB)** (tốc độ **104–122 tok/s**, nối về máy local qua Cloudflare Quick Tunnel). Agent chạy trên Windows `runtime: local` (không Docker), chấm thật 100% bằng **Unity 2022.3** (`unity_grade.py` EditMode + PlayMode + hidden regression).
- **Đang chạy gì:** 5 bài khó nhất (`stress-10`, mỗi bài **10 lỗi đồng thời**) của bộ benchmark mới `bench-v9-30` (`b9-x10-01`, `02` Coin Arena; `b9-x10-03`, `04`, `05` RedRunner) trên 3 phiên bản harness độc lập (`v7` `63413d3`, `v8-clean` `cfdfb9c`, `vf-hehe` `1eb3177`, `--max-time 1800s`) — tổng **15/15 lượt hoàn thành (`failed=0`)**.
- **Báo cáo đầy đủ & dữ liệu thô:** [nanbeige-dflash2-bench-v9-stress5-2026-12-29.md](docs/reports/nanbeige-dflash2-bench-v9-stress5-2026-12-29.md) | [JSON tổng hợp](docs/reports/nanbeige-dflash2-bench-v9-stress5-2026-12-29.json) | [Toàn bộ log, trajectories, Unity XML & script chạy](docs/reports/nanbeige-dflash2-bench-v9-stress5-2026-12-29/)

| Phiên bản | Strict Pass (`clean_success`) | Target Tests Passed | Tỷ lệ Target Pass | Compile OK | Regressions |
|---|---:|---:|---:|---:|---:|
| **`v7`** (`rescue`) | **2 / 5 (40,0%)** | 26 / 68 | 38,2% | 4 / 5 | 1 |
| **`v8-clean`** | **0 / 5 (0,0%)** | 9 / 68 | 13,2% | 5 / 5 | 0 |
| **`vf-hehe`** | **1 / 5 (20,0%)** | **56 / 68** | **82,4%** | 4 / 5 | 1 |

| Bài (Project) | `v7` (`rescue`) | `v8-clean` | `vf-hehe` |
|---|---|---|---|
| **`b9-x10-01`** (`coin-arena`) | ❌ `9/10` *(15 steps, 12,1m)* | ❌ `9/10` *(27 steps, 10,5m)* | ❌ `8/10` *(13 steps, 11,4m)* |
| **`b9-x10-02`** (`coin-arena`) | ✅ **PASS `9/9`** *(9 steps, 19,7m)* | ❌ `0/9` *(5 steps, `max_context_len`)* | ❌ `8/9` *(31 steps, 18,9m)* |
| **`b9-x10-03`** (`redrunner`) | ❌ `0/9` *(compile fail, `max_time`)* | ❌ `0/9` *(10 steps, `max_context_len`)* | ✅ **PASS `9/9`** *(40 steps, 37,0m)* |
| **`b9-x10-04`** (`redrunner`) | ❌ `0/32` *(17 steps, `max_time`)* | ❌ `0/32` *(3 steps, `max_context_len`)* | ❌ **`31/32`** *(39 steps, 35,4m)* |
| **`b9-x10-05`** (`redrunner`) | ✅ **PASS `8/8`** *(33 steps, 32,4m)* | ❌ `0/8` *(4 steps, `max_context_len`)* | ❌ `0/8` *(compile fail, `max_time`)* |

- **Kết luận nhanh:** `v7` đạt Strict Pass cao nhất (**2/5**), `vf-hehe` vượt trội về sửa lỗi từng phần (**56/68 = 82,4%** target tests, riêng `b9-x10-04` đạt `31/32`), còn `v8-clean` bị thoát sớm do `max_context_len` + `warm_reset` trên Windows `runtime: local` khi chạy với Nanbeige.

### Kết quả trước đó (26–27/12/2026): `v8-clean` — Tinh gọn 4 trụ cột & so sánh sống trên 28 bài Unity thật

Phiên bản **`v8-clean`** tập trung vào **tốc độ, độ mượt, sửa đúng gốc và xử lý lỗi đa vị trí / đa lỗi** (không dùng Docker nhờ `runtime: local`, bật `LoopController`, `Warm-Reset`, `Targeted Probes`, `NoteBudget=2`, `Multi-file Safe`, `Semantic Diff Gate`, và tắt các cờ chậm/nhiễu `audit_cards`, `compensation_note`, `special_values`).
- Báo cáo phân tích đầy đủ: [v8-clean-ket-qua-2026-12-26.md](docs/reports/v8-clean-ket-qua-2026-12-26.md)
- Số liệu gốc: [v8-clean-live-unity-18tasks.json](docs/reports/v8-clean-live-unity-18tasks.json) (`exam-v7`) | [v8-clean-multi-place-dev-8tasks.json](docs/reports/v8-clean-multi-place-dev-8tasks.json) (`multi-place-dev`)
- **Tổng thành tích sống trên Unity `2022.3.62f3` thật đến 27/12/2026:** **`20 / 28` bài PASS sạch** (không cần Docker).

#### 1) Thực nghiệm sống trên 10 bài lỗi ĐA VỊ TRÍ & ĐA LỖI (`multi-place-dev` + `mf`, 27/12/2026): `v8-clean` vs `v8-final (Nanbeige 3B + Dflash2)`

| Bài | Game | Dạng lỗi | `v8-final` *(Nanbeige 3B + Dflash2)* | **`v8-clean` *(Qwen 4B, T4)*** | Thời gian LLM (`v8-clean` vs `v8-final`) | Ghi chú thực đo |
|---|---|---|---|---|---|---|
| `mp-dev-01` | RedRunner | 2 file code (closed) | PASS *(5,8 phút)* | **PASS (`52/52`)** *(11 bước)* | **1,24 phút** vs 5,8 phút (**4,7×**) | `multi_file_safe` (`grace=1`) giữ file 1 sống sót |
| `mp-dev-02` | RedRunner | 2 file mixed (closed) | PASS *(7,8 phút)* | **PASS (`52/52`)** *(7 bước)* | **0,89 phút** vs 7,8 phút (**8,8×**) | Giải sạch ngay lượt 1 |
| `mp-dev-03` | Coin Arena | 2 file code (closed) | **PASS** *(27,3 phút)* | Chưa qua *(3/4 mục tiêu)* | 1,32 phút vs 27,3 phút | `grace=1`, còn sót 1 test `Armor` |
| `mp-dev-04` | Coin Arena | 3 file mixed (closed) | Trượt *(32,4 phút)* | Trượt *(27 bước, 3 lượt)* | 5,51 phút vs 32,4 phút | Lỗi 3 file khó, cả 2 bản chưa qua |
| `mp-dev-05` | RedRunner | 2 file mixed (cascade) | PASS *(7,5 phút)* | **PASS (`52/52`)** *(26 bước)* | **3,38 phút** vs 7,5 phút (**2,2×**) | Cứu bằng `Warm-Reset` **8,74 s** |
| `mp-dev-06` | RedRunner | 2 file code (cascade) | **Trượt** *(31,5 phút, 0/2)* | **PASS (`52/52`)** *(28 bước)* | **3,39 phút** vs 31,5 phút (FAIL) | Cứu bằng `Warm-Reset` **8,36 s** |
| `mp-dev-07` | Coin Arena | 2 file code (inverse) | PASS *(5,8 phút)* | **PASS (`13/13`)** *(9 bước)* | **0,86 phút** vs 5,8 phút (**6,7×**) | Giải sạch ngay lượt 1 (51 s LLM) |
| `mp-dev-08` | RedRunner | 2 file mixed (indep.) | PASS *(9,5 phút)* | **PASS (`52/52`)** *(34 bước)* | **4,80 phút** vs 9,5 phút (**2,0×**) | Cứu bằng `Warm-Reset` **8,27 s** |
| **`mf-ca-7`** | Coin Arena | **7 lỗi độc lập** | PASS *(4,7 phút, 7/7)* | **PASS (`13/13`, 7/7 lỗi)** *(lượt 3)* | **5,50 phút** vs 4,7 phút | Cứu bằng `Warm-Reset` **5,97 s**, 0 regression |
| **`mf-rr-10`** | RedRunner | **10 lỗi độc lập** | Trượt *(30,9 phút, 0/10)* | Trượt *(dừng ở lượt 2)* | — | Cả 2 bản đều chưa qua bài 10 lỗi RedRunner |
| **Tổng kết** | **2 game** | **10 bài đa vị trí/đa lỗi** | **7 / 10** *(RR 4/6, CA 3/4)* | **7 / 10** *(RR **5/6**, CA 2/4)* | **Nhanh hơn 2× – 8,8×** ở nhóm `mp-dev` | `Warm-Reset` 6,0–8,7 s, `multi_file_safe` hoạt động thật |

#### 2) Thực nghiệm sống trên 18 bài lỗi đơn (`exam-v7`, 26/12/2026): `v8-clean` vs `v7`

| Nhóm bài kiểm chứng sống (18 bài) | Bản `v7` (25/12) | Bản `v8-clean` (26/12) | Khớp hệt `gold.patch` | Hiệu năng thực đo |
|---|---:|---:|---:|---|
| **10 bài bình thường** (5 Code + 5 Asset) | 10 / 10 pass | **10 / 10 PASS sạch** *(0 regression)* | **9 / 10** *(10/10 sửa đúng 1 file)* | Trung bình **6,4 bước**, **82,6 s agent** (LLM 48,7 s); context giảm tới **-50,7%** |
| **3 bài RedRunner `v7` từng không sửa đúng gốc** (`ex-rr-08`, `54`, `56`) | **0 / 3** đúng gốc | **3 / 3 PASS sạch** *(52/52 test ẩn)* | **3 / 3 (100%)** | Cứu sạch cả 3 bài; `ex-rr-08` dùng `Warm-Reset` chỉ **8,69 s** (context **-46,2%**) |
| **5 bài `v7` từng trượt hoàn toàn** (`ex-rr-02`, `22`, `23`, `25`, `51`) | 0 / 5 | 0 / 5 *(0 error)* | 0 / 5 | `Warm-Reset` chạy ổn định **0,92 – 2,55 s**/retry |
| **Tổng 18 bài sống** | **13/18 pass, ≤10/18 đúng gốc** | **13/18 PASS sạch, 12/13 khớp hệt `gold.patch` (92,3%)** | **12 / 18** | **Tăng ròng +3 bài sửa đúng gốc**, không mất bài nào ở tập bình thường |

#### 3) Đo định lượng hệ thống & kiểm thử tự động (`67/67 PASS`)

| Tiêu chí hệ thống | Bản `v7` | Bản `v8-clean` | Mức cải thiện |
|---|---:|---:|---|
| Thời gian mỗi lần retry (`fresh_attempt`) | 150,0 s (cold restart) | **0,92 – 8,69 s** (Unity thật) | **Nhanh hơn 17× – 100×** |
| Lỗi đa file phụ thuộc nhau (10 ca) | 0 / 10 sống sót | **10 / 10** (`multi_file_safe`) | Khắc phục lỗi xóa nhầm file 1 |
| Probe ẩn `undo_harmful` | 3 full PlayMode suite | **0 full suite** (3 targeted probe) | Loại bỏ full-suite vô ích |
| Nhiễu ghi chú `[harness]` / lượt | 5 ghi chú (820 ký tự) | **2 ghi chú Tier 1** (95 ký tự) | **Giảm 88,4% nhiễu prompt** |
| Dung lượng ngữ cảnh (phiên 25 lượt) | 69.681 ký tự (`loop: off`) | **24.878 ký tự** (che 14 obs cũ) | **Giảm 64,3% dung lượng prompt** |
| Yêu cầu Docker Desktop | Bắt buộc (`docker`) | **Không cần** (`runtime: local`) | Tiết kiệm 2–4 GB RAM |

- Lưu ý khoa học: `exam-v7` đã mở từ 25/12 nên kết quả 18 bài là số liệu phát triển/chẩn đoán (1 seed, `qwen3.5-4b-32k`), chưa chạy hết 78/78 bài và chưa chạy `FrogNano-4B`.
- Cấu hình: `configs/v8-clean.yaml`; kiểm thử tự động: `tests/test_v8_improvements.py` + `tests/test_v7_*.py` (67/67 PASS).

### Trước `v8-clean`: v7 trên bài thi 78 lỗi (25/12/2026)

Qwen3.5-4B, mỗi bản chạy một lần trên 78 lỗi niêm phong trước. Đếm số lỗi qua mọi test ẩn. Báo cáo: [v7-ket-qua-2026-12-25.md](docs/reports/v7-ket-qua-2026-12-25.md).

| Bản | Tất cả (78) | RedRunner code (40) | RedRunner scene/prefab (20) | Coin Arena (18) | Sửa đúng gốc (78) |
|---|---:|---:|---:|---:|---:|
| Leaf gốc | 28 | 11 | 0 | 17 | 26 |
| A2 (thử 1 lần) | 50 | 15 | 19 | 16 | 37 |
| A2+ (A2, thử tối đa 4 lần) | 58 | 22 | 20 | 16 | 43 |
| **v7 (thử tối đa 4 lần)** | **73** | **36** | **19** | **18** | **61** |

- v7 so với A2: 26 lỗi chỉ v7 giải được, 3 lỗi chỉ A2 giải được (McNemar p < 0,0001). So với A2+, bản có cùng số lần thử: 19 và 4 (p = 0,0026).
- v7 còn 5 lỗi chưa giải, A2 còn 28. 11 bài của v7 chỉ qua test chứ chưa sửa đúng gốc.
- Hai lỗi của A2+ không có điểm hợp lệ do khâu ghi điểm và tính là chưa giải; nếu tính là đã giải thì A2 52, A2+ 60, kết luận không đổi.
- Giới hạn: một lượt mỗi bản; lỗi thi là lỗi mới nhưng cùng kiểu với lỗi dùng khi phát triển v7; chưa đo riêng từng cải tiến.
- Cấu hình: `configs/v7-heldout.yaml`, `configs/exam-a2plus.yaml`.

### Trước v7: v6.1 và v6.2 (23/12/2026)

Qwen3.5-4B, 1 seed, "sạch thật" = sửa đúng và không làm hỏng test ẩn nào khác. Báo cáo: [v62-ket-qua-2026-12-23.md](docs/reports/v62-ket-qua-2026-12-23.md), [v61-ket-qua-2026-12-22.md](docs/reports/v61-ket-qua-2026-12-22.md).

| Bộ lỗi chưa từng thấy | v6.1/v6.2 | A2 |
|---|---:|---:|
| 12 lỗi rút ngẫu nhiên (RedRunner) | v6.1: 9/12 | 9/12 |
| Coin Arena (game thứ hai, 10 lỗi) | v6.1: 9/10 | 9/10 |
| 22 lỗi cuối (RedRunner: 16 code, 6 asset) | v6.2: **14/22** | 11/22 |
| **Cộng 44 lỗi** | **32/44** | **29/44** |

- v6.1/v6.2 nhỉnh hơn A2 3 lỗi trên 44 (cặp lệch 6-3, McNemar p = 0,51): có xu hướng hơn, **chưa có ý nghĩa thống kê**.
- Trên bộ giữ kín đầu tiên (15 lỗi × 2 model, sạch thật trên 30): Leaf gốc 7, A2 17, v5 23, v6 25, v6.1 26. v6 và v6.1 làm sau khi đã thấy bộ này; bằng chứng sạch là v5 hơn A2 6 lỗi.
- **Lượt thử thứ hai** (`unity.fresh_attempt`: test còn đỏ thì làm lại từ dự án gốc, chat trống, trong cùng 1800 giây) cứu 5/7 lượt chạy lại; v6.1 và A2 đều từ 18 lên 20 trên 22 lỗi của hai bộ đầu.
- Cấu hình: `configs/v62-heldout.yaml` (v6.1 + `undo_refuted`), `configs/v63-heldout.yaml` (thêm `fresh_attempt`). Mọi cờ mặc định tắt; vẫn cố định 7 công cụ.

### Số liệu cũ (đến v5): 30 task RedRunner (18 lỗi Asset + 12 lỗi Code C#)

> Bảng dưới dùng **bộ chấm cũ** (đến 15/12/2026). Chấm lại bằng bộ test mạnh thì trên 15 bài held-out × 2 model, A2 còn 17/30 và v5 còn 23/30 sạch thật (xem mục trên).

| Model (4B cục bộ) | A0 (Leaf gốc) | A1 (Unity + F4) | A2 (Kỳ thi mù 30 bài) | v4 (*trong mẫu*) | v5 (*trong mẫu*) | **Kỳ thi mù V5 (15 bài mới)** |
|---|---:|---:|---:|---:|---:|---:|
| **Qwen3.5-4B** | 6/30 (20%) | 14/30 (47%) | **20/30 (67%)** | 26/30 (87%) | 27/30 (90%) | **14/15 (93,3%)** *(bước TB: 26,6→16,1)* |
| **FrogNano-4B** | — | 17/30 (57%) | **21/30 (70%)** | 28/30 (93%) | 29/30 (97%) | **13/15 (86,7%)** *(bước TB: 31,8→23,4)* |

- Riêng nhóm **18 lỗi dữ liệu Unity (`.prefab`, `.unity`, `.asset`, `.anim`)**: Leaf gốc giải **0/18**, còn `A2` ngoài mẫu đạt **11–12/18** (`p ≤ 0,001`).
- Trên **15 bài held-out mù hoàn toàn mới** ([v5-heldout-exam-results-2026-12-15.md](docs/reports/v5-heldout-exam-results-2026-12-15.md)), `V5` giữ vững **27/30 (90,0%) giải sạch** (không overfit, **100%** trên 5 bài scene override `A2/A3`) và **giảm 50%–52,5% số bước trung vị** so với `A2`.
- Giữ nguyên cố định **7 công cụ** (`Read`, `Write`, `Edit`, `Glob`, `Bash` + 2 công cụ Unity MCP / `run_tests`), không fine-tune lại trọng số model.

### Khởi chạy Demo Studio

```powershell
.\.venv\Scripts\python.exe scripts\demo\server.py --port 8765 --open
```

- **Tab Ra lệnh (mở đầu tiên):** gõ điều muốn sửa bằng tiếng Việt hoặc tiếng Anh, hoặc bấm một trong 30 lệnh mẫu (`scripts/demo/prompt_presets.json`), chọn game bắt đầu (bản gốc hoặc một game lỗi) rồi bấm **Chạy lệnh**. Kết quả cho biết file nào đổi và test nào của game đang trượt; việc đã đúng ý hay chưa phải đọc diff. Mỗi lượt lưu ở `~/uw/p/`. Chỉ ra lệnh được trên chính máy chạy Unity, link public bị từ chối.
- **Tab Lỗi có sẵn, xem lại nhanh (`replay-dry`):** Xem lại toàn bộ Pipeline 7 chặng, Thinking nguyên văn, Code/Asset Diff 2 cột và bảng 14 PlayMode Tests trong ~5 giây (không cần mở Unity).
- **Tab Lỗi có sẵn, xem lại có mở Unity (`replay-gui`):** Áp dụng bản vá thật lên Unity Editor có cửa sổ, chạy PlayMode thật (Hồi 1 ĐỎ → Hồi 2 Sửa & Refresh → Hồi 3 XANH), tự quay **Video đa cảnh TRƯỚC ↔ SAU** trực tiếp từ `Camera.main` (RenderTexture trong GPU Unity, không chụp màn hình Windows) kèm nút **⬇ Tải video `.webm`**.
- **Tab Lỗi có sẵn, chạy model thật (`live-gui`):** Chạy trực tiếp **`Qwen3.5-4B`** hoặc **`FrogNano-4B`** trên Ollama cục bộ (giữ ngưỡng an toàn GPU ≤ 75 °C), lưu trajectory tại `ex/live/` và tự quay video TRƯỚC ↔ SAU.
- **Tab So sánh phiên bản:** Bảng số liệu mới nhất (đọc từ `scripts/demo/benchmark_latest.json`), rồi phần số liệu cũ `A0 / A1 / A2 / v4 / v5`: biểu đồ cột SVG, bảng tổng hợp 30 task và so sánh trajectory song song hai nhánh trên cùng 1 task.

---

# FrogNano

FrogNano is a compact 4B coding agent built on Qwen3.5-4B for repository-level
software engineering. It uses the lightweight Leaf harness to navigate
codebases, debug issues, edit files, and run tests.
Its agent-specific post-training uses only reinforcement learning on around
1,500 synthetic software-engineering task environments. TaskPilot generates and
calibrates tasks to the evolving model's capabilities, targeting the frontier
of what it can learn. This training uses no solution trajectories distilled
from larger models.

This repository provides the Leaf harness and evaluation tooling for running
coding agents in isolated Kubernetes sandboxes. It supports OpenAI-compatible
model endpoints and five tools: `Read`, `Write`, `Edit`, `Glob`, and `Bash`.

**[Technical report](https://arxiv.org/abs/2609.07925)** | **[Model weights on Hugging Face](https://huggingface.co/microsoft/FrogNano-4B-2609)**

## Requirements

- Python 3.12 or newer and Git.
- A Kubernetes cluster, an existing namespace, and permission to manage pods,
  execute commands in them, and manage network policies.
- Pull access to the benchmark container images.
- An OpenAI-compatible endpoint with reasoning and tool-call parsers configured
  for the model. For Qwen3.5 with SGLang, use `--reasoning-parser qwen3` and
  `--tool-call-parser qwen3_coder`.

Task images need Bash, GNU coreutils, and Python 3.6 or newer. Public-network
images can bootstrap missing coreutils and Python through `apt-get` or `apk`
when package installation is permitted. Network-isolated images must include
these dependencies.

## Install

From a checkout of this repository, using uv:

```bash
uv venv --python 3.12
source .venv/bin/activate
uv pip install -e .
```

Alternatively, using venv and pip:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

## Run evaluations

Select the served checkpoint, endpoint, and an accessible Kubernetes context
and namespace. Replace the placeholder values below:

```bash
export FROGNANO_MODEL_NAME="your-served-checkpoint"
export FROGNANO_MODEL_BASE_URL="https://your-model-endpoint.example/v1"
export OPENAI_API_KEY="your-endpoint-key"
export KUBE_CONTEXT="your-cluster-context"
export K8S_NAMESPACE="your-existing-namespace"
export FROGNANO_OUTPUT_ROOT="$HOME/frognano-eval-results/$(date -u +%Y%m%dT%H%M%SZ)"
```

For an unauthenticated endpoint, use any non-empty `OPENAI_API_KEY` placeholder.
Use a fresh output root for each independent experiment; keep the same root
when resuming one.

Each command below runs a full benchmark using its YAML configuration:

```bash
frognano-eval run --config frognano/configs/eval/swebench-verified.yaml
frognano-eval run --config frognano/configs/eval/swebench-pro.yaml
frognano-eval run --config frognano/configs/eval/terminal-bench-2-verified.yaml
frognano-eval run --config frognano/configs/eval/patch-eval-verified.yaml
```

| Benchmark | Tasks | Completion tokens per turn |
|---|---:|---:|
| SWE-bench Verified | 500 | 8,192 |
| SWE-bench Pro | 731 | 32,000 |
| Terminal-Bench 2.0 Verified | 89 | 32,000 |
| PatchEval Verified | 230 | 8,192 |

All presets use **three seeds and 150 shared workers**, 150 agent steps,
a 131,072-token context limit, and a 10,800-second agent budget that overrides
task-native time limits. Sampling uses temperature 0.6, `top_p=0.95`,
`top_k=20`, `min_p=0`, presence penalty 0, repetition penalty 1, thinking
enabled, and multiple tool calls per response. Task order uses shuffle seed 42.

Dataset revisions are pinned. Terminal uses the ZAI Verified catalog.
SWE-bench Verified also includes an image-digest lock; the other presets
do not pin image digests. Matching scores requires matching checkpoint,
tokenizer, serving configuration, task images, and evaluation protocol.

### Optional environment settings

| Variable | Purpose |
|---|---|
| `FROGNANO_MAX_WORKERS` | Override the shared worker count. |
| `FROGNANO_TOKENIZER` | Matching Hugging Face tokenizer ID/path or tiktoken encoding for context accounting. |
| `FROGNANO_CACHE_DIR` | Benchmark definition cache directory. |
| `KUBE_CONFIG_PATH` | Kubeconfig file; otherwise use the standard Kubernetes configuration. |
| `K8S_IMAGE_REGISTRY` | Image mirror prefix, replacing the registry while retaining repository paths, tags, and digests. |
| `K8S_PULL_SECRET` | Existing image-pull secret in the task namespace. |
| `K8S_SERVICE_ACCOUNT` | Service account for task pods. |

A mirror must contain every referenced image and digest; FrogNano does not
copy images or fall back to the original registry. Registry credentials belong
in the Kubernetes pull secret, not in configuration files.

### Custom configurations

Copy a preset, edit its settings, and run the copied file:

```bash
cp frognano/configs/eval/swebench-verified.yaml eval.yaml
# Edit eval.yaml before running.
frognano-eval run --config eval.yaml
```

For a one-task smoke run, set `num_tasks: 1`, `seeds_per_task: 1`, and
`max_workers: 1` in the copy. Use `task_ids` to select specific tasks.
Set `max_workers_per_seed` for separate per-seed pools; their combined capacity
must not exceed `max_workers`. An `image_digest_lock` JSON file can pin task
images using an `images` list of `task_id`/`digest` pairs.

## Results and recovery

Each benchmark writes its own subdirectory under `FROGNANO_OUTPUT_ROOT`:

```text
<benchmark>/
  config.json
  results.jsonl
  summary.json
  trajectories/<instance_id>/
    trajectory_seed-0.json
    generated_seed-0.patch
```

`results.jsonl` records status, reward, and exit reason per task and seed.
`summary.json` reports resolved outcomes over all scheduled task-seed pairs,
not pass@3. FrogNano grades the final workspace even when an agent reaches
its context, step, or time limit.

With `resume: true`, completed outcomes, including valid unresolved outcomes,
are preserved; failed and unstarted pairs are eligible to run. Each pair allows
two full attempts for execution errors. Set `resume_retry_error_contains` in
a custom config to restrict retries of recorded failures to a matching error.

Commands and tool requests use file transfers with checksummed output.
Lost execution acknowledgements trigger output retrieval, not command resubmission.
Pod recovery replays completed mutating actions, which can repeat external
side effects. Controller restarts begin unfinished rollouts from scratch,
not from saved partial conversations. The CLI runs in the foreground; use
an external process supervisor for unattended evaluations.

## Optional W&B tracking

Install the extra and provide credentials through the environment:

```bash
uv pip install -e '.[wandb]'
export WANDB_API_KEY="your-wandb-key"
```

For pip, use `python -m pip install -e '.[wandb]'` instead.

Add this block to a copied configuration such as `eval.yaml`:

```yaml
wandb:
  entity: your-team
  project: coding-agent-evaluations
```

Then run `frognano-eval run --config eval.yaml`. W&B tracks overall and per-seed
metrics and uploads configuration, results, and summary artifacts. The saved
run ID lets resumed evaluations continue the same W&B run.

With exactly three seeds, `overall/pass_at_3_percent` counts selected tasks
with at least one completed seed whose reward is at least 1. Each task counts
once; all selected tasks remain in the denominator. W&B also logs
`overall/pass_at_3_resolved_tasks` and `overall/pass_at_3_total_tasks`.
These values are restored on resume and remain provisional while work is pending.
