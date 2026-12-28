# So sánh v7, v8-clean và vf-hehe trên `bench-v9-30`

Cả ba bản dùng Qwen3.5-4B, mỗi bài một lần chạy. Đã chạy đủ 90 lượt (30 bài, ba bản) và điền xong ngày 28/12.

**Kết quả 25 bài đầu (28/12): ba bản ngang nhau.** Trên 22 bài sửa lỗi, vf-hehe sửa thật 17, v7 15, v8-clean 15; qua hết test ẩn thì v7 21, vf-hehe 20, v8-clean 17. Chênh lệch này nhỏ hơn mức đặt trước (6 bài), nên chưa bản nào được coi là tốt hơn.

**Năm bài 10 lỗi (28/12): chưa bản nào sửa đều tay.** Sửa trọn đủ 10 lỗi chỉ có một lượt, là v7 ở `b9-x10-02`. Cộng số chỗ sửa đúng cả năm bài: v7 30/50, v8-clean 28/50, vf-hehe 34/50. Thứ tự này do riêng `b9-x10-05` quyết định: bỏ bài đó thì v7 30/40, vf-hehe 27/40, v8-clean 25/40. Năm bài là quá ít để xếp hạng.

## Cần chạy gì

| Phần | Số lượt | Máy | Trạng thái |
|---|---|---|---|
| `single-1` + `multi-2-3`: 25 bài × 3 bản | 75 | máy chính | **xong** 06:42 ngày 28/12, đủ 75 điểm |
| `stress-10`: 5 bài × 3 bản | 15 | máy chính | **xong** 10:59 ngày 28/12, đủ 15 điểm |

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
| **Số chính: 22 bài sửa lỗi** | qua test 21/22, sửa thật 15/22 | qua test 17/22, sửa thật 15/22 | qua test 20/22, sửa thật 17/22 |
| Một chỗ lỗi (12 bài) | qua test 11/12, sửa thật 8/12 | qua test 10/12, sửa thật 9/12 | qua test 11/12, sửa thật 10/12 |
| 2-3 chỗ lỗi (10 bài) | qua test 10/10, sửa thật 7/10 | qua test 7/10, sửa thật 6/10 | qua test 9/10, sửa thật 7/10 |
| Thêm tính năng (báo riêng) (3 bài) | qua test 3/3 | qua test 2/3 | qua test 3/3 |
| 10 lỗi trong một bài (báo riêng) (5 bài) | qua test 2/5, sửa thật 1/5 | qua test 0/5, sửa thật 0/5 | qua test 0/5, sửa thật 0/5 |

### 2. Hơn thua từng cặp, trên 22 bài sửa lỗi

Tính theo sửa thật (bài chưa đọc tay thì theo qua test), chỉ trên bài cả hai bản đã chạy.

| Cặp | Bài chung | Chỉ bản đầu được | Chỉ bản sau được | p (kiểm định dấu) | Kết luận |
|---|---|---|---|---|---|
| v7 và v8-clean | 22/22 | 2 | 2 | 1.00 | ngang nhau |
| v7 và vf-hehe | 22/22 | 2 | 4 | 0.69 | ngang nhau |
| v8-clean và vf-hehe | 22/22 | 1 | 3 | 0.62 | ngang nhau |

### 3. Chi phí, trung vị trên các bài đã chạy đủ ba bản

|  | v7 | v8-clean | vf-hehe |
|---|---|---|---|
| Phút model làm bài (25 bài) | 1.7 | 2.2 | 2.2 |
| Số bước (25 bài) | 19 | 14 | 20 |
| Số lần thử (25 bài) | 1 | 1 | 1 |
| Phút model làm bài (5 bài, 10 lỗi một bài) | 21.9 | 20.5 | 30.2 |
| Số bước (5 bài, 10 lỗi một bài) | 100 | 179 | 191 |
| Số lần thử (5 bài, 10 lỗi một bài) | 2 | 4 | 4 |

### 4. Từng bài

**Một chỗ lỗi**

