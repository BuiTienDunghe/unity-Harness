# Phân tích kết quả kỳ thi harness (Unity-EvoHarness, 14/12/2026)

Báo cáo này trả lời bốn câu hỏi:
1. Hệ thống giải được gì, chưa giải được gì, và vì sao.
2. Lỗi nào còn có thể giải được, lỗi nào còn sót lại.
3. Harness của nhóm hơn harness cũ ở đâu, hơn như thế nào, và bản chất của phần hơn đó là gì.
4. Nên làm gì tiếp, làm như thế nào.

Số liệu lấy từ kỳ thi gọn ngày 13–14/12: 1 seed cho mỗi task, harness ở commit `1735579`, bộ chấm sửa ở `5e11273`. Lý giải từng episode dựa trên việc đọc lại trajectory, có trích dẫn số bước cụ thể. Bản đầy đủ nằm trong `docs/reports/exam-2026-12-14/analysis/`.

---

## 0. Tóm tắt

- **Kết quả.** Trên 30 task test, harness của nhóm (A2) giải 20/30 với Qwen3.5-4B và 21/30 với FrogNano-4B. Leaf-Unity v1 (A1) giải 14 và 17; Leaf gốc (A0) chỉ giải 6/30. Gộp hai model, A2 hơn A1 13 task và kém 3 task, kiểm định McNemar p = 0,021. Nếu chỉ tính lời giải sạch (không làm hỏng test khác) thì A2 hơn 11, kém 3, p = 0,057: chưa đạt mức 0,05. A2 hơn Leaf gốc rõ ràng với cả hai cách tính (p ≤ 0,001).
- **Hơn ở đâu.** Phần hơn nằm gần hết ở **lỗi dữ liệu Unity** (prefab, scene, tham chiếu): Qwen giải 11/18 so với 6/18 của A1 và 0/18 của A0. Với lỗi code C#, các nhánh gần ngang nhau (9 so với 8 trên 12).
- **Bản chất.** Phần hơn chủ yếu **không đến từ thông tin mới**. Nó đến từ ba thay đổi:
  - Đưa bằng chứng lên **trước**: pretest cho model thấy test nào trượt ngay từ bước 0.
  - **Giữ episode không bị gãy**: khi suy luận bị cắt, lượt đó vẫn được giữ và model được yêu cầu hành động thay vì episode kết thúc.
  - **Làm dữ liệu Unity đọc được**: outline thay cho file YAML bị cắt cụt, và Edit tự sửa thụt dòng.

  Các ghi chú "thông minh" hơn, như ghi chú giá trị, sửa lời gọi tool hay ghi chú lặp mục tiêu, gần như không quyết định task nào trong kỳ thi này.
- **Chưa giải được.** Có 6 task không nhánh nào giải. Nguyên nhân chính:
  - Bộ định vị F4 chỉ sai chỗ: nó xếp những điểm "bất thường" vốn có sẵn trong project sạch lên đầu.
  - Harness không đưa ra những thông tin nó tính được: stack frame của exception, GUID đổi ra đường dẫn file, tên layer, object nằm trong prefab nào.
  - Lỗi của tool không có gợi ý sửa.
  - Model không kiểm chứng lại sau khi sửa.

  Hết 50 bước là hậu quả của các nguyên nhân trên, không phải nguyên nhân gốc.
- **Hạn chế.** Chỉ chạy 1 seed. Khoảng 5 trên 13 task mà chỉ A2 giải được trông giống may mắn khi lấy mẫu. FrogNano được lợi ít hơn Qwen.

---

## 1. Kỳ thi đã chạy

| Nhánh | Nội dung |
|---|---|
| **A0**: Leaf gốc (paper) | Chỉ có tool code chung, không có tool Unity, không thấy kết quả test (sửa mò) |
| **A1**: Leaf-Unity v1 + F4 | Thêm 7 tool Unity cố định và F4, phản hồi định vị gồm code và asset graph; không có lớp agent |
| **A2**: harness đầy đủ (v3) | A1 cộng lớp agent: pretest, Edit tự sửa thụt dòng, ghi chú giá trị, ghi chú lặp mục tiêu, sửa lời gọi tool, outline YAML, nhắc chạy test, kiểm soát vòng lặp kiểu "rescue" |

