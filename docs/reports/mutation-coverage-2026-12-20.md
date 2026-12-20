# Đo độ phủ bằng lỗi giả: bộ test của ta bắt được bao nhiêu, và bộ test mạnh hơn

*Chạy đêm 19→20/12/2026 trên Unity, không dùng GPU, không chạy model. Không sửa `games/`, `tasks/`, `frognano/` hay TestKit dùng chung. Chưa commit gì.*

## Tóm tắt

1. **Bộ test hiện tại bắt được 62/327 lỗi giả (19%).**
   - Lỗi giả được cài tự động, mỗi lần chỉ sửa một chỗ nhỏ trong code hoặc trong prefab, rải đều theo hệ thống của game.
   - Xét riêng các hệ thống đã có test, test bắt được 49/162 (30%). Ở các hệ thống chưa có test, test chỉ bắt được 13/165 (8%).
2. **52 ca test ẩn gần như không bắt thêm được gì so với 14 test hiện.** Chỉ có đúng 1 lỗi bị test ẩn bắt mà test hiện không bắt. Lý do là test ẩn chỉ chạy cùng các luật đó trên từng block riêng.
3. **Lỗi về mặt đất và địa hình lọt nhiều nhất.** 31/32 lỗi giả ở các ô đất lọt hết, ví dụ ô đất bị tắt collider, bị biến thành trigger hoặc mất layer Ground. Đây cũng là kiểu lỗi agent từng gây ra mà không ai biết: xoá một ô đất ở block Start, hoặc biến 74 collider thành trigger.
4. **Mình đã viết một bộ test mạnh hơn, đặt riêng một chỗ (12 test).**
   - Bộ này qua 20/20 lần trên bản gốc.
   - Trên mẫu dùng để viết test, nó bắt thêm 80/265 lỗi đã lọt, nên tổng tăng từ 19% lên 142/327 (43%). Con số này dễ đẹp hơn thực tế.
   - **Trên một mẫu lỗi giả mới, rút với seed khác và không trùng chỗ nào với mẫu đầu**, bộ cũ bắt 38/327 (12%). Bộ mạnh bắt thêm 80/289 lỗi đã lọt (28%, gần bằng 30% ở mẫu đầu). Tổng là **118/327 (36%), gấp 3 lần bộ cũ**. Đây là số công bằng.
   - Gộp cả hai mẫu, bộ cũ bắt 100/654 lỗi (15%).
   - Bộ này chưa được gắn vào task nào; quyết định gắn hay không là của bạn.

## 1. Cách đo

- **Lỗi giả** (mutation testing) là cách tự động sửa một chỗ nhỏ rồi xem có test nào trượt không.
  - Trong code, mỗi lỗi là một trong các kiểu: đổi `<` thành `<=`, `+` thành `-`, `&&` thành `||`, `true` thành `false`, một hằng số thành 0, đảo điều kiện `if`, hoặc xoá một câu lệnh.
  - Trong prefab và scene, mỗi lỗi là một trong các kiểu: tắt collider hay component, bật hoặc tắt trigger, nhân một thông số với 2, chia 2, đổi dấu hoặc đặt về 0, tắt GameObject, bỏ tag, đổi layer.
- **Khung mẫu:** có 1.299 chỗ cài được trong code và 7.966 chỗ trong asset. Mình rút ngẫu nhiên 179 lỗi code và 150 lỗi asset, chia theo 16 nhóm hệ thống với seed cố định.
  - Danh sách lỗi được ghi ra `manifest.json` trước khi chạy và không sửa lại sau đó.
  - Vì vậy không có chuyện chọn lỗi sau khi đã thấy kết quả.
- **Mỗi lỗi chạy trong một project mới**, dựng giống hệt cách bộ chấm dựng, rồi chạy cả 52 ca ẩn lẫn 14 test hiện.
  - Mất khoảng 70 giây cho mỗi lỗi, chạy 3 Editor song song.
  - Có 2 lỗi không biên dịch được nên bị loại khỏi mẫu số.
- **Kiểm chứng trước khi chạy:**
  - Bản gốc qua cả 66 test trong 5/5 lần.
  - 3 lỗi của task cũ chạy lại đều làm trượt đúng các test như lúc qua cổng kiểm.
  - Lỗi chỉ thêm comment thì qua hết test, lỗi cú pháp thì được xếp đúng vào nhóm "không biên dịch được".

## 2. Kết quả của bộ test hiện tại

