# P5: pilot Leaf-Unity trên 12 task dev RedRunner (PC và Colab, 2026-12-07 đến 2026-12-08)

Mục đích: áp cổng 2 của [docs/go-no-go-proposal.md](../go-no-go-proposal.md) lên bộ task RedRunner trước khi làm F0–F4
(bước 7 của `PLAN.md`). Phản hồi của P5 là output hiện tại của `run_tests`, tức mốc trước F0–F4 (gần F2).

Cấu hình: `configs/redrunner-unity-128k.yaml` đúng như thí nghiệm chính: 12 task dev × 3 seed (seed lượt chạy 42),
2 episode cùng lúc với mỗi lúc 1 request tới model, chấm Unity 2 worker, `max_steps` 50, `max_tokens_per_turn` 8 192,
`max_context_tokens` 122 880, giới hạn thời gian agent 1 800 giây (không tính thời gian chờ tới lượt dùng model).
Hai model, cùng lượng tử hoá GGUF Q4_K_M và cùng tham số sampling (temperature 0,6, top_p 0,95, top_k 20, min_p 0,
presence 0, repeat 1, ngữ cảnh 131 072): `qwen3.5-4b-128k-fn` (Qwen3.5-4B) và `spark-x2.6-4b-xht-q4-128k-fn`
(Spark-X2.6-4B). Thinking để mặc định (bật) ở cả hai, harness không gửi `reasoning_effort`. FrogNano-4B không chạy
trong P5, theo quyết định của chủ dự án.

Số liệu gốc trên PC: `C:\Users\dungbt06\unity-harness\phase0\runs\p5-2026-12-07` (`analysis.json` của từng model, sinh
bằng `analyze_p5.py` trong cùng thư mục; nhật ký dừng và chạy tiếp trong `PAUSES.md`). Code của lượt chạy: Qwen là
commit f0c91a7 cộng `code-diff.patch` (phần cách ly cổng, sau đó commit thành c6e6649 đến 1c57209); Spark lần 1 là
commit 1c57209, các lần 2–5 là 1c57209 cộng `code-diff-spark-part2.patch` đến `code-diff-spark-part5.patch`.

## Kết quả theo cổng 2

"Điều kiện tốt nhất" là Qwen3.5-4B (14/36). Cột Spark để tham khảo.

| Tiêu chí | Ngưỡng GO | Qwen3.5-4B | Spark-X2.6-4B | Kết luận |
|---|---|---|---|---|
| Sàn: task dễ (4 task, 12 episode) | ≥ 20% và cận dưới CI 95% > 0 | 83,3% (10/12), CI [0,50; 1,00] | 33,3% (4/12), CI [0,08; 0,58] | GO |
| Trần: toàn bộ | ≤ 80% | 38,9% (14/36) | 33,3% (12/36) | GO |
| Trần: nhóm asset | ≤ 80% | 22,2% (4/18) | 22,2% (4/18) | GO |
| Thất bại do harness | ≤ 30% số episode thất bại | 13,6% (3/22, cả 3 là lặp vòng) | 4,2% (1/24, lặp vòng) | GO |
| Lỗi hạ tầng | ≤ 5% episode | 2,8% (1/36) | 0% | GO |
| Thông lượng | ≤ 300 giây mỗi episode | 346,7 s (3,47 giờ cho 36 episode) | 891,6 s (8,92 giờ, trộn PC và Colab) | **NO-GO** |
| Verifier | 100% mutant tập dev, 100% lời giải đúng thay thế | chưa đo trong P5 (bước 10) | | còn mở |
| Quyền dùng model lớn | giảng viên đồng ý | chưa có | | còn mở |