- **Model:** Qwen3.5-4B và FrogNano-4B (ngữ cảnh 128k, qua Ollama). Mỗi episode tối đa 50 bước.
- **Task:**
  - 30 task test, chia thành các nhóm sau:

    | Nhóm | Loại lỗi | Số task |
    |---|---|---|
    | A1, A4, A5 | asset | 14 |
    | C3, C4, CC | code | 12 |
    | M | nhiều lỗi asset cùng lúc | 4 |

  - 5 task giữ riêng, nhắm vào các tầng giá trị: prefab và ghi đè trong scene.
- **Thay đổi trong lúc chạy** (không đổi lớp agent):
  - **Bản gọn:** 1 seed; hai model chạy lần lượt; A0 chỉ chạy với Qwen.
  - **Ngưỡng tạm dừng GPU:** từ 82 °C hạ xuống 80 °C.
  - **Sửa bộ chấm hai lỗi**, rồi chạy lại đúng 6 episode bị ảnh hưởng:
    - không hiểu đích `"*"`;
    - thư mục chấm sót lại.

---

## 2. Kết quả tổng

| Model | A2 | A1 | A0 | Giữ riêng: A2 / A1 |
|---|---|---|---|---|
| Qwen3.5-4B | **20/30 (67 %)** | 14/30 (47 %) | 6/30 (20 %) | 4/5 / 3/5 |
| FrogNano-4B | **21/30 (70 %)** | 17/30 (57 %) | không chạy | 3/5 / 3/5 |

| So sánh cặp (McNemar chính xác, hai phía) | Tính theo reward: chỉ nhánh đầu / chỉ nhánh sau | p | Tính theo lời giải sạch: chỉ nhánh đầu / chỉ nhánh sau | p |
|---|---|---|---|---|
| A2 so với A1, gộp 2 model (60 cặp) | 13 / 3 | **0,021** | 11 / 3 | 0,057 |
| A2 so với A0, Qwen | 15 / 1 | **0,0005** | 14 / 1 | **0,001** |
| A1 so với A0, Qwen | 11 / 3 | 0,057 | | |
| A2 so với A1, riêng Qwen | 7 / 1 | 0,070 | 6 / 1 | 0,13 |
| A2 so với A1, riêng FrogNano | 6 / 2 | 0,29 | 5 / 2 | 0,45 |

- **Reward** = mọi test đích đều qua.
- **Lời giải sạch** = reward 1 và không làm hỏng test nào khác.
- Hai lời giải không sạch đều thuộc A2: Qwen `a1-coin-extra-collider` và Frog `a5-ground-tag`. Vì vậy kết luận "A2 hơn A1" đứng được theo reward, nhưng theo lời giải sạch thì chỉ ở mức gần ý nghĩa.
- Phép gộp hai model coi 60 cặp là độc lập, dù đó là cùng 30 task, nên giá trị p gộp là ước lượng lạc quan.

**Các chỉ số phụ đã chốt trước** (số lượt đến khi giải, tỉ lệ lỗi tool, lượt bị cắt, lượng suy luận), cùng vài chỉ số bổ sung:

| Chỉ số | Qwen A2 | Qwen A1 | Qwen A0 | Frog A2 | Frog A1 |
|---|---|---|---|---|---|
| Số lượt đến khi giải (trung vị, trên các task giải được) | 19 | **17,5** | 11,5 | **32** | 40 |
| Số lượt trung bình mỗi episode | **30,5** | 32,5 | 28,7 | **35,8** | 42,2 |
| Tỉ lệ lời gọi tool bị lỗi | 8 % | **5 %** | 3 % | **3 %** | 4 % |
| Episode **kết thúc** vì bị cắt (suy luận quá dài hoặc lặp token) | **0** | 8 | 10 | 0 | 0 |
| Lượt bị cắt được **giữ lại** trong episode (rescue) | 14 lượt / 3 episode | không có cơ chế | không có cơ chế | 0 | không có cơ chế |
| Tổng ký tự suy luận | **670k** | 868k | 826k | **848k** | 935k |
| Ngữ cảnh đỉnh (trung vị, token) | **27k** | 48k | 42k | 40k | 44k |
| Bổ sung: số lượt cho mỗi task giải được | **46** | 70 | 139 | **51** | 74 |
| Bổ sung: agent sửa đúng chỗ lỗi (fine_hit@5) | **17** | 10 | 4 | **15** | 13 |

