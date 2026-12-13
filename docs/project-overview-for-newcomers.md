# Unity-EvoHarness: giải thích cho người mới

*Bản cập nhật ngày 2026-12-13. Tài liệu viết cho người chưa biết gì về dự án. Đọc từ trên xuống, mỗi phần dựa trên phần
trước. Cuối tài liệu có bảng thuật ngữ.*

---

## 0. Dự án này làm gì? (đọc 1 phút)

Ngày nay có những chương trình AI tự sửa lỗi phần mềm: AI tự đọc code, tự sửa, rồi tự chạy thử. Các AI mạnh nhất rất lớn,
đắt và phải chạy trên máy chủ của công ty khác. Dự án này hỏi:

> **Với một AI nhỏ (dưới 6 tỉ tham số, chạy được trên máy tính cá nhân), khi nó sửa lỗi một game Unity, ta nên cho nó xem
> loại thông tin nào sau mỗi lần chạy thử để nó sửa lỗi tốt nhất?**

Ta không làm AI thông minh hơn. Ta thay đổi **cách nói chuyện với AI** và **công cụ đưa cho AI**, rồi đo xem cách nào giúp
nó sửa được nhiều lỗi hơn. Phần bao quanh AI đó gọi là **harness**. Tên dự án, Unity-EvoHarness, nghĩa là harness cho
Unity.

---

## 1. Ba khái niệm nền

### 1.1 Coding agent: AI làm việc theo vòng lặp

Một **coding agent** là một mô hình ngôn ngữ (LLM) được đặt vào một vòng lặp:

```
Đề bài (báo lỗi) ──► AI nghĩ ──► AI chọn một hành động (đọc file, tìm kiếm, sửa, chạy test)
                       ▲                                   │
                       └──────── kết quả hành động ◄────────┘
```

Mỗi vòng là một **lượt** (turn). Agent làm tới khi tự tuyên bố "xong" hoặc hết số lượt cho phép (ở đây là 50). Toàn bộ quá
trình đó gọi là một **episode**. Ví dụ một episode thành công, rút gọn:

1. Đọc báo lỗi: "Nhân vật nhảy thấp hơn trước."
2. Chạy test: thấy test "nhảy đủ cao" bị trượt, độ cao đo được 1,6 trong khi cần 4,2–5,4.
3. Đọc file `RedCharacter.cs`, thấy lực nhảy lấy từ biến `m_JumpStrength`.
4. Tìm chỗ đặt giá trị biến đó, sửa nó.
5. Chạy test lại: toàn bộ xanh. Tuyên bố xong.

### 1.2 Harness: mọi thứ bao quanh AI

So sánh dễ hiểu: **AI là người thợ, harness là xưởng làm việc.** Harness quyết định:
- thợ có những **dụng cụ** (tool) nào: đọc file, sửa file, chạy test…;
- kết quả của mỗi dụng cụ được **trình bày** ra sao, ví dụ kết quả test hiện đầy đủ hay chỉ "đạt/trượt";
- thợ được làm **bao nhiêu lượt**, mỗi lượt được nghĩ dài bao nhiêu;
- khi thợ **bị kẹt** (nghĩ vòng vo mãi) thì xử lý thế nào.

Harness quan trọng hơn ta tưởng. Paper FrogNano (Microsoft, 2026) báo cáo rằng chỉ đổi harness, cùng một AI nhỏ
(Qwen3.5-4B) đã tăng từ 8,3% lên 37,2% số lỗi sửa được trên bộ chuẩn SWE-bench Verified. Với AI nhỏ, harness có thể quyết
định thành bại.

### 1.3 Vì sao chọn AI nhỏ?

AI nhỏ (4 tỉ tham số, viết tắt 4B) chạy được trên một card đồ hoạ cá nhân. Nó rẻ, riêng tư, không cần internet. Nhưng nó
yếu hơn, dễ lạc hướng, dễ quên. Vì vậy với AI nhỏ, harness tốt hay xấu tạo ra khác biệt lớn nhất, và đó là chỗ đáng nghiên
cứu.

---

## 2. Vì sao game Unity khó hơn phần mềm thường?

