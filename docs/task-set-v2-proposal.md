# Đề xuất bước 6: bộ task khó hơn trên RedRunner (2026-12-04)

Trạng thái: **đã duyệt ngày 2026-12-04**, cả bốn quyết định ở mục 7 theo đề xuất. Viết sau khi RedRunner đã được chuẩn bị (mục 1). Các con số về thời gian và
độ khó là ước lượng; chỗ nào là suy luận thì ghi rõ.

## Tóm tắt

**Đề xuất:** làm một bộ task mới trên RedRunner gồm **12 task dev + 30 task test**, chấm bằng evaluator Unity (EditMode và
PlayMode). Hidden test là test hành vi viết theo keypoint, chạy trong kịch bản nhỏ đã cố định số ngẫu nhiên và thời gian.
Lỗi asset chiếm 18/30 task test, phần lớn **không sinh exception**. Chạy F0–F4 **chỉ trên Leaf-Unity**.

**Cần chủ dự án quyết (mục 7):**
1. F0–F4 chỉ chạy trên Leaf-Unity, hay thêm một lệnh chạy test phía host cho nhánh Leaf gốc.
2. Cơ cấu 12 + 30 task và cách chia nhóm toán tử dev/test ở mục 4.
3. Có sửa code game để test điều khiển được (cố định ngẫu nhiên, bỏ chờ thời gian thực, chặn file save) hay chỉ dùng reflection.
4. Có bỏ file âm thanh 89 MB và các asset không rõ giấy phép trước khi đưa project vào repo không.

## 1. Đã có gì

- **RedRunner đã lên Unity 2022.3** (`C:\Users\dungbt06\unity-harness\redrunner`, nhánh cục bộ `unity-2022.3` từ commit
  `4e06793`, 5 commit, chưa đưa vào repo): đã gỡ các package Ads/Analytics/Purchasing, mọi asset đã ở dạng text, biên dịch 0
  lỗi, import sạch mất 47 giây. Scene `Play` chạy 5 giây trong PlayMode không có lỗi.
- **Quy mô:** 51 file code game (4 274 dòng), 104 prefab (32 được scene `Play` dùng, 72 không dùng), 8 scene, ScriptableObject
  `Generation Settings.asset`. `Play.unity` 1,5 MB và mỗi prefab block 1–2 MB YAML.
- **`run_tests` của agent chạy được test PlayMode thật** (kiểm 2026-12-04, `phase0\runs\playmode-smoke-2026-12-04`): PlayMode
  2/2 đạt, EditMode chạy tiếp được ngay sau đó, PlayMode lần hai vẫn đạt; cả ca mất 60 giây. Đây là điều kiện để làm F0–F4 trên
  một game mà gameplay nằm trong MonoBehaviour và vật lý.
- **Không tất định (đọc code):** `UnityEngine.Random` không seed (chọn block địa hình, coin của rương, rung camera); chờ 3 giây
  thời gian thực trước màn hình bắt đầu; `Saw` quay theo frame chứ không theo thời gian; thoát play mode ghi file save vào
  `AppData` và `Awake` đọc lại; event static không bao giờ bỏ đăng ký. Số block địa hình khác nhau giữa 4 lần chạy (11, 13,
  12, 12).

## 2. Ràng buộc từ harness hiện tại

1. **Reward:** `compute_reward` chạy `tests/test.sh` trong container, và verifier headless chỉ biên dịch được code không phụ
   thuộc Unity. RedRunner không có phần đó, nên reward của task RedRunner phải là điểm của evaluator Unity. Đề xuất: task
   khai báo verifier là Unity; runner chấm bằng Unity ngay sau episode (sau khi Editor của agent đã đóng) và ghi điểm đó vào
   `results.jsonl`. Cần sửa runner (nhỏ).
2. **Nhánh Leaf gốc không có lệnh chạy test** trên RedRunner, vì không có gì chạy headless được. Xem quyết định 1.
3. **Chỉ `Assets/` được chia sẻ** với Editor, nên không tiêm lỗi vào `ProjectSettings/` (trọng lực, bảng tag/layer, build
   settings) hay `Packages/`.
4. **Library seed theo project:** hai seed hiện có dựng từ coin-arena. Cần seed riêng cho RedRunner (đặt theo tên project).
5. **Dung lượng:** mỗi task hiện chứa nguyên workspace; `_unpack_command` mã hoá base64 cả workspace vào một lệnh setup;
   `keep_assets` chép toàn bộ `Assets/` mỗi episode. RedRunner nặng 132 MB (89 MB là một file WAV), nên 1 800 episode sẽ cần
   khoảng 240 GB nếu giữ cách cũ. Đề xuất: một bản project gốc dùng chung + bản vá theo task; chỉ lưu file khác bản gốc khi giữ
   `Assets/`; bỏ hoặc thay file WAV lớn.
