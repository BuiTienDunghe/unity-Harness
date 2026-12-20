# G5: điều ta đo được, đọc bằng toán và nghiên cứu (2026-12-10)

Phạm vi: 154 trạng thái phát lại G5 (77 mỗi model) chạy trên Colab L4, cộng toàn bộ 72 episode P5 (2 241 lượt) làm
nền. Mọi số dưới đây sinh lại được bằng các script trong `phase0/runs/g5-replay-2026-12-10/`:

- `scripts/replay_states.py summarize` → `<model>-summary.json` (quy tắc đã định trước);
- `g5_extra.py` → `<model>-extra.json` (thời gian GPU theo token, hành vi);
- `g5_theory.py` → `g5-theory.json` (đuôi phân phối, hazard, mô phỏng trần trên P5, độ mạnh kiểm định).

Cách chạy và giả định chi phí ghi trong `RUN.md` cùng thư mục. Token đếm bằng tokenizer HF khớp GGUF. Tốc độ là tốc độ
PC: decode theo đường cong G4, prefill 5 000 tok/s.

Ba cảnh báo áp dụng cho toàn bộ báo cáo:

1. **Phát lại chỉ đo một lượt.** Ta biết model làm gì ở lượt kế tiếp, không biết episode có thành công hay không.
2. **Mỗi trạng thái chỉ có một mẫu.** Trạng thái được chọn vì nặng, nên tỷ lệ bị dừng (17–21%) cao hơn nhiều so với
   vòng lặp bình thường (khoảng 5% ở P95, theo định nghĩa).
3. **Phân tích nào nghĩ ra sau khi đã thấy dữ liệu thì được đánh dấu "hậu nghiệm"**, và không dùng để đổi kết luận
   của quy tắc.

## 0. Tóm tắt

- **Lượt nghĩ bị cắt là sự kiện kết thúc phần lớn các thất bại.** Ở P5, 16/21 thất bại của Qwen và 20/23 thất bại
  của Spark dừng lại vì một lượt bị cắt ở 8 192 token, trước khi chạm giới hạn 50 lượt.
  - Spark bị cắt ở lượt 26,5 (trung vị), còn khoảng 23 lượt, và cả 20 episode đều chưa sửa gì. Bỏ được lượt cắt thì
    còn nhiều chỗ để cứu.
  - Qwen bị cắt muộn hơn, ở lượt 39 (còn khoảng 11 lượt), và 16/17 episode đã sửa code trước đó. Chỗ để cứu ít hơn.
- **Độ dài reasoning có đuôi nặng và hazard giảm dần.**
  - Chỉ số đuôi Hill: α ≈ 1,8 (Qwen) và 2,4 (Spark); chỉ là ước lượng chỉ báo (mục 1.2).
  - Xác suất lượt tự kết thúc giảm dần theo độ dài đã nghĩ. Đây đúng là chế độ mà lý thuyết dừng và khởi động lại
    (Luby; Gomes et al.) nói cắt ngưỡng là có lợi.
- **G5 xác nhận cơ chế của trần nghĩ (cap).** Với `cap_p95`, lượt bị cắt về 0 ở cả hai model, và tỷ lệ có hành động
  tăng (+4 điểm Qwen, +9 điểm Spark). Chưa lượt nào bị dừng mà không ra lời gọi tool.
- **Trần tối ưu về GPU khác nhau giữa hai model, vì giá của một lần "chốt" (K) khác nhau.**
  - Qwen phải đọc lại toàn bộ prompt một đến hai lần (K ≈ 8–15 s), vì template chỉ hiện reasoning cũ cho lượt có
    nghĩ. Trần tối ưu về GPU của Qwen vào khoảng 1 000–1 500 token. K thật cần đo ở Step 11.
  - Spark chốt gần như miễn phí (K ≈ 2 s). Với Spark, ràng buộc thật là chất lượng, không phải chi phí.
- **View ngắn hơn làm model nghĩ ít hơn, rõ nhất với Spark.** Ở các lượt mask không đọc lại và chọn cùng tool đầu
  tiên với baseline, reasoning trung bình giảm 72% với Spark, nhưng chỉ 10% với Qwen (trung vị tỷ lệ 0,6 ở cả hai). Nhưng mask bản hiện tại không dùng được, vì nó xóa đúng nội dung mà tool Edit cần nguyên
  văn. Model buộc phải đọc lại: 44–52% lượt, và số lượt Edit của Qwen giảm từ 19 xuống 4.
- **Reasoning cũ đóng vai bộ nhớ làm việc.** Bỏ nó (strip) giảm 74% reasoning ở trạng thái muộn, nhưng tăng 33% ngay
  trước khi sửa code, và tăng tỷ lệ bị cắt.
