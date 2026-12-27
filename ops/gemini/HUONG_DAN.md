# Hướng dẫn cho agent Gemini: làm tiếp harness v8

Viết ngày 26/12/2026, 23:10. Đọc hết file này trước khi chạy lệnh đầu tiên.

- Repo: `/home/vha72/projects/unity-Harness` (WSL). Nhánh: `v8-final`. Commit trên GitHub: `8e5de30`.
- Trả lời chủ dự án bằng tiếng Việt, câu ngắn. Nêu kết quả trước, chi tiết sau.

## 1. Bối cảnh trong 1 phút

Harness v8 giúp một model nhỏ (LFM3 1.7B, chạy bằng Ollama trên máy này) sửa lỗi trong game Unity 2D.
Model có 4 công cụ: `Read`, `Search`, `Edit`, `run_tests`. Mỗi bài có 1-3 chỗ lỗi cài sẵn.
Model thấy **test hiển thị**. **Test ẩn** chấm điểm sau khi model dừng.

Mục tiêu: model nhỏ làm việc thoải mái và đúng khả năng. Mục tiêu không phải là làm đẹp điểm của vài bài luyện.

Tài liệu thiết kế: `docs/harness-v8-plan.md`, mục 0.2 ghi các quyết định đã chốt.

## 2. Luật bắt buộc

Chủ dự án đã chốt các luật này. Không tự đổi.

1. **Câu harness gửi cho model chỉ nêu số đo và trạng thái file.** Không khuyên sửa ở đâu hay sửa thế nào. Hướng dẫn cách dùng công cụ thì được.
2. **Không viết gì riêng cho một bài.** Mỗi thay đổi phải có ích cho game và lỗi chưa biết.
3. **Harness không tự hoàn tác và không tự gỡ sửa đổi của model** trong một chat.
4. **Không đóng bài khi test hiển thị xanh hết.** Model tự dừng.
5. **Không đổi thông số model** (temperature, top_p, giới hạn token), và không cắt suy nghĩ theo giây.
6. **Không mở, không tìm trong, không in ra đề thi ẩn:** `scripts/multi_place_exam.py` và mọi thứ tên `mp-ex-*`.
   Khi dùng `grep -r` trong `scripts/`, thêm `--exclude=multi_place_exam.py`.
7. **Repo công khai.** Chỉ commit hoặc push khi chủ dự án bảo. Không dùng `git add -A` hay `git add .`.
   Không đưa vào commit: `ops/`, `tasks/free/`, `scripts/multi_place_exam.py`.
8. **Không đổi câu chữ của các module dùng chung** (`edit_guidance.py`, `edit_feedback.py`, `consistency.py`…). Harness v3-v7 còn dùng chúng.
   Muốn đổi câu cho riêng v8 thì sửa trong `frognano/harness/leaf_unity/v8/`.
9. **Không đụng tới Colab:** không chạy lệnh `colab`, không sửa `ops/colab/`. Một vòng xin máy L4 đang chạy ở đó và Claude quản lý nó.
10. **Chỉ dừng tiến trình do chính bạn khởi động.** Máy chỉ chạy được một Unity mỗi lúc.
11. **Không sửa test để cho qua.** Không thêm dòng vào `ops/gemini/known_failures.txt`.
12. Mỗi khi đổi một câu gửi cho model, đưa chủ dự án xem câu cũ và câu mới cạnh nhau.

## 3. Trạng thái hiện tại

**Đã có trên GitHub (`8e5de30`):**
- Sửa đổi của model ở lại trong file; bài không đóng khi xanh; bản nộp là bản xanh gần nhất.
- Edit file `.cs` tự khớp khi chỉ lệch khoảng trắng (`v8/spacing.py`).
- `state_block`: cuối mỗi lượt có khối `[state]` nêu test, thay đổi đang có, file đã đổi sau lần đọc cuối.
- `short_refusals`: Edit hỏng vì đoạn không có trong file được mô tả ngắn, không trích lại.
- `saved_values`: khi đọc script, kèm giá trị mà prefab và scene đã lưu.

**Đã viết, test qua, CHƯA commit:** Edit khớp nhiều chỗ thì chọn bằng số dòng.
- File: `v8/place.py` (mới), `v8/environment.py`, `v8/toolset.py`, `tests/test_v8.py`, `docs/harness-v8-plan.md`.
- Chưa có model nào chạy với phần này. **Không làm mất các file đó:** không `git checkout`, `git stash`, `git reset`, `git clean`.

**Kết quả LFM3 gần nhất, mỗi bài một lần chạy:**

