# Phase 0d: tokenizer thật + chạy lại S3 (PC, 2026-12-02)

Bản gốc do phiên trên PC ghi: `C:\Users\dungbt06\unity-harness\phase0\runs\phase0d-report.md`.
Code: nhánh `claude/project-thread-5xm90k` ở commit 0bc4c1f (checkout mới `C:\Users\dungbt06\unity-harness\unity-Harness`).
Không đổi tag hay cài đặt Ollama, không tải weight.

## 1. Tokenizer của từng model (fact, đã kiểm)

| Tag Ollama | Tokenizer HF | Revision | Cách kiểm |
|---|---|---|---|
| qwen3.5-4b-32k-fn | `Qwen/Qwen3.5-4B` | 851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a | So từng id với `tokenizer.ggml.tokens` trong GGUF: 248077/248077 trùng. 243 token còn lại của GGUF là `[PAD…]` |
| spark-x2.6-4b-32k-fn | `XHToken/Spark-X2.6-4B` | dd52a1a7b18996b0cece79bdbd41a4404e12d00f | 131072/131072 trùng. Không cần `trust_remote_code` |

Nguồn gốc model:

- Qwen (fact): ba tag `qwen3.5:4b`, `-32k`, `-32k-fn` dùng chung blob từ `registry.ollama.ai/library/qwen3.5`, Q4_K_M,
  metadata trỏ về `Qwen/Qwen3.5-4B-Base`.
- Spark (fact): blob BF16 8,23 GB từ namespace Ollama `SparkLLM/Spark-X2.6-4B`, file gốc `Spark-X2.6-4B-OPD-1024-BF16.gguf`,
  metadata ghi base là `XHToken/Spark-X2.5-4B-Base`.
- **Chưa kiểm được:** weight Spark có đúng là `XHToken/Spark-X2.6-4B` hay không. Repo này tìm qua search HF, không có trong
  metadata; file OPD-1024 không có trong repo GGUF của XHToken; metadata ghi base X2.5 còn repo HF ghi X2.6. Vocabulary
  trùng 100% nên tokenizer đúng để đếm token, nhưng không dùng điều này để khẳng định nguồn weight.
- Đáng lưu ý cho so sánh model: Qwen chạy Q4_K_M, Spark chạy BF16. Hai model không cùng mức lượng tử hoá.

## 2. Leaf đếm context như thế nào (fact, đọc từ `frognano/harness/leaf/agent.py`)

Sau mỗi phản hồi, `context_tokens` lấy `usage.total_tokens` do Ollama trả về, tức đã là số thật. Tokenizer chỉ dùng để
cộng phần tool output thêm vào sau phản hồi đó. Episode dừng `max_context_len` khi `context_tokens >= 24576`.

Hệ quả: lỗi bytes/4 của Phase 0c chỉ nằm ở phần tăng của bước cuối, không phải toàn bộ context. Báo cáo Phase 0c đã đánh
giá ảnh hưởng của nó lớn hơn thực tế.

`_count_message_tokens` thử `apply_chat_template` trước. Venv không có `jinja2` (pyproject không khai báo), nên cả hai model
đều đếm bằng `tokenizer.encode(JSON của message)`. Thử riêng với jinja2: template Qwen vẫn lỗi trên list chỉ có tool
message ("No user query found"), còn template Spark chạy được và cho thêm khoảng 15–30 token mỗi bước. Quyết định: **không
thêm jinja2**, để hai model đếm cùng một cách.

## 3. bytes/4 lệch bao nhiêu so với tokenizer thật

Đo trên các tool message lớn nhất của trajectory cũ pytest-7432 (Phase 0c). Tỉ lệ bytes/4 so với số token thật (JSON):

- qwen: 0.77–0.83 (ví dụ 20 898 byte: 5 225 ước lượng so với 6 726 thật)
- spark: 0.66–0.79 (ví dụ 6 491 byte: 1 623 so với 2 310)

Tức bytes/4 **đếm thiếu** tool output khoảng 17–34%. Vì chỉ áp lên phần tăng của bước cuối (mục 2), đây không phải sai số
của cả context.

## 4. Kết quả S3 (1 seed, có tokenizer thật)

Log ghi "Context tokens counted with huggingface:…" cho cả hai, `summary.json` có `token_counter`. Không có lỗi hạ tầng.

| Model | Task | Reward | Exit | Lượt | Context cuối | Giây | Phase 0c (reward/exit/lượt/ctx/s) |
|---|---|---|---|---|---|---|---|
| qwen | pytest-5809 | 1 | agent | 5 | 3 693 | 26 | 1/agent/5/4 648/26 |
| qwen | django-11099 | 1 | agent | 6 | 2 349 | 19 | 1/agent/5/2 280/16 |
| qwen | pytest-7432 | 0 | max_context_len | 18 | 24 933 | 113 | 0/max_context_len/10/25 232/61 |
| spark | pytest-5809 | 1 | agent | 4 | 3 032 | 30 | 1/agent/8/4 608/44 |
| spark | django-11099 | 1 | agent | 5 | 1 900 | 25 | 1/agent/16/14 085/103 |
| spark | pytest-7432 | 1 | agent | 21 | 16 372 | 622 | 1/agent/36/19 864/567 |

Tổng: qwen 2/3 trong 252 s, spark 3/3 trong 770 s.

Nhận định (suy luận, chưa chứng minh): kết quả giống Phase 0c. Số lượt và thời gian khác nhau là do sampling
(temperature 0.6, 1 seed), không đủ để nói đổi tokenizer có tác động. Ca qwen pytest-7432 lần này đi 18 lượt trước khi chạm
trần (lần trước 10), nhiều khả năng do model đi đường khác.

## 5. Ghi chú vận hành

- Lần khởi chạy đầu có lỗi tham số PowerShell (`-File` gộp "qwen,spark" thành một chuỗi), chạy khoảng 30 s với tag mặc định
  cũ và bytes/4. Đã dừng, xoá container và thư mục output, chạy lại. Số liệu trên là của lần chạy đúng.
- Script mới trên PC, trong `phase0\`: `run-phase0d.ps1`, `token_error_check.py`, `token_tool_only_check.py`.
