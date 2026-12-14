# Loop pilot: phân tích trước khi chạy (2026-12-10)

Lần chạy so nhánh `baseline` (vòng lặp P5) với nhánh `cap_p95`: F2, 12 task dev × 3 seed × 2 model. **Chạy trên một phiên
Colab L4, lần lượt từng ô** (chủ dự án chốt; trước đó định chạy hai phiên song song). Thứ tự: Qwen `baseline` → Qwen
`cap_p95` → Spark `cap_p95` → Spark `baseline` (`PLAN.md` mục 10c). Biên không-kém-hơn: 0,15 (đã chốt). Phần Qwen chạy trước, phần Spark chạy sau, trên cùng một commit của harness.

Không gọi model. Script, số liệu và cấu hình chạy thử nằm ở
`C:\Users\dungbt06\unity-harness\phase0\runs\loop-pilot-prerun-2026-12-10\`:
- `time_on_l4.py` → `time-on-l4.json`;
- `power_sim.py` → `power-sim.json`;
- `smoke-redrunner-unity-128k.yaml`.

## 1. Thời gian: lâu hơn ước trước đây, và nhánh `cap_p95` có thể chạm 3000 s với Spark

**Cách ước:**
- Mỗi lượt của P5: token sinh ra chia cho tốc độ decode L4 ở đúng cỡ ngữ cảnh lượt đó, cộng phần prompt mới chia cho tốc độ
  prefill. Tốc độ lấy từ G4, đo trên L4.
- **Hiệu chỉnh:** áp đúng cách tính này cho Qwen trên PC thì ra thấp hơn `llm_sec` đo được ở P5. Thực tế bằng 1,49 lần ước
  tính (trung vị; p10 1,24, p90 2,16).
  - Lý do: hai episode dùng chung một khe Ollama, nên phần prompt đã cache hay bị mất; streaming cũng tốn thêm.
  - Vì vậy dùng hai mức: "thường" ×1,49 và "chậm" ×2,16.
- Thời gian tool và Editor lấy từ chính P5. Thời gian tường cộng thêm thời gian chuẩn bị, mở Editor và chấm điểm mỗi episode,
  cùng 24 lần chấm lời giải mẫu mỗi nhánh.
- Với `cap_p95`, chỉ ước được cận trên: giả sử mọi episode bị cắt ở P5 đều chạy tiếp tới lượt 50.

| | Qwen, mức thường | Qwen, mức chậm | Spark, mức thường | Spark, mức chậm |
|---|---|---|---|---|
| Baseline: thời gian agent trung vị / p90 / lớn nhất (giây) | 514 / 994 / 1 746 | 691 / 1 351 / 2 434 | 1 038 / 1 991 / 2 495 | 1 475 / 2 846 / 3 610 |
| Baseline: số episode vượt 3000 s | 0 | 0 | 0 | 2 |
| `cap_p95` cận trên: p90 / lớn nhất | 1 187 / 1 746 | 1 639 / 2 434 | 3 238 / 4 775 | 4 673 / 6 884 |
| `cap_p95` cận trên: số episode vượt 3000 s | 0 | 0 | 6 | 14 |
| Thời gian tường, baseline (giờ) | 5,1 | 7,1 | 11,0 | 15,7 |
| Thời gian tường, `cap_p95` cận trên (giờ) | 6,2 | 8,6 | 17,8 | 25,5 |

Hệ quả:

- **Thời gian, chạy lần lượt trên một phiên:**

  | | Mức thường | Mức chậm |
  |---|---|---|
  | Qwen `baseline` | 5,1 giờ | 7,1 giờ |
  | Qwen `cap_p95` (cận trên) | 6,2 giờ | 8,6 giờ |
  | Spark `cap_p95` (cận trên) | 17,8 giờ | 25,5 giờ |
  | Spark `baseline` | 11,0 giờ | 15,7 giờ |
  | **Tổng** | **khoảng 40 giờ** | **khoảng 57 giờ** |

  - Ước trước đây (khoảng 11 giờ) là quá thấp.
  - Phần Qwen chiếm khoảng 11–16 giờ; phần Spark là phần đắt.
- **Colab:**
  - Gần như chắc chắn phải qua nhiều phiên. Khi một phiên hết giờ: mở phiên mới, đặt URL và token mới, rồi chạy lại đúng lệnh
    đang dở; lần chạy tiếp tục từ chỗ dừng và chạy lại các episode lỗi.
  - Compute unit: khoảng 40–57 giờ L4, tức khoảng 70–108 CU ở mức 1,7–1,9 CU/giờ. Con số này có thể vượt hạn mức 100
    CU/tháng của Colab Pro. **Cần xem số CU còn lại trước khi chạy.**
  - Chạy hai phiên song song **không bớt CU** (số giờ L4 như nhau), chỉ rút ngắn thời gian tường.
- **Giới hạn 3000 s:**
  - Không đụng tới baseline (trừ 2 episode Spark ở mức chậm).
  - Với `cap_p95` thì có thể cắt tới 6–14 episode Spark được cứu, trong trường hợp xấu nhất.
  - Điều này **không làm `cap_p95` trông kém hơn baseline**: chính các episode đó ở baseline đã chết vì lượt bị cắt. Nó chỉ
    làm mất một phần lợi ích có thể có.
  - Giữ 3000 s cho cả hai nhánh như đã chốt; số episode thoát vì `max_time` được báo riêng.

## 2. Phép so sánh sẽ kết luận được gì (thay cho bảng ước tính trước đây)

**Cách mô phỏng:**
- 300 lần, dùng đúng hàm tính khoảng tin cậy mà `report_experiment.py` dùng: bootstrap theo 12 task, gộp hai model.
- Mỗi (model, task) giải với tỷ lệ của 3 seed ở P5.
- Ba mô hình nhiễu:
  - **"độc lập":** mọi episode rút riêng;
  - **"CRN":** episode Qwen nào mà trần không kích hoạt thì giữ nguyên kết quả ở hai nhánh (cùng seed; Qwen tất định);
  - **"co tỷ lệ":** như "độc lập", nhưng tỷ lệ của task được co về (k + 0,5)/(n + 1). Một task 0/3 hay 3/3 ở P5 không còn
    chắc chắn thua hay thắng, nên đây là mô hình thực tế hơn.
- Trên P5, trần kích hoạt ở 25/36 episode Qwen và 28/36 episode Spark.

Xác suất kết luận "không kém hơn" (gộp hai model), theo biên:

| Tác dụng thật | Biên 0,10 | **Biên 0,15** | Biên 0,20 | "Tốt hơn" (cận dưới > 0) |
|---|---|---|---|---|
| khoảng −10 điểm (co tỷ lệ) | 8% | 16% | 44% | 0% |
| khoảng −3 đến −6 điểm (độc lập / CRN / co tỷ lệ) | 17–43% | 39–70% | 66–91% | 0–1% |
| 0 | 42–59% | **62–85%** | 87–97% | 5–7% |
| khoảng +4 đến +5 điểm | 61–77% | 83–93% | 97–99% | 13–14% |
| khoảng +9 đến +10 điểm | 85–92% | 93–98% | 98–100% | 35–37% |

- Khoảng tin cậy gộp rộng 0,18–0,25, tức khoảng ±9–12 điểm.
- Theo từng model, khi tác dụng bằng 0, xác suất kết luận "không kém hơn" chỉ khoảng 60%, nên từng model riêng không kiểm
  định được.
- **Biên 0,15 là mức giữa:**
  - Khi `cap_p95` không đổi gì, pilot kết luận được 62–85%.
  - Nếu `cap_p95` thật ra làm giảm khoảng 3–6 điểm, pilot vẫn kết luận "không kém hơn" 39–70%.
  - Biên 0,10 quá chặt với n = 72: khi tác dụng bằng 0, chỉ 42–59%.
  - Biên 0,20 cho qua cả mức giảm khoảng 10 điểm tới 44%.
- Bootstrap phân vị trên 12 cụm thường hơi hẹp, nên các xác suất trên hơi lạc quan.
- Kết quả chỉ đọc một lần, khi đủ 72 cặp. Không nhìn kết quả giữa chừng để quyết định dừng.

## 3. `cap_p95` có thể thay đổi được gì

| | Qwen | Spark |
|---|---|---|
| P5 giải được | 14/36 | 12/36 |
| Thất bại kết thúc vì lượt bị cắt (trung vị lượt) | 16 (lượt 38) | 20 (lượt 26,5) |
| Episode P5 sống qua lượt đó mà không bị cắt, rồi giải được | 2/8 | 6/10 |
| Thất bại vì hết 50 lượt | 6 | 1 |

- **Trần lạc quan:** khoảng +4 lời giải cho Qwen (+11 điểm) và +12 cho Spark (+33 điểm).
  - Con số này lạc quan, vì các episode không bị cắt vốn đang đi đúng hướng. Episode Spark bị cắt thì chưa sửa gì.
  - Giới hạn 3000 s và giới hạn 50 lượt sẽ ăn bớt một phần.
- **Cái giá có thể có:** trần cắt mất suy nghĩ có ích, nhất là với Spark. Ở G5, tỷ lệ có hành động tăng và tỷ lệ chạm file
  lỗi không giảm, nhưng đó chỉ là hỏi lại một lượt.

## 4. Rủi ro hạ tầng

| Rủi ro | Mức | Xử lý |
|---|---|---|
| Lần đầu chạy thật: F2, edit feedback qua bind mount, trần và chốt trong episode trọn vẹn | Cao | **Chạy thử trước** (mục 6): sửa lỗi ở giờ thứ 3 thì mọi episode đã xong đều phải bỏ. |
| Notebook mặc định `RUN_QWEN = False` | Chắc chắn | Bật cả Qwen và Spark. Runtime đặt L4. |
| Hết CU, hoặc phiên Colab bị ngắt (tổng khoảng 40–57 giờ) | Cao | Xem số CU còn lại trước khi chạy. Khi phiên bị ngắt: mở phiên mới, đặt URL và token mới, chạy lại đúng lệnh; các episode lỗi sẽ được chạy lại. |
| Hai nhánh chạy ở hai thời điểm khác nhau (điều kiện PC hoặc Colab trôi) | Thấp | Đảo thứ tự hai nhánh ở Spark. So tok/s mỗi request giữa các ô. Thời gian chỉ là chỉ số phụ. |
| Edit feedback im lặng (host đọc bản cũ của file) | Thấp | Lần chạy thử phải có `edit_feedback` lớn hơn 0. |
| Tải PC | Thấp | Mỗi lúc một tiến trình: 2 episode và 2 lần chấm, như P5 và `parallel3-2026-12-07`. |

Chạy một phiên bỏ được ba rủi ro của phương án song song: giới hạn ngrok, tải PC chưa từng thử (4 episode và 4 lần chấm),
và hai tiến trình dùng chung cổng hay thư mục chấm điểm.

## 5. Quy tắc quyết định (chủ dự án chốt 2026-12-10, trước khi chạy)

**Điều kiện để kết quả hợp lệ:**

1. Đủ 72 cặp, sau tối đa một lần chạy lại các episode lỗi. Lỗi hạ tầng không quá 10% ở mỗi nhánh.
2. Edit feedback hoạt động ở cả hai nhánh.
3. **Hiệu chuẩn trần:** trong nhánh `cap_p95`, phần lượt bị trần dừng trong các pha có trần phải ở khoảng 5%, vì trần là P95
   của P5. Nếu lớn hơn 15% thì F2 hoặc C1/C2 đã làm model nghĩ dài hơn, và trần đang chặt hơn dự định: phải ghi rõ khi đọc
   kết quả.
4. Tỷ lệ giải của baseline nằm trong ±15 điểm so với P5. Nếu lệch hơn, vẫn so hai nhánh nhưng ghi chú.

**Chỉ số chính:** hiệu `clean_success` (`cap_p95` − `baseline`), gộp hai model, khoảng tin cậy bootstrap theo task, đọc một
lần khi đủ 72 cặp.
- Cận dưới > −0,15: dùng `cap_p95` cho Step 11.
- Nếu không: dùng vòng lặp P5.

**Chốt chặn theo model:** nếu ước lượng điểm của một model giảm từ 10 điểm trở lên, không tự động áp `cap_p95` cho model đó
mà phải xem lại.

**Chỉ báo, không dùng để quyết định:** số episode thoát vì lượt bị cắt, vì 50 lượt, vì `max_time`; số lần chốt mà không ra
hành động; token và giây model; thời gian tường so với cổng 300 s; số lần edit feedback; với Qwen, hai nhánh có giống nhau tới
lần chốt đầu tiên không.

## 6. Trình tự đề xuất

1. **Chuẩn bị:**
   - Một phiên L4, cả hai model.
   - `check_model_endpoint.py` báo OK cho cả 2 model.
   - Xem số CU còn lại.
   - Commit code.
2. **Chạy thử, khoảng 20–30 phút:** Qwen, 1 task (`rr-dev-c1-air-jump`) × 1 seed, cả hai nhánh, vào thư mục bỏ đi
   `../phase0/runs/loop-pilot-smoke`, với `--config ../phase0/runs/loop-pilot-prerun-2026-12-10/smoke-redrunner-unity-128k.yaml`.
   Kiểm:
   - không có lỗi cổng hay lỗi chấm điểm;
   - `edit_feedback` lớn hơn 0;
   - lượt chốt hoạt động;
   - thời gian mỗi episode so với mục 1.
3. **Chạy thật** lần lượt bốn ô như trong runbook. Theo dõi kỹ giờ đầu.
   - Sau phần Qwen chỉ kiểm sức khoẻ lần chạy (lỗi hạ tầng, edit feedback, tỷ lệ trần dừng), rồi xem lại số CU trước phần
     Spark.
4. **Đọc kết quả một lần** khi đủ 72 cặp, theo mục 5.

## Giới hạn

- Mọi con số dựa trên P5: cùng 12 task, nhưng định dạng phản hồi cũ, chưa có C1/C2, và Spark chạy phần lớn trên T4.
- Tốc độ L4 lấy từ một lần đo G4. Hệ số hiệu chỉnh lấy từ Qwen trên PC, chưa kiểm cho Spark hay cho L4. Thời gian tool lấy
  từ P5, khi chỉ có 2 episode chạy cùng lúc.
- Mô phỏng chỉ dựa trên tỷ lệ giải theo task của 3 seed, nên rất thô.
