# NEWPLAN: cải tiến lớp agent của harness Leaf cho model 4B trong game Unity

Viết ngày 2026-12-13, sau khi chủ dự án đổi trọng tâm. Bản này thay ma trận F0–F4 của Step 11/12 trong PLAN.md
(PLAN.md giữ làm lịch sử). Đây là đồ án môn NLP: phần đóng góp chính nằm ở lớp agent, gồm kiểm soát suy nghĩ, gọi tool,
thoát vòng lặp, quản lý context và suy luận. Phần riêng của Unity vẫn phát triển tiếp, làm nền cho lớp agent.

## 0. Tóm tắt

- **Câu hỏi:** một lớp agent được thiết kế lại, cộng thông tin miền Unity, giúp model 4B sửa lỗi game Unity tốt hơn
  harness Leaf gốc (paper FrogNano) bao nhiêu? Mỗi thành phần tác động qua cơ chế nào?
- **Cách làm:**
  - 12 task dev là sân tập: đọc log, sửa harness, chạy lại, tối đa hai vòng.
  - Đóng băng harness.
  - Thi một lần trên 30 task test và một nhóm task giữ riêng: Leaf gốc so với harness của nhóm, với Qwen3.5-4B và
    FrogNano-4B.
- **Đã có:** bản v2 (kiểm soát suy nghĩ, Edit chịu lệch thụt dòng, chạy test trước lượt 1, đếm token đúng). Bản v3
  (ghi chú giá trị đã lưu, ghi chú bám chết) đã code và test, chưa commit.
- **Tín hiệu sớm:** lần đầu chạy thật F4 (khoanh vùng xuyên code và asset) trên 6 task asset: giải được 5/6 (v1 với F2, seed 0: 3/6).
  Trong đó có `a3-max-override`, task đã trượt cả 4 lần ở loop pilot và thăm dò sàn (P5 từng giải được 1 lần).
  - Ở hai task A3, mục số 1 trong danh sách của F4 chính là phần ghi đè sai trong scene. Nhờ chạy test trước lượt 1, danh
    sách này nằm ngay trong đề bài, và lần sửa đầu tiên trúng đúng chỗ ở lượt 6 và lượt 11.
  - So với baseline, có tới năm thứ khác nhau: F4, chạy test trước lượt 1, Edit chịu lệch thụt dòng, nhánh rescue, và
    phần cứng. Lại mới 1 seed, nên chưa kết luận được.
- **Thiết kế kỳ thi có ba nhánh** (mục 5): Leaf gốc, Leaf-Unity cộng F4 với lớp agent tắt, và harness đầy đủ. Như vậy tách
  được phần đóng góp của lớp agent, tức phần NLP, khỏi phần đóng góp của tool Unity và F4.

## 1. Vì sao lớp agent là chỗ đáng cải tiến

Paper FrogNano cho thấy chỉ đổi harness đã đưa Qwen3.5-4B từ 8,3% lên 37,2% trên SWE-bench Verified. Với model nhỏ,
phần lớn thất bại không phải vì model "không biết", mà vì vòng lặp agent bỏ phí lượt, phí token, hoặc mất dấu.

Các chủ đề của lớp agent đều là chủ đề NLP:
- điều khiển chuỗi suy luận (reasoning tokens, vòng lặp suy nghĩ);
- độ bền của tool calling (tham số sai, lệch định dạng);
- quản lý context dài;
- phản tỉnh và lập kế hoạch của agent.

## 2. Phân tích dữ liệu đã có

Nguồn:
- loop pilot, nhánh `baseline` của Qwen3.5-4B: F2, 12 task dev × 3 seed, 36 episode;
- thăm dò sàn FrogNano-4B: 12 episode;
- thăm dò sàn Qwen3.5-2B: 12 episode;
- lần chạy thử v2;
- quét log ngày 2026-12-13, trên 48 episode và 1.782 lời gọi tool.

### 2.1 Kết quả tới nay

| Model | Harness | Giải sạch | Ghi chú |
|---|---|---|---|
| Qwen3.5-4B | v1, F2 | 18/36 (asset 6/18, code 12/18) | 7, 5, 6 theo seed |
| FrogNano-4B | v1, F2 | 7/12 (6/12 nếu chỉ tính lần chạy đầu) | Một lần Ollama dừng vì lặp token rồi được chạy lại |
| Qwen3.5-2B | v1, F2 | 1/12 | Dưới sàn 2/12, đã loại |
| Qwen3.5-4B | v2, F2, 1 task | 1/1 | Lần chạy thử, c1-no-jump |
| Qwen3.5-4B | v2, F4, 6 task asset | **5/6** (v1 F2 seed 0: 3/6) | Lần dev đầu tiên chạy F4 thật. Ở A3, mục số 1 của F4 là đúng chỗ lỗi. Task trượt, `a3-run-override`: F4 chỉ đúng chỗ, model sửa phần ghi đè nhưng đặt sai giá trị (9 thay cho 4,5 của prefab), rồi bám vào `RedCharacter.cs` tới hết 50 lượt; bộ phát hiện lặp dừng và chốt lượt 7 lần |
| Qwen3.5-4B | **v3** (v2 + F4 + ghi chú giá trị, ghi chú bám chết, sửa tham số tool), **vòng dev 1**, 12 task, seed 0 | **11/12** (asset 6/6, code 5/6). v1 F2 seed 0: 7/12 | Trung vị: 12 lượt (v1: 33), 11 lượt để giải (v1: 21), 7,3k ký tự suy nghĩ (v1: 29,6k), context cao nhất 18,5k token (v1: 49k). Tool lỗi 2,4% (v1: 4,9%). Không lượt nào bị cắt. Task trượt, `c1-spike-normal`: F4 xếp đúng file lên đầu, model đọc file rồi lạc sang tìm layer trong scene suốt 50 lượt, không sửa gì |
| Qwen3.5-4B | v3 + M4 (dàn ý file YAML lớn) + M3b (nhắc chạy test), **vòng dev 2**, 12 task, seed 0 | **11/12** (asset 6/6, code 5/6) | Trung vị 8 lượt để giải (vòng 1: 11), 119 s agent (vòng 1: 144 s). Dàn ý bật 6 lần, lời nhắc chạy test 4 lần, ghi chú bám chết 1 lần (lần sửa tiếp theo trúng file lỗi). Không thấy hại. Vẫn trượt `c1-spike-normal` |
| FrogNano-4B | cùng cấu hình vòng dev 2, 12 task, seed 0 | **11/12** (asset 5/6, code 6/6). v1 F2 (thăm dò sàn): 7/12 (asset 2/6) | Trung vị 28 lượt (v1: 48), 20 lượt để giải (v1: 31), context cao nhất 31k token (v1: 51k), tool lỗi 2,1% (v1: 4,1%). Lượng suy nghĩ gần như không giảm (30k so với 31k ký tự). Task trượt, `a2-generate-range`: ghi chú giá trị bật 4 lần nhưng giá trị trong scene (100) trùng với initializer, nên ghi chú không chỉ ra chỗ lệch; model không sửa scene |
| Qwen3.5-4B | Leaf gốc (A0), chạy thử 1 episode, c1-no-jump | 1/1 | Sửa "mù" (không chạy được test) trong 11 lượt; chấm được sau khi chuyển sang thư mục output ngắn |

