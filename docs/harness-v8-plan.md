# Kế hoạch harness v8: lỗi nhiều chỗ và hành vi game (2026-12-25)

Trạng thái: **mục 0 đã chốt tối 25/12/2026; mục 0.2b chốt sau cùng.** Chỗ nào mục 1-7 khác mục 0 thì theo mục 0. Nối tiếp [bug-set-v3-design.md](bug-set-v3-design.md) và
[kết quả v7](reports/v7-ket-qua-2026-12-25.md).

## 0. Quyết định đã chốt (tối 25/12/2026)

**Nguyên tắc:** việc máy đo được thì harness tự làm; suy đoán thì harness chỉ gợi ý và ghi rõ là đoán; việc cần hiểu ý định thì model làm.
Phép đo thì chắc, kết luận rút ra từ phép đo thì chưa chắc.

**Model chỉ có 4 công cụ:** đọc, tìm, sửa, chạy test. Các công cụ Unity qua MCP vẫn còn, nhưng chỉ harness dùng.

| # | Harness làm | So với v7 |
|---|---|---|
| | **A. Trước khi model bắt đầu** | |
| 1 | Lưu bản gốc, mở Unity, chạy test | Đã có |
| 2 | Chọn một test trượt để làm trước | Mới |
| 3 | Đưa một gói ngắn theo mục 0.1 | Có một phần |
| | **B. Mỗi khi model sửa** | |
| 4 | Kiểm ngay file còn hợp lệ và biên dịch được không | Mới |
| 5 | Gọi sai API thì tự tra và đưa cách gọi đúng | Mới |
| 6 | Cần nối vật trong scene thì đưa sẵn mã số (`fileID`) | Có một phần |
| 7 | Hiểu ý khi model gọi nhầm tên công cụ (`read_file`, `run_tests` trong Bash) | Mới |
| | **C. Sau mỗi lần chạy test** | |
| 8 | So với bản tốt nhất, lưu nếu tốt hơn; lỗi biên dịch xếp dưới mọi kết quả test | Mới |
| 9 | Chưa thấy tác dụng thì cất sửa đổi, sau này thử ghép | Mới, thay `undo_refuted` |
| 10 | Báo đúng một trạng thái hiện tại | Mới |
| | **D. Khi kết thúc** | |
| 11 | Dừng khi mọi test nhìn thấy đã xanh, nếu lúc đầu có test đỏ | Mới |
| 12 | Thử bỏ các sửa đổi thừa | Đã có |
| 13 | Lượt trước đã sửa được thêm test thì đi tiếp từ bản tốt nhất; chưa được gì thì làm lại từ đầu như v7 | Một phần mới |

Chưa có thiết kế, để riêng: lỗi mà không test nhìn thấy nào bắt được.

### 0.1 Harness gửi gì cho model

1. Luôn có: test nào đỏ, mong đợi gì, thực tế ra sao, **và trạng thái mà test đã tự ghi** (mục 0.2).
2. So sánh con số với các vật giống nó: đưa mọi phát hiện đạt ngưỡng chặt, tối đa 3. Chỉ nêu sự thật, không nói "đây là lỗi".
3. Game ném exception: đưa dòng lỗi, ô nào đang trống ở dòng đó, và câu "nguyên nhân có thể ở chỗ khác".
4. Không có gì chắc thì nói thẳng "chưa có gợi ý, hãy bắt đầu đọc từ test này".
5. Dòng nào đã chạy: chỉ hiện khi model mở đúng file đó. `idle_note` không được giục model về dòng này nữa.

Không gửi điều đoán. Danh sách "Likely locations" và so sánh code ("không gọi hàm X") tắt mặc định, giữ cờ để đo.

Số liệu (log Qwen3.5-4B + v7, 78 lỗi `exam-v7`, nhánh `BTD-logs`, lượt đầu):

| Loại gợi ý | Đúng | Ghi chú |
|---|---|---|
| So sánh con số kèm lệnh sửa | 15/15 bài | Cả 15 bài giải ngay lượt đầu, khoảng 3 bước. A2+ không có gợi ý này vẫn giải đủ 20 lỗi asset, nên ở bộ này nó chủ yếu tiết kiệm bước |
| So sánh code "không gọi hàm X" | 0/9 bài | Chủ yếu là vài câu sai lặp lại ở nhiều bài; ở `mp-dev-02` nó lại đúng |
| Danh sách 5 chỗ | 39/390 dòng, 36/78 bài có chỗ đúng | 12 bài model sửa nhầm file nằm trong danh sách. Chưa ai đo v7 khi tắt danh sách |
| Exception của game | 8/16 bài | |
| Dòng đã chạy | 6/22 bài | |

Quy tắc của việc 13: trong 9 bài Qwen được cứu nhờ lượt mới, 8 bài có lượt trước không sửa thêm được test nào, nên vẫn làm lại từ đầu như v7.

