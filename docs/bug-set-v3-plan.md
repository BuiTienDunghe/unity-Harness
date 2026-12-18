# Kế hoạch làm bộ lỗi v3 (2026-12-17, sửa 2026-12-18)

Trạng thái: **kế hoạch, chưa duyệt, chưa bắt đầu.** Lý do và chi tiết kỹ thuật nằm ở
[bug-set-v3-design.md](bug-set-v3-design.md). File này chỉ ghi phải làm gì, theo thứ tự nào, ai làm, và khi nào dừng lại hỏi bạn.

Bản sửa 2026-12-18 theo 6 nhận xét:
1. Cô lập keypoint mới khỏi 42 task cũ.
2. Khép kín ngưỡng ở chốt 2.
3. Bỏ lượt chạy hồi quy khi chưa có V6.
4. Sửa nhãn "S3", và đổi phép thử chính sang mức task.
5. Chia kỳ thi thành 2 đợt seed, chạy tiếp bằng resume.
6. Giảm việc cho người soạn lỗi.

## Tóm tắt một dòng

Bảy giai đoạn, khoảng **7 ngày làm việc + 30–60 giờ máy**. Bạn quyết ở bốn chốt: trước khi bắt đầu, sau pilot dev, trước khi đóng
băng bộ test, và trước khi chạy kỳ thi.

## Ai làm gì

| Vai | Ai | Làm | Không được làm |
|---|---|---|---|
| Người viết công cụ | Mình (Claude) | TestKit, keypoint, toán tử đột biến, script gắn nhãn, script chạy; **mã hoá spec task** từ phiếu của người soạn (code Python, bản sửa gần đúng); cổng kiểm; chạy và báo cáo | Chọn lỗi cho tập test (mình đã viết harness v4/v5) |
| Người soạn lỗi | Một thành viên Nhóm 03 không viết harness (chốt ở giai đoạn 0) | Phần dễ gây thiên lệch: chọn vật, chọn giá trị sai, viết đề bài theo mức L của task. Mỗi task một phiếu ngắn, khoảng 15–20 phút | Xem code harness v4/v5; chạy harness trên task trước khi đóng băng |
| Người duyệt | Bạn + một người nữa | Duyệt đề bài L2 (mỗi đề hai người), duyệt kết quả cổng kiểm | |
| Người quyết | Bạn | Bốn chốt bên dưới; lệnh chạy model; commit/push | |

Việc mình biết trước bộ test không làm lệch kết quả, vì kế hoạch này không sửa harness. Nếu về sau làm V6, V6 phải được phát triển
trên dev, không nhìn test.

## Giai đoạn 0: chốt quyết định (bạn, khoảng 15 phút)

1. Trả lời 5 câu ở mục 9 của bản thiết kế:
   1. Thêm keypoint và tuỳ chọn `Detail` vào TestKit (đề xuất: có).
   2. Họ lỗi `ProjectSettings/` (đề xuất: để sang v4).
   3. Ai soạn lỗi.
   4. Số seed (đề xuất: 2).
   5. Giữ 42 task cũ làm bộ hồi quy (đề xuất: có).
2. **Chốt luôn người soạn lỗi và quỹ thời gian.** Người soạn cần khoảng 1,5 ngày công (38 phiếu × 15–20 phút, cộng sửa lại sau cổng
   kiểm). Không cần làm liền mạch: rải trong ngày 3–6, phiếu dev phải xong trước ngày 4.
3. **Nếu không ai có đủ thời gian, chốt ngay phương án dự phòng**, không chờ tới giữa chừng mới đổi:
   - Mình tự chọn lỗi.
   - Nhãn trục do script độc lập gắn.
   - Prereg khoá trước khi chạy.
   - Hai người duyệt mỗi đề L2.
   - Báo cáo ghi rõ điểm yếu này.

**Chốt 1:** có câu trả lời và có tên người soạn (hoặc đã chọn phương án dự phòng) thì mới sang giai đoạn 1.

## Giai đoạn 1: TestKit (mình, 1,5–2 ngày, chỉ cần Unity, không cần GPU)