- **Spark trượt quy tắc vì nhiễu, không vì hại.**
  - Qwen tất định: 61/61 trạng thái không bị dừng cho kết quả y hệt baseline. Cặp so sánh là phản thực tế chính xác
    (số ngẫu nhiên chung).
  - Spark không tất định: chỉ 5/64 trạng thái giống. Riêng ở 64 trạng thái trần không can thiệp (tức một phép A/A),
    "chạm file lỗi" đã lệch ở 19 cặp (9 tăng, 10 giảm). Nhiễu đó làm khoảng tin cậy rộng ±12 điểm.

## 1. Bài toán thật: đuôi reasoning là nguyên nhân thất bại chính

### 1.1 Episode kết thúc thế nào (P5, 36 episode mỗi model)

| Kết thúc | Qwen: episode (giải được) | Spark: episode (giải được) |
|---|---|---|
| Model tự dừng (`agent`) | 13 (13) | 13 (13) |
| Bị cắt 8 192 token (`max_tokens_per_turn`) | **17 (1)** | **20 (0)** |
| Hết lượt hoặc hết giờ | 6 (1) | 3 (0) |
| **Thất bại kết thúc bằng lượt bị cắt** | **16 / 21** | **20 / 23** |

Mọi episode mà model tự dừng đều giải được. Vậy một episode chưa giải chỉ dừng khi chạm một giới hạn: bị cắt, hết
lượt (50) hay hết giờ. Bảng cho thấy lượt bị cắt là giới hạn chạm tới trước ở đa số thất bại. Nhưng điều đó chưa chứng
minh lượt cắt *gây ra* thất bại. Nó chỉ cho biết bỏ lượt cắt thì episode có thêm bao nhiêu lượt để thử:

| Episode bị cắt | Qwen (17) | Spark (20) |
|---|---|---|
| Lượt bị cắt (trung vị; giới hạn 50) | 39 | 26,5 |
| Số lượt còn lại (trung vị) | 11 | 23,5 |
| Đã sửa code trước khi bị cắt | 16/17 | 0/20 |
| Để so: episode tự dừng và giải được, số lượt (trung vị) | 22 | 27 |

- **Spark bị cắt giữa lúc đang điều tra, chưa sửa gì, còn gần nửa ngân sách lượt.** Ở đây trần nghĩ có nhiều chỗ để
  cứu episode.
- **Qwen bị cắt muộn, sau khi đã sửa code.** Những episode này có thể sẽ hết lượt dù không bị cắt (6 episode hết
  lượt của Qwen chỉ giải được 1).

Vì vậy, với Spark, mục tiêu "giảm reasoning" gần như trùng với mục tiêu "tăng tỷ lệ giải". Với Qwen, lợi ích chính
nhiều khả năng là thời gian, còn tỷ lệ giải tăng ít hơn.

### 1.2 Hình dạng phân phối (lượt `after_nav`, nơi có 74% reasoning của Qwen và 95% của Spark)

| | Qwen | Spark |
|---|---|---|
| Median / P95 / P99 (token, lượt không bị cắt) | 34 / 880 / 3 059 | 170 / 3 266 / 6 021 |
| Trung bình / median | 7,0 | 4,8 |
| 5% lượt dài nhất chiếm bao nhiêu reasoning | 42% | 31% |
| Chỉ số đuôi Hill α (10% lượt dài nhất) | **1,79** | **2,39** |

Ước lượng Hill trên k thống kê thứ tự lớn nhất là

$$\hat\alpha = \Big(\tfrac1k\sum_{i=1}^{k}\ln\tfrac{X_{(i)}}{X_{(k+1)}}\Big)^{-1}.$$

α̂ dưới 2 gợi ý một đuôi rất nặng, gần mức phương sai vô hạn. Đây chỉ là ước lượng chỉ báo: một giá trị k, không
tính lượt bị cắt, và độ dài bị chặn ở 8 192. Hệ quả thực tế vẫn rõ: trung bình bị vài lượt quyết định, nên mọi số
"reasoning trung bình" trên mẫu nhỏ đều không ổn định. Nên dùng phân vị (như trần P95) thay cho trung bình.

### 1.3 Hazard giảm dần: nghĩ càng lâu càng khó tự kết thúc

Hazard rời rạc là tỷ lệ lượt tự kết thúc trong một khoảng, trên số lượt còn đang nghĩ khi vào khoảng đó. Lượt bị cắt
được tính là bị kiểm duyệt (censored), tức chưa kết thúc. Đơn vị là số lượt kết thúc trên 1 000 token:

| Đã nghĩ (token) | 0–250 | 250–500 | 500–1k | 1k–1,5k | 1,5k–2k | 2k–3k | 3k–4k | 4k–5k | 5k–6k |
|---|---|---|---|---|---|---|---|---|---|
| Qwen h(ℓ) | 2,94 | 1,32 | 1,44 | 0,76 | 0,21 | 0,24 | 0,37 | 0,17 | 0 |
| Spark h(ℓ) | 2,13 | 0,66 | 0,47 | 0,60 | 0,59 | 0,46 | 0,35 | 0,33 | 0,22 |