### 0.2 Cho model thấy hành vi

Làm theo thứ tự:
1. **Đưa trạng thái test đã ghi sẵn.** Test của cả hai game đã ghi `state` lúc trượt (tốc độ, máu, thời gian chờ, chạm đất); v7 đọc được nhưng không gửi.
   Đây chỉ là trạng thái lúc cuối, và chỉ có khi test được viết kiểu này.
2. **Model chọn hàm muốn xem khi chạy test.** Harness gắn lệnh ghi trên bản nháp, chạy lại test đỏ, trả về tối đa 6 dòng; dòng giống nhau thì gộp.
   Bắt đầu với hàm tính toán. Test đỏ hai lần mà kết quả không đổi thì harness nhắc model dùng cách này.

Bỏ cách để harness tự đoán hàm cần ghi (mục 3.2).
Đã thử ngoài Unity trên code sai LFM3 để lại ở `mp-dev-04`: `CanAttack(còn sống, chờ = 1.0) -> True` ở cả 5 tick, lộ ra cả điều kiện viết ngược lẫn thời gian chờ bị đặt lại.
Chưa thử trong Unity, chưa thử với va chạm, chưa biết LFM3 có dùng được không.

### 0.2b Chốt lại sau cùng (đêm 25/12/2026) - mục này thắng mọi mục khác

- **Bỏ mọi phần cho xem hành vi** (cả hai bước của mục 0.2). Lý do: phép thử trên một dòng code chưa cho thấy khác biệt (4/4 so với 3/4) và dễ overfit.
- **Bỏ "hỏi từng câu nhỏ" và "viết hành vi thành câu".** Lý do: rút ra từ một trường hợp.
- **Không cắt theo số bước.** Trong log Qwen + v7, cắt ở 25 bước có thể mất 6/73 bài.
- **Không mở lại Unity giữa hai lượt,** và không chấm điểm lượt đã bỏ.
- **Test tự chạy trong lúc model nghĩ.** Harness chỉ báo kết quả khi model qua một lượt không sửa gì, hoặc khi model tự gọi test.
- **Thử ghép chạy trong lúc model nghĩ.** Chạy lại test đang đỏ trước; khi test đó xanh mới chạy đủ bộ.
- **Mỗi lượt tối đa 15.000 token, không cắt theo giây** (chủ dự án chốt 26/12/2026). Thay cho mốc 60 giây chỉ dùng với LFM3: mốc đó
  phụ thuộc tốc độ máy, và cắt 19/50 lượt trong một chat của bài mp-dev-03. Lịch sử tối đa 116.000 token để vừa ngữ cảnh 131.072.
- **Không hoàn tác trong một chat** (`v8_off: [revert]`, chủ dự án chốt 26/12/2026). File giữ nguyên như model sửa; harness chỉ báo số đo.
  Lý do: LFM3 không hiểu vì sao code quay về như cũ và sửa lại y hệt (37 lần sau 30 lần hoàn tác). Harness vẫn chạy thử ở nền bản không có
  các sửa đổi chưa giúp gì, và chỉ báo kết quả nếu bản đó tốt hơn. Ngoại lệ: sau 3 lần sửa liên tiếp không
  biên dịch được, file vẫn quay về bản biên dịch được gần nhất. Chat mới bắt đầu như trước.
- **Không đóng bài khi test hiển thị xanh hết** (`v8_off: [green_stop]`, chủ dự án chốt 26/12/2026). Bài kết thúc khi model tự dừng, hoặc hết
  lượt hay hết giờ. Lý do: ở mp-dev-03, LFM3 đạt 8/8 nhưng một dòng sửa nhầm còn nằm lại; harness đã báo số đo của dòng đó ở lượt 11, rồi đóng
  bài trước khi model kịp xem lại. Harness không gỡ sửa đổi thừa (`green_minimality` tắt) và không có thông báo riêng để chỉ ra sửa thừa.
  Bản nộp là bản xanh gần nhất của model. Nếu model dừng khi test đang trượt, harness nộp bản xanh gần nhất đó.
- **Edit script khớp khi chỉ lệch khoảng trắng** (`v8/spacing.py`), nếu đoạn đó chỉ có một chỗ trong file. Phát lại log: nhận 14/14 lần Edit
  `.cs` từng bị từ chối vì khoảng trắng. 11 lần trong prefab khớp nhiều chỗ nên vẫn bị từ chối.
- **Edit khớp nhiều chỗ thì chọn bằng số dòng** (`v8/place.py`, chủ dự án chốt 26/12/2026). Số dòng lấy từ tham số mới `line`, hoặc từ số mà model
  chép vào `old_string` (`5718.   m_IsTrigger: 1`). Không có số thì harness không sửa gì, và nêu từng chỗ kèm dòng và tên vật. Harness không đoán.
  Lý do: ở mp-dev-02 LFM3 bị từ chối hai lần chỉ với số dòng, rồi dùng `replace_all`, đổi cả gai lẫn đồng xu và làm hỏng thêm một test.
