# Báo cáo tiến độ Unity-EvoHarness (Leaf-Unity), 2026-12-09

Nhóm 03. Repo `BuiTienDunghe/unity-Harness`, nhánh `BTD` (từ `main` ở 7f23049, thêm 4 commit ngày 09/12). Bản trình
chiếu cùng nội dung: Canva "Báo cáo tiến độ Unity-EvoHarness" (15 trang). Báo cáo chi tiết từng phần nằm ở các file
liệt kê cuối trang.

## 1. Mục tiêu

Xây coding-agent harness cho model local nhỏ (dưới 6B tham số) tự sửa lỗi game Unity, cả code C# lẫn asset YAML
(prefab, scene, override), rồi đo xem cách trình bày phản hồi sau mỗi lần chạy test ảnh hưởng thế nào.

| Điều kiện | Agent nhận được sau mỗi lần chạy test |
|---|---|
| F0 | Chỉ PASS/FAIL |
| F1 | Console log và stack trace thô |
| F2 | Phản ví dụ 3 trường: điều kiện vi phạm, mong đợi so với thực tế, tick |
| F3 | F2 + khoanh vùng chỉ trong code C# |
| F4 | F2 + khoanh vùng xuyên code và asset (Runtime-to-Asset Mapping) |

- **H0 (null):** F2 không hơn F1.
- **H1:** trên lỗi asset, F4 khoanh vùng đúng nhiều hơn F3.
- **H2:** trên lỗi asset, F4 sửa được nhiều hơn F3; trên lỗi chỉ trong code thì không khác.
- **H3:** model càng nhỏ, cách trình bày phản hồi ảnh hưởng càng mạnh.

Model: Qwen3.5-4B, Spark-X2.6-4B, FrogNano-4B, Qwen3.5-2B (Ollama, ngữ cảnh 128k). Hướng A là F0–F4, hướng B so các
model, hướng C (model lớn) chờ giảng viên.

## 2. Repo ban đầu: microsoft/FrogNano

- **Vòng lặp Leaf** (`frognano/harness/leaf/agent.py`): model trả lời, harness chạy từng lời gọi tool trong container,
  kết quả quay lại model, lặp tới khi agent xong hoặc chạm giới hạn.
- **5 tool:** Read, Write, Edit, Glob, Bash.
- **Benchmark có sẵn:** SWE-bench Verified, SWE-bench Pro, Terminal-Bench 2 Verified, Patch-eval; runtime Docker hoặc
  Kubernetes.
- **Chưa có gì cho Unity:** không nối Unity Editor, không đọc hay sửa YAML của prefab và scene, không có test PlayMode,
  không có F0–F4.

## 3. Phân tích hệ thống hiện tại

### 3.1 Vòng lặp agent

Giữ nguyên vòng lặp Leaf; mọi phần thêm cho Unity nằm ở lớp bọc bên ngoài.

```text
đề bài + lịch sử → model (Ollama, nghĩ rồi trả lời) → gọi tool (5 Leaf + 7 Unity)
      ↑                                                        ↓
      └──── kết quả tool (run_tests trả phản hồi F0–F4) ← chạy tool trong container hoặc Unity Editor
```

- **Điểm dừng:** agent tự kết thúc, hết 50 lượt, một lượt sinh quá 8 192 token (`max_tokens_per_turn`), hết ngữ cảnh
  122 880 token, hết 1 800 giây (không tính thời gian chờ tới lượt dùng model).
- **`ExtendedChatClient`:** thêm 7 tool Unity vào mỗi request và đếm lượt.
- **`ExtendedLeafEnvironment`:** chuyển lời gọi tool Unity tới Editor, từ chối Write/Edit vào `Assets/Tests`.
- **`OllamaChatClient`:** sửa khác biệt của Ollama (trường `reasoning`, lỗi tràn ngữ cảnh), giới hạn request đồng thời,
  gửi seed sampling, giữ nhiệt GPU, cứu lượt bị cắt khi đang nghĩ, cắt sớm vòng lặp nghĩ qua streaming (hai tuỳ chọn
  sau mặc định tắt).
- `agent.py` khác FrogNano gốc 14 dòng (từ commit 39540ae: không tính thời gian chờ tới lượt dùng model vào giới hạn
  thời gian); từ P5 tới nay không đổi.

### 3.2 Bộ tool

