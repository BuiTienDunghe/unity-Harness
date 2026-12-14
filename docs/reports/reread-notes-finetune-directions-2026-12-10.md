# Giảm đọc lại và sửa đúng chỗ: fine-tune, sổ ghi chú và giao diện tool (2026-12-10)

Phạm vi: log P5 (72 episode, 2 model) và các trạng thái phát lại của G5. Không chạy model mới.

Các số dưới đây sinh từ những script chỉ đọc log, nằm trong scratchpad của phiên. Script chưa đưa vào repo:
- `reread_p5.py`
- `edit_fail_p5.py`
- `edit_checks_p5.py`
- `edit_distance_p5.py`
- `reread_why.py`

Nguồn tài liệu ngoài được kiểm qua tóm tắt tìm kiếm (trang arXiv, hội nghị hoặc tài liệu của dự án), chưa đọc toàn văn. Danh sách ở cuối báo cáo.

## 0. Tóm tắt

Xếp theo hiệu quả trên chi phí, cho model 4B trong harness này:

1. **Sửa giao diện tool, rẻ nhất:**
   - Edit thành công thì trả kèm đoạn vừa sửa.
   - Edit hỏng thì trả kèm đoạn gần khớp nhất trong file.
   - Hai cách này nhắm vào 48/133 lần đọc lại và 15 lần Edit hỏng của Qwen.
2. **Mask bản 2 cộng sổ ghi chú do harness tự viết, không do model viết.** *(Cập nhật cùng ngày: phân tích offline ở
   `mask-v2-offline-2026-12-10.md` cho thấy ghim file không giữ được phần tiết kiệm, và đọc lại dưới mask phần lớn không do
   nội dung bị che. Mục này không còn đứng thứ hai.)*
   - Mask bản 2 giữ lại tập file đang làm việc.
   - Sổ ghi chú chỉ ghi lại điều tool đã cho model thấy.
   - Cả hai thử được trên đúng 154 trạng thái G5, không cần Unity.
3. **Fine-tune:** trần cao nhất nhưng đắt nhất, và đổi câu hỏi nghiên cứu. Mọi bằng chứng hiện có đều ở model từ 7B trở lên, trên Python và SWE-bench. Chưa có kết quả nào ở 4B hay trên asset Unity.

Đọc lại không phải nguyên nhân thất bại chính. Ở P5, 16/21 thất bại của Qwen và 20/23 thất bại của Spark kết thúc bằng một lượt nghĩ bị cắt. Pilot loop với `cap_p95` vẫn là việc đầu tiên.

## 1. Đọc lại đến từ đâu (P5, không che gì)

Ở đây chia các lần đọc lại thành ba nhóm không chồng nhau. Cách đếm này thay cho cách đếm 47 / 13 / ~70 nêu trước đó, vốn có chồng nhau.

| | Qwen3.5-4B | Spark-X2.6-4B |
|---|---|---|
| Lần Read | 429 | 392 |
| Read có `offset`/`limit` (đọc một đoạn) | 124 (29%) | 82 (21%) |
| Đọc lại file đã đọc trong cùng episode | 133 (31%) | 62 (16%) |
| … A: sau khi chính model sửa thành công file đó | 36 | 8 |
| … B: trong 2 lời gọi sau một Edit hỏng của file đó | 12 | 1 |
| … C: file không đổi, không có Edit hỏng ngay trước | 85 | 53 |
| Đọc lại trúng file lỗi, so với tỷ lệ của mọi lần đọc | 40% so với 19% | 32% so với 10% |

Lần Edit hỏng:

| | Qwen | Spark |
|---|---|---|
| Edit / hỏng ("old_string was not found") | 84 / 15 | 17 / 2 |
| Hỏng mà `old_string` khớp lần Read gần nhất nếu bỏ qua khoảng trắng | 8 | 0 |
| Hỏng vì đoạn chữ không có trong file (viết lại theo trí nhớ hoặc thiếu) | 6 | 2 (khối 15 dòng, từng dòng có nhưng cả khối không khớp) |
| Hỏng khi chưa từng đọc file | 1 | 0 |
| Sau khi hỏng, đọc lại đúng file trong 2 lời gọi | 13/15 | 1/2 |

