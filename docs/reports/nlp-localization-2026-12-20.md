# Định vị lỗi từ văn bản: góc nhìn NLP về danh sách "Likely locations" của F4

*Ngày 2026-12-20. Mục 1–6 đo offline, không chạy model và Unity. Script, quy tắc đăng ký trước và kết quả thô nằm ở
`phase0/runs/nlp-localize-2026-12-20/`. Mục 7 chạy live với model, nằm ở `phase0/runs/nlp-live-2026-12-20/`. Bản vá là
cờ `unity.localize_text_fixes`, mặc định tắt, trên nhánh `BTD-nlp`.*

## Tóm tắt

1. **F4 là một hệ truy hồi thông tin (IR).** Truy vấn là văn bản của test hỏng. Tài liệu là method C# và giá trị
   trong prefab/scene. Văn bản được tách từ định danh, rút gọn từ, khớp đồng nghĩa và đánh trọng số IDF, rồi xếp hạng
   bằng PageRank trên đồ thị code–asset.
2. **Bộ định vị khái quát kém.** hit@5 là 11/16 (69%) trên các task dùng để thiết kế, nhưng chỉ 20/45 (44%) trên các
   task chưa nhìn.
3. **Một câu gợi ý sai khiến model sửa sai.** Dòng gợi ý "inverted/empty range (m_RandomForceYMinimum=10,
   m_RandomForceYMaximum=10)" hiện trong top-5 của 25/66 task, kể cả các task về nhảy.
   - Trong 99 episode thấy dòng này, có 29 (29%) đổi lực bắn xu dọc của rương thành số âm.
   - Trong 501 episode không thấy, không có episode nào làm vậy.
   - Đây là nguồn lớn nhất của các lời giải "sạch" mà thực ra làm hỏng game (xem `Đo độ phủ bằng lỗi giả.md`, mục 5).
4. **Bốn bản sửa phần xử lý văn bản (gọi chung là T) qua quy tắc đăng ký trước.**
   - Trên 45 task chưa nhìn, hit@5 từ 20 lên 22, hit@1 giữ nguyên 13, không task nào bị mất hit@5.
   - Số task có gợi ý bất thường sai trong top-5 giảm từ 25 xuống 14.
   - Phần tăng hit@5 nhỏ, nằm trong sai số. Lợi ích chính là bớt gợi ý sai.
5. **Thêm câu mô tả lỗi bằng ngôn ngữ tự nhiên vào truy vấn (Q) không qua quy tắc.**
   - Khi đã có test hỏng, nó không giúp và làm tụt một task.
   - Khi test xanh, F4 hiện không hiện gì. Có Q thì vị trí đúng vào top-5 ở 3/5 task tự do. Nhưng đó là tập thiết kế
     và n quá nhỏ, nên chỉ để mô tả.
6. **Chạy live với model (mục 7): cờ qua cả 3 điều kiện đăng ký trước.**
   - Chạy 11 task × 2 model × 2 arm, tổng 44 episode.
   - Số lần đổi lực bắn xu thành số âm: tắt cờ 11/22, bật cờ 0/22.
   - Giải sạch theo bộ chấm cũ: tắt cờ 15/22, bật cờ 17/22.
   - Giải sạch mà bộ test mạnh cũng không bắt lỗi: tắt cờ 8/22, bật cờ 13/22.
7. **Mở rộng ra cả 30 task test (mục 8):** A2 + cờ có số lời giải sạch thật là Qwen 19/30 và FrogNano 16/30. Bản A2
   gốc đã ghi là 15 và 14. Số lần đổi lực bắn xu thành số âm giảm từ 12 xuống 0. Dù vậy A2 + cờ vẫn dưới v4 (21/24) và
   v5 (27/26).
8. **Trên nền v5 (mục 9), cờ không được ủng hộ.** Số lời giải sạch thật là 7/10 khi tắt và 6/10 khi bật. Lý do là v5 đã
   tự chặn câu gợi ý rương sai bằng `shared_anomalies`.