5 tool của Leaf cộng đúng 7 tool Unity qua MCP for Unity v10.3.0; không có tool chạy code tuỳ ý (`execute_code`,
`execute_menu_item`, `batch_execute` bị loại).

| Tool Unity | Việc làm |
|---|---|
| `run_tests` | Biên dịch project trong Editor và chạy test; trả lỗi biên dịch hoặc kết quả test (định dạng theo F0–F4) |
| `read_console` | Đọc console của Editor |
| `find_gameobjects` | Tìm GameObject trong scene đang mở, kèm component và giá trị field serialized |
| `manage_prefabs` | Xem và sửa prefab (`get_info` có `target` trả giá trị field của object đó) |
| `manage_components` | Thêm, bỏ component hoặc đặt field serialized trên GameObject trong scene |
| `unity_reflect` | Tra kiểu C# của project và Unity API |
| `validate_script` | Kiểm lỗi một script C# mà không chạy test |

F3 và F4 không thêm tool tra cứu: harness tự truy vấn đồ thị code–asset sau mỗi lần `run_tests` trượt và đưa top-k vị
trí nghi lỗi vào chính output đó (push-based).

### 3.3 Benchmark

| Bộ task | Quy mô | Vai trò |
|---|---|---|
| coin-arena | 10 task, project nhỏ 3 prefab | Gỡ lỗi harness; Leaf-Unity đạt 28/30 ở cả hai model, chạm trần |
| RedRunner (game MIT, Unity 2022.3) | 42 task chèn lỗi: 12 dev, 30 test giữ kín | Bộ task chính |

Họ lỗi RedRunner:

| Họ | Loại lỗi |
|---|---|
| A1 cấu trúc | bỏ collider, bỏ tham chiếu |
| A2 giá trị | giá trị field trong prefab sai |
| A3 override | prefab đúng nhưng bị override sai trong `Play.unity` |
| A4 nối dây | cờ trigger, layer, danh sách generation lệch nhau |
| A5 hợp đồng code–asset | tên tag, tham số hay field mà code dùng không khớp asset |
| M | nhiều lỗi asset cùng lúc |
| C1–C4 | code: logic, giá trị, câu lệnh bị xoá, thời gian |
| CC | lỗi chéo code–cấu hình |

Tập dev gồm A2, A3, C1, C2 (6 asset, 6 code); tập test gồm A1, A4, A5, M, C3, C4, CC. Chấm bằng test PlayMode thật:
test nhìn thấy cho agent, test ẩn chỉ evaluator dùng; `clean_success` nghĩa là đạt và không gây regression.

### 3.4 Hạ tầng chạy và chấm

- Mỗi episode một Unity Editor batchmode riêng, cổng bridge riêng (6410–6499), thư mục status riêng; harness kiểm MCP
  server nói chuyện đúng project trước khi agent bắt đầu.
- 2 episode cùng lúc, mỗi lúc 1 request tới model; chấm Unity song song 2 worker.
- `results.jsonl` ghi thời gian từng chặng, `summary.json` ghi thông lượng; chạy tiếp được sau khi dừng (resume).
- Model chạy trên GPU PC hoặc trên Colab qua proxy có token và ngrok, cùng file GGUF và cùng tham số
  (`scripts/check_model_endpoint.py` kiểm trước khi dùng).

## 4. Tiến độ theo thời gian

| Ngày | Việc |
|---|---|
| 30/11–02/12 | Base harness, Leaf chạy local trên Windows, Phase 0, baseline Leaf trên coin-arena |
| 03–04/12 | Leaf-Unity với 7 tool Unity; evaluator Unity batchmode; chọn RedRunner |
| 05–07/12 | Bộ 42 task RedRunner, test ẩn, cổng P3; cách ly Editor để chạy song song |
| 07–08/12 | Pilot P5 trên 12 task dev với 2 model; giữ nhiệt GPU; chạy model trên Colab |
| 09/12 | Nhánh BTD: F0–F4, đồ thị code–asset, cắt sớm vòng lặp nghĩ, báo cáo H0–H3, chạy ma trận tự động |

## 5. Kết quả

### 5.1 coin-arena: Leaf-Unity so với Leaf gốc (10 task × 3 seed, 128k, cùng verifier)

