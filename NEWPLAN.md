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