### 2.2 Model trượt vì đâu (23 lần trượt của Qwen-4B và FrogNano)

| Loại | Số lần | Thuộc nhóm cải tiến |
|---|---|---|
| Lượt nghĩ lặp tới hết 8192 token, episode chết | 8 | M1, kiểm soát suy nghĩ |
| Không tìm ra file lỗi, tìm ra mà không sửa, sửa nhầm tầng hoặc sửa sai | khoảng 13 | M6 (F4, ghi chú giá trị), M3 (bám chết) |
| Sửa làm hỏng thứ khác, hoặc đạt xanh rồi tự phá | khoảng 2 | M5, suy luận |

### 2.3 Số đo của lớp agent

| Vấn đề | Số đo | Ý nghĩa |
|---|---|---|
| Edit thất bại | **50/176 lần gọi (28%)**, gần như tất cả do lệch khoảng trắng | Mỗi lần thất bại tốn ít nhất một lượt |
| `manage_prefabs` lỗi | 36/245 (15%). 22 lần là "No object X": model đưa tên component (ví dụ `RedCharacter`) vào chỗ cần tên object | Tool Unity dễ gọi sai |
| Lượt nghĩ bị cắt | 8/36 episode Qwen-4B; 9/11 lần trượt của Qwen-2B | Một lượt hỏng làm chết cả episode |
| Bám chết một file | 7/8 episode asset hết lượt; quy tắc phát hiện bật ở 8/18 episode thất bại, 0/18 episode giải được | Thất bại ở cấp episode |
| Lặp y hệt lời gọi cũ | 1,5% số lời gọi | Nhỏ, ưu tiên thấp |
| Context lúc cao nhất | trung vị 51k token, 90% episode dưới 80k, tối đa 92k (giới hạn 123k) | Chưa chạm trần, nhưng làm chậm mỗi lượt |
| Đọc file lớn (> 20k ký tự) | 66 lần, chiếm **29% toàn bộ chữ tool trả về**; riêng YAML scene/prefab chiếm 18% | Context phình chủ yếu vì đọc file lớn |
| Kết quả `run_tests` | trung bình 249 ký tự, 1% chữ tool trả về | Không cần nén |

## 3. Kiến trúc: sáu nhóm thành phần quanh vòng lặp Leaf

Vòng lặp Leaf giữ nguyên. Các thành phần bọc quanh nó:
- **lớp client** quyết định mỗi lượt được hỏi thế nào;
- **lớp môi trường** thêm thông tin vào kết quả tool.

Ràng buộc:
- không thêm tool;
- chỉ dùng đúng 7 tool Unity cố định;
- mọi ghi chú gắn vào kết quả tool, không thêm tin nhắn user, để giữ prompt cache;
- harness không bao giờ đọc đáp án của task (`expected.json`, thư mục `solution`).

