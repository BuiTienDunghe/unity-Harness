# Ngưỡng GO/NO-GO (đã chốt 2026-12-03)

Trạng thái: **đã chốt** ngày 2026-12-03, 14:26 (UTC+7). Chủ dự án giao Claude chốt; con số nào chủ dự án muốn đổi thì
đổi ở đây, kèm ngày và lý do, trước khi nhìn kết quả mà ngưỡng đó áp vào. Các con số dưới đây là ngưỡng để quyết định,
không phải kết quả đo. Tên file giữ nguyên vì `PLAN.md` trỏ tới nó.

Những gì đã biết lúc chốt, để người đọc tự đánh giá mức độ "chốt trước":

- Đã biết: pilot headless cũ (F2 93%, F4 90%); baseline Leaf gốc trên coin-arena (128k, runner ẩn: Qwen `clean_success`
  20/30, Spark 24/30; asset 2/9 và 5/9); một episode Leaf-Unity với Qwen trên task a1 (đạt).
- Chưa biết: mọi kết quả của lượt chạy so sánh Leaf-Unity 128k (60 episode, bắt đầu cùng ngày). Lúc chốt, thư mục
  `phase0\runs\leaf-unity-128k` mới chỉ có log kiểm verifier, chưa có episode nào.

Vì vậy ngưỡng trần được chọn khi đã biết baseline nằm đúng ở 80%. Nó chỉ thật sự "chốt trước" đối với nhánh Leaf-Unity và
các thí nghiệm sau đó.

Số chính ở mọi tiêu chí về thành công là `clean_success` (test mục tiêu đạt và không có regression), không phải `reward`.

Có hai cổng. Cổng 1 quyết định có được chuyển từ Leaf-Local sang Leaf-Unity (bước 2) hay chưa. Cổng 2 là bộ tiêu chí
pilot trong kế hoạch nghiên cứu, áp lên các lần chạy trên Unity thật.

## Cổng 1: Leaf-Local đủ tin để làm nền — đã qua

Cổng này chỉ hỏi hạ tầng có đáng tin không, không hỏi model giỏi đến đâu.

| Tiêu chí | Ngưỡng | Hiện trạng |
|---|---|---|
| Verifier đúng với lời giải mẫu | Lời giải mẫu ra 1, code gốc ra 0, trên mọi task dùng | Đạt trên 3 task S3 (2 task requests bị loại vì lỗi task) |
| Lỗi hạ tầng | 0 episode lỗi hạ tầng trên S1–S3 | Đạt (S1 6/6, S2 12/12 với hai tag -fn, S3 6/6 episode không lỗi hạ tầng) |
| Đếm token context | Đếm bằng tokenizer thật của từng model, ghi trong `summary.json` | Đạt (Phase 0d) |
| Baseline giữ nguyên | `git diff upstream-main -- frognano/harness/leaf/agent.py` rỗng | Đạt (kiểm lại 2026-12-03 sau khi thêm Leaf-Unity) |

Vì sao không đòi resolve rate ở cổng này: S2 chạm trần (6/6) và S3 chỉ có 3 task × 1 seed, nên con số không mang
thông tin so sánh. Đòi một resolve rate ở đây là đặt ngưỡng trên nhiễu.

## Cổng 2: pilot trên Unity

"Điều kiện tốt nhất" là cặp (model, điều kiện) có `clean_success` cao nhất trong lần chạy đang xét.