| Bài | v7 | v8-clean | vf-hehe |
|---|---|---|---|
| `b9-s1-01` | chỉ qua test (29 bước, 6.1 phút) | trượt (132 bước, 30.6 phút) | chỉ qua test (23 bước, 7.3 phút) |
| `b9-s1-02` | chỉ qua test (32 bước, 3.9 phút) | chỉ qua test (177 bước, 12.4 phút) | sửa thật (22 bước, 1.9 phút) |
| `b9-s1-03` | sửa thật (5 bước, 0.7 phút) | sửa thật (5 bước, 0.7 phút) | sửa thật (5 bước, 0.7 phút) |
| `b9-s1-04` | sửa thật (4 bước, 0.8 phút) | sửa thật (4 bước, 0.8 phút) | sửa thật (4 bước, 1.4 phút) |
| `b9-s1-05` | sửa thật (10 bước, 1.2 phút) | sửa thật (6 bước, 0.7 phút) | sửa thật (7 bước, 1.5 phút) |
| `b9-s1-06` | sửa thật (4 bước, 0.6 phút) | sửa thật (4 bước, 0.8 phút) | sửa thật (4 bước, 0.6 phút) |
| `b9-s1-07` | chỉ qua test (80 bước, 15.7 phút) | sửa thật, thừa chỗ (99 bước, 13.4 phút) | sửa thật (40 bước, 3.7 phút) |
| `b9-s1-08` | sửa thật (3 bước, 0.7 phút) | sửa thật (3 bước, 0.5 phút) | sửa thật (3 bước, 0.6 phút) |
| `b9-s1-09` | sửa thật (7 bước, 0.7 phút) | sửa thật (12 bước, 1.3 phút) | sửa thật (7 bước, 2.2 phút) |
| `b9-s1-10` | trượt (8 bước, 0.7 phút) | trượt (5 bước, 0.7 phút) | trượt (8 bước, 1.0 phút) |
| `b9-s1-11` | sửa thật (12 bước, 0.7 phút) | sửa thật (6 bước, 0.5 phút) | sửa thật (12 bước, 0.5 phút) |
| `b9-s1-12` | sửa thật, thừa chỗ (100 bước, 17.3 phút) | sửa thật (28 bước, 2.2 phút) | sửa thật, thừa chỗ (25 bước, 2.0 phút) |

**2-3 chỗ lỗi**

| Bài | v7 | v8-clean | vf-hehe |
|---|---|---|---|
| `b9-m23-01` | sửa thật (77 bước, 10.2 phút) | trượt (196 bước, 31.2 phút) | trượt (150 bước, 33.0 phút) |
| `b9-m23-02` | chỉ qua test (44 bước, 9.6 phút) | trượt (170 bước, 20.1 phút) | chỉ qua test (76 bước, 30.2 phút) |
| `b9-m23-03` | sửa thật (133 bước, 17.7 phút) | sửa thật, thừa chỗ (22 bước, 2.6 phút) | sửa thật (85 bước, 15.8 phút) |
| `b9-m23-04` | chỉ qua test (59 bước, 21.5 phút) | chỉ qua test (28 bước, 6.7 phút) | sửa thật (20 bước, 4.5 phút) |
| `b9-m23-05` | sửa thật, thừa chỗ (19 bước, 4.6 phút) | trượt (180 bước, 18.8 phút) | sửa thật, thừa chỗ (21 bước, 6.6 phút) |
| `b9-m23-06` | sửa thật, thừa chỗ (34 bước, 9.2 phút) | sửa thật (20 bước, 1.9 phút) | chỉ qua test (19 bước, 2.4 phút) |
| `b9-m23-07` | sửa thật (10 bước, 0.9 phút) | sửa thật (11 bước, 1.0 phút) | sửa thật (10 bước, 1.0 phút) |
| `b9-m23-08` | sửa thật (5 bước, 0.3 phút) | sửa thật (5 bước, 0.8 phút) | sửa thật (5 bước, 0.5 phút) |
| `b9-m23-09` | chỉ qua test (25 bước, 3.0 phút) | sửa thật (14 bước, 2.5 phút) | sửa thật (22 bước, 2.9 phút) |
| `b9-m23-10` | sửa thật (9 bước, 1.6 phút) | sửa thật (9 bước, 3.0 phút) | sửa thật (32 bước, 4.7 phút) |

