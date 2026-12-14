# Unity-EvoHarness: kế hoạch

Harness cho coding agent dưới 6B tham số sửa lỗi game Unity (Nhóm 03). Repo này là fork của
[microsoft/FrogNano](https://github.com/microsoft/FrogNano) (harness Leaf, MIT). Baseline Leaf là code gốc
của tác giả; phần đóng góp của nhóm là diff nằm trên đó.

Cập nhật lần cuối: 2026-12-03. Trạng thái: Phase 0 (Leaf chạy local) đã xong. Bước 2 (Leaf-Unity) đã chạy được
với Editor thật và đã có lượt so sánh đầu tiên với baseline (60 episode, 128k): cả hai model đạt 28/30, nhóm asset 9/9 và
8/9. Theo ngưỡng GO/NO-GO đã chốt, bộ task coin-arena đã chạm trần: bước 6 (task khó hơn) phải đi trước thí nghiệm F0–F4.

## Vì sao làm đề tài này

Với model nhỏ, harness quyết định kết quả mạnh hơn nhiều so với model lớn. Paper FrogNano báo cáo chỉ đổi
harness đã đưa Qwen3.5-4B từ 8.3% lên 37.2% trên SWE-bench Verified. Unity thêm hai khó khăn mà SWE-bench
không có: game compile được vẫn có thể sai luật chơi, và nhiều lỗi nằm trong asset serialize (prefab thiếu
component, reference đứt trong scene) chứ không nằm trong code C#.

Câu hỏi chính: với model dưới 6B và cùng ngân sách, dạng bằng chứng runtime nào giúp sửa lỗi gameplay và
lỗi asset trong Unity tốt nhất?

## Quyết định đã chốt

- **Đổi trọng tâm (chủ dự án, 2026-12-13): cải tiến harness trực tiếp, trong vài ngày.** Lời chủ dự án: "dự án có chủ
  đích là cải thiện harness của repo và paper gốc, cải tiến, chỉnh sửa để harness hiệu quả hơn cho model 4b vào unity
  game" và "hãy làm trực tiếp tối ưu và cải thiện harness đi, thời gian không còn nhiều".
  - 12 task dev là nơi lặp: đọc log, sửa harness, chạy lại. Mỗi lần sửa được kiểm bằng cơ chế (loại lỗi nhắm tới có biến
    mất không), vì nhiễu giữa các seed là 5–7/12. Tối đa hai vòng dev.
  - Kỳ thi chạy một lần, sau khi đóng băng harness: Leaf gốc so với harness cuối của nhóm, cùng model (Qwen3.5-4B,
    FrogNano-4B), cùng task, cùng phần cứng, cùng ngân sách. Có thời gian thì thêm phép bỏ bớt từng thành phần.
  - Tập test có 30 task nhưng không có lỗi ghi đè trong scene, nên nhóm A2/A3 giữ riêng được sinh và khoá trước kỳ thi.
  - Ghi lại mọi vòng sửa, kể cả vòng không có tác dụng. Không sửa harness theo kết quả trên tập test hay nhóm giữ riêng.
  - Thay thế: ma trận F0–F4 của Step 11/12 như thiết kế cũ, và quy tắc "v2 là lần chỉnh cuối" trong bản A2 (mục 5).
    F4 trở thành một thành phần của harness. "Adaptive recovery" không còn nằm trong danh sách loại trừ.
  - Kế hoạch chi tiết (đồ án môn NLP, trọng tâm là lớp agent): `NEWPLAN.md`.

- Hướng A (trung tâm): runtime repair với **Runtime-to-Asset Mapping**, tức khoanh vùng lỗi xuyên code và asset.
- Hướng B (nền móng): harness Unity cho model nhỏ, làm như một nghiên cứu characterization.
- Hướng C (tùy chọn): tối ưu harness tự động bằng công cụ có sẵn, không phát minh optimizer mới.
- Không đưa số liệu giả định vào báo cáo hay slide.
- **Fine-tune:** trước đây đã chốt "không fine-tune". Chủ dự án mở lại ngày 2026-12-12.
  - Làm như một track riêng; model fine-tune được đánh giá như một model mới.
  - Không thay model gốc trong phép so F0–F4.
  - Không train trên task dev hay task test.
- **Bộ model (chốt 2026-12-13): họ Qwen3.5.**
  - Qwen3.5-4B là model chính.
  - FrogNano-4B là đối chứng post-training: cùng backbone, tokenizer và template với Qwen3.5-4B.
  - Qwen3.5-2B bị loại (chủ dự án quyết ngày 2026-12-13), theo luật sàn viết trước khi chạy:
    - thăm dò sàn chỉ giải được 1/12 task dev, dưới sàn 2/12; chạy ở Q8_0 nên đây là cận trên của Q4_K_M;
    - 9 trong 11 lần trượt là lượt nghĩ bị cắt; nhưng ở cả 9 episode đó nó chưa từng sửa file lỗi, và 56% lệnh Edit
      thất bại, nên cứu lượt bị cắt khó đổi kết quả;
    - H3 được báo cáo là chạm sàn ở độ khó của RedRunner.
  - FrogNano-4B qua thăm dò: 7/12 (6/12 nếu chỉ tính lần chạy đầu), không phân biệt được với Qwen3.5-4B (18/36 ở loop
    pilot).
  - Kết quả thăm dò: `phase0/runs/probe-qwen-family-2026-12-13/RUN.md`.
  - Spark-X2.6-4B rút khỏi Step 11 và Step 12. Dữ liệu loop pilot của Spark giữ làm nghiên cứu trường hợp về reasoning
    model bị kẹt.
  - Lý do bỏ Spark:
    - nó cũng là 4B, nên không giúp gì cho H3;
    - nó khác họ model và không bao giờ được thấy phần nghĩ cũ của chính nó;
    - mỗi episode tốn khoảng 3 lần Qwen (1 249 s so với 424 s trên L4);
    - nó chạy test quá ít (trung vị 1 lần mỗi episode), nên các điều kiện F gần như không tác động tới nó.
  - Chi tiết: `docs/reports/review-synthesis-2026-12-13.md`, mục 6.
- Fork FrogNano thay vì giữ agent loop tự viết (đồng ý ngày 2026-12-01). Lý do: "Leaf gốc" trong so sánh
  phải đúng là code của tác giả, không phải bản nhóm đoán lại từ paper.
- Một preset sampling chung cho mọi model (preset FrogNano), để so sánh có kiểm soát.

Đã loại khỏi phạm vi: optimizer harness "budget-aware" mới, dynamic tool routing làm mặc định, phản ví dụ
7 trường, ~~adaptive recovery~~ (bỏ khỏi danh sách loại trừ ngày 2026-12-13), VLM chấm screenshot, tìm "quy luật" harness theo năng lực model.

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
- **H3:** model càng nhỏ, cách trình bày phản hồi ảnh hưởng càng mạnh. Từ 2026-12-13 không kiểm được trên RedRunner:
  Qwen3.5-2B dưới sàn (1/12), nên H3 được báo cáo là chạm sàn, không phải là bị bác bỏ.

Câu hỏi phụ của hướng B: phần nào đến từ kích thước model, phần nào từ post-training. So Qwen3.5-4B với
FrogNano-4B (cùng backbone) trên cùng harness để tách hai yếu tố. Sau khi loại Qwen3.5-2B, về kích thước chỉ còn kết
quả chạm sàn của 2B; phần post-training vẫn so được đầy đủ.

Model (từ 2026-12-13): Qwen3.5-4B và FrogNano-4B, đều đã có tag Ollama 128k. Qwen3.5-2B bị loại sau thăm dò sàn.
Một model lớn qua API chỉ làm đối chứng. Spark-X2.6-4B chỉ còn trong loop pilot, làm nghiên cứu trường hợp; xem "Quyết định đã chốt".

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
  harness/leaf_unity/         Leaf-Unity: 7 tool Unity, turns-left, nối vào Leaf qua chat client và environment
  unity/session.py            Editor batchmode + client MCP cho mỗi episode (chạy trên host)
  unity/evaluator.py          Evaluator ngoài: chấm hidden test EditMode + PlayMode bằng Editor batchmode trên project tạm
configs/                      local-smoke.yaml (S1/S2), swebench-verified-local.yaml (S3), coin-arena-unity.yaml (bước 2),
                              coin-arena-unity-128k.yaml (nhánh so sánh với coin-arena-headless-128k.yaml)
tasks/local-smoke/            2 task Harbor nhỏ cho smoke test S1/S2
tasks/coin-arena-headless/    10 task pilot coin-arena dạng Harbor, chấm headless (sinh bởi scripts/coin_arena_harbor.py)
docker/leaf-unity-headless/   Image dotnet 8 + NUnit (restore sẵn, chạy offline) + lệnh run-unity-tests cho agent
scripts/                      smoke_scripted.py (S1 không cần model), oracle_check.py (kiểm verifier bằng lời giải mẫu),
                              smoke_unity.py (Leaf-Unity với Editor thật, không cần model),
                              unity_grade.py (evaluator Unity: kiểm bằng lời giải mẫu, chấm lại `Assets/` đã lưu)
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
- S0: repo không còn CI, nên số dưới đây là đo tay trên PC Windows ngày 2026-12-04: 535 test pass (gồm 47 test của
  Leaf-Unity, 13 test của evaluator Unity và 17 test của phần chấm trong lượt chạy), 71 fail. 65 test trong đó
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
- FrogNano-4B đã vào Ollama ngày 2026-12-04 (tag `frognano-4b-128k-fn`, xem việc 5 trong "Thứ tự làm tiếp").

**2. Leaf-Unity = Leaf + unity-mcp — chạy được, đã so với baseline trên 60 episode (2026-12-03).** Harness là MCP client của
[unity-mcp](https://github.com/CoplayDev/unity-mcp) (ghim v10.3.0, MIT) và chỉ bọc 7 tool cố định: `manage_prefabs`,
`manage_components`, `find_gameobjects`, `read_console`, `run_tests` (gộp với `get_test_job`), `unity_reflect`,
`validate_script`. Tên ngoài danh sách không bao giờ được chuyển tới server, nên agent không gọi được tool `execute_code`.

- **Giới hạn về sandbox, cần biết trước khi chạy model:** `Assets/` dùng chung, nên script C# do model viết sẽ được Editor
  trên host biên dịch và chạy (khi refresh và khi chạy test), với quyền của tài khoản đang chạy harness. Danh sách tool chỉ
  chặn tool `execute_code`, không chặn việc thực thi code. Trước bước này mọi thứ model làm đều nằm trong Docker. Hidden test
  và lời giải mẫu nằm trên cùng ổ đĩa mà Editor đọc được. Nếu cần cô lập thật thì Editor phải chạy trong máy ảo hoặc dưới
  một tài khoản quyền thấp.

- Cách chạy: mỗi episode một Editor batchmode trên bản sao project của task (ngoài repo). `Assets/` của bản sao được
  bind-mount vào container, nên sửa file trong container và sửa asset qua Editor rơi vào cùng một chỗ, và verifier
  headless cũ chấm được cả hai. Không cần mở Editor bằng tay: package tự bật bridge trong batchmode khi có biến môi trường
  `UNITY_MCP_ALLOW_BATCH`. Telemetry của unity-mcp bị tắt bằng biến môi trường ở cả Editor và server.
- `frognano/harness/leaf/agent.py` không đổi. Tool Unity vào qua chat client (danh sách tool) và environment (thực thi);
  trajectory ghi đúng 12 tool model nhìn thấy. `unity.enabled` và `turns_left` là hai công tắc riêng, mặc định tắt.
- Harness tự làm ba việc mà tool gốc không làm: refresh Unity sau mỗi lần container sửa file; báo lỗi biên dịch thay vì
  chạy test (khi script lỗi, Unity vẫn chạy assembly cũ và trả kết quả cũ); lưu scene sau `manage_components`.
  Kết quả test được rút gọn (một lần fail trả về ~13k ký tự, harness gộp các test fail giống nhau) và đường dẫn host được
  đổi thành `/app/...`.
- Đã kiểm với Editor thật, không model (`scripts/smoke_unity.py`, 6/6): a1, a2, a3 mỗi task sửa bằng một lần gọi tool và
  verifier ra 1; không sửa ra 0; lỗi code sửa từ container thì `run_tests` thấy ngay; sửa scene bằng text sau một lần gọi
  tool bị từ chối vẫn được giữ. Mỗi episode smoke mất 32–51 giây.
  Runner thật (`run_evaluation` với preset `configs/coin-arena-unity.yaml`, model thay bằng kịch bản) cũng đã chạy một task:
  trajectory ghi 12 tool, ghi chú turns-left và reward 1; không còn Editor, container hay workspace nào sót lại.
- Một episode với model thật (Qwen3.5-4B 32k, task a1, 1 seed, qua `frognano-eval`): reward 1, `clean_success`, 19 lượt,
  77 giây, context cao nhất 7,9k token, không lỗi hạ tầng. Model gọi `run_tests`, thấy `MissingComponentException`, xem ba
  prefab bằng `manage_prefabs`, rồi thêm `CoinArena.Health` bằng một lần `modify_contents`. Sau đó nó tự tìm thấy và chạy cả
  `./run-unity-tests` (headless) trong `/app`. n = 1, nên đây chỉ là bằng chứng đường ống chạy được với model, không phải
  kết quả so sánh. Dữ liệu: `phase0\runs\leaf-unity-first` trên PC.
- **Lượt so sánh đầu tiên (2026-12-03, 10 task × 3 seed × 2 model, 128k, preset `configs/coin-arena-unity-128k.yaml`).**
  Preset này chỉ khác `coin-arena-headless-128k.yaml` ở khối `unity` (`turns_left` tắt). Kết quả `clean_success`, baseline →
  Leaf-Unity: Qwen3.5-4B 20/30 → 28/30 (asset 2/9 → 9/9), Spark-X2.6-4B Q4 24/30 → 28/30 (asset 5/9 → 8/9). Bootstrap theo
  cặp trên 10 task: Qwen +0,267, CI 95% [+0,067; +0,500] (khác nhau); Spark +0,133, CI [−0,033; +0,300] (không khác nhau).
  Qwen sửa a1 và a2 bằng tool Unity cả 6 lần; a3 thì cả hai model vẫn sửa YAML như text (6/6), vì `manage_prefabs get_info`
  không cho xem giá trị field. Spark gần như chỉ dùng `run_tests` (55/64 lần gọi) và chỉ 2/8 lần đạt asset là nhờ tool; phần
  tăng của Spark nhiều khả năng đến từ việc không còn `rut.pyz` để sa đà (suy luận, chưa có nhánh đối chứng). Median thời
  gian thực mỗi episode 92 giây (Qwen) và 180 giây (Spark). Một lỗi hạ tầng trong 60 episode (xem dưới).
  Báo cáo: `phase0\runs\leaf-unity-128k\report.md` trên PC; tóm tắt trong
  [docs/reports/coin-arena-baseline-report.md](docs/reports/coin-arena-baseline-report.md).
- **Kết luận theo ngưỡng GO/NO-GO:** trần NO-GO (28/30 > 24/30; asset 9/9 và 8/9 > 7/9); sàn, thời gian, lỗi hạ tầng (1/60)
  và thất bại do harness (0/4) đều GO. Bộ coin-arena hiện tại quá dễ để so F0–F4: làm bước 6 trước.
- Ở nhánh Unity, lệnh test headless bị gỡ khỏi container: preset liệt kê `/usr/local/bin/run-unity-tests`,
  `/app/run-unity-tests`, `rut.pyz` và `HeadlessTestConfig.cs` ở `unity.container_remove`, harness xoá chúng bằng lệnh setup
  cuối. Verifier không đổi (dùng bản runner riêng dưới `/tests` và `/usr/lib/leaf-unity/cache`). Trong 60 episode không model
  nào gọi lệnh đã gỡ hay tự build bằng `dotnet`.
- `Assets/` cuối của mỗi episode được giữ cạnh trajectory (`trajectories/<task>/assets_seed-<n>/`, `unity.keep_assets`), để
  chấm lại bằng Unity thật. Đã chấm lại cả 60 episode của lượt 128k bằng evaluator ở bước 3: điểm không đổi ở episode nào
  (Qwen 28/30, Spark 28/30), và 17 episode asset đạt cũng đạt target PlayMode mà headless không chấm được.
- Lỗi đã sửa sau lượt chạy: trên Windows, xoá log của Editor ngay sau khi kill có thể bị từ chối; exception đó thoát ra từ
  `finally` của runner, ghi một episode đã chấm xong thành `internal_error` và bỏ sót container (Qwen c5#2). Giờ việc dọn
  dẹp thử lại vài giây và không bao giờ thay kết quả của episode.
- Lỗi thứ hai đã sửa sau lượt chạy (cùng ngày): sau một lần `manage_components set_property` lỗi, chỉnh sửa text của scene
  bị Editor ghi đè ở lần `run_tests` kế tiếp, có thể biến một bản sửa đúng thành reward 0 (Spark a2#2 gặp một lần và vẫn
  đạt; tái hiện được không cần model). Nguyên nhân nằm ở unity-mcp 10.3.0: `set_property` đánh dấu scene chưa lưu trước khi
  báo lỗi, `manage_scene load` từ chối nạp lại scene chưa lưu, và server lưu mọi scene chưa lưu trước mỗi lần chạy test. Giờ
  harness lưu scene ngay sau lần gọi lỗi nếu Editor báo còn thay đổi chưa lưu, và nếu Unity không nạp lại được scene từ đĩa
  thì observation kế tiếp có dòng WARNING. Còn hở: scene bị đánh dấu chưa lưu vì lý do khác (ví dụ test tự sửa scene) thì
  harness chỉ cảnh báo, không chặn được việc ghi đè. Smoke có thêm ca này (6/6). 60 episode của lượt so sánh chạy với code
  trước hai bản sửa.
- Năm lỗi harness còn lại (mục 3d của báo cáo) đã sửa ngày 2026-12-04, mỗi lỗi có unit test; smoke với Editor thật 7/7:
  - `manage_components` / `manage_prefabs`: đường dẫn `/app/Assets/...` được đổi thành `Assets/...` trước khi gửi Unity, và
    khi lỗi, observation có thêm lý do của từng property (`data.errors`).
  - Số dòng sai trong stack trace là do Editor biên dịch ở chế độ Release; Editor của agent giờ chạy với
    `-debugCodeOptimization`, và lỗi của a1 báo đúng dòng 33 thay vì 76.
  - Bộ lọc `test_names` không khớp: observation nói rõ là bộ lọc không khớp và liệt kê tên đầy đủ của các test.
  - Lời nhắc `instruction-unity.md` không còn nói `run_tests` chạy được PlayMode ("the visible tests are EditMode tests");
    chạy PlayMode thì nhận "This project has no PlayMode tests.".
  - `read_console` bỏ các dòng của bridge MCP và của Boot.
  **Đây là thay đổi định nghĩa nhánh Leaf-Unity:** lời nhắc và một số observation khác với lượt 60 episode ngày 2026-12-03,
  nên số của lượt đó không gộp được với các lượt Leaf-Unity sau.
- Lời nhắc trong `instruction-unity.md` chỉ khác `instruction.md` ở đoạn nói cách biên dịch và chạy test.
- Giới hạn đã biết: chỉ `Assets/` được chia sẻ (sửa `Packages/` trong container thì Editor không thấy); một episode một
  lúc; mất container giữa chừng thì cả lần thử bị bỏ, không phát lại như Leaf gốc; `validate_script` của server không bắt
  được lỗi cú pháp nên harness lấy lỗi từ trình biên dịch.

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
  Kiểm trên Unity thật (2026-12-03, Editor batchmode, script thử ngoài repo): project mở và biên dịch được, Unity không
  ghi lại file nào dưới `Assets/`. 10 task × (không sửa, lời giải mẫu) = 20/20 đúng: không sửa ra 0, lời giải mẫu ra 1 và
  không regression. Các test PlayMode mục tiêu (bị bỏ qua ở headless) chạy và phân biệt được hai bản. Một lần chấm
  EditMode + PlayMode mất khoảng 10,5 giây; lần mở project đầu tiên 26 giây.
  Evaluator Unity batchmode đã vào repo (2026-12-03 tối): `frognano/unity/evaluator.py` và `scripts/unity_grade.py`. Với mỗi
  trạng thái cần chấm nó dựng một project tạm (`Packages/` và `ProjectSettings/` của task, `Assets/` cần chấm, `Assets/Tests`
  từ bản pristine, thêm hidden test) rồi chạy từng assembly hidden bằng `Unity -batchmode -runTests`, tách khỏi Editor của
  agent và không cần MCP. Chặt hơn `grade.py` ở ba chỗ: target không chạy được là trượt; Editor không trả kết quả (timeout,
  không có file kết quả, test biến mất) là lỗi và không chấm điểm; regression đo trên cả 13 hidden test so với kết quả đo
  trên project đã sửa đúng. Kiểm bằng lời giải mẫu: 10 task × 2 lần chấm = 20/20 ra 1 với 13/13 test đạt và hai lần giống
  nhau; 10/10 lần không sửa ra 0. Hai đường lỗi cũng đã thử trên Editor thật: project không biên dịch được ra 0 kèm lỗi biên
  dịch; Editor bị cắt vì quá giờ ra trạng thái lỗi, không có điểm và không sót Editor. Một lần chấm mất khoảng 14 giây.
  Chấm lại 60 episode Leaf-Unity: trùng với headless ở cả 60 (dữ liệu: `phase0\runs\unity-eval-2026-12-03` và
  `unity_grades.jsonl` trong thư mục run trên PC).
  Nhánh baseline của lượt 128k không chấm lại được vì không lưu `Assets/`.
  Từ 2026-12-04 evaluator là verifier chính của lượt chạy (khối `unity_grading`, bật trong cả hai preset 128k, giống hệt
  nhau): mọi episode lưu `Assets/` cuối (nhánh Leaf gốc chép ra khỏi container bằng `docker cp` sau khi chấm headless; nhánh
  Leaf-Unity dùng bản lưu của session), rồi sau job cuối cùng lượt chạy chấm tất cả bằng Unity, ghi `unity_grades.jsonl` và
  các số `unity_*` trong `summary.json`. Điểm headless trong `results.jsonl` giữ nguyên làm số phụ. Episode không hoàn thành
  (`status` khác `completed`) không được chấm Unity, để hai nhánh ngang nhau. Không có baseline cho trước thì lời giải mẫu của
  mỗi task được chấm một lần và lưu ở `unity_baseline.json`. Lượt kiểm thật 2 task × 1 seed (Leaf gốc với Qwen 4B và 2B,
  Leaf-Unity với Qwen 4B): 6/6 episode được chấm Unity, trùng với headless ở cả 6; chấm mất khoảng 45 giây mỗi lượt.
  Còn lại: F0–F4 và metric localization.

**4. Đồ thị code-asset.** Thay `unity_index.py` và `localize.py` bằng một đồ thị SQLite: nút code theo LocAgent
(file/class/method/field, cạnh contain/invoke/inherit, parse bằng tree-sitter-c-sharp), nút asset theo Unity Insight
(asset/GameObject/component/field/nested prefab). Ba tool `search_entity` / `traverse_graph` / `retrieve_entity` (từ
2026-12-07: thay bằng push-based, xem việc 9 trong "Thứ tự làm tiếp").
F3 duyệt đồ thị con chỉ có code, F4 duyệt toàn bộ: cùng thuật toán, chỉ khác phạm vi, đúng ablation H1 cần.
Rủi ro: LocAgent đạt kết quả với model 7B/32B đã fine-tune; chưa biết model 4B dùng `traverse_graph` có tốt không.

**5. Verifier keypoint + mọi tick.** Keypoint dạng (P, a, Q) lưu thành file khai báo, inject state vào Unity thật,
assertion ở mọi tick, sinh case từ seed (GameLogicBench), thêm loại lời giải "ngây thơ" khi hiệu chỉnh.

**6. Bộ task khó hơn.** Pilot headless cho thấy task hiện tại quá dễ (F2 93%, F4 90%), và lượt Leaf-Unity 128k (agent dùng
Editor thật, chấm headless) cho cùng kết luận: 28/30 ở cả hai model, asset 9/9 và 8/9, vượt ngưỡng trần đã chốt. Vì vậy
bước này đi trước thí nghiệm F0–F4. Thêm lỗi asset không sinh exception, lỗi nhiều chỗ, project lớn hơn có prefab/scene gây nhiễu.

## Thứ tự làm tiếp (lập 2026-12-04)

Làm lần lượt từ trên xuống; mỗi việc cần việc trước xong, trừ chỗ ghi "song song". Xong việc nào thì đánh `[x]` và ghi ngày.

1. [x] **Commit evaluator Unity** (`frognano/unity/evaluator.py`, `scripts/unity_grade.py`, test) cùng phần cập nhật PLAN và
   báo cáo. Xong 2026-12-04.
2. [x] **Chọn project thứ hai cho bộ task khó:** RedRunner hay một project của SWE-game-bench. Chủ dự án chọn RedRunner
   ngày 2026-12-04. Tìm hiểu ngày 2026-12-04 (`phase0\research\second-project-2026-12-04.md` trên PC): đề xuất RedRunner ghim ở
   commit `4e06793` (MIT, Unity 2018.3.5f1); phải nâng lên 2022.3 và chuyển asset nhị phân sang text. Hai project 2022.3 của
   SWE-game-bench bị loại vì giấy phép (JANOARG) và vì kích thước, package qua git, giấy phép nội dung (moorestech).
3. [x] **Sửa các lỗi harness còn lại của bước 2** (xong 2026-12-04, xem bước 2): `manage_components` nhận đường dẫn
   `/app/Assets/...` và nói lý do khi lỗi;
   số dòng sai trong stack trace của `run_tests`; thông báo rõ khi bộ lọc `test_names` không khớp test nào; lời nhắc không
   nhắc PlayMode khi workspace không có test PlayMode; bỏ dòng của bridge khỏi `read_console`. Xong khi mỗi điểm có test
   hoặc ca smoke.
4. [x] **Evaluator Unity thành verifier chính:** mọi nhánh, kể cả Leaf gốc, lưu `Assets/` cuối, và lượt chạy tự chấm bằng
   Unity sau khi agent dừng; điểm headless giữ làm số phụ. Xong 2026-12-04 (xem bước 3; lượt kiểm ở
   `phase0\runs\e2e-2026-12-04` trên PC).
5. [x] **Model (song song với các việc khác):** tải FrogNano-4B và import vào Ollama; tạo tag 128k cho FrogNano-4B và
   Qwen3.5-2B với cùng preset sampling. Qwen3.5-2B giữ lại để kiểm H3 (chốt 2026-12-04). Xong 2026-12-04.
   - Xong: tag `qwen3.5-2b-128k-fn` (từ `qwen3.5:2b`, Q8_0 — khác Q4_K_M của hai model 4B), chạy được qua harness. Vocab
     GGUF của nó trùng tokenizer Qwen3.5-4B (trừ 7 token âm thanh/TTS bị để trống), nên `token_counter` đếm bằng tokenizer đó.
   - Đã tải trọng số chính thức `microsoft/FrogNano-4B-2609` (revision `1844d060`, Apache-2.0, 9,3 GB) vào
     `C:\Users\dungbt06\unity-harness\models`; chat template và tokenizer giống hệt Qwen3.5-4B. Ollama 0.40.19 trên Windows
     không nhập được safetensors (cần MLX), nên chuyển bằng công cụ chính thức của llama.cpp build `b12800` (chủ dự án chọn):
     `convert_hf_to_gguf.py` ra GGUF BF16, `llama-quantize` ra Q4_K_M (2,8 GB). Tag `frognano-4b-128k-fn`: renderer/parser
     `qwen3.5`, cùng preset sampling, runner llamacpp. Vocab GGUF trùng tokenizer Qwen3.5-4B 248077/248077 id. Chạy thử 2 task
     coin-arena qua harness: c1 đạt, a1 hết lượt; không lỗi hạ tầng. Công cụ và môi trường chuyển đổi ở
     `C:\Users\dungbt06\unity-harness\tools`.
6. [ ] **Bước 6, bộ task khó hơn** trên project đã chọn: lỗi asset không sinh exception, lỗi nhiều chỗ, prefab/scene gây
   nhiễu; nhóm toán tử mutation của tập dev và tập test tách biệt. Hidden test viết bằng keypoint kiểm ở mọi tick (phần cốt
   lõi của bước 5). Xong khi evaluator Unity cho lời giải mẫu ra 1 và không sửa ra 0 trên mọi task, và test nhìn thấy bắt
   được mọi mutant.
   - Pha chuẩn bị xong 2026-12-04: RedRunner ở `C:\Users\dungbt06\unity-harness\redrunner` (nhánh cục bộ `unity-2022.3` từ
     commit `4e06793`, chưa vào repo) đã lên Unity 2022.3.62f3, gỡ package Ads/Analytics/Purchasing, mọi asset ở dạng text,
     biên dịch 0 lỗi, scene `Play` chạy được trong PlayMode. `run_tests` của agent chạy được test PlayMode thật.
   - Đề xuất thiết kế bộ task (12 dev + 30 test, cách viết test, chia nhóm lỗi, việc phải làm):
     [docs/task-set-v2-proposal.md](docs/task-set-v2-proposal.md). Chủ dự án duyệt ngày 2026-12-04 (cả bốn quyết định theo đề
     xuất: F0–F4 chỉ trên Leaf-Unity; 12 task dev + 30 task test; sửa code game cho test; bỏ WAV lớn và asset không rõ giấy phép
     khi game chạy được không cần chúng).
   - P1 xong 2026-12-04: project gốc ở `games/redrunner` (xuất từ commit `0aff730` của repo cục bộ, 28,5 MiB, xem
     `games/redrunner/README.md` và `TESTABILITY.md`). Âm thanh, ba font và hai shader không rõ giấy phép đã thay bằng bản giữ
     chỗ (giữ GUID); CrossPlatformInput và SaveGameFree giữ lại, giấy phép chưa xác minh. Asmdef cho code game và plugin. Móc
     cho test trong `GameManager.cs` (tắt chờ thời gian thực, đổi thư mục save, reset biến static khi GameManager bị huỷ), không
     đổi luật chơi. Một kịch bản 3000 frame (seed cố định, `captureDeltaTime` 0,02, input giả lập) cho trace giống hệt nhau
     qua 20 lần mở Editor riêng; một lần chạy mất khoảng 12 giây, trong Unity khoảng 6 giây cho 3 kịch bản.
   - P4 xong 2026-12-04: task có thể dùng chung project gốc (`workspace.json` + bản vá), workspace lớn chép vào container bằng
     file, `[verifier] kind = "unity"` lấy reward từ evaluator Unity, Library seed theo project (`{project}`), `Assets/` của
     episode giữ dạng bản khác biệt. Kiểm thật bằng tác tử giả lập (`phase0\runs\p4-e2e-2026-12-04`): coin-arena dạng project
     gốc + bản vá (sửa → 1, không sửa → 0, cả hai nhánh), RedRunner (không sửa → 1, bản khác biệt chỉ còn file đánh dấu), Unity
     không chấm được → lần thử ghi lỗi hạ tầng, không thành 0. Thời gian một episode RedRunner: 188 giây lần đầu (chưa có seed),
     110 giây khi đã có seed, 73 giây ở nhánh không có Editor; mỗi lần chấm Unity khoảng 28 giây.
   - Lần kiểm đó tìm ra một lỗi cũ và hai điểm yếu, đã sửa: Library seed giữ đường dẫn của session đã tạo nó, nên stack trace
     lộ đường dẫn host (giờ mọi thư mục session dưới cùng gốc đều được đổi thành `/app`); bản sao session bỏ các thư mục tên
     `obj`, `Logs`... ở mọi độ sâu (giờ chỉ ở gốc project); `editor_path` trỏ tới file không có thì báo lỗi thay vì dùng Editor
     khác.
   - Tham khảo trước P2/P3 (2026-12-04, chủ dự án duyệt cả ba quyết định):
     [docs/task-test-references.md](docs/task-test-references.md). Nội dung: cổng kiểm task 11 điều kiện (thêm
     PASS_TO_PASS, chạy lặp bản lỗi, cách sửa gần đúng phải trượt, mô tả lỗi chỉ nêu triệu chứng, hai người duyệt mà người
     thứ hai là một phiên Claude riêng); mở rộng A1 (thừa, tham chiếu sai), A4 (giá trị không có tác dụng), C3 (dọn dẹp thiếu).
   - P2 xong 2026-12-04: phần agent thấy ở `games/redrunner/Assets/Tests` (fixture, 8 kịch bản, giá trị chung, 8 test nhìn
     thấy); phần ẩn ở `games/redrunner-hidden` (7 kịch bản riêng, bảng spec đầy đủ, 16 test / 52 ca). Bản gốc đạt 20/20 lần
     chạy (1 040/1 040 ca, khoảng 20 giây mỗi lần). 25 mutant làm tay đủ họ A1–A5, C1–C4: test ẩn bắt 25/25, test nhìn thấy
     13/25; mỗi test ẩn bắt ít nhất một mutant của nó (`phase0\runs\p2-keypoints-2026-12-04\report.md`).
   - Lần kiểm P2 qua evaluator tìm ra một lỗi, đã sửa 2026-12-05: file `.cs` của game khác Library seed (chỉ một dòng
     comment cũng vậy) thì mọi component của script đó bị báo "missing" trong project chấm, nên task code bị chấm sai.
     Nguyên nhân: `Library/Bee` (trạng thái build script, chứa đường dẫn tuyệt đối của project đã tạo seed). Giờ seed được chép
     vào và lưu ra không kèm `Bee` (`copy_library_seed`), cho cả evaluator lẫn session; mỗi lần mở Editor tốn thêm khoảng 6
     giây. Kiểm lại: task lỗi code ra lời giải 1, không sửa 0 với đúng 10 test đích trượt và không test nào khác; smoke
     Leaf-Unity 7/7. Còn mở: `run_tests` cắt mỗi thông báo lỗi còn 400 ký tự, làm mất phần `state` của dòng
     `KEYPOINT_FAILED` (cần trước F2).
   - P3 (máy) xong 2026-12-05, còn chờ chủ dự án duyệt: 42 task (12 dev + 30 test) ở `tasks/redrunner`, sinh bằng
     `scripts/redrunner_tasks.py` từ các sửa YAML có kiểu (`frognano/unity/yaml_edits.py`), nên chỗ lỗi đúng (ground truth
     cho localization) có tới mức component và field. Họ lỗi: dev A2, A3, C1, C2; test A1, A4, A5, C3, C4, lỗi code liên quan
     asset và 4 task nhiều lỗi. Cả 42 task qua cổng kiểm trên bộ test đã đóng băng: bản gốc trùng lời giải mẫu, bản lỗi chấm 5
     lần đều trượt đúng các test đích (và trượt vì lỗi, không vì lỗi biên dịch), test nhìn thấy bắt được lỗi, cách sửa khác qua,
     cách sửa gần đúng trượt (6 327 giây, 3 Editor song song). Bản gốc 20/20 lần (hidden 1 040/1 040, visible 280/280).
     Test nhìn thấy đổi thành 14 test thô (mỗi test chạy cả một tính năng trên mọi block), bảng block ra lại phần nhìn thấy.
     Người duyệt thứ hai (một phiên Claude riêng) chấm báo lỗi 36×0, 5×1, 1×2 và test 32×0, 10×1. Điểm 2 và 4 trong 5
     điểm 1 của báo lỗi đã sửa; điểm 1 của test phần lớn là giới hạn đã biết hoặc giữ có chủ ý. Bảng duyệt cho chủ dự án và
     báo cáo: `phase0\runs\p3-tasks-2026-12-05`. Cũng sửa: tên thư mục project chấm vượt giới hạn 260 ký tự của Windows (giờ
     rút gọn bằng `short_name`). 7 task sửa sau duyệt được chấm lại: không điểm 2; test của c4-chest-ignore và c4-end-delay
     được 1. Giới hạn còn lại: collider bị xoá thêm lại cỡ nào cũng qua; test của hai task C4 lỏng; C4 chỉ có 2 task; 9 task
     không có cách sửa khác, 1 task không có cách sửa gần đúng (có ghi lý do).
7. [ ] **Pilot trên bộ task mới:** Leaf-Unity (quyết định 1 của đề xuất bước 6), 2 model, 3 seed, áp ngưỡng GO/NO-GO. Chạm trần hoặc dưới sàn thì
   quay lại việc 6. Cũng là lúc quyết định có chạy nhánh đối chứng hay không (mục dưới).
   - Chốt 2026-12-07 sau demo RedRunner (một episode Qwen3.5-4B, 707 giây, hết 50 lượt vì đọc tay prefab 12 568 dòng) và
     hai lượt nhận xét: P5 chạy bằng `configs/redrunner-unity-128k.yaml` (12 task dev), đúng cấu hình thí nghiệm chính:
     có seed sampling, Library seed của session tách khỏi của evaluator, và dự định 2 episode cùng lúc với mỗi lúc 1
     request tới model. Phản hồi của P5 là output hiện tại của `run_tests`, ghi là mốc trước F0–F4 (gần F2).
   - Đã làm trước P5 (2026-12-07): thông báo keypoint không còn bị cắt ở 400 ký tự (giữ nguyên tới 1 500); harness gửi
     seed sampling cho Ollama; giới hạn số request đồng thời bằng semaphore trong `ollama_client.py`, thời gian chờ tới
     lượt không tính vào `max_total_time_sec`; Write/Edit vào `Assets/Tests` bị từ chối và đếm
     (`tests_write_blocked`), thay đổi bằng cách khác thì phát hiện bằng hash (`tests_changed`); `results.jsonl` ghi
     thời gian từng chặng và `summary.json` ghi thông lượng; Library seed lưu nguyên tử. `manage_prefabs get_info` có `target` trả giá trị serialized field
     của object đó, đọc từ file prefab bằng parser Python (vẫn đúng 7 tool, không chạy thêm C#). Mô tả tool đổi theo,
     nên kết quả Leaf-Unity trên coin-arena không còn so trực tiếp được với các lượt sau ngày này.
   - Ngưỡng thời gian của cổng 2 đổi thành thông lượng (`docs/go-no-go-proposal.md`, mục "Ngân sách thời gian").
   - Chạy 2 episode cùng lúc: lần thử đầu ngày 2026-12-07 (4 task dev, dừng sau 4 phút,
     `phase0\runs\parallel-2026-12-07`) hỏng. Hai Editor cùng mở bridge ở cổng 6400 và `run_tests` của episode air-jump
     chạy trên project của episode run-override (nó thấy đúng lỗi tốc độ chạy 10 của task kia); episode run-override thì
     gặp "không reload được scene vì đang ở play mode". Đã sửa cùng ngày (`frognano/unity/session.py`): mỗi Editor được
     gán trước một cổng riêng (6410–6499, qua file cổng theo hash project mà PortManager của bridge đọc) và một thư mục
     status riêng (`UNITY_MCP_STATUS_DIR`, cả Editor lẫn MCP server đọc); harness đợi bridge báo "ready" đúng cổng đó, rồi
     đọc `mcpforunity://project/info` để chắc MCP server nói chuyện đúng project của mình trước khi agent bắt đầu. Chấm
     Unity cũng chạy song song được (`unity_grading.workers`; lời giải mẫu mỗi task vẫn chỉ chấm một lần). Kiểm lại đúng
     cặp air-jump + run-override với 2 worker (`phase0\runs\parallel3-2026-12-07`): cổng 6410 và 6411, mỗi episode chỉ
     thấy lỗi của mình, không kẹt play mode, hai lần chấm chạy cùng lúc; 537,5 giây cho 2 episode, tức 268,8 giây mỗi
     episode (air-jump đạt 1, run-override 0). Lượt `parallel2` bị hủy vì code bị sửa lúc nó đang chạy (có ghi chú trong
     thư mục của nó).
   - P5 bắt đầu 2026-12-07 với Qwen3.5-4B (`phase0\runs\p5-2026-12-07`, 12 task dev × 3 seed, preset
     `redrunner-unity-128k.yaml`); code của lượt chạy là HEAD cộng bản khác biệt lưu trong thư mục đó. Model thứ hai
     chưa chốt.
   - P5 xong 2026-12-08 với Qwen3.5-4B và Spark-X2.6-4B (27/36 episode Spark chạy trên Colab T4 để GPU PC không quá
     nóng): GO về sàn, trần, thất bại do harness và lỗi hạ tầng; NO-GO về thông lượng (346,7 và 891,6 giây mỗi
     episode). Lỗi chủ đạo là một lượt nghĩ hết 8 192 token rồi episode kết thúc (16/22 và 20/24 episode thất bại).
     Báo cáo: [docs/reports/p5-redrunner-pilot-report.md](docs/reports/p5-redrunner-pilot-report.md). Sau P5 harness
     có thêm `model.retry_thinking_cutoff` (mặc định tắt), chưa dùng trong lượt chạy nào.
8. [x] **Bước 3, phần còn lại (code xong trên nhánh `BTD`, 2026-12-08):** đưa F0–F4 vào Leaf-Unity (`frognano/harness/leaf_unity/feedback.py`,
   `toolbox.py`, `extension.py`, `unity.feedback`) và bộ metric localization + phân tích trajectory (`localization_metrics.py`,
   `analysis.py`, `report.py`, `scripts/report_experiment.py`).
   - Thiết kế chốt 2026-12-07 (làm sau P5). Harness luôn dựng lại phản hồi từ kết quả test, không chuyển nguyên văn
     dòng `KEYPOINT_FAILED {json}` cho agent ở điều kiện nào. Lỗi biên dịch hiện ở mọi điều kiện, kể cả F0.
     - F0: chỉ PASS hoặc FAIL, không có X/Y; `run_tests` không nhận `test_names`. Khe hở biết trước: agent có thể tự viết
       test ngoài `Assets/Tests` để dò.
     - F1: giá trị mong đợi và thực tế dạng văn bản thô, stack trace thô và console; không JSON, không `state`.
     - F2: 3 trường có cấu trúc (điều kiện vi phạm, mong đợi so với thực tế, tick), giữ tên object runtime (telemetry hợp
       lệ, có từ F2 để F4 − F3 chỉ còn phần ánh xạ về asset); bỏ `state` và stack trace, trừ một dòng code game đầu tiên
       (`_first_project_frame`) khi test trượt vì exception.
     - Bổ sung chống overthinking trong `ollama_client.py`: trần số lần cứu mỗi episode (`max_thinking_cutoffs`) và cắt sớm
       vòng lặp nghĩ qua streaming (`abort_thinking_loop`, `thinking_budget_chars`; hiệu chuẩn trên 2 241 lượt của P5 bắt
       sớm 16/16 ca Qwen tiết kiệm 62,1% token thừa, 20/20 ca Spark tiết kiệm 33,8%).
9. [x] **Bước 4, đồ thị code-asset (code xong trên nhánh `BTD`, 2026-12-08):** `frognano/harness/leaf_unity/code_asset_graph.py`
   (SQLite, C# kế thừa + property→field + `.prefab`/`.unity`/`.asset`/`.anim`, lọc BFS reachability từ `Play.unity`, phân giải
   override `PrefabInstance` kèm giá trị gốc prefab, cùng thuật toán Seed + Personalized PageRank cho F3 chỉ code và F4
   code+asset) và script đo độc lập `scripts/eval_localization.py`.
   - Kiểm offline trên 12 task `dev` (từ XML của cổng P3, không chạm 30 task `test`): nhóm lỗi asset `F4` đạt
     `fine_hit@1` 66,7% (4/6), `fine_hit@3` 83,3% (5/6), `fine_hit@5` 100% (6/6) so với `F3` 0%; nhóm code giữ nguyên
     `fine_hit@5` 66,7%; 6 task cặp cùng triệu chứng đạt `fine_hit@5` 100% (6/6).
   - Chốt 2026-12-07: push-based thay cho ba tool `search_entity` / `traverse_graph` / `retrieve_entity`. Sau mỗi lần
     `run_tests` trượt, harness tự truy vấn đồ thị từ thực thể trong phản ví dụ và stack trace, rồi thêm top-k ứng viên
     (kèm giá trị hiện tại của field) vào phản hồi. Giữ đúng 7 tool, F0–F4 chỉ khác nhau ở phản hồi sau `run_tests`.
     Lý do: ba tool mới trái quy tắc 7 tool, và model 4B không fine-tune ít dùng tool tra cứu (Spark gọi `run_tests`
     55/64 lần ở coin-arena). Đo hit@k của bộ khoanh vùng offline, độc lập với agent, và báo cáo riêng trên các cặp cùng
     triệu chứng (jump prefab/override, chest narrow/range, generate-range asset/code, reset-dead/reset-event). Giới hạn
     cần ghi: phản ví dụ của bộ test này nêu tên object, lỗi ngoài đời thường không có.
10. [x] **Bước 5, kiểm chứng tiêu chí verifier của cổng 2 (kiểm toán từ cổng P3 bằng `scripts/check_verifier_gate.py`, 2026-12-08):**
    trên `gate-final`, tập `dev` đạt GO (12/12 visible bắt mutant, 12/12 hidden từ chối bản lỗi 5 lần giống hệt, 12/12 lời giải
    mẫu đạt, 11/11 lời giải đúng thay thế đạt, 12/12 cách sửa gần đúng/ngây thơ bị từ chối); toàn bộ 42 task đạt GO (42/42,
    alt 33/33, near-miss 41/41).
10b. [x] **Phản hồi của Edit (`unity.edit_feedback`, code xong trên nhánh `BTD`, 2026-12-10, chưa chạy episode nào):**
    Edit thành công trả kèm các dòng vừa sửa, cộng 10 dòng mỗi phía, đánh số như Read (C1). Edit hỏng trả kèm chỗ file có cùng
    đoạn chỉ khác khoảng trắng, hoặc các dòng giống ≥ 0,9 (C2) (`frognano/harness/leaf_unity/edit_feedback.py`).
    - Dòng đầu của output giữ nguyên. Không thêm tool, không đổi tham số. Chỉ áp cho file dưới `Assets/`; file được đọc trên
      host qua thư mục bind-mount.
    - C2 tìm trên cả file agent chọn sửa, nên có thể chỉ tới chỗ agent chưa nêu, ví dụ một override prefab trong scene. Điều
      này giống nhau ở mọi điều kiện F, nhưng có thể nâng các task asset ở mọi điều kiện.
    - Chưa kiểm khâu thật: container ghi file rồi host đọc qua bind mount. Nếu host đọc phải bản cũ thì C1 im lặng. Kiểm
      bằng `leaf_extension.edit_feedback` và output của một lần Edit trong episode đầu của loop pilot.
    - Bật trong hai preset RedRunner. Giống nhau ở F0–F4 và mọi model, ghi vào `matrix_plan.json` và thiết lập của báo cáo.
    - **Đây là thay đổi harness sau P5:** P5 và các trần G1 được đo khi chưa có nó. Vào trước loop pilot, để loop pilot và
      Step 11 chạy cùng một harness.
    - Phân tích offline trên P5: `docs/reports/c1c2-edit-feedback-2026-12-10.md`. 10/14 Edit hỏng của Qwen chỉ lệch khoảng
      trắng; lợi ích dự kiến nhỏ, cận trên khoảng 1 lượt mỗi episode.
    - Mask quan sát (G2) không vào Step 11: `docs/reports/mask-v2-offline-2026-12-10.md`.
10c. [ ] **Loop pilot, chạy trước Step 11 (chốt 2026-12-10):** so nhánh `baseline` (vòng lặp của P5) với nhánh `cap_p95`.
    - **`cap_p95`:** trần nghĩ P95 theo pha, lấy riêng cho từng model từ G1, kèm dừng-rồi-chốt và phát hiện vòng lặp.
      - Qwen: 3 221 ký tự sau lượt điều hướng, 8 726 ký tự sau test trượt.
      - Spark: 11 126 và 14 079 ký tự.
    - **Phạm vi:** F2, 12 task dev × 3 seed × 2 model (Qwen3.5-4B, Spark-X2.6-4B). Hai nhánh dùng cùng harness, edit feedback
      bật ở cả hai. Không bật cờ nghĩ nào của model, như P5.
    - **Nơi chạy:** mọi đợt chạy dài (loop pilot, Step 11, Step 12) chạy trên Colab L4, không chạy dài trên PC. Mọi nhánh dùng
      cùng `FROGNANO_GPU_TEMP_PAUSE_C=""` (hoặc `--no-gpu-temp-hold`) và `FROGNANO_MAX_TOTAL_TIME_SEC=3000`.
    - **Chỉ số chính:** `clean_success`, ghép cặp theo (model, task, seed) và gộp hai model.
      - Kết luận "không kém hơn" khi cận dưới khoảng tin cậy 95% của hiệu (`cap_p95` − `baseline`) lớn hơn −0,15.
      - Biên này chốt trước khi chạy: `scripts/report_experiment.py --margin 0.15`.
      - Với 72 cặp, khoảng tin cậy rộng khoảng ±13 điểm, nên pilot chỉ loại được mức giảm lớn.
    - **Chỉ số phụ:** số episode kết thúc vì lượt bị cắt, số lần chốt, token và giây model mỗi episode, thời gian tường so với
      cổng 300 s.
    - **Một phiên Colab L4, chạy lần lượt** (chủ dự án chốt 2026-12-10). Thứ tự: Qwen `baseline` → Qwen `cap_p95` → Spark
      `cap_p95` → Spark `baseline`.
      - Thứ tự hai nhánh đảo ở Spark để cân bằng độ trôi theo thời gian.
      - Mỗi lúc chỉ một tiến trình, nên tải PC giống P5: 2 episode và 2 lần chấm cùng lúc.
      - Nếu phiên Colab hết giờ: mở phiên mới, đặt URL và token mới, chạy lại đúng lệnh đang dở (resume).
    - **Hai chặng (chủ dự án chốt 2026-12-10):** chạy phần Qwen trước (hai ô đầu), phần Spark chạy sau khi có thời gian.
      - Cả bốn ô phải chạy trên **cùng một commit** của harness. Giữa hai chặng không đổi code harness, preset hay trần nghĩ;
        nếu buộc phải đổi thì chạy lại cả phần Qwen.
      - Ghi commit, phiên Colab và tốc độ mỗi request của từng ô vào ghi chú chạy.
    - **Kiểm giữa chừng:** sau phần Qwen, chỉ kiểm sức khoẻ lần chạy: lỗi hạ tầng, edit feedback, tỷ lệ trần dừng. Không đọc
      `clean_success` cho tới khi đủ 72 cặp.
    - **Quy tắc quyết định đã chốt** (`docs/reports/loop-pilot-prerun-2026-12-10.md` mục 5):
      - Kết quả hợp lệ khi: đủ 72 cặp, lỗi hạ tầng ≤ 10% mỗi nhánh, edit feedback hoạt động, tỷ lệ trần dừng khoảng 5%
        (trên 15% thì phải ghi rõ), và baseline nằm trong ±15 điểm so với P5.
      - Quyết định: cận dưới khoảng tin cậy gộp > −0,15 thì dùng `cap_p95` cho Step 11; nếu không thì dùng vòng lặp P5.
      - Chốt chặn: một model giảm từ 10 điểm trở lên thì phải xem lại.
      - Đọc kết quả một lần duy nhất.
    - **Xem giữa chừng (2026-12-11, theo yêu cầu của chủ dự án):** đã xem phần Qwen trước khi chạy Spark.
      - Quy tắc quyết định không đổi: gộp 72 cặp, biên 0,15, và Spark vẫn chạy đủ 36 episode mỗi nhánh.
      - Số liệu xem được: `phase0/runs/loop-pilot-dev/interim-qwen-2026-12-11.md`.
    - **Kết quả (đọc ngày 2026-12-12, đủ 72 cặp; `phase0/runs/loop-pilot-dev/loop-pilot.md`):**
      - Gộp hai model: `clean_success` 36,1% → 44,4%, Δ +8,3 điểm, khoảng tin cậy 95% [−2,8; +22,2]. Cận dưới > −0,15
        nên **không kém hơn: đạt**.
      - Qwen: 50,0% → 41,7%, Δ −8,3 [−25,0; +11,1]. Giảm dưới 10 điểm nên chốt chặn không kích hoạt.
      - Spark: 22,2% → 47,2%, Δ +25,0 [+11,1; +41,7], McNemar p = 0,022. Số episode chết vì lượt bị cắt: 26 → 0.
      - Điều kiện hợp lệ:
        - 72 cặp, 0 lỗi hạ tầng;
        - edit feedback hoạt động ở cả 4 ô;
        - baseline so với P5: Qwen +11, Spark −11 điểm, đều trong ±15;
        - tỷ lệ trần dừng: Qwen 9,8%, **Spark 17,9%, trên ngưỡng ghi chú 15%**. Trần của Spark chặt hơn dự định, có thể
          vì F2 và C1/C2 làm Spark nghĩ dài hơn so với P5.
      - Cái giá: thời gian mỗi episode tăng (gộp +509 s; số lượt trung vị 30 → 50). Số nghĩ sinh ra cũng tăng (Spark
        103,7k → 143,3k ký tự mỗi episode). Con số "token giảm 5 635" đo sai: request bị dừng không trả về usage.
      - **Quyết định theo quy tắc đã chốt: Step 11 dùng `cap_p95`.**
      - Sau đó cổng 2 trượt. Đề xuất (chờ chủ dự án ký bản A2, mục 5): Step 11 dùng harness v2 với nhánh `rescue` thay cho
        `cap_p95`. Đây là một quyết định hậu kiểm, phải công bố trong luận văn.
    - **Ước tính:** khoảng 40–57 giờ L4, tức khoảng 70–108 CU. Phần Qwen chiếm khoảng 11–16 giờ.
      - Chạy song song không bớt CU, vì số giờ L4 như nhau; nó chỉ rút ngắn thời gian tường.
      - Chi tiết: `docs/reports/loop-pilot-prerun-2026-12-10.md`.
    - `FROGNANO_UNITY_PORTS` và thư mục `ue2` được giữ lại, cho lần chạy song song sau này (hai tiến trình trên một PC cần dải
      cổng và thư mục chấm điểm riêng).
    - **Sau đó:** chọn nhánh, khoá harness bằng một commit, rồi chạy Step 11 trên harness đã khoá.
11. [ ] **Pilot GO/NO-GO của F0–F4** trên tập dev (cổng 2 trong `docs/go-no-go-proposal.md`; chạy bằng `scripts/run_matrix.py`
    với `configs/redrunner-unity-128k.yaml`).
12. [ ] **Thí nghiệm chính:** 5 điều kiện × 2 model (Qwen3.5-4B, FrogNano-4B) × 30 task test × 3 seed (chạy bằng `scripts/run_matrix.py` với
    `configs/redrunner-test-128k.yaml`, tổng hợp H0–H3 và Hướng B bằng `scripts/report_experiment.py`).

## Việc đang chờ quyết định

- Các nhánh so sánh: đã chạy Leaf gốc và Leaf + tool Unity (`turns_left` tắt). Chưa chạy nhánh nào có turns-left. Cần
  quyết định có thêm một nhánh đối chứng để tách tác dụng của tool sửa asset khỏi tác dụng của việc bỏ runner headless hay
  không (Leaf gốc với runner mà agent không đọc được, hoặc Leaf-Unity chỉ có `run_tests`); mỗi nhánh thêm 30 episode cho
  mỗi model. Trên bộ task hiện tại nhánh này vẫn đụng trần, nên có thể để tới khi có bộ task khó hơn.
- Đã làm (2026-12-03, theo yêu cầu cho lượt so sánh): agent trong nhánh Unity không có lệnh `run-unity-tests`; preset gỡ
  nó khỏi container.
- Có sửa các lỗi harness còn lại ở bước 2 trước lượt Leaf-Unity kế tiếp hay không (vụ ghi đè scene đã sửa; nên làm tiếp
  đường dẫn `/app/Assets/...` và thông báo lỗi của `manage_components`).
- Project thứ hai cho task khó: RedRunner (MIT, Unity Insight đã dùng) hay một project của SWE-game-bench.
- Ngưỡng GO/NO-GO đã chốt ngày 2026-12-03 trong [docs/go-no-go-proposal.md](docs/go-no-go-proposal.md). Chỉ còn mở:
  quyền dùng model lớn, chờ giảng viên.

## Unity trên PC

Cài 2026-12-03 qua winget: Editor 2022.3.62f3 (changeset 96770f904ca7) ở `C:\Program Files\Unity 2022.3.62f3\Editor\Unity.exe`,
chỉ có module Windows Standalone; Unity Hub 4.0.2 (lệnh `unityhub`); license Personal đã kích hoạt. Hub 4 đã bỏ
`-- --headless`; muốn cài module từ dòng lệnh thì dùng Unity CLI.

```bash
uv pip install -e ".[dev,unity]"       # thêm gói mcp cho Leaf-Unity
python scripts/smoke_unity.py          # Leaf-Unity với Editor thật, không cần model (khoảng 4 phút)
frognano-eval run --config configs/coin-arena-unity.yaml          # Leaf-Unity trên 10 task coin-arena
frognano-eval run --config configs/coin-arena-unity-128k.yaml     # nhánh so sánh 128k (tool Unity bật, turns-left tắt)
python scripts/unity_grade.py oracle --out DIR --repeat 2          # evaluator Unity: lời giải mẫu ra 1, không sửa ra 0
python scripts/unity_grade.py regrade RUN_DIR --baseline DIR/baseline.json   # chấm lại Assets/ đã lưu của một lượt chạy
```

Lần chạy đầu tải package unity-mcp (GitHub) và server `mcpforunityserver` (PyPI, qua `uvx`); các lần sau dùng cache.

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
  [docs/reports/coin-arena-baseline-report.md](docs/reports/coin-arena-baseline-report.md),
  [docs/reports/p5-redrunner-pilot-report.md](docs/reports/p5-redrunner-pilot-report.md)
- Paper chính: [FrogNano](https://arxiv.org/abs/2609.07925), [LocAgent](https://arxiv.org/abs/2503.09089),
  [Unity Insight](https://arxiv.org/abs/2609.27585), [GameGen-Verifier](https://arxiv.org/abs/2605.07442),
  [GameLogicBench](https://arxiv.org/abs/2609.21562), [Feedback That Backfires](https://arxiv.org/abs/2608.23651),
  [SWE-game-bench](https://swegamebench.com/documentation.html)
- Bản đầy đủ của kế hoạch nghiên cứu, bản đối chiếu 5 paper và audit Phase 0 nằm trong Claude Docs của project.