Khoảng cách từ lần Read gần nhất tới lần Edit, ở Qwen:
- Tỷ lệ hỏng là 2/25 khi khoảng cách dưới 2k token, và 12/56 khi từ 2k token trở lên.
- Chiều đó khớp với "càng xa càng khó chép đúng". Nhưng mẫu nhỏ, chưa có ý nghĩa thống kê, và vẫn có 3/24 lần hỏng ngay sau lần Read.

Dưới mask bản 1 của G5:
- 44–52% lượt chuyển thành đọc lại kết quả vừa bị che.
- Chỉ 7/34 (Qwen) và 8/37 (Spark) lần đọc lại đó nhắm vào file lỗi.
- Số lượt Edit của Qwen giảm từ 19 xuống 4.

## 2. Tách bài toán thành bốn năng lực

| Năng lực | Câu hỏi model phải trả lời | Dấu hiệu trong P5 | Nhóm cách giải |
|---|---|---|---|
| Định vị | Đọc và sửa file hay symbol nào | 52% reasoning của Qwen và 92% của Spark nằm trước lượt điều hướng | F3/F4 (đã có), sổ ghi chú, fine-tune định vị |
| Chép đúng | `old_string` khớp từng ký tự | 15 Edit hỏng, 8 lần chỉ lệch khoảng trắng | Edit hỏng trả kèm đoạn gần khớp |
| Biết trạng thái | File đã đổi sau lần sửa chưa | 36 lần đọc lại sau khi tự sửa | Edit trả kèm đoạn mới, sổ ghi chú ghi lần sửa |
| Nhớ điều đã biết | Đã đọc gì, ở đâu, đã loại giả thuyết nào | 85 lần đọc lại file không đổi | Sổ ghi chú; mask bản 2 chỉ giữ bản đọc mới nhất |

Mỗi cách giải nhắm vào năng lực khác nhau. Không cách nào giải được cả bốn. Đặc biệt, ghi chú không thay được việc có nguyên văn đoạn code ngay trước khi Edit.

## 3. Vì sao model nhỏ đọc lại: các giả thuyết

1. **Tool không cho thấy trạng thái mới.** `_edit` của Leaf chỉ trả "Edited X (1 replacement)". Muốn sửa tiếp, model buộc phải đọc lại (nhóm A). Đây là nguyên nhân chắc chắn nhất, vì nó đến từ chính code.
2. **Chép nguyên văn khó.** Trung vị `old_string` của Qwen chỉ 2 dòng, vậy mà 8/15 lần hỏng lệch khoảng trắng (thụt lề, tab). Đọc lại ngay trước khi sửa là cách model tự bảo vệ.
3. **Thói quen kiểm lại trước khi làm.** 44/84 lần Edit của Qwen có một lần Read đúng file đó trong 3 lời gọi trước.
   - Giả thuyết: model học thói quen này từ dữ liệu huấn luyện agent, vì nhiều scaffold yêu cầu đọc file trước khi sửa.
   - Chưa kiểm.
4. **Kiến trúc (giả thuyết yếu, có bằng chứng ngược).**
   - Qwen3.5-4B có 24 lớp attention tuyến tính và 8 lớp attention đầy đủ. Spark có 27 lớp cửa sổ trượt 512 và 9 lớp đầy đủ.
   - Lý thuyết cho thấy mô hình có trạng thái cố định chép chuỗi dài kém hơn transformer (Jelassi et al., 2024; Arora et al., 2023).
   - Nhưng nghiên cứu về mô hình lai cho thấy tỷ lệ 3:1 đến 6:1 đã đạt khả năng nhớ gần mức transformer. Qwen ở đúng tỷ lệ 3:1.
   - Số đo theo khoảng cách ở mục 1 cũng yếu. Không dùng giả thuyết này làm lời giải thích chính.

## 4. Hướng A: fine-tune để model biết đọc gì và khi nào dừng

### 4.1 Bằng chứng trên thị trường

