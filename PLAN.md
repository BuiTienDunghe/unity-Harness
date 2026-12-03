# Unity-EvoHarness: kế hoạch

Harness cho coding agent dưới 6B tham số sửa lỗi game Unity (Nhóm 03). Repo này là fork của
[microsoft/FrogNano](https://github.com/microsoft/FrogNano) (harness Leaf, MIT). Baseline Leaf là code gốc
của tác giả; phần đóng góp của nhóm là diff nằm trên đó.

Cập nhật lần cuối: 2026-12-03. Trạng thái: Phase 0 (Leaf chạy local) đã xong, kể cả đếm token thật. Chưa bắt đầu tích hợp Unity.

## Vì sao làm đề tài này

Với model nhỏ, harness quyết định kết quả mạnh hơn nhiều so với model lớn. Paper FrogNano báo cáo chỉ đổi
harness đã đưa Qwen3.5-4B từ 8.3% lên 37.2% trên SWE-bench Verified. Unity thêm hai khó khăn mà SWE-bench
không có: game compile được vẫn có thể sai luật chơi, và nhiều lỗi nằm trong asset serialize (prefab thiếu
component, reference đứt trong scene) chứ không nằm trong code C#.

Câu hỏi chính: với model dưới 6B và cùng ngân sách, dạng bằng chứng runtime nào giúp sửa lỗi gameplay và
lỗi asset trong Unity tốt nhất?

## Quyết định đã chốt

- Hướng A (trung tâm): runtime repair với **Runtime-to-Asset Mapping**, tức khoanh vùng lỗi xuyên code và asset.
- Hướng B (nền móng): harness Unity cho model nhỏ, làm như một nghiên cứu characterization.
- Hướng C (tùy chọn): tối ưu harness tự động bằng công cụ có sẵn, không phát minh optimizer mới.
- Không fine-tune model. Không đưa số liệu giả định vào báo cáo hay slide.
- Fork FrogNano thay vì giữ agent loop tự viết (đồng ý ngày 2026-12-01). Lý do: "Leaf gốc" trong so sánh
  phải đúng là code của tác giả, không phải bản nhóm đoán lại từ paper.
- Một preset sampling chung cho mọi model (preset FrogNano), để so sánh có kiểm soát.

Đã loại khỏi phạm vi: optimizer harness "budget-aware" mới, dynamic tool routing làm mặc định, phản ví dụ
7 trường, adaptive recovery, VLM chấm screenshot, tìm "quy luật" harness theo năng lực model.

## Thiết kế thực nghiệm

Năm điều kiện phản hồi, mỗi điều kiện thêm đúng một lớp thông tin so với điều kiện trước:

| Điều kiện | Agent nhận được sau mỗi lần chạy test |
|---|---|
| F0 | Chỉ PASS/FAIL |
| F1 | Console log và stack trace thô |
| F2 | Phản ví dụ runtime 3 trường: điều kiện vi phạm, mong đợi so với thực tế, tick |
| F3 | F2 + khoanh vùng chỉ trong code C# |
| F4 | F2 + khoanh vùng xuyên code và asset (Runtime-to-Asset Mapping) |

Giả thuyết (đều có thể bị bác bỏ, kết quả âm vẫn báo cáo):

- **H0 (null):** cấu trúc phản ví dụ không giúp, F2 không hơn F1 (Mistry & Panat, NeurIPS 2026).
- **H1:** trên lỗi asset, F4 khoanh vùng đúng nhiều hơn F3.
- **H2:** trên lỗi asset, F4 sửa thành công nhiều hơn F3; trên lỗi chỉ trong code thì không khác.
- **H3:** model càng nhỏ, cách trình bày phản hồi ảnh hưởng càng mạnh.

Câu hỏi phụ của hướng B: phần nào đến từ kích thước model, phần nào từ post-training. So Qwen3.5-4B với
FrogNano-4B (cùng backbone) trên cùng harness để tách hai yếu tố.

Model: Qwen3.5-4B, Spark-X2.6-4B, FrogNano-4B (chưa tải), Qwen3.5-2B; một model lớn qua API chỉ làm đối chứng.

Metric: repair success (hidden test của evaluator ngoài), localization hit@k (tách code/asset, mức file và
mức component/field), regression, chi phí (token, thời gian, số lần gọi Unity), chất lượng verifier (tỉ lệ bắt
mutant, tỉ lệ từ chối nhầm bản sửa đúng thay thế). Ground truth vị trí lỗi là một tập, không phải một điểm.

Chống rò rỉ: hidden test không bao giờ nằm trong workspace của agent, chỉ được đưa vào sau khi agent dừng
(Leaf gốc đã làm đúng như vậy). Nhóm toán tử mutation của tập dev và tập test tách biệt. Ngưỡng GO/NO-GO
chốt trước khi chạy; trong `legacy/unity-harness-pilot/configs/pilot.yaml` chúng vẫn để `null` cho tới khi nhóm chốt.

## Cấu trúc repo

```
frognano/                     Leaf upstream + phần Leaf-Local (xem Phase 0)
  runtimes/docker.py          DockerTaskRuntime: thay Kubernetes bằng Docker, giữ giao thức file có checksum
  harness/leaf/ollama_client.py  Adapter Ollama: reasoning -> reasoning_content, lỗi 400 tràn context -> max_context_len
  datasets/local_harbor.py    dataset: local:<dir>
  token_counter.py            model.tokenizer -> FROGNANO_TOKENIZER, cảnh báo khi đếm token rơi về bytes/4
configs/                      local-smoke.yaml (S1/S2), swebench-verified-local.yaml (S3)
tasks/local-smoke/            2 task Harbor nhỏ cho smoke test S1/S2
tasks/coin-arena-headless/    10 task pilot coin-arena dạng Harbor, chấm headless (sinh bởi scripts/coin_arena_harbor.py)
docker/leaf-unity-headless/   Image dotnet 8 + NUnit (restore sẵn, chạy offline) + lệnh run-unity-tests cho agent
scripts/                      smoke_scripted.py (S1 không cần model), oracle_check.py (kiểm verifier bằng lời giải mẫu)
scripts/phase0/               Probe Ollama đã dùng để audit
legacy/unity-harness-pilot/   Harness pilot đầu tiên (coin-arena, 10 task, mutation, evaluator, F0-F4), giữ nguyên lịch sử
docs/reports/                 Báo cáo pilot headless, Phase 0c, Phase 0d; docs/go-no-go-proposal.md (đề xuất ngưỡng)
```

Nhánh và tag:

- `main`: phát triển.
- `upstream-main`: FrogNano gốc ở commit 880dc67 (27/10/2026), không phát triển trên nhánh này. `git diff upstream-main -- frognano tests`
  cho thấy toàn bộ thay đổi của nhóm trên Leaf.

## Lộ trình

Thứ tự đi theo phụ thuộc: mỗi bước cần bước trước xong. Bước 0 và 1 không cần Unity; từ bước 2 cần Unity 2022.3 LTS
trên PC (bản trước Unity 6, vì SWE-game-bench không hỗ trợ Unity 6).

**0. Audit FrogNano — xong.** Kubernetes chỉ nằm trong 7 method của `KubernetesTaskRuntime`; mọi thao tác sandbox đi qua
`_exec`. Agent loop không cần sửa.

**1. Fork + sandbox local (Leaf-Local) — xong phần chính.**
- S0: repo không còn CI, nên số dưới đây là đo tay trên PC Windows ngày 2026-12-03: 456 test pass, 71 fail. 65 test trong đó
  cũng fail trên `upstream-main` chạy cùng máy; theo thông báo lỗi, phần lớn do test cần host POSIX (không tìm thấy
  `/bin/bash`, không tạo được symlink). 6 test còn lại là `test_argv_decoder_round_trips_exactly` của nhóm (`bash` trên
  Windows trỏ vào WSL; decoder thật chạy trong container). Chưa có số đo nào trên Linux được ghi lại.
- Sửa 2026-12-03: trên host Windows, `runtime.run` ghi file lệnh bằng `write_text` nên lệnh nhiều dòng vào container với CRLF
  (`cd`, `if…fi`, heredoc đều hỏng). Lệnh của agent đi qua request JSON, và không task nào đang dùng (local-smoke, coin-arena,
  3 task S3) có `setup_commands` nhiều dòng, nên các kết quả đã báo cáo giữ nguyên. Đã sửa cả chỗ ghi patch và script export
  task; export trên Windows giờ cho ra đúng từng byte các task đã commit.
- S1 (sandbox + verifier, không model): 6/6.
- S2 (task nhỏ, 3 seed): 6/6 cho cả Qwen3.5-4B và Spark-X2.6-4B. Đây là trần, không phân biệt được gì.
- S3 (3 task SWE-bench Verified, 1 seed): Qwen 2/3, Spark 3/3, không lỗi hạ tầng. Ca Qwen pytest-7432 dừng đúng
  ở `max_context_len` và vẫn được chấm. n quá nhỏ để so model, chỉ là kiểm hạ tầng.
- S3 lần 2 (Phase 0d) với tokenizer thật (`Qwen/Qwen3.5-4B`, `XHToken/Spark-X2.6-4B`, đã so từng id với GGUF): kết quả
  giống trên. Lỗi bytes/4 cũ chỉ ảnh hưởng phần tool output của bước cuối, vì phần còn lại của context lấy `usage` thật từ Ollama.
  Config giờ có `model.tokenizer`, và `summary.json` ghi rõ đếm token bằng gì.
- Còn lại: tải FrogNano-4B (đã được đồng ý 2026-12-02, đang chờ chạy trên PC) và import vào Ollama thành tag `frognano-4b-32k-fn`.

**2. Leaf-Unity = Leaf + unity-mcp.** Harness thành MCP client của [unity-mcp](https://github.com/CoplayDev/unity-mcp),
chỉ bọc một tập tool nhỏ cố định (`manage_prefabs`, `manage_components`, `find_gameobjects`, `read_console`,
`run_tests` gộp với `get_test_job`, `unity_reflect`, `validate_script`). Không đưa `execute_code` cho agent vì mở đường
reward hacking. Editor phải mở sẵn (unity-mcp nối qua HTTP tới Editor đang chạy; batchmode chưa kiểm). Thêm turns-left.

**3. Chuyển benchmark của pilot vào fork.** coin-arena, mutation engine, task, evaluator ngoài (batchmode trên bản sao
workspace, tách khỏi Editor của agent), metric và báo cáo GO/NO-GO thành một preset. Chạy lại kiểm chứng verifier trên Unity thật.

  Nửa đầu đã làm (2026-12-02, không cần Unity): 10 task coin-arena thành task Harbor chấm bằng backend headless trong Docker
  (`tasks/coin-arena-headless`, preset `configs/coin-arena-headless.yaml`). Leaf gốc chạy được trên task game mà không đổi
  harness: đây là baseline "Leaf không có tool Unity". Kiểm trên cloud qua DockerTaskRuntime: lời giải mẫu 10/10 ra 1, không
  sửa 10/10 ra 0, lời giải thay thế 5/5 ra 1, test nhìn thấy bắt 10/10 mutant, xoá/sửa `Assets/Tests` không lách được verifier.
  Baseline 3 seed: Qwen3.5-4B 20/30 đạt (asset 1/9: sai fileID/guid, làm hỏng YAML); Spark-X2.6-4B Q4 17/30 (asset 0/9:
  đọc quá nhiều, hết context trước khi sửa). Target test của c4 quá yếu, chấm đạt một bản sửa sai.
  Ablation 128k: Spark 28/30 (asset 8/9), Qwen 24/30 (asset 4/9, phần lớn là nhiễu). Context là nút thắt của Spark. Nhưng
  7/8 lần Spark đạt asset đã dùng code đọc YAML của runner trong image. Chạy lại với runner ẩn (chỉ còn `.pyc`, image :3):
  Spark 24/30 (asset 5/9), Qwen 21/30 (clean 20/30), không episode nào thắng nhờ runner. Tuy vậy agent vẫn giải nén và import
  được `.pyc`, và Spark tốn ngân sách vào việc reverse-engineer nó. Muốn baseline sạch hẳn, agent phải không đọc được runner.
  Số chính từ nay là `clean_success` (reward không trừ regression).
  Xem [docs/reports/coin-arena-baseline-report.md](docs/reports/coin-arena-baseline-report.md).
  Còn lại: evaluator Unity batchmode, F0–F4 và metric localization (cần bước 2).

**4. Đồ thị code-asset.** Thay `unity_index.py` và `localize.py` bằng một đồ thị SQLite: nút code theo LocAgent
(file/class/method/field, cạnh contain/invoke/inherit, parse bằng tree-sitter-c-sharp), nút asset theo Unity Insight
(asset/GameObject/component/field/nested prefab). Ba tool `search_entity` / `traverse_graph` / `retrieve_entity`.
F3 duyệt đồ thị con chỉ có code, F4 duyệt toàn bộ: cùng thuật toán, chỉ khác phạm vi, đúng ablation H1 cần.
Rủi ro: LocAgent đạt kết quả với model 7B/32B đã fine-tune; chưa biết model 4B dùng `traverse_graph` có tốt không.

**5. Verifier keypoint + mọi tick.** Keypoint dạng (P, a, Q) lưu thành file khai báo, inject state vào Unity thật,
assertion ở mọi tick, sinh case từ seed (GameLogicBench), thêm loại lời giải "ngây thơ" khi hiệu chỉnh.

**6. Bộ task khó hơn.** Pilot headless cho thấy task hiện tại quá dễ (F2 93%, F4 90%). Thêm lỗi asset không sinh
exception, lỗi nhiều chỗ, project lớn hơn có prefab/scene gây nhiễu.

## Việc đang chờ quyết định

- Unity trên PC: đã cài 2026-12-03 qua winget. Editor 2022.3.62f3 (changeset 96770f904ca7) ở
  `C:\Program Files\Unity 2022.3.62f3\Editor\Unity.exe`, chỉ có module Windows Standalone; Unity Hub 4.0.2 (lệnh `unityhub`).
  Chưa có license: cần đăng nhập tài khoản Unity trong Hub rồi kích hoạt license Personal trước khi chạy batchmode.
  Editor cài ngoài Hub nên phải "Locate" trong Hub. Hub 4 đã bỏ `-- --headless`; muốn cài module từ dòng lệnh thì dùng Unity CLI.
- Project thứ hai cho task khó: RedRunner (MIT, Unity Insight đã dùng) hay một project của SWE-game-bench.
- Ngưỡng GO/NO-GO cụ thể. Bản đề xuất: [docs/go-no-go-proposal.md](docs/go-no-go-proposal.md).

## Chạy Phase 0 trên PC (Windows)

Cần Docker Desktop (WSL2), Python 3.12 (qua uv), Ollama với tag có `num_ctx 32768`.
Hai tag dùng chung preset: `qwen3.5-4b-32k-fn` và `spark-x2.6-4b-32k-fn` (temperature 0.6, top_p 0.95, top_k 20,
min_p 0, presence_penalty 0, repeat_penalty 1 trong Modelfile; thinking để mặc định, không gửi `reasoning_effort`).
Lý do đặt trong Modelfile: Ollama 0.40.19 bỏ qua `top_k` và `chat_template_kwargs` gửi trong request, và bỏ qua
`max_completion_tokens` (chỉ nhận `max_tokens`).

```bash
uv venv --python 3.12 && uv pip install -e ".[dev]"
git config core.autocrlf false
export OPENAI_API_KEY=ollama           # giá trị bất kỳ, thiếu thì CLI dừng
python scripts/smoke_scripted.py       # S1, không cần model
python scripts/coin_arena_harbor.py build-image                                # image headless cho task coin-arena
python scripts/smoke_coin_arena.py     # S1 trên task coin-arena, không cần model
frognano-eval run --config configs/local-smoke.yaml               # S2
frognano-eval run --config configs/swebench-verified-local.yaml   # S3
frognano-eval run --config configs/coin-arena-headless.yaml       # baseline Leaf trên 10 task coin-arena
```

Lưu ý: task `psf__requests-*` của SWE-bench Verified dùng không được ở local, vì test gọi httpbin thật qua TLS và bộ CA
cũ trong image không xác minh được (lời giải mẫu cũng ra reward 0).

## Tài liệu

- Báo cáo: [docs/reports/pilot-headless-report.md](docs/reports/pilot-headless-report.md),
  [docs/reports/phase0c-report.md](docs/reports/phase0c-report.md), [docs/reports/phase0d-report.md](docs/reports/phase0d-report.md),
  [docs/reports/coin-arena-baseline-report.md](docs/reports/coin-arena-baseline-report.md)
- Paper chính: [FrogNano](https://arxiv.org/abs/2609.07925), [LocAgent](https://arxiv.org/abs/2503.09089),
  [Unity Insight](https://arxiv.org/abs/2609.27585), [GameGen-Verifier](https://arxiv.org/abs/2605.07442),
  [GameLogicBench](https://arxiv.org/abs/2609.21562), [Feedback That Backfires](https://arxiv.org/abs/2608.23651),
  [SWE-game-bench](https://swegamebench.com/documentation.html)
- Bản đầy đủ của kế hoạch nghiên cứu, bản đối chiếu 5 paper và audit Phase 0 nằm trong Claude Docs của project.