Xác suất lượt rốt cuộc bị cắt, khi đã nghĩ ít nhất ℓ token:

| ℓ (token) | 500 | 1 000 | 2 000 | 3 000 | 4 000 | 5 000 | 6 000 |
|---|---|---|---|---|---|---|---|
| Qwen | 6% | 20% | 36% | 47% | 75% | 90% | 90% |
| Spark | 4% | 5% | 11% | 20% | 31% | 47% | 60% |

Đây là phân phối có tỷ lệ hỏng giảm dần (DFR) trong lý thuyết độ tin cậy. Với thời gian chạy kiểu DFR, Luby,
Sinclair và Zuckerman (1993) chứng minh rằng cắt ngưỡng hoặc khởi động lại rút ngắn thời gian kỳ vọng. Gomes et al.
(2000) cho thấy phân phối đuôi nặng là hiện tượng phổ biến trong tìm kiếm tổ hợp. Lượt nghĩ của model nhỏ hành xử
giống một thuật toán Las Vegas: đa số kết thúc nhanh, còn một số ít lạc vào vòng lặp. Báo cáo định hướng (mục 1.2) đã
cho thấy Qwen bắt đầu lặp ở median 6% độ dài lượt bị cắt.

## 2. Trần nghĩ dưới góc nhìn dừng tối ưu

### 2.1 Quy tắc dừng

Xét một lượt đang nghĩ ở độ dài ℓ:

- Nghĩ thêm một token tốn τ(ctx) giây.
- Dừng và hỏi lại để chốt hành động tốn K giây.
- Trong khoảng dℓ tới, lượt tự kết thúc với xác suất h(ℓ)·dℓ. Khi đó ta không phải trả K.

Nghĩ tiếp có lợi khi

$$\tau\,d\ell < h(\ell)\,d\ell\cdot K \iff h(\ell) > \frac{\tau}{K},$$

nên quy tắc là dừng ngay khi h(ℓ) < τ/K. Khi h giảm dần (mục 1.3), một khi bất đẳng thức đã đảo chiều thì nó đảo mãi.
Bài toán khi đó là đơn điệu, và quy tắc nhìn trước một bước này là tối ưu (Chow, Robbins, Siegmund, *Great
Expectations*, 1971).

Quy tắc trên chưa tính chất lượng. Một lượt chạy tới 8 192 token thì kết thúc episode (mục 1.1), nên tính thêm chất
lượng chỉ đẩy điểm dừng tối ưu về phía sớm hơn.

### 2.2 K của hai model khác nhau nhiều

- **Qwen: K ≈ 8,5–15,3 s (median), tức một đến hai lần đọc toàn bộ prompt.** Template của Qwen chỉ hiện reasoning cũ
  cho lượt có nghĩ. G4 đo được: cùng một lịch sử, prompt dài 2 037 token khi bật nghĩ và 334 token khi tắt. Vì vậy:
  - Lượt chốt (tắt nghĩ) lệch prefix từ tin nhắn assistant đầu tiên, nên phải đọc lại gần hết prompt. Đây là một
    lần đọc, mỗi lần khoảng 37k token / 5 000 tok/s.
  - Lượt bật nghĩ kế tiếp có thể lệch với cache lần nữa, tức thêm một lần đọc. Điều này phụ thuộc vào việc Ollama giữ
    được bao nhiêu prompt trong cache.
  - Dữ liệu L4 cho tín hiệu lẫn lộn. Notebook đặt `OLLAMA_NUM_PARALLEL=1`, tức chỉ một chỗ (slot) cho cache. Vậy mà ở
    trạng thái đầu tiên, `cap_p95` chạy 15,5 s so với 36,5 s của baseline, cho đúng cùng 658 token, dù giữa hai lần
    có một prompt khác chạy xen. Điều đó gợi ý server vẫn còn giữ prompt cũ.
  - Vì vậy K của Qwen là khoảng chứ không phải điểm. Step 11 đo được nó trực tiếp.
- **Spark: K ≈ 2,1 s.** Spark không bao giờ thấy reasoning cũ, nên prompt bật và tắt nghĩ giống nhau. Lượt chốt chỉ
  đọc phần đuôi cộng 150 token trả lời.

Với τ ≈ 11–12 ms/token ở context điển hình:

| | Qwen, K = 2 lần đọc | Qwen, K = 1 lần đọc | Spark |
|---|---|---|---|
| Ngưỡng hazard τ/K (lượt kết thúc trên 1k token) | 0,73 | 1,31 | 5,7 |
| Lượt dừng phải tiết kiệm ít nhất (token) để hòa vốn | 1 375 | 762 | 175 |
| Điểm h(ℓ) cắt ngưỡng (bảng 1.3) | khoảng 1 000–1 500 token | khoảng 1 000 token | ngay từ đầu (h ≤ 2,1 < 5,7) |