Unity là công cụ làm game phổ biến. Sửa lỗi game Unity khó hơn sửa lỗi phần mềm thường ở hai điểm.

### 2.1 Game chạy được vẫn có thể sai

Một chương trình thường "đúng" khi nó biên dịch được và cho ra đúng kết quả. Một game có thể biên dịch hoàn hảo mà nhân vật
vẫn nhảy quá thấp, rương rơi sai số xu, hay gai không giết được nhân vật. Muốn biết đúng sai, phải **chạy game và quan sát**.
Dự án dùng **test PlayMode**: test tự chơi game trong vài giây và kiểm tra luật chơi.

### 2.2 Nhiều lỗi nằm trong dữ liệu (asset), không nằm trong code

Trong Unity, rất nhiều thứ không nằm trong code C#. Chúng nằm trong các file dữ liệu gọi là **asset**:
- **Prefab:** "khuôn mẫu" của một đối tượng, ví dụ khuôn nhân vật `RedRunner.prefab` ghi lực nhảy bằng 12.
- **Scene:** một màn chơi, ví dụ `Play.unity`, chứa các đối tượng đặt từ khuôn.

Các file này là văn bản dạng YAML, nhưng rất dài: `Play.unity` có 60 737 dòng. AI phải tìm đúng một dòng trong đó.

### 2.3 Cái bẫy quan trọng nhất: giá trị có ba tầng

Một giá trị như lực nhảy có thể được đặt ở **ba chỗ**, và chỗ ở tầng trên **thắng**. Các con số dưới đây chỉ là ví dụ
minh hoạ:

```
Tầng 3: Ghi đè trong scene (override)     m_JumpStrength = 8    ◄── giá trị thật khi chơi
Tầng 2: Khuôn prefab                      m_JumpStrength = 12
Tầng 1: Giá trị mặc định trong code C#    m_JumpStrength = 10
```

Nếu lỗi nằm ở tầng 3 (scene ghi đè giá trị sai), thì AI sửa code (tầng 1) hay sửa khuôn (tầng 2) đều **vô ích**. Dữ liệu
của ta cho thấy AI nhỏ mắc đúng bẫy này:
- Ở lỗi `a3-max-override`, cả 6 lần chạy của Qwen đều sửa file code `RedCharacter.cs`, mỗi lần 10–17 lần sửa. Lần nào cũng
  thất bại, vì lỗi nằm ở tầng ghi đè trong scene.
- Họ lỗi "ghi đè trong scene" (A3) chỉ được sửa đúng 4/36 lần (11%), trong khi lỗi nằm trong code được sửa đúng 56–61%.

**Đây là lý do có hướng nghiên cứu trung tâm:** chỉ cho AI biết giá trị lúc chạy game đến từ tầng nào, file nào, dòng nào.
Hướng này được gọi là **Runtime-to-Asset Mapping**.

---

## 3. Câu hỏi nghiên cứu và thiết kế thí nghiệm

### 3.1 Biến ta thay đổi: năm điều kiện phản hồi F0–F4

Sau mỗi lần AI chạy test, harness trả lại kết quả. Ta có năm cách trả lại, mỗi cách **thêm đúng một lớp thông tin** so với
cách trước. Ví dụ minh hoạ cho cùng một lần test trượt (lỗi nhảy thấp):

| Điều kiện | AI nhận được (minh hoạ) |
|---|---|
| **F0** | `FAIL` (chỉ đạt hoặc trượt) |
| **F1** | Log thô: "Expected rise ≥ 4.2; actual 1.596", kèm stack trace và console |
| **F2** | Phản ví dụ có cấu trúc 3 trường: điều kiện bị vi phạm ("nhảy không đủ cao"), mong đợi so với thực tế (4,2–5,4 so với 1,596), thời điểm (tick 40) |
| **F3** | F2 + "Có thể lỗi ở: `RedCharacter.Jump` (RedCharacter.cs:449)…", tức là gợi ý chỉ trong code |
| **F4** | F2 + "Có thể lỗi ở: `Play.unity`, ghi đè `m_JumpStrength` của RedRunner…", tức là gợi ý xuyên cả code và asset |