- **Kết quả dev không lặp lại.** Ở bộ dev, A2 cần 12 lượt so với 33 của bản cũ. Trên tập test, số lượt đến khi giải của Qwen gần như ngang nhau (19 so với 17,5).
- **Tiết kiệm đến từ đâu.** Phần tiết kiệm nằm ở chỗ A2 giải được *nhiều task hơn* với cùng số lượt (46 so với 70 lượt cho mỗi task giải được), chứ không phải ở chỗ mỗi lời giải nhanh hơn.
- **Lỗi tool của Qwen cao hơn ở A2.** Tỉ lệ là 8 % so với 5 %. Gần như toàn bộ phần lỗi tăng thêm đến từ `manage_prefabs` và `manage_components`:

  | | Số lần gọi | Số lần lỗi |
  |---|---|---|
  | Qwen A2 | 216 | 49 |
  | Qwen A1 | 168 | 12 |

  A2 khiến Qwen sửa prefab bằng tool nhiều hơn, nhưng thiếu gợi ý sửa khi tool báo lỗi (mục 3.5, cải tiến P2).

---

## 3. Hệ thống giải được gì, chưa giải được gì

### 3.1 Theo loại lỗi và độ khó

| | Qwen A2 | Qwen A1 | Qwen A0 | Frog A2 | Frog A1 |
|---|---|---|---|---|---|
| Lỗi asset (18 task) | **11** | 6 | **0** | **12** | 9 |
| Lỗi code (12 task) | 9 | 8 | 6 | 9 | 8 |
| Task "khó" (10) | **9** | 5 | 1 | **10** | 7 |
| Task "trung bình" (11) | 7 | 6 | 2 | 5 | 6 |
| Task "dễ" (9) | 4 | 3 | 3 | 6 | 4 |

- **Lỗi asset là nơi harness tạo khác biệt.** Leaf gốc không nhìn thấy dữ liệu Unity nên giải được 0/18. Thêm tool Unity, A1 lên 6–9. Thêm lớp agent, A2 lên 11–12.
- **Nhãn độ khó không phản ánh độ khó với model.**
  - Task "khó" lại được giải nhiều nhất: 19/20 ở A2 khi gộp hai model.
  - "Dễ" và "trung bình" ngang nhau: 10/18 và 12/22. Riêng Qwen thì "dễ" thấp nhất (4/9); riêng FrogNano thì "trung bình" thấp nhất (5/11).
  - Lý do: nhãn được đặt theo cách tiêm lỗi; một lỗi tiêm đơn giản vẫn có thể rất khó *định vị*. Khi sinh task lần sau, nên gán nhãn theo tỉ lệ giải thực tế.

  *(Sửa ngày 14/12: bản trước viết rằng task "dễ" có tỉ lệ giải thấp nhất, nhưng điều đó chỉ đúng với Qwen.)*

### 3.2 Ma trận theo task

Kí hiệu: ✔ = giải được, ʳ = giải được nhưng làm hỏng test khác, ✘ = trượt (kèm lý do kết thúc). Bảng đầy đủ ở `exam-2026-12-14/task-matrix.md`.

| Nhóm kết quả | Task |
|---|---|
| Mọi nhánh đều giải | `c3-saw-kill`, `c4-end-delay` |
| Chỉ A2 giải, cả hai model | `a1-spike-collider`, `a5-chest-event`, `m-saw-coin` |
| Chỉ A2 giải, một model | Qwen: `c4-chest-ignore`, `a4-saw-inactive`, `a1-coin-extra-collider`, `c3-terrain-reset`; Frog: `a5-ground-tag`, `c3-coin-collider`, `c3-mace-cleanup` |
| Chỉ A1 giải (A2 trượt) | Qwen: `c3-reset-event`; Frog: `a4-chest-trigger`, `c4-chest-ignore` |
| **Không nhánh nào giải** | `a1-groundcheck-ref`, `a4-generation-list`, `a4-water-trigger`, `cc-ground-layer`, `m-list-saw`, `m-start-water-coin` |