Mô phỏng trên toàn bộ lượt P5 cho kết quả cùng chiều. Cách mô phỏng:

- Áp một trần chung cho các lượt `after_nav` và `after_test_fail`.
- Giả định hành động giữ nguyên.
- Lượt bị cắt tính đủ 8 192 token.

Tiết kiệm GPU trên mỗi episode:

| Trần (token) | 500 | 750 | 1 000 | 1 500 | 2 000 | 3 000 | 4 000 |
|---|---|---|---|---|---|---|---|
| Qwen, K = 2 lần đọc | **−15%** (đắt hơn) | 8% | 14% | **15%** | 13% | 10% | 8% |
| Qwen, K = 1 lần đọc | 14% | 23% | **24%** | 23% | 19% | 15% | 11% |
| Spark | **65%** | 57% | 50% | 39% | 30% | 19% | 13% |

Ba điều rút ra:

1. **Với Qwen, trần quá thấp có thể làm tốn thêm GPU.** Nếu mỗi lần chốt tốn hai lần đọc prompt (15 s), trần 500
   token đắt hơn không có trần. Trần P95 hiện tại (880 token) nằm gần điểm tối ưu nếu K là một lần đọc (khoảng
   1 000 token), và hơi dưới tối ưu nếu K là hai lần đọc (khoảng 1 500 token).
2. **Với Spark, lý thuyết chi phí thuần túy bảo "dừng gần như ngay".** Điều đó vô nghĩa về chất lượng, nên trần
   của Spark phải do chất lượng quyết định. P95 là điểm G5 đã kiểm và an toàn. P90 rẻ hơn về lý thuyết nhưng chưa
   kiểm.
3. **Ước tính cho cả vòng lặp, ở trần P95:** Qwen tiết kiệm khoảng 10–23% GPU tùy K, Spark khoảng 13–19%. Con số này nhỏ
   hơn nhiều so với con số trên trạng thái nặng (−13…−45% và −40%). Nó cũng chưa tính lợi ích có thể có:
   episode không còn dừng vì bị cắt (mục 1.1).

### 2.3 G5 kiểm cơ chế

Kết quả `cap_p95`, so từng cặp trên 77 trạng thái:

| | Qwen | Spark |
|---|---|---|
| Reasoning | −53% | −41% |
| Lượt bị cắt | 3,9% → 0 | 9,1% → 0 |
| Có hành động | 94,8% → 98,7% | 88,3% → 97,4% |
| Chạm file lỗi | 15,6% → 19,5% | 41,6% → 41,6% |
| Lượt bị dừng | 16 | 13 |
| … chọn cùng tool đầu tiên với baseline | 6 | 5 |
| … mà baseline không ra hành động nào | 3 | 4 |
| … chạm file lỗi (cap / baseline cùng trạng thái) | 4 / 1 | 4 / 3 |
| Bị dừng rồi kết thúc không gọi tool | 0 | 0 |
| Lý do dừng | 16 vượt ngân sách | 12 vượt ngân sách, 1 bộ phát hiện lặp |

Ở các lượt bị dừng, phần reasoning đã nghĩ thường đã đủ để quyết định. Phần sau điểm trần chủ yếu là kiểm lại hoặc
lặp. Điều này khớp với các nghiên cứu sau:

- *budget forcing* của s1 (Muennighoff et al., 2025);
- thoát sớm động DEER (Yang et al., 2025): model thường đã "biết" đáp án trước khi ngừng nghĩ;
- Cuadron et al. (2025) trên SWE-bench Verified: overthinking đi cùng tỷ lệ giải thấp hơn.

Trong dữ liệu P5 của ta (hậu nghiệm):

- Episode thất bại nghĩ nhiều hơn trên mỗi lượt, không tính lượt cuối: Qwen 301 so với 135 token, AUC 0,83; Spark
  841 so với 651, AUC 0,62.
- So trong cùng task (6 task có cả seed giải được lẫn seed thất bại), seed thất bại nghĩ nhiều hơn ở 4/6 task. Tỷ lệ
  trung vị là 1,49 (Qwen) và 1,10 (Spark).
- Phần lớn tương quan vì thế đến từ độ khó của task. Phê bình về Gema et al. (2025) cũng nêu đúng điểm này: sự bối
  rối gây ra cả độ dài lẫn lỗi.
- Bằng chứng nhân quả của ta nằm ở G5, nơi trần là một can thiệp trên cùng trạng thái. Tương quan ở trên chỉ là phụ.

## 3. Context: ngắn hơn thì nghĩ ít hơn, nhưng mask bản 1 xóa nhầm thứ cần thiết

