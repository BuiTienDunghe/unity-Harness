# Harness `v8-clean`: Phân tích cải tiến và kết quả so sánh với `v7` (26/12/2026)

Phiên bản **`v8-clean`** tập trung giải quyết bài toán cốt lõi của coding agent 4B trên Unity: **làm sao để harness chạy mượt hơn, nhanh hơn, sửa đúng nguyên nhân gốc (giảm sửa giả) và tổng quát hóa được (không phụ thuộc giả định lỗi đơn 1 file hay Docker)**, thay vì tiếp tục cộng thêm các cờ heuristic hẹp để tối ưu điểm test.

- Cấu hình chuẩn: `configs/v8-clean.yaml`
- Số liệu sống trên Unity `2022.3.62f3` thật (18 bài từ `exam-v7`, `qwen3.5-4b-32k` trên Google Colab T4, `runtime: local` không dùng Docker): `docs/reports/v8-clean-live-unity-18tasks.json`
- Số liệu đo định lượng hệ thống (offline benchmark): `docs/reports/v8-clean-offline-benchmark.json`
- Bộ kiểm thử tự động: `tests/test_v8_improvements.py` + 6 bộ test `tests/test_v7_*.py` (**67/67 PASS**)

---

## 1. Phân tích 5 vấn đề tồn đọng của bản `v7`

Đối chiếu báo cáo `docs/reports/v7-ket-qua-2026-12-25.md` (73/78 pass test ẩn, 61/78 sửa đúng gốc) và mã nguồn `configs/v7-heldout.yaml`, bản `v7` còn 5 điểm nghẽn lớn:

1. **Tỉ lệ "chỉ qua test / sửa giả" cao và thua `Leaf gốc` 4 bài về sửa đúng gốc:** `v7` có 11/73 bài (15,1%) chỉ vượt qua test chứ chưa sửa đúng gốc (không tốt hơn `A2+`: 8/58 = 13,8%), và làm hỏng hướng sửa trên 4 bài mà `Leaf gốc` sửa đúng (`ex-rr-08`, `ex-rr-54`, `ex-rr-56`, `ex-ca-08`). Nguyên nhân trực tiếp là lượng ghi chú `[harness]` chèn đồng thời quá dày (5–7 nguồn/lượt) làm nhiễu model 4B, và câu nhắc `idle_note` khuyến khích model đoán sửa thử bừa.
2. **Tắt hoàn toàn cơ chế NLP cốt lõi (`LoopController`):** Trong `configs/v7-heldout.yaml`, cả `loop.thinking_policy` và `loop.context_view` đều để `"off"`. Mọi lượt đều gửi toàn bộ lịch sử phình to và để model suy luận tự do tới 8.192 token, gây chậm và dễ tràn/loãng ngữ cảnh.
3. **Chi phí thử lại (`fresh_attempt`) và probe ẩn rất nặng:** Mỗi lần retry ở `v7` tắt và khởi động lại toàn bộ Docker + Unity Editor (trừ cứng `150 s/lần`, tối đa 450 s cho 3 lần retry). Đồng thời `undo_harmful` chạy lại toàn bộ PlayMode suite cho mọi probe thử hoàn tác, ngay cả khi các test đang lỗi không hề cải thiện.
4. **Giả định ngầm "lỗi đơn 1 vị trí" (Single-Mutation Bias):** `undo_refuted` tự động xóa ngay bản vá ở file 1 nếu test chưa đổi sau lần chạy đầu tiên. Với các lỗi thực tế cần sửa đồng thời 2 file phụ thuộc nhau (ví dụ prefab + script C#), cơ chế này sẽ tự xóa mất phần sửa đúng ở file 1 trước khi agent kịp sửa file 2.
5. **Lỗi hạ tầng và phụ thuộc nặng:** Khâu ghi nhận lần thử đầu (`_keep_first_attempt` trong `frognano/runner.py`) bỏ qua việc chấm điểm đối với task không dùng Unity verifier (làm mất điểm hợp lệ 2 bài Coin Arena `ex-ca-09`, `ex-ca-12` của `A2+`), và `runtime: docker` bắt buộc chạy Docker Desktop/WSL2 (tốn thêm 2–4 GB RAM và chậm I/O bind-mount trên Windows).

---

## 2. Những cải tiến trong `v8-clean` — Cải thiện cái gì, ở đâu?

`v8-clean` gom cấu hình về **4 trụ cột nguyên lý**, tắt các cờ chậm/nhiễu (`audit_cards`, `compensation_note`, `special_values`) và bổ sung 8 cải tiến trực tiếp vào mã nguồn (mọi cờ mới mặc định tắt ở các cấu hình cũ để bảo toàn 100% tương thích ngược):

| Trụ cột | Cải tiến trong `v8-clean` | Vị trí mã nguồn | Tác dụng thực tế |
|---|---|---|---|
| **1. Tốc độ & Phục hồi** | **`Warm-Reset` cho `fresh_attempt`** (`fresh_attempt_warm_reset: true`) | `frognano/harness/leaf_unity/warm_reset.py`, `extension.py`, `fresh_attempt.py`, `runner.py` | Chụp snapshot `Assets/` 1 lần; khi retry chỉ khôi phục file thay đổi tại chỗ + `refresh_unity` trên Unity Editor đang mở thay vì tắt/mở lại Docker + Editor (`150 s` → `0,9 – 8,7 s`). |
| **1. Tốc độ & Phục hồi** | **`Targeted Probes`** (`targeted_probes: true`) | `frognano/harness/leaf_unity/harmful_edits.py`, `toolbox.py` | Trong `undo_harmful`, chạy thử đúng tập `test_names` đang fail trước; nếu không cải thiện thì loại nhanh ngay, không chạy lại toàn bộ PlayMode suite vô ích. |
| **2. NLP Loop & Context** | **Bật `LoopController` hoàn chỉnh** (`context_view: mask`, `thinking_policy: phase`) | `configs/v8-clean.yaml`, `loop_control.py`, `context_view.py`, `thinking_policy.py` | Che observation cũ theo khối (`obs_window=5`, `compact_every=10`, giữ nguyên KV-cache prefix) + giữ reasoning lượt gần nhất (`keep_last=1`) + giới hạn thinking theo pha (`after_edit: 1200`, `after_test_pass: 800`, `after_nav: 2400`) kèm `commit_on_cut: true` và `detect_loops: true`. |
| **3. Đúng gốc & Chống sửa giả** | **`NoteBudget` 3 tầng ưu tiên** (`note_budget: 2`) | `frognano/harness/leaf_unity/note_budget.py`, `toolbox.py` | Giới hạn tối đa 2 ghi chú `[harness]`/lượt theo thứ tự bằng chứng cứng: *Tier 1* (`undo_harmful`, `undo_refuted`, `console_frames`, `pass_note`) > *Tier 2* (`line_runs`, `new_failure`) > *Tier 3* (cảnh báo tĩnh). Giảm nhiễu cho model 4B. |
| **3. Đúng gốc & Chống sửa giả** | **`Semantic Diff Gate`** (`semantic_diff_gate: true`) | `frognano/harness/leaf_unity/idle_note.py`, `edit_guidance.py`, `toolbox.py`, `environment.py` | Bỏ câu xúi đoán bừa trong `idle_note`; nâng cấp `pass_note` thành cổng rà soát ngắn (đối chiếu diff có sửa đúng nguyên nhân gốc hay là hằng số bù trừ/workaround trước khi kết thúc). |
| **3. Tổng quát hóa đa file** | **`Multi-file Safe` & Best-State Checkpoint** (`multi_file_safe: true`) | `frognano/harness/leaf_unity/refuted_edits.py` | Cấp cửa sổ bảo vệ 1 lượt cho lần chỉnh sửa đầu tiên chưa đổi kết quả test (để agent kịp sửa file thứ 2 có phụ thuộc), đồng thời lưu `best_state` (trạng thái ít lỗi nhất) làm mốc hoàn tác. |
| **4. Hạ tầng & Độ tin cậy** | **Sửa bug chấm lần thử đầu Coin Arena** | `frognano/runner.py` (`_keep_first_attempt`) | Gọi `environment.compute_reward()` trước khi đóng cho các task không dùng Unity verifier (`ex-ca-09`, `ex-ca-12`). |
| **4. Hạ tầng & Độ tin cậy** | **`LocalHostRuntime` (`runtime: local`)** | `frognano/runtimes/local.py`, `config.py`, `runner.py` | Chạy trực tiếp 5 tool Leaf trên thư mục workspace cục bộ (khóa đường dẫn trong workspace và chặn lệnh `Bash` nguy hiểm), không cần Docker Desktop. |

---

## 3. Bảng so sánh kết quả `v7` vs `v8-clean`

### A. Kết quả chạy sống trên Unity `2022.3.62f3` thật (18 bài thuộc `exam-v7`)

Cấu hình chạy: `qwen3.5-4b-32k` (`num_ctx = 32768`, Google Colab Tesla T4 qua `colab ssh`), Unity `2022.3.62f3` cục bộ, `runtime: local`, 1 lượt mỗi bài, chấm bằng bộ 52 hidden PlayMode tests.

| Nhóm bài kiểm chứng sống (18 bài) | Bản `v7` (25/12) | Bản `v8-clean` (26/12) | Khớp hệt `gold.patch` | Ghi chú thực đo |
|---|---:|---:|---:|---|
| **10 bài bình thường** (5 Code + 5 Asset: `ex-rr-01, 03, 04, 05, 06, 10, 12, 13, 18, 19`) | 10 / 10 pass | **10 / 10 PASS sạch** *(0 regression, 0 error)* | **9 / 10** *(10/10 chỉ sửa 1 file)* | Trung bình **6,4 bước/bài**, **82,6 s agent** (LLM **48,7 s**); nén ngữ cảnh tới **-50,7%** (`ex-rr-05`). |
| **3 bài RedRunner `v7` từng KHÔNG sửa đúng gốc** (`ex-rr-08`, `ex-rr-54`, `ex-rr-56`) | **0 / 3** đúng gốc *(thua Leaf gốc)* | **3 / 3 PASS sạch** *(52/52 test ẩn)* | **3 / 3 (100%)** | Cứu sạch cả 3 bài: `TerrainGenerator.cs:82` (`i=1→0`), `Chest.cs:153` (`Collect()`), `GameManager.cs:212` (`OpenScreen`). |
| **5 bài `v7` từng trượt hoàn toàn** (`ex-rr-02`, `22`, `23`, `25`, `51`) | 0 / 5 | 0 / 5 *(0 error)* | 0 / 5 | `Warm-Reset` chạy ổn định **`0,92 s – 2,55 s`** mỗi lần retry (so với `150 s` của `v7`). |
| **Tổng cộng 18 bài sống** | **13/18 pass, ≤10/18 đúng gốc** | **13/18 PASS sạch, 12/13 khớp hệt `gold.patch` (92,3%)** | **12 / 18** | **Tăng ròng +3 bài sửa đúng gốc** mà không mất bài nào ở tập bình thường. |

#### Chi tiết 10 bài bình thường trên `v8-clean`

| Bài | Loại | Kết quả (52 test ẩn) | Số bước | Lượt thử | Warm-Reset | Thời gian Agent (LLM) | Khớp `gold.patch` |
|---|---|---|---:|---:|---:|---:|---|
| `ex-rr-01` | Asset | PASS (1.0) | 4 | 1 | — | 53,8 s (25,9 s) | Khớp hệt (1 file) |
| `ex-rr-03` | Asset | PASS (1.0) | 3 | 1 | — | 67,4 s (32,8 s) | Khớp hệt (1 file) |
| `ex-rr-04` | Code | PASS (1.0) | 5 | 1 | — | 88,1 s (54,9 s) | Khớp hệt (1 file) |
| `ex-rr-05` | Code | PASS (1.0) | 14 | 1 | — | 110,7 s (69,3 s) | Khớp hệt (1 file, context **-50,7%**) |
| `ex-rr-06` | Asset | PASS (1.0) | 3 | 1 | — | 54,4 s (27,1 s) | Khớp hệt (1 file) |
| `ex-rr-10` | Code | PASS (1.0) | 4 | 1 | — | 59,7 s (24,8 s) | Khớp hệt (1 file) |
| `ex-rr-12` | Code | PASS (1.0) | 14 | 1 | — | 111,7 s (73,3 s) | Khớp hệt (1 file) |
| `ex-rr-13` | Code | PASS (1.0) | 10 | 2 | **6,98 s** | 150,0 s (108,7 s) | Tương đương ngữ nghĩa (1 file) |
| `ex-rr-18` | Asset | PASS (1.0) | 4 | 1 | — | 70,1 s (40,2 s) | Khớp hệt (1 file) |
| `ex-rr-19` | Asset | PASS (1.0) | 3 | 1 | — | 60,3 s (30,2 s) | Khớp hệt (1 file) |

#### Chi tiết 3 bài hồi quy được `v8-clean` cứu về đúng gốc

| Bài | Lỗi gốc (`gold.patch`) | Kết quả `v8-clean` | Hiệu năng đo được |
|---|---|---|---|
| `ex-rr-08` | `TerrainGenerator.cs:82`: `for (int i = 1; ...)` → `i = 0` | Khớp hệt 100%, 52/52 test ẩn PASS | Cứu ở lượt 2 qua **`Warm-Reset` 8,69 s** (nhanh hơn **17,3×** so với 150 s); context **-46,2%** (`49.718 → 26.757` ký tự) |
| `ex-rr-54` | `Chest.cs:153`: khôi phục `Collect ();` | Khớp hệt 100%, 52/52 test ẩn PASS | Giải sạch ngay lượt 1 trong **8 bước**; context **-17,0%** |
| `ex-rr-56` | `GameManager.cs:212`: khôi phục `UIManager.Singleton.OpenScreen(startScreen);` | Khớp hệt 100%, 52/52 test ẩn PASS | Giải sạch chỉ sửa đúng 1 file, 1 dòng |

### B. Kết quả chạy sống trên 10 bài đa vị trí & đa lỗi (`multi-place-dev` + `multi-fault`, 27/12/2026): `v8-clean` vs `v8-final (Nanbeige 3B + Dflash2)`

Số liệu gốc: `docs/reports/v8-clean-multi-place-dev-8tasks.json` và log chấm Unity `mf-ca-7` / `mf-rr-10` (chạy trên Unity `2022.3.62f3` thật, `qwen3.5-4b-32k` trên Colab T4, `runtime: local` không cần Docker; đối chiếu trực tiếp với báo cáo `origin/v8-final:docs/reports/nanbeige-v8-2026-12-27/README.md`).

| Bài | Game | Dạng lỗi | `v8-final` *(Nanbeige 3B + Dflash2)* | **`v8-clean` *(Qwen 4B, T4)*** | Thời gian LLM (`v8-clean` vs `v8-final`) | Cơ chế `v8-clean` thực đo |
|---|---|---|---|---|---|---|
| `mp-dev-01` | RedRunner | 2 file code (closed) | PASS *(5,8 phút)* | **PASS (`52/52`)** *(11 bước, lượt 1)* | **1,24 phút** vs 5,8 phút (**4,7× nhanh hơn**) | **`multi_file_safe` (`grace=1`)** giữ file 1 sống sót |
| `mp-dev-02` | RedRunner | 2 file mixed (closed) | PASS *(7,8 phút)* | **PASS (`52/52`)** *(7 bước, lượt 1)* | **0,89 phút** vs 7,8 phút (**8,8× nhanh hơn**) | Giải sạch ngay lượt đầu |
| `mp-dev-03` | Coin Arena | 2 file code (closed) | **PASS** *(27,3 phút)* | Chưa qua *(3/4 test mục tiêu)* | 1,32 phút vs 27,3 phút | `grace=1`, còn sót 1 test `Armor` |
| `mp-dev-04` | Coin Arena | 3 file mixed (closed) | Trượt *(32,4 phút)* | Trượt *(27 bước, 3 lượt)* | 5,51 phút vs 32,4 phút | Lỗi 3 file khó, cả 2 bản đều chưa qua |
| `mp-dev-05` | RedRunner | 2 file mixed (cascade) | PASS *(7,5 phút)* | **PASS (`52/52`)** *(26 bước, lượt 2)* | **3,38 phút** vs 7,5 phút (**2,2× nhanh hơn**) | Cứu bằng **`Warm-Reset` 8,74 s** |
| `mp-dev-06` | RedRunner | 2 file code (cascade) | **Trượt** *(31,5 phút, 0/2)* | **PASS (`52/52`)** *(28 bước, lượt 2)* | **3,39 phút** vs 31,5 phút (FAIL) | Cứu bằng **`Warm-Reset` 8,36 s** |
| `mp-dev-07` | Coin Arena | 2 file code (inverse) | PASS *(5,8 phút)* | **PASS (`13/13`)** *(9 bước, lượt 1)* | **0,86 phút** vs 5,8 phút (**6,7× nhanh hơn**) | Giải sạch ngay lượt 1 (51 s LLM) |
| `mp-dev-08` | RedRunner | 2 file mixed (indep.) | PASS *(9,5 phút)* | **PASS (`52/52`)** *(34 bước, lượt 2)* | **4,80 phút** vs 9,5 phút (**2,0× nhanh hơn**) | Cứu bằng **`Warm-Reset` 8,27 s** |
| **`mf-ca-7`** | Coin Arena | **7 lỗi độc lập** | PASS *(4,7 phút, 7/7)* | **PASS (`13/13`, 7/7 lỗi)** *(lượt 3)* | **5,50 phút** vs 4,7 phút | Cứu bằng **`Warm-Reset` 5,97 s**, 0 regression |
| **`mf-rr-10`** | RedRunner | **10 lỗi độc lập** | Trượt *(30,9 phút, 0/10)* | Trượt *(dừng ở lượt 2)* | — | Cả 2 bản đều chưa qua bài 10 lỗi RedRunner |
| **Tổng kết** | **2 game** | **10 bài đa vị trí/đa lỗi** | **7 / 10** *(RR 4/6, CA 3/4)* | **7 / 10** *(RR **5/6**, CA 2/4)* | **Nhanh hơn 2× – 8,8×** trên các bài `mp-dev` | **`Warm-Reset` 6,0–8,7 s**, **`multi_file_safe`** hoạt động thật |

- **Tổng kết toàn bộ thực nghiệm sống trên Unity thật của `v8-clean` đến 27/12/2026: `20 / 28` bài PASS sạch** (`10/10` bài bình thường `exam-v7` + `3/3` bài hồi quy `v7` + `0/5` bài `v7` trượt hoàn toàn + `6/8` bài đa vị trí `multi-place-dev` + `1/2` bài đa lỗi `mf-ca-7`/`mf-rr-10`; không dùng Docker Desktop).

### C. Đo định lượng cơ chế hệ thống & kiểm thử tự động (`eval_v8_offline.py`, `pytest`)

| Hạng mục đo | Bản `v7` | Bản `v8-clean` | Mức cải thiện |
|---|---:|---:|---|
| **Kiểm thử tự động (`pytest`)** | 59 test `v7` | **67 / 67 PASS** (59 `v7` + 8 `v8`) | 0 lỗi hồi quy trên toàn bộ cơ chế cũ |
| **Thời gian mỗi lần retry (`fresh_attempt`)** | 150,0 s (cold restart) | **0,08 s** khôi phục file / **0,92 – 8,69 s** thực tế trên Unity | **Nhanh hơn 17× – 100×**, tiết kiệm ~140 s/retry |
| **Sống sót lỗi đa file phụ thuộc nhau** (10 ca) | 0 / 10 | **10 / 10** (`multi_file_safe`) | Hết tự xóa nhầm file 1 khi cần sửa 2 file |
| **Probe ẩn `undo_harmful`** | 3 full PlayMode suite | **0 full suite** (3 targeted probe) | Loại bỏ full-suite vô ích khi probe không cải thiện |
| **Nhiễu ghi chú `[harness]` / lượt** | 5 ghi chú (820 ký tự) | **2 ghi chú Tier 1** (95 ký tự) | **Giảm 88,4% nhiễu prompt** |
| **Dung lượng prompt (phiên 25 lượt)** | 69.681 ký tự (`loop: off`) | **24.878 ký tự** (che 14 obs cũ) | **Giảm 64,3% dung lượng prompt** |
| **Yêu cầu Docker Desktop** | Bắt buộc (`docker`) | **Không cần** (`local`) | Tiết kiệm 2–4 GB RAM, bỏ lỗi treo WSL2 |

---

## 4. Giới hạn và bước tiếp theo

- **Phạm vi đo:** Bộ `exam-v7` đã được mở từ ngày 25/12/2026 nên kết quả 18 bài trên đây là **số liệu phát triển/chẩn đoán (dev comparison)** trên tập mẫu đại diện (8 bài khó nhất + 10 bài bình thường), chưa chạy lại toàn bộ 78/78 bài và chưa đánh giá trên bộ lỗi hoàn toàn mới sau khi đóng băng `v8-clean`.
- **Mô hình & seed:** Mới chạy 1 seed (`seed = 42`) trên `qwen3.5-4b-32k` (Ollama T4); chưa chạy kiểm chứng chéo trên `FrogNano-4B`.
- **5 bài cực khó chưa giải được** (`ex-rr-02`, `ex-rr-22`, `ex-rr-23`, `ex-rr-25`, `ex-rr-51`): đây là giới hạn suy luận/định vị hiện tại của model 4B trên các lỗi logic ẩn sâu hoặc collider đặc thù, cần bộ kiểm chứng đa file và game mới (Giai đoạn 4) để đánh giá tổng quát hóa sạch trước khi bảo vệ.