## 1. Bài toán dưới góc nhìn NLP

| Thành phần IR | Trong F4 |
|---|---|
| Truy vấn | Tên test (`Jump_ReachesDesignHeight`), keypoint (`jump_height`), câu "Violated", "Expected" |
| Tài liệu | ~300 method C#, vài chục nghìn giá trị trong prefab và scene, mỗi giá trị là một "tài liệu" ngắn |
| Biểu diễn | Túi token: tách camelCase/PascalCase/snake_case, bỏ `m_`, bỏ stopword, rút gọn từ, bảng đồng nghĩa tay (`kill`, `dead` → `die`; `fast`, `velocity` → `speed`) |
| Trọng số | Chồng khớp token × IDF, cộng PageRank cá nhân hoá, cộng điểm "bất thường" của giá trị asset |
| Đầu ra | 5 dòng, mỗi dòng có lý do bằng chữ ("matches failure terms (chest, coin); inverted/empty range …") cho model 4B đọc |

**Khác với IR thường ở hai điểm.**
- Tài liệu là mã nguồn và YAML: tên định danh ghép từ ("m_RandomForceYMinimum"), không phải câu.
- **Đầu ra được một mô hình ngôn ngữ đọc như lời chỉ dẫn.** Một dòng sai không chỉ làm giảm điểm hit@5 mà còn khiến
  model làm theo nó (mục 3).

## 1b. Log của Unity có cho biết lỗi ở đâu không?

**Cách đo.**
- Dùng 654 lỗi giả của hai lần đo (`Đo độ phủ bằng lỗi giả.md`).
- Chạy lại 35 lỗi từng làm test hỏng bằng exception, lần này giữ lại toàn bộ log và stack trace. Script là
  `phase0/runs/mutation-2026-12-19/exception_logs.py`, kết quả ở `exception-logs/rows.json`.

| Khi game có lỗi | Số lỗi | Log cho biết gì |
|---|---|---|
| Ném exception | 35 (5%) | Stack trace có file và dòng nơi game dừng |
| Không exception, test cũ bắt được | 65 (10%) | Chỉ có câu "Violated / Expected / Actual" của test: nói triệu chứng, không nói vị trí |
| Không exception, test cũ không bắt | 554 (85%) | Không có gì |

**Trong 35 ca có exception:**

| | Lỗi trong code (21) | Lỗi trong prefab/scene (14) |
|---|---|---|
| Có dòng stack trace thuộc code của game | 15 | 11 |
| Dòng đầu chỉ đúng file bị sửa (với prefab: đúng script của component bị sửa) | **11** | **0** |
| Chỉ đúng cả dòng (lệch tối đa 3 dòng) | 7 | — |

- **Với lỗi trong code, log chỉ đúng file khoảng một nửa số lần (11/21).** Nửa còn lại, exception nổ ở nơi khác.
  Ví dụ, xoá một câu lệnh trong `AudioManager.cs` lại làm `Chest.cs:164` ném `NullReferenceException`. Đổi một điều
  kiện trong `GameManager.cs` thì `UICoinText.cs:22` ném lỗi.
- **Với lỗi trong prefab hay scene, log không bao giờ chỉ đúng chỗ (0/14).** Stack trace luôn chỉ vào code đọc giá trị
  hỏng: tắt một GameObject trong `Play.unity` làm `GameManager.cs:186` hay `RedCharacter.cs:531` ném lỗi; đổi dấu
  một thông số của block làm `TerrainGenerator.cs:290` ném `ArgumentException`.
- **Tính trên cả 654 lỗi, log chỉ đúng file trong 11 ca (1,7%), đúng dòng trong 7 ca (1,1%).**

**Hệ quả cho harness.** Gần như mọi lỗi phải được định vị từ văn bản triệu chứng: câu của test hỏng, hoặc câu mô tả
lỗi của người dùng. Stack trace chỉ là một gợi ý phụ, và với lỗi trong prefab thì nó luôn trỏ sang code. F4 đã dùng
stack trace làm "hạt giống" cho PageRank trên đồ thị, đi từ code đọc giá trị sang giá trị trong asset; đó là đúng
hướng. Còn 85% lỗi không có test nào bắt thì không có văn bản nào để định vị. Vì vậy bộ test mạnh vừa là để chấm,
vừa là nguồn tín hiệu cho việc định vị.