| Hệ thống | Lỗi code bị bắt | Lỗi asset bị bắt |
|---|---|---|
| Xu | 2/7 | 7/9 |
| Rương | 2/8 | 2/7 |
| Bẫy (gai, cưa, nước, chuỳ) | 5/14 | 4/14 |
| Nhân vật (chạy, nhảy, mặt đất) | 3/20 | 2/7 |
| Sinh địa hình | 7/21 | 7/7 |
| GameManager (điểm, chết, chơi lại) | 5/14 | 2/2 |
| Ô đất trong các block | — | 1/32 |
| Đường đi của chuỳ và cưa | 1/16 | 0/29 |
| Mắt (Eye) | 1/8 | 0/9 |
| Camera | 0/13 | 0/6 |
| Nền (parallax) | 0/6 | 0/7 |
| Giao diện (màn hình, nút, chữ) | 3/22 | 1/11 |
| Ragdoll | 1/7 | 0/2 |
| Âm thanh | 0/9 | 1/2 |
| Tiện ích (Property, Extensions) | 1/12 | 4/6 |

- **Không phải lỗi lọt nào cũng là lỗ hổng.**
  - Có 26 lỗi chắc chắn vô hại, lọc tự động: hoặc nằm trong prefab mà game không dùng tới, hoặc là giá trị khởi tạo đã bị giá trị trong prefab đè lên.
  - Khi đọc code còn thấy thêm vài nhóm vô hại: script rung camera không được gọi ở đâu, nhánh va chạm của xu và rương không chạy vì chúng dùng trigger, và hàm `Remove()` của TerrainGenerator chưa bao giờ xoá block trong bản gốc.
- **Các lỗ hổng thật, ví dụ cụ thể:**
  - Xu đã nhặt vẫn còn hiện (`m_SpriteRenderer.enabled = false` bị xoá).
  - Game không dừng khi hiện màn kết thúc (`Time.timeScale = 0` đổi thành 1).
  - Animator không nhận trạng thái chết.
  - Gai giết cả khi chạm từ bên cạnh (`isTop = true`).
  - Cưa quay ngược chiều hoặc nhanh gấp đôi.
  - Chuỳ không dừng lại sau khi giết nhân vật.
  - Một ô đất mất collider.
  - Rương bắn xu hẹp hơn thiết kế.

## 3. Bộ test mạnh hơn (bản nháp, chưa gắn vào task nào)

**Vị trí:**
- Test nằm ở `phase0/runs/mutation-2026-12-19/strong/Tests/Strong/` (assembly `RedRunner.Tests.Strong`).
- Bộ ghi số đo nằm ở `strong-record/`, script chạy là `strong_check.py`.

**Test so với số đo trên bản gốc (golden master):** chạy một kịch bản cố định rồi so từng giá trị với số đo trên bản gốc, sai số cho phép 0,05. Thiếu một giá trị, thừa một giá trị hay lệch giá trị đều làm test trượt. Có 680 giá trị được ghi lại.

| Test | Kiểm gì |
|---|---|
| `Ground_EveryTileHoldsTheCharacter` | Thả nhân vật lên từng ô đất lộ ra của 17 block: phải đứng được ở đúng độ cao và nhận là đang chạm đất (351 điểm) |
| `Hazards_MoveAsDesigned` | Vị trí của vật đi theo đường và góc quay của cưa sau 100 frame |
| `Paths_FollowersMoveAlongTheirPaths` | Chuỳ và cưa đi đúng đường, đúng tốc độ, đúng nhịp nghỉ, ở frame 60, 180 và 360. Phần "chỉ chạy khi nhân vật ở gần" được tắt đi để đo |
| `Eyes_FollowTheCharacter` | Con ngươi nhìn theo nhân vật đứng ở hai phía |
| `Hazards_ContactOutcomes` | Chạm gai từ bên cạnh, chạm chuỳ, chạm nước: nhân vật sống hay chết, bị bẹp bao nhiêu, chuỳ có dừng không |
| `Chests_SprayCoinsAsDesigned` | Với 2 seed: số xu rương bắn ra, vị trí trung bình và độ rộng của vùng xu rơi |
| `Terrain_LiveBlocksAfterLongRun` | Các block còn sống sau 1.500 đơn vị đường chạy |
| `Scenario_PlaysAsRecorded` | Một lượt chơi cố định: chạy, nhảy, Guard, Fire, nhặt xu, đi xa, chết, màn kết thúc, chơi lại. Ở mỗi mốc so vị trí nhân vật và camera, chữ trên UI, màn hình đang mở, timeScale, nền, mắt, vật chuyển động, Animator và ragdoll |

**Test theo luật**, không cần số đo bản gốc:

| Test | Kiểm gì |
|---|---|
| `Coin_DisappearsWhenCollected` | Xu vừa nhặt phải tắt sprite và collider ngay, rồi biến khỏi scene trong vòng 6 giây |
| `Death_FreezesWorldAtEndScreen` | Khi màn kết thúc mở thì timeScale = 0 |
| `Death_SetsAnimatorDeadAndRestartClearsIt` | Animator nhận `IsDead` khi chết và bỏ trạng thái đó khi chơi lại |
| `Score_LastAndHighScoreAtDeath` | Điểm cuối đúng bằng điểm của lượt vừa chơi; kỷ lục không giảm sau một lượt ngắn hơn |