**Nguyên tắc: 42 task cũ không được thấy bất kỳ thay đổi nào.** Mọi task chạy trên cùng project gốc `games/redrunner`, phủ thêm một
lớp file lỗi lên trên. File test nhìn thấy `Assets/Tests/Visible/VisibleKeypointTests.cs` cũng nằm trong project gốc. Vì vậy:
- **8 KP mới nằm ở file riêng**, ví dụ `Assets/Tests/Visible/V3KeypointTests.cs` cho phần nhìn thấy và một thư mục test ẩn riêng cho v3.
  Các file này chỉ được đưa vào lớp phủ của task v3, không nằm trong project gốc. Task cũ vẫn chạy đúng 14 test nhìn thấy như trước.
- Test ẩn của task cũ đã được chép sẵn vào từng task (`tests/hidden/`). Nguồn test ẩn của v3 phải là thư mục riêng, để lỡ build lại
  task cũ cũng không kéo KP mới vào.
- Tuỳ chọn `Detail` mặc định là `Full`, và ở mức `Full` phải in **giống từng byte** như hiện nay.

Thứ tự làm, cái rủi ro nhất trước:
1. **Kiểm lớp phủ thêm được file test mới:** có kèm `.meta`, nằm trong assembly test, Unity biên dịch được.
   Nếu không được thì dùng hướng khác: tách theo `[Category("v3")]`, với điều kiện bộ lọc test của task cũ không đổi.
2. **Thử nhanh Animator trong batchmode** (KP4). Nếu Animator không chạy được khi `-nographics` thì bỏ KP4 và họ T4 ngay.
3. **Thử nhanh frame rate** (KP1) bằng `Time.captureDeltaTime` 1/30 và 1/120. Nếu kết quả lệch nhau giữa các lần chạy trên bản gốc thì nới ngưỡng hoặc bỏ T1.
4. Tuỳ chọn `Detail = Full | System | Symptom` cho thông báo trượt.
5. KP2, KP3, KP5, KP6, KP7, KP8.

**Xong khi:**
- Mỗi keypoint mới đạt 20 lần liên tiếp trên bản gốc.
- 42 task cũ vẫn qua cổng như trước.
- Workspace của một task cũ vẫn có đúng 14 test nhìn thấy, và output test nhìn thấy của nó giống từng byte với trước khi sửa.
- Một commit riêng trên BTD, sau khi bạn đồng ý.

## Giai đoạn 2: công cụ (mình, khoảng 1 ngày)

1. **Toán tử đột biến mới:**
   - Sửa tham số trong `.controller`.
   - Đổi `m_Layer`.
   - Sửa code liên quan thời gian và sự kiện (bỏ `Time.deltaTime`, đăng ký sự kiện hai lần).
2. **Script gắn nhãn trục P độc lập:** đếm vật cùng gốc tên và so giá trị field. Không import gì từ `frognano/`.
3. **Cổng kiểm:** lặp `--repeat 5` cho mọi task và 10 cho T1/T2. Thêm kiểm tra "chép theo số đông phải trượt" cho T8.
4. **Script chạy kỳ thi**, vá các thiếu sót của `run_v5_heldout_exam.ps1`:
   - Từ chối chạy khi cây làm việc còn thay đổi chưa commit.
   - Đặt `FROGNANO_UNITY_PORTS` riêng để không đụng demo Live.
   - Đặt `PYTHONIOENCODING` và ghi log ra file.
   - Xen kẽ thứ tự model/nhánh thay vì chạy hết một nhánh rồi mới sang nhánh kia.
   - **Chạy tiếp an toàn sau khi bị ngắt.** `run_matrix.py` đã có `resume: true`: các episode đã xong được giữ, chỉ chạy phần còn lại,
     và nó từ chối resume khi cài đặt khác lần trước. Script chỉ cần luôn dùng đúng thư mục kết quả cũ. Thêm một test: ngắt giữa chừng
     rồi chạy lại thì không episode nào bị chạy hai lần hoặc bị bỏ sót.
   - **Hai đợt seed là hai thư mục kết quả riêng:** đợt 1 với `seed: 42`, đợt 2 với `seed: 43`, cả hai đều `seeds_per_task: 1`.
     Không đổi `seeds_per_task` giữa chừng, vì như vậy resume sẽ bị từ chối. Dry-run phải xác nhận hai đợt cho seed lấy mẫu khác nhau.

