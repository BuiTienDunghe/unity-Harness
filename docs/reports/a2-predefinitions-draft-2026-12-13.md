# Định nghĩa chốt trước cho v2, Step 11 và Step 12 (dự thảo để chủ dự án ký, 2026-12-13)

> **Đã bị thay thế một phần (2026-12-13):** chủ dự án đổi trọng tâm sang cải tiến harness trực tiếp (PLAN.md, "Quyết
> định đã chốt"). Quy tắc "v2 là lần chỉnh cuối" (mục 5) và ma trận F0–F4 của Step 11/12 không còn áp dụng. Bản này
> giữ nguyên làm hồ sơ; các định nghĩa đo (mục 2–4, 6–8) vẫn dùng được cho kỳ thi.

**Mục đích:** chốt các định nghĩa và quy tắc dưới đây **trước khi có dữ liệu v2**. Đây là bước A2 trong lộ trình của
`docs/reports/review-synthesis-2026-12-13.md`.

**Phải công bố trong luận văn, hai quyết định hậu kiểm:**
1. Cổng 2 được định nghĩa lại sau khi đã thấy ô F2 của loop pilot.
2. Loop pilot đã chọn `cap_p95` cho Step 11 theo đúng quy tắc chốt trước (PLAN.md, bước 10c). Sau khi cổng 2 trượt, v2
   thay `cap_p95` bằng nhánh `rescue` (mục 5), và đề xuất so pilot v2 với `baseline` thay vì với `cap_p95`.

Ngoài phần ghi ở đây, `docs/go-no-go-proposal.md` giữ nguyên. Khi chủ dự án ký bản này, phần cổng 2 sẽ được chép
sang file đó.

## 1. Bộ model (đã chốt 2026-12-13)

- **Qwen3.5-4B:** model chính.
- **FrogNano-4B:** đối chứng post-training.
- ~~**Qwen3.5-2B:** đối chứng kích thước cho H3.~~ Bị loại 2026-12-13 theo luật sàn bên dưới (kết quả ở cuối mục này).
- **Spark-X2.6-4B:** chỉ còn trong loop pilot, làm nghiên cứu trường hợp.

**Thăm dò sàn** (`phase0/runs/probe-qwen-family-2026-12-13/`):
- Mỗi model chạy 12 task dev × 1 seed, ở F2, với vòng lặp P5 có edit feedback, harness commit `d5bddb2`, trên PC.
- Qwen3.5-2B được giữ nếu giải được **ít nhất 2/12**. Nếu không, H3 được báo cáo là chạm sàn ở độ khó của RedRunner.
- Lần thăm dò chạy Qwen3.5-2B ở Q8_0, vì llama.cpp b12800 không đọc được metadata `rope.dimension_sections` trong GGUF của
  Ollama, nên không lượng tử hoá lại được. Q8_0 chính xác hơn Q4_K_M, nên kết quả thăm dò là cận trên. Nếu chạm sàn ở Q8_0
  thì Q4_K_M cũng sẽ chạm sàn.
- Nếu 2B qua sàn: hoặc tải trọng số gốc `Qwen/Qwen3.5-2B` để lượng tử hoá Q4_K_M (cần chủ dự án cho phép tải), hoặc giữ
  Q8_0 và ghi rõ đây là một biến gây nhiễu cho H3.
- FrogNano-4B không có ngưỡng loại; lần thăm dò chỉ để biết thời gian và số lượt.

**Kết quả thăm dò (chạy 2026-12-13, harness BTD `9e1557a`, code harness giống `d5bddb2`):**
- Qwen3.5-2B giải được **1/12**, dưới sàn. Chủ dự án quyết định loại ngày 2026-12-13. H3 được báo cáo là chạm sàn ở độ khó
  của RedRunner. Luật sàn không đổi sau khi thấy kết quả.
- Ghi chú đi kèm, không dùng để đổi kết luận:
  - 9/11 lần trượt là lượt nghĩ bị cắt, tức thất bại quy cho harness theo cổng 2 ở mục 2;
  - nhưng ở cả 9 episode đó model chưa từng sửa file lỗi, và 56% lệnh Edit của nó thất bại.
- FrogNano-4B: 7/12; 6/12 nếu chỉ tính lần chạy đầu, vì một lần bị Ollama dừng ("token repeat limit reached") rồi được
  chạy lại. Qwen3.5-4B ở loop pilot được 18/36 (7/5/6 theo seed). Với n = 12, hai model không phân biệt được.
- Chi tiết: `phase0/runs/probe-qwen-family-2026-12-13/RUN.md`, `probe_analysis.py`, `probe-analysis.json`.

## 2. Cổng 2 (thay các mục tương ứng trong `go-no-go-proposal.md`)

**Giữ nguyên:**
- sàn task dễ ≥ 20%, cận dưới CI > 0;
- trần ≤ 80%, chung và riêng trên task asset;
- lỗi hạ tầng ≤ 5%;
- tiêu chí verifier.

**Thay mới:**

| Tiêu chí | Định nghĩa mới | Ngưỡng |
|---|---|---|
| Thất bại quy cho harness | Episode thất bại thuộc ít nhất một loại: lượt nghĩ bị cắt (`max_tokens_per_turn`, kể cả lượt Ollama dừng vì lặp token, `early_abort: token_repeat_limit`); lỗi tool (lần test cuối dừng ở lỗi biên dịch do gọi thành viên không tồn tại, hoặc ≥ 3 lần gọi tool không có); hỏng asset (`corrupted_assets` khác rỗng); hết giờ | ≤ 30% số episode thất bại, **tính riêng cho từng model** |
| Kẹt (hết lượt, 10 lượt cuối không có thay đổi nào) | Không còn là ngưỡng. Báo cáo theo model × F | – |
| Thông lượng | Bỏ ngưỡng 300 s mỗi episode. Thay bằng tổng số giờ máy được duyệt cho Step 11. Đề xuất ≤ 55 giờ L4, hoặc giờ tương đương nếu chạy trên phần cứng khác. Cách tính: 1,5 lần dự báo. Với 2 model, Step 11 gồm 5 F × 2 model × 12 task × 3 seed = 360 episode; ở 330–430 s mỗi episode (đo ở loop pilot và thăm dò sàn) là khoảng 33–43 giờ. Bản trước đề xuất 90 giờ, tính cho 3 model | Nếu dự báo vượt: giảm số seed, không giảm số điều kiện F |
| Liều F (mới, bắt buộc báo cáo) | Số lần gọi `run_tests` mỗi episode và lượt chạy test đầu tiên, theo model × F | Nếu trung vị dưới 2 lần mỗi episode, kết luận về F của model đó phải ghi là "liều thấp" |

**Cần chủ dự án quyết trước khi ký (cổng 2):**
- **Đếm "lượt nghĩ bị cắt" theo cách nào.** Với nhánh `rescue`, lượt bị cắt được chốt và episode chạy tiếp, nên gần như
  không episode nào còn kết thúc ở `max_tokens_per_turn`. Đếm theo lý do kết thúc thì tiêu chí này gần bằng 0 do chính
  cách thiết kế. Hai lựa chọn:
  - (a) theo lý do kết thúc, như trên;
  - (b) theo sự kiện, đề xuất chọn: episode thất bại có ít nhất một lượt bị cắt hoặc bị dừng (bản ghi trong `commits`
    hoặc `thinking_cutoffs`, kể cả `token_repeat_limit`).
- **Liều F và lần chạy test trước lượt 1.** Đề xuất: lần chạy `pretest` được báo cáo riêng (mỗi episode có tối đa 1 lần);
  ngưỡng "liều thấp" chỉ tính các lần model tự gọi `run_tests`.

## 3. H1: thêm baseline khoanh vùng asset không dùng đồ thị

**Lý do:** F3 chỉ xét code, nên trên lỗi asset nó luôn được 0. So F4 với F3 ở lỗi asset vì vậy gần như hiển nhiên.

**Baseline `B-asset`:**
- Lấy các định danh trong phản ví dụ (tên test, keypoint, violated, expected, actual), tách bằng cùng hàm
  `tokenize_identifier` mà F4 dùng.
- Tìm các token đó trong mọi file YAML dưới `Assets/`.
- Xếp hạng các cặp (file, object, field) theo tổng TF-IDF của các token khớp.
- Không có đồ thị và không có PageRank.

**Phép đo H1:**
- So F4 với `B-asset` và F4 với F3, trên task asset.
- Chỉ số: `fine_hit@1` và `fine_hit@3`, ground truth lấy từ `expected.json`.
- Chạy **một lần**, với code đã khoá (mục 6).

## 4. H2: biên độ tương đương cho vế "code không khác"

- Biên độ: **±15 điểm** `clean_success`, gộp các model, ghép cặp theo task và seed.
- Từ 2026-12-13 chỉ còn 2 model để gộp (mục 1), nên khoảng tin cậy rộng hơn dự tính ban đầu. Biên độ giữ nguyên;
  nếu CI không lọt vào biên độ thì ghi là "không khẳng định được tương đương", như dưới đây.
- Phép kiểm: TOST, α = 0,05 mỗi phía, bootstrap theo task.
- Nếu CI 90% của hiệu F4 − F3 trên task code nằm trọn trong [−15; +15], kết luận là tương đương. Nếu không, ghi "không
  khẳng định được tương đương". Không được đọc kết quả đó thành "không khác".
- Dự đoán ghi trước:
  - trên task override (nhóm A2/A3 giữ riêng, mục 7), F4 − F3 > 0;
  - trên C2, F4 − F3 có thể âm, vì ở dev, F4 đã trỏ nhầm vào field prefab trên `c2-chest-range`.

## 5. Quy tắc dừng lặp harness

1. **v2 là lần chỉnh harness cuối.**
   - Thành phần (đã code trên nhánh `BTD-v2`, chưa push, chưa chạy episode nào; commit được ghi lúc khoá; cấu hình
     `configs/redrunner-unity-128k-v2.yaml`, chạy với `run_matrix --loop-arm rescue`):
     - R1, `unity.pretest`: chạy test một lần trước lượt 1, kết quả đặt dưới đề bài theo đúng điều kiện F;
     - R5, `unity.edit_reindent`: Edit chỉ lệch thụt dòng một khoảng cố định thì được áp, và kết quả nói rõ;
     - nhánh vòng lặp `rescue` (từ `BTD-rescue-only`, commit `288ced1`, đã gộp 2026-12-13):
       - chỉ can thiệp khi lượt bị cắt thật ở `max_tokens_per_turn`, hoặc khi `LoopDetector` mặc định thấy lặp đoạn;
       - lượt đó được hỏi lại với nghĩ tắt (`commit_on_cut`);
       - nếu lượt chốt lặp một lời gọi đã có kể từ lần sửa project gần nhất, nó được hỏi thêm một lần
         (`commit_avoid_repeats`);
     - `model.repeat_abort_as_cut`: lượt bị Ollama dừng vì lặp token là một lượt bị cắt, không phải lỗi để chạy lại cả
       episode; SDK không gửi lại request đó;
     - đếm token: stream bị đóng sớm có `completion_tokens_est` (đếm bằng tokenizer của run).
   - R2 (chốt vẫn cho nghĩ một ít) chỉ đưa vào nếu phát lại trạng thái ủng hộ.
2. **Quy tắc quyết định của pilot v2**, chốt trước khi chạy:
   - cận dưới CI 95% của hiệu gộp so với `cap_p95` lớn hơn −0,15;
   - thất bại quy cho harness ≤ 30% ở từng model.
   - **Cần chủ dự án quyết trước khi ký:** quy tắc trên được viết khi bộ model còn Spark. FrogNano-4B chưa từng chạy
     `cap_p95`, và Spark đã rút, nên không có `cap_p95` để so cho FrogNano. Đề xuất thay bằng:
     - so v2 với nhánh `baseline` (vòng lặp P5) ở F2, 12 task dev × 3 seed, ghép cặp theo (model, task, seed), gộp 2 model
       (72 cặp);
     - cận dưới CI 95% của hiệu (v2 − baseline) lớn hơn −0,15;
     - Qwen3.5-4B đã có đủ 36 episode `baseline` (loop pilot). FrogNano-4B mới có seed 0 (thăm dò sàn), cần chạy thêm
       24 episode `baseline` (seed 1–2, khoảng 2,2 giờ trên PC).
     - Chỉ tính lần chạy đầu của mỗi episode. Ở thăm dò sàn, FrogNano `c1-spike-normal` seed 0 giải được ở lần chạy thứ
       2, sau khi lần đầu bị Ollama dừng; theo luật này nó là một lần thất bại (lượt bị cắt).
     - Theo mục 8, mỗi cặp phải chạy trên cùng loại phần cứng: baseline của Qwen3.5-4B chạy trên Colab L4 (giới hạn
       3000 s), của FrogNano-4B trên PC (1800 s). Vậy v2 của Qwen-4B chạy trên L4, v2 của FrogNano chạy trên PC, hoặc
       chạy lại baseline trên phần cứng của v2.
3. **Nếu một model vẫn trượt sau v2:** không làm v3. Kết quả F của model đó được ghi là "giới hạn bởi harness" và chỉ dùng
   để mô tả, không dùng cho kết luận xác nhận.
4. **Sau khi khoá** (ghi commit hash, kể cả `code_asset_graph.py`):
   - chỉ được sửa lỗi làm hỏng episode (crash, sai định dạng output);
   - mỗi lần sửa phải giống nhau ở mọi F, được ghi lại, và các ô bị ảnh hưởng phải chạy lại.

## 6. Thời điểm dùng tập test

- Không chạy gì trên 30 task test trước Step 12.
- **Ngay trước Step 12:** chạy offline bộ khoanh vùng F3, F4 và `B-asset` một lần trên tập test, bằng code đã khoá. Đây là
  phép đo H1.
- Nếu sau đó buộc phải sửa bộ khoanh vùng, phải chạy lại và công bố cả hai kết quả.

## 7. Nhóm task A2/A3 giữ riêng

- **Kích thước:** 12–18 task.
- **Cách sinh:** bằng `scripts/redrunner_tasks.py`, với object và field mới, không trùng 6 task A2/A3 của dev.
- **Bản sửa gần đúng** phải mô phỏng đúng các lỗi nhầm tầng đã thấy trong log:
  - sửa giá trị khởi tạo trong C#;
  - sửa prefab thay vì override;
  - sửa prefab gốc thay vì bản sao trong block.
- **Kiểm định:** qua đủ cổng P3, cộng chạy test nhìn thấy trên mọi biến thể (như E3).
- **Khoá:** băm và khoá trước khi agent nào chạy.
- **Báo cáo:** tách riêng khỏi 30 task test, và ghi rõ đây là tổng quát hoá trong cùng họ lỗi với dev.

## 8. Phần cứng và cấu hình phục vụ model

- Mỗi model chạy mọi điều kiện F trên cùng một loại phần cứng.
- Mỗi phép so chỉ dùng một cấu hình phục vụ.
- `OLLAMA_NUM_PARALLEL` được quyết lúc khoá v2, sau khi đã đo. Nếu đổi:
  - giới hạn thời gian chuyển sang theo lượt hoặc theo token;
  - mọi ô phải chạy lại.

## 9. Ngoài phạm vi trừ khi chủ dự án mở lại

- Adaptive recovery (thử lần hai khi kẹt, khởi động lại).
- Dynamic tool routing.
- Tool mới.

Fine-tune là một track riêng, đã mở ngày 2026-12-12.

---

**Chủ dự án duyệt:** ______________________ **Ngày:** ______________

Ghi chú khi duyệt (mục nào đổi, đổi thế nào):
