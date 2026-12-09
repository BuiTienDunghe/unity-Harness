# Giảm reasoning mà không giảm hiệu suất: 3 hướng cho vòng lặp và context manager (2026-12-10)

Phạm vi: Leaf-Unity trên RedRunner, dữ liệu P5 (12 task dev × 3 seed × 2 model = 72 episode, 2 241 lượt).
Không chạy model mới. Mọi số dưới đây sinh từ trajectory P5 bằng các script trong
`phase0/runs/p5-2026-12-07/analysis-2026-12-10/`: `p5_deep.py` → `p5_deep.json`; rồi `p5_stats.py`, `p5_more.py`,
`p5_fix.py`, `p5_extra.py` → `stats.json`, `more.json`, `fix.json`, `extra.json`. Riêng các ước tính thời gian
(cổng 300 s, giây tiết kiệm) là phép nhân tay từ các số đó, ghi công thức ngay tại chỗ. Đếm token bằng tokenizer HF khớp GGUF (Qwen/Qwen3.5-4B,
XHToken/Spark-X2.6-4B).

Hai cảnh báo áp dụng cho mọi con số "tiết kiệm" bên dưới:

1. **Phản thực tế với hành động giữ nguyên:** tính như thể model vẫn làm đúng các hành động đã làm ở P5. Chính sách
   mới sẽ làm model hành động khác, nên đây là cận trên hoặc ước lượng thô, không phải kết quả.
2. **Trong mẫu:** chỉ 12 task dev. Cần kiểm trên dev bằng thí nghiệm có/không (mục 6) rồi xác nhận trên 30 task test.

Mục 7 ghi kết quả G0: các số trên được tính lại bằng code của repo, kèm những chỗ cần đọc lại.

## 1. Chẩn đoán: reasoning đi đâu

### 1.1 Thời gian model gần như toàn là token nghĩ

Hồi quy thời gian model mỗi episode theo token sinh ra và token prompt (Qwen, PC, n = 36, R² = 0,989):

$$T_{\text{LLM}} \approx a\,N_{\text{out}} + b\,N_{\text{prompt}},\qquad a = 13{,}6\ \text{ms/token}\ (73{,}7\ \text{tok/s}),\ b = 0{,}044\ \text{ms/token}.$$

| | Qwen3.5-4B | Spark-X2.6-4B |
|---|---|---|
| Phần thời gian model dành cho decode (PC) | 77% | 89% |
| Phần token sinh ra là reasoning | 87% | 94% |
| ⇒ Phần thời gian model là token nghĩ | ≈ 67% | ≈ 84% |
| Token sinh ra mỗi episode (trung bình) | 13 409 | 28 151 |
| Phần token nằm trong các lượt bị cắt 8 192 | 29% | 16% |
| Thời gian model mỗi episode (trung bình) | 236,5 s | 772,7 s (phần lớn trên Colab T4) |

Cổng thông lượng: với Qwen, thời gian tường mỗi episode 346,7 s ≈ T_LLM + c, c ≈ 110 s là phần Unity không chồng
lấp. Muốn ≤ 300 s cần T_LLM ≤ 190 s, tức **giảm khoảng 20% thời gian model**. Spark trên PC (73 tok/s) ước
T_LLM ≈ 440 s, cần giảm khoảng 57%. (Mô hình tuyến tính, giả định c không đổi.)

### 1.2 Lượt bị cắt là vòng lặp sớm, không phải suy nghĩ dài

- **Điểm không quay lại (Qwen):** trong các lượt có reasoning ≥ 4 000 token, 16/19 kết thúc bằng cắt 8 192;
  ≥ 5 000 token: 16/17. Chỉ 3/1 201 lượt bình thường vượt 4 000 token.
- **Spark không có ngưỡng sạch:** ≥ 6 000: 20/30; ≥ 3 000: 20/83. Spark có nhiều lượt nghĩ dài hợp lệ, nên một
  trần chung cho mọi model là sai.
- **Vòng lặp của Qwen bắt đầu rất sớm trong lượt:** dòng lặp nhiều nhất xuất hiện lần đầu ở median 6% độ dài
  reasoning của lượt bị cắt, và lặp hàng chục lần sau đó. Phần lớn 8 192 token của lượt là lặp. Với Spark, số đo này
  không có nghĩa: dòng nhiều nhất thường chỉ xuất hiện 1–5 lần. Báo cáo P5 cũng ghi Spark chỉ lặp nguyên văn 3%.
- **Nội dung vòng lặp Qwen** là ý định hành động bị nhốt trong kênh nghĩ: "Actually, I think I need to check X. Let
  me look at Y…" lặp hàng chục lần (nhiều nhất 69). Ở 10/17 lượt cắt, dòng đó đã có trong reasoning trước của cùng episode, và Qwen giữ
  reasoning cũ trong prompt (mục 1.4). Điều này khớp hiệu ứng tự củng cố của lặp (Xu et al., 2022): xác suất lặp tăng
  theo số lần đã lặp trong ngữ cảnh.