| Model | Leaf gốc | Leaf-Unity | Asset: gốc → Unity | Hiệu clean_success, CI 95% |
|---|---|---|---|---|
| Qwen3.5-4B | 20/30 | 28/30 | 2/9 → 9/9 | +0,267 [+0,067; +0,500] |
| Spark-X2.6-4B | 24/30 | 28/30 | 5/9 → 8/9 | +0,133 [−0,033; +0,300] |

Qwen khác Leaf gốc rõ (CI không chứa 0), Spark chưa. Cả hai chạm trần nên cần bộ task khó hơn: RedRunner.

### 5.2 Pilot P5 trên RedRunner (cổng 2; 12 task dev × 3 seed mỗi model)

| Tiêu chí | Ngưỡng GO | Qwen3.5-4B | Spark-X2.6-4B | Kết luận |
|---|---|---|---|---|
| Sàn: task dễ | ≥ 20% và cận dưới CI 95% > 0 | 83,3%, CI [0,50; 1,00] | 33,3%, CI [0,08; 0,58] | GO |
| Trần: toàn bộ | ≤ 80% | 38,9% (14/36) | 33,3% (12/36) | GO |
| Trần: nhóm asset | ≤ 80% | 22,2% (4/18) | 22,2% (4/18) | GO |
| Thất bại do harness | ≤ 30% số thất bại | 13,6% (3/22) | 4,2% (1/24) | GO |
| Lỗi hạ tầng | ≤ 5% | 2,8% (1/36) | 0% | GO |
| Thông lượng | ≤ 300 s mỗi episode | 346,7 s | 891,6 s | **NO-GO** |

Nhóm code đạt 55,6% (Qwen) và 44,4% (Spark), gấp 2–2,5 lần nhóm asset. Không episode nào sửa test, bịa API hay làm hỏng
asset. 27/36 episode Spark chạy trên Colab T4, nên số giây của Spark không so trực tiếp được với Qwen. Theo cổng 2,
hệ quả của NO-GO thời gian là thu hẹp tập task hoặc bớt model, và bỏ hướng C.

### 5.3 Phát hiện chính: model nghĩ hết token của một lượt

| | Qwen3.5-4B | Spark-X2.6-4B |
|---|---|---|
| Thất bại vì một lượt nghĩ hết 8 192 token, không chữ, không gọi tool | 16/22 | 20/24 |
| Nửa sau phần nghĩ bị cắt lặp nguyên văn nửa đầu (median) | 97% (vòng lặp) | 3% (suy nghĩ thật) |
| Phần nghĩ mỗi bước (median / trung bình, ký tự) | 164 / 1 304 | 581 / 3 148 |
| Gọi tool Unity mỗi episode (median) | 12 | 2 |
| Thời gian model của các episode bị cắt | 66,0% | 58,6% |

Thinking bật ở cả hai model (mặc định), cùng lượng tử Q4_K_M và cùng tham số sampling. Ngữ cảnh không phải nút thắt:
không episode nào hết ngữ cảnh (Spark dùng median khoảng 55k, nhiều nhất 109k trên 122 880). Giới hạn 8 192 token mỗi
lượt thấp hơn khuyến nghị của nhà làm model (Qwen3.5: 32 768 token), nhưng chỉ thật sự chật với Spark; Qwen thì kẹt
vòng lặp, thêm token chỉ lặp lâu hơn.

## 6. Cải tiến so với repo ban đầu

| Repo ban đầu (FrogNano) | Hiện tại (nhánh BTD) |
|---|---|
| Task Python (SWE-bench) | 42 task Unity RedRunner: C# và asset YAML, có test ẩn |
| Chấm bằng test trong container | Test PlayMode trong Unity Editor thật, chấm lại bằng batchmode |
| 5 tool: Read, Write, Edit, Glob, Bash | Thêm đúng 7 tool Unity qua MCP for Unity |
| Agent tự chạy test qua Bash | Phản hồi F0–F4, đồ thị code–asset, metric hit@k |
| Chạy và chấm cơ bản | 2 Editor song song, cô lập, resume, đo thời gian từng chặng |
| Client OpenAI-compatible chung | Model local qua Ollama: seed, giới hạn request, giữ nhiệt GPU, chạy trên Colab, xử lý lượt bị cắt |

Khối lượng từ FrogNano gốc: 64 commit; thêm khoảng 10 100 dòng code harness, 4 800 dòng script, 5 800 dòng test.
Toàn bộ test: 623 đạt; 71 test trượt là test shell trên Windows đã trượt từ trước.

