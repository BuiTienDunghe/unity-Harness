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