Tham chiếu: nhóm code đạt 55,6% (10/18) với Qwen và 44,4% (8/18) với Spark, tức cao hơn nhóm asset 2–2,5 lần. Không
episode nào sửa test (`tests_write_blocked` 0, `tests_changed` 0), bịa API hay làm hỏng asset. Episode lỗi hạ tầng duy
nhất (Qwen, `a3-jump-override` seed 0) là HTTP 500 của Ollama khi model viết lời gọi tool sai cú pháp ("XML syntax
error ... element `<function>` closed by `</parameter>`"); theo định nghĩa đo (`attempt` > 1) nó được tính là lỗi hạ
tầng, dù nguyên nhân nằm ở output của model.

Kết luận: GO về độ khó của bộ task và chất lượng harness, NO-GO về thời gian. Theo bảng cổng 2, hệ quả của NO-GO thời
gian là thu hẹp tập task hoặc bỏ bớt model, và bỏ hướng C. Chọn cách thu hẹp nào là việc của nhóm (mục cuối).

## Theo task

| Task | Loại | Độ khó | Qwen | Spark |
|---|---|---|---|---|
| a2-chest-narrow | asset | medium | 0/3 | 3/3 |
| a2-generate-range | asset | medium | 0/3 | 0/3 |
| a2-jump-prefab | asset | easy | 1/3 | 0/3 |
| a3-jump-override | asset | medium | 1/3 | 0/3 |
| a3-max-override | asset | medium | 1/3 | 0/3 |
| a3-run-override | asset | medium | 1/3 | 1/3 |
| c1-air-jump | code | easy | 3/3 | 1/3 |
| c1-no-jump | code | easy | 3/3 | 2/3 |
| c1-spike-normal | code | medium | 0/3 | 0/3 |
| c2-chest-range | code | medium | 0/3 | 2/3 |
| c2-fall-threshold | code | easy | 3/3 | 1/3 |
| c2-generate-range | code | medium | 1/3 | 2/3 |

- Cặp cùng triệu chứng `generate-range`: bản asset 0/3 ở cả hai model, bản code 1/3 và 2/3.
- Hai model mạnh ở những task khác nhau: Spark 3/3 ở `a2-chest-narrow` và 2/3 ở `c2-chest-range` (Qwen 0/3 cả hai),
  Qwen 3/3 ở ba task code dễ.
- Evaluator bắt 2 regression (reward 1 nhưng không sạch): Qwen `a2-chest-narrow` seed 1, Spark `c1-air-jump` seed 2.
- Với 3 seed, chênh 1–2 episode trên một task là nhiễu; bảng này không đủ để nói model nào giỏi task nào.

## Vì sao thất bại: model nghĩ hết token của một lượt

| | Qwen3.5-4B | Spark-X2.6-4B |
|---|---|---|
| Kết thúc: agent / max_tokens_per_turn / max_turns / max_time | 13 / 17 / 6 / 0 | 13 / 20 / 1 / 2 |
| Thất bại vì một lượt nghĩ hết 8 192 token, không chữ, không tool | 16/22 | 20/24 |
| Lượt bị cắt nằm ở bước (median trên mọi lượt bị cắt: 17 và 20) | 39 | 26,5 |
| Phần nghĩ của lượt bị cắt (median trên 17 và 20 lượt, ký tự) | khoảng 31 000 | khoảng 27 000 |
| Phần nghĩ mỗi bước, mọi bước (median / trung bình, ký tự) | 164 / 1 304 | 581 / 3 148 |
| Thời gian model của các episode bị cắt, so với tổng | 66,0% (5 623/8 514 s) | 58,6% (16 309/27 818 s) |
| `llm_sec` median: episode đạt / trượt | 92,8 / 280,3 s | 474,0 / 810,8 s |
| Gọi tool Unity mỗi episode (median) | 12 | 2 |
| Episode không chạy `run_tests` lần nào | 0 | 8 |

- **Lỗi chủ đạo là một lượt nghĩ không dứt.** Lượt đó dùng hết `max_tokens_per_turn`, trả về chữ rỗng và không gọi tool,
  và vòng lặp của Leaf kết thúc cả episode. Thường lúc đó test của task vẫn còn trượt (lần `run_tests` cuối báo 13/14),
  tức model đang giữa chừng chứ không phải đã xong. Ca bị cắt thứ 17 của Qwen (`c2-fall-threshold` seed 2) khác hẳn: model
  đã sửa xong và đạt, rồi lặp đi lặp lại câu trả lời cuối trong phần chữ.
- **Spark nghĩ dài hơn khoảng 3,5 lần mỗi bước** và bị cắt sớm hơn, ít dùng tool Unity hơn hẳn; 8 episode Spark không
  chạy test lần nào. Đây là đặc điểm của model, đo trên cùng harness, không phải lỗi hạ tầng.
- **Các episode bị cắt tốn phần lớn thời gian model** (66% và 58,6%), nên lỗi này vừa làm trượt vừa làm chậm. Một lượt
  sinh liền 8 192 token cũng giữ GPU tải đầy nhiều phút. Cơ chế giữ nhiệt chỉ xét trước mỗi request nên không chặn được
  nhiệt tăng giữa một lượt như thế (GPU PC lên 78–81 °C ở hai lần chạy Spark bị hủy).
- Bịa API và làm hỏng asset đều 0. Thất bại do harness theo định nghĩa của cổng 2 chỉ còn lặp vòng (3 và 1 episode).

## Thời gian

| | Qwen3.5-4B | Spark-X2.6-4B |
|---|---|---|
| Mở Editor (median) | 47,8 s | 46,2 s |
| Agent (median), trong đó model / chờ tới lượt | 459,9 s; 243,5 / 92,0 s | 1 390,0 s; 662,2 / 456,9 s |
| Chấm Unity (median) | 81,5 s | 74,6 s |
| Một episode từ đầu tới cuối (median) | 618,9 s | 1 575,0 s |
| Thông lượng (tổng thời gian thực / 36) | 346,7 s | 891,6 s |

Phần Unity (mở Editor, chấm) đã nhỏ và ổn định; thời gian còn lại gần như là thời gian model.

**Số của Spark không so trực tiếp được với Qwen.** 9 episode đầu chạy trên GPU của PC, 27 episode sau chạy trên Colab
(Tesla T4) qua ngrok, sau khi GPU PC lên 78–81 °C (mục dưới). Cùng file GGUF (sha256 91cb2811…), cùng Ollama 0.40.19,
cùng tham số (`scripts/check_model_endpoint.py` báo khớp), nên Colab không đổi model. Nhưng:

- Thông lượng tách theo phần cứng: khoảng 527 s mỗi episode trên PC (9 episode) và 974 s trên Colab (27 episode). Hai
  nhóm là các task khác nhau (9 episode PC là `a2-jump-prefab`, `a3-run-override`, `c1-no-jump`), nên chênh lệch này
  lẫn cả độ khó của task, không phải số đo tốc độ phần cứng.
- Giới hạn thời gian của agent tính bằng thời gian thực, nên máy chậm hơn thì cũng ít lượt hơn. Cả 2 episode Spark dừng
  vì hết giờ (`a2-generate-range` seed 0, `a3-jump-override` seed 0) đều chạy trên Colab. Ảnh hưởng tới điểm ở P5 nhỏ
  (2/36), nhưng nếu chạy một model trên phần cứng khác trong thí nghiệm chính thì phải tính tới.
- Chi phí so giữa các model nên đo bằng token, số lượt và số lần gọi tool; số giây chỉ so giữa các nhánh chạy cùng phần
  cứng.

## Các lần chạy

| Model | Lần | Thời gian | Phần cứng | Episode xong | Thời gian thực | Ghi chú |
|---|---|---|---|---|---|---|
| Qwen | 1 | 12-07 05:59–06:46 | PC | 9 | 2 798 s | dừng theo yêu cầu |
| Qwen | 2 | 12-07 06:54–09:36 | PC | 27 | 9 682 s | chạy tiếp, cùng code |
| Spark | 1 | 12-07 09:36–10:55 | PC | 9 | 4 744 s | dừng theo yêu cầu |
| Spark | 2 | 12-07 19:33–19:40 | PC | 0 | 409 s | thêm giữ nhiệt 72/62 °C và nghỉ theo lịch; hủy vì GPU 78 °C |
| Spark | 3 | 12-07 19:43–19:54 | PC | 0 | 650 s | bỏ nghỉ theo lịch; hủy vì GPU 80–81 °C |
| Spark | 4 | 12-07 23:15 – 12-08 04:22 | Colab T4 | 19 | 18 433 s | từ 04:22 bị giữ vì GPU PC nóng do một job fine-tune ngoài dự án, dừng lúc 04:30 |
| Spark | 5 | 12-08 04:31–06:43 | Colab T4 | 8 | 7 860 s | tắt giữ nhiệt (model không dùng GPU PC) |

Thông lượng tính trên tổng thời gian của mọi lần, kể cả hai lần bị hủy (1 059 s) và phần episode đang dở lúc dừng (mỗi
lần dừng có 2 episode bị bỏ và chạy lại từ đầu). Thời gian của lần bị dừng lấy từ dòng log đầu đến dòng log cuối, nên
không tính quãng từ dòng log cuối tới lúc dừng (Qwen lần 1 khoảng 2 phút, Spark lần 4 khoảng 8 phút bị giữ nhiệt); lần
cuối lấy từ `summary.json`. Bỏ hai lần bị hủy thì Spark còn 862,1 s mỗi episode. Code thay đổi giữa các lần của Spark
chỉ ở phần giữ nhiệt và nghỉ (không đổi request gửi tới model); các bản khác biệt lưu trong thư mục lượt chạy.

## Sau P5: cứu lượt bị cắt (chưa dùng trong P5)

Ngày 2026-12-08 harness có thêm tuỳ chọn `model.retry_thinking_cutoff` (mặc định tắt, nên P5 vẫn là mốc; bật bằng
`FROGNANO_RETRY_THINKING_CUTOFF=true`). Một lượt dùng hết `max_tokens_per_turn` mà không có chữ và không gọi tool được
hỏi lại một lần với thinking tắt (`reasoning_effort: "none"`; trên Ollama 0.40.19 `think: false` bị bỏ qua ở `/v1`).
Phần nghĩ bị cắt không đưa vào lịch sử; mỗi lần cứu ghi ở `leaf_extension.thinking_cutoffs` của trajectory. Vòng lặp
Leaf và 7 tool không đổi. Điều kiện này khớp 16/17 lượt bị cắt của Qwen (trừ ca lặp câu trả lời cuối) và 20/20 của Spark.

Kiểm trên 6 thời điểm bị cắt của P5, chạy lại trên GPU PC cùng seed:

- 1 lần bị cắt lại (Qwen, `c2-generate-range` seed 2: 8 192 token, 31 251 ký tự nghĩ); hỏi lại với thinking tắt cho một
  lời gọi tool hợp lý (đọc `Block.cs`).
- 5 thời điểm còn lại đều không bị cắt khi hỏi lại. Tính riêng 5 thời điểm chạy lại đúng phần cứng ban đầu (3 của Qwen,
  2 của Spark từ lần 1), chỉ 1 bị cắt lại; thời điểm còn lại của Spark (`c1-air-jump` seed 0) gốc chạy trên Colab. Đây
  mới là dấu hiệu (n = 5) rằng việc bị cắt phụ thuộc nhiều vào may rủi của từng lượt: episode đã được cứu vẫn có thể bị
  cắt ở lượt sau, và có thể chỉ hỏi lại (thinking vẫn bật) cũng cứu được.
- 3 thời điểm của Spark hỏi thẳng với thinking tắt: cả 3 cho lời gọi tool hợp lý trong 12–26 giây.

Dự đoán, chưa đo: tỉ lệ đạt có thể tăng, nhưng thông lượng nhiều khả năng **tệ hơn**, vì episode trước đây dừng sớm nay
chạy tiếp (kết thúc chuyển sang `max_turns` hoặc `max_time`). Đây không phải cách sửa thông lượng.

## Việc cần nhóm quyết định

1. **Bỏ hướng C**, theo hệ quả của NO-GO thời gian (hướng C vốn còn chờ giảng viên).
2. **Cách thu hẹp.** Ước theo thông lượng của P5 (450 episode mỗi model trong 1 800 episode): Qwen3.5-4B khoảng 43 giờ
   trên PC; Spark khoảng 66 giờ trên PC (chỉ từ 9 episode, 3 task) hoặc 122 giờ trên Colab T4; FrogNano-4B và
   Qwen3.5-2B chưa đo. Hai cách `docs/go-no-go-proposal.md` gợi ý là bỏ Qwen3.5-2B hoặc chạy F0/F1 trên tập con. Lưu ý:
   H0 so F2 với F1, nên chạy F1 trên tập con làm yếu đúng phép so của H0; nếu thu hẹp theo điều kiện thì nên thu hẹp F0.
3. **Thí nghiệm chính có bật `retry_thinking_cutoff` không.** Đây là lựa chọn về harness, phải chốt trước F0–F4 và áp
   giống nhau cho mọi điều kiện và mọi model. Muốn chốt bằng số liệu thì cần một lượt so có/không trên 12 task dev, cùng
   phần cứng; Qwen dùng lại P5 làm nhánh không bật được, Spark cần chạy lại nhánh không bật trên cùng máy.
4. **Phần cứng cho Spark.** Chạy trên Colab giữ GPU PC mát và không chiếm giờ PC, nhưng giới hạn thời gian của agent nên
   đổi sang số lượt hoặc số token (hoặc nới riêng cho phần cứng chậm), và không so số giây giữa hai máy.
5. **Nhiệt GPU PC.** Giữ nhiệt trước request không chặn được lượt dài. Giới hạn công suất GPU là thiết lập hệ thống, do
   chủ dự án quyết định; nếu dùng thì mọi nhánh phải chạy cùng mức, vì nó đổi tốc độ sinh token.