| Mã | Nhóm | Thành phần | Trạng thái | Chỉ số |
|---|---|---|---|---|
| **M1** | Kiểm soát suy nghĩ | Nhánh `rescue`: bộ phát hiện lặp dừng lượt nghĩ lặp, rồi hỏi lại với nghĩ tắt kèm ghi chú rút từ suy nghĩ của chính model; lượt chốt lặp lại lời gọi cũ thì được hỏi thêm một lần | v2, đã gộp | Số lượt bị cắt hoặc bị dừng; token suy nghĩ mỗi episode |
| | | Coi lần Ollama dừng vì lặp token là lượt bị cắt, không âm thầm chạy lại cả episode | v2 | Số lần dừng |
| | | Đếm token cho stream bị đóng sớm | v2 | Sai số token |
| **M2** | Gọi tool chắc hơn | Edit chịu lệch thụt dòng: áp đúng chỗ và báo cho model | v2; trên c1-no-jump, 4 episode v1 có 5 lần Edit thất bại, lần chạy thử v2 có 0 | Tỷ lệ Edit thất bại |
| | | **Sửa tham số tool Unity:** tên component thì đổi thành object đang giữ nó; đường dẫn prefab sai thì gợi ý đường gần nhất. Đọc hết 22 lỗi "No object" trước, vì thông báo lỗi có thể đã liệt kê object đúng. Chỉ tự sửa với thao tác đọc; với thao tác ghi (`modify_contents`) thì chỉ gợi ý | **Cần làm** | Tỷ lệ `manage_prefabs` lỗi; số lần tự sửa |
| **M3** | Thoát vòng lặp | Ghi chú bám chết, theo quy tắc đã kiểm offline: 3 lần test trượt liên tiếp và ít nhất 70% lần sửa dồn vào một chỗ | v3; thử lại trên log cho đúng 8/18 và 0/18 | Số episode hết lượt; hành động ngay sau ghi chú |
| | | Chặn lời gọi lặp y hệt | Tuỳ chọn | Tỷ lệ lặp |
| **M4** | Quản lý context | **Rút gọn kết quả đọc file lớn:** YAML scene/prefab lớn trả về dàn ý (object, component, số dòng) và một đoạn ngắn, kèm cách đọc tiếp đúng chỗ. Không bao giờ cắt lần đọc có offset/limit | **Chỉ làm sau vòng 1, nếu dữ liệu ủng hộ.** Chưa episode nào trượt vì context, và lời giải A3 bằng Edit trên `Play.unity` cần đúng các dòng gốc. Trước khi làm, kiểm offline xem các Edit thành công có lấy `old_string` từ một lần đọc lớn không | Context lúc cao nhất; thời gian model mỗi lượt; số lần rút gọn |
| **M5** | Suy luận của agent | Chạy test trước lượt 1, kết quả đặt dưới đề bài | v2 | Lượt chạy test đầu tiên |
| | | Ghi chú tự phản tỉnh khi test vẫn trượt sau khi sửa | Tuỳ chọn, ưu tiên thấp | |
| **M6** | Nền Unity | F4 bật mặc định: khoanh vùng xuyên code và asset bằng đồ thị code–asset | Có sẵn; offline đúng ở vị trí đầu 4/6 task asset, trong top 5 ở 6/6 | Lần sửa đầu có trúng file lỗi không |
| | | Ghi chú giá trị đã lưu: khi model sửa C# có nhắc tới một field, hoặc khi xem prefab, cho biết prefab, scene hay phần ghi đè trong scene đặt giá trị đó ở đâu | v3; thử lại trên log: chỉ đúng file lỗi ở 13/16 episode asset thất bại. Ở A3, F4 cộng chạy test trước lượt 1 đã chỉ đúng chỗ từ lượt 0, nên dev khó đánh giá thêm ghi chú này; tác dụng có thể nằm ở A2, nơi F4 xếp code lên đầu | Như trên. Theo dõi số lần bật ở task code |

Lời giải thích cho từng thành phần (vì sao có thể giúp):
- **M1:** với model nhỏ, khi đã rơi vào vòng lặp thì nghĩ thêm cũng không ra. Dừng sớm và bắt hành động thì giữ lại được
  episode. Trần tác dụng nhỏ: `cap_p95` chỉ cứu được 2 trong 8 cặp bị cắt.
- **M2:** model 4B hiểu đúng việc cần làm nhưng diễn đạt lời gọi tool sai một chút. Harness bắt và sửa những lỗi định dạng
  chắc chắn vô hại, rồi báo lại, để không phí lượt.
- **M3:** lỗi bám chết là lỗi ở cấp episode, không phải một lượt nghĩ dài. Nên can thiệp bằng một thông tin đúng lúc, không
  cắt suy nghĩ.
- **M4:** bớt chữ thừa thì mỗi lượt xử lý prompt nhanh hơn, và model ít bị phân tán. Có giúp giải nhiều task hơn không thì
  phải đo, vì với Qwen việc che bớt context từng không giúp.
- **M6:** lỗi asset nằm ở tầng mà tool không cho thấy. Đưa đúng thông tin tầng vào đúng lúc model đang nhìn vào nó.
- **F4 trên task code:** offline, F4 kém F3 ở task code (đúng ở vị trí đầu 3/6 so với 4/6), và trỏ nhầm ở `c2-chest-range`.
  Bật F4 mặc định vì vậy có thể hại task code. Vòng dev 1 chạy đủ 6 task code để kiểm.

## 4. Luật làm việc

1. **Dev để lặp, test để thi.**
   - Chỉ sửa harness dựa trên 12 task dev, tối đa hai vòng.
   - Tập test và nhóm giữ riêng chỉ chạy một lần, sau khi đóng băng.
2. **Chấm vòng dev bằng cơ chế, không bằng tỷ lệ giải.** Nhiễu giữa các seed là 5–7/12. Câu hỏi cho mỗi thành phần: nó
   bật bao nhiêu lần, loại lỗi nó nhắm có giảm không, và lượt ngay sau đó model làm gì.
3. **Nhóm task giữ riêng.** Tập test không có lỗi ghi đè trong scene, nên phải sinh 12–18 task A2/A3 mới:
   - dùng object và field khác dev;
   - khoá bằng mã băm trước khi chạy agent nào;
   - không chạy gì trên nhóm này trước kỳ thi, kể cả bộ khoanh vùng hay phát lại ghi chú offline.
4. **So sánh công bằng.** Mọi nhánh chạy với cùng model, cùng task, cùng seed và cùng giới hạn (50 lượt, 1800 s, 8192
   token mỗi lượt). Phần cứng chia theo model, không chia theo ngày: mọi nhánh của Qwen3.5-4B chạy trên Colab L4, mọi
   nhánh của FrogNano-4B chạy trên PC.
5. **Ghi hết:**
   - mọi vòng sửa, kể cả vòng không có tác dụng;
   - mỗi lần chạy lưu commit hash (hoặc bản diff nếu chưa commit);
   - `run_matrix` từ chối chạy nếu harness lấy nhầm từ thư mục khác.
