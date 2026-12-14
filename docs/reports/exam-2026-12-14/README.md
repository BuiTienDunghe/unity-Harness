# Tài liệu kỳ thi harness 13–14/12/2026

Báo cáo chính: `../exam-analysis-2026-12-14.md`.

| File | Nội dung |
|---|---|
| `exam-analysis.md` | Bảng số theo nhánh, so sánh cặp (McNemar), số lần bật từng thành phần của lớp agent (tạo bởi `analyze_exam.py`) |
| `task-matrix.md` | Ma trận theo task: giải được hay trượt, ở mỗi nhánh và model (tạo bởi `episode_table.py`) |
| `episodes.json` | Từng episode: phân loại thất bại, định vị, chi phí, các ghi chú đã bật (tạo bởi `episode_table.py`) |
| `analysis/` | Phân tích từng trajectory có trích số bước. Các file này do agent phụ viết theo `analysis/CONTEXT.md`; các kết luận chính đã được kiểm lại bằng script trước khi đưa vào báo cáo |
| `digest.py` | Script tạo bản tóm tắt dễ đọc của trajectory. Bản tóm tắt nặng khoảng 12 MB nên không commit; chạy lại script để tạo |
| `run-exam.sh` | Script chạy kỳ thi gọn: Qwen rồi FrogNano, thứ tự nhánh, ngưỡng GPU, chạy lại có chọn lọc. Có thể truyền `PAUSE_C` và `RERUN` |
| `rerun-grader-fix.sh` | Script chạy lại 6 episode bị lỗi bộ chấm, sau commit `5e11273` |
| `logs/` | Log kỳ thi. Các file `*-aborted-*` là hai lần chạy bị dừng giữa chừng: lần đầu với ngưỡng GPU 72 °C, lần sau với 2 seed chạy song song; kết quả của chúng không dùng |

Kết quả thô (trajectory, Assets đã giữ lại, bản chấm điểm) nằm ngoài repo, ở `C:\Users\dungbt06\unity-harness\ex\`.

Các script dùng đường dẫn tuyệt đối trên máy PC-dungbt và cần `PYTHONPATH` trỏ tới worktree `unity-Harness-v2`.