| Tiêu chí | GO khi | Nếu NO-GO | Vì sao chọn mức này |
|---|---|---|---|
| Điểm sàn | Trên task dễ, điều kiện tốt nhất đạt ≥ 20% và cận dưới CI 95% > 0 | Hạ độ khó task trước khi làm tiếp | Cận dưới > 0 mới chứng tỏ "khác 0 rõ rệt" như kế hoạch viết. 20% là nhận định: thấp hơn mức đó thì đa số task ra 0 ở mọi điều kiện, so sánh theo cặp gần như không còn cặp nào khác nhau |
| Trần | Điều kiện tốt nhất ≤ 80% trên toàn bộ task **và** ≤ 80% trên nhóm task asset | Làm task khó hơn (bước 6) trước khi so F0–F4 trên bộ task đó | Gần trần thì chênh lệch F4 − F3 bị nén về 0 và H1/H2 không kiểm được. H1/H2 nói về lỗi asset, nên trần phải đo riêng trên nhóm asset, không chỉ trên tổng |
| Thời gian | Thông lượng: tổng thời gian thực của lượt chạy, kể cả phần chấm Unity, chia số episode ≤ 300 giây (đổi ngày 2026-12-07, xem mục "Ngân sách thời gian") | Thu hẹp tập task hoặc bỏ bớt model; bỏ hướng C | Ngân sách 150 giờ PC cho thí nghiệm chính, xem mục dưới |
| Nguyên nhân thất bại | Thất bại do harness chiếm ≤ 30% số episode thất bại | Sửa harness nền trước khi làm hướng A | Nếu phần lớn thất bại là do harness, so sánh F0–F4 đo harness chứ không đo dạng phản hồi |
| Verifier | Bắt 100% mutant tập dev, chấp nhận 100% lời giải mẫu và lời giải đúng thay thế | Sửa verifier trước khi dùng làm tín hiệu | Tập kiểm chứng nhỏ (cỡ 10 mutant, 5 lời giải thay thế), nên một lỗi đã là tín hiệu thật |
| Lỗi hạ tầng | ≤ 5% episode kết thúc vì lỗi hạ tầng | Sửa runner trước khi chạy hàng loạt | Lỗi hạ tầng bị chấm 0 sẽ trộn vào tỉ lệ thành công của mọi điều kiện |
| Quyền dùng model lớn | Giảng viên đồng ý cho dùng offline | Bỏ hướng C | Giữ nguyên kế hoạch. Đây là việc của giảng viên, không chốt ở đây được |

### Cách đo từng tiêu chí

- **Task dễ:** các task có `difficulty: easy` trong `tests/expected.json`.
- **CI 95%:** bootstrap theo task (lấy mẫu lại 10 task, 10 000 lần), mỗi task dùng tỉ lệ `clean_success` trên các seed của nó.
- **Trần với số episode hiện tại:** 10 task × 3 seed thì 80% là 24/30; nhóm asset 9 episode thì GO khi ≤ 7/9, NO-GO khi 8/9 hoặc 9/9.
- **Thông lượng (từ 2026-12-07):** `sec_per_episode` trong `summary.json`, tức thời gian thực từ lúc lượt chạy bắt đầu
  tới khi chấm xong mọi episode (kể cả phần chấm Unity sau lượt chạy) chia số episode đã chạy. Lượt chạy phải dùng đúng
  cấu hình của thí nghiệm chính (`configs/redrunner-unity-128k.yaml`).
- **Thời gian thực một episode:** vẫn ghi để theo dõi, không còn là ngưỡng. Gồm cả khởi động Editor và verifier:
  `timings.total_sec` của từng dòng trong `results.jsonl`, median ở `episode_sec_median` trong `summary.json`. Mỗi
  dòng còn tách từng chặng: `setup_sec` (container), `editor_sec`, `agent_sec` (trong đó `llm_sec` và `queue_wait_sec`
  là thời gian chờ tới lượt dùng model), `grade_sec`, `teardown_sec`.
- **Thất bại do harness:** một episode thất bại được tính vào đây nếu rơi vào ít nhất một loại sau.
  - Lặp vòng: hết lượt (`max_turns`) mà trong 10 lượt cuối không có lần sửa file hay sửa asset nào thành công.
  - Bịa API hoặc tool: lần chạy test cuối cùng dừng ở lỗi biên dịch do gọi thành viên không tồn tại, hoặc ≥ 3 lần gọi tool không có.
  - Làm hỏng asset: `corrupted_assets` trong kết quả chấm khác rỗng.
- **Lỗi hạ tầng:** episode có `status` khác `completed`, hoặc phải chạy lại (`attempt` > 1) vì Unity crash, Editor hoặc
  bridge không lên, MCP mất kết nối, Docker lỗi. Model hết context hay hết lượt không phải lỗi hạ tầng.

### Đọc chênh lệch giữa các nhánh

Với 3 seed ở temperature 0.6, chênh 1–2 episode trên một task là nhiễu và không được
diễn giải. Hai nhánh chỉ được coi là khác nhau khi CI 95% của hiệu (bootstrap theo cặp, cùng cách lấy mẫu như trên) không
chứa 0. Kết quả không khác nhau vẫn được báo cáo như một kết quả.

### Ngân sách thời gian

Thí nghiệm đầy đủ theo PLAN.md: 5 điều kiện × 4 model × số task × 3 seed. Với 30 task là 1 800 episode.