**F3 và F4 tìm chỗ lỗi bằng cách nào?** Harness dựng một "bản đồ" nối code và asset: class nào dùng field nào, prefab nào
chứa component nào, scene ghi đè gì. Sau đó nó lan từ các từ khoá trong phản ví dụ ra khắp bản đồ, theo kiểu PageRank, để
xếp hạng chỗ nghi ngờ nhất. F3 chỉ được đi trong phần code. F4 được đi cả phần asset.

**Quy tắc vàng:** năm điều kiện **chỉ khác nhau ở nội dung trả về của `run_tests`**. Mọi thứ khác giữ y hệt: cùng AI, cùng
dụng cụ, cùng số lượt. Nhờ vậy, nếu kết quả khác nhau thì ta biết là do cách phản hồi, không phải do thứ khác.

### 3.2 Bốn giả thuyết

Cả bốn đều có thể bị bác bỏ. Kết quả âm vẫn được báo cáo.

- **H0 (giả thuyết "không"):** phản hồi có cấu trúc không giúp gì: F2 không hơn F1. Một công trình năm 2026 cho rằng phản
  hồi chi tiết có khi còn hại, nên ta phải kiểm.
- **H1:** với lỗi asset, F4 **chỉ đúng chỗ lỗi** nhiều hơn F3.
- **H2:** với lỗi asset, F4 giúp **sửa thành công** nhiều hơn F3; với lỗi chỉ trong code thì F3 và F4 như nhau.
- **H3:** AI càng nhỏ thì cách trình bày phản hồi càng ảnh hưởng mạnh.

**Câu hỏi phụ:** sức mạnh của AI đến từ **kích thước** hay từ **cách huấn luyện thêm** (post-training)? Ta so hai AI cùng
kích thước, cùng "bộ não gốc", chỉ khác ở chỗ một bản đã được huấn luyện thêm cho việc sửa lỗi.

### 3.3 Các AI được chọn (chốt ngày 2026-12-13)

Bộ model là **họ Qwen3.5**, để so sánh được sạch:

| Model | Vai trò | Vì sao |
|---|---|---|
| **Qwen3.5-4B** | Model chính | Nhanh, ổn định, chạy test thường xuyên |
| **FrogNano-4B** | Đối chứng "huấn luyện thêm" | Chính là Qwen3.5-4B được Microsoft huấn luyện thêm bằng RL cho việc sửa lỗi; cùng bộ não gốc, cùng cách đọc chữ |
| ~~Qwen3.5-2B~~ | ~~Đối chứng "kích thước" (H3)~~ | **Đã loại (2026-12-13):** thăm dò chỉ sửa được 1/12 task, dưới ngưỡng 2/12 đặt trước |

Vì AI 2B quá yếu để sửa được lỗi trong game này, H3 được báo cáo là "chạm sàn": ở độ khó của RedRunner, model nhỏ hơn
không làm được gì, nên không đo được cách trình bày phản hồi ảnh hưởng tới nó ra sao. Đây cũng là một kết quả, không
phải là H3 sai.

Spark-X2.6-4B (một AI suy luận khác họ) đã được thử, nhưng bị rút khỏi thí nghiệm chính, vì bốn lý do:
- nó cũng là 4B, nên không giúp gì cho H3;
- nó khác họ, nên so sánh bị nhiễu;
- mỗi lần chạy tốn gấp khoảng 3 lần Qwen;
- nó hiếm khi chạy test, nên phản hồi F gần như không tới được nó.

Dữ liệu của nó được giữ lại làm một nghiên cứu trường hợp.

---

## 4. Làm sao đo cho công bằng?

Đây là phần "tư duy khoa học" của dự án. Mỗi nguyên tắc dưới đây chặn một kiểu tự lừa mình.

### 4.1 Bộ đề có đáp án: tiêm lỗi vào game thật

Ta lấy game mã nguồn mở **RedRunner** (game chạy vô tận 2D, giấy phép MIT), rồi **cố ý tiêm lỗi** vào bằng chương trình
(fault injection). Ví dụ: đổi lực nhảy trong prefab từ 12 xuống 8, hay đổi `y < 0` thành `y < -100` trong code.