| Bài | Test hiển thị | Điểm test ẩn | Điều quan sát được |
|---|---|---|---|
| 03 | 8/8 | 0 | Trượt `PlayerAttackKillsEnemy`. Model xem lại dòng sai nhưng kết luận nhầm là đúng |
| 08 | 14/14 | 1.0 | **Không tính là giải đúng.** Model cộng 0,006 mỗi khung hình cho vừa ngưỡng test. Test ẩn gọi cùng hàm với test hiển thị nên không bắt được |
| 02 | 13/14, đã dừng giữa chừng | chưa có | Chat đầu: 9 Edit bị từ chối, 6 lần gửi lại y hệt. Model dùng `replace_all`, đổi nhầm 9 vật |
| 04 | chưa chạy | chưa có | |

Bài 02 cho thấy vì sao cần `place.py`: model biết phải sửa riêng đồng xu, nhưng không có cách nói với công cụ.

## 4. Lệnh

Mọi lệnh chạy trong WSL, từ thư mục gốc của repo.

**Chạy test nhanh, khoảng 15 giây:**
```bash
bash ops/gemini/test.sh quick
```

**Chạy toàn bộ test, khoảng 1 phút.** Kết quả đạt khi dòng cuối là `RESULT: no new failure`. 27 test trượt đã có từ trước, nằm trong `known_failures.txt`:
```bash
bash ops/gemini/test.sh
```

**Cho LFM3 làm bài.** Tên lần chạy phải mới và bắt đầu bằng `v8-`. Mỗi bài tốn tối đa 30 phút cho model, cộng 3-5 phút mở Unity và chấm. Hãy chạy nền:
```bash
nohup bash ops/gemini/run_lfm3.sh v8-place mp-dev-02 mp-dev-04 > /tmp/v8-place.log 2>&1 &
```

**Xem model đã làm gì, cả khi đang chạy:**
```bash
python3 ops/gemini/watch.py v8-place
```

Thêm tên bài để lọc, thêm `--think` để xem đoạn cuối suy nghĩ của mỗi lượt:
```bash
python3 ops/gemini/watch.py v8-place mp-dev-02 --think
```

**Dừng một lần chạy của bạn.** Dừng `run_lfm3.sh` không đủ, vì Unity chạy bên Windows:
```bash
cd /mnt/c && powershell.exe -NoProfile -ExecutionPolicy Bypass -File '\\wsl.localhost\Ubuntu\home\vha72\projects\unity-Harness\ops\gemini\stop_run.ps1' v8-place
```

**Nếu `run_lfm3.sh` báo `model server is not running`:**
```bash
nohup bash ~/lfm3-probe/serve.sh q8_0 > ~/lfm3-probe/log/serve.log 2>&1 &
```

Log đầy đủ của một lần chạy nằm ở `/mnt/c/Users/vha72/uw/runs/<TÊN>/<game>/trajectories/<bài>/`.
File `trajectory_seed-0.attemptN.json` là các chat trước. `trajectory_seed-0.json` là chat cuối, có điểm ở `reward` và `test_output`.
Khối `[state]` không nằm trong chat đã lưu. Xem nó ở `leaf_extension.v8.state_log`.

## 5. Việc cần làm, theo thứ tự

### Việc 1: bỏ hai câu mang tính khuyên bảo trong v8

Hai câu nằm trong `frognano/harness/leaf_unity/edit_guidance.py` và lọt tới model qua v8:

| Vị trí | Câu cũ | Câu mới trong v8 |
|---|---|---|
| dòng 397, sau một `replace_all` | `… and now differ: … If they should not have changed, set them back one by one.` | Bỏ câu `If they should…`, giữ phần số đo |
| dòng 365, khi `replace_all` bị chặn | `Edit the place you mean with an old_string that occurs once (include the lines around it).` | ``Give the number as `line` to edit one of them.`` |

Cách làm:
1. Thêm hai cặp thay thế vào bảng `_SHARED` trong `v8/messages.py`. Hàm `technical()` ở đó đã áp dụng bảng này cho mọi kết quả Edit.
2. Khi `replace_all` bị chặn, phần liệt kê hiện chỉ nêu tên của các vật giống nhóm, không nêu số dòng. Model không thể dùng `line` nếu không có số.
   Hãy cho câu trả lời đó nêu số dòng và tên vật của mọi chỗ, tối đa 12, theo đúng dạng của `place.choose` trong `v8/place.py`.
3. Thêm test vào `tests/test_v8.py`, cạnh `test_advice_of_the_shared_modules_is_taken_out`. Mẫu `ADVICE` trong file đó phải bắt được câu cũ.

**Xong khi:** `test.sh` báo `no new failure`; `edit_guidance.py` không đổi; bạn in được câu trả lời mới cho một `replace_all` bị chặn trên prefab.

### Việc 2: chạy lại bài 02 và 04 với LFM3