### 3.3 Sáu task không nhánh nào giải: vì sao

| Task | Lỗi | A2 trượt vì | Nguyên nhân chính | Còn giải được không |
|---|---|---|---|---|
| `a1-groundcheck-ref` | `RedCharacter.m_GroundCheck = {fileID: 0}`, `Awake` ném NullReference | Harness không cho xem stack frame; Qwen thấy null ở bước 3 rồi bỏ qua; cả hai sửa vào chỗ F4 chỉ sai | Thiếu thông tin (harness) và model | **Có:** đưa frame đầu tiên của exception thuộc project, kèm các trường serialized đang null của component đó |
| `a4-generation-list` | Middle_6 bị xoá khỏi danh sách block trong `Generation Settings.asset` | Qwen không tìm ra asset vì ghi chú chỉ đưa GUID; Frog tìm ra ở bước 41 nhưng chèn nhầm fileID, gây 51 regression, và không chạy test lại | Thiếu thông tin; model không kiểm chứng; hết bước | **Có:** đổi GUID ra đường dẫn; kiểm tham chiếu mới sửa so với các mục cùng cấp; tự chạy test sau khi sửa |
| `a4-water-trigger` | `Water (18)` trong `Middle_9.prefab` có `m_IsTrigger: 0` | Test trượt đã nêu tên object và block, nhưng F4 bỏ qua; Qwen theo giả thuyết layer suốt 50 bước; Frog sửa nhầm `Water.prefab` (không được dùng) | F4 dẫn sai; task có prefab mồi | **Có:** đổi tên object trong lỗi test ra file và dòng; nêu các giá trị khác với các object anh em |
| `cc-ground-layer` | `GroundCheck.cs` dùng layer `"Grounds"`, tên đúng là `"Ground"` | Cả hai đọc đúng dòng ở bước 3, nhưng không biết layer 9 tên gì vì tên layer nằm trong `ProjectSettings/TagManager.asset`, ngoài `Assets/` | **Thiếu thông tin** | **Có:** hiện bảng tên layer và tag; đối chiếu chuỗi tên trong C# với bảng đó |
| `m-list-saw` (2 lỗi) | Middle_2 bị xoá khỏi danh sách; một saw bị tắt | Qwen sửa saw ở bước 40, sau khoảng 20 bước gặp lỗi tool không có gợi ý; danh sách chỉ chứa GUID nên đọc 3 lần vẫn không thấy chỗ trống | Lỗi tool không có gợi ý; thiếu thông tin; hết bước | Có thể: gợi ý sửa lỗi tool; đổi GUID ra đường dẫn; ghi chú "prefab không còn được tham chiếu" |
| `m-start-water-coin` (2 lỗi) | Cờ coin bị đặt về 0; collider của Water bị xoá | Cả hai model sửa được coin. Qwen dán lại collider thất bại 4 lần, rồi tool thêm một collider không phải trigger, làm trượt thêm 2 test. Frog lần fileID bằng tay tới hết bước. | Lỗi tool; thiếu cờ báo tham chiếu treo | Có thể: so component mới thêm với component cùng loại ở object khác; báo tham chiếu tới object không còn tồn tại |

### 3.4 A2 trượt trong khi nơi khác giải được (7 cặp)

- **Ba task chỉ A1 giải được:**
  - `c3-reset-event` (Qwen) và `a4-chest-trigger` (Frog) là **nhiễu do lấy mẫu**. Ở `a4-chest-trigger`, A2 đã áp dụng đúng bản sửa chuẩn nhưng sửa thêm một chỗ thừa trong `Collect()`, làm rơi 9 xu thay vì 8.
  - `c4-chest-ignore` (Frog): có thể **pretest đã khiến model bám** vào một gợi ý sai của F4 ("RandomForceY 10/10") ngay từ bước 0. Nhưng với cùng pretest đó, Qwen giải được task này ở bước 2.