| Công trình | Làm gì | Kết quả (theo tóm tắt) | Cỡ, miền |
|---|---|---|---|
| SWE-Gym (Pan et al., 2024) | SFT trên trajectory thành công, cộng bộ chấm (verifier) | 32B: Lite 15,3% (+12,3), Verified 20,6% (+13,6) với 491 trajectory, tăng theo số trajectory; 7B: Lite 10,0% (scaffold Moatless) | Python, 7B–32B |
| SWE-smith (Yang et al., 2025) | Sinh 50k task từ 128 repo, SFT | 32B: 40,2% Verified (+33,4) | Python, 32B |
| SWE-Dev (2025) | SFT agent | 7B: 23,4%; 32B: 36,6% Verified | Python |
| SRFT (JetBrains, 2026) | Giữ cả trajectory thất bại, che loss ở bước sai | RFT +2,4, SRFT +3,7, đạt 32,2% Verified | Qwen2.5-Coder-32B |
| LocAgent (2025) | Đồ thị code cộng fine-tune riêng cho định vị | 32B ngang model đóng, chi phí thấp hơn khoảng 86%; Pass@10 sửa lỗi +12% | 7B, 32B |
| OTC-PO (Wang et al., 2025) | RL thưởng đúng, phạt gọi tool thừa | Giảm tới 68,3% lời gọi tool, độ chính xác tương đương | QA, Qwen2.5 |
| SMART (Qian et al., 2025) | Dạy model biết khi nào không cần tool | Giảm 24% dùng tool, hiệu năng +37%; 7B ngang 70B | Toán, thời gian, ý định |
| CAT / SWE-Compressor (2025) | Huấn luyện model tự gọi "nén ngữ cảnh" như một tool | 57,6% Verified | SWE-bench |

**Khoảng trống khi áp dụng cho dự án này:**
- Mọi kết quả đều ở 7B trở lên, trên Python và SWE-bench, hoặc trên QA.
- Không có kết quả ở 4B, không có kết quả với asset Unity.
- OTC và SMART đo trên QA, không phải sửa code nhiều bước.

### 4.2 Nếu làm thì làm gì

- **Dữ liệu:** task phải khác project và khác lỗi với 30 task test. Nếu dùng bộ sinh lỗi của RedRunner thì chỉ được dùng cho một project hoặc một nhánh chia riêng. Không vậy thì H0–H3 bị nhiễm dữ liệu.
- **Tín hiệu học, rẻ dần đến đắt dần:**
  1. RFT hoặc SRFT trên các episode thành công.
  2. Cặp ưu tiên ở mức từng lượt, lấy từ hạ tầng phát lại của G5:
     - cùng một trạng thái, lấy nhiều hành động;
     - xếp hạng bằng "chạm file lỗi", "sửa đúng file" và "không đọc lại thừa";
     - ta có sẵn vị trí lỗi thật nên tín hiệu dày.
     - Rủi ro: model học cách chạm file lỗi mà không sửa được (reward hacking).
  3. RL có phạt chi phí tool, theo kiểu OTC. Cách này đắt nhất.
- **Tính toán (ngoại suy, chưa đo):**
  - QLoRA cho model 4B vừa trên L4 24 GB nếu mỗi mẫu là một lượt với view đã che, khoảng 10–16k token. Huấn luyện cả trajectory 55k token khó hơn nhiều.
  - SWE-Gym cần khoảng 500 trajectory thành công để thấy lợi ở 32B. Với tỷ lệ giải khoảng 35% như P5, cần khoảng 1 400 episode, tức cỡ 200 giờ L4.
- **Sau khi huấn luyện:**
  - Gộp LoRA, chuyển sang GGUF, lượng tử Q4_K_M, tạo tag Ollama mới.
  - Chạy lại G4, vì template và cách xử lý phần nghĩ có thể đổi.

### 4.3 Hệ quả cho thí nghiệm

- Model đã tune là **một nhánh model mới** (như hướng B: FrogNano-4B so với Qwen3.5-4B), không phải một thay đổi harness. Kết quả của nó không dùng được để chứng minh H0–H3 về harness.
- `PLAN.md` chỉ ghi FrogNano-4B là bản post-train cùng backbone với Qwen3.5-4B. Chưa có episode FrogNano nào trên RedRunner. Đo hành vi đọc của FrogNano là việc rẻ hơn tự fine-tune, nhưng vẫn là một lượt chạy cần lệnh của chủ dự án.