Vì ta tự tiêm lỗi nên ta **biết chính xác đáp án**: lỗi ở file nào, field nào. Nhờ đó đo được cả hai việc: AI có chỉ đúng
chỗ không (localization), và AI có sửa đúng không.

Bộ đề có **42 task**, chia hai phần:
- **12 task dev:** dùng để phát triển và chỉnh harness. Gồm 4 họ lỗi: A2 (giá trị sai trong asset), A3 (ghi đè trong scene),
  C1 (logic code sai), C2 (hằng số trong code sai).
- **30 task test:** **khoá kín**, chỉ dùng cho thí nghiệm cuối, với các họ lỗi khác hẳn dev.

### 4.2 Hai bộ test: AI thấy một bộ, giám khảo giữ một bộ

- **Test nhìn thấy (visible):** 14 test PlayMode mà AI được chạy để tự kiểm tra.
- **Test ẩn (hidden):** bộ test kỹ hơn (52 test) mà AI không bao giờ thấy. Giám khảo chỉ dùng nó sau khi AI dừng để chấm
  điểm cuối.

Nhờ vậy AI không thể "học tủ" hay sửa test cho qua. Ta còn kiểm chính bộ test:
- bản lỗi phải trượt;
- lời giải đúng phải đạt;
- **cách sửa gần đúng** (sửa sai tầng, sửa chưa đủ) phải bị từ chối.

Kết quả kiểm: test nhìn thấy từ chối 41/41 cách sửa gần đúng và chấp nhận 33/33 cách sửa đúng thay thế.

### 4.3 Một thay đổi mỗi lần, ghép cặp, lặp lại nhiều lần

- **Ghép cặp:** mỗi task chạy với nhiều **seed** (hạt giống ngẫu nhiên). Hai điều kiện được so trên cùng task, cùng seed.
- **Thống kê:** dùng khoảng tin cậy 95% bằng **bootstrap theo task**. Chênh 1–2 lần trên một task được coi là nhiễu và không
  được diễn giải.
- **Sức mạnh thống kê:** với 12 task × 3 seed, theo từng model ta chỉ phát hiện được khác biệt từ khoảng 23–27 điểm phần
  trăm trở lên. Vì thế thí nghiệm trên dev chỉ là "cổng khả thi". Kết luận chính phải chờ thí nghiệm trên tập test, gộp
  nhiều model.

### 4.4 Chốt luật trước khi nhìn kết quả

Trước mỗi lượt chạy lớn, ta viết sẵn quy tắc quyết định, kiểu "nếu cận dưới khoảng tin cậy lớn hơn −15 điểm thì chọn
phương án A". Sau đó **chỉ đọc kết quả một lần**. Cách này chặn thói quen nhìn kết quả rồi mới đặt luật cho vừa ý.

Các **cổng GO/NO-GO** (`docs/go-no-go-proposal.md`) cũng được đặt trước. Ví dụ: tối đa 30% số thất bại được phép do lỗi của
harness, nếu không thì phải sửa harness trước khi so các điều kiện F.

### 4.5 Ràng buộc an toàn và kiểm soát

- **Đúng 7 tool Unity cố định, không thêm tool mới.** Code C# do AI viết được Unity trên máy thật biên dịch và chạy, nên
  không mở rộng thêm quyền.
- **Mọi model dùng chung một bộ thông số sinh chữ** (preset sampling).
- **Mỗi model chạy mọi điều kiện F trên cùng một loại phần cứng.**
- **Không bao giờ chỉnh harness dựa trên tập test.**

---

## 5. Hệ thống đã xây

```mermaid
flowchart LR
    T["Task: game RedRunner + lỗi đã tiêm"] --> E["Leaf-Unity (harness)"]
    M["AI nhỏ chạy qua Ollama<br/>(PC hoặc Colab L4)"] <--> E
    E <--> U["Unity Editor thật<br/>(7 tool qua MCP)"]
    E --> R["Trajectory: mọi lượt, mọi lời gọi tool"]
    R --> G["Giám khảo: chạy test ẩn trong Unity<br/>→ clean_success 0 hoặc 1"]
    G --> A["Phân tích: so điều kiện, model, khoảng tin cậy"]
```

