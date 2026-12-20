# Vì sao harness trượt cổng 2, và nên khắc phục thế nào (2026-12-12)

Phân tích sâu 144 episode của loop pilot (F2, 12 task dev × 3 seed × 2 model × 2 nhánh `baseline`/`cap_p95`), viết như
một chương phân tích cho luận văn. Mọi con số dưới đây tính lại từ trajectory, không ước đoán. Chỗ nào là suy luận hoặc
cận trên thì ghi rõ.

- Script và số liệu: `C:\Users\dungbt06\unity-harness\phase0\runs\loop-pilot-dev\`
  - `deep_analysis.py` → `deep-analysis.json`: phân loại thất bại, phễu, thời gian, độ dài nghĩ, sức mạnh thống kê;
  - `extra_analysis.py` → `extra-analysis.json`: pass@k, câu trả lời sau lần dừng, lặp lại nguyên văn, ví dụ sửa sai;
  - `pilot_analysis.py` → `pilot-analysis.json`: phân tích theo cặp đã có.
- Kết quả theo quy tắc: `docs/reports/loop-pilot-result-2026-12-12.md`. Báo cáo này không đổi kết luận đó.
- **Đính chính sau phản biện ngày 2026-12-13:** xem `docs/reports/review-synthesis-2026-12-13.md`, mục 3 và 4.
  - Tập test không có lỗi override hay lỗi trong scene.
  - T2/R3 thuộc "adaptive recovery", mà PLAN đã loại khỏi phạm vi.
  - H1 cần một baseline asset không dùng đồ thị.
  - Con số "token giảm" đo sai.

## 0. Tóm tắt cho người duyệt

1. **Không phải lỗi hạ tầng, cũng không phải lỗi verifier.** 0 lỗi hạ tầng. Test nhìn thấy khớp hoàn toàn với test ẩn:
   58/58 episode giải được đều từng chạy test nhìn thấy ra toàn xanh, và 0/86 episode thất bại từng ra toàn xanh. Model
   thất bại vì **không tìm ra lời giải**, không phải vì không nhận ra lời giải.
2. **Khoanh vùng ở mức file không phải nút thắt.** 28–36/36 episode mỗi ô có chạm tới file lỗi, trung vị ở lượt 2–6. Nút
   thắt là biến chỗ đã tìm thấy thành một lần sửa đúng.
3. **Hai model hỏng theo hai kiểu ngược nhau.**
   - Spark nghĩ nhiều nhưng không dám sửa. Cả 36/36 episode đều tìm đúng file, nhưng chỉ 20/36 từng sửa file đó, và 14/36
     không sửa gì cả. Khi đã sửa đúng file thì 17/20 lần đạt.
   - Qwen sửa sớm nhưng sai chỗ hoặc sai giá trị. Lần sửa đầu ở khoảng lượt 12, 27–33% lời gọi Edit trượt chuỗi. Trên task
     asset, Qwen sửa nhầm tầng: sửa code hoặc prefab trong khi lỗi nằm ở override trong scene.
4. **Lỗi khó nhất của game là lỗi ở tầng override của Unity.** Họ A3 chỉ đạt 4/36 (11%), so với 56–61% ở lỗi code. Đây
   đúng là loại lỗi mà F4 (Runtime-to-Asset Mapping) nhắm tới. Phân tích này **ủng hộ** hướng A, không bác bỏ nó.
5. **Trượt cổng 2 vì hai lý do.**
   - Spark kẹt: model tự kẹt từ trước khi trần can thiệp, rồi cơ chế chốt khi tắt nghĩ của `cap_p95` giữ nguyên trạng thái
     kẹt đó. 231/236 câu trả lời sau lần dừng là lệnh dò hoặc đọc.
   - Thông lượng: Spark tốn quá nhiều token, Qwen tốn quá nhiều lượt. Riêng lượt 37–50 của Spark đã chiếm 36% thời gian
     agent mà không giải thêm được episode nào.
   - Định nghĩa "thất bại do harness" hiện tại bỏ sót loại "lượt nghĩ bị cắt", nên `baseline` trông tốt hơn thực tế.
6. **Với Spark, F0–F4 gần như không được "áp dụng".** F0–F4 chỉ khác nhau ở output của `run_tests`. Nhưng Spark chạy test
   trung vị 1 lần mỗi episode, lần đầu ở lượt 25–30, và 5–11/36 episode không chạy lần nào. Nếu chạy Step 11 bây giờ, với
   Spark nó sẽ đo gần như không gì cả.
7. **Sức mạnh thống kê có giới hạn.** MDE là hiệu nhỏ nhất phát hiện được, ở 80% power.
   - Theo từng model, 12 task × 3 seed (Step 11) cho MDE khoảng 23–27 điểm; 30 task × 3 seed (Step 12) khoảng 15–17 điểm.
   - Gộp các model như quy tắc của loop pilot thì tốt hơn nhiều: Step 12 gộp 4 model khoảng 8–9 điểm, chỉ task asset khoảng
     11–13 điểm.
   - Con số gộp dựa trên giả định tương tác task × điều kiện nhỏ, và hiệu cùng chiều ở các model.
8. **Hướng khắc phục, xếp theo lợi trên chi phí:**
   - **Sửa harness nền (loop pilot v2):** chạy test trước lượt 1; khi chốt vẫn cho nghĩ với ngân sách nhỏ; Edit chịu được
     khác khoảng trắng. Lời nhắc khi đứng yên chỉ thêm vào nếu phép sàng lọc ủng hộ. Trước khi chạy cả nhánh, sàng lọc bằng
     phát lại trạng thái kiểu G5.
   - **Thêm FrogNano-4B** làm model đối chứng post-training.
   - **Tách riêng các nhánh thử lại,** vì verifier hoàn hảo trên dev: "thử lại tới khi xanh" (T1) và "thử lần hai khi
     kẹt" (T2).
   - **Fine-tune theo một track riêng:** SFT LoRA trên trajectory xanh của task sinh mới. Base model chọn theo kết quả
     FrogNano-4B, và model fine-tune vào Step 12 như một model mới.
   - **Mở rộng bộ task test** nếu cần kết luận theo từng model.
9. **Bước 2 offline đã xong (mục 10):**
   - **Không tìm được can thiệp chống kẹt nào nằm trong 50 lượt.** Lời nhắc sớm không nhắm trúng ca kẹt. Khởi động lại thì
     chỉ an toàn từ lượt 35, nên được chuyển thành lần thử thứ hai khi kẹt (T2). T2 ước lượng Spark +2 đến +4/36, Qwen có
     dấu không ổn định.
   - Sau khi nhận phản ví dụ, 9 episode Spark kẹt vẫn đi tiếp trung vị 19 lượt không sửa gì. Chạy test sớm (R1) có thể
     không đủ, nên phát lại trạng thái (2b) là bước quyết định.
   - **F4, tính theo task (12 task dev):**
     - A3: top-1 trúng override ở 3/3 task, và không đổi sau khi agent đã sửa nhầm.
     - A2: top-1 trúng 1/3 task.
     - Code: kém F3 đúng một task (`c2-chest-range`), ở đó F4 trỏ nhầm vào field prefab.
     - Tập test không có họ A2 hay A3, nên kết quả này không dự báo H1/H2 ở Step 12.
   - Test nhìn thấy từ chối 41/41 near-miss và nhận 33/33 alt.

## 1. Dữ liệu và phương pháp

**Dữ liệu:** 144 episode trên Colab L4, code harness ở commit `d5bddb2`, edit feedback bật ở mọi ô. Mỗi trajectory có
đủ lời gọi tool, kết quả, độ dài nghĩ của từng request, thời gian, và kết quả chấm Unity.

**Cách đo:**
- **Chạm file lỗi:** có ít nhất một lời gọi tool (Read, Bash, Glob, Edit, manage_prefabs…) nêu tên file lỗi. Tên file lấy từ
  `expected.json`, gồm cả vị trí "cũng chấp nhận". Đây là **cận trên** của khoanh vùng: chạm `Play.unity` (60 737 dòng)
  chưa có nghĩa là đã tìm đúng object.
- **Sửa thành công:** Edit trả "Edited", Write trả "Wrote", `manage_components set_property`/`add`/`remove` không lỗi,
  `manage_prefabs modify_contents` không lỗi. Với Bash, nhận diện lệnh sửa bằng mẫu (`sed -i`, chuyển hướng vào `Assets/`…),
  nên con số là gần đúng.
- **Xanh:** một lần `run_tests` có số test đạt bằng tổng số test đã chạy.
- **Phân loại thất bại:** mỗi episode thất bại thuộc đúng một loại, xét theo thứ tự phễu:

| Mã | Loại |
|---|---|
| L1 | Lượt nghĩ bị cắt ở 8 192 token (`max_tokens_per_turn`) |
| L2 | Không bao giờ chạm file lỗi |
| L3 | Chạm file lỗi nhưng không bao giờ sửa nó (có thể đã sửa file khác, hoặc không sửa gì) |
| L4 | Đã sửa file lỗi, nhưng bản cuối không biên dịch |
| L5 | Đã sửa file lỗi, nhưng gây regression |
| L6 | Đã sửa file lỗi, nhưng sửa sai (test đích vẫn trượt) |

Mã L (loại thất bại) và R (hướng khắc phục, mục 6) đặt riêng, để không lẫn với điều kiện phản hồi F0–F4 và giả thuyết
H0–H3.

**Thống kê:**
- Khoảng tin cậy của tỷ lệ dùng Wilson 95%.
- pass@k dùng ước lượng không chệch `1 − C(n−c, k)/C(n, k)` theo từng task.
- Sức mạnh thống kê tính từ phương sai trong task (giữa các seed) đo được ở chính dữ liệu này (mục 5).

## 2. Game và bộ task

**RedRunner (Unity 2022.3, endless runner 2D):**
- 93 file C# (khoảng 70 ngoài thư viện SaveGameFree) và 104 prefab.
- Các file asset rất lớn: `Play.unity` 60 737 dòng, `Middle_6.prefab` 61 417 dòng, `RedRunner.prefab` 11 569 dòng.
- Visible test là 14 test PlayMode, mỗi test chạy một tính năng trên mọi block. Thông số thiết kế nằm ở
  `Assets/Tests/TestKit/Spec.cs`, agent đọc được.

**Kết quả theo họ lỗi (gộp 4 ô, mỗi họ 36 episode):**

| Họ | Lỗi nằm ở đâu | Task | Đạt |
|---|---|---|---|
| C1 | Logic code | air-jump 10/12, no-jump 10/12, spike-normal 2/12 | 22/36 (61%) |
| C2 | Hằng số hoặc biểu thức trong code | chest-range 6/12, fall-threshold 6/12, generate-range 8/12 | 20/36 (56%) |
| A2 | Giá trị field trong prefab hoặc scene | chest-narrow 7/12, generate-range 3/12, jump-prefab 2/12 | 12/36 (33%) |
| A3 | Override của PrefabInstance trong scene | jump-override 3/12, max-override 0/12, run-override 1/12 | 4/36 (11%) |

Có 11/12 task được giải ít nhất một lần. Riêng `a3-max-override` chưa ai giải được.

### 2.1 Bốn cái bẫy riêng của Unity, có bằng chứng trong log

**(a) Giá trị hiệu lực có ba tầng.** Giá trị một field lúc chạy lấy theo thứ tự: giá trị khởi tạo trong C#, rồi giá trị
serialize trong prefab, rồi override `m_Modifications` của PrefabInstance trong scene. Tầng trên cùng thắng. Model hay sửa
sai tầng:
- `a3-max-override` (lỗi là override `m_MaxRunSpeed: 4.5` trong `Play.unity`): 7 episode thất bại đã sửa thành công
  `RedCharacter.cs`, và không episode nào sửa override.
- `a3-jump-override`: 4 episode thất bại sửa `RedRunner.prefab`. Prefab đã đúng (12), override trong scene mới sai.
- `c2-chest-range` (lỗi là `Random.Range(min, max + 1)` trong code): Qwen đổi giá trị khởi tạo
  `m_MinimumCoins = 5 → 4` và `m_MaximumCoins = 10 → 5` trong C#. Prefab đã serialize 4 và 6, nên bản sửa này không có
  tác dụng.
- `a2-chest-narrow`: rương nằm trong block `Middle_6.prefab` (block giữ bản sao, không phải nested prefab). Model sửa
  `Chest.prefab`, `Chest Big.prefab` và `Chest.cs`.

Cả bốn trường hợp cùng một gốc: **chỗ giá trị có hiệu lực không phải là chỗ định nghĩa hiển nhiên của nó.**

**(b) Sửa định lượng.**
- Ở `a2-jump-prefab`, lỗi đổi `m_JumpStrength` từ 12 xuống 8. `Spec.cs` yêu cầu độ cao nhảy nằm trong [4,2; 5,4]; đo được
  4,77 khi giá trị là 12.
- Theo vật lý ném lên, độ cao h = v²/(2·g·gravityScale). Lý thuyết cho 12²/(2 · 9,81 · 1,5) = 4,89, khớp với 4,77 đo được.
- Vì vậy khoảng hợp lệ là v ∈ [12·√(4,2/4,77); 12·√(5,4/4,77)] = **[11,26; 12,77]**.
- Model lại dò mò:
  - `m_JumpStrength`: 10, 4, 5, 3,8. Hai giá trị cuối còn đi ngược chiều.
  - `gravityScale`: 15, 6,71, 1,5, 1,1, 2,1, 1,68. Việc này gây regression: nhân vật "không đứng yên trên block Start".
- Phản ví dụ F2 cho sẵn "mong đợi so với thực tế" bằng số. Ví dụ ở `a3-jump-override`: đo được 1,596 trong khi mong đợi
  4,2–5,4. Nhưng model không dùng con số đó để suy ra tỷ lệ cần sửa. Chỉ 2/12 episode của `a2-jump-prefab` đạt.

**(c) Ngữ nghĩa API và quy ước vật lý.**
- `Random.Range(int, int)` không lấy cận trên (chest-narrow, chest-range).
- Dấu của pháp tuyến va chạm (spike-normal): 2/12 đạt.

**(d) File YAML lớn và khoảng trắng.**
- Edit của Qwen trượt 27–33% số lần. Theo thông báo lỗi, 72/81 lần trượt của Qwen và 4/7 của Spark (tổng 76/88 = 86%)
  là vì `old_string` chỉ khác file ở tab hoặc khoảng trắng. Số còn lại là khớp nhiều chỗ, hoặc không tìm thấy.
- 17–22% lời gọi đọc hoặc tìm kiếm đi vào `Assets/Tests` hoặc `TESTABILITY.md`. Đọc spec là có ích vì nó cho con số,
  nhưng tốn lượt.

## 3. Phân tích hai model

Số chính là của nhánh `cap_p95`; số trong ngoặc là của `baseline`.

| Chỉ số | Qwen3.5-4B | Spark-X2.6-4B |
|---|---|---|
| Đạt | 15/36 (18) | 17/36 (8) |
| Chạm file lỗi; lượt trung vị | 28/36 (30); lượt 2 | **36/36** (36); lượt 6,5 |
| Từng sửa file lỗi | 23/36 (23) | **20/36** (9) |
| Không sửa gì cả | 0 (2) | **14** (27) |
| Lượt sửa đầu tiên, episode đạt / trượt | 9 / 16 | 23 / **39** |
| Lượt chạy test đầu tiên, đạt / trượt | 12 / 10 | 25 / 29,5 |
| Đúng khi đã sửa file lỗi | 15/23 = 65% | **17/20 = 85%** |
| Edit trượt chuỗi | 27% (33%) | 14% (25%) |
| Tỷ lệ gọi tool Unity (trung vị mỗi episode) | 30% | 10% |
| Bash trong tổng lời gọi | 11% | **64%** |
| Lời gọi lặp nguyên văn, episode hết lượt | 17% (18%) | 2% (3%) |
| Câu trả lời sau lần dừng: dò, đọc / test / sửa | 58 / 24 / 24 | **231 / 4 / 1** |
| Độ dài nghĩ trung vị, ký tự (`baseline`, lượt 1–10 → 41–50) | 212 → 148 | **129 → 9 652** |
| Tổng nghĩ mỗi episode, đạt / trượt (ký tự) | 10,9k / 46,7k | 73k / 214k |
| Thời gian LLM trong thời gian agent | 74% | 94% |

### 3.1 Spark-X2.6-4B: tìm đúng nhưng không dám quyết

- **Khoanh vùng gần như hoàn hảo, nhưng không chuyển thành hành động.** Spark tìm đúng file ở 36/36 episode và thường
  đọc đúng spec. Trong 13 episode `cap_p95` hết lượt mà không sửa gì, trung vị lượt chạm file lỗi là 13. Lần dừng đầu
  tiên của trần rơi vào khoảng lượt 36. Như vậy **Spark đã kẹt khoảng 20 lượt trước khi trần can thiệp**. Trần không gây
  ra kẹt, nhưng cũng không gỡ được.
- **Lượt nghĩ tăng theo ngữ cảnh.** Ở `baseline`, độ dài nghĩ trung vị theo từng khoảng 10 lượt là 129 → 1 349 → 3 868 →
  3 689 → 9 652 ký tự, tăng khoảng 75 lần. Qwen gần như phẳng (148–212).
  - Số liệu theo lượt có hiệu ứng chọn lọc: episode còn sống tới lượt 41–50 thường là episode khó.
  - Bằng chứng nhân quả lấy từ G5 (phát lại cùng trạng thái, cùng seed): che các observation cũ làm lượt nghĩ của Spark giảm
    từ 7 498 xuống 501 ký tự (−93%).
  - Cái giá là đọc lại ở 52% trạng thái, và tỷ lệ chạm chỗ lỗi giảm từ 0,42 xuống 0,29.
  - Kết luận: **ngữ cảnh dài làm Spark nghĩ dài**. Nếu bỏ thông tin đi thì nó lại đọc lại.
- **Tổng chi phí tăng nhanh hơn tuyến tính.** Gọi r(t) là số ký tự nghĩ ở lượt t, C(t) là độ dài ngữ cảnh. Nếu
  r(t) ≈ a + b·C(t) và C(t) tăng gần tuyến tính theo t, thì tổng nghĩ trong T lượt là R(T) ≈ aT + b·c₁·T²/2, tức bậc hai
  theo T. Điều này khớp với thời gian thực: Spark tốn 1 249 s mỗi episode, trong đó LLM chiếm 94%.
- **Khi tắt nghĩ, Spark mặc định đi dò.** Sau lần dừng, câu trả lời không nghĩ là dò hoặc đọc 231/236 lần, chỉ 1 lần sửa.
  Với Qwen tỷ lệ là 58/24/24. Chốt khi tắt nghĩ vì vậy hợp với Qwen hơn hẳn Spark.
- **Không lặp theo nghĩa thông thường.** Chỉ 2–3% lời gọi lặp nguyên văn. Mỗi lệnh dò đều mới, nhưng không lệnh nào dẫn
  tới quyết định. Bộ phát hiện vòng lặp kiểu "trùng lệnh" (như `detect_loops`, hay StuckDetector của OpenHands) sẽ không
  bắt được kiểu kẹt này. Cần phát hiện theo tiến độ: bao nhiêu lượt không có thay đổi nào với project.
- **Đây đúng là kiểu "Analysis Paralysis"** trong phân loại overthinking của Cuadron et al. (2025): agent suy luận và thu
  thập thông tin mãi mà không hành động. Trong công trình đó, chỉ số overthinking càng cao thì tỷ lệ giải càng thấp.
- **Thích Bash hơn tool có kiểu.** 64% lời gọi là Bash (grep, cat, find); tool Unity chỉ 10%. Spark đọc YAML bằng grep
  thay vì `manage_prefabs`. Đây là suy luận: phân phối post-training của Spark có lẽ là agent dùng shell chung.

### 3.2 Qwen3.5-4B: hành động sớm nhưng nông

- **Nghĩ ngắn và đều, hành động sớm:** sửa lần đầu ở khoảng lượt 12, chạy test ở lượt 10–12. Qwen dùng tool Unity nhiều
  (`manage_prefabs` 186–194 lần, `find_gameobjects` 76–99 lần).
- **Không chính xác:**
  - Chỉ 65–78% lần sửa đúng file là đạt.
  - Edit trượt 27–33%.
  - Có 5–6 episode mỗi nhánh sửa nhầm tầng hoặc nhầm file (mục 2.1a).
  - Qwen `cap_p95` có 6 episode không bao giờ chạm file lỗi, đều ở các task mà giá trị nằm trong scene hoặc trong block.
- **Lặp theo kiểu thử-sai:** 17–18% lời gọi trong episode hết lượt là lặp nguyên văn. Ví dụ ở jump-prefab là chu kỳ đổi
  `gravityScale` → chạy test → đổi lại.
- **Vẫn tiến bộ ở lượt muộn:** có 4 lần xanh ở lượt 42–43 (`baseline`). Với Qwen, cắt bớt lượt sẽ mất lời giải. Với Spark
  thì không: không có lần xanh nào sau lượt 36.

### 3.3 Điểm chung

- **Verifier hoàn hảo trên dev:** xanh khi và chỉ khi đạt, ở cả 144/144 episode.
  - Cận trên Wilson 95% của tỷ lệ "xanh nhưng test ẩn trượt" là 6,2% (0/58).
  - Cận trên của "đạt mà chưa từng xanh" là 4,3% (0/86).
  - Khi đã xanh, model dừng nhanh (trung vị 1–3,5 lượt).
  - Chỉ có 1 ca dừng sớm khi chưa xong. Spark `c1-no-jump` seed 2 (`cap_p95`) kết thúc ở lượt 19 bằng một câu trả lời
    rỗng: chưa sửa gì và chưa từng xanh. Trong Leaf, một lượt không gọi tool là kết thúc episode.
- **pass@k cao hơn nhiều so với pass@1:**

| | k = 1 | k = 2 | k = 3 | k = 6 |
|---|---|---|---|---|
| Qwen `baseline` / `cap_p95` (n = 3) | 0,50 / 0,42 | 0,69 / 0,58 | 0,83 / 0,67 | – |
| Spark `baseline` / `cap_p95` (n = 3) | 0,22 / 0,47 | 0,39 / 0,61 | 0,50 / 0,67 | – |
| Qwen, gộp hai nhánh (n = 6) | 0,46 | 0,63 | 0,75 | 0,92 |
| Spark, gộp hai nhánh (n = 6) | 0,35 | 0,51 | 0,59 | 0,67 |

  Năng lực đã có sẵn trong phân phối của model. Thứ thiếu là **độ tin cậy** của một lần chạy.

## 4. Vì sao trượt cổng 2

### 4.1 Phễu

Xác suất đạt tách được thành P(đạt) = P(chạm file) × P(sửa file lỗi | chạm) × P(đúng | đã sửa):

| Ô | P(chạm file) | P(sửa \| chạm) | P(đúng \| sửa) | P(đạt) |
|---|---|---|---|---|
| Qwen `baseline` | 30/36 = 0,83 | 23/30 = 0,77 | 18/23 = 0,78 | 0,50 |
| Qwen `cap_p95` | 28/36 = 0,78 | 23/28 = 0,82 | 15/23 = 0,65 | 0,42 |
| Spark `baseline` | 36/36 = 1,00 | 9/36 = **0,25** | 8/9 = 0,89 | 0,22 |
| Spark `cap_p95` | 36/36 = 1,00 | 20/36 = **0,56** | 17/20 = 0,85 | 0,47 |

- **Kiểm giả định:** cả 58 episode đạt đều đã sửa file lỗi, nên tách P(đúng | sửa) như trên là hợp lệ.
- **Spark:** chặng yếu là "dám sửa" (0,25 → 0,56). Hai chặng còn lại đã cao.
- **Qwen:** ba chặng đều quanh 0,8. Chặng yếu nhất là độ đúng của bản sửa.

### 4.2 Phân loại thất bại

| Loại | Qwen `baseline` | Qwen `cap_p95` | Spark `baseline` | Spark `cap_p95` |
|---|---|---|---|---|
| L1: lượt nghĩ bị cắt | 8 | 2 | **26** | 0 |
| L2: không chạm file lỗi | 1 | 6 | 0 | 0 |
| L3: chạm file lỗi, chỉ sửa chỗ khác | 5 | 6 | 0 | 2 |
| L3: chạm file lỗi, không sửa gì | 0 | 0 | 1 | **14** |
| L4: sửa file lỗi, không biên dịch | 0 | 0 | 1 | 0 |
| L5: sửa file lỗi, gây regression | 1 | 2 | 0 | 1 |
| L6: sửa file lỗi, sửa sai | 3 | 5 | 0 | 2 |
| Tổng số thất bại | 18 | 21 | 28 | 19 |

### 4.3 Tiêu chí "thất bại do harness ≤ 30%"

- **Đo theo định nghĩa hiện tại** ("lặp vòng": hết lượt mà 10 lượt cuối không sửa gì): Spark `cap_p95` 16/19 = 84%, Qwen
  `cap_p95` 7/21 = 33%.
- **Định nghĩa có lỗ hổng:** lượt nghĩ bị cắt cũng là thất bại do harness (harness đặt trần 8 192 token), nhưng không được
  tính. Nếu tính vào:
  - Spark `baseline`: (26 + 2)/28 = 100%;
  - Qwen `baseline`: (8 + 3)/18 = 61%.

  Như vậy `cap_p95` không tạo ra thất bại do harness. Nó chuyển loại "bị cắt" thành loại "lặp vòng", và giải được thêm một
  phần (Spark +9 episode).
- **Nguyên nhân của phần còn lại:**
  - Spark tự kẹt từ trước (mục 3.1).
  - Lượt chốt tắt nghĩ của `cap_p95` không gỡ được kẹt (231/236 lần là dò).

  Vì vậy phải sửa harness nền trước khi so F0–F4. Đúng như cổng quy định: nếu phần lớn thất bại là do harness, phép so
  F0–F4 sẽ đo harness chứ không đo dạng phản hồi.

### 4.4 Tiêu chí thông lượng ≤ 300 s

- **Qwen `cap_p95`: 424 s mỗi episode.**
  - Thời gian agent trung vị 427 s, trong đó LLM chiếm 74%.
  - Chấm điểm khoảng 60–73 s.
  - Phần cố định (setup, khởi động Editor, chấm) có trung vị 109–124 s mỗi episode, kể cả khi agent không làm gì.
- **Spark `cap_p95`: 1 249 s mỗi episode.**
  - LLM chiếm 94%.
  - Không có lần xanh nào sau lượt 36. Thời gian LLM ở lượt 37–50 của 18 episode hết lượt là **4,6 giờ, tức 36% tổng
    thời gian agent của ô** (12,9 giờ). Tỷ lệ cao như vậy vì lượt muộn là lượt nghĩ dài nhất. Đây là phần bỏ đi hoàn
    toàn.
- **Ngưỡng 300 s suy ra từ 150 giờ PC cho 1 800 episode.** Chủ dự án đã bỏ ràng buộc ngân sách, nên ngưỡng phải được sửa
  chính thức, ghi vào `docs/go-no-go-proposal.md`.

### 4.5 Kiểm tra "liều": agent có nhận được phản hồi F không

Cổng 2 không có tiêu chí này, nhưng nó quyết định Step 11 có đo được gì không.
- F0–F4 chỉ khác nhau ở output của `run_tests`. Agent chỉ "nhận liều" khi gọi `run_tests`.
- **Qwen:** trung vị 3 lần chạy test mỗi episode, lần đầu ở lượt 10–12.
- **Spark:** trung vị 1 lần mỗi episode, lần đầu ở lượt 25–30. 5/36 (`cap_p95`) và 11/36 (`baseline`) episode không chạy
  lần nào.
- **Hệ quả:** nếu chạy Step 11 với harness hiện tại, các điều kiện F của Spark gần như không được áp dụng. Kết quả "F không
  khác nhau" khi đó sẽ không nói gì về dạng phản hồi. Vì vậy:
  - nên đưa "số lần chạy test mỗi episode" và "lượt chạy test đầu tiên" vào báo cáo Step 11 làm manipulation check;
  - đây là lý do chính cho R1 (chạy test trước lượt 1, mục 6).

## 5. Sức mạnh thống kê: Step 11 và Step 12 phát hiện được hiệu bao lớn

**Cách tính:**
- Với kết quả nhị phân, so ghép cặp theo task giữa hai điều kiện, mỗi điều kiện có N = (số task × số seed) episode.
- Phương sai trong task giữa các seed: σ²_w = trung bình theo task của p̂(1 − p̂)·k/(k − 1). Đo được 0,14–0,19 ở 4 ô,
  trung bình 0,167.
- Độ lệch chuẩn của hiệu theo task giữa hai nhánh đo được 0,29–0,32. Phần lớn con số này đến từ nhiễu giữa các seed, nên
  tương tác task × điều kiện là nhỏ.
- Từ đó SE(hiệu) ≈ √(2σ²_w/N) và MDE ở 80% power, α = 0,05 hai phía, là MDE ≈ 2,8·SE.

| Thiết kế | N mỗi điều kiện | MDE |
|---|---|---|
| Step 11, một model: 12 task dev × 3 seed | 36 | ≈ 23–27 điểm |
| Step 11, gộp 2 model / 3 model | 72 / 108 | ≈ 19 / 16 điểm |
| Step 12, một model: 30 task test × 3 seed | 90 | ≈ 15–17 điểm |
| Step 12, gộp 4 model | 360 | ≈ 8–9 điểm |
| H1/H2 trên task asset của tập test (khoảng 14–18 task), một model | 42–54 | ≈ 22–25 điểm |
| H1/H2 trên task asset, gộp 4 model | 168–216 | ≈ 11–13 điểm |
| 60 task × 3 seed, một model | 180 | ≈ 12 điểm |

**Hai giả định của con số gộp:**
- Hiệu của F cùng chiều ở các model. H3 chỉ nói độ lớn khác nhau, không nói ngược chiều.
- Tương tác task × điều kiện nhỏ. Nếu tương tác lớn, bootstrap theo task bị chặn bởi số task (30), dù có bao nhiêu model và
  seed.

Số đo ở đây là từ phép so `cap_p95` với `baseline`, chưa phải từ phép so giữa các điều kiện F. Nên tính lại sau Step 11.

**Hệ quả:**
- **Step 11 là cổng khả thi.** Theo từng model, nó chỉ thấy hiệu từ khoảng 25 điểm; gộp model thì từ khoảng 16–19 điểm.
- **Step 12 với 30 task đủ cho kết luận gộp:** khoảng 8–9 điểm chung, 11–13 điểm trên task asset (H1/H2).
  - Trên dev có cơ sở để mong hiệu trên task asset lớn: A3 hiện 11%, và F4 trỏ thẳng vào override (offline `fine_hit@1`
    66,7% so với 0% của F3).
  - Nhưng tập test không có họ A2 hay A3: các họ asset ở đó là A1, A4, A5 và M. Nên đây không phải dự báo cho Step 12.
- **Chỉ cần mở rộng tập test** (lên 60–90 task bằng `scripts/redrunner_tasks.py`) nếu muốn kết luận theo từng model, hoặc
  nếu Step 11 cho thấy tương tác task × điều kiện lớn.
- **Thêm task tốt hơn thêm seed.** Khi tương tác nhỏ, hai cách cho cùng một SE, nhưng thêm task cho giá trị ngoại suy tốt
  hơn.

## 6. Các hướng khắc phục

Mỗi hướng ghi: bằng chứng → cơ chế → can thiệp → kỳ vọng (cận trên lấy từ dữ liệu, không phải dự báo) → chi phí → rủi ro
với thiết kế F0–F4.

### Nhóm R: harness nền (loop pilot v2), giống nhau ở F0–F4

**R1. Chạy test nhìn thấy trước lượt 1.**
- **Bằng chứng:**
  - Spark chạy test lần đầu ở lượt 25 (đạt) và 29,5 (trượt); 5–11 episode Spark không chạy test lần nào.
  - Qwen chạy test lần đầu ở lượt 10–12.
  - Ví dụ Spark `a3-jump-override` seed 2 (`cap_p95`): đọc code, prefab, scene và test kit suốt 40 lượt, rồi mới chạy
    test lần đầu ở lượt 41/50 ("let me step back and just run the tests"). Ở lượt 46, nó đã nhận ra nhân vật là một
    PrefabInstance trong scene, nhưng hết lượt trước khi sửa.
- **Cơ chế:** model nhận phản ví dụ ngay từ đầu, thay vì tự dựng giả thuyết qua 20–40 lượt đọc. Đây là bước "tái hiện lỗi
  trước" mà các pipeline sửa lỗi thường bắt đầu bằng.
- **Can thiệp:** harness gọi `run_tests` một lần trước lượt 1 và đặt kết quả vào tin nhắn đầu. Kết quả được định dạng theo
  đúng điều kiện F (F0 chỉ có PASS/FAIL, F2 có phản ví dụ…), nên không làm lẫn F0–F4.
- **Chi phí:** thêm một lần chạy test mỗi episode (ước lượng 30–60 s, chưa đo).
- **Rủi ro:** thấp. Nó làm tăng lượng phản hồi agent nhận được, như nhau ở mọi F.

**R2. Khi chốt, vẫn cho nghĩ với ngân sách nhỏ, kèm lời nhắc quyết định.**
- **Bằng chứng:** câu trả lời tắt nghĩ của Spark là dò hoặc đọc ở 231/236 lần.
- **Can thiệp:** khi bị dừng, hỏi lại với nghĩ vẫn bật, ngân sách khoảng 1–2k ký tự, kèm một dòng trung tính kiểu "Hãy quyết
  định: sửa ở chỗ bạn tin là gây lỗi, hoặc chạy test". Ngân sách có thể đặt riêng theo model, như trần P95 hiện nay.
- **Rủi ro:** lời nhắc phải giống hệt nhau ở mọi F, và không được chứa thông tin khoanh vùng.

**R3. Phát hiện đứng yên theo tiến độ, rồi khởi động lại với ghi chú bàn giao.**
- **Bằng chứng:**
  - Kẹt của Spark không lặp nguyên văn (chỉ 2–3%).
  - Ngữ cảnh dài làm Spark nghĩ dài (G5: che bớt thì −93%).
  - Nhưng che thông tin thì Spark đọc lại (52%).
- **Ý ban đầu:**
  - Khi K lượt liên tiếp không có thay đổi nào với project, chèn lời nhắc của R2.
  - Nếu thêm K lượt nữa vẫn không đổi, khởi động lại. Model viết một ghi chú bàn giao ngắn (file đã xem, giá trị đã thấy,
    giả thuyết), rồi harness mở một ngữ cảnh mới gồm đề bài, kết quả test và ghi chú đó.
- **Hiệu chỉnh offline (mục 10.1) cho thấy ý này không dùng được như dự định.** Không tìm được can thiệp chống kẹt nào nằm
  gọn trong ngân sách 50 lượt.
  - Lời nhắc sớm không nhắm trúng được ca kẹt, vì episode Spark sẽ giải cũng chậm sửa.
  - Khởi động lại chỉ an toàn từ khoảng lượt 35, và khi đó không còn đủ lượt.
- **Thay đổi đề xuất:**
  - Phần lời nhắc chỉ giữ lại nếu bước 2b (phát lại trạng thái) cho thấy nó đổi được hành động kế tiếp.
  - Phần khởi động lại chuyển sang nhóm T, thành **T2** (lần thử thứ hai, chỉ khi kẹt), vì lợi ích của nó thực chất là lợi
    ích của một lần thử thêm.
  - R3 vì vậy **không vào `v2`**.
- **Lưu ý:** Leaf-Unity đã báo "[N turns left]" ở mỗi lượt (giống Budget Tracker). Phần mới của lời nhắc là cho model biết "đã
  K lượt không thay đổi gì", không phải số lượt còn lại.
- **Đối chiếu:** một phiên khác cũng đang hiệu chỉnh `LoopDetector` và trigger "fixation" ở
  `phase0\runs\rescue-calibration-2026-12-11`. Hai kết quả nên được so với nhau.

**R4. Giới hạn lượt: để sau v2.**
- **Bằng chứng:**
  - Spark: 0/17 lần xanh sau lượt 36. P(đạt sau lượt 40 | chưa đạt ở lượt 40) = 0.
  - Qwen: P(đạt sau lượt 40 | chưa đạt ở lượt 40) = 0,13–0,18, nên không cắt lượt của Qwen.
  - Khởi động lại trong cùng 50 lượt không có lợi. Mô phỏng theo task, với điểm khởi động lại ở lượt 25–40:
    - Qwen: 0,34–0,41, so với 0,42–0,50 khi chạy một lần.
    - Spark `cap_p95`: 0,29–0,47, so với 0,47.
  - Lợi thật nằm ở lần thử thêm ngoài 50 lượt (pass@2, mục T1). Với Spark, lượt 37–50 chiếm 36% thời gian agent mà không
    giải thêm được gì. Chuyển ngân sách đó sang một lần thử mới gần như không tốn thêm.
- **Không đưa vào `v2`, quyết sau khi có dữ liệu `v2`.** Có hai lý do.
  - Con số "không xanh sau lượt 36" đến từ chính các episode kẹt mà `v2` muốn gỡ. Nếu `v2` có tác dụng, các lời giải
    được cứu có thể rơi vào lượt 40–50, và trần 40 sẽ cắt mất chúng.
  - Giới hạn lượt riêng cho từng model là thêm một thiết lập khác nhau giữa các model, làm nhiễu H3 (so theo kích thước model).
- **Nếu sau `v2` vẫn không có lời giải muộn:** đặt `max_turns` 40 cho mọi model, hoặc dùng lượt dư cho một lần thử mới (T1).

**R5. Edit chịu được khác biệt khoảng trắng.**
- **Bằng chứng:**
  - Edit của Qwen trượt 27–33%.
  - Theo thông báo lỗi, 76/88 lần Edit trượt (86%) chỉ khác file ở khoảng trắng (mục 2.1d).
  - Tài liệu: ở SWE-agent, sau một lần Edit thất bại, xác suất lần sửa cuối cùng thành công giảm từ 90,5% xuống 57,2%.
    SWE-Edit đo tỷ lệ sửa thành công của Qwen3-8B là 68,6% và nêu lỗi khớp chính xác khoảng trắng là điểm yếu.
- **Can thiệp:** khi khác biệt chỉ là khoảng trắng và chỉ khớp đúng một chỗ, áp bản sửa luôn, và báo rõ điều đó trong kết
  quả. Chỉ đổi cách tool cũ hoạt động, không thêm tool.

**R6 (thăm dò, tuỳ chọn). Tắt nghĩ hoàn toàn ở các lượt hành động.**
- **Bằng chứng ngoài:** một bài blog (Jul 2026, không qua bình duyệt) đo Qwen3.5-35B-A3B lượng tử hoá trên llama.cpp. Ở mọi
  cấu hình, không nghĩ đều thắng có nghĩ (52–55% so với 35–36%).
  - Có yếu tố gây nhiễu: hai chế độ dùng preset sampling khác nhau, và llama.cpp lỗi khi parse thẻ nghĩ.
- **Bằng chứng trong dữ liệu của ta đi ngược lại:** câu trả lời tắt nghĩ của Spark gần như luôn là dò.
- **Chỉ đáng chạy như một nhánh thăm dò nhỏ.** Trước đó phải kiểm xem log có lỗi parse thẻ nghĩ không.

**Cách kiểm `v2` (R1, R2, R5; thêm lời nhắc của R3 chỉ khi bước 2b ủng hộ):**
- Gộp thành một nhánh `v2`, so với `cap_p95` trên đúng 36 cặp mỗi model, với cùng 50 lượt.
- **Lưu ý về R1:** trong 13 episode Spark kẹt, 9 episode có chạy test và nhận phản ví dụ. Sau đó chúng vẫn đi tiếp trung vị
  19 lượt mà không sửa gì (7/9 từ 10 lượt trở lên). Chạy test sớm hơn có thể vẫn không gỡ được kẹt. Bước 2b mới là bước
  quyết định.
- Có thể dùng lại dữ liệu `cap_p95` làm đối chứng nếu `v2` ở chế độ tắt cho ra hành vi giống hệt `cap_p95`. Phải kiểm điều
  này bằng test trước khi chạy.
- Chốt quy tắc trước khi chạy. Ví dụ:
  - cận dưới CI của hiệu gộp > −0,15;
  - và tỷ lệ thất bại do harness (định nghĩa mới, có tính "bị cắt") ≤ 30% ở cả hai model.
- Gộp nhiều thay đổi vào một nhánh nên không tách được phần đóng góp của từng cái. Điều này chấp nhận được, vì đối tượng
  nghiên cứu là F0–F4, không phải cơ chế vòng lặp. Ghi rõ trong phần giới hạn.

### Nhóm T: dùng thêm tính toán lúc chạy, nhờ verifier

**T1. Thử lại tới khi xanh (best-of-k, dừng sớm).**
- **Bằng chứng:** test nhìn thấy đúng 144/144 trên dev.
  - pass@3: Qwen 0,67–0,83, Spark 0,50–0,67.
  - pass@6 của Qwen (gộp hai nhánh): 0,92.
- **Chi phí:** với k = 3, số lần thử kỳ vọng khoảng 1 + (1 − p₁) + (1 − p₂) ≈ 1,9 lần.
- **Rủi ro:**
  - (i) Trên tập test, verifier có thể không hoàn hảo, nên phải kiểm lại tỷ lệ "xanh nhưng test ẩn trượt".
  - (ii) Có thể chạm trần 80% trên task code.
  - (iii) Phải là một nhánh riêng, báo cả pass@1 lẫn pass@k. Không thay chỉ số chính của F0–F4.

**T2. Lần thử thứ hai, chỉ khi kẹt (chuyển từ R3).**
- **Quy tắc (hiệu chỉnh ở mục 10.1):** lượt ≥ 35, 15 lượt gần nhất không có thay đổi nào, chưa xanh. Khi đó mở ngữ cảnh mới,
  có thể kèm ghi chú bàn giao, với ngân sách mới 40 lượt.
- **Ước lượng:**
  - Spark: +2 đến +4/36, không mất lời giải nào ở cả tập thiết kế lẫn tập kiểm P5.
  - Qwen: dấu không ổn định, từ −1,8 đến +2,0.
- **Ước lượng này là lợi ích của một lần thử độc lập.** Nó không nói gì về ghi chú bàn giao.
- **Phải so với đối chứng cùng ngân sách:** `cap_p95` cộng một lần thử thứ hai không điều kiện, với cùng tổng số lượt.
- **Quy tắc được rút ra trên trajectory chưa có R1.** Khi đã có R1, phải hiệu chỉnh lại.

### Nhóm M: phía model

**M1. Thêm FrogNano-4B (đã có trong Ollama, đã được mở khoá).**
- FrogNano-4B là Qwen3.5-4B đã post-train cho chính harness Leaf.
- Chạy 36 episode F2 trên harness `v2` (khoảng 4–6 giờ L4) trả lời câu hỏi phụ của hướng B: kẹt là do kích thước model hay
  do post-training.
- Đây là cách rẻ nhất để biết fine-tune có đáng làm không, trước khi tự fine-tune.
- **Theo paper FrogNano:**
  - FrogNano-4B chỉ train bằng RL (DPPO, 8×B200), trên task sinh tự động có độ khó quanh mức giải được 50%.
  - SWE-bench Verified tăng từ khoảng 37–39% lên 61,5%.
  - Mỗi lượt train sinh tối đa 8 192 token. Giới hạn lượt khi train là 75 rồi 150, và đánh giá ở 150 bước.
  - Giới hạn 50 lượt của ta thấp hơn nhiều so với lúc train. Vì vậy nên thêm một nhánh thăm dò 100 lượt cho FrogNano
    (và Qwen), ngoài nhánh 50 lượt dùng để so sánh.

**M2. Fine-tune Unity bằng rejection sampling (SFT LoRA trên trajectory xanh).**
- **Trạng thái:** chủ dự án mở hướng fine-tune ngày 2026-12-12. Quyết định "Không fine-tune model" trong PLAN.md cần được
  sửa lại cho khớp.
- **Khuyến nghị: làm, như một track riêng.**
  - Bắt đầu sau loop pilot v2. Base model chọn theo kết quả M1: FrogNano-4B nếu nó hơn Qwen3.5-4B trên `v2`, nếu không thì
    Qwen3.5-4B.
  - Model fine-tune (ví dụ `<base>-Unity`) vào Step 12 như một model mới. Model gốc giữ nguyên trong phép so F0–F4.
  - Đây là "can thiệp phía model" để đối chiếu với "can thiệp phía harness" (R1–R5). Nó cũng trả lời câu hỏi phụ của
    hướng B rõ hơn.
- **Dữ liệu:**
  - Hiện có 58 trajectory xanh, nhưng chúng ở tập dev, nên **không được** dùng để train nếu dev còn dùng để đánh giá.
  - Phải sinh task huấn luyện mới bằng `scripts/redrunner_tasks.py`, với họ mutation tách khỏi tập test. Tốt nhất là thêm
    một hoặc hai game khác.
  - Chạy best-of-k (T1) để thu trajectory xanh. Có thể dùng một model lớn qua API làm teacher; PLAN.md đã cho phép model lớn
    làm đối chứng, còn dùng làm teacher thì cần duyệt riêng.
- **Mục tiêu học:**
  - sửa sớm sau khi đã khoanh vùng (cắt bỏ nhánh dò vô ích trong trajectory xanh);
  - ba tầng giá trị của Unity;
  - suy ra giá trị từ phản ví dụ số.
- **Phần cứng (ước lượng, chưa thử):** QLoRA 4B với chuỗi 16–32k có lẽ vừa trên RTX 5060 Ti 16 GB. Trajectory dài
  50–100k token cần GPU lớn hơn (A100/H100 trên Colab), hoặc cắt trajectory thành đoạn.
- **Tài liệu cho thấy gì:**
  - SWE-Gym: SFT trên 491 trajectory thành công đưa model 7B từ 1,8% lên 10,6% và 32B từ 7,0% lên 20,6%. Tỷ lệ kẹt vòng
    lặp của 7B giảm từ 39,6% xuống 21,0%. Nhưng tự cải thiện thuần on-policy làm kết quả tệ đi, nên phải trộn dữ liệu
    teacher.
  - SWE-smith: sinh bug bằng mutation AST và viết lại, là công thức gần nhất với việc chèn lỗi C# và YAML vào project.
  - SWE-Lego: che bước lỗi khi SFT, +2,8 điểm ở 8B.
  - SWE-MeM: Qwen3-4B từ 5–7% lên 41,6% sau SFT khoảng 8,7k mẫu, có thêm cơ chế tự nén ngữ cảnh. Gần với ý ghi chú bàn
    giao của R3.
  - Chưa thấy kết quả đã bình duyệt nào cho LoRA trên model 4B trong bài toán sửa lỗi kiểu SWE. Đây vừa là rủi ro, vừa là
    khoảng trống có thể đóng góp.
- **Rủi ro:** rò rỉ dữ liệu sang tập test, và lệch khỏi câu hỏi chính của đề tài.

**M3. RL với test nhìn thấy làm phần thưởng.**
- Mỗi rollout tốn 5–20 phút cộng một lần chấm Unity. Cần hàng nghìn rollout, nên ngoài tầm một GPU trong thời gian của luận
  văn. Để vào phần hướng phát triển.

### Nhóm P: phản hồi (lõi của luận văn)

**P-a. Giữ nguyên thiết kế F4 và kiểm offline ngay trên các ca thất bại này.**
- Lỗi asset thất bại vì sửa nhầm tầng. Runtime-to-Asset Mapping của F4 trỏ đúng vào override hoặc block.
- Phát lại offline bộ khoanh vùng F4 trên các trạng thái thất bại của A3 và A2: top-1 có trỏ đúng `Play.unity`
  PrefabInstance hoặc `Middle_6.prefab` không? Việc này không gọi model, và cho bằng chứng sớm cho H1.
- **Đã làm (mục 10.2):**
  - Tính theo task: A3 top-1 trúng 3/3, A2 1/3.
  - Code: F4 fine@1 3/6 task, so với F3 4/6. Task lệch là `c2-chest-range`, nơi F4 trỏ nhầm vào một field của prefab.

**P-b. Không đưa thông tin "giá trị đến từ tầng nào" vào output của tool chung.**
- Làm vậy sẽ lẫn với F4 và phá phép so F3/F4.
- Một số tài liệu gợi ý thêm tool `set_serialized_field` hoặc tool tra nguồn giá trị. Cả hai đều bị loại: trái quy tắc
  không thêm tool, và trùng với phần F4 cần đo.

**P-c. Khoảng trống nghiên cứu có thể là điểm mới của luận văn.**
- UnityBench-Mini3D (77 task Unity, 21 model frontier) cho thấy tool chuyên cho engine thắng shell, nhưng không có model nhỏ
  và không phân tích việc sửa YAML hay override.
- Đợt tìm tài liệu không thấy công trình nào về agent sửa `m_Modifications` của PrefabInstance, hay về model nhỏ trên
  Unity.

### Nhóm E: thiết kế thí nghiệm và định nghĩa cổng

- **E1.** Định nghĩa lại "thất bại do harness" cho gồm cả "lượt nghĩ bị cắt". Sửa ngưỡng thông lượng thành ngân sách tính
  toán thực có. Cả hai đều cần chủ dự án quyết và ghi vào `docs/go-no-go-proposal.md`.
- **E2.** Coi Step 11 là cổng khả thi: MDE khoảng 25 điểm theo từng model, 16–19 điểm khi gộp. 30 task test đủ cho kết
  luận gộp ở Step 12. Chỉ mở rộng lên 60–90 task nếu cần kết luận theo từng model, hoặc nếu Step 11 cho thấy tương tác
  task × điều kiện lớn.
- **E3 (đã làm, mục 10.3).** Test nhìn thấy từ chối 29/29 near-miss và chấp nhận 22/22 alt trên tập test (dev: 12/12 và
  11/11). T1 an toàn trên các biến thể đã thiết kế.

## 7. Lộ trình đề xuất

| Bước | Việc | GPU | Điều kiện đi tiếp |
|---|---|---|---|
| 1 | Commit kết quả loop pilot và báo cáo này. Chủ dự án quyết E1 và chính sách fine-tune | 0 | – |
| 2 | **Xong (mục 10):** hiệu chỉnh R3, phát lại F4 trên ca thất bại, kiểm verifier tập test (E3) | 0 (E3: Unity CPU) | R3 → T2; F4 theo task; E3 0 lỗi |
| 2b | Sàng lọc R2 (chốt có nghĩ) và lời nhắc của R3 bằng phát lại trạng thái kiểu G5 trên 13 trạng thái kẹt của Spark: hành động kế tiếp là sửa, test hay dò | ước lượng 1–2 giờ | Ít nhất một biến thể đổi được phần lớn trạng thái sang sửa hoặc test |
| 3 | Code `v2` (R1, R2, R5, cộng lời nhắc nếu 2b ủng hộ) có cờ, test tương đương khi tắt, chạy thử 2 episode | 0 | Tắt cờ thì giống hệt `cap_p95` |
| 4 | Loop pilot v2: `v2` × 2 model × 36 (khoảng 16 giờ L4), cộng FrogNano-4B × 36 (khoảng 5 giờ) | khoảng 21 giờ | Quy tắc chốt trước (mục 6, cách kiểm `v2`) |
| 5 | Khoá harness → Step 11: 5 F × 2–3 model × 36 | khoảng 85–110 giờ | Cổng 2 với định nghĩa mới |
| 6 | Step 12 (mở rộng tập test nếu E2 cần) | lớn | – |
| song song, sau bước 4 | M2: sinh task, thu trajectory, LoRA, đánh giá | ước lượng thô 30–60 giờ, chưa đo | Không chạm task dev và test |

Mỗi model chạy mọi điều kiện F trên cùng một loại phần cứng. Hết Colab thì chạy PC, nhưng không trộn phần cứng trong một
phép so.

## 8. Những việc không nên làm

- Không thêm tool, không chuyển tiếp tên tool ngoài bộ cố định.
- Không đưa thông tin khoanh vùng hay nguồn giá trị vào output tool dùng chung (lẫn với F4).
- Không sửa harness khi Step 11 đang chạy.
- Không train trên task dev hoặc test, hay trên họ mutation của tập test.
- Không dùng pass@k thay pass@1 làm chỉ số chính.
- Không diễn giải chênh lệch 1–2 episode trên một task (đúng quy tắc của cổng).

## 9. Giới hạn của phân tích này

- **Phạm vi hẹp:** 12 task, một game, chỉ ở F2. Phân tích làm sau khi đã có dữ liệu (thăm dò). Mọi kết luận phải được
  khẳng định bằng lần chạy có quy tắc chốt trước.
- **"Chạm file" là cận trên của khoanh vùng.** Mức object/field chưa đo được tin cậy bằng log, vì tên field xuất hiện trong
  output của grep từ rất sớm.
- **Mối liên hệ ngữ cảnh → độ dài nghĩ:** chuỗi theo lượt có hiệu ứng chọn lọc. Bằng chứng nhân quả chỉ có từ 77 trạng thái
  phát lại ở G5.
- **Spark không tất định,** nên không tách được nguyên nhân theo từng cặp.
- **Phần Qwen đã được xem giữa chừng** (đã ghi trong báo cáo kết quả).

## 10. Kết quả bước 2 (offline, 2026-12-12)

Không gọi model. E3 có chạy Unity Editor ở batchmode `-nographics`, tức chỉ dùng CPU.

Script và số liệu ở `C:\Users\dungbt06\unity-harness\phase0\runs\step2-offline-2026-12-12\`:
- `stall_calibration.py` → `stall-calibration.json` (R3);
- `f4_replay.py` → `f4-replay.json` (task asset), `f4-replay-code.json` (task code);
- `eval-localization-dev.json`: chạy lại benchmark F3/F4 ở trạng thái lỗi ban đầu;
- `e3_visible_variants.py` → `e3/e3-test.jsonl`, `e3/e3-test-summary.json` (E3).

### 10.1 R3: ngưỡng đứng yên (kết quả: không có can thiệp nào trong 50 lượt; khởi động lại chuyển thành T2)

**Cách làm:**
- Chỉ dùng tín hiệu harness thấy được lúc chạy: lượt nào có thay đổi project thành công, lượt nào `run_tests` ra xanh.
- Chọn ngưỡng trên 144 episode của loop pilot. Kiểm trên P5 (72 episode), là tập không dùng để chọn.

**Không tách được "kẹt" khỏi "chậm nhưng sẽ giải" ở các lượt đầu.** Bảng dưới là số episode cuối cùng vẫn giải, trên số
episode tới lượt t vẫn chưa thay đổi gì và chưa xanh:

| | t = 20 | t = 25 | t = 30 | t = 35 |
|---|---|---|---|---|
| Spark `cap_p95` | 13/31 | 7/25 | 4/20 | 0/16 |
| Spark P5 (kiểm) | 7/24 | 5/19 | 2/13 | 0/7 |
| Qwen `cap_p95` | 3/8 | 1/5 | 1/4 | 1/4 |
| Qwen P5 (kiểm) | 2/8 | 0/6 | 0/5 | 0/2 |

**Hệ quả 1: lời nhắc khi đứng yên (phần đầu của R3) không nhắm trúng được.**
- Ví dụ, ngưỡng "10 lượt không đổi, tính từ lượt 20" bắn ở 13/17 episode Spark sẽ giải.
- Lời nhắc vì vậy là một chính sách chung "quyết sớm hơn", không phải biện pháp cứu riêng ca kẹt.
- Tác dụng của nó chỉ đo được bằng phát lại trạng thái (bước 2b), không đo được offline.

**Hệ quả 2: khởi động lại chỉ an toàn từ khoảng lượt 35.**
- Quy tắc đề xuất: lượt ≥ 35, 15 lượt gần nhất không có thay đổi nào, chưa xanh. Khi đó khởi động lại với ghi chú bàn giao
  và **ngân sách mới 40 lượt**.
- Khởi động lại trong 50 lượt cũ thì gần như không còn lượt (mục 6, R4).

| Tập | Số lần bắn | Trong đó lẽ ra sẽ tự giải | Số giải thêm kỳ vọng |
|---|---|---|---|
| Spark `cap_p95` | 18/36 | 0 | +2,2 đến +4,0 |
| Spark `baseline` | 9/36 | 0 | +2,0 đến +3,8 |
| Spark P5 (kiểm) | 7/36 | 0 | +2,0 |
| Qwen `cap_p95` | 11/36 | 1 | +0,5 đến +1,6 (ròng −0,5 đến +0,6) |
| Qwen `baseline` | 8/36 | 3 | +1,2 đến +1,5 (ròng −1,8 đến −1,5) |
| Qwen P5 (kiểm) | 10/36 | 0 | +2,0 |

**Cách tính "giải thêm":**
- Cộng, qua các episode thất bại bị bắn, tỷ lệ giải trong 40 lượt của các seed khác cùng task (bỏ chính episode đó ra).
- Hai cận là khi chỉ lấy cùng nhánh, và khi gộp cả hai nhánh.
- Phép tính giả định lần khởi động lại giống một lần thử độc lập. Tác dụng của ghi chú bàn giao chưa biết.

**Kết luận:**
- **Offline không tìm được can thiệp chống kẹt nào nằm trong ngân sách 50 lượt.**
- Lợi ích ở bảng trên là lợi ích của một lần thử thứ hai, chỉ khác T1 ở chỗ có điều kiện kích hoạt. Vì vậy nó chuyển thành
  T2, so với đối chứng cùng tổng ngân sách.
  - Spark: +2 đến +4 episode trên 36 (khoảng +6 đến +11 điểm), không mất lời giải nào ở cả tập thiết kế lẫn tập kiểm.
  - Qwen: dấu không ổn định, từ −1,8 đến +2,0.
- Quy tắc giống nhau cho mọi model; nó chủ yếu bắn ở Spark.
- Quy tắc được rút ra trên trajectory chưa có R1 (chạy test trước lượt 1).
- **Bằng chứng cho R1 cũng yếu.** Trong 13 episode Spark kẹt, 9 episode có nhận phản ví dụ (lần chạy test đầu ở lượt
  16–44). Sau đó chúng vẫn đi tiếp trung vị 19 lượt mà không sửa gì (7/9 từ 10 lượt trở lên); 4 episode không chạy test lần
  nào. Có phản ví dụ chưa đủ để Spark quyết định.
  - R1 vẫn cần cho "liều" F (mục 4.5), nhưng có lẽ không gỡ được kẹt.
  - Bước 2b là bước quyết định cho phần kẹt.
- Chi phí: tối đa 40 lượt cho mỗi episode bị bắn. Bù lại, lượt 36–50 của ngữ cảnh cũ (36% thời gian agent của Spark) không
  còn phải chạy. Lượt đầu của ngữ cảnh mới cũng nghĩ ngắn hơn nhiều (129–1 349 ký tự, so với khoảng 9 600 ở cuối).

### 10.2 F4 trên chính các ca thất bại

**Cách làm:**
- Dựng lại project đúng như agent để lại: workspace của task cộng phần assets đã lưu của episode.
- Chạy bộ khoanh vùng F3 và F4 với hai tín hiệu:
  - **gate:** phản ví dụ đầy đủ của project lỗi, lấy từ XML visible của cổng P3;
  - **last:** lần `run_tests` cuối của chính episode, parse lại từ text F2. Tín hiệu này thiếu keypoint, state và rules,
    nên yếu hơn lúc chạy thật.

Bộ khoanh vùng là tất định, và với tín hiệu gate thì top-1 giống nhau ở mọi episode của cùng một task. Vì vậy **đơn vị đếm
là task, không phải episode**. Số episode chỉ cho biết thứ hạng có đổi sau khi agent sửa project hay không.

| Họ (task có ca thất bại) | F4 top-1 đúng, theo task | F4 top-3, theo task | F3 top-1 đúng, theo task | Tín hiệu last: F4 top-1 đúng, theo episode |
|---|---|---|---|---|
| A3 (3 task) | **3/3** | 3/3 | 0/3 | 28/29 |
| A2 (3 task) | 1/3 | 2/3 | 0/3 | 4/18 |
| C1 + C2 (6 task) | 3/6 | 3/6 | 4/6 | 2/22 |

Các con số này trùng với `eval-localization-dev.json` (trạng thái lỗi ban đầu). Phần replay thêm được là hai điều:
- **Thứ hạng không đổi sau khi agent đã sửa lung tung project.** Ví dụ ở A3 là sửa `RedCharacter.cs` hay `RedRunner.prefab`.
- **Với tín hiệu yếu hơn** (chỉ có text F2), F4 vẫn tìm được override ở A3 (28/29 episode), nhưng giảm ở A2 và code.

**Trên task asset, F4 trỏ đúng ngay cả khi agent đã đi lạc.**
- Ở cả 3 task A3, top-1 là đúng field override trong `Play.unity`.
- Ở A2:
  - `chest-narrow`: 5/5 top-1 đúng.
  - `jump-prefab`: top-1 là `RedCharacter.cs`, field đúng nằm ở top-3 (10/10).
  - `generate-range`: top-1 là `TerrainGenerator.cs`, field đúng chỉ ở top-5. Có 2 ca agent cũng đã sửa chính file
    `TerrainGenerator.cs` này, trong khi lỗi nằm ở `Play.unity`. Ở các ca đó, F4 sẽ củng cố hướng sai.
- **Kết luận cho dev:** trên 3 task A3, F4 đưa đúng chỗ lỗi lên đầu, F3 thì không.
  - Đây là bằng chứng cho cơ chế của H1, **không phải dự báo cho Step 12**: tập test không có họ A2 hay A3 (các họ asset ở
    đó là A1, A4, A5 và M).
  - Ở dev, H2 (sửa thành công) sẽ phụ thuộc vào hai điều: Spark có chạy test để nhận F4 không (mục 4.5), và model có sửa
    đúng override khi đã được chỉ không. Đã có 2 episode Qwen sửa vào `Play.unity` mà vẫn sai.

**Trên task code, F4 kém F3 đúng một task, và ở task đó có thể làm hại** (fine@1 theo task: 3/6 so với 4/6). Ở mức file,
hai bên ngang nhau (4/6); `c1-spike-normal` thì F4 tìm đúng file còn F3 không.
- `c2-chest-range`: F3 đúng 6/6 (`Chest.OnChestOpened`). F4 top-1 lại là field `m_RandomForceYMaximum` trong
  `Middle_6.prefab` ở 6/6 ca.
- Đó đúng là kiểu nhầm tầng mà agent đã mắc: 4 episode sửa `Chest Big.prefab`, 3 episode sửa `Chest.prefab`.
- Hệ quả cho thiết kế: phần "trên lỗi chỉ trong code thì không khác" của H2 có nguy cơ sai theo chiều F4 < F3.
  - Nên ghi trước thành một dự đoán: F4 − F3 dương trên A3, có thể âm trên C2.
  - Không chỉnh thuật toán F4 cho khớp với các ca dev này, vì sẽ quá khớp dev.
  - Nếu muốn sửa F4, phải chốt trước khi khoá harness, và không được đánh giá trên tập test trước Step 12.

### 10.3 E3: test nhìn thấy có nhận nhầm cách sửa gần đúng không (tập test)

**Lý do cần kiểm:** cổng P3 chỉ chấm các biến thể sửa gần đúng (near-miss) và sửa đúng thay thế (alt) bằng bộ test ẩn. Bộ
test nhìn thấy chỉ chạy trên project lỗi. Muốn dùng T1 (thử lại tới khi xanh) một cách an toàn, cần biết test nhìn thấy có
nhận nhầm một bản sửa gần đúng là xanh không.

**Cách làm:** chạy bộ test nhìn thấy (14 test PlayMode) trên mọi biến thể trong `tests/variants`, bằng đúng các hàm của cổng
(`variant_assets`, `visible_run`).

| Tập | Near-miss bị test nhìn thấy từ chối | Alt được test nhìn thấy chấp nhận |
|---|---|---|
| test (30 task) | **29/29** | **22/22** |
| dev (12 task) | 12/12 | 11/11 |

- Không có dương tính giả hay âm tính giả nào. Cộng với dữ liệu trong lượt chạy (0/58 episode xanh mà test ẩn trượt), test
  nhìn thấy phân biệt đúng như test ẩn trên mọi biến thể đã thiết kế.
- **Giới hạn:** near-miss là một tập hữu hạn do người thiết kế. Agent có thể sinh ra kiểu sửa sai khác. Vì vậy T1 vẫn phải
  ghi tỷ lệ "xanh nhưng test ẩn trượt" như một chỉ số theo dõi.
- **Phạm vi:** đây là kiểm toán verifier, giống cổng P3. Không có gì được chỉnh theo kết quả trên tập test.

## 11. Tài liệu đã đối chiếu

Một agent tìm tài liệu đã thu thập danh sách này. [P] nghĩa là agent đã đọc trang gốc (abstract, HTML, docs hoặc repo).
[S] nghĩa là chỉ thấy trong kết quả tìm kiếm. **Trước khi trích dẫn trong luận văn phải tự mở và kiểm lại từng nguồn.**

- [P] SWE-agent: Agent-Computer Interface — https://arxiv.org/abs/2405.15793
- [P] FrogNano (Microsoft, 2026) — https://arxiv.org/abs/2609.07925
- [P] The Danger of Overthinking (Cuadron et al., 2025) — https://arxiv.org/abs/2502.08235
- [P] OpenHands StuckDetector — https://docs.openhands.dev/sdk/guides/agent-stuck-detector
- [P] Budget Tracker (2025) — https://arxiv.org/abs/2511.17006
- [P] SWE-Edit (2026) — https://arxiv.org/abs/2604.26102
- [P] SWE-Gym (ICML 2025) — https://arxiv.org/abs/2412.21139
- [P] SWE-Lego (2026) — https://arxiv.org/abs/2601.01426
- [P] SWE-MeM (2026) — https://arxiv.org/abs/2606.28434
- [P] UnityBench-Mini3D (2026) — https://arxiv.org/abs/2610.35980
- [P, không bình duyệt] Blog so sánh có nghĩ và không nghĩ trên Qwen3.5-35B-A3B lượng tử hoá (2026-07) —
  https://edmcman.github.io/blog/2026-07-22--benchmarking-quantized-ll-ms-for-local-coding-agents-part-4-investigating-the-impact-of-thinking-on-qwen3-5-35-b-a3-b/
- [S] Agentless — https://arxiv.org/abs/2407.01489
- [S] SWE-smith — https://arxiv.org/abs/2504.21798
- [S] s1 budget forcing — https://arxiv.org/abs/2501.19393
- [S] L1/LCPO — https://arxiv.org/abs/2503.04697
- [S] GameDevBench — https://arxiv.org/abs/2602.11103