Làm sau việc 1. Không sửa mã khi đang chạy. Dùng lệnh `v8-place` ở mục 4.

Trả lời các câu hỏi sau, mỗi câu kèm số lượt và trích nguyên văn từ log:
1. Model có dùng `line` không? Nó có chọn đúng vật không?
2. Bao nhiêu Edit bị từ chối, và bao nhiêu lần gửi lại y hệt? `watch.py` in sẵn hai số này. So với 9 và 6 ở chat đầu của bài 02 lần trước.
3. Model còn dùng `replace_all` để đổi nhiều vật không?
4. Model có trích khối `[state]` trong suy nghĩ không? Nó hiểu đúng hay sai?
5. Khi test hiển thị xanh, bản sửa có đúng nguyên nhân không? Đọc file đã sửa. Không chỉ nhìn điểm.

Mốc so sánh từ các lần chạy v8 cũ với LFM3:

| Bài | Số lần chạy | Kết quả tốt nhất | Thường gặp |
|---|---|---|---|
| 02 | 4 | 14/14 một lần | 13/14 |
| 04 | 5 | 7/8 | 7/8, điểm 0 |

**Xong khi:** cả hai bài có dòng `GRADE`, hoặc bạn nêu rõ vì sao không có, và năm câu trên có câu trả lời.

### Việc 3: báo cáo, rồi dừng

Gửi chủ dự án báo cáo theo mục 7. Hỏi có commit và push không. Chờ trả lời.

Nếu được đồng ý, chỉ thêm đúng các file này:
```bash
git add frognano/harness/leaf_unity/v8 tests/test_v8.py docs/harness-v8-plan.md
```

Chạy `git diff --cached --stat` và đối chiếu danh sách trước khi commit. Push vào `v8-final`, không force push.

## 6. Bản đồ mã

Tất cả nằm trong `frognano/harness/leaf_unity/v8/`.

| File | Việc của nó |
|---|---|
| `environment.py` | Nhận lệnh của model. `_edit` xử lý Edit, `_one_place` chọn chỗ, `turn_starts` chuẩn bị khối `[state]` |
| `place.py` | Edit khớp nhiều chỗ: chọn theo số dòng, hoặc liệt kê từng chỗ |
| `spacing.py` | Edit `.cs` chỉ lệch khoảng trắng |
| `copied.py` | Bỏ số dòng và tên vật mà model chép nhầm vào `old_string` |
| `history.py` | Khối `[state]`, và mô tả ngắn cho Edit bị từ chối |
| `saved_values.py` | Giá trị đã lưu trong prefab và scene, kèm khi đọc script |
| `messages.py` | Câu chữ gửi cho model. `technical()` lọc câu của module dùng chung |
| `engine.py` | Chạy test trong lúc model nghĩ, giữ bản tốt nhất, chọn bản nộp |
| `toolset.py` | Mô tả 4 công cụ, và hiểu tên gọi khác của chúng |

Cấu hình: `configs/v8-multi-place.yaml`. Tắt từng phần bằng `v8_off`, ví dụ thêm `state_block` để đo riêng khối trạng thái.

## 7. Mẫu báo cáo

1. **Kết quả:** một câu cho mỗi việc: xong, chưa xong, hoặc chưa kiểm chứng.
2. **Bảng bài 02 và 04:** test hiển thị, điểm test ẩn, số Edit bị từ chối, số lần gửi lại, và có đúng nguyên nhân không.
3. **Trích nguyên văn** 2-4 đoạn suy nghĩ của model cho thấy harness giúp hoặc gây nhiễu.
4. **Câu chữ đã đổi:** cũ và mới, cạnh nhau.
5. **Điều chưa chắc:** một lần chạy chưa đủ để kết luận harness tốt lên.

Không viết "harness giúp" nếu chỉ thấy điểm tăng. Phải chỉ ra lượt nào model dùng thông tin đó.

## 8. Chưa chốt: hỏi chủ dự án, không tự làm

- **Edit có `old_string` giống hệt `new_string`:** harness đang trả lời `Edited … (1 replacement)` dù file không đổi. Câu đề xuất: `old_string and new_string are the same; the file is unchanged.`
- **`(script: 8f)` trong `saved_values`:** ở bài 08, model thấy hai giá trị khác nhau rồi kết luận nhầm `So the prefab is wrong`. Có thể chỉ in giá trị đang có hiệu lực.
- **`short_refusals` chưa chứng minh được tác dụng:** ở bài 02, model vẫn gửi lại y hệt 6 trên 9 lần.
- **Test ẩn của bài 08 trùng với test hiển thị.** Cần test ẩn hỏi điều khác, ví dụ tốc độ có tiến tới mức tối đa rồi dừng ở đó không.