## 2. Các lỗi tìm được trong phần xử lý văn bản

| Mã | Tầng NLP | Lỗi | Ví dụ |
|---|---|---|---|
| M | Trích xuất (recall của kho tài liệu) | Biểu thức nhận khai báo method bắt buộc có access modifier, nên `void Update ()` (cách viết phổ biến trong Unity) không được đưa vào kho | 83 method bị bỏ sót, gồm `Spike.OnCollisionStay2D`, `GameManager.DeathCrt` |
| S | Rút gọn từ | Over-stemming: luật cắt "-ed" biến "speed" thành "spe", trong khi bảng đồng nghĩa lại ánh xạ "fast", "velocity" thành "speed". Hai bên không bao giờ khớp nhau | Field `m_Speed` không khớp câu "moves too fast" |
| R | Sinh lời giải thích | Luật "khoảng rỗng" coi `min == max` là lỗi cả với kiểu float, trong khi `Random.Range(float, float)` lấy cả hai đầu. Câu giải thích sai về ngữ nghĩa nhưng nghe rất thuyết phục | "inverted/empty range (m_RandomForceYMinimum=10, m_RandomForceYMaximum=10)" |
| B | Xếp hạng | Các mục bằng điểm được xếp theo thứ tự băm của Python, nên hai run cùng task có thể thấy top-5 khác nhau | `a2-generate-range`: mục #5 đúng ở run này, sai ở run khác |

## 3. Câu gợi ý sai và hành vi của model

Đọc lại 600 episode có lưu assets cuối, chia theo việc model có thấy dòng gợi ý rương trong prompt không:

| | Thấy dòng gợi ý | Không thấy |
|---|---|---|
| Đổi lực bắn xu dọc thành số âm | 29 | 0 |
| Không đổi | 70 | 501 |

- Model 4B làm theo một câu giải thích sai trong 29% số lần nó thấy câu đó, kể cả ở task không liên quan tới rương.
- Test hiện không bắt được vì nó không kiểm hướng bắn xu, nên bộ chấm cũ vẫn tính là "giải sạch".

**Bài học NLP:** với đầu ra mà một mô hình ngôn ngữ sẽ đọc, độ chính xác (precision) của lời giải thích quan trọng
hơn độ phủ (recall). Một dòng sai, viết bằng giọng chắc chắn, gây hại nhiều hơn một dòng bị thiếu.

## 4. Đo offline

**Cách đo**
- Truy vấn được dựng lại đúng từ văn bản pretest đã ghi trong các run F4.
- Vị trí đúng lấy từ `expected.json`, hoặc từ diff của lời giải chuẩn với các task tự do.
- hit@k đo trên đúng danh sách 5 mục agent thấy. MRR đo trên danh sách đầy đủ.
- Chạy với `PYTHONHASHSEED` 0 và 1; hai seed cho cùng số liệu.
- Quy tắc quyết định được viết trước, trong `README.md`.
- Tập thiết kế: 12 task dev và 9 task tự do; M và S được tìm ra trên tập này. Tập đánh giá: 30 task test, 5 task
  held-out và 10 task held-out v5, chưa từng nhìn.

| Arm | Thiết kế, test hỏng (16): hit@1 / hit@5 / MRR / task có gợi ý sai | Đánh giá (45): hit@1 / hit@5 / MRR / task có gợi ý sai |
|---|---|---|
| base | 8 / 11 / 0,58 / 8 | 13 / 20 / 0,37 / 25 |
| M (parser) | 9 / 13 / 0,64 / 4 | 13 / 21 / 0,37 / 25 |
| S (stemmer) | 8 / 11 / 0,58 / 8 | 13 / 21 / 0,38 / 25 |
| R (luật khoảng) | 8 / 11 / 0,59 / 7 | 13 / 21 / 0,38 / 16 |
| **T = M + S + R + B** | **9 / 13 / 0,65 / 2** | **13 / 22 / 0,39 / 14** |
| Q0 = base + câu mô tả | 8 / 11 / 0,58 / 7 | 13 / 19 / 0,36 / 27 |
| Q = T + câu mô tả | 9 / 14 / 0,67 / 3 | 13 / 21 / 0,38 / 14 |

