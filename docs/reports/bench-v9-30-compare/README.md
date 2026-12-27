# So sánh v7, v8-clean và vf-hehe trên `bench-v9-30`

Cả ba bản dùng Qwen3.5-4B, mỗi bài một lần chạy. Bảng được điền dần: **ô trống là chưa có kết quả, và chưa kết luận được gì khi chưa chạy xong.**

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

| Nhóm | Bài | v7 | v8-clean | vf-hehe |
|---|---|---|---|---|
| Một chỗ lỗi | `b9-s1-01` |  |  |  |
| Một chỗ lỗi | `b9-s1-02` |  |  |  |
| Một chỗ lỗi | `b9-s1-03` | qua test, 5 bước, 0.7 phút | qua test, 5 bước, 0.7 phút | qua test, 5 bước, 0.7 phút |
| Một chỗ lỗi | `b9-s1-04` |  |  |  |
| Một chỗ lỗi | `b9-s1-05` |  |  |  |
| Một chỗ lỗi | `b9-s1-06` |  |  |  |
| Một chỗ lỗi | `b9-s1-07` |  |  |  |
| Một chỗ lỗi | `b9-s1-08` | qua test, 3 bước, 0.7 phút | qua test, 3 bước, 0.5 phút | qua test, 3 bước, 0.6 phút |
| Một chỗ lỗi | `b9-s1-09` |  |  |  |
| Một chỗ lỗi | `b9-s1-10` |  |  |  |
| Một chỗ lỗi | `b9-s1-11` |  |  |  |
| Một chỗ lỗi | `b9-s1-12` |  |  |  |
| 2-3 chỗ lỗi | `b9-m23-01` |  |  |  |
| 2-3 chỗ lỗi | `b9-m23-02` |  |  |  |
| 2-3 chỗ lỗi | `b9-m23-03` |  | qua test, 22 bước, 2.6 phút |  |
| 2-3 chỗ lỗi | `b9-m23-04` |  |  |  |
| 2-3 chỗ lỗi | `b9-m23-05` |  |  |  |
| 2-3 chỗ lỗi | `b9-m23-06` | qua test, 34 bước, 9.2 phút | qua test, 20 bước, 1.9 phút | qua test, 19 bước, 2.4 phút |
| 2-3 chỗ lỗi | `b9-m23-07` |  |  |  |
| 2-3 chỗ lỗi | `b9-m23-08` | qua test, 5 bước, 0.3 phút | qua test, 5 bước, 0.8 phút | qua test, 5 bước, 0.5 phút |
| 2-3 chỗ lỗi | `b9-m23-09` |  |  |  |
| 2-3 chỗ lỗi | `b9-m23-10` |  |  |  |
| Thêm tính năng (báo riêng) | `b9-s1-13` |  |  |  |
| Thêm tính năng (báo riêng) | `b9-s1-14` |  |  |  |
| Thêm tính năng (báo riêng) | `b9-s1-15` |  |  |  |
| 10 lỗi trong một bài (báo riêng) | `b9-x10-01` |  |  |  |
| 10 lỗi trong một bài (báo riêng) | `b9-x10-02` |  |  |  |
| 10 lỗi trong một bài (báo riêng) | `b9-x10-03` |  |  |  |
| 10 lỗi trong một bài (báo riêng) | `b9-x10-04` |  |  |  |
| 10 lỗi trong một bài (báo riêng) | `b9-x10-05` |  |  |  |

| Tổng | v7 | v8-clean | vf-hehe |
|---|---|---|---|
| Một chỗ lỗi, 12 bài | qua 2 / 2 đã chạy | qua 2 / 2 đã chạy | qua 2 / 2 đã chạy |
| 2-3 chỗ lỗi, 10 bài | qua 2 / 2 đã chạy | qua 3 / 3 đã chạy | qua 2 / 2 đã chạy |
| Thêm tính năng (báo riêng), 3 bài | chưa chạy | chưa chạy | chưa chạy |
| 10 lỗi trong một bài (báo riêng), 5 bài | chưa chạy | chưa chạy | chưa chạy |

<!-- end of table -->