- **Leaf:** harness gốc của Microsoft (dự án FrogNano), cho AI 5 dụng cụ cơ bản: Read, Write, Edit, Glob, Bash. Ta **fork**
  nó và giữ nguyên phần lõi, để "Leaf gốc" trong so sánh đúng là code của tác giả.
- **Leaf-Unity:** phần nhóm thêm vào. Nó nối Leaf với một Unity Editor thật qua MCP, thêm đúng 7 tool Unity (`run_tests`,
  `read_console`, `find_gameobjects`, `manage_prefabs`, `manage_components`, `unity_reflect`, `validate_script`), và cài
  F0–F4.
- **Trợ giúp nhỏ đã thêm:** sau mỗi lần sửa, hiện các dòng vừa sửa; khi sửa trượt, chỉ chỗ giống nhất trong file (C1/C2).
- **Kiểm soát vòng lặp:** xử lý khi AI nghĩ quá dài hoặc lặp lại.
- **Chạy hàng loạt:** `scripts/run_matrix.py` chạy cả ma trận model × điều kiện × task × seed, có thể tiếp tục khi bị gián
  đoạn. Lượt chạy dài dùng Colab L4; hết Colab thì dùng PC.

---

## 6. Hành trình tới nay

| Giai đoạn | Làm gì | Học được gì |
|---|---|---|
| **Phase 0** | Chạy Leaf trên máy cá nhân, kiểm hạ tầng | Đường ống chạy được với AI nhỏ |
| **Coin-arena** (game thử, 10 task) | So Leaf gốc với Leaf-Unity | Leaf-Unity giúp rõ (Qwen 20/30 → 28/30), nhưng task quá dễ, chạm trần, không so được F0–F4 |
| **Bộ task RedRunner** (P3) | Tiêm lỗi, viết test ẩn, kiểm verifier | 42 task đạt chuẩn |
| **P5** (mốc đầu trên RedRunner) | Chạy 2 model × 12 task dev × 3 seed | Nhiều episode chết vì AI nghĩ quá dài (một lượt bị cắt ở 8 192 token) |
| **Các phân tích G0–G5** | Phát lại từng trạng thái để thử các cách kiểm soát nghĩ | Che bớt ngữ cảnh làm AI nghĩ ngắn hơn, nhưng lại phải đọc lại |
| **Loop pilot** (144 episode) | So "không trần nghĩ" với "trần nghĩ theo pha" (`cap_p95`) | Spark tăng mạnh (8 → 17/36), Qwen giảm nhẹ (18 → 15/36). Trượt cổng 2 (mục 7) |
| **Phân tích thất bại và phản biện** | Phân tích sâu từng episode, đối chiếu ba nguồn | Rút ra các bài học ở mục 7 |
| **Chốt bộ model** | Chọn họ Qwen3.5 | Tiết kiệm khoảng một nửa giờ máy, so sánh sạch hơn |

---

## 7. Những điều quan trọng nhất đã học

1. **Giám khảo không sai: AI thất bại vì không tìm ra lời giải, không phải vì tưởng nhầm là đã xong.** Ở cả 144 episode,
   test nhìn thấy xanh khi và chỉ khi giám khảo chấm đạt.
2. **Tìm đúng file không phải phần khó, biến nó thành một lần sửa đúng mới khó.** AI thường chạm đúng file lỗi ngay trong
   vài lượt đầu.
3. **Hai kiểu hỏng ngược nhau:**
   - **Spark "nghĩ mãi không dám sửa"** (analysis paralysis): tìm đúng file 36/36 lần nhưng 14/36 lần không sửa gì cả.
     Ngữ cảnh càng dài, nó càng nghĩ dài, nên càng chậm.
   - **Qwen "sửa vội, sửa nhầm tầng"**: sửa sớm, nhưng hay sửa nhầm tầng hoặc thử giá trị kiểu dò mò.
