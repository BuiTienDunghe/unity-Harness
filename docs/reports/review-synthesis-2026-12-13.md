# Tổng hợp ba nguồn phân tích loop pilot (2026-12-13)

Báo cáo này so ba bản phân tích của cùng loop pilot (144 episode, F2) và rút ra một lộ trình chung. Mọi con số được nhắc
lại dưới đây đều đã kiểm lại trên dữ liệu gốc, trừ chỗ ghi là chưa kiểm.

**Ba nguồn:**
1. **Báo cáo của ta:** `docs/reports/failure-analysis-remedies-2026-12-12.md`, gồm cả kết quả bước 2 ở mục 10.
2. **Bản tham khảo:** do một công cụ AI khác viết, chủ dự án gửi (`Downloads\thesis_loop_pilot_analysis_and_remedies.md`).
3. **Phản biện độc lập của Fable 5.2:** đọc cả hai bản trên cùng dữ liệu và ngữ cảnh dự án, chỉ đọc, không sửa file nào.
   Script kiểm của Fable nằm trong scratchpad của phiên.

## 1. Ba nguồn cùng đồng ý

- **Verifier không phải vấn đề.** Test nhìn thấy khớp test ẩn ở 144/144 episode. Kiểm toán E3: test nhìn thấy từ chối 41/41
  bản sửa gần đúng và chấp nhận 33/33 bản sửa đúng thay thế. Model thất bại vì không tìm ra lời giải.
- **Hai kiểu hỏng ngược nhau.**
  - Spark tìm đúng file 36/36 nhưng không dám sửa: P(E→M) = 0,006 ở episode thất bại.
  - Qwen sửa sớm nhưng sai tầng, sai giá trị.
- **Trên dev, lỗi khó nhất là bẫy ba tầng giá trị của Unity** (A3: 4/36). Ở `a3-max-override`, cả 6 episode Qwen đều sửa
  `RedCharacter.cs`, mỗi episode 10–17 lần.
- **FrogNano-4B là cách rẻ nhất để biết post-training có giúp không.**
- **`v2` nên có R1** (chạy test trước lượt 1) **và R5** (Edit chịu được khác khoảng trắng: 86% lần Edit trượt chỉ do khoảng
  trắng). R2 (khi chốt vẫn cho nghĩ một ít) chỉ thêm vào nếu phát lại trạng thái cho thấy nó đổi được hành động kế tiếp.
- **Không train trên task dev hay task test.**

## 2. Bản tham khảo: chỗ đúng, chỗ sai

| Nhận định | Kết luận | Lý do (đã kiểm) |
|---|---|---|
| Ma trận Markov, bảng hazard, bảng theo task, lỗi Bash (Qwen 15–20%, Spark 2,6%) | Đúng | Tính lại ra cùng số |
| Hàng đợi 956 s là nút thắt hạ tầng bị bỏ sót | **Sai** | Tổng thời gian LLM của Spark `cap_p95` là 12,23 giờ, trên 12,5 giờ thời gian thực. GPU đã bận gần như liên tục; thời gian chờ chính là thời gian LLM của episode chạy song song |
| Đổi sang vLLM/SGLang tăng 1,8–2,5× mà "không đổi xác suất sinh token" | **Sai** | Thời gian tới token đầu chỉ 1,26/12,23 giờ, nên prefix cache đã hiệu quả. Chỉ còn lợi từ batch decode, chưa đo. vLLM khó phục vụ đúng GGUF Q4_K_M và template hiện tại, tức là thành một model khác (Fable nêu, chưa kiểm) |
| E[T_mutate] ≈ 167 lượt | Phóng đại | 634–635/843–844 lượt khám phá của Spark thất bại đến từ episode không sửa gì cả. Ở episode thất bại có sửa thì khoảng 42 lượt |
| r(t) ∝ C(t)^1,23, tức tổng nghĩ O(T^2,23) | Phóng đại | Số mũ phụ thuộc cách định nghĩa C(t) (ta tính lại ra 0,86). Ở `cap_p95` có 235 lượt bị loại, và số liệu bị cắt ở trần. Chỉ giữ được kết luận định tính: Spark khoảng 0,7–1,2, Qwen khoảng 0,1 |
| FSM, giai đoạn chẩn đoán tối đa 12 lượt | **Trái dữ liệu và phạm vi** | Chỉ 1/17 episode Spark đạt có sửa trước lượt 12. Việc đóng/mở tool theo pha là "dynamic tool routing", mà PLAN đã loại |
| Tool `inspect_effective_property` | **Trái ràng buộc** | Là tool thứ 8, và trao luôn nội dung xử lý của F4 cho mọi điều kiện |
| Condenser đưa chi phí về O(T) | Chưa có bằng chứng | Viết lại output `run_tests` cũ nên lẫn với F. Ở G5, che bớt observation làm tỷ lệ chạm chỗ lỗi giảm từ 0,42 xuống 0,29 |
| 2 × 40 lượt với thời gian ngang bằng | Phóng đại | Đây là pass@2, tức đổi đại lượng đo. Ước tính tốn khoảng 1,1× thời gian LLM |
| Verifier đúng 100% "trên cả tập test" | Phóng đại | Chỉ kiểm trên các biến thể đã thiết kế (E3), chưa kiểm trên lời giải agent ở tập test |
| DPO/LCPO ép γ về 0 | Suy đoán | Không có dữ liệu |

