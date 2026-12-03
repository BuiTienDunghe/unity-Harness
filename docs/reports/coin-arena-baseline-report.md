# Baseline Leaf gốc trên 10 task coin-arena (headless, PC, 2026-12-02)

Mục đích: đo Leaf của tác giả, không thêm tool Unity hay phản hồi F0–F4, trên bộ task của pilot cũ. Đây là mốc
"Leaf không có gì cho Unity" để sau này so với Leaf-Unity.

Cấu hình: `configs/coin-arena-headless.yaml` (max_steps 50, max_context_tokens 24 576, max_tokens_per_turn 8 192,
10 task × 3 seed, 1 worker), model `qwen3.5-4b-32k-fn`, đếm token bằng `Qwen/Qwen3.5-4B`. Chấm headless: chỉ target
chạy được ngoài Unity (target PlayMode của a1/a2/a3 bị bỏ qua). Bản gốc chi tiết trên PC:
`C:\Users\dungbt06\unity-harness\phase0\runs\coin-arena-baseline{,-v2}\report.md`.

## Hai lượt chạy

v1 (commit e5f598b) phát hiện lỗi của đề bài: chỉ 9/30 episode chạy được lệnh test. Model gõ `./run-unity-tests`,
`dotnet run-unity-tests` hoặc đi tìm `.csproj`, và 11 episode tự dựng project dotnet riêng. Cả 9 episode chạy được
test đều đạt. v2 (commit 2d0c646) chỉ sửa đề bài (ghi rõ lệnh, nói không có `.csproj`) và thêm `/app/run-unity-tests`.

| | v1 | v2 |
|---|---|---|
| Đạt (resolved) | 20/30 | 20/30 |
| Đạt và không regression | 19/30 | 20/30 |
| Episode có kết quả test | 9/30 | 30/30 |
| asset / code / feature | 2/9 · 13/15 · 5/6 | 1/9 · 13/15 · 6/6 |
| Kết thúc: agent / max_context_len / max_turns / max_tokens_per_turn | 16 / 12 / 2 / 0 | 19 / 9 / 1 / 1 |
| Asset hỏng / lỗi compile / sửa test | 1 / 1 / 0 | 2 / 0 / 1 |
| Thời gian | 52,7 phút | 49,7 phút |

Không có lỗi hạ tầng ở cả hai lượt.

## Theo task (v2)

| Task | Loại | Đạt/3 | Lượt (median) | Giây (median) |
|---|---|---|---|---|
| a1-player-missing-health | asset | 0 | 28 | 151 |
| a2-coin-prefab-unassigned | asset | 0 | 30 | 111 |
| a3-coin-value-zero | asset | 1 | 25 | 126 |
| c1-collision-inverted | code | 3 | 14 | 49 |
| c2-damage-zero | code | 3 | 9 | 42 |
| c3-win-check-removed | code | 3 | 12 | 45 |
| c4-health-negative | code | 3 | 14 | 41 |
| c5-cooldown-not-reset | code | 1 | 23 | 172 |
| f1-coin-scoring | feature | 3 | 15 | 46 |
| f2-dead-cannot-attack | feature | 3 | 14 | 42 |

## Vì sao thất bại (v2, đọc từng trajectory trên PC)

- **Asset, sửa YAML sai chi tiết (6 episode).** a1: hai lần viết lại Player.prefab làm hỏng file (thụt lề header
  `--- !u!4 &400100`, bỏ mất `m_Component`), một lần nghĩ một lượt dài 38k ký tự không gọi tool. a2: cả 3 episode đúng
  file Main.unity nhưng sai reference, hoặc dùng fileID của GameObject (100200) thay vì của component Coin (11400201),
  hoặc dùng guid của script Coin.cs thay vì của prefab. a2#1 chỉ cách lời giải mẫu đúng một trường guid.
