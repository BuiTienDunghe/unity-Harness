# Thiết kế bộ lỗi v3: khó hơn và đa dạng hơn (phác thảo, 2026-12-17, sửa 2026-12-18)

Trạng thái: **bản phác thảo, chưa duyệt, chưa viết code.** Các ứng viên lỗi ở mục 4 mới đọc từ code game, chưa qua cổng kiểm.
Chỗ nào là suy luận thì ghi rõ. Tài liệu này nối tiếp [task-set-v2-proposal.md](task-set-v2-proposal.md) và
[task-test-references.md](task-test-references.md) (cổng kiểm 11 điều kiện, toán tử đột biến), không thay chúng. Thứ tự việc,
người làm và các chốt nằm ở [bug-set-v3-plan.md](bug-set-v3-plan.md).

Sửa 2026-12-18:
- Trục S chỉ có ba mức, nên các nhãn "S3" ở mục 4 được đổi thành S2.
- Keypoint mới nằm ở file riêng, chỉ dùng cho task v3 (mục 5).
- Bộ hồi quy chỉ chạy khi có V6 (mục 6).
- Phép thử chính đổi sang mức task (mục 7, 8).
- Kỳ thi chia 2 đợt seed (mục 8).
- Việc của người soạn lỗi được thu hẹp (mục 7, 9).

## Tóm tắt

Bộ 42 task hiện tại cùng 15 task kỳ thi mù V5 không còn phân biệt được các harness. A2 đã giải sạch 27/30 lượt ở kỳ thi mù, V5
cũng 27/30. Lý do: gần như mọi lỗi chỉ đổi một chỗ, luôn có vật mẫu để chép, đề bài và test lộ vị trí, và chỉ thuộc vài họ lỗi.

**Đề xuất:** bộ v3 gồm **8 task dev + 30 task test**. Mỗi task được gắn nhãn theo bốn trục độ khó (mục 3), lấy từ **9 họ lỗi**,
trong đó 6 họ chưa có trong bộ cũ (mục 4). Cần thêm khoảng 8 keypoint test mới (mục 5). Task do người không viết harness soạn,
được băm và commit trước khi chạy (mục 7). Mục tiêu hiệu chỉnh: **A2 giải sạch khoảng 25–69 % trên tập dev**, để còn chỗ cho
harness tốt hơn thể hiện.

## 1. Vì sao bộ hiện tại quá dễ (số đo)

| Dấu hiệu | Số liệu |
|---|---|
| Chạm trần | Kỳ thi mù: A2 27/30, V5 27/30, McNemar p = 1,0. Chỉ còn số bước là khác nhau. |
| Một chỗ, một giá trị | Toàn bộ lỗi asset của bộ test đổi một field (`m_IsTrigger`, `m_Enabled`, `m_IsActive`, `m_UseOnTriggerEnter2D`) hoặc xoá một component. Lỗi code đổi hoặc xoá một dòng. |
| Luôn có mẫu để chép | Vật bị lỗi gần như luôn có hàng chục bản cùng loại còn đúng (Water, Coin, Saw, Spike). Sửa được bằng cách chép theo số đông, không cần hiểu game. |
| Lộ vị trí | Đề bài gọi đúng tên vật ("one of the water hazards"). Test trượt in tên vật và tên block (`Describe` trong `RedRunnerKeypoints.cs`: "Water 'Water (18)' at (x, y) in the block"). |
| Ít họ lỗi | Bộ 10 task mới của kỳ thi mù: 7 task lặp lại khuôn lỗi đã có trong 30 task test, chỉ khác block. |

Bộ cũ vẫn có giá trị: hồi đầu A0 chỉ đạt 6/30, A1 14/30, A2 20/30. Nó "dễ" so với harness hiện tại. Đề xuất giữ 42 task cũ
làm **bộ hồi quy** (harness mới không được tụt điểm trên đó), không dùng làm thước đo chính nữa.