- **Bốn cặp còn lại:**

  | Task | Lý do A2 trượt | Loại nguyên nhân |
  |---|---|---|
  | `c3-score-event` | Một ghi chú giá trị bật nhầm khi model sửa thân hàm, kéo model đi lạc từ bước 41 tới 46 | Model suy luận; ghi chú bật nhầm |
  | `m-chest-water` | 7 lời gọi `manage_*` thất bại mà không có gợi ý sửa | Lỗi tool không có gợi ý |
  | `c3-water-die` | FrogNano không thấy hàm `Die()` đã bị xoá | Năng lực model: A1 cũng trượt cùng cách |
  | `a5-ground-tag` | Qwen đổi tag mới được 1/12 object rồi đuổi theo gợi ý sai của F4 | Model; F4 dẫn sai |

### 3.5 Phân loại nguyên nhân thất bại (19 episode A2 trượt)

| Nguyên nhân | Biểu hiện | Thuộc về |
|---|---|---|
| **F4 dẫn sai hoặc không định vị được** | F4 chỉ trúng chỗ lỗi trong top 5 ở 14/30 task. Trong 4/6 task không ai giải, F4 trượt hoàn toàn. Nó xếp lên đầu những "bất thường" có sẵn trong project sạch (6 BoxCollider2D ở GrassMid, khoảng 10/10, `m_Enabled: 0`, …) và bỏ qua tên object mà test trượt đã nêu | Harness (bộ định vị) |
| **Thiếu thông tin harness tính được** | Stack frame của exception; GUID mà không có đường dẫn; tên layer và tag; object nằm trong prefab nào (riêng 6 episode của ba task `cc-ground-layer`, `m-list-saw` và `m-start-water-coin` đã phí khoảng 19 bước tìm trong scene đang mở những object chỉ có trong prefab) | Harness |
| **Lỗi tool không có gợi ý sửa** | Trong A2 có 68 lần `manage_*` báo lỗi, và **64 lần không kèm gợi ý nào** (Qwen 47/49, Frog 17/19). Gợi ý sửa lỗi của `tool_repair` chỉ khớp hai mẫu: "No prefab asset found" và "SerializedProperty not found". Hai lỗi hay gặp nhất thì không khớp: "Failed to convert value for serialized field" (gán tham chiếu sai định dạng) và "Target GameObject not found by_path/by_name" (object nằm trong prefab, không nằm trong scene đang mở). `tool_repair` vẫn bật 21 lần ở chỗ khác. Lỗi tool không có gợi ý xuất hiện ở 5/6 episode của nhóm task không ai giải | Harness (phạm vi của `tool_repair`) |
| **Không kiểm chứng sau khi sửa** | Số lần agent tự gọi `run_tests` (trung vị, chưa tính pretest): Qwen A2 1 so với A1 2,5; Frog A2 1 so với A1 2. Cộng cả pretest thì A2 nhận khoảng 2 kết quả test, A1 khoảng 2–2,5, nên chênh lệch nhỏ. Tuy vậy, Frog A2 không tự chạy test lần nào trong 5/30 episode. Trong các ca đọc kỹ, model không nhận ra regression do chính mình gây ra và không hoàn tác. Ghi chú nhắc chạy test bật 40 lần trong A2; trong 7 episode đọc kỹ, cả 4 lần nó bật đều bị bỏ qua | Chủ yếu do model; pretest có thể góp phần nhỏ |
| **Kiến thức Unity của model** | Hàm được gọi từ AnimationEvent hoặc UnityEvent; cách tham chiếu tới asset hoặc component; định dạng YAML | Model |
| **Hết 50 bước** | Cả 19/19 episode A2 trượt đều kết thúc vì hết bước, nhưng đó là hậu quả của các nguyên nhân ở trên | Hệ quả |

---

## 4. Ta hơn harness cũ ở đâu, như thế nào, và bản chất là gì

### 4.1 Thành phần nào quyết định 13 task chỉ A2 giải được

Các agent đọc lại trajectory A1 (trượt) và A2 (giải được) của từng task để tìm điểm khác biệt.