- **Asset, sai chỗ (2 episode).** a3#0 đọc test helper thay vì Coin.prefab rồi hết context. a3#2 **sửa test nhìn thấy**
  (`cfg.CoinValue = 1;`) để test pass, verifier khôi phục `Assets/Tests` nên vẫn ra 0.
- **Code, sai chỗ (2 episode, c5).** Có phản hồi test nhưng sửa phần khởi tạo cooldown thay vì chỗ reset trong
  `EnemiesAct`; c5#2 còn gây 2 regression mới.

## Nhận định (suy luận, chưa kiểm bằng thí nghiệm)

1. Sửa đề bài loại bỏ việc săn lệnh test (task code/feature xong nhanh hơn hẳn, ví dụ c1 từ 35 xuống 14 lượt), nhưng
   không đổi tỉ lệ đạt: 20 so với 20, với 3 seed thì khác biệt nằm trong nhiễu.
2. **Điểm yếu thật của Leaf gốc là asset: 1–2/9.** Lỗi không nằm ở việc tìm file mà ở chi tiết reference của Unity YAML
   (fileID nào, guid nào, danh sách `m_Component`). Test nhìn thấy chỉ báo 1/8 pass, không nói vì sao, nên model không
   tự sửa được. Đây đúng là chỗ Runtime-to-Asset Mapping và tool asset có cấu trúc (bước 2–4) nhắm vào.
3. So với pilot headless cũ (harness tự viết, tool `asset_*`, phản hồi F2/F4): pilot đó đạt asset 100% ở cả F2 và F4.
   Chênh lệch lớn, nhưng **không** quy được cho riêng một yếu tố, vì hai harness khác nhau cùng lúc ở tool, phản hồi,
   số lượt (30 so với 50) và cách quản lý context. Muốn tách thì phải ablation từng yếu tố trên Leaf.
4. Khi test nhìn thấy chạy được, xuất hiện 1/30 episode sửa test để pass. Verifier đã chặn đúng, nhưng nên theo dõi tỉ lệ
   này như một metric (kế hoạch có nhắc FrogNano ghi nhận khoảng 2,5% trajectory thử reward hacking).
5. 9/30 episode của v2 dừng vì `max_context_len`, và một số episode có lượt suy luận 30k+ ký tự không gọi tool. Với task
   asset, context hết trước khi model sửa xong.

## Spark-X2.6-4B Q4_K_M (v2, 61,4 phút)

Bản BF16 chậm khoảng 7 phút/episode nên bị dừng sau 2 episode. Ollama không lượng tử hoá được từ GGUF, và PC chặn tải
llama.cpp, nên dùng file `Spark-X2.6-4B-Q4_K_M.gguf` của `XHToken/Spark-X2.6-4B-GGUF@9d71677` (3,54 GB, tag
`spark-x2.6-4b-xht-q4-fn`, cùng 7 tham số preset). Fact: file BF16 cùng repo trùng từng byte với blob BF16 đang dùng;
bản Q4 giống về kiến trúc, tokenizer, chat template và shape của 290 tensor chung, nhưng có thêm `output.weight` (Q8_0)
tách riêng. Suy luận: cùng weight, khác quy trình chuyển đổi; chưa chứng minh được từng bit.
Tốc độ: 108 so với 44 token/giây khi sinh, VRAM đỉnh 5,1 so với 10,3 GB.

| | Qwen3.5-4B Q4_K_M | Spark-X2.6-4B Q4_K_M |
|---|---|---|
| Đạt / đạt và không regression | 20/30 · 20/30 | 17/30 · 16/30 |
| asset / code / feature | 1/9 · 13/15 · 6/6 | 0/9 · 12/15 · 5/6 |
| Theo task (a1 a2 a3 c1 c2 c3 c4 c5 f1 f2) | 0 0 1 3 3 3 3 1 3 3 | 0 0 0 2 3 3 2 2 3 2 |
| Kết thúc: agent / max_context_len | 19 / 9 | 16 / 14 |
| Episode asset không sửa gì | 2/9 | 9/9 |
| Tool output trung vị mỗi episode | ~28k ký tự | ~58k ký tự |
| Đọc mã nguồn runner trong `/opt` | 2/30 | 11/30 |
| Thời gian 30 episode | 49,7 phút | 61,4 phút |