6. **An toàn:**
   - GPU dưới 85 °C;
   - không đụng tiến trình khác trên PC;
   - token Colab chỉ nằm trong file riêng;
   - chạy dài chỉ khi chủ dự án đồng ý.

## 5. Thiết kế kỳ thi

> **Bản gọn (chủ dự án, 2026-12-13 15:20, "phương án A và chạy từng model riêng"):** 1 seed mỗi task thay vì 2;
> hai model chạy lần lượt (Qwen3.5-4B rồi FrogNano-4B), không song song, vì chạy song song làm GPU bận 96 %, hai
> model thay nhau nạp và GPU lên 83–84 °C mà không nhanh hơn. A0 chỉ chạy với Qwen3.5-4B. Bằng chứng cho từng
> thành phần lấy từ log A2 (số lần bật, kết quả episode), không chạy bỏ bớt thêm. Ngưỡng tạm dừng GPU 82 °C.
> Tổng: Qwen 30 A2 + 30 A1 + 5 + 5 giữ riêng + 30 A0 = 100 episode; FrogNano 70 episode; ước tính khoảng 17 giờ.
> Ngưỡng tạm dừng hạ xuống 80 °C từ FrogNano A1 (14/12 01:41), vì với 82 °C một yêu cầu dài vẫn đẩy GPU lên 85–86 °C;
> 11 episode A1 đầu của FrogNano chạy với 82 °C (bản ghi ở `ex/_f-a1-pause82-record`). Ngưỡng nhiệt không đổi
> kết quả của model, chỉ đổi thời gian chờ.
> Harness `1735579` (BTD-v2): code như `06f1d2c`, chỉ đổi `seeds_per_task`. Hai lần chạy bị dừng giữa chừng (ngưỡng
> 72 °C; 2 seed song song) để riêng ở `ex/_aborted-*`, không dùng cho kết quả.
> Bộ chấm sửa hai lỗi ở `5e11273` (đích `"*"` của rr-test-a1-groundcheck-ref; thư mục chấm sót lại), không đụng lớp
> agent; chỉ 6 episode có lỗi chứa "reference solution" được chạy lại (14/12 04:19–04:58).
> Kết quả và phân tích: `docs/reports/exam-analysis-2026-12-14.md`.

Ba nhánh:
- **A0, Leaf gốc:** harness của paper, không có tool Unity.
- **A1, Leaf-Unity + F4, lớp agent tắt:** có 7 tool Unity và F4, nhưng không có M1–M5 (không rescue, không Edit tự sửa
  thụt dòng, không chạy test trước lượt 1, không các ghi chú mới). Đây cũng là phương án dự phòng nếu Leaf gốc không chạy
  được.
- **A2, harness đầy đủ:** M1–M6.

Ba phép so:
- A1 so với A0: phần đóng góp của tool Unity và F4;
- A2 so với A1: **phần đóng góp của lớp agent, tức phần NLP**;
- A2 so với A0: tổng cộng.

| Phần | Nhánh | Model | Task | Seed | Episode |
|---|---|---|---|---|---|
| Chính | A0, A1, A2 | Qwen3.5-4B, FrogNano-4B | 30 test | 2 | 360 |
| Tổng quát hoá | A1, A2 | 2 model | 5 task giữ riêng (2 A3, 3 A2; `tasks/redrunner-heldout`) | 2 | 40 |

Chọn 3 nhánh × 2 seed thay cho 2 nhánh × 3 seed: cùng 360 episode, nhưng bootstrap theo 30 task thì seed thứ ba thêm ít
thông tin hơn một nhánh thứ ba.

**Chỉ số cho A2 so với A1, chốt trước** (task asset có thể không còn chỗ để tăng tỷ lệ giải):
- tỷ lệ giải;
- số lượt để giải xong;
- tỷ lệ tool lỗi;
- số lượt nghĩ bị cắt;
- token suy nghĩ mỗi episode.

- **Thời gian (chỉ PC, chủ dự án chốt 2026-12-13):** Colab chỉ chạy được model, còn Unity vẫn chạy trên PC, mà RAM của
  PC là chỗ nghẽn, nên không dùng Colab.
  - Ở v3, một episode gồm: dựng dự án và mở Editor khoảng 89 s, agent khoảng 180 s (model khoảng 90 s), chấm khoảng
    124 s.
  - Phần chấm chặn luôn worker của episode đó. Chạy 3 episode cùng lúc thay vì 2 thì phần chấm của episode này chồng lên
    phần agent của episode khác, nhanh hơn khoảng 45%.
  - Kỳ thi bắt đầu với `max_workers: 3`, theo dõi RAM và lỗi hạ tầng trong 30 phút đầu, có lỗi thì quay về 2.
  - Ước lượng: khoảng 16–20 giờ với 3 episode cùng lúc, khoảng 24–30 giờ với 2.
- **Thống kê:**
  - ghép cặp theo (model, task, seed);
  - hiệu tỷ lệ giải, với CI 95% bootstrap theo task;
  - McNemar cho các cặp lệch nhau.
- **Phân tích theo thành phần (phần NLP).** Số lần một thành phần bật trong log chỉ mang tính mô tả. Bằng chứng mạnh hơn
  là các phép so offline đã có: phát lại quy tắc bám chết trên log, đếm số Edit được tự sửa thụt dòng, và nhánh rescue
  trong `replay_states`. Từ log của nhánh A2, không tốn thêm episode:
  - mỗi thành phần bật bao nhiêu lần, và sau đó ra sao;
  - token suy nghĩ;
  - context lúc cao nhất;
  - tỷ lệ tool lỗi;
  - số lượt để giải xong.
- **Bỏ bớt từng thành phần:** chỉ làm nếu còn thời gian, và chỉ trên nhóm giữ riêng (ví dụ bỏ F4 và ghi chú giá trị).