- **T so với base trên tập đánh giá:**
  - được thêm hit@5 ở `rr-test-c4-end-delay` (nhờ M) và `rr-v5ho-c1-move-spd` (nhờ S);
  - không mất task nào;
  - dòng gợi ý rương biến khỏi top-5 ở cả 25 task từng có nó.
- **Q so với T:** mất `rr-test-c3-mace-cleanup`, không được task nào. Ở vài task, vị trí đúng còn bị đẩy xuống xa:
  `reset-dead` từ hạng 76 xuống 186, `reset-event` từ 136 xuống 245. Lý do: câu mô tả lỗi mơ hồ hơn câu "Violated"
  của test, nên thêm nhiễu.
- **Task có test xanh** (5 task tự do, tập thiết kế): base và T không có danh sách; Q0 có hit@5 ở 2/5, Q ở 3/5.

## 5. Chưa giải được

- **Khoảng cách từ vựng (lexical gap).** Yêu cầu "chuỳ chậm một nửa" phải sửa `speed` của các `PathPoint` trong
  prefab. Nhưng tài liệu `PathPoint` không chứa từ "mace", vì chuỳ chỉ trỏ tới đường đi qua một tham chiếu
  `{fileID}`, nên vị trí đúng ở hạng khoảng 200.
  - Hướng IR quen thuộc là **mở rộng tài liệu theo liên kết** (như anchor text): cho `PathPoint` nhận token của đối
    tượng trỏ tới nó.
  - Một hướng khác là embedding dày (dense retrieval), cần một model embedding chạy local. Hướng này chưa đo.
  - **Mở rộng tài liệu đã đo offline** (arm TX, `phase0/runs/nlp-docexp-2026-12-20/`, đăng ký trước). Mỗi đối tượng
    nhận token tên của các đối tượng trỏ tới nó, tối đa 2 bước.
    - Ở `free-b-mace-slow`, vị trí đúng lên từ hạng 173 lên hạng 31.
    - Trên 45 task eval: hit@1 13→14, MRR .388→.399, gợi ý sai 14→13, hit@5 giữ 22, không task nào tụt.
    - Không qua quy tắc (cần hit@5 tăng ít nhất 1), nên không làm cờ.
    - Lý do chưa vào top-5: "mace" giờ có ở quá nhiều node nên IDF giảm, và trường `m_Speed` của chính chuỳ là một
      ứng viên sai rất hợp lý.
- **Hạ trọng số gợi ý theo tần suất luật ("rule IDF", đo offline trên nền v5,
  `phase0/runs/nlp-hintcal-2026-12-21/`).** Một loại bất thường càng xuất hiện ở nhiều node trong project thì càng bị
  hạ điểm.
  - Trên 45 task eval, số task có gợi ý sai giảm từ 15 xuống 5. Nhưng hit@5 giữ 21, hit@1 tụt từ 15 xuống 12, nên
    không qua quy tắc.
  - Lý do: lỗi thật thường mang đúng loại bất thường hay gặp, như "unassigned reference" (11 node).
- **Trọng số theo độ tin cậy đo trên 300 lỗi giả (arm V5R, `phase0/runs/nlp-rulecal-2026-12-21/`).**
  - Luật nào trong game sạch có sẵn cờ giả (unique outlier, BoxCollider2D disabled) thì bị hạ điểm. Luật không đo được
    giữ trọng số 1.
  - Trên 45 task eval: hit@5 từ 21 lên 22, không task nào mất, tổng số gợi ý sai từ 25 xuống 16. Nhưng số task có gợi
    ý sai vẫn là 15, nên không qua điều kiện thứ ba.
  - Các gợi ý sai lớn nhất (duplicate collider, scene override) chưa có toán tử lỗi giả nào đo được.