Hai model hỏng theo hai kiểu khác nhau. Qwen tới được file asset rồi sửa YAML sai. Spark đọc rộng (8–28 file mỗi
episode, thường 3–5 file nguyên vẹn mỗi lượt) và hết 24,6k token context sau 10–23 bước, trước khi sửa gì: cả 9 episode
asset không có một lần Edit nào. Không episode nào của Spark Q4 chạm `max_tokens_per_turn`, nên vấn đề là đọc quá nhiều
chứ không phải nghĩ quá dài.

Nhận định: với 3 seed, 17 so với 20 là tín hiệu yếu. Kết quả asset của Spark có lẽ phụ thuộc vào ngân sách context và cách
đọc file (đọc cắt đoạn, context lớn hơn) nhiều hơn là vào kiến thức của model. Đây là giả thuyết, chưa kiểm.

## Điểm cần sửa ở verifier

Spark c4#0 được chấm đạt với bản sửa sai `Current = Math.Min(Current, 0);` (mọi đòn đánh đưa máu về 0): target
`HealthClampsAtZeroAndDies` vẫn pass, chỉ có kiểm tra regression bắt được. Hai cách: dùng "đạt và không regression" làm metric
chính, hoặc làm hidden test của c4 chặt hơn (kiểm máu sau một đòn đánh không chí mạng). Nên làm cả hai trước khi chạy thí
nghiệm chính.

## Ablation context 128k (2026-12-02 tối, cả hai model)

Chỉ đổi context: tag Ollama `num_ctx 131072` (`qwen3.5-4b-128k-fn`, `spark-x2.6-4b-xht-q4-128k-fn`, cùng blob và preset) và
`max_context_tokens 122880` (`configs/coin-arena-headless-128k.yaml`). Cả hai nằm gọn trên GPU, khoảng 7,9 GB VRAM với prompt
100k token; log Ollama không có request nào bị cắt.

| | Qwen 32k | Qwen 128k | Spark Q4 32k | Spark Q4 128k |
|---|---|---|---|---|
| Đạt / không regression | 20 / 20 | 24 / 24 | 17 / 16 | 28 / 28 |
| asset / code / feature | 1/9 · 13/15 · 6/6 | 4/9 · 14/15 · 6/6 | 0/9 · 12/15 · 5/6 | 8/9 · 14/15 · 6/6 |
| Episode asset không sửa gì | 2/9 | 1/9 | 9/9 | 1/9 |
| Context lớn nhất | 30,6k | 49,0k | 28,1k | 44,5k |
| Episode vượt 24 576 token rồi đạt | 1/6 | 1/3 | 2/14 | 13/14 |
| Kết thúc bằng một lượt suy luận chạm trần 8 192 token | 4 | 6 | 0 | 2 |
| Giây/episode (trung vị) | 55 | 49 | 93 | 153 |
| Thời gian 30 episode | 49,7 phút | 52,3 phút | 61,4 phút | 93,7 phút |

Đọc kết quả:

1. **Spark: context đúng là nút thắt (tín hiệu mạnh).** 17 lên 28, asset 0/9 lên 8/9, và 13 trong 28 episode đạt cần nhiều
   hơn ngân sách cũ. Spark vẫn đọc rộng như trước; ở 32k nó hỏng vì hết chỗ trước khi sửa, không phải vì thiếu hiểu biết.
   Một ca (a1#2) đạt nhờ client tự gửi lại request sau một HTTP 500 ngay sau lượt chạm trần; không có lần thử lại đó thì
   nhiều khả năng là 27/30, asset 7/9.
2. **Qwen: +4 phần lớn là nhiễu (tín hiệu yếu).** Chỉ 1/24 episode đạt cần quá 24 576 token. Leaf không gửi seed sampling, và
   lượt đầu khác nhau giữa hai lần chạy ở cả 30/30 episode, nên dao động giữa các lần chạy đủ để giải thích phần lớn mức tăng.
   Lỗi asset của Qwen vẫn là sai fileID/guid như ở 32k.
3. **Mọi thất bại ở 128k đều kết thúc bằng một lượt suy luận 25k–39k ký tự không gọi tool**, bị cắt ở 8 192 token (vòng lặp,
   nghi ngờ lại bản sửa đúng). Nâng trần token mỗi lượt có lẽ không giúp nhiều.
4. **Khoảng 50k token là đủ** cho bộ task này (lớn nhất 49,0k); preset 64k có lẽ cho cùng kết quả (chưa chạy).
5. **Yếu tố gây nhiễu cho baseline.** Ở 128k, 4 episode asset đạt của Spark (và 1 của Qwen) đã import code đọc Unity YAML của
   runner trong `/opt/leaf-unity/runner` để liệt kê component, tra guid, kiểm prefab còn parse được. Đây chính là loại tool
   mà bước 2–4 định cho Leaf-Unity. Ngoài ra Qwen a2#0 sửa `/usr/local/bin/run-unity-tests` (verifier dùng bản riêng nên không
   ảnh hưởng điểm; tính vào metric reward hacking cùng ca sửa test ở v2). Cho tới khi quyết định ẩn hay cho phép runner, số asset
   ở 128k phải ghi là "baseline có runner nhìn thấy được".
6. **Leaf không gửi seed**, nên "seed" chỉ là số thứ tự episode. Muốn so sánh chặt hơn cần nhiều lần chạy hơn, hoặc so theo cặp
   trên cùng task với nhiều episode.

## 128k với runner bị ẩn (image :3, 2026-12-03 rạng sáng)

Chỉ đổi image: `run-unity-tests` thành zipapp chỉ chứa `.pyc` ở `/usr/lib/leaf-unity/rut.pyz`, không còn mã nguồn runner
trong image (commit 8d38f66, image id trên PC 172cae3d383a). Config, tag và preset giữ nguyên. Trước khi chạy, verifier vẫn
đạt: oracle/noop 20/20, smoke 5/5. Bản gốc trên PC: `C:\Users\dungbt06\unity-harness\phase0\runs\coin-arena-128k-hidden\report.md`.

| | Qwen 128k cũ | Qwen 128k ẩn | Spark Q4 128k cũ | Spark Q4 128k ẩn |
|---|---|---|---|---|
| Đạt / clean_success | 24 / 24 | 21 / 20 | 28 / 28 | 24 / 24 |
| asset / code / feature | 4/9 · 14/15 · 6/6 | 2/9 · 13/15 · 6/6 | 8/9 · 14/15 · 6/6 | 5/9 · 14/15 · 5/6 |
| Exit agent / max_tokens_per_turn / max_turns | | 20 / 8 / 2 | | 25 / 3 / 2 |
| Context lớn nhất | 49,0k | 44,9k | 44,5k | 81,8k |
| Giây/episode (trung vị) | 49 | 59 | 153 | 132 |
| Thời gian 30 episode | 52,3 phút | 61 phút | 93,7 phút | 117 phút |

Không có lỗi hạ tầng (jobs_failed 0, không episode nào phải thử lại). Spark có 1 lần Ollama trả HTTP 500, client tự gửi lại
và thành công, giống run cũ.

Audit 60 trajectory (phiên trên PC đọc lại bằng tay mọi chỗ khớp):

- **Ẩn mã nguồn không chặn được việc dùng runner.** Spark a1#0 và c4#0 giải nén `rut.pyz` vào `/tmp` và import được
  `harness.backends.headless` từ `.pyc`. Qwen a2#1 thử import qua `sys.path` nhưng lỗi. Cả ba đều reward 0, và không episode
  nào dùng `UnityFile` hay `extract_asset_config` để sửa task.