6. **Tầm với của tool:** observation bị cắt ở 4 000 ký tự, `manage_prefabs get_info` không trả giá trị field, file block
   prefab và scene rất lớn. Vì vậy lỗi dễ nên nằm trong file nhỏ (`RedRunner.prefab`, `Generation Settings.asset`), còn lỗi
   nằm trong prefab block là tầng khó, phải xác nhận ở pilot.
7. **Nhiều cách sửa đúng:** ví dụ coin không nhặt được có thể sửa ở cờ `m_UseOnTriggerEnter2D` hoặc ở `isTrigger` của
   collider; một giá trị có thể sửa trong prefab hoặc ở override trong scene. Hidden test vì vậy phải kiểm hành vi, mỗi task có
   tập vị trí lỗi hợp lệ và ít nhất một lời giải thay thế được kiểm.
8. **F2 cần keypoint:** test nhìn thấy phải in đúng định dạng `KEYPOINT_FAILED` mà lớp phản hồi đọc (như `Keypoint.cs` của
   coin-arena).

## 3. Thiết kế test

- **Kịch bản nhỏ thay vì cả màn chơi:** phần lớn hidden test dựng một scene trống, đặt prefab `RedRunner` và một block hay vật
  thể cụ thể, rồi chạy một số frame cố định. Vài test tích hợp mới chạy scene `Play`.
- **Cố định trước mỗi test (công thức, chưa kiểm):** `Random.InitState(seed)`; `Time.captureDeltaTime = 0.02` (bằng fixed
  timestep, nên mỗi frame một bước vật lý); bắt đầu game ngay thay vì chờ 3 giây; input qua một lớp giả lập (backend touch của
  CrossPlatformInput); chuyển nơi lưu file save sang thư mục tạm (`SaveGame.SavePath`); reset event static và `timeScale`.
  **Chưa kiểm:** chỉ coi là xong khi một kịch bản cho kết quả giống hệt qua khoảng 20 lần chạy.
- **Truy cập code game:** đề xuất thêm asmdef cho code game, CrossPlatformInput và SaveGameFree (test không tham chiếu được
  Assembly-CSharp mặc định). Cách khác là chỉ dùng reflection như test smoke hiện có; gọn hơn nhưng test khó đọc và dễ vỡ.
- **Keypoint ví dụ:** chạm coin (trigger) thì điểm tăng đúng 1 trong N frame; chạm cưa, gai hay nước thì nhân vật chết; tốc
  độ chạy không vượt `m_MaxRunSpeed`; nhảy từ mặt đất lên được độ cao tối thiểu; rương rơi ra từ `m_MinimumCoins` đến
  `m_MaximumCoins` coin; địa hình luôn có block trong tầm `m_GenerateRange`; quái theo đường đi khi nhân vật ở trong tầm.
- **Test nhìn thấy:** khoảng một nửa số keypoint, in `KEYPOINT_FAILED` với trạng thái lúc lỗi, để F2–F4 dùng được.

## 4. Loại lỗi và chia tập dev/test

| Nhóm | Ví dụ trên RedRunner | Có exception? |
|---|---|---|
| A1 cấu trúc | bỏ collider của một coin; bỏ tham chiếu `m_GroundCheck` | thường không / có |
| A2 giá trị | `m_JumpStrength` quá thấp để qua hố; `m_RunSpeed` > `m_MaxRunSpeed`; `m_Probability` = 0 | không |
| A3 override | giá trị đúng trong prefab nhưng bị override sai trong `Play.unity` | không |
| A4 nối dây | cờ `m_UseOnTriggerEnter2D` lệch với `isTrigger`; layer của nhân vật khác `Characters`; bỏ block khỏi danh sách của `Generation Settings` | không |
| A5 hợp đồng code–asset | tên tham số Animator, tag hay tên field mà code dùng không khớp với asset | thường không |
| C1 logic | đảo phép so sánh, bỏ một vế điều kiện (ví dụ điều kiện pháp tuyến của gai) | không |
| C2 giá trị | trả hằng số, bỏ clamp | không |
| C3 câu lệnh | xoá một câu lệnh (ví dụ reset cooldown, cộng điểm) | không |
| C4 thời gian | dùng sai `deltaTime` / theo frame | không |
| M nhiều chỗ | hai lỗi phải sửa cùng lúc (ví dụ prefab và override trong scene) | không |

Đề xuất chia (nhóm toán tử của dev và test tách biệt, như kế hoạch yêu cầu):
- **Dev (12 task):** A2, A3, C1, C2 (6 asset, 6 code).
- **Test (30 task):** A1, A4, A5, C3, C4 và M; 18 asset (6 dễ, 6 vừa, 6 khó) + 12 code (4 dễ, 4 vừa, 4 khó, trong đó có lỗi
  hợp đồng code–asset). 10 task dễ để tiêu chí sàn có ý nghĩa; lần trước chỉ có 4 task dễ và 9 episode asset nên bootstrap gần
  như suy biến.