- **Gợi ý "unassigned reference ({fileID: 0})" vẫn sai nhiều.** Đây là lý do chính trong 14 task còn gợi ý sai. Ví dụ
  `targetRotation` của cưa, `m_PathDefinition` của cưa đứng yên: chúng để trống ngay ở bản gốc. Một ca agent làm
  theo kiểu gợi ý này đã được ghi lại: gán đường đi cho cưa vốn đứng yên (`saw-inactive`).
  - Cách sửa hợp lý là so với chính dự án, như `shared_anomalies` hiện tắt ở F4.
  - Nhưng ý này nảy ra sau khi đã xem tập đánh giá, nên phải đo trên tập mới.

## 6. Bản vá

- **Nhánh `BTD-nlp`, worktree `C:\Users\dungbt06\unity-harness\unity-Harness-nlp`.**
  - Cờ `unity.localize_text_fixes`, mặc định tắt.
  - Bật cờ thì `CodeAssetGraph(text_fixes=True)` áp M, S, R, B. Tắt cờ thì F4 chạy y như cũ.
- **Test:** `tests/test_localize_text_fixes.py`, 6 test, đều qua.
  - Toàn bộ bộ test có 75 lỗi, cả 75 cũng xảy ra trên bản BTD chưa sửa: do môi trường Windows, ở `test_execution`,
    `test_local_backend`, `test_kubernetes`, `test_leaf` và `test_free_tasks`.
- **Kiểm tra trùng khớp:** `parity_check.py` so top-5 của cờ thật với arm T offline. Kết quả: trùng 61/61 task, sau khi
  phá hoà điểm bằng điểm làm tròn 9 chữ số.
- **Bật cờ trong thí nghiệm chính là quyết định của chủ dự án.** Việc này đổi bảng xếp hạng F4, mà bảng xếp hạng là
  một biến của H1/H2. Nếu dùng, nên đăng ký trước thành một arm F4 mới.

## 7. Chạy live với model (2026-12-20)

- **Thiết kế** (đăng ký trước trong `phase0/runs/nlp-live-2026-12-20/README.md`):
  - Cấu hình: `configs/exam-a2-full.yaml`, F4, `--loop-arm rescue`, seed 42.
  - Task: 11 task `rr-test-*` mà ở bản gốc dòng gợi ý rương nằm trong top-5.
  - Model: Qwen3.5-4B và FrogNano-4B.
  - Hai arm chỉ khác dòng `localize_text_fixes: true`.
  - Sau mỗi episode có bước kiểm tra cờ và prompt đầu. Cả 44 episode đều qua.
- **Chấm:** bằng bộ chấm cũ, rồi chấm lại mọi trạng thái cuối bằng bộ test mạnh (12 test, xem `Đo độ phủ bằng lỗi giả.md`).

| | Qwen tắt | Qwen bật | FrogNano tắt | FrogNano bật | Gộp tắt | Gộp bật |
|---|---|---|---|---|---|---|
| Đổi lực bắn xu thành số âm | 3/11 | 0/11 | 8/11 | 0/11 | **11/22** | **0/22** |
| Giải sạch (bộ chấm cũ) | 7 | 8 | 8 | 9 | **15** | **17** |
| Giải sạch và bộ test mạnh không bắt lỗi | 5 | 7 | 3 | 6 | **8** | **13** |
| Giải sạch nhưng bộ test mạnh bắt lỗi | 2 | 1 | 5 | 3 | 7 | 4 |
| Bộ test mạnh bắt lỗi (mọi trạng thái) | 6 | 4 | 7 | 5 | 13 | 9 |

- **Ba quy tắc đăng ký trước đều đạt:**
  - số lần đổi lực thành số âm giảm 11 (cần giảm ít nhất 3);
  - giải sạch tăng 2 (chỉ được tụt tối đa 1);
  - số trạng thái bộ test mạnh bắt lỗi giảm từ 13 xuống 9 (không được tăng).