- **Nội dung vòng lặp Spark** phần lớn là mô phỏng code hoặc vật lý trong đầu, chép lại dòng code từ output Read
  (`Mathf.SmoothDamp`, tích phân vận tốc, vòng `for (int i = 0; i < 110 && !landed; i++)`). Đây là việc một lần
  `run_tests` hay đọc giá trị field trả lời được.

### 1.3 Reasoning nằm ở lượt điều hướng, và tăng dần trong episode

| | Qwen | Spark |
|---|---|---|
| Phần reasoning đứng trước hành động điều hướng (Read, Glob, Bash đọc, find…) | 52% | 92% |
| Median reasoning trước một lần Edit | 525 token | 1 020 token |
| Median reasoning trước điều hướng | 33 token | 155 token |
| Episode ≥ 30 lượt: reasoning trung bình 10 lượt đầu → sau lượt 20 | 125 → 313 | 109 → 1 354 |
| Số lần cắt trong các episode đó: 20 lượt đầu / sau lượt 20 | 0 / 13 | 0 / 8 |

Theo tứ phân vị ngữ cảnh model thực sự thấy (Spark không thấy reasoning cũ, xem 1.4):

| Ngữ cảnh | Qwen: cắt / 1 000 lượt | Spark: cắt / 1 000 lượt | Spark: median reasoning mỗi lượt |
|---|---|---|---|
| Q1 (≤ ~21k) | 3,3 | 3,9 | 19 |
| Q2 | 0 | 0 | 211 |
| Q3 | 16,4 | 23,5 | 428 |
| Q4 (≥ ~48k) | 36,1 | 50,8 | 1 193 |

Trong từng episode, reasoning mỗi lượt của Spark tăng đơn điệu theo thời gian (Spearman median 0,55, dương ở 36/36
episode). **Đây là tương quan, chưa phải nhân quả:** trong một episode, kích thước ngữ cảnh và số lượt tăng cùng nhau
(xếp hạng giống hệt), và còn lẫn với độ khó, vì task khó mới kéo dài. Hồi quy logistic có 17–20 sự kiện, biến cộng
tuyến và lượt không độc lập, nên chỉ dùng để gợi ý. "Ngữ cảnh nhỏ thì nghĩ ít" là giả thuyết, và mục 6 có thí nghiệm
kiểm nó.

### 1.4 Phát hiện phụ: hai model đang có chính sách ngữ cảnh khác nhau một cách vô tình

So `context_tokens` mà Ollama báo với hai cách ước tính prompt. Giá trị là median của tỉ số; tỉ số gần 1 nghĩa là
cách ước tính đó khớp.

| | Có reasoning cũ: mọi episode / nửa nhiều reasoning | Không reasoning cũ: mọi episode / nửa nhiều reasoning |
|---|---|---|
| Qwen3.5-4B (renderer qwen3.5) | **1,03 / 1,03** | 1,15 / 1,25 |
| Spark-X2.6-4B (template Jinja trong GGUF) | 0,73 / 0,69 | **1,00 / 1,00** |

Qwen nhận lại toàn bộ reasoning cũ mỗi lượt, đúng template chính thức: mọi lượt assistant sau câu hỏi user cuối giữ
`<think>`. Spark thì không. Nguyên nhân là **suy luận, chưa kiểm**: template của Spark đọc
`message.reasoning_content`, còn harness gửi trường `reasoning`. Qwen3.5-2B và FrogNano dùng cùng renderer qwen3.5
nên **có lẽ** cũng giữ, nhưng chưa đo. Nếu đúng, các model đang chạy với chính sách ngữ cảnh khác nhau. Đây là biến
gây nhiễu cho H3 (so model) nếu không cố định rõ.

Ngữ cảnh cuối episode: quan sát của tool chiếm 72% (Qwen) và 62% (Spark), median khoảng 52–55k token. Glob có p90
13 885 token, Read p90 khoảng 5 800 token.

### 1.5 Thông số sampling cần kiểm trước