### 3.1 Context dài làm model nghĩ nhiều hơn và hay bị cắt hơn

Quan sát trên P5, chia theo bốn khoảng (tứ phân vị) context đã thấy. Hai dòng reasoning tính trên lượt `after_nav`
không bị cắt; dòng lượt bị cắt tính trên mọi lượt, lấy từ `g1/baseline-<model>.json`:

| | Q1 | Q2 | Q3 | Q4 | Spearman ρ |
|---|---|---|---|---|---|
| Spark: reasoning trung bình (token) | 116 | 530 | 943 | 1 646 | 0,54 |
| Qwen: reasoning trung bình (token) | 116 | 193 | 293 | 351 | 0,12 |
| Lượt bị cắt trên 1 000 lượt, Qwen / Spark | 3 / 4 | 0 / 0 | 16 / 24 | 36 / 51 | |

Quan sát này bị nhiễu: context dài thì cũng là lượt muộn, trạng thái rối hơn. G5 cho phép so sánh sạch hơn: cùng
trạng thái, chỉ đổi view. Nhưng phải cẩn thận, vì tập "không đọc lại" được chọn theo chính kết quả của nhánh mask, và
hành động khác thì reasoning cũng khác. Giới hạn vào các cặp mask không đọc lại và **chọn cùng tool đầu tiên** với
baseline (hậu nghiệm):

| | Số cặp | Baseline (ký tự, TB) | Mask (ký tự, TB) | Giảm (TB) | Trung vị tỷ lệ mask/baseline |
|---|---|---|---|---|---|
| Qwen, `mask_w5_k10_strip` | 21 | 927 | 836 | −10% | 0,63 |
| Spark, `mask_w5_k10` | 26 | 1 825 | 518 | **−72%** | 0,61 |

- **Spark:** view ngắn hơn làm reasoning giảm mạnh ngay cả khi hành động giữ nguyên. Spark không bị strip, vì nó vốn
  không thấy reasoning cũ.
- **Qwen:** trung vị cũng giảm khoảng 37%, nhưng trung bình chỉ giảm 10%, vì vài lượt dài vẫn dài.
- **"View ngắn hơn" không đồng nghĩa "chỉ độ dài".** View che mất cả nội dung, nên ta không tách được hai yếu tố.

Điều này khớp với các nghiên cứu sau:

- suy luận giảm chất lượng khi đầu vào dài ra (Levy, Jacoby, Goldberg, 2024);
- *lost in the middle* (Liu et al., 2024);
- *context rot* (Chroma, 2025);
- nhóm lỗi "bị nhiễu bởi thông tin không liên quan khi nghĩ lâu" của Gema et al. (2025).

### 3.2 Vì sao mask bản 1 thất bại: Edit cần nguyên văn

| | Qwen baseline → mask | Spark baseline → mask |
|---|---|---|
| Lượt gọi Edit | 19 → 4 | 10 → 6 |
| Lượt gọi Read | 16 → 43 | 16 → 42 |
| Đọc lại kết quả đã bị ẩn | 0 → 44% | 0 → 48% |
| Chạm file lỗi | 15,6% → 16,9% | 41,6% → 31,2% (CI −24…+6) |

Cơ chế nằm ở tool Edit:

- Edit là phép thay chuỗi chính xác: `old_string` phải khớp từng ký tự với file.
- Nội dung đó có entropy cao và chỉ tồn tại trong kết quả Read. Model không thể tái tạo nó từ trí nhớ.
- Khi mask xóa kết quả Read của chính file sắp sửa, đọc lại là bắt buộc, không phải lỗi của model.
- Câu stub "Call Read again if you need it" còn trực tiếp mời model đọc lại.

Vì vậy, một phần lớn mức giảm reasoning dưới mask (−93% và −97% ở các lượt có đọc lại) là trì hoãn: quyết định "đọc
lại" rất dễ, nên nghĩ ít. Còn việc khó vẫn nằm ở lượt sau.

Lindenbauer et al. (2025) thấy mask quan sát rẻ bằng một nửa mà giữ được tỷ lệ giải trên SWE-bench Verified. Theo
blog JetBrains, họ dùng cửa sổ 10 lượt, với model lớn. View của ta giữ từ 5 đến 14 quan sát gần nhất tùy vị trí trong
khối, trung bình khoảng 10, tức xấp xỉ cửa sổ của họ. Vậy khác biệt không nằm ở cỡ cửa sổ, mà ở cỡ model (4B so với
model lớn) và ở **cái gì** bị che.

### 3.3 Hệ quả cho thiết kế (mask bản 2, chưa code)

- **Ghim nội dung có khả năng bị sửa.** Không bao giờ che kết quả Read gần nhất của một file chưa bị sửa sau lần đọc
  đó. Không che kết quả Read của file vừa nằm trong `old_string`.