| Thành phần | Qwen (7) | Frog (6) | Bằng chứng tiêu biểu |
|---|---|---|---|
| **Pretest** (chạy test trước lượt 1) | 5 | 1 | `m-saw-coin`: pretest nêu đúng `Middle_8`, `Coin (39)` và `Saw … (3)`; A2 sửa xong ở bước 4–5, còn A1 không chạy test lần nào. `a4-saw-inactive`: pretest nêu tên saw, F4 #3 là `m_IsActive = 0`. `a5-chest-event`: pretest cho thấy lỗi "AnimationEvent 'OnChestOpen' … has no receiver!" |
| **Kiểm soát vòng lặp (rescue)** | 1 | 0 | `a1-coin-extra-collider`: 5 lượt lặp ở bước 28–33 được biến thành hành động. A1 của Qwen có 8 episode kết thúc vì bị cắt; A2 không có episode nào kết thúc như vậy (14 lượt bị cắt được giữ lại) |
| **Outline YAML** | 0 | 1 | `a1-spike-collider` (Frog): ở A1, bản đọc `Middle.prefab` bị cắt cụt nên model bỏ file; ở A2, outline cho thấy "Spike on Middle/Enemy/Spike Up" ngay ở bước 1 |
| **Edit tự sửa thụt dòng** | không quyết định | không quyết định | Có mặt trong lần sửa thắng ở 4 task; nó tiết kiệm bước chứ không đổi kết quả |
| Ghi chú giá trị, ghi chú lặp mục tiêu, sửa lời gọi tool, nhắc chạy test | 0 | 0 | Không quyết định task nào trong tập test |
| **Không thấy thành phần nào; có vẻ may** | 1 | 4 | Ở cùng một điểm, với cùng thông tin, model của A2 chọn khác đi |

### 4.2 Bản chất

1. **Bằng chứng trước, giả thuyết sau.** Trong 7 task Qwen thắng nhờ A2, Qwen ở A1 làm như sau:
   - Sửa trước khi chạy test lần đầu: 4 task (`c4-chest-ignore`, `a5-chest-event`, `a1-coin-extra-collider`, `a1-spike-collider`). Lần sửa đầu ở bước 5–26, lần test đầu ở bước 8–29.
   - Không chạy test lần nào: 2 task (`a4-saw-inactive`, `m-saw-coin`).
   - Chạy test trước: chỉ 1 task.

   Nói cách khác, Qwen dựng giả thuyết từ đề bài rồi bám vào. Pretest đảo ngược thứ tự đó: test nào trượt, thông báo lỗi và danh sách F4 có sẵn ở bước 0. Không có **thông tin mới** nào (A1 có cùng tool `run_tests` và cùng danh sách F4); chỉ có **thời điểm** khác. Với FrogNano, model vốn đã tự chạy test ở bước 0 (5/6 task), nên pretest giúp ít hơn. Điều này giải thích vì sao Qwen được lợi nhiều hơn.
2. **Không để episode chết vì sự cố của chính model.** Model 4B hay suy luận lan man hoặc lặp token. Harness cũ coi đó là kết thúc: 8 episode của Qwen A1 chết như vậy. A2 giữ lượt bị cắt trong episode và yêu cầu model hành động. Kết quả: không có episode A2 nào kết thúc vì bị cắt. Có 14 lượt bị cắt trong 3 episode Qwen được giữ lại, và một trong số đó (`a1-coin-extra-collider`) chuyển thành lời giải. Ngữ cảnh cũng gọn hơn (27k so với 48k).
3. **Làm dữ liệu Unity đọc được và sửa được.** File prefab và scene là YAML dài hàng chục nghìn dòng. Đọc nguyên file thì bị cắt cụt, còn sửa bằng chuỗi thì hỏng vì thụt dòng. Outline và Edit tự sửa thụt dòng hạ chi phí của các thao tác này. Đó là lý do phần hơn tập trung ở lỗi asset.
4. **Hiệu quả là hệ quả.** Ít bước hơn cho mỗi task giải được (46 so với 70) và ít suy luận hơn (−23 % với Qwen) vì model đi đúng hướng sớm hơn.

### 4.3 Những gì chưa chứng minh được, và chi phí

- **Các ghi chú "thông minh" chưa được chứng minh trên tập test.** Ghi chú giá trị và ghi chú lặp mục tiêu được làm dựa trên lỗi ở bộ dev, nơi chúng có tác dụng (dev 7/12 lên 11/12). Nhưng tập test chỉ có vài lỗi đúng dạng mà chúng nhắm tới. Ở bộ giữ riêng, nhắm vào tầng giá trị, A2 của Qwen giải được 2 task ghi đè trong scene mà A1 trượt một, nhưng 5 task là quá ít để kết luận.
- **Chi phí nhỏ, đã thấy:**
  - Pretest có thể khiến model bám vào gợi ý sai của F4: 1 ca.
  - Ghi chú giá trị bật nhầm: 1 ca.
  - Model tự chạy test ít hơn một chút, có thể vì đã có pretest. Cộng cả pretest thì tổng số kết quả test gần ngang A1.
