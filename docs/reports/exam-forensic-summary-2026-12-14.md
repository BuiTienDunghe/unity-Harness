# Tổng hợp Phân tích Toàn diện Kỳ thi Harness (170 Episodes + 37 Trajectory Đọc sâu)

> **Nguồn dữ liệu:** Tài liệu này tổng hợp hai lớp phân tích **trên cùng một dữ liệu**, nên chúng không phải hai nguồn kiểm chứng độc lập. Dữ liệu là kỳ thi gọn ngày 13–14/12/2026: `170` episode, 1 seed, harness đóng băng ở commit `1735579`, bộ chấm ở `5e11273`.
> 1. **Thống kê toàn bộ** từ `docs/reports/exam-2026-12-14/episodes.json` và trajectory gốc tại `C:\Users\dungbt06\unity-harness\ex\`.
> 2. **Đọc chi tiết 37 trajectory theo từng bước** do 5 agent con làm. Các kết luận chính đã được kiểm lại bằng script trong [`exam-analysis-2026-12-14.md`](./exam-analysis-2026-12-14.md). Bản chi tiết ở `docs/reports/exam-2026-12-14/analysis/`.
>
> Các số liệu thêm trong bản này đã được đối chiếu lại với `episodes.json` và trajectory gốc vào ngày 14/12: prompt token, tỉ lệ Edit thất bại, `manage_components` "not found", và `c4-chest-ignore` của Frog.

---

## 1. Kết quả Tổng thể: Ta hơn Harness cũ ở đâu và như thế nào?

### 1.1. Bảng kết quả chính trên 30 task `test` & 5 task giữ riêng `A2/A3`

| Model & Nhánh | Tổng giải (`reward=1`) | **Lời giải sạch (`clean`)** | **Lỗi Asset (`/18`)** | **Lỗi Code (`/12`)** | Task `"khó"` (`/10`) | Giữ riêng `A2/A3` (`/5`) |
|---|---:|---:|---:|---:|---:|---:|
| **Qwen `A0`** (Leaf gốc) | `6/30` (20,0%) | `6/30` (20,0%) | **`0/18` (0,0%)** | `6/12` (50,0%) | `1/10` | — |
| **Qwen `A1`** (Leaf-Unity + F4) | `14/30` (46,7%) | `14/30` (46,7%) | `6/18` (33,3%) | `8/12` (66,7%) | `5/10` | `3/5` (60%) |
| **Qwen `A2`** (**Đầy đủ M1–M6**) | **`20/30` (66,7%)** | **`19/30` (63,3%)** | **`11/18` (61,1%)** | **`9/12` (75,0%)** | **`9/10`** | **`4/5` (80%)** |
| **FrogNano `A1`** (Leaf-Unity + F4) | `17/30` (56,7%) | `17/30` (56,7%) | `9/18` (50,0%) | `8/12` (66,7%) | `7/10` | `3/5` (60%) |
| **FrogNano `A2`** (**Đầy đủ M1–M6**) | **`21/30` (70,0%)** | **`20/30` (66,7%)** | **`12/18` (66,7%)** | **`9/12` (75,0%)** | **`10/10`** | `3/5` (60%) |

**Kiểm định ghép cặp McNemar (chính xác, hai phía) — báo cáo minh bạch cả `reward` lẫn `clean`:**

| So sánh | Theo `reward` (chỉ đầu / chỉ sau) | p (`reward`) | Theo `clean` (chỉ đầu / chỉ sau) | p (`clean`) | Diễn giải trung thực |
|---|---|---:|---|---:|---|
| **A2 vs A0** (Qwen, n=30) | `15 / 1` | **`0,0005`** | `14 / 1` | **`0,001`** | Hơn vượt trội ở cả hai cách tính |
| **A2 vs A1** (gộp 2 model, n=60) | `13 / 3` | **`0,021`** | `11 / 3` | **`0,057`** | Đạt ngưỡng 0,05 theo `reward`; tiệm cận ngưỡng theo `clean` do 2 ca regression của A2 (`a1-coin-extra-collider`, `a5-ground-tag`). *(Lưu ý: gộp 60 cặp trên cùng 30 task là ước lượng lạc quan.)* |
| **A1 vs A0** (Qwen, n=30) | `11 / 3` | `0,057` | `11 / 3` | `0,057` | Đóng góp nền của tool Unity + F4 |
| **A2 vs A1** (riêng Qwen, n=30) | `7 / 1` | `0,070` | `6 / 1` | `0,13` | Qwen hưởng lợi rõ rệt hơn FrogNano |
| **A2 vs A1** (riêng FrogNano, n=30) | `6 / 2` | `0,29` | `5 / 2` | `0,45` | FrogNano đã tự chạy test sớm ở A1 |

### 1.2. Các chỉ số hiệu quả & độ bền của lớp Agent (NLP Metrics)

| Chỉ số (trên 30 task `test`) | Qwen A2 | Qwen A1 | Qwen A0 | Frog A2 | Frog A1 | Nhận xét bản chất |
|---|---:|---:|---:|---:|---:|---|
| Số bước đến khi giải (trung vị, trên ca giải) | `19,0` | **`17,5`** | `11,5` | **`32,0`** | `40,0` | Kết quả dev (`33 → 12`) **không lặp lại** trên test về tốc độ từng lời giải của Qwen |
| **Số bước cho mỗi task giải được** | **`46`** | `70` | `139` | **`51`** | `74` | Tiết kiệm thực sự đến từ việc **giải được nhiều task hơn** trên cùng ngân sách |
| **Agent sửa đúng chỗ lỗi (`fine_hit@5`)** | **`17/30`** | `10/30` | `4/30` | **`15/30`** | `13/30` | Khi đã sửa đúng chỗ, Qwen A2 giải được `13/17` |
| **Episode kết thúc vì bị cắt lượt nghĩ** | **`0`** | `8` | `10` | `0` | `0` | Với Qwen, A2 đưa số episode chết vì bị cắt từ `8` về `0`. FrogNano không gặp vấn đề này ngay cả ở A1 (`0`), nên đây là tác dụng riêng với Qwen |
| Lượt bị cắt được **giữ lại** (`loop_control.commits`) | `14` lượt (`3` ep) | — | — | `0` | — | Cần báo cáo cả hai chỉ số vì `thinking_cutoffs` không đếm lượt đã giữ |
| Tổng ký tự suy luận (toàn nhánh) | **`670k`** (−23%) | `868k` | `826k` | **`848k`** (−9%) | `935k` | Ít lan man hơn nhờ đi đúng hướng sớm hơn |
| Ngữ cảnh đỉnh (trung vị, token) | **`27,2k`** | `47,6k` | `43,4k` | **`39,7k`** | `43,5k` | Giảm gần nửa ở Qwen. Chưa tách được nguyên nhân: có thể do ít lượt nghĩ bị cắt hoặc kéo dài, do outline (M4), hoặc do đi đúng hướng sớm. Muốn biết phải chạy ablation |
| **Prompt tokens gửi đi (trung vị / ep)** | **`413k`** (−61%) | `1.050k` | — | **`942k`** (−18%) | `1.147k` | Lượng token gửi cho model giảm. Đây không hẳn là chi phí GPU thật, vì Ollama dùng lại cache KV. Trên bộ giữ riêng, Qwen giảm (`2.038k → 485k`) nhưng FrogNano lại **tăng** (`1.250k → 1.454k`) |
| Tỷ lệ tool lỗi (`analyze_exam` / tính đủ Bash) | `8%` (`10,5%`) | **`5%`** (`7,9%`) | `3%` (`8,4%`) | **`3%`** (`12,6%`) | `4%` (`15,3%`) | Lỗi tăng ở Qwen A2 đến từ `manage_*` (`49/216` vs `12/168`), **không phải `Edit`** (`Edit` giảm từ `45,6% → 35,0%`, held-out `56,7% → 3,8%`) |

---

## 2. Bản chất của Phần hơn: Đọc từng Trajectory 13 Ca `A2 > A1`

| Thành phần của A2 | Qwen thắng (`7`) | Frog thắng (`6`) | Tổng (`13`) | Cơ chế thực tế quan sát được từ trajectory |
|---|---:|---:|---:|---|
| **`M5` — Pretest (chạy test trước lượt 1)** | **`5`** | **`1`** | **`6`** | Không tạo thêm thông tin mới so với A1, mà **đảo ngược thứ tự: bằng chứng trước, giả thuyết sau**. Ở A1, Qwen sửa trước khi chạy test ở `4/7` ca và không chạy test lần nào ở `2/7` ca (`a4-saw-inactive`, `m-saw-coin`); còn Frog A1 vốn tự chạy test ở bước 0 tại `5/6` ca nên hưởng lợi ít hơn. |
| **`M1` — Kiểm soát vòng lặp (`rescue`)** | **`1`** | `0` | **`1`** | `a1-coin-extra-collider`: cứu 5 lượt lặp ở bước 28–33 chuyển thành hành động. Quan trọng hơn: A1 của Qwen chết vì cắt tới `8` episode; A2 = `0` episode chết vì cắt (`14` lượt được cứu ở 3 ep). |
| **`M4` — Dàn ý YAML (`read_outlines`)** | `0` | **`1`** | **`1`** | `a1-spike-collider` (Frog): ở A1, đọc `Middle.prefab` bị cắt cụt nên model bỏ qua; ở A2, outline hiện ngay `"Spike on Middle/Enemy/Spike Up"` ở bước 1. |
| **`M2` — `Edit` tự sửa thụt dòng** | *(hỗ trợ)* | *(hỗ trợ)* | `0` quyết định đơn lẻ | Xuất hiện trong lần sửa thắng ở 4 task, giúp tiết kiệm lượt và giảm lỗi `Edit` (Qwen `45,6% → 35,0%`, Frog `31,9% → 14,3%`). Con số "giải `9/9` khi bật (Frog), `9/12` (Qwen)" chỉ là **tương quan**: thành phần này chỉ bật khi agent đang sửa, tức là đã đi đúng hướng, nên tỉ lệ giải cao một phần do cách chọn mẫu. |
| **`M6/M3/M2` — Ghi chú giá trị, bám chết, `tool_repair`, nhắc test** | `0` | `0` | **`0`** | Không quyết định task nào trong 30 task test. *(Ghi chú giá trị có dấu hiệu giúp ở dev và held-out A3 `Play.unity`, nhưng 5 task held-out quá nhỏ để kết luận.)* |
| **Nhiễu / May mắn lấy mẫu (1 seed)** | **`1`** | **`4`** | **`5`** | Ở cùng điểm quyết định với cùng thông tin như A1, model trong A2 lấy mẫu hành động khác đi. |

> **Ba trụ cột bản chất của A2 (cho phần *Key Findings* của báo cáo NLP):**
> 1. **Đưa bằng chứng lên trước (`Pretest`):** Thay đổi *thời điểm* nhận phản hồi quan trọng hơn việc nhồi thêm heuristic thông minh.
> 2. **Bảo vệ tính liên tục của episode (`Rescue`):** Không để một lượt lặp suy nghĩ làm chết toàn bộ quỹ đạo 50 bước.
> 3. **Hạ rào cản đọc và sửa dữ liệu không phải code (`YAML Outline` + `Reindent Edit`):** biến tài liệu YAML 60k dòng thành cấu trúc mà model 4B đọc được và sửa được. Cùng với pretest, đây là một phần lý do khiến gần như toàn bộ phần thắng nằm ở **lỗi asset** (Qwen `0 → 6 → 11/18`; FrogNano `9 → 12/18`). Muốn biết mỗi thành phần đóng góp bao nhiêu thì phải chạy ablation.

---

## 3. Hệ thống Giải được gì, Chưa giải được gì và Vì sao?

### 3.1. Phân bố theo họ lỗi & Nghịch lý nhãn độ khó

Bảng có thêm cột A1 (và A0 cho Qwen) để mỗi nhóm có đối chứng. Ở các nhóm giữ riêng, "A2/A1" nghĩa là chạy trên bộ giữ riêng (HA2/HA1).

| Họ lỗi / Nhóm | Bản chất | Qwen A2 | Frog A2 | Qwen A1 | Frog A1 | Qwen A0 | Đánh giá |
|---|---|---:|---:|---:|---:|---:|---|
| **`A3` (giữ riêng)** | Ghi đè `m_Modifications` trong `Play.unity` | `2/2` | `2/2` | `1/2` | `2/2` | — | A2 đạt `4/4`, nhưng A1 cũng đạt `3/4`: chưa đủ để nói A2 "chế ngự" được bẫy 3 tầng |
| **`C3 + C4`** | Logic, event, dọn dẹp trong C# | `8/10` | `8/10` | `7/10` | `7/10` | `6/10` | Mạnh ở **mọi** nhánh: lỗi code vốn là thế mạnh của model, harness chỉ thêm khoảng 1 task |
| **`A1`** | Thiếu hoặc dư collider, tham chiếu trên prefab | `4/5` | `4/5` | `2/5` | `3/5` | `0/5` | A2 hơn rõ; chỉ trượt `a1-groundcheck-ref` |
| **`A5`** | AnimationEvent và Tag | `1/2` | `2/2` | `0/2` | `0/2` | `0/2` | A2 hơn, nhưng mẫu rất nhỏ; Frog có 1 ca kèm regression |
| **`A4`** | Cờ, trigger, active, danh sách trong asset | `5/7` | `4/7` | `4/7` | `5/7` | `0/7` | A2 ≈ A1; cả hai trượt `generation-list` và `water-trigger` |
| **`A2` (giữ riêng)** | Giá trị số trong prefab | `2/3` | `1/3` | `2/3` | `1/3` | — | A2 = A1; trượt hoàn toàn `rr-ho-a2-smooth-pfb` (`0/4`) |
| **`CC`** | Tương tác code ↔ cấu hình | `1/2` | `1/2` | `1/2` | `1/2` | `0/2` | A2 = A1; trượt hoàn toàn `cc-ground-layer` |
| **`M`** | **Nhiều lỗi (2 lỗi asset độc lập)** | `1/4` | `2/4` | `0/4` | `1/4` | `0/4` | **Yếu nhất trên tập test** ở mọi nhánh |

Phần hơn của A2 so với A1 tập trung ở nhóm `A1` và `A5` (tham chiếu, collider, AnimationEvent), cộng với lỗi nhiều tầng `M`. Ở `A4`, `CC` và nhóm `A2` giữ riêng, hai nhánh ngang nhau.

- **Nhãn độ khó lệch với độ khó thật đối với model:** trên 30 task test, gộp hai model ở A2:

  | Nhãn | Giải được | Qwen | Frog |
  |---|---|---|---|
  | "khó" | **19/20 (95 %)** | 9/10 | 10/10 |
  | "trung bình" | 12/22 (55 %) | 7/11 | 5/11 |
  | "dễ" | 10/18 (56 %) | 4/9 | 6/9 |

  - Kết luận vững: **task "khó" lại được giải nhiều nhất**, còn "dễ" và "trung bình" ngang nhau. Riêng với Qwen thì "dễ" thấp nhất; với FrogNano thì "trung bình" thấp nhất.
  - Lý do: nhãn được đặt theo độ phức tạp lúc *tiêm lỗi*, không phản ánh độ khó *định vị lỗi* đối với model. Một lỗi một dòng, như tên layer `"Grounds"` sai hay `m_GroundCheck` bị null, rất dễ tiêm nhưng rất khó định vị khi model không có `TagManager.asset` hay stack frame.

### 3.2. Giải phẫu 6 task không nhánh nào giải được (`0/5`)

| Task | Lỗi thực tế | Điều gì xảy ra trong trajectory A2 | Nguyên nhân gốc | Có thể giải được? |
|---|---|---|---|---|
| **`a1-groundcheck-ref`** (A1, easy) | `RedCharacter.m_GroundCheck = {fileID: 0}` → `Awake` ném `NullReferenceException` (14/14 test văng `Unhandled log message`) | Harness **ẩn stack frame**; `F4` trượt (`False/False`). Qwen thấy `null` ở bước 3 rồi bỏ qua; cả 2 model đi sửa nhầm chỗ `F4` chỉ sai (`Middle_6/14.prefab`, `Play.unity`). | Thiếu stack frame (harness) + `F4` dẫn sai | **Có (cao):** trích frame đầu tiên thuộc project + liệt kê serialized field đang `null`/`fileID: 0`. |
| **`a4-generation-list`** (A4, medium) | `Middle_6` bị xóa khỏi `m_MiddleBlocks` trong `Generation Settings.asset` | `F4` trượt (`False/False`); danh sách chỉ có **GUID không có đường dẫn** nên Qwen không tìm ra asset. FrogNano tìm ra ở bước 41 nhưng chèn nhầm `fileID` gây **51 regression** và không chạy test lại. | Thiếu ánh xạ GUID→path + không kiểm chứng sau sửa | **Có (cao):** đổi GUID ra path trong mọi quan sát + kiểm định dạng tham chiếu cùng cấp + tự chạy test. |
| **`a4-water-trigger`** (A4, medium) | `Water (18)` trong `Middle_9.prefab` bị tắt `m_IsTrigger: 0` | Test trượt nêu đích danh `Water (18)` ở `Middle_9`, nhưng `F4` bỏ qua (`False/False`) và xếp `Water.cs` lên đầu. Qwen đuổi theo giả thuyết layer suốt 50 bước; FrogNano sửa nhầm `Water.prefab` (prefab mồi không được dùng). | `F4` bỏ qua tên object trong test + prefab mồi | **Có (cao):** ánh xạ tên object/block trong lỗi test → `file:line`, so sánh với object anh em. |
| **`cc-ground-layer`** (CC, easy) | `GroundCheck.cs` dùng tên layer `"Grounds"` thay vì `"Ground"` | Cả 2 model **đều đọc đúng dòng lỗi ở bước 3**, nhưng không biết layer 9 tên thật là gì vì `ProjectSettings/TagManager.asset` nằm **ngoài `Assets/`**! Cả 2 đi sửa `Start.prefab` và `Play.unity`. | **Thiếu thông tin (harness)** | **Có (cao):** cấp bảng tên Layer/Tag từ `TagManager.asset` + đối chiếu chuỗi trong `LayerMask.GetMask`/`CompareTag`. |
| **`m-list-saw`** (M, medium, 2 lỗi) | `Middle_2` bị xóa khỏi danh sách + 1 `Saw` trong `Middle_13.prefab` bị tắt | `F4` trúng `True/True`. Qwen sửa được `Saw` ở bước 40 sau ~20 bước dính lỗi tool không gợi ý; đọc danh sách GUID 3 lần vẫn không nhận ra `Middle_2` mất. FrogNano dính 7 lỗi `manage_prefabs` và kẹt không sửa. | Lỗi tool không gợi ý + GUID ẩn + hết 50 bước | **Có thể:** gợi ý sửa tool + GUID→path + ghi chú prefab mồ côi. |
| **`m-start-water-coin`** (M, easy, 2 lỗi) | Cờ coin = 0 + collider của `Water` bị xóa trong `Start.prefab` | `F4` trúng `True/True`. Cả 2 sửa được coin. Qwen dán collider lỗi 4 lần (13 lỗi tool tổng cộng), rồi tool thêm collider không phải trigger làm trượt thêm 2 test. FrogNano dò `fileID` bằng tay tới hết 50 bước. | Lỗi tool + thiếu kiểm tra thành phần vừa thêm | **Có thể:** so component mới thêm với component cùng loại + cảnh báo tham chiếu treo. |

### 3.3. Giải phẫu 7 ca A2 trượt đơn lẻ (3 ca A1 thắng + 4 ca model kia thắng) & 1 ca Held-out `0/4`

- **3 ca `A1` thắng `A2`:**
  - `c3-reset-event` (Qwen) & `a4-chest-trigger` (Frog): chủ yếu do **nhiễu 1 seed**. Đáng chú ý ở `a4-chest-trigger`, Frog A2 **đã áp đúng bản sửa chuẩn** nhưng sửa thêm 1 chỗ thừa trong `Collect()` làm rương rơi 9 xu thay vì 8.
  - `c4-chest-ignore` (Frog): **có thể là một chi phí của pretest**. Pretest cùng gợi ý sai của `F4` (`"RandomForceY 10/10"`) đã kéo FrogNano đi sửa 6 file prefab rương thay vì `Chest.cs`, và nó không chạy test lần nào. Tuy nhiên đây mới là 1 trajectory với 1 seed, và với đúng pretest đó, Qwen lại giải gọn ở **bước 2**. Vì vậy chỉ nên coi là giả thuyết.
- **4 ca một model giải được ở A2, model kia trượt:**
  - `c3-score-event` (Qwen trượt): **`value_notes` bật nhầm** khi sửa thân hàm, kéo Qwen đi lạc bước 41–46.
  - `m-chest-water` (Qwen trượt): **7 lời gọi `manage_*` báo lỗi liên tiếp mà không có gợi ý sửa**.
  - `c3-water-die` (Frog trượt): giới hạn suy luận model (không nhận ra hàm `Die()` bị xóa; A1 cũng trượt y hệt).
  - `a5-ground-tag` (Qwen trượt): mới sửa `1/12` object rồi bị gợi ý sai của `F4` kéo lạc hướng.
- **1 task giữ riêng trượt cả `0/4` (`rr-ho-a2-smooth-pfb`):** `m_RunSmoothTime` bị đổi từ `5` thành `60` trong `RedRunner.prefab`. Khác với `rr-ho-a3-smooth-ovr`, ở đây không có ghi đè trong scene để tạo chênh lệch giữa các tầng. `F4` trỏ vào `EmitRunParticle` (đã kiểm). Câu "model không tự suy ra được giá trị đúng" là **giả thuyết**: chưa đọc kỹ trajectory của task này, và chưa kiểm ghi chú giá trị có bật hay không.

### 3.4. Tổng hợp 5 Nguyên nhân gốc trên 19 Episode A2 trượt (kèm lỗ hổng `64/68` của `tool_repair`)

1. **`F4` dẫn sai hoặc bỏ sót (`16/30` task ngoài top-5; `4/6` task cùng trượt):** Xếp lên đầu các "bất thường giả" vốn bình thường trong project sạch (như `6 BoxCollider2D` ở `GrassMid`, khoảng `10/10`, `m_Enabled: 0`) và bỏ qua tên object/block mà chính thông báo test trượt đã nêu.
2. **Harness giữ lại thông tin vốn tính được (không lộ đáp án):** Stack frame đầu tiên của exception; đổi GUID → đường dẫn file; bảng Layer/Tag trong `ProjectSettings/TagManager.asset`; ánh xạ object → file prefab chứa nó (riêng 6 episode của 3 task `cc-ground-layer`, `m-list-saw`, `m-start-water-coin` đã phí ~19 bước đi tìm trong scene những object chỉ nằm trong prefab).
3. **Lỗ hổng lớn của `tool_repair` (`64/68` lần `manage_*` báo lỗi không có gợi ý!):**
   - Trong `A2`, Qwen có `47/49` và FrogNano có `17/19` lần lỗi `manage_*` không nhận được gợi ý sửa nào (dù `tool_repair` vẫn bật 21 lần ở mẫu khác).
   - **Nguyên nhân trong code:** `tool_repair` hiện chỉ bắt 2 mẫu `"No prefab asset found"` và `"SerializedProperty not found"`, bỏ lọt hoàn toàn 2 loại lỗi phổ biến nhất kỳ thi:
     - **`"Failed to convert value for serialized field"` (~22 lần):** model truyền tham chiếu object sai định dạng.
     - **`"Target GameObject not found by_path/by_name"` (~15–23 lần, chiếm 23/25 lần gọi `manage_components` của Qwen A2!):** model dùng tool chỉnh Scene để cố sửa object nằm trong Prefab (`Middle_14/Coin/Chest Big (2)`, `Middle/Enemy/Spike Up`, …).
4. **Không tự kiểm chứng sau khi sửa:**
   - Số lần agent tự gọi `run_tests` (trung vị, chưa tính pretest) giảm nhẹ: Qwen `2,5 → 1`, Frog `2 → 1`. Cộng cả pretest thì tổng số kết quả test gần ngang A1.
   - Frog A2 có `5/30` episode không tự chạy test lần nào.
   - Ghi chú nhắc chạy test bật 40 lần trong A2, và bị bỏ qua ở cả 4 lần bật trong các ca đã đọc kỹ.
   - Hai lời giải kèm regression (`✔ʳ`) và ca 51 regression ở `a4-generation-list` đều do **model không chạy lại test sau khi sửa**. Ở ca 51 regression, ghi chú nhắc test **không bật lần nào**: agent chỉ sửa ít và chạy test đúng 1 lần. Vì vậy không thể nói việc bỏ qua lời nhắc "gây ra" các regression này. Đây là lý do đề xuất P5: harness tự chạy test và so sánh kết quả trước và sau khi sửa.
5. **Giới hạn kiến thức Unity của model 4B & Hệ quả hết 50 bước:** Hàm gọi ngầm qua `AnimationEvent`/`UnityEvent`, cấu trúc tham chiếu YAML. Cả `19/19` ca A2 trượt đều kết thúc ở `max_turns = 50`, nhưng **hết 50 bước là hậu quả của 4 nguyên nhân trên, không phải nguyên nhân độc lập**.

---

## 4. Lộ trình Cải tiến Tiếp theo & Kỷ luật Nghiên cứu

> **Kỷ luật chống rò rỉ dữ liệu (bắt buộc giữ nguyên trước hội đồng):**
> - Tập 30 task `test` hiện tại **đã được đọc log lỗi**, nên **không được dùng lại làm tập chấm điểm cho các bản sửa `P1–P7`**. Mọi cải tiến dưới đây phải phát triển trên `dev` và đánh giá trên một **bộ task giữ riêng mới** (hoặc trình bày thành chương *Error Analysis & Future Work* cho báo cáo nộp hạn 17/12).
> - **Tuyệt đối không so sánh bất thường của `F4` với project sạch** (vì project sạch chính là lời giải → lộ đáp án); chỉ được so sánh giữa các **object anh em cùng loại trong chính workspace của task**.

### 4.1. Việc làm NGAY cho Báo cáo hạn 17/12 (trên đúng harness đã đóng băng `1735579`)
1. **Nếu còn khoảng 2–2,5 giờ chạy PC:** chạy thêm **`FrogNano A0`** (30 task, 1 seed) để bảng `A0 → A1 → A2` cân đối giữa hai model. Qwen A0 thực tế mất 1 giờ 38 phút; FrogNano chậm hơn khoảng 1,3 lần. `run-exam.sh` hiện chỉ chạy A0 cho Qwen, nên phải sửa script (khi nó không đang chạy) để cho FrogNano chạy A0, rồi chạy với `PAUSE_C=80`.
2. **Nếu còn khoảng 15–17 giờ chạy PC** (chỉ dùng PC, theo quyết định của chủ dự án): chạy **seed thứ 2**, hoặc ≥3 seed chỉ cho các task mà A1 và A2 cho kết quả khác nhau. Mục đích là tách phần may (khoảng `5/13` ca) và kiểm lại p của lời giải sạch (hiện `0,057`). Cách chạy:
   - Dùng harness có bản sửa bộ chấm (`5e11273`). Lớp agent không đổi so với `1735579`.
   - **Không** đổi `seeds_per_task` từ 1 lên 2 trên các thư mục kết quả cũ, vì `run_matrix` sẽ từ chối do kế hoạch chạy đã ghi không khớp.
   - Thay vào đó, chạy vào thư mục mới với `seed: 43` và `seeds_per_task: 1`. Như vậy là một seed mới hoàn toàn.
3. **Hoàn thiện báo cáo theo chuẩn bài NLP:** dùng trực tiếp số liệu ở mục 1–3, kèm 3 ví dụ trajectory *trước/sau* có số bước cụ thể, lấy từ `docs/reports/exam-2026-12-14/analysis/`. Ví dụ: `a5-chest-event`, `a1-spike-collider`, và `a1-coin-extra-collider` hoặc `cc-ground-layer`.

### 4.2. Danh sách Cải tiến `v4` (`P1–P8`, vẫn giữ đúng 7 tool Unity cố định)

| Ưu tiên | Cải tiến | Cách làm cụ thể | Nhắm vào (trong kỳ thi) | Độ tin cậy |
|---|---|---|---|---|
| **P1** | **Sửa thứ hạng `F4` (không lộ đáp án)** | Hạ hạng các "bất thường giả" xuất hiện đồng loạt ở nhiều object anh em cùng loại trong chính workspace (ví dụ 6 `GrassMid` đều có 2 collider); nâng hạng thực thể/block được nêu đích danh trong thông báo test trượt (`object/block → file:line`). | `a4-water-trigger`, `a1-groundcheck-ref`, `cc-ground-layer`, `c4-chest-ignore`, `a5-ground-tag` | **Cao** |
| **P2** | **Mở rộng `tool_repair` cho 2 lỗi thật** | Vá mẫu `"Failed to convert value for serialized field"` (chỉ rõ cú pháp `{fileID, guid}` / asset path + ứng viên) và `"Target GameObject not found"` (báo rõ object nằm trong Prefab nào và hướng dẫn chuyển sang `manage_prefabs` / `Edit`). | `m-chest-water`, `m-start-water-coin`, `m-list-saw` (~37–64 lỗi tool) | **Cao** |
| **P3** | **Exception → First Project Frame** | Trích frame đầu tiên thuộc project trong stack trace của `Unhandled log message`, kèm danh sách các trường serialized đang `null` / `fileID: 0` của component đó. | `a1-groundcheck-ref` và mọi lỗi `NullReferenceException` | **Trung bình–cao** |
| **P4** | **Đưa thông tin tính được ra bề mặt** | Tự đổi GUID → đường dẫn file trong mọi quan sát; cấp bảng tên Layer/Tag từ `ProjectSettings/TagManager.asset` và đối chiếu chuỗi trong `LayerMask.GetMask` / `CompareTag`. | `cc-ground-layer`, `a4-generation-list`, `m-list-saw` | **Trung bình–cao** |
| **P5** | **Tự kiểm chứng & Regression Diff** | Khi agent sửa xong mà chưa chạy test (hoặc trước khi kết thúc), harness tự chạy test hiển thị (có giới hạn số lần để khống chế 25–60s/lần) và in rõ diff: *"Test X vừa mới trượt sau bản sửa Y"*. | `a4-chest-trigger`, `a4-generation-list` (51 reg), `a5-ground-tag`, `a1-coin-extra-collider` | **Trung bình** |
| **P6** | **Phát hiện bế tắc cấp hành động** | Khi cùng một lời gọi lỗi lặp ≥ 3 lần, hoặc N bước không sửa gì: chèn ghi chú kèm các ứng viên chưa xem. | `c3-reset-event`, `c3-water-die`, `m-list-saw` | **Trung bình** |
| **P7** | **Ghi chú hàm gọi ngầm** | Khi model sửa hàm được `AnimationEvent` hoặc `UnityEvent` gọi, nêu rõ asset nào đang gọi hàm đó. | `a4-chest-trigger`, `a5-chest-event` | **Trung bình** |
| **P8** | **Thực nghiệm xác nhận & Sửa báo cáo run** | Chạy ≥ 3 seed + ablation (`A1 + pretest`, `A1 + rescue`); gán nhãn độ khó theo tỷ lệ giải thực; báo cáo cả `loop_control.commits` lẫn episode bị cắt. *(Ước tính lạc quan: `P1 + P2 + P4 + P6` nhắm trúng 9/10 task Qwen trượt, có thể đẩy `A2` lên ~24/30 trên bộ giữ riêng mới.)* | Độ tin cậy thống kê toàn bộ luận điểm | — |