- **Che phần không cần nguyên văn:** output Bash dài, log test cũ (đã có stub trạng thái), kết quả tìm kiếm.
- **Chu kỳ gom khối K là một bài toán lượng đặt hàng kinh tế (EOQ, Harris 1913).**
  - Mỗi lần dời ranh giới tốn S giây đọc lại prompt đã che (Qwen khoảng 15k token, tức khoảng 3 s).
  - Mỗi quan sát giữ thêm tốn h giây mỗi lượt. Theo đường cong G4, decode chậm thêm khoảng 0,067 ms/token cho mỗi
    1k context; nhân với khoảng 300 token ra và khoảng 1,5k token mỗi quan sát, h ≈ 0,030 s.
  - Chi phí mỗi lượt là $S/K + h(K-1)/2$, nên
    $$K^\* = \sqrt{2S/h} \approx \sqrt{2\cdot 3/0{,}030} \approx 14.$$
  - K = 10 hiện tại đủ gần tối ưu. Về GPU thì mask đã có lợi; ràng buộc thật là giữ đúng thông tin.

## 4. Reasoning cũ (strip): bộ nhớ làm việc, không phải rác

`strip` với Qwen (77 cặp, hậu nghiệm thêm sau Spark):

| | Tất cả | Trạng thái muộn | Trước khi sửa code | Trước lượt bị cắt |
|---|---|---|---|---|
| Reasoning | −27% (CI qua 0) | −74% | **+33%** | −21% |
| Lượt bị cắt | 3,9% → 6,5% | | 0 → 10% | 11,8% → 17,6% |

Cách đọc:

- **Reasoning cũ mang trạng thái mà các quan sát không có:** kế hoạch, giả thuyết về lỗi, lý do chọn dòng cần sửa.
  Bỏ nó đi thì ở trạng thái muộn (test đã pass) model không cần kế hoạch nữa, nên nghĩ ít. Nhưng ngay trước khi sửa
  code, model phải dựng lại kế hoạch, nên nghĩ nhiều hơn.
- **Điều này khớp với cách các model được huấn luyện.**
  - Hướng dẫn của Qwen3 chỉ bỏ reasoning của các lượt hội thoại trước. G4 đo được: trong cùng một vòng gọi tool,
    template Qwen3.5 vẫn hiện reasoning cũ khi lượt có nghĩ.
  - MiniMax báo M2 giảm hiệu năng khi bỏ reasoning giữa các lần gọi tool (*interleaved thinking*).
  - API của Anthropic yêu cầu gửi lại các khối thinking trong vòng dùng tool.
- **Spark là một thí nghiệm tự nhiên.** Nó không bao giờ thấy reasoning cũ, nhưng trên cùng các trạng thái nặng vẫn
  nghĩ dài gấp 1,8 lần Qwen (7 498 so với 4 091 ký tự). Việc nhìn thấy reasoning cũ không phải động lực chính của độ
  dài.

Kết luận: giữ `past_reasoning: as_served`.

Cái giá của lựa chọn này là K lớn cho Qwen (mục 2.2). Có một cách giảm K mà không bỏ reasoning, gọi là **chốt mềm**:

- Hỏi lại với nghĩ vẫn bật, kèm ghi chú "hãy hành động", và ngân sách rất nhỏ (khoảng 300 ký tự).
- Prompt giữ nguyên cách render, nên trúng cache và K chỉ còn chi phí phần đuôi.
- Nếu bị dừng lần nữa thì mới tắt nghĩ.

Đây là thí nghiệm đáng làm tiếp theo cho Qwen.

## 5. Phương pháp: vì sao Spark "trượt" quy tắc

### 5.1 Số ngẫu nhiên chung (common random numbers)

Với Qwen, cùng prompt và cùng seed cho đúng cùng một kết quả. Cả 61/61 trạng thái mà trần không kích hoạt đều y hệt
baseline. Hai nhánh vì thế chỉ khác nhau đúng ở chỗ chính sách can thiệp. Đây là kỹ thuật giảm phương sai bằng số
ngẫu nhiên chung trong mô phỏng, và cặp so sánh là phản thực tế chính xác.

Spark không tất định: chỉ 5/64 trạng thái không kích hoạt cho cùng độ dài reasoning. Do đó:

| `cap_p95`, chạm file lỗi | Qwen | Spark |
|---|---|---|
| Cặp bất đồng (outcome khác nhau) | 3,9% | **28,6%**: 19/64 ở trạng thái trần không can thiệp (A/A), 3/13 ở trạng thái bị dừng |
| Phương sai hiệu số $\sigma_d^2$ | 0,038 | 0,290 |
| ICC theo task | ≈ 0 | ≈ 0 |
| Nửa độ rộng CI 95% | ±4,4 điểm | **±12 điểm** |
| Số cặp cần để chứng minh "không kém hơn 5 điểm" khi hiệu thật bằng 0 | 120 | **909** |