4. **Bẫy ba tầng của Unity là điểm yếu lớn nhất,** và F4 nhắm đúng vào đó. Chạy thử offline trên dev, F4 đưa đúng chỗ ghi
   đè lên đầu danh sách ở cả 3 task A3, còn F3 thì không. Nhưng tập test hiện **không có** lỗi ghi đè trong scene, nên cần
   thêm một nhóm task riêng để kiểm điều này.
5. **F4 không phải lúc nào cũng tốt.** Ở một lỗi code (`c2-chest-range`), F4 chỉ nhầm sang một field của prefab. Ta ghi
   trước điều này thành một dự đoán, không chỉnh F4 cho vừa dữ liệu dev.
6. **Thống kê có giới hạn.** Cần nhiều task và gộp model để thấy được khác biệt dưới 10–15 điểm.

**Vì sao trượt cổng 2?**
- **Quá nhiều thất bại do harness:** Spark kẹt, và cơ chế "ép quyết định khi tắt nghĩ" của `cap_p95` không gỡ được kẹt;
  231/236 lần ép, Spark chỉ dò tiếp.
- **Thông lượng:** mỗi episode quá chậm so với ngưỡng 300 giây, đặt ra khi ngân sách còn là ràng buộc.

---

## 8. Kế hoạch tiếp theo (rút gọn)

1. **Chủ dự án ký bản định nghĩa chốt trước** (`docs/reports/a2-predefinitions-draft-2026-12-13.md`):
   - cổng 2 mới;
   - cách đo H1 có thêm một baseline đơn giản;
   - biên độ "tương đương" cho H2;
   - **quy tắc dừng: harness v2 là lần chỉnh cuối.**
2. **Thăm dò sàn** FrogNano-4B và Qwen3.5-2B (xong 2026-12-13):
   - FrogNano-4B sửa được 7/12 task, ngang Qwen3.5-4B;
   - Qwen-2B chỉ sửa được 1/12, dưới ngưỡng 2/12, nên bị loại.
3. **Harness v2.** Ba sửa đổi chung cho mọi điều kiện F:
   - chạy test một lần trước lượt đầu, để AI nào cũng nhận phản hồi ngay;
   - tự áp lần sửa khi chỉ lệch thụt dòng (86% lần sửa trượt là do khoảng trắng);
   - chỉ chặn khi AI thật sự lặp, không cắt nghĩ bình thường.

   Chạy pilot v2 với hai model còn lại (Qwen3.5-4B và FrogNano-4B), rồi **khoá harness**.
4. **Sinh thêm nhóm task "ghi đè trong scene"** giữ riêng, để kiểm được bẫy ba tầng ngoài dev.
5. **Step 11:** thử F0–F4 trên 12 task dev (cổng khả thi).
6. **Ngay trước Step 12:** chạy offline bộ chỉ chỗ lỗi F3/F4 một lần trên tập test (đo H1). **Step 12:** thí nghiệm chính
   trên tập test.
7. **Mở rộng sau** (tuỳ chọn): fine-tune AI trên task sinh mới (không bao giờ dùng task dev hay test), và nhánh "thử lại tới
   khi xanh".

---

## 9. Tư duy cốt lõi của dự án (nếu chỉ nhớ một phần, hãy nhớ phần này)

1. **Harness là đối tượng nghiên cứu, không phải AI.** Ta không làm AI giỏi hơn. Ta tìm cách "nói chuyện" và "trao dụng cụ"
   sao cho AI nhỏ làm việc tốt nhất.
2. **Thay đổi một thứ mỗi lần.** F0–F4 chỉ khác nhau ở kết quả `run_tests`. Mọi so sánh khác cũng giữ nguyên tất cả trừ một
   biến.
3. **Biết đáp án trước.** Lỗi được tiêm có chủ đích, nên đo được cả "chỉ đúng chỗ" lẫn "sửa đúng".
4. **Giám khảo độc lập và kín.** Test ẩn không bao giờ nằm trong tầm với của AI.
5. **Chốt luật trước, đọc kết quả một lần.** Kết quả âm vẫn là kết quả.
6. **Giữ tập test "mù".** Mọi việc chỉnh sửa chỉ làm trên dev.
7. **Phân biệt lỗi của AI với lỗi của harness.** Nếu phần lớn thất bại là do harness, so sánh F0–F4 sẽ đo harness chứ không
   đo dạng phản hồi. Vì vậy phải sửa harness trước.
