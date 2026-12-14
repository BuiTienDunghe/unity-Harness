# Kết quả kỳ thi (bản gọn, 1 seed)

## Tổng hợp theo nhánh

| Model | Nhánh | Task | Giải | Sạch (không hồi quy) | Bước TB | Bước đến khi giải (trung vị) | Lượt bị cắt | Chạy lại cả episode (giải được) | Lỗi tool | Reasoning chars (trung vị) | Context đỉnh (trung vị) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Qwen3.5-4B | A2 | 30 | 20 (67%) | 19 | 30.5 | 19.0 | 0 | 0 (0) | 78/947 (8%) | 13388.5 | 27215.5 |
| Qwen3.5-4B | A1 | 30 | 14 (47%) | 14 | 32.5 | 17.5 | 8 | 0 (0) | 59/1102 (5%) | 16606.5 | 47593.0 |
| Qwen3.5-4B | A0 | 30 | 6 (20%) | 6 | 28.7 | 11.5 | 10 | 2 (0) | 24/867 (3%) | - | 43432 |
| Qwen3.5-4B | HA2 | 5 | 4 (80%) | 4 | 26.2 | 18.0 | 0 | 0 (0) | 1/137 (1%) | 15213 | 36994 |
| Qwen3.5-4B | HA1 | 5 | 3 (60%) | 3 | 38.8 | 27 | 1 | 1 (0) | 17/191 (9%) | 25636 | 70215 |
| FrogNano-4B | A2 | 30 | 21 (70%) | 20 | 35.8 | 32 | 0 | 0 (0) | 31/1107 (3%) | 26169.5 | 39695.0 |
| FrogNano-4B | A1 | 30 | 17 (57%) | 17 | 42.2 | 40 | 0 | 1 (0) | 51/1324 (4%) | 26952.0 | 43528.5 |
| FrogNano-4B | HA2 | 5 | 3 (60%) | 3 | 40.8 | 43 | 0 | 0 (0) | 6/216 (3%) | 39397 | 48430 |
| FrogNano-4B | HA1 | 5 | 3 (60%) | 3 | 43.6 | 35 | 0 | 0 (0) | 10/216 (5%) | 35238 | 45802 |

## So sánh cặp (McNemar chính xác, hai phía)

| Model | So sánh | Cặp | Chỉ nhánh đầu giải | Chỉ nhánh sau giải | p |
|---|---|---:|---:|---:|---:|
| Qwen3.5-4B | A2 vs A1 | 30 | 7 | 1 | 0.0703 |
| Qwen3.5-4B | A2 vs A0 | 30 | 15 | 1 | 0.0005 |
| Qwen3.5-4B | A1 vs A0 | 30 | 11 | 3 | 0.0574 |
| Qwen3.5-4B | HA2 vs HA1 | 5 | 1 | 0 | 1.0000 |
| FrogNano-4B | A2 vs A1 | 30 | 6 | 2 | 0.2891 |
| FrogNano-4B | HA2 vs HA1 | 5 | 0 | 0 | 1.0000 |
| Gộp 2 model | A2 vs A1 | 60 | 13 | 3 | 0.0213 |
| Gộp 2 model | A2 vs A0 | 30 | 15 | 1 | 0.0005 |
| Gộp 2 model | A1 vs A0 | 30 | 11 | 3 | 0.0574 |
| Gộp 2 model | HA2 vs HA1 | 10 | 1 | 0 | 1.0000 |

## Thành phần lớp agent trong A2 (bật bao nhiêu lần, tỉ lệ giải khi bật / không bật)

| Model | Thành phần | Episode có bật | Tổng lần bật | Giải khi bật | Giải khi không bật |
|---|---|---:|---:|---:|---:|
| Qwen3.5-4B A2 | value_notes | 6/30 | 7 | 3/6 | 17/24 |
| Qwen3.5-4B A2 | fixation_notes | 1/30 | 1 | 0/1 | 20/29 |
| Qwen3.5-4B A2 | tool_repairs | 5/30 | 9 | 1/5 | 19/25 |
| Qwen3.5-4B A2 | read_outlines | 14/30 | 20 | 7/14 | 13/16 |
| Qwen3.5-4B A2 | test_reminders | 12/30 | 14 | 6/12 | 14/18 |
| Qwen3.5-4B A2 | edit_reindent | 12/30 | 17 | 9/12 | 11/18 |
| Qwen3.5-4B HA2 | value_notes | 2/5 | 6 | 1/2 | 3/3 |
| Qwen3.5-4B HA2 | fixation_notes | 1/5 | 1 | 0/1 | 4/4 |
| Qwen3.5-4B HA2 | tool_repairs | 0/5 | 0 | - | 4/5 |
| Qwen3.5-4B HA2 | read_outlines | 4/5 | 5 | 3/4 | 1/1 |
| Qwen3.5-4B HA2 | test_reminders | 2/5 | 5 | 1/2 | 3/3 |
| Qwen3.5-4B HA2 | edit_reindent | 3/5 | 19 | 2/3 | 2/2 |
| FrogNano-4B A2 | value_notes | 4/30 | 6 | 4/4 | 17/26 |
| FrogNano-4B A2 | fixation_notes | 0/30 | 0 | - | 21/30 |
| FrogNano-4B A2 | tool_repairs | 4/30 | 12 | 1/4 | 20/26 |
| FrogNano-4B A2 | read_outlines | 19/30 | 23 | 13/19 | 8/11 |
| FrogNano-4B A2 | test_reminders | 11/30 | 13 | 9/11 | 12/19 |
| FrogNano-4B A2 | edit_reindent | 9/30 | 13 | 9/9 | 12/21 |
| FrogNano-4B HA2 | value_notes | 4/5 | 11 | 3/4 | 0/1 |
| FrogNano-4B HA2 | fixation_notes | 1/5 | 1 | 0/1 | 3/4 |
| FrogNano-4B HA2 | tool_repairs | 1/5 | 1 | 0/1 | 3/4 |
| FrogNano-4B HA2 | read_outlines | 5/5 | 5 | 3/5 | - |
| FrogNano-4B HA2 | test_reminders | 5/5 | 8 | 3/5 | - |
| FrogNano-4B HA2 | edit_reindent | 2/5 | 16 | 1/2 | 2/3 |

Cột "giải khi bật" là tương quan, không phải tác động: ghi chú lặp mục tiêu, nhắc chạy test hay sửa lời gọi tool chỉ bật khi agent đang gặp khó, nên episode có bật thường là episode khó hơn.

## Episode không hoàn tất

- Qwen3.5-4B A0 `rr-test-a1-saw-collider`: repeat-loop (tính là không giải)

Chạy lại sau khi sửa bộ chấm (BTD-v2 `5e11273`, 14/12 04:19–04:58): `rr-test-a1-groundcheck-ref` ở Qwen A2/A1/A0 và FrogNano A2/A1 (đích "*" trước đó không chấm được), `rr-ho-a3-gravity-ovr` ở FrogNano HA1 (thư mục chấm sót lại). Chỉ các episode có lỗi chứa "reference solution" được chạy lại.