**Xong khi:** có test cho các toán tử mới và cho resume, và dry-run của script chạy in đúng cờ cho mọi ô của cả hai đợt.

## Giai đoạn 3: tập dev + pilot (người soạn lỗi + mình, khoảng 1 ngày + nửa ngày máy)

1. Người soạn lỗi viết 8 phiếu dev: họ T1, T3, T5, T6 và 2 họ cũ.
2. Mình mã hoá phiếu thành spec, chạy cổng kiểm lặp và gắn nhãn L/P/S/F. Phiếu nào trượt cổng thì trả lại người soạn.
3. **Pilot:** A2 trên 8 task dev × 2 model = 16 episode, khoảng 2 giờ máy. Chỉ chạy khi bạn ra lệnh.

**Chốt 2, luật quyết định khép kín theo số episode A2 giải sạch trên 16:**

| Kết quả | Ý nghĩa | Làm gì |
|---|---|---|
| 0–3 / 16 (dưới 25 %) | Quá khó, mọi nhánh sẽ sát sàn | Người soạn nới bớt: thêm gợi ý L1, giảm số task S2 |
| 4–11 / 16 (25–69 %) | Đạt | Đi tiếp giai đoạn 4 |
| 12–16 / 16 (70 % trở lên) | Vẫn quá dễ | Đẩy thêm trục L2/P2 |

- 16 episode còn nhiễu lớn, nên xem kèm bảng theo từng task (8 dòng × 2 model). Chỉnh đúng task quá dễ hoặc quá khó, không chỉnh đều tay.
- Chỉ được chỉnh dev và quy trình soạn, không nhìn tập test. Mỗi vòng chỉnh thì chạy pilot lại.

## Giai đoạn 4: tập test + đóng băng (người soạn lỗi + mình, khoảng 2 ngày)

1. Người soạn lỗi viết 30 phiếu test:
   - Đủ 9 họ, họ mới ≥ 18 task, mỗi họ ≥ 2.
   - Instance khác hẳn dev.
2. Mình mã hoá spec và chạy cổng kiểm lặp, khoảng 5–6 giờ Unity. Task nào chập chờn thì trả lại người soạn.
3. Kiểm hạn mức trục: L2 ≥ 10, P2 ≥ 12, S2 ≥ 10. Thiếu thì người soạn bổ sung.
4. Hai người duyệt mỗi đề L2.
5. **Viết prereg**:
   - **Hai nhánh đem so:** A2 với V5. Đơn vị phân tích là **task**, không phải episode.
   - **Phép thử chính: hoán vị có cặp ở mức task.**
     - Với mỗi task t, lấy d_t = tỉ lệ giải sạch của V5 trừ tỉ lệ giải sạch của A2, mỗi tỉ lệ tính trên 4 lượt (2 model × 2 seed).
     - Thống kê là trung bình của d_t trên 30 task.
     - Đảo dấu ngẫu nhiên d_t theo từng task, 100 000 lần. Hai phía, α = 0,05.
   - **Kèm theo:** khoảng tin cậy 95 % cho trung bình d_t bằng bootstrap theo cụm task, 10 000 lần.
   - **Số liệu phụ:**
     - McNemar exact cho từng model, từng seed.
     - Phép hoán vị riêng cho từng model.
     - Số bước trung bình trên các task cả hai nhánh cùng giải được.
   - **Thăm dò, không kết luận:** bảng chia theo trục L, P, S, F và theo họ lỗi.
   - **Giữa hai đợt seed:** chỉ được kiểm tra hạ tầng (log, cổng Unity, timeout, episode lỗi hạ tầng). Không xem kết quả giải được
     hay không. Không được dừng sớm hay đổi kế hoạch dựa trên kết quả đợt 1.
6. Tính `HASHES.json`.

