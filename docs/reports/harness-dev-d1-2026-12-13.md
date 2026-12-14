# Báo cáo D1: cải tiến lớp agent của harness (2026-12-13)

Theo NEWPLAN.md. Mọi số liệu dưới đây là của dev, 1 seed. Đây là kiểm tra cơ chế, chưa phải kết luận; kết luận chỉ lấy từ
kỳ thi trên tập test. Code nằm trên nhánh `BTD-v2`, chưa commit (mỗi lần chạy lưu kèm bản diff để truy lại).

## 1. Kết quả trên 12 task dev

| Cấu hình | Qwen3.5-4B | FrogNano-4B |
|---|---|---|
| v1, F2 (loop pilot, thăm dò sàn), seed 0 | 7/12 (asset 3/6, code 4/6) | 7/12 (asset 2/6, code 5/6) |
| v2 + F4, chỉ 6 task asset | 5/6 | – |
| **v3, vòng 1** | **11/12** (asset 6/6, code 5/6) | – |
| **v3 + M4 + M3b, vòng 2** | **11/12** (asset 6/6, code 5/6) | **11/12** (asset 5/6, code 6/6) |

Ghi chú: v1 với Qwen chạy trên Colab L4, các lần còn lại chạy trên PC.

| Trung vị mỗi episode | Qwen v1 | Qwen v3 vòng 2 | FrogNano v1 | FrogNano v3 |
|---|---|---|---|---|
| Số lượt | 33 | 12 | 48 | 28 |
| Số lượt để giải xong | 21 | 8 | 31 | 20 |
| Ký tự suy nghĩ | 29,6k | 6,6k | 31,1k | 29,9k |
| Context lúc cao nhất | 49k | 18,5k | 51k | 31k |
| Tỷ lệ tool lỗi | 4,9% | 5,3% | 4,1% | 2,1% |
| Lượt nghĩ bị cắt | 2 episode | 0 | 0 | 0 |

## 2. Từng thành phần đã làm gì (log của các vòng v3)

| Thành phần | Số lần bật | Ngay sau đó |
|---|---|---|
| Ghi chú giá trị đã lưu (M6) | Qwen 8–9 lần mỗi vòng; FrogNano 13 lần | Lần sửa kế tiếp trúng file lỗi 4/8 và 4/9 (Qwen), 3/13 (FrogNano) |
| Sửa tham số tool Unity (M2) | 1–2 lần mỗi vòng | Trúng file lỗi; ví dụ `a2-jump-prefab` giải trong 11 lượt, trong khi lần chạy F4 trước mất 35 lượt |
| Edit chịu lệch thụt dòng (M2) | 4–5 lần mỗi vòng | Edit được áp đúng chỗ, không mất lượt |
| Ghi chú bám chết (M3) | 1 lần (Qwen vòng 2) | Lần sửa kế tiếp trúng file lỗi; task giải được |
| Nhắc chạy test (M3b) | 4 lần (Qwen vòng 2) | – |
| Dàn ý file YAML lớn (M4) | 6 lần (Qwen vòng 2) | Không có Edit nào hỏng vì dàn ý |
| Bộ phát hiện lặp và chốt lượt (M1) | 7 lần, trong lần chạy F4 trên task asset; 0 lần ở v3 | v3 không còn lượt nghĩ nào bị cắt |

## 3. Các lần trượt

- **Qwen, `c1-spike-normal` (cả hai vòng):** F4 xếp đúng file `Spike.cs` lên đầu. Model đọc file đó rồi lạc sang tìm cấu
  hình layer trong scene suốt 50 lượt, không sửa gì.
  - Đã cân nhắc một ghi chú "khám phá quá lâu mà không sửa" và quyết định không làm. Theo log, đi 15 lượt liền không sửa
    và không chạy test xảy ra ở 19/25 episode thất bại, nhưng cũng ở 12/41 episode giải được, nên ghi chú sẽ chen ngang cả
    những lần khám phá đúng hướng.
- **FrogNano, `a2-generate-range`:**
  - Ghi chú giá trị bật 4 lần, nhưng giá trị trong scene (100) trùng với initializer trong C#, nên ghi chú không chỉ ra
    chỗ lệch.
  - Muốn biết 100 là sai phải đọc mô tả lỗi ("used to be about 400").

## 4. Hạ tầng

- **Leaf gốc trên RedRunner:** chạy được. Lần chạy thử giải được `c1-no-jump`, sửa "mù" vì không chạy được test.
  - Lần đầu lỗi vì đường dẫn lưu Assets vượt 260 ký tự. Đã xử lý bằng thư mục output ngắn (`C:\...\lo1`, `ex\...`).
- **GPU chỉ bận khoảng 30% thời gian.** Một episode v3 gồm: mở Unity khoảng 89 s, agent khoảng 180 s (model khoảng 90 s),
  chấm khoảng 124 s.
  - Chỗ nghẽn là RAM: khả dụng chỉ 1–3 GB, nhân Windows và driver giữ 7,3 GB sau 12 ngày không khởi động lại.
  - Chủ dự án sẽ khởi động lại PC trước kỳ thi. Sau đó chạy song song hai model (NEWPLAN mục 6b).
- **Sự cố đã xử lý:** việc dừng một tác vụ nền không tắt hẳn script con.
  - Hậu quả: một lần kiểm 6 task giữ riêng đã chạy song song với vòng 2 lúc 10:27–10:47.
  - Kết quả của lần đó được để riêng sang thư mục `old-partial-1027` và không dùng. Sau đó chạy lại phần kiểm, mỗi lần 2
    task.

## 5. Bước tiếp theo

1. Kiểm nhóm task giữ riêng (đang chạy), rồi khoá bằng mã băm. Còn 5 task: 2 task A3 (ghi đè trong scene: độ mượt tăng tốc,
   trọng lực) và 3 task A2 (lỗi trong prefab: độ mượt tăng tốc, trọng lực, số xu tối thiểu của rương Middle_9).
   - Bỏ task thứ sáu (đổi hàm gọi khi nhân vật chết, bằng ghi đè trong scene): lỗi đó không làm test ẩn trượt lần nào
     trong 10 lần chạy.
   - Rút ngắn id task (`rr-ho-*`): id dài làm đường dẫn Library khi chấm vượt giới hạn của Windows.
2. **Đóng băng harness** (cần chủ dự án duyệt): commit code v3 thành các commit theo chủ đề trên `BTD-v2`, rồi push.
3. Chủ dự án khởi động lại PC. Sau đó chạy kỳ thi: 3 nhánh × 2 model × 30 task × 2 seed, cộng nhóm task giữ riêng.

Script: `phase0/runs/exam-configs/run-exam.sh`. Cấu hình: `exam-a0-leaf-original.yaml`, `exam-a1-unity-f4.yaml`,
`exam-a2-full.yaml`.
