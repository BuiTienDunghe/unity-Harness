# Đề xuất ngưỡng GO/NO-GO (bản nháp, chờ nhóm chốt)

Trạng thái: **đề xuất, chưa chốt.** Các con số dưới đây là ngưỡng để quyết định, không phải kết quả đo. Khi nhóm chốt
xong, chép vào `legacy/unity-harness-pilot/configs/pilot.yaml` (mục `gonogo`) và vào preset của bước 3, trước khi
chạy pilot trên Unity thật.

Có hai cổng. Cổng 1 quyết định có được chuyển từ Leaf-Local sang Leaf-Unity (bước 2) hay chưa. Cổng 2 là bộ tiêu chí
pilot trong kế hoạch nghiên cứu, áp lên lần pilot trên Unity thật.

## Cổng 1: Leaf-Local đủ tin để làm nền

Cổng này chỉ hỏi hạ tầng có đáng tin không, không hỏi model giỏi đến đâu.

| Tiêu chí | Ngưỡng đề xuất | Hiện trạng |
|---|---|---|
| Verifier đúng với lời giải mẫu | Lời giải mẫu ra 1, code gốc ra 0, trên mọi task dùng | Đạt trên 3 task S3 (2 task requests bị loại vì lỗi task) |
| Lỗi hạ tầng | 0 episode lỗi hạ tầng trên S1–S3 | Đạt (S1 6/6, S2 12/12 với hai tag -fn, S3 6/6 episode không lỗi hạ tầng) |
| Đếm token context | Đếm bằng tokenizer thật của từng model, ghi trong `summary.json` | Đạt (Phase 0d) |
| Baseline giữ nguyên | `git diff upstream-main -- frognano/harness/leaf/agent.py` rỗng | Đạt |

Vì sao không đòi resolve rate ở cổng này: S2 chạm trần (6/6) và S3 chỉ có 3 task × 1 seed, nên con số không mang
thông tin so sánh. Đòi một resolve rate ở đây là đặt ngưỡng trên nhiễu.

## Cổng 2: pilot trên Unity

Năm tiêu chí đầu lấy từ kế hoạch nghiên cứu. Tiêu chí "trần" và "lỗi hạ tầng" là đề xuất thêm, vì pilot headless
cho thấy vấn đề thật là trần chứ không phải sàn.

| Tiêu chí | GO khi (đề xuất) | Nếu NO-GO | Vì sao chọn mức này |
|---|---|---|---|
| Điểm sàn | Trên task dễ, điều kiện tốt nhất đạt ≥ 20% và cận dưới CI 95% (bootstrap theo task) > 0 | Hạ độ khó task trước khi làm tiếp | Cận dưới > 0 mới chứng tỏ "khác 0 rõ rệt" như kế hoạch viết. 20% là nhận định: thấp hơn mức đó thì đa số task ra 0 ở mọi điều kiện, so sánh theo cặp gần như không còn cặp nào khác nhau |
| Trần (mới) | Trên tập test, điều kiện tốt nhất ≤ 80% | Thêm task khó (bước 6) trước khi so F0–F4 | Headless đạt 93% / 90%: khi gần trần, chênh lệch F4 − F3 bị nén về 0 và H1/H2 không kiểm được |
| Thời gian | Median thời gian một episode ≤ ngân sách giờ máy × 3600 / số episode của thí nghiệm đầy đủ | Thu hẹp tập task, bỏ hướng C | Xem bảng ngân sách bên dưới. Ngưỡng nên suy ra từ số giờ PC nhóm thật sự có |
| Nguyên nhân thất bại | Lặp vòng + bịa API + làm hỏng file asset chiếm ≤ 30% số episode thất bại | Sửa harness nền trước khi làm hướng A | Nếu phần lớn thất bại là do harness, so sánh F0–F4 đo harness chứ không đo dạng phản hồi |
| Verifier | Bắt 100% mutant tập dev, chấp nhận 100% lời giải mẫu và lời giải đúng thay thế | Sửa verifier trước khi dùng làm tín hiệu | Tập kiểm chứng nhỏ (cỡ 10 mutant, 5 lời giải thay thế), nên một lỗi đã là tín hiệu thật |
| Lỗi hạ tầng (mới) | ≤ 5% episode kết thúc vì lỗi hạ tầng (Unity crash, timeout Editor, MCP mất kết nối) | Sửa runner trước khi chạy hàng loạt | Lỗi hạ tầng bị chấm 0 sẽ trộn vào tỉ lệ thành công của mọi điều kiện |
| Quyền dùng model lớn | Giảng viên đồng ý cho dùng offline | Bỏ hướng C | Giữ nguyên kế hoạch |

### Ngân sách thời gian

Thí nghiệm đầy đủ theo PLAN.md: 5 điều kiện × 4 model × số task × 3 seed. Với 30 task là 1 800 episode.
Ngưỡng median mỗi episode theo số giờ PC dành được:

| Giờ PC cho thí nghiệm chính | Median tối đa mỗi episode |
|---|---|
| 50 giờ | 100 s |
| 100 giờ | 200 s |
| 150 giờ | 300 s |
| 300 giờ | 600 s |

Pilot headless đo được median 31 s/episode, nhưng đó là headless. Unity batchmode khởi động Editor mỗi lần chạy test,
nên thời gian thật sẽ dài hơn; dài hơn bao nhiêu phải đo trên Unity. Nếu vượt ngưỡng, hai cách thu hẹp ít tốn nhất là
bỏ bớt một model (Qwen3.5-2B) hoặc chạy F0/F1 trên tập con.

## Nhóm cần chốt

1. Ngưỡng sàn (20%?) và trần (80%?).
2. Số giờ PC dành cho thí nghiệm chính, từ đó ra ngưỡng thời gian.
3. Ngưỡng nguyên nhân thất bại do harness (30%?).
4. Có thêm hai tiêu chí mới (trần, lỗi hạ tầng) không.
