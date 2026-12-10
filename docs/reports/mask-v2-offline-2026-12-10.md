# Mask bản 2: phân tích offline trước khi phát lại (2026-12-10)

Câu hỏi: ghim nội dung file (mask bản 2) có giữ được phần tiết kiệm của mask bản 1 mà bỏ được việc đọc lại không?
Không gọi model, không sửa code của repo. Mọi script và số liệu ở
`C:\Users\dungbt06\unity-harness\phase0\runs\mask-v2-sim-2026-12-10\`:

- `g5_decompose.py` → `g5-decompose.json`: dựng lại đúng view mà nhánh mask đã gửi ở G5 (`replay_states.view_of`). Sau đó so
  hành động của nhánh mask với "nhánh song sinh" không mask, hỏi lại cùng seed, ở từng trạng thái.
- `calibrate_tokens.py` → `calibrate-tokens.json`: đếm token của mô phỏng so với `prompt_tokens` Ollama báo ở G5.
- `simulate_views.py` → `simulate-views.json`: dựng view của 5 chính sách ở mọi lượt P5 (2 241 lượt, 72 episode).

**Kết luận ngắn:**

- Giả thuyết "mask bản 1 hỏng vì Edit cần nguyên văn, ghim là sửa được" **sai phần lớn**.
- Trong các lần mask đọc thêm so với nhánh song sinh, chỉ khoảng 1–6/20 (Qwen) và 2/24 (Spark) xảy ra khi Edit kế tiếp
  thật sự cần nội dung bị che.
- Giữ lại mọi file thì gần như không còn gì để tiết kiệm.
- Mask không phải đòn bẩy tốt cho Qwen. Với Spark còn một câu hỏi mở, chỉ phát lại mới trả lời được.

## 1. Vì sao model đọc lại dưới mask bản 1 (G5, 77 trạng thái mỗi model)

Mỗi model so một nhánh mask với nhánh song sinh không mask, cùng cách xử lý reasoning cũ và cùng seed 1000:

- Qwen: `mask_w5_k10_strip` so với `strip`.
- Spark: `mask_w5_k10` so với `baseline`.

Hành động tham chiếu là việc nhánh song sinh đã làm; G5 chỉ lưu tên tool, không lưu tham số. Có hai thước đo:

- **Đọc thêm:** nhánh mask gọi Read ở trạng thái mà nhánh song sinh không gọi.
- **Cờ `rereads_elided`:** một lần Read nêu tên một file bị che. Cờ này bật dễ hơn khi càng nhiều file bị che, kể cả khi
  nhánh song sinh cũng đọc lại file đó.

| Hành động của nhánh song sinh | Qwen: trạng thái / đọc thêm / cờ | Spark: trạng thái / đọc thêm / cờ |
|---|---|---|
| Edit, `old_string` (theo Edit ghi ở P5) chỉ còn trong kết quả bị che | 1 / 1 / 1 | 2 / 2 / 2 |
| Edit, `old_string` vẫn hiện | 4 / 2 / 2 | 8 / 0 / 0 |
| Edit, P5 không sửa ở trạng thái này nên không xét được nguồn | 5 / 4 / 4 | – |
| Edit, không tìm thấy nguồn nguyên văn | 2 / 1 / 1 | – |
| Read (nhánh song sinh cũng đọc) | 21 / 0 / 13 | 13 / 0 / 9 |
| manage_prefabs | 11 / 5 / 5 | – |
| Khác (Bash, Glob, find…) | 13 / 7 / 6 | 40 / 21 / 19 |
| run_tests | 8 / 0 / 0 | 4 / 1 / 1 |
| Câu trả lời kết thúc | 2 / 0 / 0 | 2 / 0 / 0 |
| Nhánh song sinh bị cắt ở 8 192 token, không có hành động để so | 5 / 3 / 2 | 7 / 7 / 6 |
| View chưa có stub (lượt < 10) | 5 / 0 / 0 | 1 / 0 / 0 |

Cách đọc:

- Không tính các lượt bị cắt, nhánh mask đọc thêm ở **20 trạng thái (Qwen)** và **24 (Spark)**. Trạng thái mà Edit kế tiếp
  chắc chắn cần nội dung bị che chỉ có **1 (Qwen)** và **2 (Spark)**. Với Qwen, nếu cả 5 trạng thái không xét được đều là
  bị che thì cũng chỉ lên tới 6/20.
- **Edit mất đi:**
  - Qwen: nhánh song sinh sửa ở 14 trạng thái, nhánh mask chỉ sửa ở 4. Trong 10 trạng thái mất Edit, chỉ 1 trạng thái chắc
    chắn là do nguồn bị che.
  - Spark: 10 → 5. Spark không đọc lại khi nguồn còn hiện (0/8), nhưng vẫn bỏ Edit ở 3 trạng thái như vậy.
- 13/34 (Qwen) và 9/37 (Spark) lần bật cờ `rereads_elided` rơi vào trạng thái mà nhánh song sinh cũng gọi Read. Vì vậy
  tỷ lệ 44–52% của G5 phóng đại phần đọc lại do mask gây ra.
- Spark còn hay đọc bằng Bash, mà cả hai thước đo đều không thấy. Số của Spark là cận dưới.

**Nguyên nhân của phần đọc thêm không bắt buộc chưa tách được.** Có ba ứng viên:

- Mọi stub đều mời "Call Read again if you need it".
- Số file bị "mất" hẳn khỏi view (mọi kết quả Read của file đều bị che).
- View ngắn làm model kém chắc chắn hơn.

Số file mất có đi cùng với đọc thêm, nhưng yếu. Không tính lượt bị cắt, đọc thêm ở lượt < 20 là:

| Model | ≤ 2 file mất | ≥ 3 file mất |
|---|---|---|
| Qwen | 2/13 | 2/6 |
| Spark | 2/11 | 10/23 |

Ở các lượt sau thì gần như phẳng: Qwen ở lượt ≥ 35 là 2/6 khi mất 3–5 file và 6/20 khi mất ≥ 6 file. Mẫu nhỏ, chỉ là gợi ý.

## 2. Đếm token khớp với G5

- **Spark:** tokenizer HF khớp `prompt_tokens` của Ollama. Tỷ số trung vị là 0,999 (baseline) và 0,998 (mask).
- **Qwen:** template thêm khoảng 24 token mỗi message (bình phương tối thiểu trên 231 dòng G5, sai số p90 là 212 token).
  Mô phỏng cộng thêm số này cho Qwen.
- **Độ dài prompt dưới mask bản 1 khớp cỡ với G5.** G5 đo được mask còn 0,36 (Qwen, so với `strip`) và 0,44 (Spark) độ
  dài prompt, trung bình trên 77 trạng thái. Mô phỏng ra 0,39 và 0,40 ở các lượt có view đầy đủ trên 40k token. Hai tập
  lượt khác nhau nên chỉ so được cỡ.

## 3. Đường đánh đổi trên mọi lượt P5

Mọi mask dùng W = 5, K = 10. Mọi quyết định chỉ dựa vào các lượt đã xong ở lần dời ranh giới gần nhất. Đã kiểm: không có
lần nào view mất tính tiền tố bên trong một khối, ở mọi chính sách.

- `v1`: `ContextView(obs_window=5, compact_every=10)` của repo, giữ reasoning cũ như P5.
- `v2_keep` ("không bao giờ mất file"): chỉ che ba loại kết quả:
  - kết quả tìm kiếm (Glob, find_gameobjects, read_console, Bash liệt kê);
  - các lần run_tests và validate_script cũ, trừ lần gần nhất;
  - kết quả nội dung đã bị một lần đọc sau của cùng file phủ hết.
- `v2_b16k`, `v2_b8k`: như `v2_keep`, nhưng nếu nội dung giữ lại trước ranh giới vượt 16k / 8k token thì che các file lâu
  nhất chưa được chạm tới trước.

Thời gian GPU là mô hình, không phải số đo:

- decode theo đường G4 trên PC của từng model;
- prefill 4 500 token/giây, tính từ message đầu tiên khác với view trước (phần đầu giống nhau được cache);
- **hành động giữ nguyên như P5**: không tính lượt đọc lại, không tính việc model nghĩ ít hơn khi view ngắn.

| Qwen | View / đầy đủ (mọi lượt) | View / đầy đủ (đầy đủ > 40k) | File mất (trung bình) | Lượt ≥ 3 file mất | Edit cần nội dung bị che | Thời gian GPU / đầy đủ |
|---|---|---|---|---|---|---|
| full | 1 | 1 | 0 | 0% | 0 / 83 | 1 |
| v1 | 0,60 | 0,39 | 3,40 | 47% | 5 / 83 | 0,89 |
| v2_keep | 0,89 | 0,84 | 0 | 0% | 0 / 83 | 1,03 |
| v2_b16k | 0,77 | 0,62 | 1,43 | 21% | 0 / 83 | 0,98 |
| v2_b8k | 0,67 | 0,47 | 2,43 | 37% | 0 / 83 | 0,93 |

| Spark | View / đầy đủ (mọi lượt) | View / đầy đủ (đầy đủ > 40k) | File mất (trung bình) | Lượt ≥ 3 file mất | Edit cần nội dung bị che | Thời gian GPU / đầy đủ |
|---|---|---|---|---|---|---|
| full | 1 | 1 | 0 | 0% | 0 / 17 | 1 |
| v1 | 0,63 | 0,40 | 3,65 | 55% | 3 / 17 | 0,84 |
| v2_keep | 0,94 | 0,91 | 0 | 0% | 0 / 17 | 1,00 |
| v2_b16k | 0,81 | 0,63 | 1,81 | 30% | 0 / 17 | 0,92 |
| v2_b8k | 0,72 | 0,50 | 2,79 | 39% | 1 / 17 | 0,88 |

Cách đọc:

- **Giữ mọi file thì không còn gì để tiết kiệm.** `v2_keep` chỉ bớt 6–11% view và không bớt thời gian GPU (1,03 và 1,00),
  vì mỗi lần dời ranh giới phải đọc lại phần prompt phía sau stub đầu tiên.
- **Không có bữa trưa miễn phí.**
  - Phần tiết kiệm đến từ việc che nội dung file `.cs`: chúng chiếm 68% (Qwen) và 87% (Spark) số ký tự Read, và cũng là
    nơi phần lớn Edit nhắm vào (65/84 và 13/17).
  - Mỗi chính sách bớt khoảng 10–16% view cho mỗi file mất.
  - Che theo "lâu nhất chưa chạm tới" chỉ hiệu quả hơn v1 chút ít.
- **Phần lợi cơ học của mask nhỏ.** Ngay cả v1, khi giữ nguyên hành động, chỉ bớt 11% (Qwen) và 16% (Spark) thời gian GPU,
  trước khi trừ lượt đọc lại.
- **Lợi lớn của mask nằm ở hành vi.**
  - Theo G5, ở các lượt không đọc lại và chọn cùng tool với baseline, reasoning trung bình giảm 72% với Spark nhưng chỉ
    10% với Qwen.
  - Trung vị tỷ số là 0,6 ở cả hai model, và số đo của Qwen lẫn với `strip`. Bằng chứng về khác biệt giữa hai model vì vậy
    còn yếu.
  - Đó cũng là những view làm mất nhiều file nhất.

## 4. Hệ quả

1. **Bỏ "ghim là sửa được".** Phần đọc lại bắt buộc mà ghim xử lý được chỉ là một phần nhỏ. Ghim tới mức hết mất file thì
   cũng hết luôn phần tiết kiệm.
2. **Không đưa mask vào Step 11.**
   - Lợi cơ học khoảng 11–16%.
   - Lợi hành vi chưa chắc với Qwen.
   - Cái giá đã thấy: Edit mất 14 → 4 (Qwen) và 10 → 5 (Spark).
3. **Còn một câu hỏi mở.** Một view vừa phải (`v2_b16k`) với stub không mời đọc lại có giữ được phần nghĩ ít hơn mà không kéo
   theo đọc thêm không? Chỉ phát lại mới trả lời được: chạy các trạng thái G5, so `v1`, `v2_b16k` có stub trung tính, và
   `v1` có stub trung tính để tách tác dụng của câu mời.
   - Nếu chỉ dùng cho Spark thì chính sách view khác nhau theo model. Đó là biến nhiễu cho H3, phải khai báo.
4. **C1/C2 không phụ thuộc kết quả này**, vì chúng không cần mask. C2 nhắm 8/15 Edit hỏng do khoảng trắng của Qwen; C1 có
   lợi nhỏ. Vẫn cần chạy episode thật để đo.
5. **Cập nhật báo cáo khác.** Kết quả này thay cho mục 3.3 và bước 4 ("mask bản 2 có ghim") của
   `g5-replay-analysis-2026-12-10.md`, và cho hạng 2 của `reread-notes-finetune-directions-2026-12-10.md`.

## Giới hạn

- Mô phỏng là phản thực tế với hành động giữ nguyên. Nó không biết model sẽ đọc lại hay nghĩ ít hơn bao nhiêu dưới một view
  mới.
- Mẫu G5 gồm các trạng thái được chọn (`pre_cut`, `pre_edit`, `late`), không đại diện cho mọi lượt. 77 trạng thái mỗi model
  nên mọi tỷ lệ ở mục 1 chỉ là số đếm.
- Hành động tham chiếu là nhánh song sinh hỏi lại ở seed 1000, không phải lượt ghi ở P5. Nguồn của Edit được xét qua Edit ghi
  ở P5, và chỉ khi P5 cũng sửa ở trạng thái đó.
- Cả "đọc thêm" lẫn "file mất" chỉ tính Read. Nội dung đến từ Bash `cat`/`grep` và `manage_prefabs` không được tính.
- Phân loại Bash (liệt kê hay nội dung) dựa vào lệnh đầu tiên sau `cd … &&`, có thể sai với lệnh ghép phức tạp.