## 6. Lịch (mặc định hạn chót 17/12; điều chỉnh khi chủ dự án cho ngày chính xác)

| Ngày | Việc | Máy |
|---|---|---|
| **D1, 13/12** | Xong lần chạy F4 trên 6 task asset. Đọc 22 lỗi "No object" rồi viết M2, có bộ đếm. Chạy thử Leaf gốc 1 episode trên RedRunner. Sinh và khoá nhóm task giữ riêng. **Vòng dev 1:** harness v3 (M1–M3, M5, M6), Qwen-4B, đủ 12 task dev × 1 seed, khoảng 1,5–2 giờ; 6 task code dùng để kiểm F4 và ghi chú giá trị có gây hại không. | PC |
| **D2, 14/12** | Phân tích vòng 1 theo cơ chế. **Vòng dev 2 chỉ để tách lỗi:** tắt từng tuỳ chọn để tìm phần gây hại, không thêm tính năng mới. M4 chỉ làm nếu kiểm offline ủng hộ. Chạy FrogNano trên dev. **Đóng băng harness:** gộp BTD-v2 vào BTD, push, ghi hash. | PC, Colab |
| **D3, 15/12** | Kỳ thi phần Qwen3.5-4B: A0, A1, A2 × 30 task test × 2 seed, trên Colab L4. | Colab |
| **D4, 16/12** | Kỳ thi phần FrogNano-4B, cùng thiết kế, trên PC. Nhóm task giữ riêng. | PC (và Colab nếu rảnh) |
| **D5, 17/12** | Phân tích, viết báo cáo: kết quả chính, phân tích từng thành phần, ví dụ trajectory trước và sau. | – |

## 6b. Trước kỳ thi: khởi động lại PC và chạy song song hai model

Chủ dự án chọn khởi động lại PC trước kỳ thi (2026-12-13). Máy đã chạy liên tục từ 1/12: nhân Windows và driver giữ
khoảng 7,3 GB, riêng vùng không đẩy được xuống ổ đĩa là 5,75 GB (bình thường dưới 1 GB). RAM khả dụng chỉ còn 1–3 GB, nên
không chạy thêm Unity được.

1. Đợi FrogNano trên dev và phần kiểm 6 task giữ riêng chạy xong, khoảng 13:30–14:00.
2. Đóng băng harness: commit code v3 trên BTD-v2 rồi push. Chờ chủ dự án duyệt.
3. Chủ dự án khởi động lại PC.
4. Sau khi khởi động lại:
   - mở Docker Desktop; kiểm `docker images` có `leaf-unity-headless:3`;
   - kiểm Ollama chạy được: `ollama ps`, `ollama list`;
   - kiểm RAM khả dụng.
5. Chạy kỳ thi bằng `phase0/runs/exam-configs/run-exam.sh`, mỗi model một tiến trình, mỗi tiến trình một dải cổng và một
   thư mục Unity riêng:
   - Qwen: `6500-6599`, `ue2`;
   - FrogNano: `6600-6699`, `ue3`.

   Mỗi tiến trình chạy lần lượt A2, A1, A0. Script từ chối chạy nếu harness còn thay đổi chưa commit.
6. Trong 30 phút đầu, theo dõi:
   - RAM khả dụng;
   - `ollama ps`: cả hai model phải nằm trên GPU cùng lúc, tổng khoảng 14,7/16,3 GB;
   - lỗi hạ tầng.

   Nếu RAM dưới 1 GB hoặc có lỗi hạ tầng, tạm dừng một tiến trình rồi chạy tuần tự.

## 7. Rủi ro và cách xử lý

| Rủi ro | Cách xử lý |
|---|---|
| Leaf gốc không chạy được trên RedRunner (chưa từng chạy) | Kiểm ngay D1. Nếu không được thì A1 thành mốc so sánh chính |
| Ghi chú giá trị làm lạc hướng task code (có bật ở vài task code) | Vòng dev 1 gồm cả task code; theo dõi lượt sau mỗi ghi chú. Nếu hại thì chỉ bật khi field có giá trị khác giữa các tầng |
| Học thuộc dev (6 task A2/A3 dùng chung prefab `RedRunner`) | Nhóm task giữ riêng dùng object và field khác; ghi chú không chứa tên riêng của RedRunner |
| Hết giờ máy hoặc Colab không có L4 | Ưu tiên phần Qwen-4B. Cắt nhóm task giữ riêng trước, rồi mới cắt nhánh |
| GPU nóng | Giữ ngưỡng 72/62 °C. Đỉnh hiện tại 72–74 °C, xa ngưỡng 85 °C |
| Kết quả F4 chỉ đẹp trên 1 seed | Không kết luận từ dev; kỳ thi là nơi kết luận |

## 8. Cần chủ dự án quyết

1. Hạn chót chính xác. Mặc định 17/12.
2. Commit và push: code v3 (BTD-v2), PLAN.md, NEWPLAN.md.
3. Dùng Colab cho vòng dev 2 và kỳ thi.
4. Thiết kế kỳ thi: 3 nhánh × 2 seed (đề xuất) hay 2 nhánh × 3 seed.

## 9. Sản phẩm cuối

- Code harness đã đóng băng trên BTD, kèm commit hash, cấu hình và lệnh chạy.
- Báo cáo kiểu bài NLP:
  - bài toán;
  - kiến trúc sáu nhóm thành phần;
  - kết quả so với Leaf gốc;
  - phân tích từng thành phần;
  - ví dụ trajectory;
  - giới hạn.
- Dữ liệu: trajectory, kết quả chấm, các script phân tích.

## 10. v4 (từ 14/12): phát triển tiếp sau kỳ thi