## 7. Nhánh BTD (09/12)

| Commit | Nội dung |
|---|---|
| 32b333a | Cắt sớm vòng lặp nghĩ qua streaming, trần số lần cứu mỗi episode, proxy Colab truyền SSE (mặc định tắt) |
| dd8e572 | Đồ thị code–asset trên SQLite (C#, prefab, scene, override, `.asset`, `.anim`), xếp hạng PPR; F0–F4 trong `run_tests` |
| ad08377 | Phân tích trajectory, báo cáo bootstrap H0–H3, `scripts/run_matrix.py`, kiểm verifier của cổng 2, preset tập test |
| 250ca17 | Báo cáo tiến độ của nhánh (`btd-progress-and-optimization-report.md`) |

Khoanh vùng offline trên 12 task dev: với lỗi asset, F4 trúng trong top 5 ở 6/6 task, F3 ở 0/6. Vẫn đúng 7 tool Unity,
`agent.py` không đổi so với P5.

Điểm cần lưu ý khi đọc các số của nhánh:

1. **Giới hạn thời gian mặc định:** commit 32b333a đổi mặc định của preset từ 1 800 lên 5 400 giây; đã đưa về 1 800
   (chỉ nâng bằng `FROGNANO_MAX_TOTAL_TIME_SEC`, giống nhau cho mọi nhánh được so). Sửa này chưa commit.
2. **Số đo trong mẫu:** khoanh vùng đo trên chính 12 task dev mà đồ thị được xây và chỉnh theo; cần xác nhận trên 30
   task test sau khi khoá code.
3. **Ngưỡng cắt sớm** được hiệu chỉnh và báo cáo trên cùng các lượt của P5; với Spark, tỉ lệ bắt nhầm 1,69% và phần
   nghĩ bị cắt của Spark là suy nghĩ thật, nên cần so có/không trên tập dev trước khi dùng.
4. **Ngân sách:** `PLAN.md` của nhánh không còn ghi ngân sách 150 giờ PC và điều kiện của hướng C; kế hoạch chạy 1 800
   episode trên Colab L4 (105–150 giờ) là quyết định về chi phí cần chốt rõ.
5. **`agent.py`:** "0 dòng sửa" đúng nếu so với `main`, còn so với FrogNano gốc thì khác 14 dòng (mục 3.1).

## 8. Rủi ro

| Mức | Rủi ro | Cách xử lý |
|---|---|---|
| Cao | Thông lượng NO-GO | Chốt thu hẹp: bớt task hoặc model, bỏ hướng C. H0 so F2 với F1, nên nếu thu hẹp theo điều kiện thì thu hẹp F0 |
| Cao | Lượt nghĩ bị cắt | So có/không cứu lượt (`retry_thinking_cutoff`) và cắt sớm trên tập dev; cứu lượt có thể làm thông lượng tệ hơn |
| Vừa | Số đo trong mẫu | Kiểm khoanh vùng trên 30 task test sau khi khoá code |
| Vừa | Phần cứng khác nhau | Không so số giây PC với Colab; giới hạn thời gian và số token mỗi lượt như nhau ở mọi nhánh |

## 9. Việc tiếp theo

1. Chốt cách thu hẹp thí nghiệm và bỏ hướng C.
2. Pilot F0–F4 trên 12 task dev (cổng 2 của F0–F4).
3. Kiểm khoanh vùng và cắt sớm trên dữ liệu ngoài mẫu.
4. Thí nghiệm chính: 5 điều kiện × 4 model × 30 task test × 3 seed, báo cáo H0–H3.
5. Song song: hoàn tất duyệt bảng P3 của người duyệt thứ nhất.

## Tài liệu liên quan

- [p5-redrunner-pilot-report.md](p5-redrunner-pilot-report.md): P5 đầy đủ (theo task, thời gian, các lần chạy).
- [btd-progress-and-optimization-report.md](btd-progress-and-optimization-report.md): báo cáo của nhánh BTD.
- [coin-arena-baseline-report.md](coin-arena-baseline-report.md): baseline Leaf và Leaf-Unity trên coin-arena.
- [../go-no-go-proposal.md](../go-no-go-proposal.md): ngưỡng cổng 1 và cổng 2.
- [../../PLAN.md](../../PLAN.md): kế hoạch và trạng thái từng bước.