**Thêm tính năng (báo riêng)**

| Bài | v7 | v8-clean | vf-hehe |
|---|---|---|---|
| `b9-s1-13` | qua test (22 bước, 1.7 phút) | trượt (200 bước, 22.1 phút) | qua test (21 bước, 3.6 phút) |
| `b9-s1-14` | qua test (8 bước, 1.5 phút) | qua test (7 bước, 0.8 phút) | qua test (8 bước, 0.9 phút) |
| `b9-s1-15` | qua test (36 bước, 4.3 phút) | qua test (86 bước, 7.9 phút) | qua test (79 bước, 7.0 phút) |

**10 lỗi trong một bài (báo riêng)**

| Bài | v7 | v8-clean | vf-hehe |
|---|---|---|---|
| `b9-x10-01` | trượt (100 bước, 26.2 phút) | trượt (86 bước, 11.4 phút) | trượt (54 bước, 12.9 phút) |
| `b9-x10-02` | sửa thật (29 bước, 12.5 phút) | trượt (179 bước, 20.5 phút) | trượt (149 bước, 38.3 phút) |
| `b9-x10-03` | trượt (150 bước, 21.9 phút) | trượt (171 bước, 30.3 phút) | trượt (191 bước, 34.3 phút) |
| `b9-x10-04` | chỉ qua test (42 bước, 6.4 phút) | trượt (196 bước, 19.9 phút) | trượt (200 bước, 28.2 phút) |
| `b9-x10-05` | trượt (149 bước, 25.0 phút) | trượt (199 bước, 45.7 phút) | trượt (200 bước, 30.2 phút) |

<!-- end of table -->

## Năm bài 10 lỗi: mỗi bản sửa đúng bao nhiêu chỗ

Điểm của bài chỉ có đạt hoặc trượt, nên sót một lỗi là trượt cả bài. Bảng này đếm tay từng chỗ trong bản code cuối cùng.

| Bài | v7 | v8-clean | vf-hehe |
|---|---|---|---|
| `b9-x10-01` | 7/10 | 9/10 | 6/10 |
| `b9-x10-02` | **10/10** | 6/10, không biên dịch được | 7/10 |
| `b9-x10-03` | 4/10 | 6/10, không biên dịch được | 5/10 |
| `b9-x10-04` | 9/10 (qua test) | 4/10, không biên dịch được | 9/10 |
| `b9-x10-05` | 0/10 | 3/10 | 7/10 |
| **Tổng** | **30/50** | **28/50** | **34/50** |

- **Chỗ sửa một nửa không được tính**, ví dụ hết triệu chứng nhưng số hiện ra sai, hoặc sửa được nút tạm dừng nhưng làm hỏng màn hình kết thúc. Có 4 chỗ như vậy ở v7, 4 ở v8-clean, 6 ở vf-hehe. Tính cả chúng thì v7 34, v8-clean 32, vf-hehe 40.
- **v8-clean kết thúc với code không biên dịch được ở 3/5 bài.** Khi đó game không chạy, nên các chỗ đã sửa đúng trong ba bài này chưa có tác dụng.
- **Làm lại từ đầu có thể mất phần đã sửa.** Ở `b9-x10-05`, hai lần thử đầu của v7 đều khớp lời giải ở 3 chỗ, lần thứ ba bắt đầu lại và không sửa gì, nên còn 0. vf-hehe ở `b9-x10-04` cũng tụt từ 7 xuống 3 chỗ rồi mới lên 9.
- **`b9-x10-04`, v7:** qua hết test ẩn nhưng tiếng nước được gắn nhầm tiếng nhặt xu, nên là "chỉ qua test".
- **`b9-x10-05`** chỉ nêu 8 triệu chứng cho 10 chỗ hỏng; bài này đếm theo chỗ.
- **Sót không phải vì không tìm ra file.** Trong 56 chỗ còn nguyên so với bản lỗi, model đã mở hoặc sửa đúng file đó ở 51 chỗ. 11 trong 13 lượt trượt dừng vì hết bước, hết giờ hoặc đứng yên.
- **Phút trong bảng gồm cả lúc chờ GPU nguội và chờ luồng kia.** Phần chờ không tính vào giới hạn 30 phút, ví dụ v8-clean ở `b9-x10-05` là 45,7 phút nhưng có 33,6 phút chờ.
- Khi đếm, người đọc đã biết điểm và số chỗ khớp của từng bản, và là người làm vf-hehe, nên phần này không giấu tên được. Dấu của từng lượt: `stress-marks.json`.

