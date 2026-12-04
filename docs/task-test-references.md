# Tham khảo cho bộ task và test RedRunner (2026-12-04)

Tài liệu này tổng hợp những gì nên học từ các benchmark, nghiên cứu về bug game và các project Unity có test, trước khi
viết test (P2) và task (P3) của [đề xuất bước 6](task-set-v2-proposal.md). Ba báo cáo gốc, kèm đầy đủ URL và số liệu, nằm ở
`phase0\research\task-test-refs-2026-12-04\` (ngoài repo). Chỗ nào chưa kiểm được thì ghi **chưa kiểm**.

**Nguyên tắc:** chỉ học **cách làm**. Không chép task hay test của repo khác, vì ba lý do:
- task công khai có thể đã nằm trong dữ liệu huấn luyện của model;
- không bộ nào có lỗi asset Unity;
- hidden test phải bám vào keypoint của chính RedRunner.

## Tóm tắt

1. **Khoảng trống hẹp hơn ta tưởng, nhưng vẫn còn.**
   - SWE-game-bench sửa lỗi trên Unity, nhưng dùng issue thật và bản sửa thật, và tài liệu chỉ nói tới file `.cs`.
   - SWE-Game cấy 83 lỗi vào cả script, scene và resource, nhưng trên Godot và không công bố phân loại lỗi.
   - GameFix có pipeline đột biến đảo ngược được, nhưng trên game HTML5.
   - UnityBench-Mini3D chạy trên Unity nhưng chỉ có task làm tính năng.

   Phần còn trống là: lỗi asset cấy vào project **Unity** (prefab, scene, override), có phân loại họ lỗi và có ground
   truth vị trí lỗi để đo khoanh vùng. Đó là chỗ của A1–A5 và của Runtime-to-Asset Mapping.
2. **Cổng kiểm task hiện tại (mục 5 của đề xuất) còn thiếu năm thứ mà các benchmark tốt đều có:**
   - tập test giữ nguyên hành vi (PASS_TO_PASS);
   - chạy lặp cả bản lỗi, không chỉ bản đúng;
   - bản lỗi phải trượt vì assertion do lỗi gây ra, không vì lỗi biên dịch;
   - hidden test phải từ chối các cách sửa gần đúng;
   - mô tả lỗi chỉ nêu triệu chứng.

   Mục 2 đề xuất cổng mới.
3. **Bằng chứng cho các họ lỗi không đều** (mục 3):
   - C1 và C4 có bằng chứng tốt nhất.
   - A2, A4, A5 có bằng chứng mượn từ nghiên cứu cấu hình sai.
   - **A3 (override trong scene) không có nghiên cứu nào ủng hộ trực tiếp.** Đây là họ lỗi do ta đặt ra từ cách Unity
     serialize prefab; báo cáo phải ghi rõ.
   - Có năm loại bug thật mà ta đang thiếu và làm được trên RedRunner.
4. **Viết test theo Unity Test Framework 1.1.33**, bản đi kèm 2022.3 và đúng bản trong `Packages/manifest.json`. Có một bộ
   helper riêng (mục 5) và một bảng kiểm "test công bằng" gồm 8 điểm.
5. **Toán tử đột biến:**
   - Phần code lấy danh mục của Stryker.NET. Danh mục này không có toán tử đổi hằng số hay toán tử thời gian, nên C2 và C4 tự
     viết.
   - Phần asset là các phép sửa YAML có kiểu và đảo ngược được, chia theo cách của ConfErr và SPEX.
   - Ground truth vị trí lỗi lấy từ bản vá ngược.

**Cần chủ dự án quyết:** xem mục 10.

## 1. Nguồn đã đọc

| Nguồn | Học gì | Dùng ở |
|---|---|---|
| SWE-bench (Jimenez và cộng sự, ICLR 2024), https://arxiv.org/abs/2310.06770 và `swebench/harness/grading.py` | Mỗi task có hai tập test: FAIL_TO_PASS (trượt trước khi sửa, đạt sau khi sửa) và PASS_TO_PASS (đạt cả trước lẫn sau). "Giải được" nghĩa là cả hai tập đều đạt. Test thiếu hay bị bỏ qua tính là trượt. Log không đọc được thì tính là lỗi, không tính là đạt. Bản Lite loại các test so khớp nguyên văn thông báo lỗi. | Cổng kiểm, evaluator |
| SWE-bench Verified (OpenAI 2024), https://openai.com/index/introducing-swe-bench-verified/ | Ba người chấm mỗi task trên hai thang 0–3: đề có rõ không, test có công bằng không. Bỏ task nào có điểm từ 2 trở lên. Kết quả là 68,3% trong số 1 699 task bị loại, 61,1% vì test có thể từ chối lời giải đúng. Độ khó chia bốn mức theo thời gian (dưới 15 phút, 15 phút đến 1 giờ, 1–4 giờ, trên 4 giờ). | Duyệt task |
| OpenAI, *Why SWE-bench Verified no longer measures…* (23/02/2026), https://openai.com/index/why-we-no-longer-evaluate-swe-bench-verified/ | Trong 138 task được kiểm lại, 59,4% có lỗi ở test hoặc đề: 35,5% test quá hẹp (đòi một cách cài đặt cụ thể), 18,8% test quá rộng (kiểm thứ đề không yêu cầu). Có bằng chứng model đã thuộc lời giải. *(Đã kiểm lại trên trang.)* | Bảng kiểm test công bằng; giữ hidden test riêng tư |
| SWE-smith (Yang và cộng sự 2025), https://arxiv.org/abs/2504.21798 | Sinh lỗi bằng 13 phép biến đổi AST và bằng cách gộp 2–4 lỗi đã kiểm. Mô tả lỗi do model viết chỉ từ triệu chứng, cấm nêu cách sửa và tên test. Ghi lại mỗi task được sinh bằng cách nào. | Sinh task, mô tả lỗi |
| Defects4J, https://github.com/rjust/defects4j; BugsInPy, https://github.com/soarsmu/BugsInPy | Bản lỗi được dựng bằng cách áp ngược bản vá. Test kích hoạt phải trượt **vì lỗi**, không vì lý do ngẫu nhiên hay thứ tự chạy. Mỗi lỗi lưu `classes.modified`, `tests.trigger`, `tests.relevant`. BugsInPy cần hai người độc lập đồng ý; bất đồng thì bỏ. | Metadata task, ground truth |
| Pearson và cộng sự (ICSE 2017), fault localization trên Defects4J | Lỗi do bỏ sót code có **tập vị trí chấp nhận được**. Hạng của các kỹ thuật khoanh vùng trên lỗi nhân tạo **không dự đoán được** hạng trên lỗi thật. | hit@k, rủi ro |
| Just và cộng sự (FSE 2014), *Are mutants a valid substitute for real faults?* | 73% lỗi thật tương ứng được với mutant của các toán tử thông dụng; 17% không mô hình hoá được. Các toán tử gần lỗi thật nhất: thay toán tử so sánh, thay điều kiện, xoá câu lệnh. | Chọn toán tử, rủi ro |
| Google, *Practical Mutation Testing at Scale*, https://arxiv.org/abs/2102.11378 | "Arid node": chỗ mà đột biến không đáng kiểm (log, cấu hình, bộ nhớ đệm). Không bao giờ đột biến những chỗ đó. | Danh sách asset không đột biến |
| ConfErr (DSN 2008), SPEX (SOSP 2013) | Lỗi cấu hình chia ba nhóm: sai sót nhỏ (gõ nhầm, đổi giá trị), cấu trúc (thiếu, thừa, sai chỗ), vi phạm ràng buộc giữa các tham số. Lỗi được cấy bằng phép sửa trên cây đã parse, không sửa text. | Toán tử asset |
| SWE-game-bench, https://swegamebench.com/documentation.html | Benchmark sửa lỗi trên Unity (2018.4–2022.3, chạy trong container `unityci/editor`). 84 task từ issue GitHub thật trong 9 project; 24 task đã kiểm. Agent chỉ thấy issue. Hidden test NUnit phải trượt trên bản trước khi sửa và đạt với bản sửa thật. Tài liệu không nói tới PASS_TO_PASS, cũng không nói có lỗi asset hay không. | Cổng kiểm cơ bản; so sánh với bộ của ta |
| SWE-Game (Chen và cộng sự 2026), https://arxiv.org/abs/2609.33678 | 247 task trên 41 game Godot, trong đó 83 ca sửa lỗi cấy vào script, scene và resource *(đã kiểm abstract)*. Theo báo cáo nghiên cứu (đọc toàn văn, chưa kiểm lại): mô tả lỗi chỉ nêu triệu chứng người chơi thấy; cấm xoá tính năng hỏng; điểm tính cả phần khôi phục lẫn phần giữ nguyên hành vi. | Mô tả lỗi, PASS_TO_PASS |
| GameXpert-Bench, nhánh GameFix (2026), https://arxiv.org/abs/2608.21833 | Game HTML5 với pipeline đột biến đảo ngược được, xuất `mutation.patch` và `gold.patch`. Cổng cách ly: bản đúng chạy 5 lần liên tiếp không chập chờn; mỗi lỗi phải trượt khi đứng một mình; không lỗi nào che lỗi khác. *(Đã kiểm qua bản tóm tắt trang.)* | Cổng kiểm, task nhiều lỗi |
| GameLogicBench (2026), https://arxiv.org/abs/2609.21562 *(chỉ đọc abstract)* | Evaluator phải chấp nhận các cách cài đặt đúng khác nhau **và** từ chối các mutant thiếu một chức năng. Thiếu bước này thì bài làm sai vẫn đạt. | Cách sửa gần đúng |
| UnityBench-Mini3D (2026), https://arxiv.org/abs/2610.35980 | 77 task Unity, 1 178 milestone test ẩn *(đã kiểm abstract)*. Theo báo cáo nghiên cứu (chưa kiểm lại): test EditMode kiểm trạng thái serialize, test PlayMode kiểm hành vi; bản mẫu phải đạt 100% và bản khởi đầu 0%; reset Library trước khi chấm. | Chia EditMode/PlayMode |
| GameDevBench (ICML 2026), https://arxiv.org/abs/2602.11103 | Kiểm thử trên 41 task: 50% cần sửa nhỏ, 7% có lỗi lớn. Lỗi hay gặp nhất là đề mơ hồ và test kiểm thứ không được yêu cầu. | Duyệt task |
| Truelove và cộng sự (ICSE 2021), https://arxiv.org/abs/2103.03997, dữ liệu https://github.com/truelova/ICSE_2021_UpdateNotes | 12 122 bản sửa bug trong 30 game Steam, 20 loại. Số theo từng loại do ta tự đếm từ CSV (bài chỉ có hình): Value 6,4%, Triggered Event 6,8%, Object Persistence 4,5%, Collision 3,7%. Information, Graphics, UI, Audio và Camera cộng lại 39,3%. | Họ lỗi |
| Lewis và cộng sự (FDG 2010); Butt và cộng sự 2023, https://arxiv.org/abs/2311.16645 | Phân loại theo triệu chứng: tạm thời / không tạm thời, Missing / Extra Game Asset, không tới được vị trí. *(Toàn văn của Lewis chưa đọc; danh mục dựng lại từ các bài trích dẫn.)* | Họ lỗi |
| GlitchBench (CVPR 2024), https://arxiv.org/abs/2312.05291 | 593 ảnh glitch từ 205 game; nhóm vật lý, va chạm và sinh đối tượng chiếm khoảng 71%. Chỉ có triệu chứng, không có nguyên nhân. | Họ lỗi |
| Liu và cộng sự, cấu hình sai (arXiv 2024–2026), https://arxiv.org/abs/2412.11121 | 772 issue. Nhóm "không tìm thấy tài nguyên" chiếm 35%; trong nhóm đó 65% là định danh trỏ vào thứ không tồn tại (khoảng 23% tổng số). Có loại "tuỳ chọn trùng". | Bằng chứng cho A5 và lỗi thừa |
| Yin và cộng sự (SOSP 2011), cấu hình sai | 46–62% lỗi tham số là giá trị hợp lệ nhưng sai; 12–30% là mâu thuẫn giữa các tham số; có loại thiếu thành phần. | Bằng chứng cho A1, A2, A4 |
| Nardone và cộng sự (TOSEM 2023); UnityLint (ICPC 2023) | Smell của Unity: thời gian yếu (đổi transform trong `Update` không nhân `deltaTime`), tìm theo chuỗi hay tag. Có một ví dụ thật: thêm Rigidbody vào prefab, mất ba ngày mới tìm ra. | Bằng chứng cho C4, A5 và lỗi thừa |
| Nusrat và cộng sự (ICSE 2021) | 38,3% bản tối ưu hiệu năng trong project Unity VR có sửa file asset. Đây là số liệu Unity duy nhất về sửa asset, nhưng là về hiệu năng. | Bằng chứng gián tiếp |
| Forward và cộng sự (2024), glitch Mario theo CWE | Nguyên nhân đơn lẻ lớn nhất là dọn dẹp không đủ (14%). | Họ lỗi thiếu |
| Unity Test Framework 1.1, https://docs.unity3d.com/Packages/com.unity.test-framework@1.1/manual/ ; khoá Lost Crypt | Thứ tự setup/teardown, `LogAssert`, `ValueSource`, kiểm bất biến theo thời gian, input giả lập bằng cờ. | Test |
| Boss Room, Netcode for GameObjects (Unity Companion License) | `WaitForSceneLoad` có hạn chờ. Helper "chờ tới khi đúng điều kiện" ghi lại trạng thái **cuối cùng** khi hết hạn: đúng mẫu cho dòng `KEYPOINT_FAILED`. Chỉ học mẫu, không chép code. | Bộ helper test |
| Stryker.NET (Apache-2.0), https://stryker-mutator.io/docs/stryker-net/mutations/ | Danh mục toán tử đột biến C#. Mutant chạy quá giờ tính là bị bắt. Mutant tương đương phải đánh dấu bằng tay kèm lý do. | Toán tử code |
| Google, *Flaky Tests at Google* (2016); Unity Support, *Determinism with 2D Physics* | 16% test của Google có chập chờn ở mức nào đó. Vật lý 2D chỉ tất định trên cùng một máy, khi nạp lại cùng scene và tạo đối tượng theo cùng thứ tự. | Quy tắc tất định |

Project mẫu: không tìm thấy game 2D nào có giấy phép mở và bộ test PlayMode tốt. Open Project 1 không có test. unitystation
có giấy phép AGPL nên chỉ xem ý tưởng. Các repo nhỏ khác không có giấy phép.

## 2. Cổng kiểm task mới

Thay mục 5 của đề xuất bằng danh sách dưới đây. Mục có dấu ★ là mới.

1. **Bản lỗi trượt mọi hidden test đích**, và ★ trượt **vì lỗi gây ra lúc chạy** (assertion, hoặc exception hay log lỗi do
   lỗi gây ra, như với tham chiếu bị xoá), không vì biên dịch hỏng, scene không nạp được hay thứ tự test (Defects4J).
   Evaluator đã tách được lỗi biên dịch; cần thêm phần đọc nguyên nhân trượt trong XML.
2. ★ **Có tập PASS_TO_PASS:** vài hidden test về hành vi lân cận phải đạt trên bản lỗi **và** trên mọi lời giải được chấp
   nhận. Ví dụ, khi task sửa việc nhặt coin, cưa vẫn phải giết nhân vật và nhân vật vẫn chạy được. Cách này chặn kiểu "sửa"
   bằng cách xoá hay tắt hẳn tính năng (SWE-Game, GameFix). "Giải được" = đạt hết FAIL_TO_PASS **và** hết PASS_TO_PASS. Test
   thiếu, bị bỏ qua hoặc XML không đọc được thì tính là trượt hoặc lỗi hạ tầng, không bao giờ tính là đạt.
3. **Lời giải mẫu đạt mọi hidden test**, và lời giải mẫu chính là **bản vá ngược** của phép đột biến (Defects4J, GameFix).
   Mỗi task lưu `fault.patch` và `gold.patch`.
4. **Có ít nhất một lời giải thay thế đúng và đạt.** Ví dụ: sửa override trong scene thay vì sửa trong prefab; sửa
   `isTrigger` thay vì sửa cờ `m_UseOnTriggerEnter2D`.
5. ★ **Có 1–2 cách sửa gần đúng nhưng sai, và hidden test phải trượt với chúng** (GameLogicBench). Ví dụ:
   - thêm kiểm null thay vì nối lại tham chiếu;
   - sửa override trong scene trong khi test sinh prefab từ chỗ khác;
   - tắt component gây chết thay vì sửa điều kiện.
6. **Test nhìn thấy bắt được lỗi** và in `KEYPOINT_FAILED`.
7. **Lời giải mẫu chạy 5 lần cho kết quả giống hệt**, và ★ **bản lỗi cũng chạy 5 lần, trượt giống hệt** (GameFix mới chỉ lặp
   phía bản đúng).
8. ★ **Task nhiều lỗi (M):** mỗi lỗi phải trượt khi đứng một mình, không lỗi nào che lỗi khác, và các chỗ sửa không chồng
   nhau (GameFix).
9. ★ **Mô tả lỗi chỉ nêu triệu chứng người chơi thấy.** Không nêu tên file, GameObject, field hay test (SWE-Game, SWE-smith).
10. ★ **Duyệt bởi hai người độc lập** trên hai thang 0–3 của SWE-bench Verified (đề có đủ rõ không; test có công bằng không).
    Có một điểm từ 2 trở lên thì sửa hoặc bỏ task. Mỗi task còn được gắn một trong bốn mức độ khó theo thời gian. Xem quyết
    định 3 ở mục 10.
11. **Môi trường sạch:** cố định phiên bản Unity, Library từ seed, biên dịch sạch trước khi chấm (evaluator đã làm).

## 3. Họ lỗi: bằng chứng và chỗ thiếu

Các nghiên cứu về bug game phân loại theo **triệu chứng** (người chơi thấy gì). Họ lỗi của ta phân loại theo **vị trí và cơ
chế** (field nào, file nào). Vì vậy bảng dưới chỉ nói triệu chứng nào *khớp với* họ nào; nó không chứng minh nguyên nhân thật
nằm ở asset.

| Họ | Bằng chứng | Mức |
|---|---|---|
| A1 cấu trúc (thiếu) | Yin: thiếu thành phần; Butt: Missing Game Asset; Truelove: Crash 4,8%, Collision 3,7% | vừa (mượn) |
| A2 giá trị | Yin: giá trị hợp lệ nhưng sai, 46–62%; Truelove: Value 6,4% (mẫu nhỏ đọc tay đều là số cân bằng game) | vừa |
| A3 override | **không có nghiên cứu trực tiếp**; suy từ mô hình override của Unity | yếu: phải ghi là giả thuyết của ta |
| A4 nối dây | Yin: mâu thuẫn giữa tham số, 12–30%; SPEX: quan hệ giá trị; GlitchBench: vật lý, va chạm và sinh đối tượng chiếm khoảng 71% glitch | vừa |
| A5 hợp đồng code–asset | Liu: định danh trỏ vào thứ không tồn tại, khoảng 23% tổng số issue; smell "tìm theo chuỗi" | vừa |
| C1 logic | Truelove: Action 9,6%; Lewis: hành động không thực hiện được; SWE-Game: lỗi logic gameplay chiếm đa số | vừa–mạnh |
| C2 giá trị | Lewis: đổi giá trị sai; tràn số, thiếu kiểm biên | yếu–vừa |
| C3 xoá câu lệnh | Mario: dọn dẹp không đủ 14%, thiếu khởi tạo | yếu–vừa (gián tiếp) |
| C4 thời gian | smell "thời gian yếu", 80% người làm nghề cho là nghiêm trọng; UnityLint có luật riêng | vừa: bằng chứng riêng cho Unity mạnh nhất |
| M nhiều chỗ | Yin: 23–61% lỗi dính nhiều tham số; Nusrat: 12% bản sửa đụng cả code lẫn asset | vừa |

**Loại bug thật đang thiếu, làm được trên RedRunner** (chọn từ 16 loại trong báo cáo; mới đọc code, chưa chạy thử):

| Loại | Bằng chứng | Ví dụ trên RedRunner | Gộp vào |
|---|---|---|---|
| Thừa hoặc trùng (lỗi do thêm) | Butt: Extra Game Asset; Liu: tuỳ chọn trùng; ví dụ Rigidbody thêm vào prefab | thêm Rigidbody2D vào prefab coin (coin rơi); một block trùng trong danh sách sinh địa hình | A1, đổi tên thành "cấu trúc: thiếu hoặc thừa" |
| Tham chiếu sai nhưng không null | Yin: hợp lệ nhưng sai | `Chest` trỏ tới prefab coin khác; `PathFollower` dùng sai `PathDefinition` | A1 |
| Giá trị đúng nhưng không có tác dụng | SPEX: phụ thuộc điều khiển | collider đúng nhưng component bị tắt; GameObject inactive trong prefab | A4 |
| Trạng thái không được reset / dọn dẹp thiếu | Mario: 14%; Truelove: Context State 3,1% | bỏ dòng `GameManager.OnReset -= Reset` trong `Mace.OnDestroy`; block chứa chùy bị huỷ khi nhân vật chạy qua, lần reset sau gọi vào đối tượng đã huỷ | C3 |
| Hiển thị thông tin sai | Truelove: Information 14,4%, UI 8,2% | text điểm hay coin không cập nhật, hoặc bám sai thuộc tính | họ mới **I**, hoặc bỏ qua (quyết định 2) |

**Không làm:** lỗi trong `ProjectSettings/` (ma trận va chạm layer, danh sách tag), vì chỉ `Assets/` được chia sẻ với
Editor (ràng buộc 3 của đề xuất). Cũng không làm âm thanh, đồ hoạ và camera: test hành vi khó quan sát mấy thứ này mà không
thành ra kiểm cách cài đặt.

## 4. Toán tử đột biến

**Code (C1–C4).** Lấy từ danh mục Stryker.NET. Không chạy Stryker, vì công cụ này chạy qua `dotnet test`, không qua Unity
PlayMode. Chỉ có 12 task code, nên viết từng đột biến bằng tay theo danh mục, không cần một engine tự động.

| Họ | Toán tử (S = Stryker, U = tự viết) | Ví dụ thật trên RedRunner |
|---|---|---|
| C1 | S: đảo phép so sánh, `&&`↔`\|\|`, phủ định điều kiện, nhánh `?:` cố định. U: đổi tag hay layer được so sánh, đảo kiểm `IsDead` | điều kiện pháp tuyến trong `Spike` (`normal.y < -0.7f`); `m_UseOnTriggerEnter2D && character != null` trong `Coin`; `newX < … + m_GenerateRange` trong `TerrainGenerator` |
| C2 | S: số học, dấu, `+=`↔`-=`, `++`↔`--`. U: đổi hằng số (0, ±1, ×2, ÷2), lệch một ở biên `Random.Range`, `Min`↔`Max`, bỏ `Clamp` | `m_Coin.Value++` thành `--`; biên `Random.Range(m_MinimumCoins, m_MaximumCoins)` |
| C3 | S: xoá câu lệnh hay lời gọi hàm, làm rỗng thân hàm. U: xoá `Destroy`, `SetActive`, `+=`/`-=` event | xoá `Kill(character)`; xoá `velocity.y = m_JumpStrength`; xoá huỷ đăng ký event trong `Mace` |
| C4 | Toàn bộ tự viết: bỏ `* Time.deltaTime`, chuyển logic giữa `Update` và `FixedUpdate`, đọc `GetButtonDown` trong `FixedUpdate`, đổi thời gian chờ | `Saw` quay theo frame (đã có sẵn trong game gốc: phải coi là hành vi gốc, không phải lỗi) |

Quy tắc mượn từ Stryker và Google:
- Mỗi lần chạy Unity có giới hạn thời gian ngoài tiến trình: thời gian gốc × 1,5 cộng một khoảng dư. `[Timeout]` của Unity
  không dừng được vòng lặp vô hạn không yield.
- Mutant không biên dịch được thì loại.
- Mutant nào test không bắt được thì ghi rõ "tương đương" kèm lý do.

**Asset (A1–A5).** Mỗi toán tử là một phép sửa có kiểu trên YAML đã parse (một document theo fileID), luôn sinh kèm bản vá
ngược (ConfErr, GameFix):
- **Sai sót nhỏ:** đổi giá trị field, lật cờ bool, đổi enum.
- **Cấu trúc:** xoá component, đặt tham chiếu thành `{fileID: 0}`, trỏ tham chiếu sang đối tượng khác cùng cấp, thêm
  component thừa, thêm/xoá/sửa `m_Modifications` trong scene, đổi layer hay tag.
- **Vi phạm ràng buộc** (SPEX): giá trị phá ràng buộc mà code ngầm dựa vào, như trigger so với va chạm, `m_RunSpeed` >
  `m_MaxRunSpeed`, hay xoá block khỏi danh sách sinh.

**Danh sách không đột biến** (theo "arid node" của Google): màu sprite, thứ tự vẽ không ảnh hưởng gameplay, âm lượng, field chỉ
dùng trong Editor, particle. Mục đích là tránh mutant tương đương phía asset.

## 5. Cách viết test

**Giới hạn của Unity Test Framework 1.1.33:**
- không có `[RequiresPlayMode]` (bản 2.0 mới có), không có test `async`, không có `-retry` hay `-repeat`;
- `[TestCase]` không dùng được với `[UnityTest]`, phải dùng `ValueSource`;
- timeout mặc định là 180 giây thời gian thực và chỉ được kiểm giữa các lần yield;
- không tin exit code của Unity, đọc XML kết quả (evaluator đã làm vậy).

Việc test tham chiếu tới code game đã giải quyết ở P1: game có asmdef `RedRunner`, CrossPlatformInput và SaveGameFree.

**Bộ helper `RR`** (ta tự thiết kế, học mẫu từ Netcode, Boss Room và Lost Crypt; không chép code):

```csharp
IEnumerator LoadGame(int seed);   // theo công thức trong games/redrunner/TESTABILITY.md, chờ scene nạp xong trong hạn frame
IEnumerator Frames(int n);        // n frame = n × 0,02 s thời gian game
IEnumerator Until(Func<StringBuilder, bool> cond, int maxFrames, string keypoint);
                                  // mỗi lần thử xoá sb; hết hạn thì in KEYPOINT_FAILED <keypoint> frame=<f> <trạng thái cuối>