## 5. Hướng B: sổ ghi chú

### 5.1 Ai viết

| | Model tự viết | Harness viết tất định |
|---|---|---|
| Ví dụ | Reflexion; A-MEM (ghi chú kiểu Zettelkasten, tự liên kết và tiến hoá); ACE (sổ tay cập nhật từng phần); CAT (model được huấn luyện để nén) | Sổ trạng thái của Hướng 3 trong báo cáo hướng đi |
| Chi phí token của model | Có, đúng loại token ta đang muốn cắt | Không |
| Bịa sự kiện | Có thể | Không: chỉ chép lại output tool |
| Rủi ro đã ghi nhận | ACE: viết lại toàn bộ ngữ cảnh làm nó co dần thành tóm tắt nghèo nàn (context collapse); CTIM-Rover: bộ nhớ episode có thể thành nhiễu; Lindenbauer et al.: tóm tắt bằng LLM không hơn mask đơn giản | Thiếu ý định và giả thuyết của model |

Với model 4B, nên để harness viết.
- Muốn model tự ghi thì sẽ cần một tool mới. Điều đó bị cấm: không thêm tool cho agent.
- Hoặc model phải ghi bằng Write vào workspace:
  - Ghi trong `Assets/` thì bị tính là vị trí sửa (`analysis.py` dòng 97–100) và Unity tạo thêm file `.meta`.
  - Ngoài `Assets/` thì có vẻ không bị tính, nhưng vẫn phải kiểm với bộ chấm.

### 5.2 Ràng buộc quan trọng nhất: trung lập theo điều kiện F

Sổ chỉ được chép lại điều mà tool của chính model đã cho nó thấy trong điều kiện F đó:
- đường dẫn và đoạn dòng đã đọc;
- symbol xuất hiện trong chính đoạn đã đọc;
- các lần sửa của chính model;
- trạng thái test theo đúng cách mức F đó báo.

**Không được ghi:**
- liên kết code ↔ asset lấy từ `code_asset_graph` (đó là phần F4 thêm so với F3);
- xếp hạng nghi vấn (F3/F4);
- phản ví dụ kiểu F2 khi đang ở F0/F1.

Repo map lấy từ đồ thị cũng vướng đúng ràng buộc này. Mọi thứ harness suy ra thêm ngoài các điều trên là một yếu tố mới: phải khai báo, hoặc chỉ dành cho F3/F4.

### 5.3 Viết bằng "ngôn ngữ" nào

- **Tiếng Anh, mỗi dòng một sự kiện, có ID ổn định:** đường dẫn, `Class.Method`, đoạn dòng, mã băm nội dung. Lý do:
  - Cùng một ghi chú, bản tiếng Việt tốn 85 token so với 74 token tiếng Anh (+15%, tokenizer Qwen).
  - Code và tên symbol vốn là tiếng Anh, trộn hai ngôn ngữ dễ gây nhiễu.
- **Không bắt model sinh JSON.** Tam et al. (2024) cho thấy ép định dạng chặt làm giảm khả năng suy luận. Ở đây model chỉ đọc sổ, nên dạng dòng ngắn gọn là đủ.
- **Mã băm nội dung** cho harness biết file có đổi hay không, nên ghi được "không đổi từ lượt 7".

Ví dụ một sổ trung lập điều kiện:

```text
NOTES (written by the harness from your own tool results; updated every turn)
read  Assets/Scripts/Chest.cs  L1-120  t7   unchanged since t7
      seen: class Chest; m_MinimumCoins L14; m_MaximumCoins L15; Open() L40-58
read  Assets/Prefabs/Blocks/Middle_6.prefab  L300-360  t9   unchanged since t9
edit  t12  Assets/Scripts/Chest.cs L52  "Random.Range(min, max)" -> "Random.Range(min, max + 1)"
test  t13  run_tests: 1 failed, 15 passed
edit  t14  Assets/Scripts/Chest.cs L52  reverted
```

