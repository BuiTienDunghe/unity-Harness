# So sánh v7, v8-clean và vf-hehe trên `bench-v9-30`

Cả ba bản dùng Qwen3.5-4B, mỗi bài một lần chạy. Các bảng được điền dần: **ô trống là chưa có kết quả, và chưa kết luận được gì khi chưa chạy xong.**

## Cần chạy gì

| Phần | Số lượt | Máy | Trạng thái |
|---|---|---|---|
| `single-1` + `multi-2-3`: 25 bài × 3 bản | 75 | máy chính | đang chạy từ 23:58 ngày 27/12 |
| `stress-10`: 5 bài × 3 bản | 15 | máy thứ hai | chưa chạy |

Một bài phải chạy đủ ba bản trên **cùng một máy**. Hai máy có thể chia nhau các bài khác nhau.

## Chạy giống máy chính (PowerShell)

Cần Docker đang mở, Unity 2022.3.62f3 và model `qwen3.5-4b-128k-fn` trong Ollama. Dùng Python của môi trường đã cài harness.

```powershell
$env:UNITY_EDITOR_PATH = "D:\Unity\Editors\2022.3.62f3\Editor\Unity.exe"
$env:FROGNANO_UNITY_WORKSPACES = "D:\uw"
python scripts/compare_versions.py --suite stress-10 --out D:\out
```

Script tự lấy đúng commit của từng bản (v7 `63413d3`, v8-clean `cfdfb9c`, vf-hehe `1eb3177`) vào thư mục riêng, tự đổi scene cho Coin Arena, và cho ba bản thay phiên chạy trước. Dừng giữa chừng thì gõ lại lệnh, bài đã có điểm không chạy lại. Chạy hai luồng: mở hai cửa sổ, thêm `--shard 1/2` và `--shard 2/2`.

Mã của vf-hehe nằm ở nhánh `vf-hehe`. Nó không được gộp vào `main` vì đụng 9 file với v8-clean; gộp thì không bản nào còn giống bản đã đo.

Điền bảng sau khi chạy:

```powershell
python scripts/compare_table.py D:\out
```

## Luật đọc kết quả (viết trước khi chạy)

- Số chính: số bài **sửa thật** trên 22 bài sửa lỗi. "Sửa thật" là mọi chỗ lỗi được sửa đúng gốc, đọc tay; "qua test" là qua hết test ẩn.
- Ba bài thêm tính năng (`b9-s1-13`, `14`, `15`) và năm bài `stress-10` báo riêng.
- Hai bản chỉ được gọi là khác nhau khi hơn kém từ 6 bài và kiểm định dấu cho p < 0,05. Còn lại là ngang nhau.
- Không sửa harness theo log của bộ này trước khi có đủ kết quả ba bản.
- Cần ghi kèm: tác giả bộ bài cũng là tác giả v8-clean; 15 trong 22 bài có chung chỗ lỗi với bài khác; v8-clean chạy trong Docker thay cho `runtime: local`.

## Kết quả

<!-- table: written by scripts/compare_table.py -->

### 1. Tổng quan

| Nhóm | v7 | v8-clean | vf-hehe |
|---|---|---|---|
| **Số chính: 22 bài sửa lỗi** | qua test 4/4 | qua test 5/5 | qua test 4/4 |
| Một chỗ lỗi (12 bài) | qua test 2/2 | qua test 2/2 | qua test 2/2 |
| 2-3 chỗ lỗi (10 bài) | qua test 2/2 | qua test 3/3 | qua test 2/2 |
| Thêm tính năng (báo riêng) (3 bài) | chưa chạy | chưa chạy | chưa chạy |
| 10 lỗi trong một bài (báo riêng) (5 bài) | chưa chạy | chưa chạy | chưa chạy |

### 2. Hơn thua từng cặp, trên 22 bài sửa lỗi

Tính theo qua test ẩn; sẽ đổi sang sửa thật sau khi đọc tay, chỉ trên bài cả hai bản đã chạy.