Chủ dự án (14/12): "tôi muốn phát triển, đừng quan tâm đến ngày, báo cáo là việc của tôi". Nhánh `BTD-v4`, worktree
`unity-Harness-v4`, tách từ `BTD` ở `769c056`. Danh sách cải tiến P1–P8 và bằng chứng: `docs/reports/exam-analysis-2026-12-14.md`.

**Luật của v4:**
- Mỗi cải tiến là một tuỳ chọn mới trong `unity.*`, mặc định tắt. Không đổi ý nghĩa của các tuỳ chọn cũ (`tool_repair`, …),
  để cấu hình A2 của kỳ thi vẫn chạy lại đúng như cũ (seed 2, so sánh).
- 30 task test và 5 task giữ riêng đã "dùng rồi": các cải tiến lấy từ lỗi trên chúng, nên không được dùng chúng để đo v4.
  Cần (a) task dev mới có đúng các dạng lỗi P1–P7 nhắm tới (tham chiếu, thiếu component, object nằm trong prefab, tên
  layer, danh sách GUID), và (b) một bộ giữ riêng mới, kiểm bằng gate và khoá mã băm **trước** lần chạy model đầu tiên của v4.
  Sinh task và chạy model chỉ khi chủ dự án đồng ý.
- Kiểm offline trước (phát lại log kỳ thi, unit test), rồi kiểm cơ chế trong Unity thật bằng lời gọi tool có kịch bản
  (không model), rồi mới chạy model.

**Thứ tự:** P2 (gợi ý khi tool lỗi) → P4 (GUID ra đường dẫn, tên layer/tag) → P3 (frame đầu của exception) → P6 (bế tắc)
→ P1 (thứ hạng F4) → P5 (tự chạy test, so sánh test trượt) → P7 (hàm gọi ngầm).

**Chỉ số cho P2:** tỉ lệ lời gọi `manage_*` lỗi mà lời gọi `manage_*` kế tiếp thành công. Mốc từ log kỳ thi: Qwen A2 19/49
(39 %), Frog A2 8/16 (50 %), A1 8/12 ở cả hai model (67 %, ít lỗi hơn vì ít dùng `manage_*`).

### 10.1 Một lượt cải tiến rồi chạy 1 seed (14/12)

Chủ dự án (14/12): "hãy phân tích về hướng cải tiến tốt nhất rồi chạy 1 seed thôi. cải tiến 1 lượt rồi chạy, ta có nhiều
thời gian để cải tiến nhưng ít thời gian để chạy".

**Hướng chọn.** 19/19 episode A2 trượt đều chết vì không tới được chỗ lỗi (F4 trúng top 5 ở 13/30 task, offline), trong khi
chính project chứa đủ dữ liệu để chỉ ra chỗ đó. Bài học từ pretest: thông tin đặt sẵn ở bước 0, ngay trong kết quả tool,
thì model dùng; lời nhắc thì model bỏ qua. Vì vậy v4 dồn vào **kiểm project với chính nó**, hiện ngay dưới kết quả
`run_tests` (pretest cũng vậy), thay vì thêm lời nhắc. P6, P7 (lời nhắc) và P5 (tốn 25–60 s Unity mỗi lần) hoãn.

**Đã làm** (`frognano/harness/leaf_unity/consistency.py`; cờ mới, mặc định tắt; cấu hình `configs/v4-full.yaml`):

| Cờ | Nội dung | Nhắm vào |
|---|---|---|
| `error_hints` (P2) | Gợi ý cho lời gọi `manage_*` lỗi mà `tool_repair` bỏ qua | 94/95 lời gọi lỗi trong kỳ thi có gợi ý (trước: 4/95) |
| `consistency` (P1, P3, P4) | Mục "Checks of the project against itself" trên danh sách F4 khi có test trượt: frame đầu của exception (định dạng Unity `(at Assets/...:N)`, v1 không đọc được) cùng trường rỗng trên dòng đó; object được nêu tên trong lỗi so với các object cùng tên gốc và cùng script (cờ, tag, layer, component, tham chiếu khác ≥80 % đồng loại, ≥3 đồng loại); asset được nêu tên bị thiếu khỏi danh sách nơi các asset anh em có mặt (kèm dòng cần thêm); tên layer/tag trong C# và YAML mà TagManager không định nghĩa; tên tham số/state Animator không controller nào có; event có người nghe mà không ai phát; method của lớp con thiếu lời gọi mà các lớp anh em đều có (chỉ hiện khi khớp từ của báo lỗi); fileID treo. Thêm: frame Unity làm seed cho F4; F4 bỏ điểm "bất thường" mà phần lớn object cùng tên gốc đều có; sau Edit/Write một file YAML, báo tham chiếu mới trỏ vào hư không | 9/10 task Qwen A2 trượt |
| `read_annotations` (P4) | Read file YAML: tên file của mỗi GUID, tên của mỗi `m_Layer`; Read file C#: chú thích dòng dùng tên layer/tag không tồn tại | `a4-generation-list`, `m-list-saw`, `cc-ground-layer` |

**Kiểm offline** (`phase0/runs/v4-consistency-2026-12-14/`; *trong mẫu*: luật được viết khi đã xem lỗi của 30 task này):

| | 30 task test | 12 task dev | project sạch |
|---|---|---|---|
| Mục kiểm đặt chỗ lỗi ở dòng 1 | **22** (asset 17/18, code 5/12) | 0 (lỗi giá trị A2/A3, ngoài phạm vi) | không có dòng nào |
| F4 v1: fine_hit@1 / @5 | 8 / 13 | 7 / 9 | |
| F4 v4: fine_hit@1 / @5 | 10 / 13 | 7 / 9 (không lùi) | |
| Mục kiểm dòng 1 **hoặc** F4 v4 top 5 | 25 | | |
| Dòng sai hướng (cũng hiện trên project sạch) | 0 | 0 (không dòng nào) | |