### 5.4 Sổ giúp được gì và không giúp được gì

**Giúp được:**
- Trả lời "đã đọc gì, ở đâu, đã đổi chưa" mà không phải đọc lại. Đây là cận trên của 85 lần đọc lại nhóm C ở Qwen.
- Cho đoạn dòng, nên một lần đọc lại chỉ còn khoảng 15 dòng thay vì cả file. Model đã dùng đọc theo đoạn ở 29% lần Read.

**Không giúp được:** bỏ nhu cầu có nguyên văn đoạn code ngay trước khi Edit.

**Vị trí đặt:** ở tầng view phía client, cạnh `context_view`. Ghim ngay sau đề bài, cập nhật tất định mỗi lượt. Đi cùng mask bản 2: phần bị che trở nên an toàn hơn vì sổ đã giữ lại sự kiện.

## 6. Hướng C: giao diện tool và view

SWE-agent (Yang et al., 2024) cho thấy thiết kế giao diện giữa agent và máy tính ảnh hưởng mạnh tới kết quả. Họ dùng trình xem file có cửa sổ và linter chặn lần sửa sai cú pháp. Các đề xuất:

- **C1. Edit thành công trả kèm vài dòng quanh chỗ sửa, có số dòng.** Nhắm vào 36 lần đọc lại nhóm A. Làm trong `ExtendedLeafEnvironment.execute`, không đổi tool gốc của Leaf, không thêm tool.
- **C2. Edit hỏng trả kèm đoạn gần khớp nhất trong file, có số dòng.** Với 8/15 lần hỏng chỉ lệch khoảng trắng, model sẽ thấy ngay nguyên văn đúng.
  - Một biến thể mạnh hơn là nhận khớp duy nhất khi bỏ qua khoảng trắng. Biến thể này đổi ngữ nghĩa của Edit nên rủi ro hơn.
- **C3. Mask bản 2:**
  - không che bản đọc mới nhất của file chưa sửa từ lúc đọc;
  - giữ file đã đọc từ 2 lần trở lên hoặc đã sửa;
  - khi file được đọc lại thì che bản cũ, chỉ giữ bản mới nhất;
  - che thay bằng output Bash dài, kết quả Glob và log test cũ.
- **C4. Repo map tĩnh:** chỉ chấp nhận được nếu giống hệt nhau ở mọi F và không xếp hạng theo đề bài. Xếp hạng theo đề bài là định vị, tức việc của F3/F4. Có lẽ nên bỏ qua.

C1 và C2 đổi thứ model thấy trong mọi episode. Vì vậy chúng là thay đổi harness: phải giống nhau ở mọi nhánh, mọi F, mọi model, và phải ghi vào `PLAN.md`. Phát lại một lượt không đo được hai cách này, vì chúng đổi output của các lượt trước. Cần chạy episode thật.

## 7. So sánh

| Cách | Năng lực | Cận trên lợi ích (Qwen, P5) | Chi phí | Rủi ro cho thí nghiệm | Bằng chứng |
|---|---|---|---|---|---|
| C1 Edit trả đoạn mới | Trạng thái | 36 lần đọc lại / 36 episode | Thấp: code, không GPU | Thay đổi harness, phải khai báo | SWE-agent (thiết kế giao diện); số đo P5 |
| C2 Edit hỏng kèm gợi ý | Chép đúng | 12 lần đọc lại và tới 8/15 Edit hỏng | Thấp | Như trên | Số đo P5 |
| C3 Mask bản 2 | Ngữ cảnh | Ngữ cảnh ngắn mà không ép đọc lại (G5, hậu nghiệm, 26 cặp: với Spark, view ngắn và cùng hành động thì nghĩ −72%) | Code cộng phát lại khoảng 40 phút mỗi model mỗi nhánh trên L4 | Tầng view, phải giống mọi F | Lindenbauer et al.; G5 |
| Sổ ghi chú tất định | Nhớ, định vị trong phạm vi đã thấy | Tới 85 lần đọc lại file không đổi | Trung bình | Phải trung lập điều kiện (mục 5.2) | ACE, A-MEM (bối cảnh khác); Hướng 3 |
| Fine-tune | Định vị và chính sách hành động | Cao nhất, chưa có bằng chứng ở 4B hay Unity | Rất cao, ngoại suy khoảng 200 giờ L4 chỉ để thu dữ liệu | Đổi câu hỏi nghiên cứu, nhiễm dữ liệu | SWE-Gym, SWE-smith, SWE-Dev, SRFT, LocAgent, OTC, SMART |