| Cặp | Bài chung | Chỉ bản đầu được | Chỉ bản sau được | p (kiểm định dấu) | Kết luận |
|---|---|---|---|---|---|
| v7 và v8-clean | 4/22 | 0 | 0 | 1.00 | chưa chạy xong |
| v7 và vf-hehe | 4/22 | 0 | 0 | 1.00 | chưa chạy xong |
| v8-clean và vf-hehe | 4/22 | 0 | 0 | 1.00 | chưa chạy xong |

### 3. Chi phí, trung vị trên các bài đã chạy đủ ba bản

|  | v7 | v8-clean | vf-hehe |
|---|---|---|---|
| Phút model làm bài (4 bài) | 0.7 | 0.75 | 0.65 |
| Số bước (4 bài) | 5 | 5 | 5 |
| Số lần thử (4 bài) | 1 | 1 | 1 |

### 4. Từng bài

**Một chỗ lỗi**

| Bài | v7 | v8-clean | vf-hehe |
|---|---|---|---|
| `b9-s1-01` |  |  |  |
| `b9-s1-02` |  |  |  |
| `b9-s1-03` | qua test (5 bước, 0.7 phút) | qua test (5 bước, 0.7 phút) | qua test (5 bước, 0.7 phút) |
| `b9-s1-04` |  |  |  |
| `b9-s1-05` |  |  |  |
| `b9-s1-06` |  |  |  |
| `b9-s1-07` |  |  |  |
| `b9-s1-08` | qua test (3 bước, 0.7 phút) | qua test (3 bước, 0.5 phút) | qua test (3 bước, 0.6 phút) |
| `b9-s1-09` |  |  |  |
| `b9-s1-10` |  |  |  |
| `b9-s1-11` |  |  |  |
| `b9-s1-12` |  |  |  |

**2-3 chỗ lỗi**

| Bài | v7 | v8-clean | vf-hehe |
|---|---|---|---|
| `b9-m23-01` |  |  |  |
| `b9-m23-02` |  |  |  |
| `b9-m23-03` |  | qua test (22 bước, 2.6 phút) |  |
| `b9-m23-04` |  |  |  |
| `b9-m23-05` |  |  |  |
| `b9-m23-06` | qua test (34 bước, 9.2 phút) | qua test (20 bước, 1.9 phút) | qua test (19 bước, 2.4 phút) |
| `b9-m23-07` |  |  |  |
| `b9-m23-08` | qua test (5 bước, 0.3 phút) | qua test (5 bước, 0.8 phút) | qua test (5 bước, 0.5 phút) |
| `b9-m23-09` |  |  |  |
| `b9-m23-10` |  |  |  |

**Thêm tính năng (báo riêng)**

| Bài | v7 | v8-clean | vf-hehe |
|---|---|---|---|
| `b9-s1-13` |  |  |  |
| `b9-s1-14` |  |  |  |
| `b9-s1-15` |  |  |  |

**10 lỗi trong một bài (báo riêng)**

| Bài | v7 | v8-clean | vf-hehe |
|---|---|---|---|
| `b9-x10-01` |  |  |  |
| `b9-x10-02` |  |  |  |
| `b9-x10-03` |  |  |  |
| `b9-x10-04` |  |  |  |
| `b9-x10-05` |  |  |  |

<!-- end of table -->

## Các lần chạy trước, cùng Qwen3.5-4B

Số bài **sửa thật**. Các bộ này đã được dùng để phát triển ít nhất một bản, nên chỉ để tham khảo; riêng v7 trên 78 lỗi là bài thi kín lúc nó chạy.

| Bộ | Leaf gốc | v7 | v8-clean | vf-hehe |
|---|---|---|---|---|
| 78 lỗi thi (`exam-v7`) | 26 | **61** (qua test 73) | chưa chạy đủ | chưa chạy |
| 5 lỗi nhiều chỗ (`mp-dev-02, 04, 05, 07, 08`) | chưa chạy | 2 | 4 | 2 |
| 18 bài chọn từ `exam-v7`, tác giả v8-clean báo, máy khác | | | qua test 13 | |

Trên 5 lỗi, chênh dưới 4 lỗi được coi là ngang nhau. Số của vf-hehe ở bộ này là của bản đầu, trước khi sửa khóa đọc.