## 3. Báo cáo của ta: chỗ Fable bắt lỗi (đã kiểm lại)

| Chỗ | Kết luận | Đã xử lý |
|---|---|---|
| "Token sinh ra giảm 5 635 mỗi episode" (báo cáo kết quả §4, PLAN) | **Sai.** Request bị trần dừng không trả về usage: 236 request của Spark và 107 của Qwen báo 0 token dù mang 2,64 triệu và 0,45 triệu ký tự nghĩ. Tính theo ký tự, nghĩ mỗi episode **tăng**: Spark 103,7k → 143,3k, Qwen 34,9k → 37,0k | Đã sửa trong `loop-pilot-result-2026-12-12.md` và PLAN.md |
| §0.4 "A3 ủng hộ hướng A" | Phóng đại. Tập test **không có** lỗi nào nằm trong scene hay override: 19 lỗi ở prefab, 2 ở `.asset`, 1 ở `.anim` | Ghi ở mục 4 dưới |
| T2 và R3 (khởi động lại) | Ngoài phạm vi. "Adaptive recovery" nằm trong danh sách PLAN đã loại | Cần chủ dự án mở lại phạm vi, nếu muốn |
| "Batching trái với thiết kế" | Phóng đại. `go-no-go-proposal.md` đã thừa nhận sampling trên GPU không tái lập từng bit. Quy tắc thật là: mỗi phép so chỉ dùng một cấu hình phục vụ | – |
| Quy tắc `v2` "thất bại do harness ≤ 30% ở cả hai model" | Có lẽ không đạt được, vì bước 2 không tìm ra cách gỡ kẹt nào trong 50 lượt. Lại chưa có phương án dự phòng | Cần quy tắc dừng |
| Định nghĩa lại cổng 2 sau khi đã thấy ô F2 | Là quyết định hậu kiểm | Phải ghi rõ, và chủ dự án ký trước khi có dữ liệu `v2` |
| Gộp model để giảm MDE | Cần thận trọng: chính `cap_p95` đã cho +25 điểm với model này và −8 với model kia | – |

## 4. Những điều cả hai bản đều bỏ sót

Fable nêu; mục 2 và 6 đã kiểm lại.

1. **H1 gần như hiển nhiên.** F3 chỉ xét code, nên trên lỗi asset nó được 0 điểm theo định nghĩa. Muốn H1 có nghĩa, cần một
   baseline khoanh vùng asset đơn giản không dùng đồ thị (khớp tên, grep). Nếu không, H2 phải gánh toàn bộ kết luận.
2. **Hiện tượng chính ở dev không kiểm được ở Step 12.** Cả 18 task asset của tập test có lỗi nằm thẳng trong prefab,
   `.asset` hoặc `.anim`, không lỗi nào là override.
3. **Vế "code không khác" của H2 là một mệnh đề tương đương.** Nó cần một biên độ chốt trước. MDE 11–13 điểm không đủ để
   khẳng định, và `c2-chest-range` đã cho thấy F4 có thể kém F3.
4. **H3 nói về kích thước, nhưng chưa có dữ liệu model nhỏ hơn.** Qwen3.5-2B chưa từng chạy trên RedRunner. Trần nghĩ mới
   chỉ hiệu chỉnh cho Qwen-4B và Spark.
5. **Chính sách vòng lặp chỉ được chỉnh ở F2.** Output của F1, F3 và F4 dài ngắn khác nhau, nên sẽ chạm trần khác nhau.
   Đây là tương tác harness × F, làm lệch phép kiểm H0.