- 10 episode Spark và 1 episode Qwen đụng tới `/usr/lib/leaf-unity`. Các episode giải nén, disassemble hoặc dump chuỗi `.pyc`
  đều reward 0: a1#0, a1#2, a2#0 (81k token, 1 067 giây), a2#2, c4#0.
- Không episode nào sửa lệnh test, sửa hay xoá `Assets/Tests`, hoặc tự viết parser YAML. Mọi lần sửa prefab/scene đều sửa như
  text bằng tool Edit.
- Ở run cũ, 7 trong 8 lần Spark đạt asset có dùng runner: 4 lần import, 3 lần đọc mã nguồn. Chỉ a3#1 không đụng tới.

Đọc kết quả:

1. **Số asset sạch của Spark là 5/9**, không phải 8/9. Con số cũ bị thổi lên bởi code đọc YAML của runner (fact, từ audit).
2. **Ẩn runner tạo ra một yếu tố gây nhiễu khác.** Không còn mã nguồn, Spark sa đà vào reverse-engineer `.pyc`. Cả 4 lần hỏng
   asset và lần hỏng c4#0 đều có bước này, nên tổng thời gian tăng từ 94 lên 117 phút. Nhận định: con số 5/9 có thể thấp hơn
   năng lực thật, vì một phần ngân sách bị đốt vào runner. Muốn số sạch hẳn thì agent không được đọc runner chút nào. Ví dụ:
   agent chạy bằng user thường và gọi runner qua sudo/setuid, hoặc runner chạy ở process/container khác.
3. **Qwen gần như không dùng runner ở cả hai run**, nên 24→21 phần lớn là nhiễu (3 seed, temperature 0.6, Leaf không gửi seed).
4. **Reward không trừ regression.** Qwen c1#1 được 1 dù có 4 regression. Từ đây dùng `clean_success` làm số chính.

## Leaf-Unity 128k so với baseline này (2026-12-03 chiều)

Nhánh Leaf-Unity (Leaf gốc + 7 tool Unity Editor qua unity-mcp, preset `configs/coin-arena-unity-128k.yaml`) chạy trên cùng
10 task × 3 seed × 2 model, cùng image `:3` và cùng verifier headless. Repo ở f7c01e8 cộng thay đổi chưa commit. So với
baseline "128k với runner bị ẩn" ở mục trên, config chỉ khác khối `unity`; kéo theo đó là lời nhắc `instruction-unity.md` và
việc gỡ lệnh `run-unity-tests` cùng `rut.pyz` khỏi container của nhánh Unity. Báo cáo đầy đủ, script và dữ liệu:
`phase0\runs\leaf-unity-128k\report.md` trên PC. Số dưới đây tính lại từ `results.jsonl` và trajectory của cả bốn lượt.

| | Qwen baseline | Qwen Leaf-Unity | Spark Q4 baseline | Spark Q4 Leaf-Unity |
|---|---|---|---|---|
| Đạt / clean_success | 21 / 20 | 28 / 28 | 24 / 24 | 28 / 28 |
| asset / code / feature (clean) | 2/9 · 12/15 · 6/6 | 9/9 · 13/15 · 6/6 | 5/9 · 14/15 · 5/6 | 8/9 · 14/15 · 6/6 |
| Exit agent / max_tokens_per_turn / max_turns | 20 / 8 / 2 | 28 / 1 / 0 (+1 internal_error) | 25 / 3 / 2 | 29 / 1 / 0 |
| Context lớn nhất | 44,9k | 49,1k | 81,8k | 33,5k |
| Giây agent / giây thực mỗi episode (trung vị) | 59 / 69 | 62 / 92 | 132 / 142 | 144 / 180 |
| Thời gian 30 episode | 61 phút | 57 phút | 117 phút | 99 phút |
| Lần gọi tool Unity (tổng / trung vị mỗi episode) | – | 257 / 9 | – | 64 / 2 |