Preset đang dùng nhiệt độ 0,6 và `presence_penalty` 0, tương ứng mức "precise coding" của Qwen3.5. Mức "thinking
general" theo hướng dẫn của Qwen3.5 (nguồn thứ cấp) là nhiệt độ 1,0 và `presence_penalty` 1,5, dùng để chống lặp khi
nghĩ. Có báo cáo rằng Go runner của Ollama bỏ qua penalty mà không báo lỗi (#14493, bản 0.17.4). Tuy nhiên `ollama
ps` trong `fit-qwen.json` ghi runner `llamacpp` cho tag này, nên lỗi đó có thể không áp dụng. Cần kiểm trên Ollama
0.40.19 trước khi coi đây là một cần gạt. Không phải một trong 3 hướng, nhưng là biến kiểm soát.

## 2. Hướng 1: điều khiển nghĩ theo từng lượt (nghĩ đúng chỗ, dừng đúng lúc, chốt thay vì bỏ)

**Ý tưởng.** Ba cơ chế trong `OllamaChatClient`, theo từng model:

1. **Ngân sách theo pha, biết trước lượt:** sau kết quả điều hướng (Read, Glob, Bash đọc) dùng trần thấp; sau
   `run_tests` trượt, lỗi biên dịch hoặc trước khi sửa thì cho nghĩ đủ. Pha xác định từ tool vừa trả kết quả, là thứ
   harness biết trước khi gửi request. Đây là **code mới, không chỉ đổi cấu hình**: `thinking_budget_chars` hiện chỉ
   chạy khi bật `retry_thinking_cutoff`, mỗi lần chạm trần bị tính vào `max_thinking_cutoffs` (3 lần mỗi episode) và
   kéo theo một lần hỏi lại không nghĩ. Trần theo pha cần đường đi riêng, không tính là lần cứu. Với Spark có thể dùng
   `reasoning_effort: low`, vì template có `thinking_effort` low/high, nhưng **cần kiểm** Ollama có chuyển tham số
   này vào không.
2. **Dừng sớm vòng lặp theo luật hậu nghiệm:** coi độ dài nghĩ L là hỗn hợp giữa thành phần bình thường và một trạng
   thái lặp hấp thụ (đã vào thì chạy tới trần):

   $$P(\text{lặp}\mid L \ge x) = \frac{\pi}{\pi + (1-\pi)\,S_{\text{bt}}(x)},\qquad \pi_{\text{Qwen}} \approx 1{,}4\%.$$

   $S_{\text{bt}}$ rơi rất nhanh, nên hậu nghiệm vượt 0,8 ở khoảng 4 000 token với Qwen (16/19). Với Qwen, kết hợp
   thêm tín hiệu lặp (dòng hoặc n-gram trùng; bộ phát hiện `detect_thinking_loop` đã có, mặc định tắt) thì có thể dừng
   ngay sau điểm bắt đầu lặp, ở khoảng 6% của lượt. Spark ít lặp nguyên văn nên cách này yếu; với Spark dựa vào trần
   theo pha (cơ chế 1). Ngưỡng phải riêng cho từng model.
3. **Chốt hành động thay vì vứt:** hiện tại (`retry_thinking_cutoff`) lượt bị cắt bị bỏ hẳn và hỏi lại với thinking
   tắt, nên mất luôn kế hoạch "let me check X". Thay bằng:
   - **v1 (dễ):** hỏi lại với thinking tắt, kèm phần đuôi reasoning đã khử trùng lặp (khoảng 1 000 ký tự) làm ghi chú.
   - **v2 (đúng như budget forcing của s1, Muennighoff et al., 2025):** đóng `</think>` sau đoạn nghĩ dở rồi để model
     tự sinh tool call. Cần render template phía harness và dùng `/api/generate` raw, rủi ro kỹ thuật cao hơn.

**Cơ sở khoa học.**
- DEER (Yang et al., ICLR 2026): thoát sớm ở điểm chuyển ý, CoT ngắn hơn 19,1–80,1% mà độ chính xác tăng
  0,3–5,0% trên 11 model.
- Cuadron et al. (2025): trên SWE-bench, overthinking tương quan âm có ý nghĩa với tỉ lệ giải; chọn lời giải ít
  overthinking giúp giảm 43% chi phí.
- Ares (Yang et al., 2026): chọn mức effort từng bước, giảm tới 52,7% token nghĩ, hiệu suất gần như không đổi. Cần một
  router huấn luyện; ở đây thay bằng luật theo pha, không cần huấn luyện.

**Cận trên từ P5** (phản thực tế, trong mẫu):

| | Qwen | Spark |
|---|---|---|
| Dừng lượt lặp ở 4 000 token | −14% token sinh ra (3 lượt bình thường bị ảnh hưởng) | không có ngưỡng sạch |
| Bộ phát hiện lặp hiện có (BTD, in-sample) | −62% token của lượt bị cắt | −34% |
| Trần sau kết quả điều hướng: 512 / 1 024 / 2 048 token | −16,5% / −9,0% / −4,6% token sinh ra | −50% / −35% / −17% |

Ở bảng này, "điều hướng" là mọi tool trừ Edit, Write, `run_tests` và `manage_components`. Vì vậy `manage_prefabs`
(có lúc dùng để sửa) và mọi lệnh Bash đều bị tính là điều hướng. Trong P5, 163/165 lệnh Bash của Qwen và 705/712 của
Spark là lệnh đọc.

**Tính cổng (Qwen):**
- Tiết kiệm: trần 512 sau điều hướng được 79 496 token / 36 episode ≈ 30 s; dừng sớm vòng lặp (62% token của lượt bị
  cắt) ≈ 33 s. Cộng lại khoảng 63 s mỗi episode.
- Chi phí cứu: 17 episode bị cắt ở median lượt 39, mỗi episode chạy thêm khoảng 11 lượt × khoảng 5 s model ≈ +26 s mỗi
  episode, chưa kể thời gian tool Unity của các lượt đó.
- Kết quả: T_LLM ≈ 200 s, tường ≈ 200 + 110 = **310 s, vẫn NO-GO nhẹ** theo các giả định này.

Hướng 1 một mình chưa đủ cho cổng, kể cả với Qwen. Spark còn xa hơn.

**Vì sao có thể tốt hơn, không chỉ rẻ hơn.** Ở P5, 16/22 thất bại của Qwen và 20/24 của Spark là chết vì một lượt
nghĩ. Chốt hành động biến các thất bại đó thành episode còn sống.

**Rủi ro.**
- Trần thấp cắt mất chẩn đoán thật, nhất là ở Spark. Theo dõi tỉ lệ Edit đúng file lỗi.
- Ép hành động có thể sinh sửa vội. Coding agent vốn thiên về hành động (Gloaguen et al., 2026), nên lời nhắc chốt
  nên ưu tiên tool kiểm chứng (đọc, `run_tests`), không ép Edit.

## 3. Hướng 2: context manager nhớ đệm, che theo khối và ghim bằng chứng

**Ý tưởng.** Chuyển `_outgoing()` thành bộ dựng "view" của lịch sử. Trajectory vẫn giữ đủ, `agent.py` không đổi.

- **Che quan sát cũ theo khối:** output tool cũ hơn W lượt được thay bằng stub, ví dụ "[Read X: 212 dòng, đã lược;
  gọi lại nếu cần]". Việc che chỉ xảy ra mỗi K lượt; giữa hai lần chỉ nối thêm.
- **Ghim (không bao giờ che):** đề bài; **output `run_tests` mới nhất**, vì đây là phản hồi F0–F4, chính là biến thí
  nghiệm; diff các sửa đổi đã làm (từ lời gọi Edit và asset); danh mục file đã đọc.
- **Chính sách reasoning cũ là một biến tường minh, giống nhau cho mọi model:** {giữ W lượt, bỏ hết, thay bằng ghi chú
  1–2 dòng}. Không mặc định bỏ: Qwen được huấn luyện với nghĩ xen kẽ (giữ reasoning trong chuỗi tool), còn Spark vốn
  đã không thấy reasoning cũ mà vẫn nghĩ tăng dần. Đây là yếu tố cần thử theo model × chính sách.

**Toán: vì sao phải che theo khối.** Qwen3.5-4B là kiến trúc lai: config ghi 24 lớp `linear_attention` và 8 lớp
`full_attention`.
Spark có 27 lớp sliding-window 512 và 9 lớp attention đầy đủ. Đổi một token ở vị trí p buộc tính lại mọi thứ sau p. Gọi
$u_t$ là số token prompt phải tính lại ở lượt t. Mô phỏng trên 72 episode với cache lý tưởng, đơn giá prefill không
cache đo được 3 580 tok/s (Qwen) và 3 400 tok/s (Spark), file `phase0/runs/coin-arena-128k/fit-*.json`:

| Chính sách | Ngữ cảnh cuối (median, Qwen) | Σu_t mỗi episode | Prefill mỗi episode |
|---|---|---|---|
| Chỉ nối thêm (P5) | 54 504 | 51k | 14 s |
| Cửa sổ trượt W = 10 (che mỗi lượt) | 12 760 | 308k | **86 s (tệ hơn 6 lần)** |
| Theo khối K = 10, W = 5 | 13 072 | 66k | 18,5 s |
| Theo khối K = 15, W = 5 | 13 885 | 62k | 17 s |

Spark cho kết quả tương tự: 53k, 343k và 75k token. Kết luận toán: lợi ích của context manager **không nằm ở prefill**.
Làm sai (che mỗi lượt) còn đắt hơn. Lợi ích kỳ vọng nằm ở ngữ cảnh nhỏ khoảng 4 lần, nên mỗi lượt (hy vọng) nghĩ ít và
lặp ít hơn.

Nếu giả thuyết 1.3 là nhân quả và mọi lượt có hazard của Q1–Q2 (khoảng 1,6–2,0 / 1 000 lượt), số lần cắt kỳ vọng mỗi
episode sẽ từ 0,47 xuống khoảng 0,05 (Qwen) và từ 0,56 xuống khoảng 0,06 (Spark). Đây là cận trên từ tương quan,
không phải dự báo.

Ghi chú thông lượng: hồi quy P5 cho prefill hiệu dụng khoảng 54 s mỗi episode (Qwen), so với 14 s nếu cache lý tưởng.
Có thể hai episode dùng chung một slot model làm mất cache. Nên đo `prompt_eval_count` qua API native trước khi kết
luận.

**Cơ sở khoa học.**
- Lindenbauer et al. (JetBrains, NeurIPS DL4C 2025): trên SWE-agent / SWE-bench Verified, che quan sát giảm chi phí
  một nửa so với agent thô và ngang hoặc hơn tóm tắt bằng LLM (Qwen3-Coder 480B: 54,8% so với 53,8%).
- Levy et al. (ACL 2024): reasoning giảm rõ ngay từ khoảng 3 000 token đầu vào.
- Bài học thực hành về nhớ đệm KV (Manus, 2025): giữ prefix ổn định, chỉ nối thêm.

**Rủi ro.**
- Model đọc lại file đã bị che, làm tăng số lượt. Đo tỉ lệ đọc lại.
- Che hint F3/F4 cũ làm đổi "liều" phản hồi. Chấp nhận được nếu giống nhau ở mọi điều kiện, và phải ghi vào `PLAN.md`
  trước Step 12.

## 4. Hướng 3: vòng lặp episode, phát hiện đình trệ rồi gấp ngữ cảnh mà giữ trạng thái

**Ý tưởng.** Một bộ theo dõi tiến độ trong client. Khi có tín hiệu đình trệ thì "gấp": prompt mới = đề bài + **sổ
trạng thái do harness dựng tất định** (file và asset đã xem kèm giá trị chính, diff đã sửa, bảng lịch sử test gồm
test, trạng thái và phản ví dụ, các giả thuyết đã loại) + phản hồi `run_tests` mới nhất + 2–3 lượt gần nhất.
Workspace giữ nguyên.

Tín hiệu đình trệ, đo được từ P5:

| Tín hiệu | Qwen | Spark |
|---|---|---|
| `run_tests` chạy lại khi không có sửa nào ở giữa | 44/141 (31%) | 26/58 (45%) |
| Lời gọi trùng y hệt, không tính `run_tests` | 70 (`manage_prefabs` 32, Read 21) | 1 |
| Cắt sau lượt 30 so với trước lượt 30 (trên 1 000 lượt) | 42 so với ≤ 7 | 81 so với ≤ 27 |

Ngoài ra dùng thêm: reasoning mỗi lượt có xu hướng tăng, và N lượt liền không có Edit.

**Toán: vì sao gấp mà không khởi động lại từ đầu.** Lý thuyết restart (Luby et al., 1993; Gomes et al., 2000) cho
xác suất thành công với ngân sách B khi khởi động lại mỗi τ lượt:

$$P_\tau = 1 - \bigl(1 - F(\tau)\bigr)^{B/\tau}.$$

Restart thắng khi và chỉ khi hazard tích luỹ trên mỗi lượt cao hơn ở giai đoạn đầu, $\Lambda(\tau)/\tau > \Lambda(B)/B$,
tức phân phối có hazard giảm (đuôi nặng). P5 ngược lại: hazard "xong sạch" mỗi 10 lượt của Qwen là 0,03 → 0,15 →
0,11 → 0,13 → 0,14 (phẳng), của Spark là 0 → 0,06 → 0,18 → 0,29 (tăng).

Mô phỏng restart độc lập với ngân sách 50 lượt: Qwen 38,9% → 25,9% (2 × 25 lượt), Spark 33,3% → 16,7%. **Restart
nguội có hại.** Phải giữ tiến độ và chỉ bỏ phần thừa của lịch sử. Mô hình bẫy: vòng lặp là trạng thái hấp thụ, nên
$P(\text{không sập trong } T\ \text{lượt}) = \exp\bigl(-\sum_t h(C_t)\bigr)$. Gấp ngữ cảnh đưa $C_t$, và hy vọng cả
$h$, về mức đầu episode. Mỗi lần gấp tốn khoảng $C_{\text{sau}}/v_{\text{pf}} \approx 13\text{k}/3\,580 \approx 4$ s.

**Cơ sở khoa học.**
- Context-Folding (Sun et al., ICML 2026): ngữ cảnh hoạt động nhỏ hơn tới 10 lần mà vẫn đạt mức baseline.
- Markovian Thinker / Delethink (Aghajohari et al., ICLR 2026): trạng thái kích thước cố định, chi phí tuyến tính.
- Hai công trình trên huấn luyện bằng RL. Ở đây dùng phiên bản không huấn luyện: sổ trạng thái tất định. Lindenbauer
  et al. cho thấy tóm tắt bằng LLM không hơn cách đơn giản.
- Reflexion (Shinn et al., 2023): mang bài học sang lượt sau.

**Rủi ro.**
- Sổ thiếu thông tin thì model phải điều tra lại.
- Kích hoạt nhầm khi model đang tiến triển. Ngưỡng tín hiệu phải chốt trên dev rồi khoá.

## 5. Ràng buộc chung

- **Tính hợp lệ của thí nghiệm:** mỗi can thiệp giống hệt nhau ở F0–F4 và ở mọi model, hoặc được khai báo là một
  yếu tố mới. Nếu không, H0–H3 bị gây nhiễu. Không bao giờ che output `run_tests` mới nhất.
- **Nơi đặt code:** tầng client (`frognano/harness/leaf/ollama_client.py`, `_outgoing()` / `complete()`, cộng một
  module mới cho view và sổ trạng thái). `agent.py` không đổi, giữ ngoại lệ cổng 1. Ghi vào
  `trajectory["leaf_extension"]` số token đã gửi mỗi lượt, mục đã che, các lần gấp và lần chốt.
- **Thước đo:** reasoning token và giây model mỗi episode, đặt cạnh `clean_success`, ghép cặp theo task-seed. Lượt được
  cứu làm episode dài hơn, nên tiết kiệm mỗi lượt có thể vẫn làm cổng 300 s tệ đi.
- Chưa chạy model nào; mọi lần chạy chờ lệnh của chủ dự án, kèm giữ nhiệt 72/62 °C.

## 6. Kiểm chứng đề xuất (rẻ trước, đắt sau)

1. **Phát lại phản thực tế (không cần Unity):** lấy trạng thái thật từ P5: toàn bộ 37 trạng thái ngay trước lượt bị
   cắt, khoảng 80 trạng thái muộn (ngữ cảnh Q3–Q4) và khoảng 40 trạng thái trước Edit. Hỏi lại model với cùng trạng
   thái dưới các view: P5, hướng 1, hướng 2 (giữ hoặc bỏ reasoning cũ), hướng 3.
   - Đo: reasoning token, tỉ lệ lặp hoặc cắt, hành động kế tiếp có nhắm đúng file hoặc asset lỗi không (dùng vị trí
     lỗi gốc mà `localization_metrics.py` đã dùng), tỉ lệ đọc lại.
   - Thiết kế ghép cặp trên cùng trạng thái tách được "ngữ cảnh" khỏi "tiến độ hoặc độ khó", điều mà dữ liệu P5 không
     làm được.
   - So mỗi view với **nhánh P5 được lấy mẫu lại** với cùng seed, không so với kết quả đã ghi. Các trạng thái được chọn
     vì đã bị cắt sẽ tự "đỡ hơn" khi lấy mẫu lại (hồi quy về trung bình).
   - Ước chi phí GPU 2–4 giờ cho 2 model.
2. **Step 11, pilot dev:** 12 task × 3 seed × 2 model, harness P5 so với tổ hợp tốt nhất, điều kiện F cố định.
   - Chính: `clean_success` không kém hơn, ngưỡng chốt trước, ghép cặp theo task-seed. Với n = 36 mỗi model, khoảng
     tin cậy chỉ loại được mức giảm lớn; gộp 2 model và dùng bước 1 để có lực thống kê.
   - Phụ: token mỗi episode, giây model, thời gian tường so với cổng 300 s, số lần cắt, số lần test thừa.
3. Khoá code, ghi `PLAN.md`, rồi Step 12 trên 30 task test.

Thứ tự triển khai khuyến nghị: hướng 1 (bằng chứng trực tiếp nhất, phần lớn hạ tầng đã có), rồi hướng 2 (bộ dựng view
dùng chung), rồi hướng 3 (dựa trên view của hướng 2).

## 7. Cập nhật sau G0 (commit 17cfb47)

G0 tính lại P5 bằng code của repo: `frognano/harness/leaf_unity/turn_state.py`, `scripts/loop_baseline.py`,
`scripts/replay_states.py`. Kết quả nằm ở `phase0/runs/p5-2026-12-07/analysis-2026-12-10/g0/`: `baseline-*.json`,
`replay-manifest.json`, `replay-dry-run.json`. Không chạy model. Lệnh tái lập:

```text
python scripts/loop_baseline.py <P5>/qwen3.5-4b/redrunner-unity-128k
python scripts/loop_baseline.py <P5>/spark-x2.6-4b/redrunner-unity-128k --time-first 9
python scripts/replay_states.py select <P5>/qwen3.5-4b/redrunner-unity-128k <P5>/spark-x2.6-4b/redrunner-unity-128k --out replay-manifest.json
```

### 7.1 Các số khớp với mục 1–4

P99 reasoning, phần token trong lượt bị cắt, P(cắt | reasoning ≥ x), số lần chạy test thừa, lời gọi trùng và tần suất
cắt theo tứ phân vị ngữ cảnh đều ra đúng như ở trên.

| | Qwen3.5-4B | Spark-X2.6-4B |
|---|---|---|
| Thấy lại reasoning cũ (báo cáo / ước tính có, báo cáo / ước tính không) | có (1,02 / 1,15) | không (0,73 / 0,99) |
| Trần theo luật P99 lượt bình thường | 2 916 token ≈ 9 870 ký tự | 5 915 token ≈ 19 110 ký tự |
| Phần token sinh ra trong lượt bị cắt | 28,8% | 16,2% |
| Chạy test mà không sửa gì | 44/141 | 26/58 |
| Thời gian model: prefill / nghĩ / hành động | 22,7% / 67,3% / 10,0% | 12,5% / 82,1% / 5,4% (9 episode trên PC) |

### 7.2 Những chỗ cần đọc lại

1. **Phần reasoning theo pha.**
   - Bảng 1.3 phân theo hành động *tiếp theo*. G0 phân theo kết quả *vừa nhận*, là thứ harness biết trước khi gửi
     request: sau khi đọc hoặc tìm file chiếm 73,8% (Qwen) và 94,9% (Spark); sau test trượt 18,0% và 4,4%.
   - Các lượt "rõ việc" (lượt 1, sau khi sửa, sau test pass) cộng lại chỉ 8,2% (Qwen) và 0,8% (Spark). Tắt nghĩ ở
     các lượt này lợi ít.
2. **Tốc độ sinh theo ngữ cảnh (khớp mới).** Thu ngữ cảnh 54k → 13k làm Qwen sinh nhanh hơn khoảng 10%, Spark khoảng
   25%. Như vậy hướng 2 có lợi trực tiếp ở decode, dù không có lợi ở prefill (mục 3). Số của Spark yếu (9 episode,
   3 tham số); G4 sẽ đo trực tiếp.

   | Ngữ cảnh | 1k | 13k | 54k | 100k |
   |---|---|---|---|---|
   | Qwen (36 episode, R² 0,99) | 83,0 | 80,5 | 72,9 | 66,0 tok/s |
   | Spark (9 episode trên PC, R² 0,99) | 96,1 | 89,2 | 71,6 | 58,6 tok/s |

   Số 100k của Qwen khớp phép đo độc lập ở Phase 0 (61–66 tok/s).
3. **"Sửa" bằng Bash.** Định nghĩa Gate 2 đếm cả lệnh Bash chỉ đọc: 6/23 lượt "sửa" của Spark là đọc file
   (`python3 -c "print(...)"`, `grep`). Vòng điều khiển dùng định nghĩa chặt hơn (`changes_project`): Spark còn 17 lượt
   sửa, Qwen giữ 140. Cờ `loop` của Gate 2 giữ định nghĩa cũ.
4. **Bảng tiết kiệm theo trần pha ở mục 2** vẫn lấy từ `p5_extra.py`, nơi tính `manage_prefabs` và mọi lệnh Bash là
   điều hướng. Bảng này sẽ được tính lại bằng code của repo cùng G1.

### 7.3 Mẫu phát lại đã cố định

| | trước lượt bị cắt | trước lượt sửa | cuối episode |
|---|---|---|---|
| Qwen: số trạng thái | 17 | 20 | 40 |
| Spark: số trạng thái | 20 | 17 (toàn bộ lượt sửa thật) | 40 |
| Qwen: median reasoning cũ trong lịch sử (token) | 7 595 | 3 728 | 4 440 |
| Spark: median reasoning cũ trong lịch sử (token) | 21 102 | 16 301 | 9 134 |

- Mẫu lấy luân phiên theo task. Mỗi task đóng góp tối đa 2–4 trạng thái mỗi loại; riêng nhóm sửa của Spark tới 6, vì
  có ít lượt sửa.
- Trạng thái của cùng một episode không độc lập, nên hiệu giữa các nhánh phải bootstrap theo task.
- Trước lượt bị cắt, lịch sử chứa nhiều reasoning cũ hơn khoảng 2 lần so với trạng thái cuối episode. Đây là tương
  quan, chưa phải bằng chứng.

### 7.4 Thay đổi trong plan

- **Chính sách reasoning cũ có ba nhánh:**
  - `strip`: không model nào thấy.
  - `as_served`: như P5.
  - `native`: mỗi model thấy theo template gốc của nó, nếu G4 xác nhận gửi được đúng trường cho Spark.
- **Trần nghĩ đặt theo một luật chung:** P99 của chính model, tính trên dev.
- **Từ G0, mỗi request được ghi vào `leaf_extension.model_requests`:** giây, token, thời gian tới token đầu.
- Phát lại so với nhánh P5 được hỏi lại, không so với kết quả đã ghi.

## 8. G1–G2: code đã có, số tính lại

Code: `thinking_policy.py` (phân pha → `TurnPlan`), `context_view.py` (che theo khối, chính sách reasoning cũ),
`loop_control.py`, đường đi theo plan trong `ollama_client.py` (trần ký tự, bộ dò lặp có tham số, chốt hành động),
mục `loop:` trong config (mặc định tắt). Số liệu ở `phase0/runs/p5-2026-12-07/analysis-2026-12-10/g1/`.

### 8.1 Trần theo pha, tính lại bằng `scripts/loop_baseline.py`

Trần tính bằng ký tự, theo bách phân vị của chính pha đó. "Tiết kiệm" là cận trên: giữ nguyên hành động và chưa trừ
request chốt hành động.

| Pha | Qwen: trần P99 → tiết kiệm (lượt thường bị dừng / lượt cắt bị dừng) | Qwen: P95 | Qwen: P90 |
|---|---|---|---|
| sau đọc/tìm | 10 567 ký tự → 12,8% (9 / 9) | 3 221 → 24,1% (45 / 9) | 2 354 → 27,5% (90 / 9) |
| sau test trượt | 13 527 → 6,6% (1 / 7) | 8 726 → 9,1% (5 / 7) | 4 477 → 12,2% (9 / 7) |

| Pha | Spark: trần P99 | Spark: P95 | Spark: P90 |
|---|---|---|---|
| sau đọc/tìm | 20 240 → 4,2% (10 / 15) | 11 126 → 14,3% (47 / 15) | 8 339 → 21,0% (93 / 15) |
| sau test trượt | 14 458 → 1,7% (1 / 5) | 14 079 → 1,8% (1 / 5) | 13 631 → 1,9% (2 / 5) |

- **Luật P99 hợp với Qwen, gần như vô ích với Spark.** Cộng các pha, P99 cắt khoảng 19% token sinh ra của Qwen
  nhưng chỉ khoảng 6% của Spark.
- **Spark cần trần P90–P95 sau lượt đọc/tìm.** Mức đó dừng 47–93 lượt nghĩ bình thường. Khi đó lượt bị dừng có
  giữ được chất lượng hành động hay không là câu hỏi chính của bước phát lại.

### 8.2 Kích thước view trên mẫu phát lại (chạy khô)

Median prompt không tính reasoning:

| | trước lượt cắt | trước lượt sửa | cuối episode |
|---|---|---|---|
| Qwen: P5 → che W=5, K=10 | 46,4k → 11,0k | 40,1k → 13,3k | 42,6k → 10,1k |
| Spark: P5 → che W=5, K=10 | 57,5k → 16,4k | 38,3k → 11,2k | 44,3k → 21,9k |

- **Spark gọn ít hơn Qwen.** Các lượt gần đây của Spark chứa output Bash lớn.
- **Cực đại vẫn gần 50k.** Giữa hai lần che, cửa sổ lớn dần từ 5 lên 14 lượt.

### 8.3 Điều đã kiểm và điều còn thiếu

- **`strip` chưa phải "không có gì".** Template HF của Qwen3.5 vẫn mở một khối `<think>` rỗng cho mỗi lượt cũ, tức
  model thấy rằng nó đã "không nghĩ gì" ở đó (kiểm bằng render template). Renderer của Ollama có thể khác; G4 sẽ kiểm.
- **Đếm reasoning gồm cả phần bị dừng.** `reasoning_chars` trong `extract_token_costs` giờ cộng cả reasoning của
  lượt bị dừng rồi hỏi lại (lấy từ log request). Nếu không, các nhánh có can thiệp sẽ trông rẻ hơn thực tế.
- **Chỉ số chặn:** một lượt không nghĩ hoặc lượt chốt hành động trả lời mà không gọi tool thì episode kết thúc
  (`commits[].commit_tool_calls = 0`). G5 phải theo dõi tỉ lệ này.
- **Chưa bật được ngay:**
  - Preset chưa có mục `loop:`.
  - `run_matrix.py` chưa có nhánh loop.
  - `replay_states.py` chưa có lệnh `run` và chưa có nhánh cho chính sách nghĩ.

## Nguồn

Đã xác nhận qua tóm tắt tìm kiếm (trang arXiv hoặc hội nghị), chưa đọc toàn văn:
- Lindenbauer et al., *The Complexity Trap* (NeurIPS DL4C 2025): https://arxiv.org/abs/2508.21433
- Cuadron et al., *The Danger of Overthinking* (2025): https://arxiv.org/abs/2502.08235
- Yang et al., *Dynamic Early Exit in Reasoning Models* (ICLR 2026): https://arxiv.org/abs/2504.15895
- Xu et al., *Learning to Break the Loop* (NeurIPS 2022): https://arxiv.org/abs/2206.02369
- Levy, Jacoby, Goldberg, *Same Task, More Tokens* (ACL 2024): https://aclanthology.org/2024.acl-long.818
- Sun et al., *Scaling Long-Horizon LLM Agent via Context-Folding* (ICML 2026): https://arxiv.org/abs/2510.11967
- Aghajohari et al., *The Markovian Thinker* (ICLR 2026): https://arxiv.org/abs/2510.06557
- Yang et al., *Ares: Adaptive Reasoning Effort Selection for Efficient LLM Agents* (2026): https://arxiv.org/abs/2603.07915
- Gloaguen et al., *Coding Agents Don't Know When to Act* (ICML 2026): https://arxiv.org/abs/2605.07769

Kinh điển hoặc thực hành, không tra lại trong phiên này:
- Muennighoff et al., *s1: Simple test-time scaling* (2025, budget forcing): https://arxiv.org/abs/2501.19393
- Luby, Sinclair, Zuckerman, *Optimal speedup of Las Vegas algorithms* (IPL 1993)
- Gomes, Selman, Crato, Kautz, *Heavy-tailed phenomena in SAT and CSP* (JAR 2000)
- Shinn et al., *Reflexion* (NeurIPS 2023): https://arxiv.org/abs/2303.11366
- Manus, *Context Engineering for AI Agents*: https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus

Nguồn thứ cấp (kiểm lại trước khi trích):
- Thông số sampling Qwen3.5: https://unsloth.ai/docs/models/qwen3.5.md
- Ollama bỏ qua penalty: https://github.com/ollama/ollama/issues/14493

Chỉ đọc tóm tắt, chưa kiểm toàn văn (2026):
- *When Should Agents Think?*: https://arxiv.org/abs/2610.12061
- *What Context Does a Coding Agent Actually Need to Act?*: https://arxiv.org/abs/2607.09691