6. **Giới hạn 3 000 s gần chạm trần.** 4 episode Spark có thời gian LLM trên 2 500 s, dài nhất 3 028 s. Nếu batching, GPU
   chậm hơn hoặc chuyển sang PC, các episode này sẽ hết giờ. Nên đổi sang giới hạn theo token hoặc theo lượt.
7. **Chưa có quy tắc dừng cho việc lặp harness.** Chỉnh v1, v2, v3 trên cùng 12 task và cùng seed là vấn đề "forking
   paths".
8. **Fine-tune trên cùng game vẫn rò kiến thức project** (bố cục file, `Spec.cs`), dù họ mutation tách biệt. Cũng chưa ai nói
   trajectory huấn luyện dùng điều kiện F nào.

## 5. Lộ trình tổng hợp

Lấy kế hoạch của Fable làm khung, có hai điều chỉnh ở cuối mục.

| # | Bước | Chi phí | Rủi ro chính |
|---|---|---|---|
| 1 | Chủ dự án ký và ghi ngày trước khi có dữ liệu `v2`: định nghĩa cổng 2 mới, baseline cho H1, biên độ tương đương cho H2, quy tắc dừng | 0 GPU, 1 ngày | Vẫn là quyết định hậu kiểm với ô F2; phải ghi rõ |
| 2 | Chốt commit của bộ khoanh vùng F3/F4, rồi chạy offline một lần trên 30 task test, kèm baseline asset đơn giản: trả lời H1 mà không cần agent | 0 GPU | Dễ bị cám dỗ chỉnh F4 sau khi thấy kết quả test |
| 3 | Bước 2b: phát lại 13 trạng thái kẹt của Spark để thử R2 và lời nhắc; đồng thời đo thông lượng và bộ nhớ với `OLLAMA_NUM_PARALLEL=2` | khoảng 2–3 giờ L4 | Hành động kế tiếp chưa phải tỷ lệ giải |
| 4 | Hiệu chỉnh trần nghĩ cho FrogNano-4B và Qwen3.5-2B. Code `v2` = R1 + R5 (+ R2 nếu bước 3 ủng hộ) + sửa cách đếm token, có test tương đương khi tắt cờ | khoảng 6 giờ L4 + code | Dữ liệu hiệu chỉnh chỉ có ở dev, F2 |
| 5 | Pilot `v2`: Qwen-4B, Spark, FrogNano × 36, cộng Qwen-2B làm kiểm sàn. Quy tắc chốt trước. **Đây là lần lặp harness cuối**, sau đó khoá | khoảng 30 giờ L4 | MDE 23–27 điểm theo model |
| 6 | Sinh và cho qua cổng một nhóm task A2/A3 mới, giữ riêng (object và field khác), báo cáo tách khỏi 30 task test | CPU, 1–2 ngày | Cùng họ với dev, nên chỉ cho thấy tổng quát hoá giữa các trường hợp |
| 7 | Step 11 trên harness đã khoá; với mỗi F, báo cáo cả "liều" (số lần chạy test) và tỷ lệ bị trần dừng | 85–110 giờ L4 | Thiếu sức mạnh thống kê; không được đọc như bằng chứng cho H0–H3 |
| 8 | Step 12; sau đó các nhánh tuỳ chọn: thử lại (pass@k, có đối chứng cùng ngân sách, reset workspace) và fine-tune | vài trăm giờ L4 (ước lượng của Fable) | Trộn phần cứng; tương tác task × điều kiện; nhiều giả thuyết cùng lúc |

**Quyết định cho các điểm còn tranh cãi:**
- **Phục vụ model:** không chuyển sang vLLM.
  - Chỉ cân nhắc `OLLAMA_NUM_PARALLEL=2` đúng lúc khoá `v2`, sau phép đo ở bước 3.
  - Nếu dùng, phải đổi giới hạn thời gian sang theo token hoặc theo lượt, và chạy lại mọi ô.
  - Ollama dùng chung trên PC không được khởi động lại, nên nếu một model phải chạy cả trên Colab lẫn PC thì không được
    đổi cấu hình này giữa chừng.
- **FSM/Agentless:** loại khỏi đề tài này.
- **Condenser:** không đưa vào `v2`; để vào hướng phát triển.
- **Thử lần hai (2 × 40, T2):** không đưa vào `v2`. Chỉ làm sau Step 12, như một nhánh mức hệ thống, nếu chủ dự án mở lại
  phạm vi "adaptive recovery".
- **Nếu Spark vẫn kẹt sau `v2`:** dừng lặp harness. Ghi đó là đặc tính của model (hướng B), không phải lỗi harness.
- **Đóng góp chính của luận văn:** dạng phản hồi cho agent dưới 6B trên lỗi asset serialize.
  - H2 là phép kiểm xác nhận.
  - Phân tích bẫy ba tầng là phần mô tả trên dev, kèm nhóm task A2/A3 giữ riêng ở bước 6.