Công thức:

$$n = \frac{(z_{0{,}975}+z_{0{,}8})^2\,\sigma_d^2\,\mathrm{DEFF}}{\delta^2},\qquad \mathrm{DEFF}=1+(\bar m-1)\rho_{\text{task}},\ \delta = 0{,}05.$$

Kết luận:

- Với Spark, quy tắc "cận dưới ≥ −5 điểm" không thể đạt với 77 cặp, trừ khi hiệu thật dương khoảng 7 điểm trở lên.
- Điểm số của Spark (hiệu bằng 0) phù hợp với "không hại". Đây là giới hạn của thiết kế, không phải bằng chứng hại.

### 5.2 Hệ quả cho Step 11

- **Đơn vị so sánh là episode, ghép cặp theo (task, seed): 12 × 3 = 36 cặp.**
  - Kiểm định McNemar chính xác ở α = 0,05 cần số cặp lệch về một phía ít nhất là 6:0, 8:1 hoặc 10:2.
  - Tức hiệu nhỏ nhất phát hiện được là khoảng **+17–20 điểm tỷ lệ giải**, tức thêm 6–7 episode giải được trên 36.
  - Với Spark, có 20 episode bị cắt sớm và còn nhiều lượt (mục 1.1), nên hiệu cỡ đó có chỗ để xảy ra. Với Qwen, chỗ đó
    hẹp hơn. Step 11 có thể chỉ đủ để thấy hiệu với Spark.
- **Qwen giữ được lợi thế số ngẫu nhiên chung tới lần dừng đầu tiên.** Spark nên có thêm một lượt A/A (baseline so
  với baseline) để đo mức nhiễu nền, hoặc thêm seed.
- **Chỉ số chính đặt trước:** tỷ lệ giải, và số episode kết thúc vì bị cắt. Chỉ số phụ: GPU từ log request. Lấy
  `first_token_sec` của lượt chốt và lượt kế tiếp để đo K thật, thay cho giả định "đọc lại toàn bộ prompt hai lần".
- **Báo khoảng tin cậy thay vì chỉ kết luận đạt/không.** Ngưỡng 5 điểm chỉ có nghĩa khi cỡ mẫu đủ.

## 6. Phần cứng: vì sao L4 chậm hơn PC

Decode của model 4B lượng tử 4 bit bị giới hạn bởi băng thông bộ nhớ (Pope et al., 2022; mô hình roofline). Mỗi
token phải đọc toàn bộ trọng số (khoảng 2,5–3 GB) cộng KV:

$$\text{tok/s} \approx \eta\cdot\frac{\text{BW}}{\text{byte/token}}.$$

- **Tỷ lệ băng thông dự đoán gần đúng tỷ lệ tốc độ.** L4 có 300 GB/s, RTX 5060 Ti có 448 GB/s, tỷ lệ 0,67. Tỷ lệ đo được
  là khoảng 0,6. Dung lượng 24 GB chỉ quyết định có vừa hay không, không quyết định tốc độ.
- **Độ dốc theo context đến từ các lớp attention đầy đủ.**
  - Qwen có 8/32 lớp attention đầy đủ, còn lại là attention tuyến tính.
  - Spark có 9/36 lớp đầy đủ, còn lại là cửa sổ trượt 512.
  - Chỉ các lớp đầy đủ phải đọc KV của cả context. Theo G4, thời gian mỗi token tăng từ khoảng 8,8 ms ở 1k context
    lên 15,4 ms (Qwen) và 16,4 ms (Spark) ở 100k, tức chậm thêm khoảng 75–85%.
  - Đây là đường cong dùng cho τ trong toàn báo cáo. Hồi quy trên tổng thời gian episode P5 cho độ dốc nhỏ hơn nhiều,
    nhưng hồi quy đó trộn lẫn nhiều yếu tố, nên ta không dùng.

## 7. Kết luận

| Đòn bẩy | Cơ chế đã xác nhận | Trạng thái |
|---|---|---|
| Trần nghĩ P95 theo pha + chốt | Đuôi DFR; cắt về 0; có hành động tăng | **Dùng cho Step 11** |
| Mask bản 1 (W = 5, K = 10) | Context ngắn thì nghĩ ít (nhân quả), nhưng xóa nội dung Edit cần | Loại; làm bản 2 có ghim |
| Strip reasoning cũ | Reasoning cũ là bộ nhớ làm việc | Loại; giữ `as_served` |

Thứ tự việc tiếp theo:

1. **Step 11 với `cap_p95`.** Ngân sách P95 lấy riêng cho từng model. Chỉ số chính là tỷ lệ giải và số episode chết
   vì bị cắt. Đo K thật từ log request.
