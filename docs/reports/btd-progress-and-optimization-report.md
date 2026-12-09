# Báo Cáo Tiến Độ & Cải Tiến Hệ Thống Unity-EvoHarness (Leaf-Unity)

**Mã nguồn:** `unity-Harness` — Nhánh `BTD` (`origin/BTD`, phân nhánh từ `main` tại `7f23049`)  
**Ngày lập báo cáo:** 09/12/2026  

---

## Tóm tắt điều hành

Dự án **Unity-EvoHarness (Leaf-Unity)** xây dựng và tối ưu hóa coding-agent harness cho **mô hình ngôn ngữ cục bộ cỡ nhỏ (`< 6B` tham số)** nhằm tự động sửa lỗi game Unity thực tế (cả mã nguồn **C#** lẫn **serialized YAML assets**: `.prefab`, `.unity` scene overrides, `.asset` ScriptableObject và `.anim` AnimationEvents).

Báo cáo này trình bày đầy đủ theo 4 phần:
1. **Base ban đầu khi chưa có Unity harness & các bản harness trước đó có gì?** (Từ `microsoft/FrogNano` gốc → Pilot Coin Arena tự viết → Baseline Leaf gốc không có Unity tool → Leaf-Unity bản P5 trên RedRunner).
2. **Ta đã kế thừa và giữ lại những gì?**
3. **Sau khi cải thiện trên nhánh `BTD`, ta đã làm được gì?**
4. **Đã tối ưu được gì và tốt hơn ở điểm nào?** (Đối chiếu trực tiếp Trước–Sau bằng số liệu thực đo).

---

## Phần 1: Base Ban Đầu (Chưa Có Harness) & Các Bản Harness Trước Đó

```mermaid
flowchart LR
    M0["Mốc 0: Base gốc<br/>microsoft/FrogNano<br/>(Thuần Python/SWE-bench,<br/>chưa có Unity)"] --> M1["Mốc 1: Pilot v0<br/>Coin Arena Headless<br/>(dotnet/NUnit, 3 prefab,<br/>hiệu ứng trần 90%+)"]
    M0 --> M2["Mốc 2: Baseline Leaf gốc<br/>Coin Arena (0 Unity tools)<br/>Asset chỉ 0-1/9 ở 32k"]
    M1 --> M3["Mốc 3: Leaf-Unity v1 (P5)<br/>RedRunner + Unity 2022.3<br/>7 tools, 128k, 42 tasks<br/>(Asset 22.2%, 78% fail loop)"]
    M2 --> M3
    M3 --> M4["Mốc 4: Leaf-Unity BTD<br/>Anti-Loop SSE + SQLite Graph<br/>+ F0-F4 + Matrix & H0-H3<br/>(HIỆN TẠI)"]
```

### 1.1. Mốc 0 — Base gốc khi chưa có Unity harness (`microsoft/FrogNano` upstream, `12e5589..5163f3d`)
- **Bản chất:** Đây là harness đánh giá coding-agent mã nguồn mở của Microsoft dành cho **Python / SWE-bench** (`pytest`, `django`, `requests`), chạy trên Docker/Kubernetes với vòng lặp `Leaf` (`frognano/harness/leaf/agent.py`) và bộ công cụ bash/file cơ bản.
- **Chưa có gì cho Unity:** Không kết nối được Unity Editor, không đọc/sửa được cấu trúc Unity YAML (`.prefab`, `.unity`, `.asset`, `.anim`), không có thang phản hồi `F0–F4`, không có phân tích lỗi tài nguyên game.
- **Kiểm chuẩn chạy local (Phase 0c–0d, 01–02/12/2026 — [phase0c-report.md](phase0c-report.md), [phase0d-report.md](phase0d-report.md)):**
  - Chạy thử 3 bài SWE-bench (`pytest-5809`, `django-11099`, `pytest-7432`) trên PC cục bộ: Qwen3.5-4B đạt `2/3`, Spark-X2.6-4B đạt `3/3`.
  - Phát hiện lỗi đếm token tool output rơi về `bytes/4` (đếm thiếu `17–34%`) và đã sửa bằng cách gắn tokenizer Hugging Face khớp 100% vocabulary GGUF (`248,077/248,077` cho Qwen; `131,072/131,072` cho Spark).

### 1.2. Mốc 1 — Bản harness thử nghiệm đầu tiên (Pilot Headless trên Coin Arena, 01/12/2026 — [pilot-headless-report.md](pilot-headless-report.md))
- **Bản chất:** Harness tự viết đầu tiên, chạy **headless qua `dotnet + NUnit`** (chưa có Unity Editor thật) trên dự án mini **Coin Arena** (10 task, chỉ 3 prefab).
- **Kết quả với Qwen3.5-4B (32k, 60 episodes):** `F2 = 93%`, `F4 = 90%`, nhóm `asset = 100%` ở cả F2 và F4, median `~31 s/ep` (`F4` tốn ít lượt hơn: `6` vs `9` và gần nửa prompt token: `16,106` vs `36,688`).
- **Hạn chế lớn:** Bài toán quá nhỏ và dễ (**hiệu ứng trần 90%+**), chỉ có 3 prefab nên không tạo được nhiễu để kiểm chứng `H1/H2`, và chưa chạy được PlayMode trên Unity thật.

### 1.3. Mốc 2 — Mốc đối chứng "Leaf gốc không có Unity harness" trên Coin Arena (02/12/2026 — [coin-arena-baseline-report.md](coin-arena-baseline-report.md))
Để đo xem **bản Leaf gốc (không thêm tool Unity, không có F0–F4)** làm được tới đâu trên bài toán game Unity, ta chạy trực tiếp Leaf gốc trên cùng 10 task Coin Arena (30 episodes/model):

| Cấu hình Leaf gốc (0 Unity tools, 0 F0–F4) | Đạt sạch (không regression) | Asset (`n=9`) | Code (`n=15`) | Feature (`n=6`) | Ghi chú thất bại chính |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Qwen3.5-4B (32k, v2)** | `20/30` (`66.7%`) | **`1/9` (`11.1%`)** | `13/15` | `6/6` | Sửa tay YAML sai `fileID`, `guid`, `m_Component` làm hỏng prefab |
| **Spark-X2.6-4B Q4 (32k, v2)** | `16/30` (`53.3%`) | **`0/9` (`0.0%`)** | `12/15` | `5/6` | Đọc rộng 8–28 file → hết sạch context 24.6k trước khi kịp sửa (`9/9` asset không có 1 lần Edit nào) |
| **Qwen3.5-4B (128k ablation)** | `24/30` (`80.0%`) | `4/9` (`44.4%`) | `14/15` | `6/6` | Vẫn có 6 episode chạm trần 8,192 token suy luận |
| **Spark-X2.6-4B Q4 (128k ablation)** | `28/30` (`93.3%`) | `8/9` (`88.9%`) | `14/15` | `6/6` | Thoát nghẽn context ở project nhỏ 3 prefab |

> [!NOTE]
> **Kết luận từ Mốc 2:** Khi chưa có Unity harness, **điểm yếu chí mạng của Leaf gốc nằm ở lỗi Asset (`0/9` đến `1/9` ở 32k)** do phải tự sửa tay YAML Unity và dễ cạn context. Tăng context lên 128k cứu được project nhỏ 3 prefab, nhưng chưa phản ánh độ khó thật của game Unity nhiều scene/prefab.

### 1.4. Mốc 3 — Bản Leaf-Unity v1 trên game thật RedRunner (Pilot P5, 07–08/12/2026 — commit `7f23049`, [p5-redrunner-pilot-report.md](p5-redrunner-pilot-report.md))
Chuyển sang game thật **RedRunner** chạy **Unity 2022.3 LTS PlayMode Headless** (42 tasks: 12 `dev` + 30 `test` held-out; nhiều prefab gây nhiễu gồm **72 prefab không nằm trong scene**), bổ sung **7 Unity tools**, cô lập multi-worker (`c6e6649`), chống sửa `Assets/Tests` (`e3c80c3`), chạy 128k trên PC + Colab ngrok (`4a89ae1`) và retry thô khi bị cắt thinking (`78eea4c`).

**Kết quả thực đo P5 (72 episodes trên 12 dev tasks — ngay trước khi nhánh `BTD` cải tiến):**

| Chỉ số đo ở P5 (Leaf-Unity bản trước `BTD`) | Qwen3.5-4B (PC) | Spark-X2.6-4B (9 PC + 27 Colab T4) |
| :--- | :---: | :---: |
| **Tỷ lệ sửa sạch (Clean Pass)** | `38.9%` | `33.3%` |
| **Lỗi thuần C# (Code Faults)** | `55.6%` | `44.4%` |
| **Lỗi tài nguyên Unity (Asset Faults)** | **`22.2%`** | **`22.2%`** |
| **Nhóm bài dễ (Easy Floor)** | `83.3%` | `33.3%` |
| **Thời gian trung bình / episode** | `346.7 s/ep` | `891.6 s/ep` |

**Bốn nút cổ chai lộ rõ ở bản Leaf-Unity P5:**
1. **78% episode thất bại (36/46) chết vì vòng lặp suy luận (`max_tokens_per_turn`):** Mô hình đốt sạch **8,192 thinking tokens**, trả về **0 ký tự content và 0 tool call** (Spark lặp `79–215` từ `"Wait/Hmm/Actually"` mỗi turn bị cắt; Qwen lặp nguyên đoạn văn `100%`). Cơ chế retry cũ chỉ gọi lại *sau khi* đã lãng phí trọn 8,192 tokens và không có trần retry.
2. **Tụt mạnh ở lỗi Asset (`22.2%`) khi bước sang game thật:** Không có đồ thị Code–Asset để chỉ ra prefab/scene override nào liên quan đến triệu chứng runtime giữa hàng chục prefab gây nhiễu.
3. **Thiếu thang thực nghiệm `F0–F4` và hạ tầng kiểm định `H0–H3`:** Chưa tách được 5 mức phản hồi `F0–F4`, chưa có phân tích `Agent Edit Localization`, chưa có báo cáo bootstrap `H0–H3` và chưa có trình chạy ma trận tự động cho 30 task `test`.
4. **Proxy Colab chặn streaming:** `ollama_remote.ipynb` cũ gom trọn response bằng `answer.read()`, khiến cơ chế ngắt sớm theo luồng SSE không hoạt động được qua Colab.

---

## Phần 2: Ta Đã Kế Thừa Và Giữ Lại Những Gì?

Để đảm bảo kết quả thực nghiệm minh bạch, tái lập được và **không lẫn biến nhiễu**, ta chủ động giữ nguyên vẹn các thành phần lõi đã kiểm chứng từ Mốc 0 → Mốc 3:

| Thành phần giữ lại | Nguồn gốc | Lý do giữ nguyên |
| :--- | :--- | :--- |
| **Vòng lặp agent `frognano/harness/leaf/agent.py`** | Mốc 0 (`microsoft/FrogNano`) | **0 dòng chỉnh sửa** so với `main` — đảm bảo khác biệt giữa `F0–F4` đến thuần túy từ tín hiệu phản hồi & định vị, không phải do sửa prompt hay vòng lặp. |
| **Đúng 7 công cụ Unity (`toolbox.py`)** | Mốc 3 (`Leaf-Unity v1`) | Không thêm tool tra cứu đồ thị mới (tránh làm quá tải không gian hành động cho model `2B–4B`); đẩy kết quả định vị `F3`/`F4` dạng **push-based** ngay trong phản hồi test. |
| **Bộ 42 tasks RedRunner & Verifier Unity Headless** | Mốc 3 (`P3–P4`) | Đã kiểm toán độc lập đạt **Gate 2 GO 100%** (`dev 12/12`, `alt 11/11`, `near-miss 12/12`; `all 42/42`, `alt 33/33`, `near-miss 41/41`). Giữ nguyên tắc **100% held-out cho 30 task `test`**. |
| **Cô lập Unity Editor, chấm song song, chặn sửa `Assets/Tests`, `resume: true`** | Mốc 3 (`Leaf-Unity v1`) | Đã chứng minh chạy ổn định không crash hạ tầng trên Windows + multi-worker. |
| **4 model 128k & GGUF-matched HF tokenizers** | Mốc 0d & Mốc 2 | Giữ chuẩn đếm token chính xác (không rơi về `bytes/4`) và không bị cắt context 32k như Mốc 2. |
| **Khung Colab + ngrok bearer auth + keep-alive** | Mốc 3 (`4a89ae1`) | Giữ nguyên quy trình kết nối an toàn, chỉ nâng cấp tầng proxy sang SSE streaming. |

---

## Phần 3: Sau Khi Cải Thiện (Nhánh `BTD`), Ta Đã Làm Được Gì?

Toàn bộ phần việc kỹ thuật cho **Step 8, Step 9, Step 10** và hạ tầng **Step 11–12** đã hoàn thiện, kiểm thử và push sạch lên `origin/BTD` qua **3 commits** (`32b333a`, `dd8e572`, `ad08377`):

### 3.1. Chống Overthinking bằng Streaming Early-Abort & Vá Colab SSE Proxy (`32b333a`)
- [ollama_client.py](../../frognano/harness/leaf/ollama_client.py), [config.py](../../frognano/config.py), [runner.py](../../frognano/runner.py):
  - Thêm **`abort_thinking_loop`**: đọc luồng suy luận thời gian thực (`delta.reasoning` của Ollama và `delta.reasoning_content` của `llama-server`/vLLM), phát hiện 3 dạng vòng lặp (`duplicate_paragraph`, `ngram_loop`, `backtrack_spiral`) để ngắt ngay giữa chừng thay vì chờ hết 8,192 tokens.
  - Thêm **`max_thinking_cutoffs`** (giới hạn số lần retry mỗi episode) và **`thinking_budget_chars`**.
- [ollama_remote.ipynb](../../scripts/colab/ollama_remote.ipynb): Vá local proxy sang **SSE streaming pass-through** (đẩy từng dòng `text/event-stream` và đóng kết nối upstream ngay khi client ngắt).

### 3.2. Đồ thị đa phương thức Code–Asset trên SQLite & Định vị PPR (`dd8e572`)
- [code_asset_graph.py](../../frognano/harness/leaf_unity/code_asset_graph.py):
  - Lập chỉ mục hợp nhất vào SQLite cho **C#** (class, kế thừa, method, property → backing field, serialized field, string literal) và **Unity YAML** (`.prefab`, `.unity` gồm cả `PrefabInstance` `m_Modifications`, `.asset`, `.anim`).
  - **Effective Value Resolution:** hiển thị giá trị hiệu lực trên scene kèm `[prefab default: ...]`.
  - **BFS Scene Reachability:** lọc từ `open_scene` (`Assets/Scenes/Play.unity`) để loại trừ 72 prefab nhiễu không dùng tới.
  - **Unified PPR:** xếp hạng Top-$k$ nghi phạm trên $G_{\text{code}}$ (`F3`) và $G_{\text{full}}$ (`F4`).
- [localization_metrics.py](../../frognano/harness/leaf_unity/localization_metrics.py) & [eval_localization.py](../../scripts/eval_localization.py): đo `hit@k`, `all_hit@k` ở mức file và mức tinh (`fine`).

### 3.3. Thang phản hồi có cấu trúc `F0–F4` (`dd8e572`)
- [feedback.py](../../frognano/harness/leaf_unity/feedback.py), [toolbox.py](../../frognano/harness/leaf_unity/toolbox.py), [extension.py](../../frognano/harness/leaf_unity/extension.py):
  - **`F0`:** Chỉ `PASS`/`FAIL` (tắt lọc `test_names`, vẫn hiện lỗi biên dịch C#).
  - **`F1`:** Log thô `Expected ...; actual ...` + raw stack trace + console (loại bỏ JSON cấu trúc `KEYPOINT_FAILED`, `state`, `rules`).
  - **`F2`:** Counterexample 3 trường (`Violated`, `Expected`, `Actual`, `Tick`) + chỉ giữ `_first_project_frame` khi có ngoại lệ C# trong project.
  - **`F3` / `F4`:** `F2` + Top-$k$ vị trí nghi phạm từ $G_{\text{code}}$ / $G_{\text{full}}$, tự hủy cache đồ thị khi agent sửa file, và ghi nhận `feedback` + `localized_runs` vào `trajectory["leaf_extension"]`.

### 3.4. Phân tích Trajectory, Báo cáo `H0–H3`, Matrix Runner & Verifier Audit (`ad08377`)
- [analysis.py](../../frognano/harness/leaf_unity/analysis.py): Trích xuất `Agent Edit Localization` từ tool calls + diff YAML/C# trong `assets_seed-<n>/`, đo chi phí token độc lập phần cứng, phân loại lỗi harness Gate 2.
- [report.py](../../frognano/harness/leaf_unity/report.py) & [report_experiment.py](../../scripts/report_experiment.py): Bootstrap **10,000 lần** cho `H0`, `H1`, `H2`, `H3` (scale interaction), Direction B và Gate 2. Đã xác minh khớp 100% số liệu P5 trên 72 episodes thực tế.
- [run_matrix.py](../../scripts/run_matrix.py) & [redrunner-test-128k.yaml](../../configs/redrunner-test-128k.yaml): Tự động chạy ma trận `4 models × 5 conditions` trên 30 task held-out (`rr-test-*`), tự resume, tự xuất `report.md` / `report.json` sau mỗi cell (đã `--dry-run` xác minh đủ 20 cells).
- [check_verifier_gate.py](../../scripts/check_verifier_gate.py) và bộ test mới trong [test_local_backend.py](../../tests/test_local_backend.py), [test_feedback_and_graph.py](../../tests/test_feedback_and_graph.py), [test_analysis_and_report.py](../../tests/test_analysis_and_report.py).

---

## Phần 4: Đã Tối Ưu Được Gì Và Tốt Hơn Ở Điểm Nào?

Bảng đối chiếu trực tiếp giữa **các mốc trước (`FrogNano` gốc / Leaf-only / Leaf-Unity P5)** và **bản cải tiến `BTD`** dựa trên số liệu đã đo và kiểm thử:

| Hạng mục | Trước cải tiến (Base gốc / P5) | Sau cải tiến (`BTD`) | Tối ưu & Giá trị mang lại |
| :--- | :--- | :--- | :--- |
| **Khả năng xử lý Unity Asset** | Base `FrogNano` gốc: 0 công cụ Unity; Leaf-only trên Coin Arena 32k chỉ đạt **`0/9 – 1/9`** asset; Leaf-Unity P5 trên RedRunner tụt còn **`22.2%`** asset | Đồ thị SQLite `G_full` (C# + `.prefab`/`.unity`/`.asset`/`.anim`) + BFS loại 72 prefab nhiễu + Effective Value Resolution đẩy thẳng Top-$k$ vào `F4` | Định vị offline trên 12 dev tasks: Asset `fine_hit@1 = 66.7%`, `fine_hit@3 = 83.3%`, **`fine_hit@5 = 100.0%` (6/6)** so với **`0.0%`** của đồ thị thuần code `F3` |
| **An toàn trên lỗi thuần C# (H2)** | `F3` ($G_{\text{code}}$) đạt `fine_hit@5 = 66.7%` (4/6) | `F4` ($G_{\text{full}}$) giữ nguyên **`fine_hit@5 = 66.7%` (4/6)** | **0% suy giảm** trên lỗi code khi thêm tầng asset |
| **Phân biệt lỗi cùng triệu chứng (Symptom-Twin)** | `F3` chỉ đạt `fine_hit@5 = 33.3%` (2/6) | `F4` đạt **`fine_hit@5 = 100.0%` (6/6)** | **Tăng gấp 3 lần (+66.7 điểm phần trăm)** |
| **Chống vòng lặp suy luận (Overthinking)** | Chiếm **78% (36/46)** episode hỏng ở P5; chờ đốt hết 8,192 tokens rồi mới retry, không có trần | Streaming early-abort trực tuyến (`duplicate_paragraph`, `ngram_loop`, `backtrack_spiral`) + `max_thinking_cutoffs` | Hiệu chuẩn trên **2,241 turns thực tế P5**: bắt **100%** lượt cutoff (`16/16` Qwen, `20/20` Spark), **tiết kiệm 62.1% (Qwen) và 33.8% (Spark)** token lãng phí, FP rất thấp (`0.25%` / `1.69%`) |
| **Tốc độ dựng đồ thị Code–Asset** | Bản đầu quét $O(N^2)$ theo GUID mất **6.45 giây** trên RedRunner | Chỉ mục `_components_by_file` + `_pending_asset_refs` trên SQLite (~11,966 nodes, ~24,984 edges) mất **~0.95 giây** | **Nhanh hơn ~6.8 lần**, đủ nhanh để rebuild tức thời khi agent chỉnh sửa file |
| **Chạy từ xa qua Colab GPU** | Proxy `ollama_remote.ipynb` cũ gom trọn phản hồi (`answer.read()`), phá vỡ streaming; T4 chậm (~`103.4 chars/s`) | Proxy SSE truyền từng dòng `text/event-stream`, đóng upstream ngay khi ngắt; sẵn sàng chạy trên **Colab L4** | Kích hoạt được `abort_thinking_loop` qua Colab, tránh quá nhiệt GPU PC (`80–81 °C`) và rút ngắn đáng kể thời gian chạy |
| **Tự động hóa & Kiểm soát khoa học** | Chạy tay từng preset, tổng hợp báo cáo thủ công | `run_matrix.py` tự chạy & tự resume đủ 20 cells (`4 × 5`), tự sinh báo cáo bootstrap 10,000 lần (`H0–H3`) | Loại bỏ sai sót thủ công, giữ **0 dòng sửa `agent.py`**, giữ 30 task `test` held-out 100%, full `pytest` đạt **623 passed** (coverage `>= 85%`) |

---

## Phần 5: Việc Còn Lại Để Hoàn Tất

Toàn bộ hạ tầng phần mềm đã hoàn chỉnh và được kiểm thử sạch; các bước cuối cùng là **thẩm định và chạy thu thập dữ liệu thực nghiệm**:

1. **Reviewer-1 Pass (thủ công):** Hoàn tất rà soát `phase0/runs/p3-tasks-2026-12-05/review-sheet.csv`.
2. **Step 11 — Dev Pilot (`F0–F4`, 12 dev tasks × 3 seeds = 180 ep/model):** Chạy trên Colab L4 (~**9–13 giờ**) để kiểm chứng thực tế `F4 > F3 > F2 > F1 > F0` trên Unity Editor.
3. **Step 12 — Main Test Matrix (30 held-out test tasks × 3 seeds = 1,800 ep cho 4 models × 5 conditions):** Chạy cuốn chiếu trên Colab L4 (~**105–150 giờ** tổng, tự resume), tự động sinh báo cáo cuối cùng cho `H0–H3` và merge `BTD` vào `main`.
