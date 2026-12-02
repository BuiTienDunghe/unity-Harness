# Phase 0c: preset dùng chung + S3 nhỏ (PC, 2026-12-01)

Bản gốc chi tiết do phiên trên PC ghi: `C:\Users\dungbt06\unity-harness\phase0\runs\phase0c-report.md`.
Code: nhánh `leaf-local`, patch 0001–0004 trong `phase0/patches/` (0004 = 2a8a011 trên cloud, 2ffea0c trên PC; cùng nội dung).

## Cấu hình đã chốt

Hai tag Ollama mới, tag cũ giữ nguyên:

| Tag | Từ | Tham số Modelfile |
|---|---|---|
| qwen3.5-4b-32k-fn | qwen3.5-4b-32k | num_ctx 32768, temperature 0.6, top_p 0.95, top_k 20, min_p 0, presence_penalty 0, repeat_penalty 1 |
| spark-x2.6-4b-32k-fn | spark-x2.6-4b-32k | giống trên |

Thinking để mặc định (high) cho cả hai, không gửi `reasoning_effort`. Đáng chú ý: Modelfile của tag Qwen cũ có temperature 1 và presence_penalty 1.5; tag Spark cũ không đặt tham số sampling nào. Request vẫn gửi temperature 0.6, nhưng tham số nào Ollama bỏ qua từ request (đã đo được với top_k) thì lấy theo Modelfile, nên S2 cũ có thể không cùng sampling với lần này.

## Kiểm tra verifier bằng lời giải mẫu

| Task | Lời giải mẫu | Code nguyên gốc |
|---|---|---|
| pytest-dev__pytest-5809 | 1 | 0 |
| pytest-dev__pytest-7432 | 1 | 0 |
| django__django-11099 | 1 | 0 |
| psf__requests-1766 | **0** | 0 |
| psf__requests-2317 | **0** | 0 |

Hai task requests bị loại: test gọi https://httpbin.org thật, bộ CA cũ trong image không xác minh được chuỗi chứng chỉ hiện tại của httpbin. Lỗi nằm ở task, không phải ở backend.

## Kết quả chạy (1 lần thử mỗi episode, không có lỗi hạ tầng)

| Lượt | Model | Resolved | Thời gian |
|---|---|---|---|
| S2 (2 task × 3 seed) | qwen-fn | 6/6 | 204 s |
| S2 | spark-fn | 6/6 | 201 s |
| S3 (3 task × 1 seed) | qwen-fn | 2/3 | 196 s |
| S3 | spark-fn | 3/3 | 807 s |

S3 từng episode (reward, exit, số lượt, context cuối, giây):

- qwen pytest-5809: 1, agent, 5, 4648, 26
- qwen django-11099: 1, agent, 5, 2280, 16
- qwen pytest-7432: 0, max_context_len, 10, 25232, 61 (đọc nguyên file nhiều lần, chạm trần 24576)
- spark pytest-5809: 1, agent, 8, 4608, 44
- spark django-11099: 1, agent, 16, 14085, 103
- spark pytest-7432: 1, agent, 36, 19864, 567

VRAM đỉnh: qwen ~4.8 GB, spark ~9.6 GB trên 16 GB.

n = 1 seed, 3 task: không dùng để so sánh model.

## Vấn đề còn lại

1. Số token của tool output là ước lượng. Harness gọi tokenizer HuggingFace bằng tên tag Ollama (401), tiktoken cũng không nhận tên này, nên rơi về bytes/4 trên JSON. Mốc max_context_len (như ca qwen pytest-7432) vì vậy là xấp xỉ. Cách sửa: đặt `FROGNANO_TOKENIZER` thành id tokenizer HF thật của từng model. *Cập nhật 2026-12-02 (Phase 0d): đã sửa. Lỗi này chỉ ảnh hưởng phần tool output của bước cuối, vì phần còn lại của context lấy `usage` thật từ Ollama; xem [phase0d-report.md](phase0d-report.md).*
2. Cần `OPENAI_API_KEY` (bất kỳ giá trị, ví dụ `ollama`), nếu thiếu thì CLI dừng ngay.
3. Venv trên PC thiếu pytest/pytest-cov. Đã cài pytest vào venv. 6 test `test_argv_decoder_round_trips_exactly` fail trên Windows vì `bash` trỏ vào WSL; runtime thật không bị ảnh hưởng (decoder chạy trong container).
4. `git init` của Harbor lỗi "Filename too long" nếu đường dẫn cache quá dài trên Windows.