## 2. Mục tiêu đo

1. **Còn khoảng cách:** trên tập dev, A2 giải sạch khoảng 25–69 %, tức 4–11 trên 16 episode của pilot. Dưới mức đó thì mọi nhánh
   cùng sát sàn, từ 70 % trở lên thì lại chạm trần. Luật xử lý từng vùng nằm ở chốt 2 của plan.
2. **Nói được mạnh, yếu theo trục:** báo cáo chia kết quả theo từng trục ở mục 3, không chỉ một con số tổng.
3. **Không thiên lệch người viết:** người soạn lỗi không xem code harness v4/v5 và không chạy harness trên task trước khi đóng băng.
4. **Đánh giá đúng lực thống kê:** đơn vị phân tích là task (30 task). Hai model và hai seed trên cùng một task chỉ giúp giảm nhiễu
   trong từng task, không được đếm như 120 mẫu độc lập (xem mục 8).

## 3. Bốn trục độ khó (mỗi task gắn một nhãn trên mỗi trục)

| Trục | Mức 0 (dễ) | Mức 1 | Mức 2 (khó) |
|---|---|---|---|
| **L: lộ vị trí** | Đề bài gọi tên vật hoặc block | Đề bài chỉ gọi tên hệ thống ("xu", "điểm số") | Đề bài như người chơi báo lỗi, chỉ có triệu chứng ("thỉnh thoảng chơi lại thì nhảy không lên"); test nhìn thấy không in tên block |
| **P: có mẫu để chép** | Nhiều bản cùng loại, số đông ≥ 80 % đúng | Ít bản cùng loại, hoặc bản cùng loại cũng khác nhau hợp lệ | Không có bản nào để so: vật duy nhất (RedRunner, GameManager, Generation Settings, camera), hoặc giá trị phải suy từ thiết kế |
| **S: phạm vi** | Một chỗ | Hai chỗ cùng tầng (hai field trong một prefab) | Khác tầng: code + asset, hoặc nguyên nhân nằm xa chỗ thấy triệu chứng |
| **F: họ lỗi** | Họ đã có (A1–A5, C1–C4, M) | | Họ mới ở mục 4 |

**Hạn mức cho 30 task test (đề xuất):** L2 ≥ 10, P2 ≥ 12, S2 ≥ 10, họ mới ≥ 18. Một task có thể khó trên nhiều trục cùng lúc,
và nên có vài task khó trên cả bốn trục.

**Gắn nhãn trục P bằng script độc lập, không dùng code harness.** Script chỉ đếm các vật cùng gốc tên và so giá trị field. Nếu
lấy bộ kiểm so sánh vật cùng loại của v5 làm công cụ gắn nhãn, người soạn sẽ vô tình chỉnh task theo đúng điểm yếu của v5.

## 4. Họ lỗi (ứng viên trên RedRunner, chưa qua cổng)

Ký hiệu: **[mới]** là họ chưa có trong bộ cũ; **KP** là keypoint test cần thêm ở mục 5.

