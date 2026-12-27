# vf-hehe (27/12/2026)

Chép từ `vf-dung` (`uh-vfdung`, bản lúc 17:38), sửa theo log. Lõi là v7 (63413d3). Mã ở worktree `uh-vfhehe`, nhánh `vf-hehe`, cấu hình `configs/vf-hehe.yaml`.
Đã chạy: 5 lỗi nhiều chỗ với Qwen (sửa đủ 2/5), 3 lỗi khó với Nanbeige (sửa thật 2/3, là các lỗi đã dùng để chỉnh). Điểm thi chính thức vẫn là v7 + Qwen3.5-4B: qua 73/78, sửa thật 61/78. Nhận xét về ba bản v7, v8-clean, v8-final: `phase0/runs/vf-dung-review-2026-12-27/NHAN-XET.md`.

Chạy, **không** thêm `--loop-arm`:

    python scripts/run_matrix.py --config configs/vf-hehe.yaml --out <thư mục> --models <model> --conditions F4

Trên máy khác, đặt trước khi chạy: `UNITY_EDITOR_PATH` (Unity 2022.3.62f3), `FROGNANO_UNITY_WORKSPACES` (đường dẫn ngắn, ví dụ `D:\\uw`), `FROGNANO_MODEL_BASE_URL`, `FROGNANO_LOCAL_TASKS` (thư mục chứa các bài). Docker phải đang mở. Không sửa mã khi đang so sánh các bản.

## Từ log đến chỗ sửa

| Thấy trong log | Sửa | Đo được gì (không dùng model) |
|---|---|---|
| `--loop-arm rescue` thay cả mục `loop:`, nên vf-dung mất phần cắt ngữ cảnh; bỏ tuỳ chọn đó thì mất phần cứu lượt nghĩ quá dài (có mặt ở 23/99 lượt của v7, 5 lượt trong đó qua test) | Ghi cả hai vào `loop:`; `run_matrix.py` từ chối `--loop-arm` khi cấu hình có mục `loop:` riêng | Test đi từ dòng lệnh tới giá trị có hiệu lực |
| ex-rr-02, Nanbeige, lượt 1: viết lại đúng dòng sai (chưa chắc đúng công thức) nhưng thiếu `//` ở chú thích, không biên dịch được. v7 đếm đó là "1 test trượt" và dặn lượt sau "did not fix the bug, so do not make the same changes again" | `untested_notes`: nói rõ là chưa biên dịch được, chưa ai thử, kèm lỗi và phần mã | 6 lượt bỏ đi trong các log cũ kết thúc như vậy. Ghi chú mới cho ex-rr-02 có đủ dòng sửa đúng. Đây là sửa một lời nói sai; tác dụng mới dựa trên một ca |
| Nanbeige đầy 90k sau 18-25 bước. vf-dung cắt theo số lượt, đụng cả bài ngắn của Qwen | `mask_from_tokens: 60000`: chỉ cắt khi prompt vượt khoảng 60k token | Phát lại log: Nanbeige từ 73-97k còn cao nhất 60k; chỉ đụng 14/99 lượt của Qwen + v7. Giữa hai lần cắt, phần đầu prompt không đổi nên máy chủ không phải đọc lại |
| Nanbeige ghi phát hiện trong phần suy nghĩ; vf-dung chỉ giữ 1 lượt | `past_reasoning: as_served`: giữ hết suy nghĩ cũ, chỉ cắt kết quả tool | Như trên |
| 5/7 lượt trượt của Nanbeige không sửa gì lần nào. Lời nhắc không đủ: 60/317 lần nhắc có sửa trong 3 lượt sau, không nhắc thì 104/678 | `act_gate_tokens: 50000`: prompt tới 50k mà chưa đổi gì thì chỉ được sửa hoặc chạy test cho tới khi file game đổi, tối đa 6 lượt | Trong log cũ điểm này gặp ở 9/239 lượt của Qwen, không lượt nào qua test, và cả 7 lượt trượt của Nanbeige. Ngưỡng chọn trên chính các log này. **Chưa đo việc ép sửa có ra bản sửa đúng không** |
| Lời nhắc đếm theo lệnh, Nanbeige gọi 3 lệnh mỗi lượt nên hết nhắc ở bước 11 | `idle_by_turns` | Qwen gọi 0,9 lệnh mỗi lượt nên gần như không đổi |
| Ba ghi chú cùng lúc: 15/176 lần chạy test của v7, lần nào danh sách dòng đã chạy cũng bị bỏ | `note_budget: 3` | |
| Chạy riêng vài test có thể trượt vì lỗi sót của scene (đã gặp trên mã đúng) | `confirm_targeted`: lỗi lạ thì chạy lại cả bộ | Có test |
| `calm_idle_note`: 2/19 lần được nghe theo, câu của v7 20/93 | Tắt, dùng câu của v7 | Khác model nhỏ, số ít |