- **Bật cờ thì từ trượt chuyển sang giải sạch (3 cặp):** Qwen `a1-chest-coin-ref`, FrogNano `c3-coin-collider` và
  `m-chest-water`. Ở cả ba, khi tắt cờ model đều đổi lực bắn xu thành số âm.
- **Bật cờ thì từ giải được thành trượt (1 cặp):** FrogNano `a1-chest-coin-ref`. Cả 2 lần thử đều dừng vì model trả về
  lời gọi tool có XML lỗi (`llm_query_error`), nên không có gì để chấm. Chưa có cách nào biết lỗi này có do cờ hay không.
- **Các lỗi còn lại khi bật cờ là kiểu khác.** 4 trạng thái giải sạch nhưng vẫn bị bắt lỗi đều trượt
  `Chests_SprayCoinsAsDesigned`, nhưng không phải vì lực bắn xu. Ví dụ:
  - đổi tên tham số Animator `Open` thành `IsOpen` và gọi thêm `OnChestOpened()`;
  - thêm một `Rigidbody2D` vào rương;
  - xoá collider của xu.

  Đây là các lần sửa lan sang phần khác mà bộ chấm cũ không kiểm tra, không còn do câu gợi ý sai.
- **Giới hạn:**
  - Mỗi task chỉ chạy 1 seed.
  - 11 task được chọn vì có dòng gợi ý rương, nên kết quả không đại diện cho cả bộ 30 task.
  - Hai episode cùng seed còn có thể tách nhau vì giá trị rác ở `Animator.bodyRotation`.
  - Episode bị lỗi XML được tính là trượt.
- **Kết luận:** sửa phần xử lý văn bản của bộ định vị không làm model giỏi hơn trong việc tìm lỗi. Nó chỉ bỏ một câu
  gợi ý sai. Nhưng với model 4B, chỉ riêng việc đó đã giúp model không còn đổi lực bắn xu thành số âm, và số lời giải
  sạch thật sự tăng từ 8 lên 13 trên 22. Bật cờ trong thí nghiệm chính vẫn là quyết định của chủ dự án.

## 8. A2 + cờ trên cả 30 task test (2026-12-21)

- **Thiết kế** (phần mở rộng trong `phase0/runs/nlp-live-2026-12-20/README.md`, viết trước khi chạy):
  - Chạy arm bật cờ trên 19 task test còn lại, với 2 model, tổng 38 episode. Cả 38 đều chạy xong và qua bước kiểm tra cờ.
  - 11 task của mục 7 dùng lại kết quả arm bật hôm trước.
  - Nhánh so sánh là các run A2 đã ghi ngày 2026-12-14 (`ex/q-a2`, `ex/f-a2`): cùng cấu hình, cùng seed, chỉ không có cờ.
  - Đây là bảng mô tả, không có quy tắc quyết định mới.
- **Chấm:** mọi trạng thái cuối của arm bật được chấm lại bằng bộ test mạnh. Trạng thái của A2 gốc đã được chấm trong
  `phase0/runs/mutation-2026-12-19/`. Script tổng hợp là `analyze_full30.py`.

| | Qwen A2 | Qwen A2 + cờ | FrogNano A2 | FrogNano A2 + cờ |
|---|---|---|---|---|
| Giải sạch (bộ chấm cũ) | 19 | 21 | 20 | 20 |
| **Sạch thật** (bộ test mạnh cũng không bắt lỗi) | **15** | **19** | **14** | **16** |
| Giải sạch nhưng bộ test mạnh bắt lỗi | 4 | 2 | 6 | 4 |
| Đổi lực bắn xu thành số âm | 5 | 0 | 7 | 0 |