- **Dễ / vừa / khó:** dễ là lỗi trong file nhỏ có triệu chứng rõ; vừa là lỗi nối dây hoặc override; khó là lỗi trong prefab
  block (một coin trong 73, một cưa trong 43) hoặc lỗi hai chỗ. Prefab không dùng (72 cái) và scene `Creation` làm nhiễu.

**Ngân sách (ước lượng):** 5 điều kiện × 4 model × 30 task × 3 seed = 1 800 episode. Trong 150 giờ PC thì median phải ≤ 300
giây mỗi episode. Trên coin-arena median là 92 giây (Qwen) và 180 giây (Spark); RedRunner lớn hơn nên sẽ chậm hơn, nhưng chưa
có số đo. Pilot (mục 6) đo con số này trước khi chốt 30 task.

## 5. Kiểm từng task trước khi dùng (cổng kiểm)

> **Đã thay (duyệt 2026-12-04):** [task-test-references.md](task-test-references.md) mục 2 thay cổng dưới đây bằng
> 11 điều kiện, thêm tập PASS_TO_PASS, chạy lặp bản lỗi, cách sửa gần đúng phải trượt, mô tả lỗi chỉ nêu triệu chứng và hai
> người duyệt; mục 3 đề xuất mở rộng A1, A4, C3.

Như SWE-game-bench và cổng verifier đã chốt: với mọi task, evaluator Unity phải cho (1) bản lỗi trượt mọi target, (2) lời
giải mẫu đạt mọi hidden test, (3) lời giải thay thế đạt, (4) test nhìn thấy bắt được lỗi, (5) lời giải mẫu chạy 5 lần cho kết
quả giống hệt nhau. Task nào trượt một điều kiện thì sửa hoặc bỏ.

## 6. Việc phải làm, theo thứ tự

| Pha | Việc | Xong khi | Ước lượng |
|---|---|---|---|
| P1 | Project gốc: asmdef, móc kiểm soát cho test (nếu được duyệt), tắt UnityConnect, sửa build settings, xử lý WAV và giấy phép, đưa vào repo (`games/redrunner`), Library seed riêng | import sạch 0 lỗi; một kịch bản giống hệt qua 20 lần chạy | 1 ngày |
| P2 | Thư viện keypoint, khoảng 15 hidden test và 8 test nhìn thấy | mọi test đạt trên bản gốc, 5 lần giống nhau | 1–2 ngày |
| P3 | Toán tử mutation cho file YAML lớn và override; 42 spec task; cổng kiểm mục 5 | 42 task qua cổng | 2 ngày |
| P4 | Harness: task dùng chung bản gốc + bản vá; reward từ Unity; seed theo project; giữ `Assets/` dạng bản khác biệt | lượt 2 task chạy hết đường ống | 1 ngày |
| P5 | Pilot (việc 7 của PLAN): Leaf-Unity, Qwen 4B và Spark, 12 task dev × 3 seed | có số sàn/trần/thời gian | khoảng nửa ngày máy |

P2 và P4 chạy song song được (khác file); P3 cần P2. Ước lượng thời gian là suy đoán.

## 7. Quyết định của chủ dự án

1. **Nhánh so sánh trên RedRunner.** Đề xuất: F0–F4 chỉ trên Leaf-Unity, vì mọi điều kiện F đều cần chạy test; tác dụng của
   tool Unity đã đo trên coin-arena. Cách khác: thêm lệnh chạy test phía host cho Leaf gốc (Editor batchmode ngoài container),
   tốn thêm việc ở P4.
2. **Cơ cấu task và chia nhóm** như mục 4.
3. **Sửa code game cho test:** đề xuất có, ở một commit riêng của project gốc, ghi rõ từng chỗ (seed, bỏ chờ, đường dẫn save,
   reset static). Agent sẽ thấy các thay đổi này như một phần của game.
4. **Dung lượng và giấy phép:** đề xuất bỏ file WAV 89 MB (thay bằng clip ngắn giữ nguyên GUID) và các asset không có giấy phép
   rõ nếu game vẫn chạy được không cần chúng. Không có file giấy phép cho: Standard Assets / CrossPlatformInput, SaveGameFree,
   font Quicksand/Baloo/Unipix, toàn bộ âm thanh, hai shader. Repo hiện để private.

## Rủi ro

- Test vật lý chập chờn nếu công thức cố định ở mục 3 không đủ (Box2D tất định trên cùng máy khi bước thời gian cố định, nhưng
  chưa kiểm trên project này).
- Model nhỏ không đọc nổi file YAML 1–2 MB: có thể kéo tỉ lệ đạt xuống dưới sàn, nhất là nhánh không dùng tool Unity.
- Thời gian mỗi episode vượt 300 giây (Editor lớn hơn, test PlayMode chậm hơn).
- Thay đổi code game cho test làm game khác bản gốc của tác giả; cần ghi lại để người đọc báo cáo biết.