Hai lỗi nữa của bản chép, đã sửa. Khối `[state]` ghi "0/14 passed" ngay dưới ghi chú "every visible test passes" sau khi harness trả một file về (thấy lúc thử với Unity thật); giờ nó nói trạng thái hiện tại.
`LeafExtension` thiếu giá trị mặc định cho `warm`, làm trượt một test có sẵn.

## Đã kiểm
- Cả bộ test (trừ `test_free_tasks.py`): 1.135 đạt, 71 trượt, đúng 71 test đã trượt ở v7 trên máy này. Test riêng: 24 đạt.
- Unity thật, container thật, lệnh viết sẵn thay cho model (`phase0/runs/vf-hehe-2026-12-27/live.py`, ex-rr-02): khoá đọc đúng 2 lượt rồi mở; bản sửa đúng nhưng không biên dịch được được chuyển sang lượt sau là "NOT TESTED";
  lượt sau dùng lại Unity đang mở (khoảng 41 giây, tính cả container và test đầu); bản sửa sai bị trả về, có in lại dòng đang có; Edit lệch khoảng trắng được nhận; file làm hỏng thêm bị trả về; test ẩn qua.
- Soát lại lúc tối 27/12, sửa ba chỗ: bản sửa nằm cùng lượt với `run_tests` bị mất khỏi ghi chú cho lượt sau; lỗi lạ ở lần chạy vài test bị bỏ qua khi có kèm một lỗi đã biết; câu "after 0 more turn(s)" ở lần khoá đọc thứ hai. Unity thật chạy trước ba sửa đổi này.
- Chưa kiểm: cắt ngữ cảnh với model thật (mới phát lại trên log), và mọi tác dụng lên số lỗi sửa được.

## Giữ nguyên từ vf-dung
`state_block`, `targeted_probes`, `harm_newest_first`, `undo_shows_lines`, `neutral_undo_note`, `peers_override_only`, `edit_respace`, `no_op_edit_guard`, `count_waits_once`, `defer_given_up_grade`, `grade_given_up`, `fresh_attempt_warm`, `real_editor_state`.
Khác v7 mà không nằm trong các cờ: ngữ cảnh 90.112 (kỳ thi 122.880; Qwen + v7 cao nhất 88k), tối đa 5 lượt thử thêm thay vì 3.

## Không có trong bản này
Ghép và chia bản sửa (vf12: 0/11 lỗi khó), `multi_file_safe`, Bash chạy thẳng trên máy, các cờ ghi chú của v7.1 và vf9. `test_after_edit` và `stop_when_green` của vf8 cũng không có, nhưng không phải vì có hại rõ: trong 5 lần dừng kiểu đó 3 lần đúng, 1 lần mất bản sửa đúng.

## Giới hạn
- Qwen thường không nhận ra dòng sai. Không phần nào ở đây chữa điều đó.
- Cắt ngữ cảnh có giá: ở 6/7 lượt của Nanbeige, có file chỉ được đọc trước chỗ cắt, muốn xem lại phải đọc lại. Thử nghiệm phát lại ngày 10/12 (cắt theo số lượt) thấy model sửa ít đi khi có cắt.
- Khoá đọc ở 50k đến trước chỗ cắt, nhưng ở 2/7 lượt (ex-rr-08 lượt 1, ex-rr-22 lượt 1) nó đến trước khi model nêu rõ chỗ sai.
- Nhiều thay đổi bật cùng lúc: một lượt chạy cho biết cả bản hơn hay kém, không cho biết phần nào có ích. Vết của từng phần có trong `leaf_extension` (`act_gate`, `loop_control`, `warm_start`, `note_budget`) và `fresh_attempt`.
- Studio và `scripts/free_tasks.py` luôn thêm `--loop-arm rescue`, nên chưa chạy được với cấu hình này.
- Nếu dùng lại Unity thất bại lúc gần hết giờ, lượt sau có thể chỉ còn khoảng 90 giây. Lượt trước đó vốn đã trượt nên không mất kết quả, chỉ phí thời gian.