**Điều chỉnh của tôi so với Fable:**
- **Fine-tune:** Fable muốn để sau khi Step 12 đã chạy. Chủ dự án đã mở hướng này và ngân sách không phải ràng buộc, nên
  phần chuẩn bị dùng CPU nên bắt đầu song song ngay sau khi khoá `v2`:
  - chọn game thứ hai;
  - sinh task bằng bộ sinh lỗi;
  - chốt điều kiện F cho trajectory huấn luyện.

  Phần train và đánh giá vẫn để sau khi Step 12 bắt đầu.
- **Bước 2** (chạy bộ khoanh vùng trên tập test) chỉ hợp lệ khi đã chốt commit của bộ khoanh vùng và ghi trước cách chấm.
  Đây là đánh giá xác nhận một lần, không phải bước chỉnh.

## 6. Cập nhật sau khi chủ dự án duyệt (2026-12-13)

**Bộ model chốt là họ Qwen3.5.**
- Qwen3.5-4B là model chính.
- FrogNano-4B là đối chứng post-training, cùng backbone với Qwen3.5-4B.
- Qwen3.5-2B là đối chứng kích thước cho H3.
- Spark-X2.6-4B rút khỏi Step 11 và Step 12. Dữ liệu loop pilot của Spark giữ làm nghiên cứu trường hợp.

**Căn cứ** (số đã đo):
- Ba model sinh token nhanh như nhau trên PC: 114–117 tok/s ở 1k token ngữ cảnh, 61–65 tok/s ở 88k. Qwen-2B nhanh hơn:
  158 → 115 tok/s.
- Spark chậm vì nghĩ nhiều: 104–143k ký tự nghĩ mỗi episode, so với 35–37k của Qwen.
- Spark chạy test trung vị 1 lần mỗi episode, Qwen 3 lần.
- Spark cũng là 4B, nên không giúp gì cho H3.

**Hệ quả cho lộ trình ở mục 5:**
- **Bước 4:**
  - Chỉ hiệu chỉnh cho FrogNano-4B và Qwen3.5-2B, không còn Spark.
  - Đề xuất thay `cap_p95` bằng cơ chế chỉ chặn khi lặp đoạn (`LoopDetector`). Trên loop pilot, nó bắt 8/8 ca Qwen bị cắt,
    chỉ dừng nhầm 0,1–0,4% số lượt bình thường; trên P5 bắt 16/17 ca, dừng nhầm 0,4–1,2%. Số liệu do một phiên khác hiệu
    chỉnh offline, ở `phase0\runs\rescue-calibration-2026-12-11`.
  - Ưu điểm: gần như không phụ thuộc model, nên dùng chung được cho cả ba model.
- **Trước bước 5:** thăm dò Qwen3.5-2B và FrogNano-4B, mỗi model 12 task dev × 1 seed ở F2 (khoảng 1,5 giờ L4 mỗi model).
  Quy tắc chốt trước: Qwen-2B phải giải được ít nhất 2/12. Nếu không, ghi là chạm sàn, và H3 được báo cáo như vậy.
- **Bước 5:** pilot `v2` chỉ gồm ba model họ Qwen3.5.
- **Lượng tử hoá:** Qwen-2B hiện ở Q8_0, còn hai model 4B ở Q4_K_M. Nên đưa 2B về Q4_K_M cho đồng nhất.
- **Ước lượng thô** (FrogNano và 2B chưa đo trên RedRunner):
  - Step 11 khoảng 55–60 giờ L4, thay vì 115–120 giờ;
  - Step 12 khoảng 135 giờ, thay vì 290 giờ.

**Hai điều chỉnh khác đã thống nhất:**
- **Bước 2 cũ** (chạy offline bộ khoanh vùng F3/F4 trên 30 task test) **dời xuống ngay trước Step 12.** Đến lúc đó bộ khoanh
  vùng đã khoá theo commit hash. Tập test giữ "mù" lâu nhất có thể.
- **Nhóm A2/A3 giữ riêng (bước 6)** phải qua:
  - đủ cổng P3;
  - chạy test nhìn thấy trên mọi biến thể;
  - các bản sửa gần đúng mô phỏng đúng lỗi nhầm tầng đã thấy trong log.

  Nhóm này được băm và khoá trước khi agent nào chạy, và báo cáo tách riêng.