Mọi con số "cận trên" giả định model bỏ được đúng những lần đọc lại đó mà vẫn làm đúng phần còn lại. Đó là giới hạn trên, không phải dự báo.

## 8. Lộ trình đề xuất

1. **Giữ pilot loop như đã chốt:** P5 so với `cap_p95` ở F2, không thêm thay đổi nào khác.
2. **Không cần GPU:** viết mask bản 2 và sổ ghi chú ở tầng view, kèm unit test. Sau đó phát lại trên 154 trạng thái G5 (cần lệnh chạy L4).
3. **C1 và C2:** gộp thành một gói giao diện tool bản 2 đã khai báo. Thử bằng episode thật trên dev. Gói này chỉ vào harness trước khi khoá cho Step 11 nếu thắng; nếu không thì để thành nghiên cứu riêng sau Step 11.
4. **Fine-tune:** để sau Step 12, như một hướng riêng dùng dữ liệu riêng. Trước đó nên có số đo hành vi của FrogNano-4B (hướng B).

Mask bản 2 và sổ trạng thái cũng có trong báo cáo G5 và báo cáo hướng đi của phiên kia. Chỉ một phiên nên viết code cho phần này.

## Nguồn

Đã xác nhận qua tóm tắt tìm kiếm (trang arXiv, hội nghị hoặc tài liệu của dự án), chưa đọc toàn văn:

- SWE-Gym: https://arxiv.org/abs/2412.21139
- SWE-smith: https://arxiv.org/abs/2504.21798
- SWE-Dev (số 7B và 32B lấy từ tóm tắt tìm kiếm): https://www.arxiv.org/pdf/2506.07636
- Step Rejection Fine-Tuning: https://arxiv.org/abs/2605.10674 và https://blog.jetbrains.com/research/2026/06/step-rejection-fine-tuning/
- LocAgent: https://arxiv.org/abs/2503.09089
- OTC-PO, *Acting Less is Reasoning More*: https://arxiv.org/abs/2504.14870
- SMART: https://arxiv.org/abs/2502.11435
- CAT / SWE-Compressor, *Context as a Tool*: https://arxiv.org/abs/2512.22087
- A-MEM: https://arxiv.org/abs/2502.12110
- ACE, *Agentic Context Engineering*: https://arxiv.org/abs/2510.04618
- CTIM-Rover: https://arxiv.org/html/2505.23422v1
- Lindenbauer et al., *The Complexity Trap*: https://arxiv.org/abs/2508.21433
- SWE-agent (chỉ xác nhận trình xem file và linter): https://arxiv.org/abs/2405.15793 và https://princeton-nlp.github.io/SWE-agent/background/aci
- Agentless (định vị phân cấp file → lớp hoặc hàm → vị trí sửa): https://arxiv.org/abs/2407.01489
- Jelassi et al., *Repeat After Me*: https://arxiv.org/abs/2402.01032
- Arora et al., *Zoology*: https://arxiv.org/abs/2312.04927
- Nghiên cứu tỷ lệ attention lai (3:1–6:1): https://arxiv.org/abs/2507.06457
- Tam et al., *Let Me Speak Freely?*: https://arxiv.org/abs/2408.02442

Chưa kiểm, không dùng làm bằng chứng:
- Nội dung chi tiết bài của Anthropic về ghi chú có cấu trúc (chỉ có nguồn thứ cấp).
- PageRank cá nhân hoá trong repo map của Aider.
- Ngôn ngữ truy vấn của CodexGraph.
- Việc các trình sửa file của Anthropic và OpenHands trả đoạn code sau khi sửa.