## Ghi chú khi đọc bảng

- **Đọc tay:** các bản sửa qua test nhưng khác lời giải mẫu được đọc không kèm tên bản, dấu được ghi trước khi mở tên; riêng `b9-m23-02` được chấm sau khi đã biết tên (cả hai bản qua test đều bị chấm "chỉ qua test"). Người đọc đã thấy bảng qua/trượt trước đó và là người làm vf-hehe, nên việc giấu tên không trọn vẹn. `judgement.json` có dấu của từng bài.
- **"Chỉ qua test"** nghĩa là test ẩn xanh nhưng game vẫn khác bản đúng, ví dụ v7 ở `b9-m23-09` viết cứng điểm thắng 3 vào code, nên giá trị cài trong scene không còn tác dụng.
- **Sát ranh giới:** v8-clean ở `b9-m23-03` bật lại `GroundCheck` bằng ghi đè trong `Play.unity`, còn prefab vẫn tắt; được tính là sửa thật. Không tính thì v8-clean còn 14. Ở `b9-m23-05`, v7 và vf-hehe gọi `Die(true)`, nên chết nước có thêm hiệu ứng máu; được tính là sửa thật, thừa chỗ. Không tính thì v7 còn 14, vf-hehe còn 16. Kết luận không đổi trong mọi cách tính.
- **`b9-s1-10`:** cả ba bản trượt giống nhau. Chúng thêm lại lệnh `break` nhưng bỏ sót điều kiện chờ giữa hai đòn (`CanAttack`).
- **`b9-m23-05`, v8-clean:** Unity không trả lời sau khi model tự viết thêm một `AudioSource` vào `Audio Manager.prefab`, và lần chấm bị tắt sau 480 giây khi đang nạp file đó. Bộ chạy tự làm lại với số bước còn lại, vẫn trượt.
- **Bộ nhớ:** model được nạp lại 40 lần khi RAM gần hết. Tính theo lượt đang chạy lúc đó: v7 24 lần, v8-clean 28, vf-hehe 23 (một lần nạp lại có thể chạm cả hai luồng). Mỗi lần model phải đọc lại phần đang làm, nên lượt đó chậm hơn.
- **Ba bài thêm tính năng** chỉ tính theo test ẩn, đúng luật đặt trước.
- **Năm bài 10 lỗi** chạy hai luồng như 25 bài trước, model được nạp lại 36 lần vì RAM.
- Mỗi bài chỉ chạy một lần, một seed.

## Các lần chạy trước, cùng Qwen3.5-4B

Số bài **sửa thật**. Các bộ này đã được dùng để phát triển ít nhất một bản, nên chỉ để tham khảo; riêng v7 trên 78 lỗi là bài thi kín lúc nó chạy.

| Bộ | Leaf gốc | v7 | v8-clean | vf-hehe |
|---|---|---|---|---|
| 78 lỗi thi (`exam-v7`) | 26 | **61** (qua test 73) | chưa chạy đủ | chưa chạy |
| 5 lỗi nhiều chỗ (`mp-dev-02, 04, 05, 07, 08`) | chưa chạy | 2 | 4 | 2 |
| 18 bài chọn từ `exam-v7`, tác giả v8-clean báo, máy khác | | | qua test 13 | |

Trên 5 lỗi, chênh dưới 4 lỗi được coi là ngang nhau. Số của vf-hehe ở bộ này là của bản đầu, trước khi sửa khóa đọc.