Probe Unity có kịch bản, không model (`phase0/runs/v4-probe-consistency-2026-12-14/`): pretest thật hiện frame và mục kiểm
trên danh sách F4; Read `GroundCheck.cs` và `Generation Settings.asset` có chú thích; Edit chèn fileID sai bị báo ngay.
Read có chú thích ở 32 % lần Read của kỳ thi, thêm khoảng 100 ký tự mỗi lần. Unit test: `tests/test_consistency.py`
(18), `tests/test_error_hints.py` (9); bộ test đầy đủ không có lỗi mới (71 lỗi môi trường Windows có sẵn ở `BTD`).

**Chỉ số cơ chế cho lần chạy** (đặt trước khi chạy):
- Kết quả: số task giải được (reward và lời giải sạch) so với A2 của kỳ thi trên cùng task, McNemar chính xác.
- Định vị: `fine_hit@5` của chỗ agent sửa; số episode có mục kiểm ở pretest (`leaf_extension.consistency.runs > 0`) và
  trong đó số episode agent sửa đúng chỗ mục kiểm nêu.
- Chuyển hoá: trong các task mục kiểm trúng ở dòng 1, tỉ lệ giải được (đo việc model dùng thông tin, tách khỏi việc tìm ra nó).
- P2: tỉ lệ lời gọi `manage_*` lỗi mà lời gọi kế tiếp thành công (mốc Qwen A2 39 %).
- Chi phí: số lượt trung bình, ngữ cảnh đỉnh, thời gian mỗi episode (mục kiểm tốn 1–2 s mỗi lần chạy test).

**Lần chạy (14/12).** Theo lời chủ dự án ("chạy 1 seed thôi", ít thời gian chạy): một seed, Qwen3.5-4B, `configs/v4-full.yaml`,
F4, nhánh vòng lặp rescue, trên **30 task test của kỳ thi**, so với seed A2 của kỳ thi (`ex/q-a2`). Đây là đo **trong mẫu**:
luật v4 được viết sau khi đọc lỗi trên chính 30 task này, nên kết quả cho biết model có dùng được thông tin mới hay không
(chuyển hoá), chứ không cho biết v4 tổng quát hoá. Bộ task mới và FrogNano để sau, nếu chủ dự án muốn. Script:
`phase0/runs/v4-run-2026-12-14/run-v4.sh` (smoke 2 task trước, rồi 30 task; harness chưa commit nên diff và file mới được
lưu cạnh log trước khi chạy; không sửa worktree khi đang chạy). Ngưỡng GPU 80 °C như kỳ thi.

**Kết quả (14/12, 10:47–12:29, `ex/q-v4`; bảng đầy đủ `phase0/runs/v4-run-2026-12-14/compare-v4.md`).** Trong mẫu.

| Qwen3.5-4B, 30 task test, 1 seed | A1 | A2 (kỳ thi) | **V4** |
|---|---|---|---|
| Giải (reward 1) | 14 | 20 | **26** |
| Lời giải sạch | 14 | 19 | **24** |
| Số lượt trung bình / đến khi giải (trung vị) | 32,5 / 18 | 30,5 / 19 | **23,8 / 13** |
| Ngữ cảnh đỉnh (trung vị) | 47,6k | 27,2k | **21,1k** |
| Agent sửa đúng chỗ (fine_hit@5) | 10 | 17 | **21** |
| `manage_*` lỗi rồi gọi kế tiếp thành công (P2) | | 19/49 (39 %) | **11/18 (61 %)** |

- V4 so với A2, McNemar chính xác: theo giải 6/0, p = 0,031; theo lời giải sạch 6/1, p = 0,125. V4 so với A1: 12/0.
- Sáu task chuyển sang giải: `a4-generation-list`, `cc-ground-layer`, `m-list-saw` (ba task trong kỳ thi không nhánh nào giải), `a5-ground-tag` (kỳ thi: chỉ Frog A2 giải), `c3-reset-event` (có hồi quy; kỳ thi: A1 của Qwen giải, báo cáo kỳ thi xếp là nhiễu lấy mẫu), `c3-score-event` (mục kiểm offline không trúng task này: chưa giải thích được, coi như may). Không task nào A2 giải mà V4 trượt; `c3-terrain-reset` vẫn giải nhưng thêm hồi quy (model chỉ sửa `TerrainGenerator.cs`, đúng file mục kiểm nêu; hồi quy do bản sửa của nó).
- Phần quy được cho v4: trong 22 task mục kiểm (offline) đặt chỗ lỗi ở dòng 1, A2 giải 13, V4 giải 18; 8 task còn lại: 7 và 8.
- Lần sửa đầu tiên nằm trong file mà dòng đầu của mục kiểm nêu: 18/22 episode có mục kiểm ở pretest; 4 episode còn lại (đều giải được) sửa lần đầu bằng `manage_components` theo tên object, không có đường dẫn file để so.
- Thời gian mỗi episode: trung vị 344 s (A2 kỳ thi 444 s), trung bình 415 s (542 s). Không episode nào chạy lại lần 2 (A2 kỳ thi: 1, `a1-groundcheck-ref`).
- Bốn task còn trượt:
  - `a4-water-trigger`, `m-chest-water`, `m-start-water-coin`: model tới đúng object nhưng **không sửa được đúng chỗ**: Edit `m_IsTrigger: 0` khớp 14–99 chỗ nên model dùng `replace_all` và làm hỏng file; hoặc không đặt được tham chiếu tới component trong cùng prefab (fileID cục bộ).
  - `a1-groundcheck-ref`: model không đụng tới prefab; nó chỉ thêm kiểm tra null trong `RedCharacter.cs` (đúng kiểu "near miss" của task). Mục kiểm nêu trường đang rỗng nhưng không nêu giá trị nên đặt (object `Ground Check` trong cùng prefab).
  - Hướng của lượt sau: đưa lời gọi sửa đúng một object (và ứng viên cho trường tham chiếu rỗng), chặn `replace_all` hàng loạt trên YAML.