2. **Chốt mềm cho Qwen** (mục 4), để kéo K từ 8–15 s về vài giây. K nhỏ hơn thì τ/K lớn hơn, nên điểm dừng tối ưu
   về GPU dời **xuống**, không lên. Giữ P95 cho tới khi có số đo chất lượng.
3. **Thử trần P90 cho Spark.** Lý thuyết chi phí ủng hộ; cần kiểm chất lượng, kèm A/A để đo nhiễu nền.
4. **Mask bản 2 có ghim file sắp sửa**, phát lại trên đúng 154 trạng thái này để so trực tiếp với bản 1.

## Giới hạn

- Mỗi trạng thái chỉ có một mẫu. Spark không tất định, nên mọi hiệu số của Spark có nhiễu khoảng ±12 điểm.
- Trạng thái được chọn vì nặng. Mọi con số tiết kiệm ở mục 2.3 và 3 là theo lượt trên trạng thái nặng. Ước tính cho
  cả vòng lặp nằm ở mục 2.2.
- Chi phí GPU là mô hình, không phải phép đo: giây đo trên L4 bị thứ tự chạy các nhánh và cache làm nhiễu. Hai điểm
  yếu nhất là giả định K của Qwen (đọc lại toàn bộ prompt hai lần) và tốc độ prefill 5 000 tok/s.
- Mô phỏng trần trên P5 giả định hành động giữ nguyên. Nó không tính lợi ích từ các episode thoát chết vì bị cắt.
- Các phân tích sau đây là hậu nghiệm: tương quan overthinking, phân tách lượt đọc lại hay không, đọc lại các câu
  trả lời bằng chữ như kết thúc đúng, và nhánh `strip`.

## Nguồn

Đã xác nhận qua tìm kiếm trong phiên này (tóm tắt hoặc trang tóm lược, chưa đọc toàn văn):

- Lindenbauer et al., *The Complexity Trap: Simple Observation Masking Is as Efficient as LLM Summarization for Agent
  Context Management* (NeurIPS 2025 DL4C): https://arxiv.org/abs/2508.21433. Cửa sổ 10 lượt lấy từ blog JetBrains:
  https://blog.jetbrains.com/research/2025/12/efficient-context-management/
- Cuadron et al., *The Danger of Overthinking: Examining the Reasoning-Action Dilemma in Agentic Tasks* (2025):
  https://arxiv.org/abs/2502.08235
- Gema et al., *Inverse Scaling in Test-Time Compute* (TMLR 2025): https://arxiv.org/abs/2507.14417. Phê bình
  "confusion causes both": https://www.lesswrong.com/posts/gbJJpm92jtxiD9zag
- MiniMax, *Why is interleaved thinking important for M2* (2025):
  https://www.minimax.io/news/why-is-interleaved-thinking-important-for-m2
- Qwen3, phần thực hành tốt nhất trong model card ("No Thinking Content in History", presence_penalty 0–2): bản sao
  của model card, cần kiểm lại với trang chính thức: https://github.com/qwenLM/qwen3

Đã dẫn trong báo cáo định hướng, không tra lại:

- Muennighoff et al., *s1: Simple test-time scaling* (2025): https://arxiv.org/abs/2501.19393
- Yang et al., *Dynamic Early Exit in Reasoning Models* (ICLR 2026): https://arxiv.org/abs/2504.15895
- Levy, Jacoby, Goldberg, *Same Task, More Tokens* (ACL 2024): https://aclanthology.org/2024.acl-long.818
- Luby, Sinclair, Zuckerman, *Optimal speedup of Las Vegas algorithms* (IPL 1993)
- Gomes, Selman, Crato, Kautz, *Heavy-tailed phenomena in SAT and CSP* (JAR 2000)

Thực hành, không tra lại trong phiên này:

- Chroma, *Context Rot* (2025): https://research.trychroma.com/context-rot
- Anthropic, extended thinking với tool use (gửi lại khối thinking):
  https://docs.anthropic.com/en/docs/build-with-claude/extended-thinking

Kinh điển, không tra lại:

- Chow, Robbins, Siegmund, *Great Expectations: The Theory of Optimal Stopping* (1971): quy tắc nhìn trước một bước
  trong bài toán đơn điệu.
- Hill, *A simple general approach to inference about the tail of a distribution* (Ann. Stat. 1975).
- Barlow, Proschan, *Mathematical Theory of Reliability* (1965): DFR và hazard.
- Harris, *How many parts to make at once* (1913): công thức EOQ.
- Kish, *Survey Sampling* (1965): design effect.
- Liu et al., *Lost in the Middle* (TACL 2024): https://arxiv.org/abs/2307.03172
- Pope et al., *Efficiently Scaling Transformer Inference* (MLSys 2023): https://arxiv.org/abs/2211.05102