- **Lọc sạch câu khuyên bảo của `edit_guidance` và gọn bàn giao chat mới** (chủ dự án chốt 26–27/12/2026):
  - `replace_all` bị chặn trên prefab liệt kê tối đa 12 chỗ kèm số dòng/tên vật và kết bằng ``Give the number as `line` to edit one of them.``; sau `replace_all` bỏ câu `If they should not have changed, set them back one by one.`.
  - Tin nhắn đầu mỗi chat tách ranh giới bằng `---` và nhãn `[harness]` (`Previous attempt record (not part of the bug report):`, `Current visible test result:`); `notebook()` chỉ giữ thay đổi đang còn trên đĩa (bỏ `Changes tested earlier, not in the files:`) và khử dòng trùng. Lý do: ở `v8-place` (`mp-dev-02` và `mp-dev-04`), LFM3 đọc nhầm phép thử sai ở chat trước thành nội dung của bug report.
  - Từ chối `Edit` khi `old_string == new_string` bằng `ERROR: old_string and new_string are the same; the file is unchanged.` thay vì báo `Edited ... (1 replacement)`.
- **Ba phần thêm sau khi đọc nghiên cứu** (chủ dự án chốt 26/12/2026; mỗi phần tắt riêng bằng `v8_off`). Chưa đo tác dụng lên số bài giải được.
  - `state_block`: cuối mỗi lượt gửi có một khối tạo mới: test, các thay đổi so với project ban đầu, file đã đổi sau lần đọc cuối. Khối không nằm
    lại trong chat. Lý do: khoảng 24/74 lần Edit bị từ chối dùng đoạn mà chính model đã thay. LFM3 trên Ollama dùng lại được cache: thêm dưới 1 giây
    ở 34.000 token. Nguồn: arXiv 2608.00808, 2612.21021.
  - `short_refusals`: Edit bị từ chối vì `old_string` không có trong file được gửi lại dưới dạng Read của các dòng mà lời từ chối đã in, kèm câu nói rõ
    đó là Edit bị từ chối. Lý do: 35/74 lần là gửi lại y hệt. Trajectory vẫn lưu lệnh gốc. Nguồn: arXiv 2608.23651 (bớt lặp, chưa thấy giải được thêm bài).
  - `saved_values`: khi Read một script, kèm giá trị mà prefab, scene và asset đã lưu cho các trường của script, và giá trị trong script nếu khác.
    Nguồn: arXiv 2609.27585 (đo trên câu hỏi đáp, có RedRunner).
- **Trả đủ kết quả test cho model** (chủ dự án chốt 26/12/2026; tắt bằng `v8_off: [full_report]`). Mọi giá trị test ghi lại, các hàm test nêu tên
  kèm số lần chạy, thông báo và stack đầy đủ của exception, và những gì test in ra. Sau mỗi lần sửa code, harness báo các dòng vừa sửa đã chạy
  bao nhiêu lần trong các test trượt. Chỉ có số đo, không có gợi ý.
- **Giới hạn mỗi bài giữ ở 30 phút như v7,** để so công bằng. Mức 20 phút mới là đề nghị; bản ghi có phút mà bài xanh, nên tính lại được.
- **Đổi thứ tự khóa đề thi:** viết v8 và thử trên 5 bài luyện trước, khóa 16 bài thi ẩn sau (chủ dự án: "test trên 5 bài vừa test v7 xem hơn 1/5 không thì sẽ xem xét test sâu hơn").
  Người soạn 16 bài phải là agent không thấy thiết kế và log của v8.

Code: `frognano/harness/leaf_unity/v8/`, cờ `unity.v8`, cấu hình `configs/v8-multi-place.yaml`. `unity.v8_off` tắt từng phần để đo riêng.

### 0.3 Chưa chốt

- **Mở chat mới sau mỗi lần chạy test:** làm thành cờ, so bật và tắt trên 5 bài luyện. Chat mới chỉ chứa điều đã đo, không chứa điều đoán.
- **v8 nhắm model nào:** LFM3 1,7B hay Qwen3.5-4B.
- **Đề kiểm xem v8 có kém đi không:** không dùng 20 lỗi của `exam-v7` nữa, vì log bộ đó đã dùng để thiết kế v8. Cần rút lỗi mới.
- **v7.1:** nhánh `BTD-logs` có log v7.1 (30/37 bài; v7 đạt 32/37 trên cùng 37 bài). Chưa biết v7.1 đổi gì.

**Vì sao đổi: v7 + LFM3 1,7B trên 5 bài luyện (25/12/2026, một seed) đạt 1/5.**