**Kết quả:**
- Qua 20/20 lần trên bản gốc, với 3 Editor song song.
- Bắt thêm được 80/265 lỗi đã lọt. Theo hệ thống: ragdoll 7/8; mắt 9/16; ô đất 17/31; nền 5/13; camera 6/19; đường đi của chuỳ và cưa 12/44; nhân vật 7/22; bẫy 4/19; địa hình 4/14; rương 1/11; giao diện 0/29; âm thanh 0/10. Mỗi lỗi có thể bị nhiều test cùng bắt. Số lỗi mà từng test bắt được: kịch bản cố định 40, mắt 18, ô đất 16, đường đi của chuỳ và cưa 12, block còn sống 8, chuyển động sau 100 frame 8, chạm bẫy 7, rương 5, các test theo luật 1–2 lỗi mỗi test.

**Lưu ý về test so với bản gốc:** loại test này coi hành vi của bản gốc là đúng. Với task sửa lỗi, đích đến chính là bản gốc nên điều này hợp lý. Nhưng nó sẽ trượt với mọi thay đổi hợp lệ khác bản gốc, kể cả cách sửa khác mà vẫn đúng. Vì vậy:
- Nó hợp để làm **bộ chấm ẩn**, kiểm xem agent có làm hỏng gì khác không.
- Nó không nên là **test hiện** dành cho agent: thông báo "giá trị X lệch" không chỉ ra được lỗi nằm ở đâu.
- Với các lệnh tự do kiểu "chuỳ chậm một nửa", test này chắc chắn trượt, nên phải tắt đúng phần liên quan.

## 4. Những gì vẫn lọt

Còn 185/327 lỗi lọt, trong đó 25 lỗi chắc chắn vô hại. Các nhóm lọt lớn:
- **Giao diện (29):** phần lớn là nút bấm, con trỏ chuột và nút chia sẻ, những thứ test chạy không màn hình không nhìn thấy. Pause chỉ mở được bằng phím Escape, mà code đọc phím trực tiếp nên test không giả lập được.
- **Đường đi của chuỳ và cưa (32):** thông số của từng điểm trên đường đi (tốc độ, gia tốc, kiểu di chuyển) vẫn lọt nhiều. Có thể vì quãng đo 7,2 giây chưa đủ để vật đi tới điểm bị sửa. Muốn biết chắc thì cần một vòng nữa với quãng đo dài hơn.
- **Âm thanh (10), camera rung (script không được gọi), tiện ích (10):** phần lớn là chỗ không quan sát được hoặc vô hại.
- **Nhân vật, bẫy, rương, ô đất (khoảng 54):** gồm tường đất bên trong, nhánh va chạm không dùng tới, cách chuỳ đè bẹp nhân vật khi ép từ trên xuống, lực bắn xu theo trục x. Một phần là vô hại, phần còn lại cần kịch bản riêng.

## 5. Chấm lại các lần agent giải "sạch" (chỉ để báo cáo, không đổi điểm)

**Cách làm.** Mình lấy mọi lần giải RedRunner được bộ chấm cũ cho là sạch và còn giữ assets cuối: 385 lần, của Qwen3.5-4B và FrogNano-4B, trên cả 4 bộ task (dev, test, held-out, held-out v5). Gộp các lần cho ra cùng một trạng thái file thì còn 190 trạng thái khác nhau. Mỗi trạng thái được chạy bằng 12 test của bộ mạnh, 3 Editor song song, mất khoảng 1,5 giờ.

**Kết quả: 61/190 trạng thái (32%) lệch khỏi bản gốc ở chỗ bộ chấm cũ không thấy.** Tính theo lần chạy là 64/385 (17%). Các trạng thái này đến từ 27/57 task. Cả hai model đều mắc như nhau: Qwen 31/86 trạng thái, FrogNano 30/95.

**Mình đã mở diff của cả 61 trạng thái so với bản gốc.** Không có trạng thái nào giống hệt bản gốc mà vẫn bị bắt. Chia máy móc theo file bị đổi:

| Nhóm | Trạng thái | Lần chạy | Nghĩa là |
|---|---|---|---|
| **Làm theo gợi ý sai của harness:** lực bắn xu dọc của rương thành số âm (−10, có ca −5) | 22 | 23 | Chắc chắn hỏng. Xảy ra cả ở task không liên quan tới rương (`coin-collider`, `coin-trig`, `chest-trigger`) |
| **Sửa cả file ngoài lời giải chuẩn** | 18 | 18 | Chắc chắn là thay đổi thừa và nó làm đổi hành vi. Ví dụ: xoá collider ô đất ở block Start (`terrain-reset`); task trọng lực giữ trọng lực sai rồi tăng lực nhảy từ 12 lên 19–20; sửa giá trị mặc định trong `RedCharacter.cs` khi task chỉ cần sửa prefab |
| **Chỉ sửa đúng file của lời giải, nhưng khác giá trị hay khác cách** | 21 | 23 | Có thể là sửa gần đúng (lực nhảy 11,5 thay vì 12; ngưỡng chết khi rơi y < −5 thay vì y < 0), sửa theo luật khác (gai giết khi chạm từ mọi phía), hoặc một cách sửa khác vẫn hợp lệ (ví dụ `chest-trigger` đổi cả collider lẫn cờ sang chế độ va chạm). Nhóm này cần người xem từng ca |

**Con số chắc chắn: 40/190 trạng thái, 41/385 lần chạy (11%)** là hai nhóm đầu. **Cận trên: 61/190, 64/385 (17%)** là cả ba nhóm.

**Gợi ý sai của harness là thủ phạm lớn nhất, và đây là quan hệ nhân quả chứ không chỉ là trùng hợp.** Đọc lại toàn bộ 600 episode có lưu assets:
- cả 29 episode có lực bắn xu dọc bị đổi thành số âm đều đã thấy dòng gợi ý F4 "inverted/empty range (m_RandomForceYMinimum=10, m_RandomForceYMaximum=10)";
- trong 501 episode không thấy dòng này, không có episode nào sửa như vậy;
- trong 99 episode thấy dòng này, 29 episode (29%) làm theo.

Dòng gợi ý sai vì `Random.Range(float, float)` lấy cả hai đầu, nên min = max là hợp lệ. Nó hiện trong top-5 của 25/66 task, kể cả các task nhảy. Bản sửa luật R trong `phase0/runs/nlp-localize-2026-12-20` xoá nó khỏi cả 25 task. Một ca khác cùng kiểu là trạng thái 128 (`saw-inactive`): agent gán đường đi cho một cái cưa mà ở bản gốc vốn để trống, theo gợi ý "unassigned reference". Bản sửa R không xử lý được kiểu gợi ý này.

**Ý nghĩa.** Tỉ lệ "giải sạch" mà ta báo cáo đang cao hơn thực tế: chắc chắn 11%, tối đa 17% số lần giải sạch thực ra làm hỏng game ở chỗ khác. Bộ chấm cũ không thấy được vì nó chỉ kiểm các luật của task.

**Lưu ý.**
- Tên test bắt được lỗi không phải lúc nào cũng khớp với lỗi. Ví dụ ngưỡng chết khi rơi bị đổi thì lại làm trượt test đường đi, vì test đó đặt nhân vật ở xa, nơi nhân vật rơi xuống.
- Vài sai lệch có thể coi là chấp nhận được, như lực nhảy 11,5 so với 12. Việc tính chúng là hỏng hay không là quyết định của bạn.

## 6. Đề xuất (cần bạn quyết)

1. **Dùng bộ test mạnh làm bộ chấm thứ hai cho bộ lỗi v3**, để đo "giải xong nhưng làm hỏng chỗ khác". Không áp lại cho 57 task cũ, vì làm vậy sẽ đổi điểm của các kết quả trước đây.
2. **Báo cáo thêm chỉ số "sạch thật"** cho các kết quả cũ, dựa trên phần chấm lại ở mục 5. Chỉ thêm cột, không thay điểm.
3. **Gợi ý rương của F4 đang gây hại.** Nên sửa nó như một arm đăng ký trước, như đã nêu trong mục F4. Quyết định là của bạn.
4. **Sửa 3 chỗ yếu của bộ test hiện tại ngay trong file của v3:**
   - kiểm `timeScale` ở màn kết thúc;
   - kiểm xu biến mất sau khi nhặt;
   - kiểm Animator khi chết.

## Giới hạn

- Mỗi hệ thống chỉ có 2–32 lỗi giả, nên tỉ lệ theo từng hệ thống có sai số lớn, khoảng ±15–20 điểm phần trăm.
- Lỗi giả chỉ là những thay đổi nhỏ về giá trị hoặc một dòng code. Cách đo này không đo được lỗi giao diện, phím bấm hay hình ảnh.
- Bộ test mạnh được viết sau khi đã thấy danh sách lỗi lọt của mẫu đầu. Mẫu thứ hai (`phase0/runs/mutation-2026-12-20`, seed 20261220) đã loại hết các chỗ của mẫu đầu, nên con số 36% ở mẫu này là số ngoài mẫu. Trong 289 lỗi chạy bộ mạnh có 1 lỗi bị hết giờ (c139), được tính là không bắt.
- Test so với bản gốc mới chỉ được kiểm trên cùng một máy. Vật lý 2D của Unity chỉ lặp lại chính xác trên cùng máy, nên chạy trên máy khác có thể cần ghi lại số đo.