- **Độ tin cậy.** Chỉ 1 seed, nên khoảng 5/13 task thắng và 2/3 task thua đều nằm trong vùng nhiễu. Kết luận gộp đứng được theo reward (p = 0,021), nhưng chỉ ở mức gần ý nghĩa nếu tính lời giải sạch (p = 0,057). Trong khi đó, kết luận theo từng thành phần thì chỉ là bằng chứng định tính.

---

## 5. Ta đã làm gì để cải thiện

| Giai đoạn | Thay đổi | Kết quả |
|---|---|---|
| v1 (Leaf-Unity) | 7 tool Unity cố định; F0–F4 phản hồi định vị; F4 = code và asset graph (seed + PPR) | Dev F2 7/12 |
| v2 | Edit tự sửa thụt dòng; pretest; kiểm soát vòng lặp kiểu rescue (giữ lượt bị cắt, phát hiện lặp); coi lần Ollama cắt vì lặp token là một lượt bị cắt | |
| v3 (lớp agent, NEWPLAN M1–M6) | Ghi chú giá trị; ghi chú lặp mục tiêu; sửa lời gọi tool; outline YAML; nhắc chạy test | Dev 11/12 với cả hai model; số lượt 33 xuống 12; ngữ cảnh đỉnh 49k xuống 18,5k |
| Kỳ thi | Đóng băng harness; chọn trước 5 task giữ riêng; 3 nhánh; sửa 2 lỗi bộ chấm (không đụng lớp agent) | Bảng ở mục 2 |

---

## 6. Nên làm gì tiếp, và làm như thế nào

**Nguyên tắc.** Mọi cải tiến dưới đây được rút ra từ các lần trượt trên tập test. Vì vậy chúng phải được phát triển và đo trên **bộ dev cùng một bộ giữ riêng mới**; tập test hiện tại đã "dùng rồi" đối với các thay đổi này (luật của NEWPLAN, mục 4). Mọi thay đổi vẫn giữ nguyên 7 tool cố định: chỉ thêm ghi chú, quan sát, cơ chế gỡ và kiểm soát vòng lặp.