8. **Mọi con số phải đo được, không ước đoán.** Chỗ nào là ước lượng thì ghi rõ là ước lượng.
9. **Đơn vị phân tích là task, không phải episode.** Ba lần chạy cùng một task không phải ba bằng chứng độc lập.

---

## 10. Thuật ngữ

| Thuật ngữ | Nghĩa |
|---|---|
| **LLM / model / AI** | Mô hình ngôn ngữ lớn sinh ra chữ, ở đây là các model 2–4 tỉ tham số |
| **4B, 2B** | 4 tỉ, 2 tỉ tham số (kích thước model) |
| **Coding agent** | LLM đặt trong vòng lặp: nghĩ, gọi tool, xem kết quả, lặp lại |
| **Harness** | Phần khung quanh AI: tool, cách trình bày kết quả, giới hạn, kiểm soát vòng lặp |
| **Leaf / Leaf-Unity** | Harness gốc của FrogNano (Microsoft) / bản mở rộng cho Unity của nhóm |
| **Tool** | Dụng cụ AI gọi được: Read, Edit, Bash, `run_tests`… |
| **Lượt (turn) / episode** | Một vòng nghĩ và hành động / toàn bộ một lần AI giải một task |
| **Seed** | Hạt giống ngẫu nhiên. Cùng task, khác seed thì AI đi đường khác |
| **Task** | Một đề bài: game có một lỗi đã tiêm, kèm báo lỗi |
| **Prefab / Scene / Asset** | Khuôn đối tượng / màn chơi / file dữ liệu của Unity (YAML) |
| **Override (ghi đè)** | Scene đặt lại giá trị khác với khuôn prefab; tầng này thắng |
| **PlayMode test** | Test tự chạy game vài giây rồi kiểm tra luật chơi |
| **Visible / hidden test** | Test AI được chạy / test chỉ giám khảo dùng để chấm |
| **clean_success** | Điểm cuối: 1 nếu đạt mọi test đích và không làm hỏng test khác |
| **F0–F4** | Năm cách trình bày kết quả test cho AI (mục 3.1) |
| **Localization (khoanh vùng)** | Chỉ ra chỗ lỗi: file, hàm, hoặc field |
| **Runtime-to-Asset Mapping** | Ý tưởng của F4: nối hiện tượng lúc chạy game với chỗ trong asset gây ra nó |
| **dev / test split** | Bộ task để phát triển / bộ task khoá kín cho thí nghiệm cuối |
| **Cổng GO/NO-GO** | Tiêu chí đặt trước để quyết định có đi tiếp hay không |
| **Bootstrap, khoảng tin cậy** | Cách ước lượng sai số bằng lấy mẫu lại; cho biết khác biệt có thật hay chỉ là nhiễu |
| **MDE** | Khác biệt nhỏ nhất mà thí nghiệm đủ sức phát hiện |
| **Post-training / fine-tune / RL** | Huấn luyện thêm một model có sẵn cho một việc cụ thể |
| **Ollama, Colab L4** | Phần mềm chạy model trên máy / máy GPU thuê trên Google Colab |
| **Thinking (nghĩ)** | Phần suy luận nội bộ AI viết ra trước khi hành động |

---

## 11. Đọc tiếp ở đâu

| Muốn biết | Đọc |
|---|---|
| Kế hoạch đầy đủ, quyết định đã chốt | `PLAN.md` |
| Tiêu chí GO/NO-GO | `docs/go-no-go-proposal.md` |
| Kết quả loop pilot | `docs/reports/loop-pilot-result-2026-12-12.md` |
| Vì sao thất bại, hướng khắc phục | `docs/reports/failure-analysis-remedies-2026-12-12.md` |
| Đối chiếu ba nguồn, lộ trình mới | `docs/reports/review-synthesis-2026-12-13.md` |
| Bản định nghĩa chờ ký | `docs/reports/a2-predefinitions-draft-2026-12-13.md` |
| Cách viết task và test | `docs/task-test-references.md`, `tasks/redrunner/README.md` |
