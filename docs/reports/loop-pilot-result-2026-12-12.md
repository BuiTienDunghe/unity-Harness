# Loop pilot: kết quả và phân tích (2026-12-12)

So nhánh `baseline` (vòng lặp P5) với nhánh `cap_p95` (trần nghĩ P95 theo pha, dừng rồi chốt, phát hiện vòng lặp), ở F2,
12 task dev × 3 seed × 2 model. Tổng 144 episode chạy trên Colab L4, 0 lỗi hạ tầng, code harness ở commit `d5bddb2`.

- Kế hoạch và quy tắc chốt trước khi chạy: `PLAN.md` mục 10c, `docs/reports/loop-pilot-prerun-2026-12-10.md`.
- Số liệu ở `C:\Users\dungbt06\unity-harness\phase0\runs\loop-pilot-dev\`:
  - `loop-pilot.md`: báo cáo theo quy tắc;
  - `pilot_analysis.py` → `pilot-analysis.json`: phân tích theo cặp.
- Phần Qwen đã được xem giữa chừng theo yêu cầu của chủ dự án (`interim-qwen-2026-12-11.md`). Quy tắc không đổi.

## 1. Kết quả theo quy tắc đã chốt

| | `baseline` | `cap_p95` | Δ (95% CI) | Cặp chỉ một bên giải (baseline / cap) |
|---|---|---|---|---|
| Qwen3.5-4B | 18/36 (50,0%) | 15/36 (41,7%) | −8,3 điểm [−25,0; +11,1] | 7 / 4 |
| Spark-X2.6-4B | 8/36 (22,2%) | 17/36 (47,2%) | **+25,0 điểm [+11,1; +41,7]**, McNemar p = 0,022 | 2 / 11 |
| Gộp | 36,1% | 44,4% | **+8,3 điểm [−2,8; +22,2]** | 9 / 15 |

**Kết luận:**
- Cận dưới của khoảng tin cậy gộp (−2,8) cao hơn −15, nên đạt "không kém hơn".
- Qwen giảm 8,3 điểm, dưới ngưỡng chốt chặn 10 điểm.
- **Step 11 dùng `cap_p95`.**

**Điều kiện hợp lệ:**
- Đủ 72 cặp, 0 lỗi hạ tầng.
- Edit feedback hoạt động ở cả 4 ô.
- Baseline so với P5: Qwen +11, Spark −11 điểm, đều trong ±15.
- Tỷ lệ trần dừng: Qwen 9,8%, Spark **17,9%**. Spark vượt ngưỡng ghi chú 15%: trần của Spark chặt hơn dự định.

## 2. Spark: trần cứu đúng chỗ nó nhắm tới

| Cách kết thúc (baseline → cap) | Số cặp |
|---|---|
| Lượt nghĩ bị cắt → tự kết thúc | 10 |
| Lượt nghĩ bị cắt → hết 50 lượt | 16 |
| Tự kết thúc → tự kết thúc | 7 |
| Khác | 3 |

- **Baseline:** 26/36 episode chết vì lượt nghĩ bị cắt ở 8 192 token. Cao hơn P5 (20/36), nên baseline thấp hơn P5.
- **Với `cap_p95`:** không còn lượt nào bị cắt. Trong 26 cặp mà baseline chết vì bị cắt, nhánh cap giải được 10. Chỉ 2
  cặp baseline giải mà cap không giải.
- **Tăng ở cả hai loại task:** task asset 2 → 6/18, task code 6 → 11/18.
- **Không tách được theo từng cặp:** Spark không tất định, nên hai episode của một cặp tách nhau ngay từ đầu. Bằng chứng ở
  đây là hiệu số ghép cặp (p = 0,022) cộng với đúng cơ chế: cắt 26 → 0.
- **Episode được cứu dài ra:** số lượt trung vị 27 → 44. 16 cặp chuyển từ "bị cắt" sang "hết 50 lượt". Episode thất bại
  của nhánh cap bị dừng nhiều lần (trung vị 11 lần), episode giải được thì ít (trung vị 1).

## 3. Qwen: trần không giúp, và hại ở task asset

| Cách kết thúc (baseline → cap) | Số cặp |
|---|---|
| Tự kết thúc → tự kết thúc | 11 |
| Hết lượt → hết lượt | 9 |
| **Tự kết thúc → hết lượt** | **7** |
| Bị cắt → hết lượt | 4 |
| Bị cắt → tự kết thúc | 2 |
| Bị cắt → bị cắt | 2 |
| Hết lượt → tự kết thúc | 1 |

- **Lượt bị cắt ít hơn, nhưng không chuyển thành lời giải:** 8 → 2. Trong 8 cặp bị cắt ở baseline, cap chỉ giải được 2;
  4 cặp hết 50 lượt. Qwen bị cắt muộn (khoảng lượt 38), nên được cứu thì cũng không còn đủ lượt.
- **Cả 7 cặp baseline giải mà cap không giải đều kết thúc vì hết 50 lượt.**
- **Hại tập trung ở task asset:** 6 → 2/18 (chest-narrow 2 → 0, generate-range 1 → 0, run-override 1 → 0). Task code giữ
  nguyên (12 → 13/18).
- **Phân biệt nguyên nhân với nhiễu:** Qwen gần như tất định, và hai nhánh dùng cùng seed, nên có thể xem hai episode tách
  nhau ở đâu.
  - Trong các cặp khác kết quả, 3 cặp thua và 2 cặp thắng tách nhau đúng ở lần dừng đầu tiên, nên là do trần.
  - 4 cặp thua và 2 cặp thắng tách nhau trước khi trần can thiệp, nên là nhiễu.
  - Phần chắc chắn do trần gần như hoà (−1). Phần còn lại (−2) là nhiễu.
- **Số lần dừng đi cùng thất bại:** episode cap giải được có trung vị 0 lần dừng, episode thất bại có trung vị 3. Không
  rõ dừng là nguyên nhân hay chỉ là triệu chứng của episode đang lạc hướng.

## 4. Thời gian: trần không làm chậm từng lượt, mà làm episode dài hơn

| | Qwen `baseline` | Qwen `cap_p95` | Spark `baseline` | Spark `cap_p95` |
|---|---|---|---|---|
| Thời gian tường cho 36 episode | 3,3 giờ | 4,2 giờ | 8,2 giờ | 12,5 giờ |
| Phút mỗi episode (2 chạy cùng lúc) | 5,5 | 7,1 | 13,7 | 20,8 |
| Số lượt (trung vị) | 37 | 50 | 27 | 44 |
| Giây mỗi lượt (trung vị) | 10,9 | 11,2 | 25,0 | 25,4 |

- **Mỗi lượt không chậm hơn.** Thời gian tăng hoàn toàn vì có thêm lượt: episode không còn chết sớm vì bị cắt.
- **Số nghĩ sinh ra không giảm mà tăng** (sửa ngày 2026-12-13). Bản trước ghi "token giảm 5 635 mỗi episode", nhưng con số
  đó đo sai.
  - Request bị trần dừng không trả về usage: Spark `cap_p95` có 236 request như vậy, Qwen 107. Chúng báo 0 completion
    token, dù mang theo 2,64 triệu và 0,45 triệu ký tự nghĩ.
  - Tính theo ký tự nghĩ, mỗi episode tăng: Spark 103,7k → 143,3k, Qwen 34,9k → 37,0k.
  - Trần không tiết kiệm được phần sinh ra. Nó chỉ chia phần nghĩ thành nhiều lượt ngắn hơn.
- **Cổng 300 s mỗi episode không đạt ở nhánh nào.** Qwen baseline đã khoảng 355 s thời gian agent, chưa tính chấm điểm.
- **Phần lớn lần dừng rơi vào lượt ngay sau khi đọc file** (Qwen 82/107, Spark 222/235). Đây đúng là pha có trần hẹp
  nhất.

## 5. Hệ quả cho Step 11 và Step 12

**Chi phí Step 11 (F0–F4, 12 task × 3 seed) với `cap_p95`, theo tốc độ đo được:**

| Phạm vi | Giờ L4 | CU (khoảng 2,7 CU/giờ) |
|---|---|---|
| Qwen, 5 điều kiện | 21 | 57 |
| Spark, 5 điều kiện | 62 | 169 |
| Cả hai, 5 điều kiện | 84 | khoảng 226 |
| Cả hai, dùng lại ô F2 của loop pilot (4 điều kiện) | 67 | khoảng 181 |

- Tài khoản còn khoảng 95 CU.
- Step 12 (30 task test × 5 điều kiện × 4 model × 3 seed) lớn hơn Step 11 khoảng 10 lần.
- **Phải quyết ngân sách và phạm vi trước khi chạy tiếp:** mua thêm CU, giảm seed, bớt model hoặc điều kiện, hoặc chạy một
  phần trên PC trong giới hạn nhiệt độ.

**Về chính sách vòng lặp:**
- `cap_p95` được khoá cho Step 11, đúng quy tắc.
- Spark rõ ràng có lợi.
- Với Qwen cần theo dõi task asset ở Step 11. Mọi điều chỉnh (chốt mềm, trần P99 cho Qwen, trần riêng cho Spark trên
  harness F2) là thí nghiệm mới, phải chạy sau khi đã khoá harness, không sửa giữa chừng.
- **Biến nhiễu cho H3:** chính sách vòng lặp có tác dụng rất khác nhau giữa hai model (+25 so với −8 điểm). Phải ghi rõ
  điều này khi so model.

## 6. Kiểm trước cổng 2 trên các ô F2 (số lấy từ `report.md` của từng nhánh)

Cổng 2 (`docs/go-no-go-proposal.md`) xét trên Step 11. Ô F2 với `cap_p95` cũng nằm trong Step 11, nên kiểm trước được:

| Tiêu chí | `cap_p95` (harness đã khoá) | Kết quả |
|---|---|---|
| Sàn trên task dễ | Spark 50% [16,7; 83,3], Qwen 75% [50; 100] | GO |
| Trần chung và trần asset (≤ 80%) | tốt nhất 47,2%; asset 33,3% | GO |
| Lỗi hạ tầng (≤ 5%) | 0% | GO |
| **Thất bại do harness (≤ 30%)** | **Spark 84,2%, Qwen khoảng 33%** | **NO-GO** |
| **Thông lượng (≤ 300 s mỗi episode, gồm chấm điểm)** | **Qwen 424 s, Spark 1 249 s** (L4) | **NO-GO** |

**Thất bại do harness** là các episode hết 50 lượt mà 10 lượt cuối không sửa gì ("loop").
- Ở `baseline`, các episode này chết sớm vì lượt nghĩ bị cắt. Nhãn "thinking_cutoff" không tính vào cổng, nên tỷ lệ chỉ
  16,7%.
- `cap_p95` biến chúng thành "loop".

**10 lượt cuối của 16 episode "loop" của Spark:**
- 131/162 lời gọi là Bash để dò file.
- Trần dừng 84 lần, tức hơn nửa số lượt.
- Chỉ 3/16 episode từng sửa gì đó.

Spark muốn nghĩ dài khi ngữ cảnh đã lớn (cuối episode), thì trần cắt. Câu trả lời khi tắt nghĩ lại là một lượt dò tiếp,
không phải một lần sửa. Ở Qwen, 7 episode "loop" đều đã sửa trước đó; 10 lượt cuối chủ yếu là Read, Bash và run_tests, với
17 lần dừng.

**Thông lượng:** ngưỡng 300 s được đặt cho ngân sách 150 giờ PC. Chủ dự án đã quyết không coi ngân sách là ràng buộc (hết
Colab thì chạy PC), nên tiêu chí này cần được chủ dự án sửa lại một cách chính thức, không lặng lẽ bỏ qua.

## 7. Hướng tiếp theo (đề xuất)

1. **Ghi và commit kết quả loop pilot.** Khoá trạng thái hiện tại là "loop pilot xong".
2. **Quyết hai tiêu chí NO-GO trước khi chạy Step 11:**
   - **Thông lượng:** sửa ngưỡng thành "chạy xong trong lượng tính toán có sẵn", ghi vào `docs/go-no-go-proposal.md`.
   - **Thất bại do harness:** cổng ghi rõ "sửa harness nền trước khi làm hướng A". Không nên chạy Step 11 khi đã biết ô F2
     của nó NO-GO.
3. **Loop pilot v2, nhắm vào việc kẹt sau khi bị dừng.** Một thay đổi harness, giống nhau ở mọi mức F và mọi model, so với
   `cap_p95` trên đúng 36 cặp mỗi model. Ứng viên:
   - **Ngân sách tăng dần:** sau 2 lần dừng liên tiếp trong cùng pha, lượt kế tiếp được nghĩ với ngân sách gấp đôi.
   - **Chốt mềm:** hỏi lại với nghĩ vẫn bật và ngân sách nhỏ, kèm lời nhắc "quyết sửa hoặc chạy test", thay vì tắt hẳn
     nghĩ.
   - **Nhắc khi đứng yên:** 10 lượt không sửa gì thì chèn một dòng nhắc trung tính.

   Chi phí khoảng 16 giờ L4 cho cả hai model (Spark khoảng 12 giờ, Qwen khoảng 4 giờ). Chỉ số chính vẫn là
   `clean_success`; thêm chỉ số tỷ lệ "loop".
4. **Nhánh tham chiếu Leaf gốc (Qwen, 36 episode, khoảng 4 giờ)**, chạy lúc GPU rảnh. Không phụ thuộc vào việc khoá harness.
5. **Step 11** trên harness đã khoá lại sau v2: 5 điều kiện × 2 model × 36 episode, khoảng 84 giờ L4.
   - Nếu v2 đổi harness thì ô F2 phải chạy lại.
   - Mỗi model nên chạy mọi điều kiện trên cùng một loại phần cứng (L4 hoặc PC) để phép so F0–F4 không lẫn với phần cứng.

## Giới hạn

- Mỗi model chỉ có 36 cặp và 12 task. Hiệu số của Qwen nằm trong vùng nhiễu.
- Spark không tất định, nên không tách được nguyên nhân theo từng cặp.
- Phần Qwen đã được xem trước khi chạy Spark. Quy tắc quyết định không đổi sau lần xem đó, nhưng vẫn cần ghi rõ.
- Lần chạy chỉ ở F2. Tác dụng của trần ở F0, F1, F3, F4 chưa đo.