| Ưu tiên | Cải tiến | Làm như thế nào | Nhắm vào (task trong kỳ thi) | Độ tin cậy |
|---|---|---|---|---|
| **P1** | **Sửa thứ hạng của F4** | Hạ hạng những "bất thường" mà nhiều object cùng loại trong chính workspace của task cũng có (so với các object anh em: nếu 6 GrassMid đều có hai collider thì đó không phải lỗi). Nâng hạng những thực thể được nêu tên trong thông báo test trượt (tên object hay prefab → file:dòng). **Không** so với project sạch, vì project sạch chính là lời giải: so với nó là làm lộ đáp án | `a4-water-trigger`, `a1-groundcheck-ref`, `cc-ground-layer`; `c4-chest-ignore` (Frog); `a5-ground-tag` (Qwen) | Cao |
| **P2** | **Mở rộng `tool_repair` cho các lỗi thật sự xảy ra** | "Failed to convert value for serialized field": chỉ định dạng tham chiếu `{fileID, guid}` hoặc đường dẫn asset, kèm các ứng viên. "Target GameObject not found": nêu prefab nào chứa object đó và cách nhắm vào prefab | `m-chest-water`, `m-start-water-coin`, `m-list-saw`; khoảng 37 lời gọi lỗi trong kỳ thi | Cao |
| **P3** | **Exception → frame đầu tiên của project** | Lấy frame đầu tiên thuộc project trong stack trace của test trượt; liệt kê các trường serialized đang null hoặc `fileID: 0` của component đó | `a1-groundcheck-ref`; các lỗi NullReference nói chung | Trung bình–cao |
| **P4** | **Đưa ra thông tin tính được** | Đổi GUID ra đường dẫn trong mọi quan sát; thêm tên layer và tag từ `TagManager.asset`; đối chiếu chuỗi tên trong C# (`LayerMask.GetMask`, `CompareTag`) với bảng đó | `cc-ground-layer`, `a4-generation-list`, `m-list-saw` | Trung bình–cao |
| **P5** | **Kiểm chứng sau khi sửa** | Khi agent sửa mà chưa chạy test (hoặc trước khi nó kết thúc), harness tự chạy test hiển thị rồi gắn kết quả vào. So sánh test trượt giữa hai lần chạy: "test X mới trượt sau lần sửa Y" | `a4-chest-trigger`, `a4-generation-list` (51 regression), `a5-ground-tag` | Trung bình |
| **P6** | **Phát hiện bế tắc** | Cùng một lời gọi lỗi lặp ≥3 lần, hoặc N bước không có lần sửa nào: gắn ghi chú kèm các ứng viên chưa xem | `c3-reset-event`, `c3-water-die`, `m-list-saw` | Trung bình |
| **P7** | **Ghi chú về "hàm được gọi ngầm"** | Khi model sửa một hàm được AnimationEvent hoặc UnityEvent gọi, nêu rõ ai gọi hàm đó | `a4-chest-trigger`, `a5-chest-event` | Trung bình |
| **P8** | **Đo cho chắc** | Chạy ≥3 seed cho các task có kết quả khác nhau giữa A1 và A2. Chạy phép bỏ bớt từng thành phần: A1 + chỉ pretest, A1 + chỉ kiểm soát vòng lặp. Gán nhãn độ khó theo tỉ lệ giải. Báo cáo của run cần ghi cả lượt bị cắt được giữ lại (`loop_control.commits`) lẫn episode kết thúc vì bị cắt, vì bộ đếm `thinking_cutoffs` hiện không phản ánh cả hai | Độ tin cậy của mọi kết luận ở trên | — |

**Ước tính:**
- P1 + P2 + P4 nhắm vào 8/10 task mà A2 của Qwen trượt. P6 nhắm thêm `c3-reset-event`; còn `c3-score-event` là lỗi suy luận của model. Nếu các cải tiến lật được khoảng một nửa số task chúng nhắm tới, A2 có thể lên khoảng 24/30.
- Đây là ước tính lạc quan, phải đo lại trên dev và bộ giữ riêng mới.

**Chi phí làm:**
- P2, P4 và P6 là thay đổi nhỏ ở lớp ghi chú, khoảng nửa ngày mỗi cái.
- P1 cần một bước so sánh với các object cùng loại trong workspace của task, cộng phần đổi tên được nêu trong lỗi test ra file:dòng, khoảng 1 ngày.
- P5 tốn thời gian chạy Unity, khoảng 25–60 giây mỗi lần chạy test, nên cần giới hạn số lần chạy.

---

## 7. Tài liệu kèm theo

Mọi tài liệu nằm trong `docs/reports/exam-2026-12-14/` (xem `README.md` trong đó).

| Nội dung | Vị trí |
|---|---|
| Bảng số theo nhánh, kiểm định cặp, số lần bật thành phần | `exam-2026-12-14/exam-analysis.md` (tạo bởi `analyze_exam.py`) |
| Từng episode: phân loại thất bại, định vị, chi phí, ghi chú | `exam-2026-12-14/episodes.json` (tạo bởi `episode_table.py`) |
| Ma trận theo task | `exam-2026-12-14/task-matrix.md` |
| Phân tích từng trajectory, có số bước | `exam-2026-12-14/analysis/`: `never-solved-1.md`, `never-solved-2.md`, `a2-failures-solved-elsewhere.md`, `a2-wins-qwen.md`, `a2-wins-frognano.md` |
| Script chạy kỳ thi và chạy lại có chọn lọc | `exam-2026-12-14/run-exam.sh`, `rerun-grader-fix.sh` |
| Log chạy | `exam-2026-12-14/logs/` |
| Bản tóm tắt dễ đọc của từng trajectory (không commit, khoảng 12 MB) | chạy `exam-2026-12-14/digest.py`; bản đã tạo ở `phase0/runs/exam-configs/digests/` |
| Kết quả thô | `C:\Users\dungbt06\unity-harness\ex\` (ngoài repo) |