| Họ | Ý | Ứng viên cụ thể (file đã đọc) | Trục khó điển hình | KP mới |
|---|---|---|---|---|
| **T1 thời gian, frame rate** [mới] | Hành vi phụ thuộc tốc độ khung hình | `PathFollower.cs:101` bỏ `Time.deltaTime` (chuỳ, vật di chuyển chạy nhanh gấp nhiều lần khi FPS cao); logic vật lý chuyển từ `FixedUpdate` sang `Update`; `CameraControl.cs:49` | P2, L2 | KP1 |
| **T2 vòng đời, thứ tự** [mới] | Đăng ký hoặc huỷ sự kiện sai chỗ, thứ tự `Awake`/`Start` | Đăng ký `GameManager.OnReset` hai lần (ví dụ chuyển từ `Awake` sang `OnEnable`) khiến sau khi chơi lại xu được cộng đôi hoặc tốc độ reset sai; `UICoinText`/`UICoinImage` đăng ký trước khi `GameManager.Singleton` sẵn sàng | S2, L2 | KP2, KP5 |
| **T3 trạng thái qua lượt chơi** [mới] | Chơi lại không khôi phục đủ | `GameManager.cs:157` bỏ điều kiện `m_Score > m_HighScore` (kỷ lục bị ghi đè bằng điểm thấp hơn); `RedCharacter.Reset` không đặt lại tốc độ hoặc trạng thái `m_Guard`/`m_Block` | P2, L1–L2 | KP3, KP2 |
| **T4 hợp đồng tên code–Animator** [mở rộng A5] | Tên tham số hoặc trạng thái Animator không khớp | Đổi tên tham số `IsGrounded`/`IsDead` trong `RedRunner.controller` (code ở `RedCharacter.cs:350–351` vẫn gọi tên cũ, Unity chỉ in cảnh báo); `Chest.controller` tham số `Open` | P2, S2 | KP4 |
| **T5 cấu hình vật lý của vật duy nhất** [mới] | Sai cấu hình trên prefab nhân vật hoặc vật chỉ có một bản | `m_Layer` của nhân vật trong `RedRunner.prefab` sang layer bị bảng va chạm bỏ qua; `Rigidbody2D` `m_Simulated`/`m_CollisionDetection`/`m_Interpolate`; vật liệu ma sát của collider chân | P2, S1 | dùng KP sẵn có |
| **T6 giá trị phải suy luận** [mới] | Không có giá trị đúng để chép, phải tính từ thiết kế | `GroundCheck` `m_RayDistance` quá ngắn (thỉnh thoảng không nhảy được khi chạy nhanh); `m_JumpStrength` kết hợp `m_GravityScale` đều lệch (sửa một cái không đủ); `m_GenerateRange` của địa hình nhỏ hơn tầm camera | P2, S2 | dùng KP sẵn có |
| **T7 nguyên nhân xa triệu chứng** [mới] | Thấy lỗi ở A nhưng gốc ở B | Xu không nhặt được vì nhân vật mất component hoặc layer mà `Coin.OnTriggerEnter2D` cần (triệu chứng ở xu, nguyên nhân ở `RedRunner.prefab`); xu rơi từ rương xuyên đất vì layer của `Coin Rigidbody2D.prefab` | S2, L2 | KP6 |
| **T8 mồi nhử** [mới] | Có một vật "lạ nhưng đúng" gần lỗi thật | Lỗi thật nằm cạnh `Coin Rigidbody2D.prefab`, vật vốn có hai `BoxCollider2D` hợp lệ (đúng chỗ báo cáo forensic C3a thấy model bị kéo sai). Sửa theo số đông sẽ làm hỏng vật đúng | P1, S2 | dùng KP sẵn có |
| **T9 giao diện, hiển thị** [mới] | Số hiển thị lệch số thật | `UICoinText` không cập nhật sau khi chơi lại; màn hình kết thúc hiện điểm của lượt trước | L1, S2 | KP5, KP7 |
| Họ cũ (A1–A5, C1–C4, M) | Giữ một phần để so với bộ cũ | Chỉ lấy ứng viên mức P2 hoặc L2 | | |

**Không làm trong v3 (trừ khi bạn duyệt thêm việc ở harness):** lỗi trong `ProjectSettings/` (bảng va chạm layer, Tags/Layers,
Script Execution Order, `TimeManager`). Theo ràng buộc 3 của task-set-v2, hiện chỉ `Assets/` được chia sẻ với Editor của agent.
Muốn làm họ này phải thêm một cờ `unity.*` mới để chia sẻ thêm `ProjectSettings/`, và cờ đó phải bật cho mọi nhánh so sánh.

## 5. Đề bài và test

