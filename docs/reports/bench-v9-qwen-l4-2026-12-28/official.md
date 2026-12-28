# So sánh harness sửa lỗi game Unity với mô hình 4B

Bench v9-30 · Qwen3.5-4B (Q4_K_M) · 28/12/2026

## Thiết lập

Bốn harness dùng cùng một mô hình: ours (vf-hehe), Leaf gốc, Pi và Claude Code. Bộ bài gồm 30 bài trên hai game Unity: 12 bài một lỗi, 10 bài hai đến ba lỗi, 5 bài mười lỗi và 3 bài thêm tính năng. Mỗi bài chạy một lần, tối đa 30 phút. Leaf gốc, Pi và Claude Code làm đủ 30 bài; ours mới làm 5 bài mười lỗi. Unity chấm bằng test ẩn mà harness không thấy.

Một bài được tính là sửa trọn khi qua mọi test mục tiêu và không làm hỏng test nào khác. Một lỗi được tính là sửa được khi mọi test gắn với lỗi đó đều qua.

## Bảng 1. Hiệu quả

|  | ours | Leaf gốc | Pi | Claude Code |
|---|---:|---:|---:|---:|
| Sửa trọn, bài 1–3 lỗi | chưa đo | 8/22 (36%) | 9/22 (41%) | 8/22 (36%) |
| – một lỗi | chưa đo | 6/12 (50%) | 6/12 (50%) | 5/12 (42%) |
| – hai đến ba lỗi | chưa đo | 2/10 (20%) | 3/10 (30%) | 3/10 (30%) |
| Lỗi sửa được, bài 10 lỗi | 22/50 (44%) | 15/50 (30%) | 2/50 (4%) | 2/50 (4%) |
| Sửa trọn, bài 10 lỗi | 0/5 (0%) | 0/5 (0%) | 0/5 (0%) | 0/5 (0%) |
| Hoàn thành tính năng mới | chưa đo | 2/3 (67%) | 3/3 (100%) | 2/3 (67%) |

## Bảng 2. Chi phí mỗi bài: trung bình (trung vị)

| Bài 1–3 lỗi | ours | Leaf gốc | Pi | Claude Code |
|---|---:|---:|---:|---:|
| Thời gian, phút | chưa đo | 2,1 (1,6) | 1,1 (0,9) | 3,1 (1,3) |
| Số lượt | chưa đo | 23 (16) | 24 (22) | 62 (24) |
| Token vào | chưa đo | 444k (168k) | 354k (190k) | 3,0M (478k) |
| Token ra | chưa đo | 5,1k (4,7k) | 4,7k (3,4k) | 10,7k (3,7k) |

| Bài 10 lỗi | ours | Leaf gốc | Pi | Claude Code |
|---|---:|---:|---:|---:|
| Thời gian, phút | 22,4 (25,9) | 5,3 (6,1) | 9,9 (3,1) | 2,6 (2,7) |
| Số lượt | 125 (145) | 39 (47) | 287 (63) | 32 (28) |
| Token vào | 3,6M (4,6M) | 1,5M (1,5M) | 16,3M (1,3M) | 1,1M (982k) |
| Token ra | 44,9k (37,3k) | 13,9k (15,1k) | 28,0k (18,3k) | 8,7k (9,9k) |

Một lượt là một lần mô hình trả lời. Token vào cộng dồn qua các lượt, vì mỗi lượt gửi lại cả hội thoại. Số của ours gộp mọi lần thử. Thời gian không gồm mở Unity và chấm điểm. Trung bình cao hơn trung vị nhiều khi có lượt bị lặp đến gần hết giờ.

## Bảng 3. Chi phí cho mỗi kết quả đạt được

|  | ours | Leaf gốc | Pi | Claude Code |
|---|---:|---:|---:|---:|
| Phút / bài sửa trọn, bài 1–3 lỗi | chưa đo | 5,7 | 2,7 | 8,7 |
| Token / bài sửa trọn, bài 1–3 lỗi | chưa đo | 1,2M | 877k | 8,2M |
| Phút / lỗi sửa được, bài 10 lỗi | 5,1 | 1,8 | 24,7 | 6,5 |
| Token / lỗi sửa được, bài 10 lỗi | 833k | 506k | 40,7M | 2,8M |

## Kết quả chính

1. Khi một bài có mười lỗi, ours sửa được 44% số lỗi, Leaf gốc 30%, Pi và Claude Code 4%. Không harness nào sửa trọn một bài mười lỗi.
2. Ở bài một đến ba lỗi, Leaf gốc, Pi và Claude Code ngang nhau: 36–41%. Kiểm định dấu không tìm thấy khác biệt ở cặp nào (p = 1,00).
3. Tính theo chi phí cho mỗi lỗi sửa được ở bài mười lỗi, Leaf gốc rẻ nhất (1,8 phút), rồi đến ours (5,1 phút), Claude Code (6,5 phút) và Pi (24,7 phút). ours sửa được nhiều hơn nhưng tốn thời gian gấp 4,3 lần Leaf gốc cho mỗi bài, vì nó chạy test trong Unity và được thử lại.
4. Ở bài một đến ba lỗi, Pi rẻ nhất: 2,7 phút và 877k token cho mỗi bài sửa trọn.

## Giới hạn

- ours chưa được đo ở 25 bài còn lại trong cùng điều kiện, nên chưa kết luận được về bài một đến ba lỗi.
- Mỗi bài chạy một lần. Ở bài mười lỗi, phần ours hơn Leaf gốc đến từ một bài (9 so với 0 lỗi); bốn bài kia Leaf gốc được 15 lỗi, ours được 13.
- Một test ẩn có thể gộp nhiều lỗi, nên số lỗi sửa được có thể thấp hơn thực tế.