| Bài | Test nhìn thấy: đầu, tốt nhất, cuối | Vì sao trượt |
|---|---|---|
| 07 | 6/8, 8/8, 8/8 | Đạt |
| 04 | 7/8, 7/8, 7/8 | Tìm đủ 3 chỗ, viết ngược điều kiện |
| 05 | 0/14, 13/14, lỗi biên dịch | Gọi sai API; thông báo và ghi chú của v7 làm lạc |
| 02 | 13/14, 14/14, lỗi biên dịch | v7 gỡ nhầm nửa đúng; model sửa xong rồi tự làm hỏng |
| 08 | 12/14, 13/14, 12/14 | Sửa được một lỗi, viết sai lỗi kia |

Bài 02 và 08 bị dừng tay giữa lượt hai và tính là trượt theo quyết định của chủ dự án.

**Thứ tự làm,** mỗi việc một cờ, so với v7 đầy đủ:
(1) vá lỗi thông báo của v7: việc 7, 10 và tách lỗi biên dịch khỏi số test trượt;
(2) không đánh mất: việc 8, 9, 11, 13;
(3) bớt việc cho model: 4 công cụ, việc 2;
(4) thêm dữ kiện: việc 3, 4, 5, 6.
16 bài thi ẩn vẫn phải khóa trước khi viết code v8.

## Tóm tắt

1. Luật "test không khá hơn thì hoàn tác" sai với lỗi cần sửa hai chỗ. v7 đang có luật này (`unity.undo_refuted`).
2. Thay bằng **cất tạm và thử ghép**: sửa đổi chưa có tác dụng được cất lại, rồi harness thử ghép nó với các sửa đổi sau.
3. Test chỉ nói đạt hay trượt. Harness tự ghi **hành vi** (hàm nào đã chạy, với giá trị nào) và đưa cho model vài dòng.
4. Hai việc: làm bộ 24 lỗi nhiều chỗ (mục 4), rồi phát triển v8 từ v7 trên Unity thật (mục 5).
   Cần bộ mới vì cả 78 lỗi `exam-v7` và 8/10 bài Coin Arena chỉ sửa 1 dòng.

## 1. Bằng chứng

### 1.1 Lỗi hai chỗ làm hỏng luật hoàn tác

Phép thử ngày 25/12, không dùng model: 5 cặp lỗi trên Coin Arena, test nhìn thấy chạy thật trong container headless. A và B là hai nửa đúng.
W là một sửa đổi sai (`dt` 0.1 thành 1.0). Mỗi cặp thử 6 thứ tự: AB, BA, AWB, BWA, WAB, WBA. `undo_refuted` và `undo_harmful` là code thật của v7.

| Cặp | Hai chỗ | Sửa một nửa thì test nói gì |
|---|---|---|
| P1 | giá trị xu trong prefab + lệnh `AddCoin` | Giống hệt lúc chưa sửa |
| P2 | `IsWon` + lệnh kiểm tra thắng (2 file code) | Giống hệt |
| P3 | cooldown trong constructor + dòng đặt lại cooldown (1 file) | Giống hệt |
| P4 | `ComputeDamage` + `TakeDamage` (2 file) | Nửa B sửa được 1 test, nửa A thì không |
| P5 | va chạm + chặn máu âm (hai lỗi độc lập) | Mỗi nửa sửa được test riêng |

| Luật | P1-P3, lỗi ghép | P4-P5 |
|---|---:|---:|
| Hoàn tác khi số test trượt không giảm (ý tưởng cũ) | 0/18 | 9/12 |
| v7 thật | 2/18 | 9/12 |
| v7, tắt `undo_refuted` | 10/18 | 12/12 |
| Giữ mọi sửa đổi | 6/18 | 4/12 |
| **Cất tạm + thử ghép (bản thử)** | **18/18** | **12/12** |

Luật mới có làm hỏng lỗi 1 dòng không? Cùng cách thử trên 18 lỗi Coin Arena của `exam-v7`, thứ tự WA (sửa sai trước, sửa đúng sau):

| Luật | Xanh |
|---|---:|
| v7 thật | 15/18 |
| v7, tắt `undo_refuted` | 9/18 |
| Giữ mọi sửa đổi | 0/18 |
| **Cất tạm + thử ghép (bản thử)** | **18/18** |

Vậy chỉ tắt `undo_refuted` là không đủ: cách đó cứu lỗi ghép nhưng làm tụt lỗi 1 dòng. Khi không có sửa đổi sai, mọi luật đều đạt 18/18.

- v7 còn nhắn model rằng nửa đúng "do not fix the bug" và "Do not make the same change again". Với P1-P3, câu này sai ở cả 12 chuỗi bắt đầu bằng nửa đúng.
- Bản thử tốn tối đa 4 lần chạy test thêm cho mỗi chuỗi.
- **Giới hạn:** chuỗi sửa do script viết sẵn, và luật được chỉnh một lần trên chính 5 cặp này. Phép thử cho biết harness có phá lời giải hay không.
  Nó không cho biết model có tìm ra cả hai chỗ hay không. Phép thử cũng chưa tính hai lối thoát của v7: sửa đổi mà model làm lại lần hai thì v7 giữ,
  và v7 còn có các lượt thử mới. Bản thử chưa có dòng "test giống, hành vi có đổi thì giữ" của mục 3.1.
