# Báo Cáo Tiến Độ & Cải Tiến Hệ Thống Unity-EvoHarness (Leaf-Unity)

**Mã nguồn:** `unity-Harness` — Nhánh `BTD` (`origin/BTD`, phân nhánh từ `main` tại `7f23049`)  
**Ngày cập nhật:** 09/12/2026  

---

## Tóm tắt điều hành

Dự án **Unity-EvoHarness (Leaf-Unity)** xây dựng và tối ưu hóa coding-agent harness cho **mô hình ngôn ngữ cục bộ cỡ nhỏ (`< 6B` tham số)** nhằm tự động sửa lỗi game Unity thực tế (cả mã nguồn **C#** lẫn **serialized YAML assets**: `.prefab`, `.unity` scene overrides, `.asset` ScriptableObject và `.anim` AnimationEvents).

Báo cáo này tổng hợp đầy đủ 6 nội dung:
1. **Cơ chế vận hành của 1 episode & thang phản hồi `F0–F4`** (hệ thống chạy ở đâu, Unity tự chơi game thế nào, model nhìn thấy gì).
2. **Base ban đầu khi chưa có Unity harness & các bản harness trước đó** (từ `microsoft/FrogNano` gốc → Pilot Coin Arena → Baseline Leaf gốc → Leaf-Unity P5 trên RedRunner).
3. **Ta đã kế thừa và giữ lại những gì?**
4. **Sau khi cải thiện trên nhánh `BTD`, ta đã làm được gì?**
5. **Đã tối ưu được gì và tốt hơn ở điểm nào?** (Đối chiếu Trước–Sau kèm số liệu thực đo).
6. **Các lưu ý khoa học, giới hạn hiện tại & lộ trình hoàn tất Step 11–12.**

---

## Phần 1: Cơ Chế Vận Hành Một Episode & Thang Phản Hồi `F0–F4`

### 1.1. Hệ thống chạy ở đâu và Unity "chơi game" thế nào?
Trong mỗi episode, **4 thành phần** phối hợp song song:
1. **Model Server (Ollama trên PC hoặc Colab L4 qua ngrok):** Đóng vai *lập trình viên* — chỉ nhận lịch sử hội thoại (`messages`) và trả về suy luận (`thinking`) + lệnh gọi tool (`tool_calls`). Model **không** chạy game.
2. **Unity 2022.3 LTS Editor Headless (`-batchmode -nographics`, chạy trên Windows):** Là thành phần **chạy game thật**. Unity nạp màn `Assets/Scenes/Play.unity`, chạy toàn bộ động cơ vật lý (`FixedUpdate`, `Rigidbody2D`, `Collider2D`, `AnimationEvent`...) và thực thi các kịch bản **PlayMode Test (`[UnityTest]`)** viết sẵn bằng C# (mô phỏng người chơi bấm nhảy, chạy, ăn xu, mở rương, chạm gai...).
3. **Docker Container (trên Windows):** Chạy các công cụ đọc/sửa file và shell gốc của Leaf, dùng chung thư mục `Assets/` với Unity Editor qua bind-mount (mọi sửa đổi vào `Assets/Tests/` đều bị chặn).
4. **Harness Runner (Python):** Điều phối vòng lặp `LeafAgent` (tối đa `50` bước, `122,880` tokens), nhận kết quả test qua cầu nối **MCP-for-Unity**, định dạng phản hồi `F0–F4` và cuối cùng giao cho một **Unity Editor chấm điểm độc lập** chạy bộ **hidden tests + regression tests** mà model chưa từng thấy.

### 1.2. Thang phản hồi `F0–F4` là gì và tác dụng gì?
`F0–F4` là **5 cấp độ giàu thông tin** của kết quả trả về mỗi khi model gọi `run_tests` (giữ nguyên mọi tham số khác để bóc tách đóng góp của từng thành phần):

| Mức | Nội dung trả về cho Model | Tác dụng trong nghiên cứu |
| :--- | :--- | :--- |
| **`F0`** | Chỉ `PASS` / `FAIL` (tắt lọc `test_names`, vẫn hiện lỗi biên dịch C#). | Mốc sàn tối thiểu. |
| **`F1`** | Log lỗi thô `Expected ...; actual ...` + raw stack trace + console. | Baseline thực tế chưa cấu trúc hóa. |
| **`F2`** | Counterexample gọn 3 trường (`Violated`, `Expected`, `Actual`, `Tick`) + tối đa 1 stack frame của project. | Giảm nhiễu token cho model `< 6B`; kiểm chứng **`H0`** (`F2 > F1 > F0`). |
| **`F3`** | `F2` + Top-5 vị trí nghi phạm trên đồ thị **thuần C#** ($G_{\text{code}}$). | Đối chứng định vị kiểu truyền thống (mù lỗi asset). |
| **`F4`** | `F2` + Top-5 vị trí nghi phạm trên đồ thị **Code + Asset** ($G_{\text{full}}$) kèm giá trị hiệu lực trên scene/prefab. | Đóng góp cốt lõi: kiểm chứng **`H1`** (vượt `F3` trên lỗi asset), **`H2`** (không tụt trên lỗi code) và **`H3`** (tương tác theo quy mô model). |

---

## Phần 2: Base Ban Đầu (Chưa Có Harness) & Các Bản Harness Trước Đó

```mermaid
flowchart LR
    M0["Mốc 0: Base gốc<br/>microsoft/FrogNano<br/>(Thuần Python/SWE-bench,<br/>chưa có Unity)"] --> M1["Mốc 1: Pilot v0<br/>Coin Arena Headless<br/>(dotnet/NUnit, 3 prefab,<br/>hiệu ứng trần 90%+)"]
    M0 --> M2["Mốc 2: Baseline Leaf gốc<br/>Coin Arena (0 Unity tools)<br/>Asset chỉ 0-1/9 ở 32k"]
    M1 --> M3["Mốc 3: Leaf-Unity v1 (P5)<br/>RedRunner + Unity 2022.3<br/>7 tools, 128k, 42 tasks<br/>(Asset 22.2%, 78% fail loop)"]
    M2 --> M3
    M3 --> M4["Mốc 4: Leaf-Unity BTD<br/>Anti-Loop SSE + SQLite Graph<br/>+ F0-F4 + Matrix & H0-H3<br/>(HIỆN TẠI)"]
```

### 2.1. Mốc 0 — Base gốc khi chưa có Unity harness (`microsoft/FrogNano` upstream, `12e5589..5163f3d`)
- Harness mã nguồn mở của Microsoft dành cho **Python / SWE-bench** (`pytest`, `django`, `requests`), chạy trên Docker/Kubernetes với vòng lặp `Leaf` và công cụ bash/file cơ bản. Chưa có kết nối Unity Editor, chưa hiểu Unity YAML và chưa có `F0–F4`.
- **Phase 0c–0d (01–02/12/2026 — [phase0c-report.md](phase0c-report.md), [phase0d-report.md](phase0d-report.md)):** Chạy kiểm chuẩn trên 3 bài SWE-bench (`pytest-5809`, `django-11099`, `pytest-7432`) đạt `2/3` (Qwen) và `3/3` (Spark); sửa lỗi đếm token tool output bằng `bytes/4` (đếm thiếu `17–34%`) sang tokenizer Hugging Face khớp 100% vocabulary GGUF.

### 2.2. Mốc 1 — Bản harness thử nghiệm đầu tiên (Pilot Headless Coin Arena, 01/12/2026 — [pilot-headless-report.md](pilot-headless-report.md))
- Harness tự viết chạy **headless bằng `dotnet + NUnit`** (chưa có Unity Editor thật) trên dự án mini **Coin Arena** (10 tasks, chỉ 3 prefab).
- Qwen3.5-4B (32k, 60 ep): `F2 = 93%`, `F4 = 90%`, `asset = 100%` ở cả hai mức, median `~31 s/ep`.
- **Hạn chế:** Project quá nhỏ tạo **hiệu ứng trần 90%+**, chưa đo được sự khác biệt giữa `F0–F4` và chưa chạy PlayMode thật.

### 2.3. Mốc 2 — Baseline "Leaf gốc không có Unity harness" trên Coin Arena (02/12/2026 — [coin-arena-baseline-report.md](coin-arena-baseline-report.md))

| Cấu hình Leaf gốc (0 Unity tools, 0 F0–F4) | Đạt sạch (không regression) | Asset (`n=9`) | Code (`n=15`) | Feature (`n=6`) | Nguyên nhân thất bại chính |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Qwen3.5-4B (32k, v2)** | `20/30` (`66.7%`) | **`1/9` (`11.1%`)** | `13/15` | `6/6` | Sửa tay YAML sai `fileID`, `guid`, `m_Component` làm hỏng prefab |
| **Spark-X2.6-4B Q4 (32k, v2)** | `16/30` (`53.3%`) | **`0/9` (`0.0%`)** | `12/15` | `5/6` | Đọc rộng 8–28 file → cạn context 24.6k (`9/9` asset không sửa dòng nào) |
| **Qwen3.5-4B (128k ablation)** | `24/30` (`80.0%`) | `4/9` (`44.4%`) | `14/15` | `6/6` | Vẫn có 6 ep chạm trần 8,192 token suy luận |
| **Spark-X2.6-4B Q4 (128k ablation)** | `28/30` (`93.3%`) | `8/9` (`88.9%`) | `14/15` | `6/6` | Thoát nghẽn context trên project nhỏ 3 prefab |

### 2.4. Mốc 3 — Leaf-Unity v1 trên game thật RedRunner (Pilot P5, 07–08/12/2026 — commit `7f23049`, [p5-redrunner-pilot-report.md](p5-redrunner-pilot-report.md))
Chuyển sang game thật **RedRunner** chạy **Unity 2022.3 LTS PlayMode Headless** (42 tasks: 12 `dev` + 30 `test` held-out; 72 prefab nhiễu không nằm trong scene), trang bị 7 Unity tools, cô lập multi-worker (`c6e6649`), chặn sửa `Assets/Tests` (`e3c80c3`), chạy 128k trên PC + Colab ngrok (`4a89ae1`) và retry thô khi bị cắt thinking (`78eea4c`).

| Chỉ số đo thực tế ở P5 (72 episodes trên 12 dev tasks) | Qwen3.5-4B (PC) | Spark-X2.6-4B (9 PC + 27 Colab T4) |
| :--- | :---: | :---: |
| **Tỷ lệ sửa sạch (Clean Pass)** | `38.9%` | `33.3%` |
| **Lỗi thuần C# (Code Faults)** | `55.6%` | `44.4%` |
| **Lỗi tài nguyên Unity (Asset Faults)** | **`22.2%`** | **`22.2%`** |
| **Nhóm bài dễ (Easy Floor)** | `83.3%` | `33.3%` |
| **Thời gian episode (`med` / `p90` / `max`)** | `460s` / `730s` / `1,229s` (`0` ep `max_time`) | `1,388s` / `2,647s` / `3,137s` (`2` ep `max_time`) |

**Bốn nút cổ chai lớn lộ ra ở P5:**
1. **78% episode thất bại (36/46) chết vì `max_tokens_per_turn`:** đốt sạch 8,192 thinking tokens, trả về 0 content và 0 tool call (Qwen lặp nguyên đoạn văn `100%`; Spark lặp `79–215` từ `"Wait/Hmm/Actually"` mỗi lượt bị cắt).
2. **Tụt mạnh ở lỗi Asset (`22.2%`)** do chưa có đồ thị Code–Asset khoanh vùng giữa hàng chục prefab gây nhiễu.
3. **Chưa có thang `F0–F4`, bộ phân tích định vị edit, báo cáo `H0–H3` và trình chạy ma trận tự động.**
4. **Proxy Colab chặn streaming:** `ollama_remote.ipynb` cũ dùng `answer.read()` gom trọn response, khiến cơ chế ngắt sớm SSE không hoạt động qua Colab.

---

## Phần 3: Ta Đã Kế Thừa Và Giữ Lại Những Gì?

| Thành phần kế thừa / giữ nguyên | Nguồn gốc | Vai trò & Ghi chú chính xác |
| :--- | :--- | :--- |
| **Vòng lặp `frognano/harness/leaf/agent.py`** | Mốc 0 + `39540ae` | Nhánh `BTD` **không sửa thêm dòng nào so với `main`**. *(Lưu ý: `main` đã khác upstream `microsoft/FrogNano` `+14 / -1` dòng từ commit `39540ae` để trừ thời gian xếp hàng chờ model `_queue_wait` ra khỏi `max_total_time_sec`.)* |
| **Đúng 7 công cụ Unity (`toolbox.py`)** | Mốc 3 | Không tăng số tool (tránh quá tải model `2B–4B`); đẩy kết quả định vị `F3`/`F4` dạng **push-based** ngay trong kết quả `run_tests`. |
| **42 tasks RedRunner & Verifier (Gate 2 GO 100%)** | Mốc 3 (`P3–P4`) | Kiểm toán 4 chiều qua [check_verifier_gate.py](../../scripts/check_verifier_gate.py): `fault` FAIL `42/42`, `gold` PASS `42/42`, `alt` PASS `33/33` (`dev 11/11`), `near-miss` FAIL `41/41` (`dev 12/12`). Giữ 30 task `test` held-out 100%. |
| **Cô lập Unity Editor, chấm song song, chặn sửa `Assets/Tests`, `resume: true`** | Mốc 3 | Bảo đảm chạy ổn định multi-worker trên Windows và nối tiếp được khi Colab ngắt phiên. |
| **4 model 128k & GGUF-matched HF tokenizers** | Mốc 0d & Mốc 2 | Ghim cứng trong `MODEL_REGISTRY` để đếm token chính xác. |

---

## Phần 4: Sau Khi Cải Thiện (Nhánh `BTD`), Ta Đã Làm Được Gì?

Toàn bộ phần việc kỹ thuật cho **Step 8–10** và hạ tầng **Step 11–12** đã hoàn thành và push lên `origin/BTD` qua 3 commits (`32b333a`, `dd8e572`, `ad08377`):

1. **Anti-Overthinking Streaming Early-Abort & Colab SSE Proxy (`32b333a`):**
   - [ollama_client.py](../../frognano/harness/leaf/ollama_client.py), [config.py](../../frognano/config.py), [runner.py](../../frognano/runner.py): thêm `abort_thinking_loop` (hỗ trợ `delta.reasoning` và `delta.reasoning_content`, 3 bộ phát hiện `duplicate_paragraph`, `ngram_loop`, `backtrack_spiral`), `max_thinking_cutoffs` và `thinking_budget_chars`.
   - [ollama_remote.ipynb](../../scripts/colab/ollama_remote.ipynb): vá proxy sang **SSE streaming pass-through** (đẩy từng dòng `text/event-stream`, đóng upstream ngay khi client ngắt).
2. **Đồ thị Code–Asset trên SQLite & Định vị PPR (`dd8e572`):**
   - [code_asset_graph.py](../../frognano/harness/leaf_unity/code_asset_graph.py): lập chỉ mục C# + Unity YAML (`.prefab`, `.unity` gồm `PrefabInstance` `m_Modifications` + Effective Value Resolution `[prefab default: ...]`, `.asset`, `.anim`), BFS reachability từ `open_scene` loại 72 prefab nhiễu, và Unified PPR cho `F3` ($G_{\text{code}}$) & `F4` ($G_{\text{full}}$).
   - [localization_metrics.py](../../frognano/harness/leaf_unity/localization_metrics.py) & [eval_localization.py](../../scripts/eval_localization.py).
3. **Thang phản hồi `F0–F4` (`dd8e572`):**
   - [feedback.py](../../frognano/harness/leaf_unity/feedback.py), [toolbox.py](../../frognano/harness/leaf_unity/toolbox.py), [extension.py](../../frognano/harness/leaf_unity/extension.py): triển khai đủ `F0–F4`, tự làm mới cache đồ thị khi sửa file, ghi log `feedback` & `localized_runs` vào `trajectory["leaf_extension"]`.
4. **Phân tích, Báo cáo `H0–H3`, Matrix Runner & Kiểm thử (`ad08377`):**
   - [analysis.py](../../frognano/harness/leaf_unity/analysis.py), [report.py](../../frognano/harness/leaf_unity/report.py), [report_experiment.py](../../scripts/report_experiment.py) (10,000-task bootstrap CIs cho `H0–H3`, đã đối chiếu khớp 100% số liệu 72 ep P5).
   - [run_matrix.py](../../scripts/run_matrix.py) & [redrunner-test-128k.yaml](../../configs/redrunner-test-128k.yaml) (`--dry-run` xác minh đủ 20 cells trên 30 task held-out `rr-test-*`).
   - Bộ test mở rộng trong [test_local_backend.py](../../tests/test_local_backend.py), [test_feedback_and_graph.py](../../tests/test_feedback_and_graph.py), [test_analysis_and_report.py](../../tests/test_analysis_and_report.py): full `pytest` đạt **623 passed** (0 lỗi mới, coverage `>= 85%`), `black`/`isort` sạch.

---

## Phần 5: Đã Tối Ưu Được Gì Và Tốt Hơn Ở Điểm Nào?

| Hạng mục | Trước cải tiến (Base gốc / P5) | Sau cải tiến (`BTD`) | Mức độ tối ưu & Ghi chú |
| :--- | :--- | :--- | :--- |
| **Định vị lỗi Asset (H1, `n=6` dev)** | Base `FrogNano`: 0 Unity tools; Leaf-only Coin Arena 32k: `0–1/9`; Leaf-Unity P5: `22.2%`; đồ thị thuần code `F3`: **`0.0%`** | Đồ thị `F4` ($G_{\text{full}}$ + BFS + EVR): **`fine_hit@1 = 66.7%`**, **`fine_hit@3 = 83.3%`**, **`fine_hit@5 = 100.0%` (6/6)** | **+100 điểm phần trăm** so với `F3` *(kết quả in-sample trên `dev`; cần xác nhận 1 lần trên 30 task `test` sau khi khóa code)* |
| **Định vị lỗi Code (H2, `n=6` dev)** | `F3` đạt `fine_hit@5 = 66.7%` (4/6) | `F4` đạt **`fine_hit@5 = 66.7%` (4/6)** | **0% suy giảm** trên lỗi thuần C# *(in-sample trên `dev`)* |
| **Cặp lỗi cùng triệu chứng (Symptom-Twin, `n=6`)** | `F3` đạt `fine_hit@5 = 33.3%` (2/6) | `F4` đạt **`fine_hit@5 = 100.0%` (6/6)** | **Tăng gấp 3 lần** *(in-sample trên `dev`)* |
| **Tốc độ dựng đồ thị RedRunner** | Bản đầu quét $O(N^2)$ theo GUID mất **6.45 giây** | Chỉ mục `_components_by_file` + `_pending_asset_refs` (~11,966 nodes, ~24,984 edges) mất **~0.95 giây** | **Nhanh hơn ~6.8 lần** |
| **Chống Overthinking Loop** | Chiếm **78% (36/46)** ep hỏng ở P5; đốt hết 8,192 tokens mới retry | Ngắt sớm trực tuyến qua SSE + `max_thinking_cutoffs` (mặc định `false` trong YAML để chờ A/B) | Hiệu chuẩn *in-sample* trên **2,241 turns P5**: bắt **100%** cutoff (`16/16` Qwen tiết kiệm **62.1%** token, FP `0.25%`; `20/20` Spark tiết kiệm **33.8%** token, FP `1.69%`) |
| **Proxy Colab + ngrok** | Gom trọn response (`answer.read()`), phá vỡ streaming | Truyền thẳng SSE từng dòng, đóng upstream ngay khi client ngắt | Cho phép chạy streaming early-abort trên Colab L4 |
| **Tự động hóa & Kiểm soát thí nghiệm** | Chạy tay từng preset, tổng hợp thủ công | `run_matrix.py` chạy & tự resume 20 cells, tự xuất báo cáo `H0–H3` | Tái lập 100%, giữ 30 task `test` hoàn toàn held-out |

---

## Phần 6: Các Lưu Ý Khoa Học, Giới Hạn & Lộ Trình Hoàn Tất

> [!IMPORTANT]
> **4 điểm kiểm soát khoa học cần lưu ý trước khi chạy Step 11–12:**
> 1. **Trả mặc định `max_total_time_sec` về `1800` trong YAML:** Hiện cả 2 file `configs/redrunner-unity-128k.yaml` và `configs/redrunner-test-128k.yaml` đang để mặc định `5400` (trái với chú thích trong file). Nên trả mặc định về **`1800`** (khớp P5 — Qwen chạy đủ 50 steps chỉ mất tối đa `1,229s`), và chỉ đặt biến môi trường **`FROGNANO_MAX_TOTAL_TIME_SEC=3600`** khi chạy Spark-X2.6-4B hoặc GPU chậm (phủ trọn `max = 3,137s` của Spark ở P5, tránh bị `max_time` cắt oan).
> 2. **Kết quả định vị `F4` hiện tại là *in-sample* trên 12 task `dev`:** Cần chạy `eval_localization.py` đúng 1 lần trên 30 task `test` (họ lỗi rời nhau `A1, A4, A5, C3, C4, CC, M`) sau khi đóng băng hoàn toàn `code_asset_graph.py`.
> 3. **Cần kiểm chứng A/B `abort_thinking_loop` trên `dev` trước khi bật cho Step 12:** Ngưỡng hiện hiệu chuẩn *in-sample* trên P5; riêng Spark có `FP = 1.69%` (~17 lượt bình thường) và ít câu lặp nguyên văn, nên cần so sánh trực tiếp có vs không bật (đặc biệt nhánh `backtrack_spiral`) ở Step 11 để chắc chắn không cắt mất suy luận có ích.
> 4. **Ngoại lệ Gate 1 trên `agent.py` & phạm vi benchmark:** Ghi nhận rõ `main` đã khác upstream `microsoft/FrogNano` `+14 / -1` dòng ở commit `39540ae` (chỉ trừ thời gian chờ hàng đợi đa worker), và phạm vi của hệ thống tập trung vào **lỗi chức năng/vật lý/asset đo được bằng PlayMode Test** (chưa bao gồm lỗi thuần mỹ thuật/shader/game feel).

### Lộ trình chốt dự án
1. **Dọn cấu hình nhỏ:** Trả mặc định `max_total_time_sec` về `1800` ở 2 file YAML (giữ biến môi trường để nâng lên `3600` khi chạy Spark/Colab chậm).
2. **Reviewer-1 Pass (thủ công):** Hoàn tất rà soát `phase0/runs/p3-tasks-2026-12-05/review-sheet.csv`.
3. **Step 11 — Dev Pilot (`F0–F4` + A/B `abort_thinking_loop`):** 12 dev tasks × 3 seeds (~**9–13 giờ** trên Colab L4 cho 1 model đủ `F0–F4`).
4. **Step 12 — Main Held-Out Test Matrix:** 4 models × `F0–F4` × 30 test tasks × 3 seeds = 1,800 episodes (~**105–150 giờ** trên Colab L4, tự resume theo phiên), xuất báo cáo `H0–H3` cuối cùng và merge `BTD` vào `main`.