IEnumerator Always(Func<StringBuilder, bool> inv, int frames, string keypoint);   // bất biến suốt N frame
IEnumerator Tap(string button);   // SetButtonDown, giữ qua ít nhất một frame, SetButtonUp
string Snapshot();                // vị trí, vận tốc, chạm đất, điểm, coin, còn sống, frame
```

Teardown khôi phục mọi trạng thái toàn cục đã đổi: `captureDeltaTime`, `timeScale`, input, `SaveDirectory`, các nút ảo đã
đăng ký. Phải khôi phục về giá trị đã lưu, không đặt cứng về mặc định. Nút ảo đăng ký trùng sẽ sinh `LogError` và làm trượt
test.

**Bảng kiểm "test công bằng"** (mỗi hidden test phải qua hết tám điểm):
1. Chỉ quan sát trạng thái công khai hay người chơi thấy được: điểm, coin, còn sống hay chết, vị trí và vận tốc Rigidbody2D,
   đối tượng còn tồn tại hay đang active. Không đọc field private bằng reflection, không đếm số lần gọi hàm, không so log
   nguyên văn.
2. Kiểm yêu cầu, không kiểm cách cài đặt. Ví dụ "điểm tăng đúng 1 trong N frame", và chấp nhận cả đường trigger lẫn đường va
   chạm.
3. Thời gian có khoảng dư: một cửa sổ `[1, N]` frame với N ít nhất gấp đôi độ trễ của bản gốc.
4. Độ lớn có khoảng dư và chỉ chặn một phía khi có thể: tốc độ ≤ trần + ε; độ cao nhảy ≥ mức tối thiểu.
5. Chỉ điều khiển game qua input và cách đặt đối tượng. Tìm đối tượng theo kiểu component hay tag **có sẵn trong game gốc**.
6. Chạy được với ít nhất hai lời giải đúng (cổng mục 2, điểm 4).
7. Phải bắt được ít nhất một mutant thuộc họ lỗi nó nhắm tới.
8. Test nhìn thấy in một dòng `KEYPOINT_FAILED` gồm trạng thái và ngưỡng mong đợi, không gợi ý sửa dòng nào.

**Quy tắc tất định:**
- đếm frame, không đếm giây;
- mỗi test nạp lại scene với `LoadSceneMode.Single`;
- đặt đối tượng ngay cạnh nhân vật thay vì chạy đến khi tình cờ gặp;
- dùng `ValueSource` với 4–8 seed cố định cho các bất biến, kiểu kiểm thuộc tính mà vẫn tất định;
- một keypoint chỉ được nhận khi bản gốc đạt **20/20** lần chạy.

Các quan hệ metamorphic rẻ, dùng được:
- chạy trái hay chạy phải đều có cùng trần |vx|;
- dời coin đi một đoạn vẫn cho +1;
- bất biến của rương đúng với mọi seed.

**Một điểm phải chốt trong spec:** `Chest` gọi `Random.Range(m_MinimumCoins, m_MaximumCoins)` trên số nguyên, nên biên trên
bị loại. Giá trị serialize trong project của ta khác nhau theo prefab:
- `Chest.prefab`: 5 và 10, tức rơi 5–9 coin;
- `Chest Big.prefab`: 10 và 15;
- `Chest Big Blue.prefab`: 15 và 20;
- rương trong các block `Middle_6`, `Middle_9` và `Middle_14` mang giá trị 4 và 6.

Keypoint kiểm `min ≤ n < max` theo hành vi gốc. Theo mục 5 điểm 4 ("giá trị kỳ vọng không đọc từ asset đang kiểm"), min và
max lấy từ bảng spec theo từng prefab (`Spec.cs`), không đọc từ chính rương. Đọc từ rương thì một lỗi sửa chính các giá trị đó
sẽ không bị bắt. Qua 6 seed, số coin còn phải rơi được cả vào nửa dưới lẫn nửa trên của khoảng; nếu không, lỗi thu hẹp khoảng
sẽ lọt (đã thử với đột biến `m_MaximumCoins` 15 → 12, P2). Đây cũng là chỗ sẵn có cho một đột biến C2 lệch một. Các rương
trong block (4 và 6) chỉ là giá trị khác của bản sao, không phải override, vì block không dùng prefab lồng nhau.

**Một bước vật lý mỗi frame:** tài liệu Unity không nói `captureDeltaTime = 0.02` cùng fixed timestep 0.02 cho đúng một
`FixedUpdate` mỗi frame. Đã đếm ở P2: 221/221 frame trong lúc chạy có đúng một bước; sau màn kết thúc `timeScale` = 0 nên
không có bước nào (`phase0\runs\p2-keypoints-2026-12-04`).

## 6. Ground truth vị trí lỗi và hit@k

- Tự sinh từ bản vá ngược, ở hai mức: file (`.cs`, `.prefab`, `.unity`, `.asset`) và đối tượng (method C#, hoặc document YAML
  gồm fileID và kiểu component).
- Lỗi có nhiều chỗ sửa hợp lệ thì lưu một **tập vị trí chấp nhận được** (Pearson). Ví dụ: override trong scene (sửa ở scene
  hoặc ở prefab); cờ trigger lệch nhau (sửa `m_UseOnTriggerEnter2D` hoặc `isTrigger`).
- hit@k = có ít nhất một vị trí chấp nhận được trong top k. Với task M, báo thêm mức "đủ mọi vị trí" như LocAgent. Hạng bằng
  nhau thì lấy hạng trung bình.
- Metadata mỗi task (học Defects4J và BugsInPy):
  - `fault.patch`, `gold.patch`;
  - `locations` (tập vị trí chấp nhận được);
  - `tests.fail_to_pass`, `tests.pass_to_pass`, `tests.visible`;
  - `family`, `operator`, `difficulty`;
  - `alt_solutions` (lời giải thay thế), `near_misses` (cách sửa gần đúng);
  - điểm duyệt của hai người.

## 7. Mô tả lỗi giao cho agent

Theo SWE-Game và SWE-smith, mô tả lỗi chỉ nêu điều người chơi thấy, ví dụ "chạy qua coin mà số coin không tăng". Không nêu
tên file, GameObject, field, test, cách sửa hay nguyên nhân. Nếu dùng model viết nháp thì phải qua người duyệt (cổng mục 2,
điểm 10). Nên có hai mức đề như GameFix:
- **rõ:** liệt kê đủ triệu chứng;
- **mơ hồ:** chỉ nói "có gì đó sai khi nhặt đồ".

Đề xuất chỉ dùng mức rõ cho thí nghiệm chính, để biến thay đổi duy nhất là mức phản hồi F0–F4.

## 8. Rủi ro cho kết luận (ghi vào báo cáo)

- Lỗi cấy vào không phải lỗi thật. Theo Just 2014, 17% lỗi thật không mô hình hoá được bằng mutant. Theo Pearson 2017, hạng
  của các kỹ thuật khoanh vùng trên lỗi nhân tạo không dự đoán được hạng trên lỗi thật. Kết quả hit@k và F3/F4 vì vậy chỉ
  nói về **lỗi cấy**.
- A3 không có bằng chứng thực nghiệm. Tần suất các họ lỗi là do ta chọn, không theo phân bố thật.
- Một nhóm vừa viết test vừa viết task. Hai người duyệt độc lập và các cách sửa gần đúng là cách giảm thiên lệch này.
- Hidden test phải giữ riêng tư. Không đưa lên repo công khai nào (repo hiện để private).

## 9. Không lấy gì

- Không lấy task từ SWE-bench, SWE-game-bench, SWE-Game, GameFix hay bất kỳ repo issue công khai nào: có nguy cơ model đã thấy, và không có
  lỗi asset Unity.
- Không chép code test của Boss Room, Netcode hay Input System (Unity Companion License), unitystation (AGPL), hay các repo
  không có giấy phép. Chỉ học mẫu thiết kế.
- Không dùng FsCheck. Chưa kiểm được nó có chạy trong Unity không, và `ValueSource` với seed cố định là đủ.

## 10. Quyết định của chủ dự án

**Đã duyệt ngày 2026-12-04:** cả ba quyết định dưới đây theo đề xuất.

1. **Áp dụng cổng kiểm mới ở mục 2** thay cho mục 5 của đề xuất. Đề xuất: có. Cổng mới tốn thêm khoảng nửa ngày ở P3 (viết
   cách sửa gần đúng, chạy lặp bản lỗi).
2. **Họ lỗi.** Đề xuất:
   - mở rộng A1 thành "thiếu hoặc thừa" và thêm "tham chiếu sai nhưng không null";
   - thêm "giá trị không có tác dụng" vào A4;
   - thêm "dọn dẹp thiếu" vào C3;
   - **không** thêm họ hiển thị thông tin (I), để tập trung vào gameplay.

   Cách chia dev/test giữ nguyên.
3. **Người duyệt thứ hai.** SWE-bench Verified dùng ba người, BugsInPy hai người. Ta chỉ có chủ dự án. Đề xuất: người thứ nhất
   là chủ dự án; người thứ hai là một phiên Claude riêng, chỉ được xem mô tả lỗi, test và lời giải, không xem lý do thiết kế.
   Báo cáo ghi rõ người duyệt thứ hai là model.