- Nhiễu đã thấy: dòng `EndScreen.Start ... does not call Find()` hiện ở `c3-reset-event` (thông báo lỗi sau khi sửa có "end screen"). Model không sửa file UI nào (chỉ `GameManager.cs`); 3 hồi quy `Terrain_StaysAhead` đến từ bản sửa `GameManager.cs` của nó.
- 30/30 pretest hiện đủ, không episode nào lỗi hạ tầng. Baseline: A2 kỳ thi chạy ở `1735579`; v4 tách từ `769c056`, chỉ khác ở phần sửa bộ chấm (`evaluator.py`, `grading.py`, `run_matrix.py`) cộng các cờ v4. Không có chạy FrogNano và không có bộ task mới: kết quả này chưa nói gì về tổng quát hoá.

### 10.2 FrogNano v4 và lượt cải tiến 2 (v5, 14/12)

- FrogNano-4B, cùng cấu hình v4 (`ex/f-v4`): **28/30 giải, 27 sạch** (A2 kỳ thi 21/20; McNemar 9/2, p = 0,065). Mất 2 task A2 giải được: `a1-chest-coin-ref` (ghi `{fileID: 114112487321861638}` thiếu guid, đúng lỗi Qwen ở `m-chest-water`) và `a5-chest-event` (tự thêm lời gọi `OnChestOpened()` thừa, rương thả xu hai lần). `m-start-water-coin` giải nhưng có hồi quy do `replace_all` như Qwen. Phân tích: `phase0/runs/v4-run-2026-12-14/frog-error-review.md`.
- Hai model sai cùng ba cơ chế (`replace_all` trên dòng YAML chung; thiếu giá trị tham chiếu nguyên văn; lỗi mới sau thay đổi của chính model không được truy ra), khác ở mức độ: Qwen nhanh hơn (bước đến khi giải trung vị 13 so với 29) nhưng không gỡ được; Frog gỡ được nhiều hơn nhưng tốn lượt (181 lượt sau khi đã qua hết test, 30 episode).
- v5 (`edit_guidance.py`, `configs/v5-full.yaml`), 5 cờ mặc định tắt: `unity.yaml_edit_guard`, `unity.finding_fixes`, `unity.strict_checks`, `unity.new_failure_note`, `unity.pass_note`. Tắt hết thì mục kiểm giống hệt v4 (43/43 task, so với code v4 dựng lại từ snapshot). Kiểm offline: 14/14 lệnh sửa trong mục kiểm đúng; phát lại Edit đã ghi: chặn `replace_all` ở water-trigger, m-start-water-coin, a4-chest-trigger, cho qua a5-ground-tag; probe Unity 5 task đúng như thiết kế. Chi tiết và lựa chọn chạy: `phase0/runs/v5-round2-2026-12-14/README.md`. Chưa chạy model với v5.

### 10.3 Chạy v5, cả hai model (14/12 tối)

- `configs/v5-full.yaml`, 1 seed mỗi model, 30 task test, trong mẫu; mức tạm dừng GPU 75 °C (80 °C để GPU nằm ở 83–85 °C, lượt đầu bị dừng lúc 17:20 và chạy lại). Kết quả: `phase0/runs/v5-round2-2026-12-14/v5-results.md`; bản trong repo, kèm bảng mọi phiên bản từ Leaf gốc: `docs/reports/harness-v4-v5-results-2026-12-14.md`.
- Qwen: A2 20/19 → v4 26/24 → **v5 27/27**; bước TB 30,5 → 23,8 → 15,0; thời gian/episode (trung vị) 442 → 344 → 275 s. Frog: 21/20 → 28/27 → **29/28**; bước TB 35,8 → 28,5 → 18,7; 538 → 516 → 363 s. v5 vs v4 (giải): Qwen 4/3, Frog 2/1 (nhiễu 1 seed); v5 vs A2: p = 0,039 (Qwen), 0,021 (Frog).
- Cả 6 task trượt ở v4 (Qwen 4, Frog 2) đều giải; 5 nhờ lệnh sửa trong mục kiểm, `a5-chest-event` của Frog do lấy mẫu. Mất: `c3-coin-collider` ở cả hai model (mồi F4 "duplicate BoxCollider2D" trên `Coin Rigidbody2D.prefab`, không do v5), Qwen `a4-generation-list` (chép nhầm fileID) và `a5-ground-tag` (vòng đọc 50 lượt, không sửa), Frog `a1-coin-extra-collider` có hồi quy.
- Hướng lượt sau: mồi F4 component trùng mà script dùng cả hai; ghi chú sau Edit nêu fileID đúng; block_scan kèm Fix và ngắt vòng đọc; bộ task mới để đo tổng quát hoá.
- Quy công (`analyze-v5.md`, chia theo có/không Fix ở pretest, định trước khi chạy): 12 task có Fix: Qwen 8 → 12, Frog 11 → 12, mọi Fix được chép nguyên văn (11/11, 12/12); 18 task không Fix: Qwen 18 → 15, Frog 17 → 17. Tức phần tăng là `finding_fixes`; `pass_note` an toàn (55/55 episode có ghi chú kết thúc sạch) và giảm lượt thừa; `new_failure_note` chưa thấy lợi ích (5 lần, không lần nào được hoàn tác đúng); `yaml_edit_guard` hầu như không được dùng (0 lần từ chối); `strict_checks` không có bằng chứng.