**Chốt 3:** bạn duyệt prereg, rồi mình commit và push task, hash và prereg. Đây là mốc đóng băng: từ đây không sửa task.

## Giai đoạn 5: kỳ thi (máy, 30–60 giờ, chia 2 đợt)

- **Chốt 4: chỉ chạy khi bạn ra lệnh.** Bạn chọn nơi chạy: PC hay Colab L4.
- **Đợt 1:** `seed: 42`, 30 task × 2 model × 2 nhánh = 120 episode.
- **Kiểm tra giữa đợt:** chỉ kiểm hạ tầng, như prereg ghi. Episode nào lỗi hạ tầng thì chạy lại bằng `--rerun-failed-with`.
- **Đợt 2:** `seed: 43`, 120 episode, chỉ chạy khi bạn ra lệnh.
- Giữ giới hạn nhiệt GPU như hiện nay. Không chạy demo Live cùng lúc.
- Nếu bị ngắt giữa chừng, chỉ chạy tiếp (resume) khi bạn nói.
- Thời gian: lần trước trung bình khoảng 6 phút mỗi episode, tức khoảng 24 giờ cho 240 episode. Lỗi khó sẽ chạm 50 bước nhiều hơn,
  cộng thời gian chờ GPU nguội, nên ước lượng 30–60 giờ.

**Bộ hồi quy:** không chạy trong kế hoạch này. Harness không đổi và 42 task cũ không đổi (giai đoạn 1 bảo đảm điều này), nên kết quả
A2 và V5 trên 42 task cũ vẫn dùng được. Chỉ chạy bộ hồi quy khi có bản V6 sửa code harness.

## Giai đoạn 6: báo cáo (mình, nửa ngày)

- Phép thử chính và khoảng tin cậy, đúng như prereg.
- Số liệu phụ: McNemar, kết quả riêng từng model.
- Bảng chia theo trục L, P, S, F và theo họ lỗi, ghi rõ là phần thăm dò.
- Số bước, thời gian, các lỗi lặp lại của model, kèm 2–3 trích đoạn forensic.
- Ghi rõ những gì lệch khỏi prereg, nếu có.

## Lịch dự kiến

| Ngày | Việc |
|---|---|
| 1–2 | Giai đoạn 1 (TestKit) |
| 3 | Giai đoạn 2 (công cụ); người soạn viết phiếu dev song song |
| 4 | Giai đoạn 3 (mã hoá dev, cổng dev, pilot) → chốt 2; người soạn bắt đầu phiếu test |
| 5–6 | Giai đoạn 4 (mã hoá test, cổng test, prereg) |
| 7 | Đóng băng → chốt 3 |
| 7–10 | Giai đoạn 5 (đợt 1, kiểm hạ tầng, đợt 2; chạy qua đêm) → giai đoạn 6 |

Lịch này giả định pilot dev đạt ngay lần đầu. Mỗi vòng hiệu chỉnh thêm khoảng nửa ngày.

## Không làm trong kế hoạch này

- Không sửa harness v5, không thêm cờ `unity.*` mới.
- Không thêm tool cho agent.
- Không làm họ lỗi `ProjectSettings/`.
- Không chạy bộ hồi quy 42 task.
- Không sửa câu chữ trong báo cáo kỳ thi mù cũ.
- Không chạy model khi chưa có lệnh của bạn.

## Khi nào dừng sớm

- **Giai đoạn 1, lớp phủ:** không thêm được file test mới, và cũng không tách được theo category mà giữ nguyên task cũ → báo bạn trước khi làm tiếp.
- **Giai đoạn 1, keypoint:** cả KP1 lẫn KP4 đều không ổn định → báo bạn. Họ T1 và T4 rơi khỏi kế hoạch, bộ test còn 7 họ.
- **Giai đoạn 3:** sau hai vòng hiệu chỉnh, pilot vẫn ngoài 4–11/16 → dừng lại bàn lại các trục.
- **Giai đoạn 4:** dưới 30 task qua cổng → chạy với số task có được, và ghi lực thống kê thấp hơn vào prereg trước khi chạy.