- **Thêm được và mất đi (theo "sạch thật"):**
  - Qwen thêm 4 task: `a1-chest-coin-ref`, `a4-chest-trigger`, `c3-reset-event`, `c3-score-event`. Không mất task nào.
  - FrogNano thêm 5 task: `a4-chest-trigger`, `a5-chest-event`, `c3-terrain-reset`, `c4-chest-ignore`,
    `m-start-water-coin`. Mất 3 task: `a1-saw-collider`, `a1-spike-collider`, `a4-saw-inactive`.
- **So với các phiên bản khác (sạch thật trên 30 task, Qwen/FrogNano):** A0 5/–, A1 11/13, A2 15/14,
  **A2 + cờ 19/16**, v4 21/24, v5 27/26.
- **Giới hạn:**
  - Nhánh so sánh chạy khác ngày, nên một phần khác biệt có thể do giá trị rác ở `Animator.bodyRotation`, không do cờ.
  - Mỗi task chỉ có 1 seed.
  - Các task không có dòng gợi ý rương vẫn có thể đổi kết quả, vì cờ cũng đổi cách xếp hạng (M, S, B).

## 9. Cờ trên nền v5 (2026-12-21)

- **Offline** (`phase0/runs/nlp-v5-offline-2026-12-21/`), arm V5T = v5 + T. Trên 45 task eval:
  - hit@5 tăng từ 21 lên 22, hit@1 giữ 15;
  - số task có gợi ý sai giảm từ 15 xuống 13;
  - mất 1 task (`rr-ho-a3-gravity-ovr`).

  Kết quả qua quy tắc, nhưng sát ngưỡng. Kiểm tra trùng khớp giữa cờ thật và arm offline: 5/5 task.
- **Live** (`phase0/runs/nlp-live-v5-2026-12-21/`, đăng ký trước):
  - 5 task mà top-5 của V5T khác V5, × 2 model × 2 arm, tổng 20 episode, không episode nào lỗi.
  - Mọi trạng thái cuối được chấm lại bằng bộ test mạnh.

| | Qwen tắt | Qwen bật | FrogNano tắt | FrogNano bật | Gộp tắt | Gộp bật |
|---|---|---|---|---|---|---|
| Giải sạch (bộ chấm cũ) | 3 | 3 | 5 | 5 | **8** | **8** |
| Sạch thật | 3 | 3 | 4 | 3 | **7** | **6** |

- **Các cặp đổi kết quả:**
  - Qwen `c1-move-spd`: trượt khi tắt cờ, giải sạch thật khi bật.
  - Qwen `a1-saw-collider`: giải sạch thật khi tắt cờ, trượt khi bật.
  - FrogNano `c1-move-spd`: khi bật cờ vẫn giải sạch theo bộ chấm cũ, nhưng bộ test mạnh bắt lỗi.
- **Số bước trung bình:** tắt cờ 20,9, bật cờ 29,5. Phần tăng chủ yếu ở FrogNano.
- **Kết luận theo quy tắc đăng ký trước: cờ không được ủng hộ cho v5.**
  - Điều kiện là số sạch thật ở arm bật ≥ arm tắt + 1. Kết quả thực tế là 6 so với 7.
  - Với 10 cặp và 1 seed, chênh 1 cặp nằm trong nhiễu. Kết luận đúng là "không thấy lợi ích trên v5".
  - Điều này khớp với nguyên nhân đã biết: v5 tự chặn câu gợi ý rương sai bằng `shared_anomalies`. Phần còn lại của cờ
    (M, S, B) chỉ đổi thứ hạng rất ít.
- **Hướng tiếp theo cho v5** không nằm ở bộ định vị. Trong 8 lần v5 thất bại có 3 lần model đã sửa đúng, rồi tự sửa
  thêm và làm hỏng lại chỗ đã sửa (`Ý tưởng giúp model giải tốt hơn.md`). v5 đã có `new_failure_note`, liệt kê mọi
  thay đổi khi xuất hiện test trượt mới. Bước tiếp theo, chưa làm: kiểm tra offline trên các quỹ đạo v5 xem ghi chú này
  đã hiện ở 3 ca đó chưa, và vì sao model bỏ qua.