- Script của phép thử chưa nằm trong repo. Bước 2.1 đưa nó vào `tests/`.

### 1.2 Model không thấy hành vi

- `a3`: từ bước 31 đến 50, LFM3 chủ yếu cố thêm lệnh in log vào game. 5 lần chạy test trong đoạn này lỗi biên dịch (`Console`, `Debug` không tồn tại).
- Thông báo trượt của `a3` đã có `Coin.value: 0`, model vẫn không sửa. Vậy đưa thêm số là chưa đủ: phải nói số đó **đến từ file nào**.
- Bản thử tự ghi lời gọi hàm trên P1-P3:

| Cặp | Trước khi sửa | Sau khi sửa một nửa |
|---|---|---|
| P1 | `ScoreModel.AddCoin` chưa từng chạy | Sửa code: xuất hiện `AddCoin(0)`, lộ ra giá trị 0. Sửa prefab: lời gọi hàm không đổi, chỉ trạng thái trong test đổi (`Coin.value` 0 thành 1) |
| P2 | `WinRules.IsWon` chưa từng chạy | Thêm lệnh gọi: `IsWon(3, 3) -> False`, lộ ra chỗ sai thứ hai. Sửa `IsWon` trước: không đổi |
| P3 | Không lộ gì | Không lộ gì. Trạng thái trong test chỉ lộ nửa constructor (cooldown 0 thành 1) |

Bản ghi chỉ đúng chỗ còn thiếu ở 2/3 cặp. Nó cũng nêu một hàm không liên quan (`PlayerAttack`) ở cả 3 cặp.
**Có nửa sửa đúng không để lại dấu vết nào** (nửa B của P3). Vì vậy harness không được kết luận "sai", chỉ được nói "chưa thấy tác dụng".

### 1.3 Nghiên cứu ngoài