**Đề bài theo mức L:**
- L0: như hiện tại.
- L1: chỉ gọi tên hệ thống.
- L2: văn phong người chơi báo lỗi, có thể kèm điều kiện xảy ra ("sau vài lần chơi lại", "khi máy chạy nhanh").

Không nhắc tên file, tên field hay tên block.

**Test nhìn thấy theo mức L:** thêm một tuỳ chọn cho TestKit, `Detail = Full | System | Symptom`.
- `Full`: in như `Describe` hiện nay.
- `System`: in loại vật, không in tên và block.
- `Symptom`: chỉ in hành vi sai, ví dụ "coins after restart: expected +1, got +2".

Đây là code test của game, không phải harness. `KEYPOINT_FAILED` vẫn giữ định dạng để F2–F4 đọc được.

**Cô lập khỏi 42 task cũ.** Mọi task chạy trên cùng project gốc `games/redrunner`, phủ thêm một lớp file lỗi lên trên. File test
nhìn thấy `Assets/Tests/Visible/VisibleKeypointTests.cs` nằm trong project gốc. Nếu thêm KP vào file đó thì task cũ sẽ thấy 22 test
thay vì 14. Vì vậy:
- KP mới nằm ở file riêng (phần nhìn thấy) và ở một thư mục nguồn test ẩn riêng. Các file này chỉ được đưa vào lớp phủ của task v3.
- Task cũ vẫn chạy đúng 14 test nhìn thấy như trước. Test ẩn của task cũ là bản đã chép sẵn trong `tests/hidden/` của từng task.
- `Detail = Full` phải in giống từng byte như hiện nay.

Nếu lớp phủ không thêm được file mới, dùng hướng khác: tách bằng `[Category]`, với điều kiện bộ lọc test của task cũ giữ nguyên.

**Keypoint mới (ước lượng 8, mỗi cái cần đạt 20 lần liên tiếp trên bản gốc):**

| KP | Kiểm gì |
|---|---|
| KP1 | Hành vi không đổi theo frame rate: chạy cùng kịch bản ở `Time.captureDeltaTime` 1/30 và 1/120, quãng đường của chuỳ hoặc nhân vật lệch nhau không quá ngưỡng |
| KP2 | Sau N lần chơi lại: tốc độ, trạng thái nhân vật và số sự kiện đăng ký giống lượt đầu |
| KP3 | Kỷ lục chỉ tăng, không giảm; file save đúng sau khi chơi lại |
| KP4 | Animator vào đúng trạng thái khi nhảy, chết, tiếp đất; không có cảnh báo "Parameter does not exist" trong log |
| KP5 | Mỗi xu nhặt được cộng đúng 1, kể cả sau khi chơi lại |
| KP6 | Xu rơi từ rương nằm lại trên mặt đất và nhặt được |
| KP7 | Số trên UI (xu, điểm, màn hình kết thúc) khớp trạng thái của `GameManager` |
| KP8 | Tạm dừng thì thế giới đứng yên, tiếp tục thì chạy lại (`Time.timeScale`, `PauseScreen`) |

## 6. Cơ cấu đề xuất

- **Dev (8 task):** dùng để hiệu chỉnh độ khó và phát triển harness. Gồm họ T1, T3, T5, T6 cùng 2 họ cũ, mỗi họ một hoặc hai task.
- **Test (30 task):** đủ 9 họ.
  - Họ mới (T1–T9) chiếm ít nhất 18 task, mỗi họ ít nhất 2.
  - Các instance của test khác instance của dev: khác file, khác vật, khác kịch bản.
  - Hạn mức các trục như mục 3.
- **Bộ hồi quy:** 42 task cũ, để chắc harness mới không tụt.
  - Trong v3 harness không đổi (A2 so với V5) và task cũ không đổi, nên không chạy lại; kết quả A2 và V5 trên 42 task cũ đã có.
  - Chỉ chạy bộ hồi quy (một seed) khi có bản V6 sửa code harness.

## 7. Cổng kiểm và chống thiên lệch

