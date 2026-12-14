# C1/C2: Edit trả về kết quả và chỗ gần khớp nhất, phân tích offline (2026-12-10)

Câu hỏi: nếu Edit cho model thấy kết quả của nó, thì trong P5 điều gì sẽ khác?

- **C1:** Edit thành công trả kèm các dòng vừa sửa và K dòng xung quanh, đánh số như Read.
- **C2:** Edit hỏng trả kèm chỗ trong file gần với `old_string` nhất.

Không gọi model, không sửa code của repo. Script và số liệu ở
`C:\Users\dungbt06\unity-harness\phase0\runs\c1c2-offline-2026-12-10\` (`c1c2_offline.py` → `c1c2-offline.json`;
`check_mismatch.py`).

**Kết luận ngắn:**

- C2 nhắm đúng cơ chế: 10/14 lần Edit hỏng của Qwen chỉ lệch khoảng trắng, và file có đúng đoạn đó.
- C1 gần như trung hòa về token và chỉ bớt được ít lượt.
- Cả hai rẻ, tất định, không thêm tool và giống nhau ở mọi mức F.
- Lợi ích có thể đo được là nhỏ: cận trên khoảng 1 lượt mỗi episode của Qwen. Spark chỉ có 15 Edit thành công và 2 lần hỏng,
  quá ít để ước lượng.
- Tác động lên tỷ lệ giải nhiều khả năng rất nhỏ:
  - Ở P5, tỷ lệ Edit hỏng của Qwen gần như bằng nhau giữa episode giải được và chưa giải (17% so với 18%).
  - Phần lớn episode thất bại kết thúc vì một lượt nghĩ bị cắt, không vì Edit.

## Cách làm: dựng lại chính xác từng file

- File của mỗi episode được dựng từ project ban đầu của task (`games/redrunner` cộng lớp `workspace` của task), rồi áp lần
  lượt các lệnh Edit/Write thành công của agent.
- Một file bị loại khỏi phân tích khi có thứ khác có thể đã sửa nó: Bash ghi file, `manage_prefabs` sửa, hoặc
  `manage_components`.
- `manage_components` sửa object trong scene, nên sau mỗi lần gọi nó mọi file `.unity` đều bị loại.
- Kiểm bằng chính các lần Read của agent:
  - Qwen: 344 lần Read khớp từng dòng; 59 lần chỉ lệch đúng dòng cuối, và output của cả 59 lần dài ≥ 19 900 ký tự (Read cắt
    ở 20 000). Lệch thật chỉ có 2 lần Read; 23 lần Read rơi vào file đã bị loại.
  - Spark: 337 lần khớp; 32 lần chỉ lệch dòng cuối vì bị cắt; 0 lần lệch thật.
  - Không có lần Edit thành công nào mà file dựng lại thiếu `old_string`.
  - Với mỗi Edit hỏng, file dựng lại đúng là không chứa `old_string`.
  - Lần Read cuối cùng của agent trước khi hỏng khớp với file dựng lại ở 15/16 trường hợp. Trường hợp còn lại (Qwen,
    `Play.unity`, lượt 18) agent chưa Read file đó lần nào, nên chưa kiểm được.

## C1: Edit thành công cho thấy kết quả

| | Qwen | Spark |
|---|---|---|
| Edit thành công dựng lại được | 67 | 15 |
| Số dòng sửa (trung vị) | 2 | 2 |
| Token của đoạn trả kèm, K = 3 / 5 / 10 (trung vị) | 86 / 139 / 237 | 134 / 180 / 265 |
| Edit có lần đọc lại chính file đó trước khi file đổi tiếp | 35 (33 là lệnh duy nhất của lượt) | 8 (cả 8) |
| Lần đọc lại đó: số lượt sau Edit (trung vị), token (trung vị) | 2 lượt, 194 token | 1 lượt, 207 token |
| Lần đọc lại chạm vào đoạn trả kèm (K = 10) | 27/35 | 8/8 |
| Lần đọc lại nằm trọn trong đoạn trả kèm, K = 3 / 10 / 15 / 30 | 2 / 16 / 19 / 23 trên 35 | 2 / 5 / 6 / 8 trên 8 |
| Lần đọc lại là lệnh duy nhất của lượt và nằm trọn / chạm vào đoạn K = 10 | 16 / 25 trên 33 | 5 / 8 trên 8 |
| Edit kế tiếp trên cùng file nằm trong đoạn trả kèm (K = 3, như K = 10) | 15/28 | 2/2 |

Cách đọc:

- Đọc lại sau Edit phần lớn là để **kiểm vùng vừa sửa**: đọc một cửa sổ ngắn (thường 10–20 dòng) quanh chỗ sửa, ngay 1–2
  lượt sau.
- Với K = 10, đoạn trả kèm chứa trọn 16/35 (Qwen) và 5/8 (Spark) lần đọc lại đó. Tăng K thêm thì lợi ít dần.
- **Về token, C1 gần như hòa vốn.** Qwen đọc lại sau Edit tốn tổng 10 465 token trên 36 episode. C1 thêm 9 458 token với
  K = 5, và khoảng 16 000 token với K = 10 (67 lần Edit).
- **Lợi chính là bớt lượt.** Chỉ lần đọc lại đứng một mình trong lượt mới bớt được lượt.
  - Qwen: cận trên 16–25 lượt trên 36 episode, dưới 1 lượt mỗi episode, chừng 2% số lượt.
  - Spark: 5–8 lượt.
  - Con số này chỉ đạt được nếu model bỏ đọc lại khi đã thấy kết quả, mà điều đó chưa chắc.

## C2: Edit hỏng cho thấy chỗ gần khớp nhất

| Edit hỏng ("old_string was not found") | Qwen | Spark |
|---|---|---|
| Dựng lại được | 14 | 2 |
| File có đúng đoạn đó, chỉ khác khoảng trắng | 10 | 0 |
| Chỉ gần giống: độ giống của cửa sổ tốt nhất | 0,43 / 0,55 / 0,77 / 0,97 | 0,95 / 0,95 |
| Sau đó sửa thành công cùng file | 12 | 2 |
| … và chỗ sửa thành công nằm trong cửa sổ C2 chỉ ra | 10/12 | 2/2 |
| Số lượt từ lúc hỏng tới lúc sửa được (trung vị; tổng) | 2; 47 | 10; 20 |
| Không bao giờ sửa được | 2 (1 chỉ lệch khoảng trắng, 1 giống 0,97) | 0 |
| Kết cục các episode có Edit hỏng | 6 giải được; 6 thất bại (4 vì bị cắt, 2 vì hết 50 lượt) | 1 giải được, 1 thất bại |

Cách đọc:

- Với 10/14 lần hỏng, C2 sẽ in ra **đúng đoạn văn bản model cần chép**, kèm số dòng. Cả 10 lần, đoạn đó chỉ có đúng một chỗ
  trong file. Hiện model phải Read lại rồi thử lại, thường mất 2 lượt.
- Một lần hỏng không bao giờ sửa được (`Chest.prefab`, chỉ lệch khoảng trắng) nằm trong một episode thất bại vì hết 50
  lượt. Đây là chỗ duy nhất C2 có thể đã đổi kết cục; không có gì chắc chắn.
- Con số 15 lần hỏng và 8 lần "chỉ lệch khoảng trắng" ở báo cáo trước được đo so với lần Read gần nhất. Ở đây là 14 lần
  (1 lần rơi vào file không dựng lại được) và 10 lần, đo so với file thật.
- Cửa sổ gần giống chỉ đáng tin khi độ giống cao.
  - Ba lần hỏng trên `Play.unity` có độ giống 0,43, 0,55 và 0,77. Không đoạn nào trong file giống `old_string` hơn thế, nên
    model không chép từ file.
  - Ở 2 trong 3 lần đó, chỗ sửa thành công sau này nằm ngoài cửa sổ.
  - Hai lần của Spark có độ giống 0,95, và đều sửa đúng trong cửa sổ.
  - Ngưỡng ≥ 0,9 là một lựa chọn, chưa phải kết quả đo: chỉ dựa trên 3 lần trên ngưỡng (0,95; 0,95; 0,97) và 3 lần dưới.
  - Dưới ngưỡng thì chỉ báo không tìm thấy, như hiện nay.
- Lỗi "matched N times" không xảy ra lần nào ở P5. Với lỗi này C2 sẽ in số dòng của từng chỗ khớp.
- **Cận trên số lượt bớt được:** khoảng 20 lượt trên 36 episode của Qwen. Với Spark, 2 lần hỏng tốn 20 lượt; một lần mất 17
  lượt mới sửa được.

## Thiết kế (đã cài: `unity.edit_feedback`, `PLAN.md` mục 10b; chưa chạy episode nào)

Chạy module của repo trên mọi Edit dựng lại được ở P5 (`validate_module.py`) cho đúng các kết quả trên:

- Có ghi chú sau 67/67 (Qwen) và 15/15 (Spark) Edit thành công.
- Có đoạn khớp khi bỏ khoảng trắng ở 10 lần hỏng, có cửa sổ giống nhau ở 3 lần (0,95; 0,95; 0,97), và im lặng ở 3 lần.
- Lần gọi chậm nhất mất 0,15 giây, trên `Play.unity`.


- **Chỗ đặt:** `ExtendedLeafEnvironment.execute`, chỉ cho `Edit`, chỉ khi có toolbox (Leaf-Unity).
- **Cách đọc file:** đọc file trên host qua `toolbox.session.workspace` (Assets được bind-mount). Không gọi thêm vào pod,
  không gọi LLM.
  - Trước khi Edit chạy, đọc file để biết vị trí `old_string`.
  - Sau khi Edit chạy, tính số dòng của đoạn mới.
  - File ngoài `Assets/` hoặc không đọc được thì giữ nguyên output cũ.
- **C1:** dòng "Edited … (1 replacement)." giữ nguyên, thêm `Lines a-b after the edit:` và các dòng đánh số như Read. Chọn
  K = 10, tối đa 60 dòng. Với `replace_all` chỉ in 3 chỗ đầu.
- **C2:** giữ nguyên dòng lỗi đầu tiên (`ValueError: old_string was not found`), chỉ nối thêm gợi ý phía sau.
  `is_mutating_call`, phần xác định pha và các script phân tích đều đọc phần đầu output. Trước khi chốt câu chữ phải grep
  các chỗ dùng.
  - Chỉ lệch khoảng trắng, đúng một chỗ: `The file has it with different whitespace at lines a-b:` kèm các dòng.
  - Độ giống ≥ 0,9: `Most similar lines (a-b):` kèm các dòng.
  - Lỗi "matched N times": thêm `at lines …`.
  - Không bao giờ tự sửa thay model.
- **Không đổi:** tên tool, tham số, mô tả tool, prompt, số tool. Dòng `[N turns left]` vẫn đứng cuối.
- **Công bằng:**
  - Chỉ cho thấy nội dung của chính file agent đang sửa, thứ mà một lần Read cũng cho thấy.
  - C1 hiện quanh chỗ vừa sửa. C2 tìm trên cả file, nên có thể chỉ tới chỗ agent chưa nêu (ví dụ override prefab trong
    scene).
  - Không có gì từ `code_asset_graph`, không xếp hạng nghi phạm, giống nhau ở F0–F4 và mọi model. Nó có thể nâng task
    asset ở mọi điều kiện, nhưng không làm lệch phép so giữa các điều kiện.
- **Cái giá:**
  - Đây là thay đổi harness sau P5: các trần nghĩ G1 và mốc P5 được đo khi chưa có nó.
  - Phải vào trước khi khoá harness và ghi vào `PLAN.md`.
  - Nếu làm, nên làm trước loop pilot, để pilot và Step 11 chạy cùng một harness.
- **Kiểm:** unit test cho phần định dạng và tìm chỗ gần khớp, dùng 14 lần hỏng thật ở trên làm ca kiểm. Muốn biết model có
  bớt lượt thật không thì cần chạy episode.

Tham chiếu thiết kế: tài liệu của SWE-agent ghi họ chạy linter trên mỗi lần edit và từ chối edit sai cú pháp, và trình xem
file hiệu quả nhất khi hiện 100 dòng mỗi lượt
([SWE-agent ACI](https://princeton-nlp.github.io/SWE-agent/background/aci), [Yang et al., 2024](https://arxiv.org/abs/2405.15793)).
Leaf-Unity đã có `validate_script` để kiểm biên dịch.

## Giới hạn

- Phản thực tế với hành động giữ nguyên: không biết model có thật sự bỏ đọc lại khi đã thấy kết quả hay không.
- n nhỏ, nhất là Spark (15 Edit thành công, 2 lần hỏng).
- Vùng sửa sau một lần hỏng được so với cửa sổ C2 bằng số dòng, cho phép lệch 3 dòng.