| Giờ PC cho thí nghiệm chính | Median tối đa mỗi episode |
|---|---|
| 50 giờ | 100 s |
| 100 giờ | 200 s |
| **150 giờ (đã chốt)** | **300 s** |
| 300 giờ | 600 s |

Vì sao 150 giờ: PC là máy dùng chung với việc khác, nên 150 giờ tương đương khoảng hai tuần chạy đêm. Số đo hiện có nằm
dưới ngưỡng 300 giây: baseline 128k mất 61 phút (Qwen) và 117 phút (Spark) cho 30 episode, tức khoảng 2 và 4 phút mỗi
episode; episode Leaf-Unity duy nhất đã chạy mất 130 giây. Chấm lại bằng Unity batchmode thêm khoảng 10,5 giây.
Đây là con số chủ dự án nên xem lại trước tiên, vì nó là thời gian máy của chủ dự án.

Nếu vượt ngưỡng, hai cách thu hẹp ít tốn nhất là bỏ bớt một model (Qwen3.5-2B) hoặc chạy F0/F1 trên tập con.

**Đổi ngưỡng ngày 2026-12-07 (trước P5, trước khi có số liệu RedRunner nào được dùng để quyết định).** Ngưỡng cũ là median
thời gian thực một episode ≤ 300 giây, suy ra từ 150 giờ với giả định chạy nối tiếp. Ràng buộc thật là tổng giờ máy.
Demo RedRunner ngày 2026-12-06 (một episode Qwen3.5-4B) mất 707 giây: mở Editor 129 giây, agent 367 giây cho 50 lượt,
phần còn lại là dừng Editor và chấm. Trong lúc Unity mở, biên dịch, chạy test PlayMode hay chấm, GPU không làm gì, nên
chạy 2 episode cùng lúc (mỗi lúc chỉ một request tới model) tăng thông lượng mà không đổi kết quả của từng episode. Khi
chạy song song, mỗi episode lại chậm hơn vì phải chờ tới lượt dùng model, nên ngưỡng tính theo từng episode sẽ phạt
đúng cách làm giúp tiết kiệm giờ máy. Ngưỡng mới vì vậy đo thông lượng: tổng thời gian thực, kể cả phần chấm, chia số
episode ≤ 300 giây, tương đương ≤ 150 giờ cho 1 800 episode. Thời gian chờ tới lượt dùng model không tính vào giới hạn
thời gian của episode (`max_total_time_sec`), để chạy song song không làm đổi episode nào bị dừng vì hết giờ. Từ cùng
ngày harness gửi seed sampling cho model (seed của lượt chạy cộng số thứ tự seed, giống nhau ở mọi điều kiện). Sampling
trên GPU không tái lập từng bit, nên seed chỉ giúp các điều kiện khởi đầu giống nhau, không làm lần chạy lại y hệt.

Lần thử chạy 2 episode cùng lúc đầu tiên (2026-12-07, `phase0/runs/parallel-2026-12-07`) hỏng: hai Editor cùng mở bridge
ở cổng 6400 và tool của episode này chạy test trên project của episode kia. Lượt đó đã dừng, không số liệu nào được
dùng. Sau khi mỗi Editor có cổng và thư mục status riêng, và session kiểm MCP server nói chuyện đúng project của mình,
cặp task đó chạy lại với 2 worker không còn lẫn (`phase0/runs/parallel3-2026-12-07`): 268,8 giây mỗi episode, kể cả
phần chấm Unity chạy song song.

## Đã chốt gì so với bản đề xuất

1. Ngưỡng sàn 20%, ngưỡng trần 80%: giữ như đề xuất; trần đo thêm riêng trên nhóm asset.
2. Ngân sách 150 giờ PC. Ban đầu tính thành median ≤ 300 giây mỗi episode; từ 2026-12-07 là thông lượng ≤ 300 giây mỗi
   episode, đo trên lượt chạy có cấu hình của thí nghiệm chính.
3. Thất bại do harness ≤ 30% số episode thất bại, với định nghĩa đo được ở trên.
4. Thêm cả hai tiêu chí mới (trần, lỗi hạ tầng ≤ 5%).
5. Còn mở: quyền dùng model lớn, chờ giảng viên.

Ba ngưỡng mà harness pilot cũ đọc được đã chép vào `legacy/unity-harness-pilot/configs/pilot.yaml` (mục `gonogo`).
`pilot-headless.yaml` để nguyên `null`, vì lần chạy headless đó đã xong trước khi có ngưỡng.