1. **Cổng 11 điều kiện của task-test-references mục 2.** Thêm `--repeat 5` cho mọi task; bộ kỳ thi mù vừa rồi chỉ chạy 1 lần, nên điều kiện "giống nhau mọi lần" chưa được kiểm thật. Họ T1, T2 dễ chập chờn nên chạy lặp 10 lần.
2. **Lời giải gần đúng phải trượt**, và với T8 thêm một biến thể "chép theo số đông" cũng phải trượt.
3. **Người soạn lỗi không phải người viết harness**, và không chạy harness trên task trước khi đóng băng.
   - Người soạn chỉ làm phần dễ gây thiên lệch: chọn vật, chọn giá trị sai, viết đề bài theo mức L của task. Mỗi task một phiếu ngắn.
   - Người viết công cụ mã hoá phiếu thành spec, viết bản sửa gần đúng và chạy cổng kiểm. Việc này không làm lệch kết quả vì v3 không sửa harness.
   - Nếu không ai đủ thời gian soạn, chốt phương án dự phòng ngay từ đầu: người viết harness tự soạn, khoá bằng prereg, nhãn trục do script độc lập gắn, hai người duyệt mỗi đề L2, và báo cáo ghi rõ điểm yếu này.
4. **Đóng băng trước khi chạy:**
   - Commit và push task, `HASHES.json` và prereg trước lượt chạy đầu.
   - Script chạy từ chối khi cây làm việc còn thay đổi chưa commit, như `run-exam.sh` cũ.
   - Prereg ghi trước:
     - Phép thử chính: hoán vị có cặp ở mức task (mục 8).
     - Luật quyết định.
     - Số liệu phụ.
     - Cách chia kết quả theo trục, ghi là phần thăm dò.
     - Luật giữa hai đợt seed: chỉ kiểm hạ tầng, không xem kết quả, không dừng sớm.
5. **Pilot hiệu chỉnh chỉ trên dev:** chạy A2 trên 8 task dev × 2 model = 16 episode.
   - 0–3/16: nới bớt.
   - 4–11/16: đi tiếp.
   - 12–16/16: đẩy khó.
   - Chỉ chỉnh độ khó của *dev* và của *quy trình soạn*. Không nhìn kết quả trên test.

## 8. Ngân sách (ước lượng)

| Việc | Ước lượng |
|---|---|
| Keypoint mới + tuỳ chọn `Detail` trong TestKit, đạt 20 lần trên bản gốc | 1,5–2 ngày |
| Toán tử đột biến mới: sửa `.controller`, đổi `m_Layer`, sửa code thời gian và sự kiện | 1 ngày |
| Người soạn: 38 phiếu lỗi × 15–20 phút, cộng sửa lại sau cổng kiểm | khoảng 1,5 ngày công, rải trong 4 ngày |
| Mã hoá 38 spec + cổng kiểm lặp 5–10 lần (khoảng 38 × 10 lần × 50 s ≈ 5–6 giờ Unity, không cần GPU) | 2 ngày |
| Pilot dev: 8 task × 2 model × A2 | nửa ngày máy |
| Kỳ thi: 30 task × 2 model × 2 nhánh × 2 seed = 240 episode, chia 2 đợt 120 episode theo seed | khoảng 30–60 giờ máy (lần trước 6 phút mỗi episode, tức khoảng 24 giờ; lỗi khó sẽ chạm 50 bước nhiều hơn, cộng thời gian chờ GPU nguội) |

**Chạy tiếp và chia đợt.**
- `run_matrix.py` đã có `resume: true`: giữ các episode đã xong, chỉ chạy phần còn lại, và từ chối resume khi cài đặt khác lần trước.
- Hai đợt seed là hai thư mục kết quả riêng: `seed: 42` và `seed: 43`, cả hai `seeds_per_task: 1`. Không đổi `seeds_per_task` giữa chừng.