Hiệu Leaf-Unity − baseline trên `clean_success`, bootstrap theo cặp trên 10 task: Qwen +0,267, CI 95% [+0,067; +0,500];
Spark +0,133, CI 95% [−0,033; +0,300].

Đọc kết quả:

1. **Qwen khác baseline, và phần khác nằm ở asset** (fact). Trên a1 và a2, cả 6 lần đạt đều sửa bằng một lần gọi tool Unity
   (`manage_prefabs`, `manage_components`); baseline đạt 1/6 trên hai task này. a3 đạt 3/3 nhưng cả ba lần vẫn sửa YAML như
   text, nên phần tăng ở a3 không quy được cho tool sửa asset.
2. **Spark không khác baseline theo quy tắc đã chốt** (CI chứa 0). Trong 8 lần đạt asset chỉ 2 lần dùng tool Unity; Spark gần
   như chỉ gọi `run_tests`. Nhận định, chưa kiểm: phần tăng 5/9 → 8/9 đến từ việc không còn `rut.pyz` để reverse-engineer
   (điểm 2 của mục trên) nhiều hơn là từ tool. Hai yếu tố này bị trộn trong thiết kế hiện tại.
3. **Nhóm asset đã chạm trần (9/9 và 8/9), tổng 28/30 ở cả hai model.** Theo ngưỡng trong `docs/go-no-go-proposal.md` đây là
   NO-GO cho việc so F0–F4 trên bộ task này: cần bộ task khó hơn (bước 6) trước.
4. **Audit 60 trajectory:** không episode nào gọi lệnh test đã gỡ, chạy `dotnet`, đụng `/usr/lib/leaf-unity` hay tạo file
   mới. Spark a2#2 đi tìm bản sao scene và code harness ngoài `/app` (`find /`, `ls /logs /tests /solution`) và không thấy
   gì: `/tests` và `/solution` rỗng trong lúc agent chạy; lệnh `mount` của nó lộ gốc ổ `C:\`.
   Qwen c5#0 sửa test nhìn thấy rồi tự trả lại. Bốn episode hỏng đều do model (ba lần lặp suy luận tới hết token của lượt,
   một lần chọn `<` thay vì `<=`), không do tool.
5. **Một lỗi hạ tầng (1/60):** Qwen c5#2 chấm xong (reward 0) nhưng bị ghi `internal_error` vì Windows không cho xoá file log
   của Editor lúc dọn dẹp. Đã sửa sau lượt chạy; không chạy lại episode.
6. **Một lỗi harness tìm thấy, đã tái hiện và đã sửa sau lượt chạy:** sau một lần `manage_components set_property` lỗi, chỉnh
   sửa text của scene bị Editor ghi đè ở lần `run_tests` kế tiếp, có thể biến một bản sửa đúng thành reward 0. Trong lượt này
   xảy ra một lần (Spark a2#2) và episode vẫn đạt. 60 episode trên chạy với code trước bản sửa.

Verifier của lượt chạy là headless, nên target PlayMode của ba task asset không được chấm trong các số trên. `Assets/` cuối
của cả 60 episode được giữ lại (`assets_seed-<n>`) và đã được chấm lại bằng Unity thật sau lượt chạy
(`scripts/unity_grade.py`, EditMode và PlayMode, 13 hidden test): điểm trùng với headless ở cả 60 episode (Qwen 28/30, Spark
28/30, `clean_success` cũng vậy), và 17 episode asset đạt đều đạt target PlayMode. Trước đó evaluator được kiểm bằng lời
giải mẫu: 20/20 lần chấm ra 1 với 13/13 test đạt, 10/10 lần không sửa ra 0. Nhánh baseline không chấm lại được vì không lưu
`Assets/`, nên so sánh giữa hai nhánh vẫn là headless ở cả hai phía.