- Hunk4J: 372/835 lỗi Defects4J (44,6%) cần sửa nhiều đoạn. [arXiv 2506.04418](https://arxiv.org/html/2506.04418v2)
- GameDevBench (Godot): lời giải trung bình đổi 5 file, 106 dòng. Video lúc chạy đưa Claude Sonnet 4.5 từ 33,3% lên 47,7%; Qwen3-VL chỉ đạt 8,3%. [arXiv 2602.11103](https://arxiv.org/html/2602.11103v1)
- debug-gym: cho Llama 3.2 3B dùng debugger, điểm gần như không đổi (4,0 và 4,3). [arXiv 2503.21557](https://arxiv.org/html/2503.21557v1)
- Không tìm được số liệu tần suất lỗi riêng cho game Unity 2D.

Suy luận: với model nhỏ, harness nên **tự đo và đưa vài dòng kết quả**. Không thêm công cụ debugger hay ảnh chụp cho model tự dùng.

## 2. Lỗi thường gặp trong game 2D

Bảng này là đánh giá của người viết, dựa trên họ T1-T9 của bộ v3. "Dạng ghép" cho biết một nửa sửa đúng trông thế nào:
**độc lập** (mỗi chỗ có test riêng), **nối tiếp** (sửa chỗ 1 làm lộ chỗ 2), **ghép kín** (đủ mọi chỗ mới thấy), **ngược** (sửa một nửa làm kết quả xấu đi).

| Nhóm | Ví dụ | Các chỗ liên quan | Dạng hay gặp | Cần quan sát gì |
|---|---|---|---|---|
| Va chạm, trigger | Xu không nhặt được | Layer của nhân vật, `m_IsTrigger`, tag trong `OnTriggerEnter2D` | Ghép kín | Callback có chạy không; layer, tag của hai vật |
| Di chuyển, vật lý | Nhảy quá cao hoặc không nhảy được | `m_JumpStrength`, `m_GravityScale`, tầm tia kiểm đất | Ngược | Độ cao đỉnh, thời gian trên không, `isGrounded` theo thời gian |
| Thời gian, FPS | Vật chạy nhanh khi FPS cao | `deltaTime`, `Update` và `FixedUpdate` | Độc lập | Quãng đường ở 30 và 120 FPS |
| Trạng thái, chơi lại | Lượt hai cộng đôi điểm | Đăng ký, hủy sự kiện, hàm reset | Nối tiếp | Số lần callback chạy; trạng thái đầu lượt 1 và lượt 2 |
| Chiến đấu, cooldown | Địch đánh mỗi khung hình | Giá trị gốc, dòng đặt lại, dòng trừ dần | Ghép kín | Chuỗi giá trị cooldown |
| Tham chiếu asset | `NullReferenceException` lúc Start | Field trong scene hoặc prefab, script guid | Nối tiếp | Field nào null, trên vật nào |
| Hợp đồng tên | Nhân vật không đổi hoạt ảnh | Tên tham số trong Animator và trong code | Ghép kín | Tên code gọi so với tên có trong controller |
| Sinh vật thể | Một loại địa hình không xuất hiện | Danh sách prefab, tỉ lệ, điều kiện khoảng cách | Độc lập | Số lần sinh của từng loại |
| Giao diện | Điểm hiện sai số thật | Sự kiện đổi điểm, code cập nhật chữ | Nối tiếp | Giá trị thật và chữ trên màn hình |
| Camera, thứ tự vẽ | Vật bị che, camera giật | Sorting layer, `LateUpdate` | Độc lập | Cần ảnh; **để ngoài v8** |

Repo có 6 bài hai lỗi (4 bài `rr-test-m-*`, 2 bài `rr-v5ho-m-*`). Cả 6 bài đều là dạng **độc lập**: mỗi lỗi có test riêng.
Vậy chưa bài nào trong các bộ đã kiểm tra đo được dạng ghép kín hai chỗ.

## 3. Thiết kế

### 3.0 Nền: v7 trên Unity thật

v8 là v7 với các cờ mới và bộ công cụ gọn (mục 0), chạy trên Unity Editor thật. Không làm bản headless. Mốc so sánh luôn là **v7 đầy đủ, cùng model, cùng máy**.

| Phần của v7 | v8 làm gì |
|---|---|
| `undo_refuted` | Thay bằng cất tạm và thử ghép (3.1) |
| `undo_harmful`, `green_minimality` | Giữ. Đổi đơn vị từ cả file sang từng lần sửa |
| `line_runs` | Giữ. Thêm so sánh trước và sau khi sửa, thêm giá trị field (3.2) |
| `code_asset_graph` (đang dùng cho 5 chỗ nghi ngờ) | Dùng thêm để nêu chỗ liên kết (3.3) |
| `fresh_attempt`, `attempt_notes` | Lượt mới đi tiếp từ bản tốt nhất và nhận các bản cất của lượt cũ. Ghi chú chỉ nêu điều đã đo (mục 0) |
| Các cờ còn lại | Không đổi |

Mọi phần mới là một cờ, mặc định tắt. Không đổi system prompt. Không đưa tên vật hay đáp án của game vào harness.

### 3.1 Cất tạm và thử ghép (`unity.park_edits`, thay `undo_refuted` khi bật)

Sau mỗi lần chạy đủ test:

| Kết quả so với lần trước | Harness làm |
|---|---|
| Ít test trượt hơn, không test nào mới trượt | Giữ. Thử lại từng bản cất trên nền mới |
| Test và hành vi giống hệt | Cất bản vá, trả file về trước. Lần sửa sau: thử ghép với các bản cất |
| Test giống, **hành vi có đổi** | Giữ, và nói hành vi nào đã đổi |
| Nhiều test trượt hơn, hoặc lẫn lộn | Cất, và thử ghép. Đây có thể là nửa đầu của dạng ngược |
| Lỗi biên dịch | Cho model sửa tiếp một lần, sau đó cất |

- Bản cất tính theo **từng lần Edit**, không theo cả file. P3 cho thấy hai nửa có thể nằm chung một file.
- **Sửa chồng lên nhau:** bản cất là bản vá so với file lúc cất. Nếu bản vá không còn áp vào được, harness bỏ nó và báo một câu.
  Trường hợp này có thật: ở `c5`, bước 9 và 17 cùng sửa khối `Enemies.Add`; ở `a3`, nhiều lần Edit cùng sửa đoạn `Tick++`.
- Giới hạn: 4 bản cất, 4 lần chạy thêm mỗi lần test, 6 lần mỗi lượt thử. Hết giới hạn thì không ghép nữa.
- Khi test đạt hết, bỏ thử từng bản vá để loại phần thừa (dùng lại `green_minimality`).
- Câu nhắn mới: "Chưa thấy tác dụng. Có thể đây là một nửa của lỗi. Harness đã cất lại và sẽ tự thử ghép với lần sửa sau."

### 3.2 Ghi hành vi (`unity.behaviour_trace`)

- Dùng lại `line_runs`: Editor đã ghi dòng nào chạy trong từng test. Từ đó biết hàm nào chưa từng chạy.
- Thêm một script Editor trong gói của harness, ngoài `Assets/`. Nó ghi giá trị field và callback va chạm của các vật liên quan khi test chạy.
- Bản thử ở mục 1.2 chèn lệnh ghi vào code của Coin Arena. Cách ghi trong Unity chưa thử.
- Sau mỗi lần test trượt, model nhận tối đa 6 dòng, theo thứ tự:
  1. Hành vi đổi gì so với lần trước: `mới: IsWon(3, 3) -> False`.
  2. Hàm liên quan tới test trượt mà chưa từng chạy: `AddCoin chưa từng chạy`.
  3. Giá trị lạ và nơi nó được đặt: `coin.Value = 0, đọc từ Coin.prefab dòng 47`.
- Hàm "liên quan" lấy từ các hàm nằm cùng đường gọi với test trượt, để bớt nhiễu kiểu `PlayerAttack`.

### 3.3 Chỗ liên kết (`unity.linked_places`)

Cất tạm chỉ có ích khi model tìm ra chỗ thứ hai. Khi một sửa đổi chưa có tác dụng, harness nêu tối đa 3 chỗ nối với nó:
nơi gọi hàm vừa sửa, nơi ghi và đọc field vừa sửa, asset chứa field đó. Nguồn là `code_asset_graph.py` có sẵn.

### 3.4 Context

- Một **sổ ngắn** luôn nằm ở cuối context: test còn trượt, sửa đổi đang giữ, bản đã cất, hành vi mới nhất. Tối đa 12 dòng, do harness viết.
- Kết quả test cũ được rút còn một dòng, vì sổ đã giữ phần cần nhớ (`context_view` có sẵn cơ chế này).
- Cắt suy nghĩ ở 15.000 ký tự: dùng `retry_thinking_cutoff` và `thinking_budget_chars` **đã có**, không viết mới.
  Phải để trống `max_thinking_cutoffs`: khi số lần cắt chạm giới hạn này (v7 đặt 3), mốc 15.000 ký tự ngừng có tác dụng.
  Trong thử nghiệm trước, trần nghĩ giúp Spark (+25 điểm) nhưng Qwen giảm 8,3 điểm, nên chỉ bật cho LFM3 trước.

## 4. Việc 1: bộ lỗi nhiều chỗ

**24 bài: 8 bài luyện, 16 bài thi ẩn.** Cách chạy (quyết định 25/12/2026):
- Khi thử, chỉ chạy 5 bài luyện, mỗi dạng một bài (`TRIAL` trong `scripts/multi_place_dev.py`). v7 chạy trước, rồi tới từng bản v8.
- Khi v8 vượt v7 trên 5 bài đó, chạy đủ 8 bài luyện và 16 bài ẩn cho cả v7 và v8.

RedRunner là game chính, vì đó là game 2D thật, có vật lý và prefab.

| Dạng | Luyện (chạy thử) | Thi ẩn | Ví dụ |
|---|---:|---:|---|
| Ghép kín, 2 chỗ | 3 (1) | 6 | Collider của gai + lệnh làm chết nhân vật |
| Ghép kín, 3 chỗ | 1 (1) | 2 | Giá trị gốc + dòng đặt lại + điều kiện đánh |
| Nối tiếp | 1 (1) | 4 | Sửa tham chiếu null rồi mới lộ điều kiện sai |
| Ngược | 1 (1) | 2 | Công thức sát thương + hàm trừ máu, cả hai ngược dấu |
| Độc lập (đối chứng) | 2 (1) | 2 | Không tăng tốc + xu không nhặt được |

Ít nhất một nửa số lỗi phải nối code với asset. Ít nhất 3/4 số lỗi phải nằm ở hai file trở lên.

**Mỗi lỗi phải qua cổng kiểm bằng Unity thật:**
1. Game gốc: mọi test đạt, 5/5 lần chạy.
2. Bản lỗi: ít nhất 1 test nhìn thấy và 1 test ẩn trượt, giống nhau 5/5 lần.
3. Sửa đủ mọi chỗ: mọi test đạt.
4. Sửa thiếu bất kỳ chỗ nào: vẫn có ít nhất 1 test ẩn trượt. Chạy hết các tổ hợp, không chỉ từng nửa.
5. Kết quả của các bản sửa thiếu khớp với dạng đã gắn nhãn.
6. Không có cách sửa một chỗ nào khác, đã biết, làm mọi test đạt.

**Các bước**

| Bước | Làm gì | Xong khi |
|---|---|---|
| 1.1 | Cài Unity, chạy lại lời giải mẫu của vài bài cũ | Bộ chấm cho đúng điểm đã biết |
| 1.2 | Viết script sinh và kiểm lỗi nhiều chỗ, dựa trên `redrunner_v62_heldout_tasks.py` và `unity_grade.py oracle` | Đã xong 25/12/2026 |
| 1.3 | Làm 8 bài luyện | 8/8 qua cổng |
| 1.4 | Chạy thử v7 trên 5 bài luyện | Có kết quả và log; bạn xem rồi mới làm tiếp |
| 1.5 | Làm 16 lỗi thi theo độ khó đã chỉnh, rồi niêm phong bằng hash | 16/16 qua cổng; hash đã commit **trước** khi viết code v8 |

- Lỗi thi và đề bài do một agent riêng soạn. Agent đó không thấy thiết kế v8, giống cách đã làm với `exam-v7`.
- Đề bài chỉ nêu triệu chứng, không nêu tên file, vật hay số chỗ sai.
- Nếu 14 test nhìn thấy của RedRunner không bắt được một dạng, thêm keypoint theo mục 5 của [bug-set-v3-design.md](bug-set-v3-design.md), trong file riêng.

## 5. Việc 2: harness v8 từ v7

Mỗi bước thêm một cờ. Bước sau chỉ bắt đầu khi bước trước đạt.

| Bước | Làm gì | Kiểm không cần model | Kiểm trên 5 bài luyện |
|---|---|---|---|
| 2.1 | `park_edits`: cất tạm và thử ghép | Phát lại chuỗi sửa viết sẵn: mọi lỗi dev xanh; 18 lỗi 1 dòng giữ 18/18; chuỗi Edit thật của `c5` và `a3` không làm hỏng file | Số nửa đúng bị mất: 0 |
| 2.2 | `behaviour_trace`: hành vi đổi gì sau khi sửa | Lộ chỗ còn thiếu ở ít nhất 3/5 bài luyện; kết quả test không đổi | Model mở đúng chỗ thứ hai nhiều hơn v7 |
| 2.3 | `linked_places`: tối đa 3 chỗ liên kết | Chỗ thứ hai nằm trong 3 chỗ ở ít nhất 3/5 bài luyện | Như trên |
| 2.4 | Sổ ngắn trong context, chuyển bản cất sang lượt thử mới | Sổ không quá 12 dòng trên log cũ | Số lỗi giải được không giảm |
| 2.5 | Cắt suy nghĩ ở 15.000 ký tự, chỉ cho LFM3 | | So có cắt và không cắt |
| 2.6 | Chốt v8, commit cấu hình, rồi mới thi | | |

**Kỳ thi (một lần duy nhất)**

| Bộ | Nhánh | Mục đích |
|---|---|---|
| 16 lỗi thi nhiều chỗ × 3 seed | v7, v8 | v8 có hơn v7 không |
| 20 lỗi 1 dòng rút ngẫu nhiên từ `exam-v7` × 1 seed | v7, v8 | v8 có làm tụt điểm cũ không |

- **v8 đạt khi:** hơn v7 ít nhất 4/16 lỗi nhiều chỗ (tính theo đa số seed), và mất không quá 1/20 lỗi 1 dòng.
- **Chỉ số phụ:** số chỗ đúng model từng sửa, số chỗ đúng còn lại lúc kết thúc, số lần chạy test thêm.
- **Đọc kết quả:** nếu model không bao giờ sửa trúng chỗ thứ hai, cất tạm không giúp được. Khi đó quay lại 2.2 và 2.3.
- Mẫu 16 lỗi chỉ thấy được khác biệt lớn.
- **Thời gian máy:** LFM3 mất trung bình khoảng 6 phút mỗi bài khi chạy không có Unity. Chạy thử 5 bài sẽ cho số đo thật khi có Unity; kỳ thi được tính lại theo số đó.

### Cần cài

| Thứ | Vì sao | Tình trạng máy này (25/12/2026) |
|---|---|---|
| Unity **2022.3.62f3** (Windows, qua Unity Hub) và license | Đúng phiên bản của `games/redrunner` | Chưa có Unity Hub |
| Python 3.12 trở lên và `uv` trên Windows | Harness điều khiển Unity từ Windows; server MCP chạy bằng `uvx` | Windows có Python 3.10; `uv` chỉ có trong WSL |
| Docker | Container của agent | Có |

Máy có 16 GB RAM và GPU 4 GB. Unity, Docker và model chạy cùng lúc có thể thiếu RAM; bước 1.1 sẽ đo. Số liệu cũ của v7 dùng Qwen3.5-4B.
Chưa kiểm tra model này có chạy nổi ở 128k context trên GPU 4 GB không.

## 6. Rủi ro

| Rủi ro | Cách chặn |
|---|---|
| Ghép trúng tổ hợp chỉ qua test nhìn thấy | Chấm bằng test ẩn; bỏ thử từng bản vá khi xanh |
| PlayMode chậm: 17-38 giây mỗi lần (số của phiên trước, chưa đo lại) | Giới hạn số lần thử; chỉ chạy lại các test đang trượt, rồi chạy đủ một lần cuối |
| Bản ghi hành vi làm đầy context | Tối đa 6 dòng, bản đầy đủ nằm trong log |
| File thay đổi sau lưng model | Mỗi lần trả file đều có một câu báo và số dòng |
| Test chập chờn làm harness hiểu nhầm | Chạy lại một lần trước khi giữ hoặc cất |

## 7. Ngoài v8

Lỗi chỉ thấy bằng mắt (thứ tự vẽ, camera), cảm giác điều khiển, `ProjectSettings/`, và sinh game mới từ đầu.