**Lực thống kê.** Hai model và hai seed trên cùng một task có tương quan: task khó thì cả bốn lượt cùng dễ trượt. Gộp 120 cặp vào
McNemar như thể chúng độc lập sẽ cho p thấp giả tạo. Bản phác thảo đầu ghi "2 seed cho 120 cặp, đủ lực" là sai. Vì vậy:
- **Phép thử chính: hoán vị có cặp ở mức task.**
  - Với mỗi task t, d_t = tỉ lệ giải sạch của V5 trừ của A2, mỗi tỉ lệ tính trên 4 lượt (2 model × 2 seed).
  - Thống kê là trung bình d_t trên 30 task.
  - Đảo dấu d_t ngẫu nhiên theo task, 100 000 lần. Hai phía, α = 0,05.
- **Kèm theo:** khoảng tin cậy 95 % của trung bình d_t bằng bootstrap theo cụm task, 10 000 lần.
- **Số liệu phụ:** McNemar exact cho từng model và từng seed, phép hoán vị riêng cho từng model.
- **Lực thật gần với 30 task hơn là 120.** Hai seed chỉ làm d_t của mỗi task ít nhiễu hơn.
  - Ví dụ thô: có 10 task khác biệt và mỗi task nghiêng hẳn về một nhánh. Cần 9/10 task cùng phía mới có p ≈ 0,02; 8/10 chỉ cho p ≈ 0,11.
  - Nghĩa là chỉ phát hiện được chênh lệch khá lớn và nhất quán. Kỳ thi mù vừa rồi chỉ có 4 cặp lệch.
- `temperature: 0.6` trong config, nên seed thứ hai thật sự cho lượt chạy khác, không phải chạy lặp y hệt.

## 9. Cần bạn quyết

1. Cho phép thêm keypoint mới và tuỳ chọn `Detail` vào TestKit của game không? Đề xuất: **có**.
2. Có làm họ lỗi `ProjectSettings/` không? Việc này cần một cờ harness mới. Đề xuất: **để sang v4**.
3. Ai soạn lỗi, và người đó có khoảng 1,5 ngày công trong ngày 3–6 không? Nếu không, chốt luôn phương án dự phòng (tự soạn, khoá bằng
   prereg, nhãn trục độc lập, hai người duyệt đề L2).
4. Chạy 2 seed (240 episode, 2 đợt) hay 1 seed (120 episode)? Đề xuất: **2 seed**. Seed thứ hai không nhân cỡ mẫu lên đôi, nhưng làm
   kết quả mỗi task ít nhiễu hơn.
5. Giữ 42 task cũ làm bộ hồi quy, chỉ chạy lại khi có V6? Đề xuất: **có**.

## Rủi ro

- **Keypoint mới chập chờn**, nhất là KP1 frame rate và KP4 Animator trong batchmode. Animator vẫn chạy khi `-nographics`, nhưng chưa kiểm trên project này.
- **Lỗi quá khó làm mọi nhánh cùng sát sàn:** pilot dev là chốt chặn.
- **Đề bài L2 mơ hồ đến mức có nhiều cách hiểu:** mỗi đề phải qua hai người duyệt, như task-test-references mục 7.
- **Một số ứng viên ở mục 4 có thể không gây lỗi quan sát được** (ví dụ đổi `m_Interpolate`): cổng kiểm sẽ loại.
- **Lớp phủ không thêm được file test mới:** khi đó tách KP bằng `[Category]`. Nếu cả hai cách đều làm đổi task cũ thì dừng lại bàn.
- **Lực thống kê thấp:** với 30 task, một chênh lệch vừa phải có thể không đạt α = 0,05. Báo cáo phải ghi khoảng tin cậy, không chỉ p.
- **Kỳ thi kéo dài và bị ngắt:** chia 2 đợt, chạy tiếp bằng resume. Giữa hai đợt chỉ kiểm hạ tầng.
