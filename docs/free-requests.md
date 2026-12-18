# Ra lệnh tự do cho agent (free requests)

Công cụ: [scripts/free_tasks.py](../scripts/free_tasks.py). Mỗi lệnh là một task RedRunner. Agent bắt đầu từ game **gốc**,
không có lỗi nào được cài vào. Đề bài là câu lệnh của bạn. Agent chạy bằng đúng cài đặt của nhánh A2 trong các kỳ thi
([configs/free-a2.yaml](../configs/free-a2.yaml)).

## Chạy nhanh

Các lệnh dưới đây chạy từ thư mục `unity-Harness` trong PowerShell.

Xem danh sách lệnh và trạng thái của từng lệnh:

```powershell
.venv\Scripts\python.exe scripts\free_tasks.py list
```

Chạy agent trên một lệnh. Bước này cần Ollama và dùng GPU. Mặc định chạy cả Qwen3.5-4B lẫn FrogNano-4B, lần lượt:

```powershell
.venv\Scripts\python.exe scripts\free_tasks.py run free-b-jump-high
```

Chạy xong, script tự ghi báo cáo `ket-qua.md` vào thư mục chạy và in đường dẫn. Muốn xem lại báo cáo của lần chạy mới nhất:

```powershell
.venv\Scripts\python.exe scripts\free_tasks.py show free-b-jump-high
```

Một số lựa chọn thêm:
- Chạy một model: thêm `--models qwen3.5-4b`.
- Kiểm tra khô, không gọi model: thêm `--dry-run`.
- Bị ngắt giữa chừng: chạy lại đúng lệnh cũ. Các episode đã xong được giữ lại, và lượt chạy tiếp tục từ chỗ dừng.

## Hai mức lệnh

| Mức | Chấm thế nào | Dùng khi |
|---|---|---|
| **A, chỉ quan sát** | Chỉ biết test cũ của game còn qua hay không. Lệnh làm đúng ý chưa thì **người đọc diff** trong báo cáo quyết định. Agent không sửa gì cũng "qua", nên báo cáo ghi rõ "không sửa gì". | Thử nhanh một ý, chưa cần chấm tự động |
| **B, có tiêu chí** | Có test mục tiêu: test này trượt trên game gốc và qua trên lời giải mẫu. "ĐẠT" nghĩa là đạt tiêu chí và không làm hỏng test nào khác. | Muốn so model hoặc harness, hoặc chạy lặp lại |

Tiêu chí của mức B viết theo một trong hai cách:
1. **Đổi giá trị thiết kế** (`spec`): dùng được khi lệnh chỉ đổi một con số mà test sẵn có đã kiểm, ví dụ độ cao nhảy, tốc độ chạy hay thời gian mở màn hình kết thúc. Builder sửa `Assets/Tests/TestKit/Spec.cs` của task, nên test nhìn thấy và test ẩn cùng kiểm theo giá trị mới. Không cần viết C#.
2. **Test mới** (`hidden/*.cs`, chép thêm một bản vào `visible/*.cs` để agent nhìn thấy): dùng khi lệnh thêm hành vi mới, ví dụ nhảy hai lần.

Nếu lệnh làm một test cũ thành sai (ví dụ nhảy hai lần làm sai test "không nhảy được trên không"), ghi tên test đó vào
`relax`. Mỗi tên bị bỏ khỏi mọi bộ test có nó. Phần lớn test mang cùng tên ở bộ nhìn thấy
(`games/redrunner/Assets/Tests/Visible/VisibleKeypointTests.cs`) và bộ ẩn
(`games/redrunner-hidden/Assets/Tests/Hidden/PlayMode/HiddenKeypointTests.cs`), như `Jump_OnlyFromGround`. Bộ ẩn còn
có thêm test riêng, nên hãy tìm trong cả hai file để không sót test nào mà lệnh làm sai.

## Tạo lệnh mới

**Mức A**

```powershell
.venv\Scripts\python.exe scripts\free_tasks.py new free-a-saw-red --request "Make every saw red."
```

```powershell
.venv\Scripts\python.exe scripts\free_tasks.py run free-a-saw-red
```

**Mức B**
1. Tạo khung:
   ```powershell
   .venv\Scripts\python.exe scripts\free_tasks.py new free-b-run-fast --level B --request "..."
   ```
2. Điền vào `tasks/free-requests/<ID>/request.json`:
   - `targets`: tên test quyết định điểm, dùng tên method như trong `tests/expected.json` của các bộ khác;
   - `solution`: lời giải mẫu dạng `{"path", "old", "new"}`, mỗi `old` phải xuất hiện đúng một lần trong file game;
   - nếu cần thì thêm `spec`, `relax`, hoặc các file `hidden/*.cs` và `visible/*.cs`.
3. Build rồi check. Bước check chỉ dùng Unity và CPU, không cần model, mất khoảng 4–5 phút mỗi lệnh mức B:
   ```powershell
   .venv\Scripts\python.exe scripts\free_tasks.py build free-b-run-fast
   ```
   ```powershell
   .venv\Scripts\python.exe scripts\free_tasks.py check free-b-run-fast
   ```
   Bước check đòi các điều sau, mỗi lần chấm lặp 2 lần và phải ra cùng kết quả:
   - game gốc trượt **đúng** các test mục tiêu và qua mọi test ẩn khác;
   - lời giải mẫu qua mọi test ẩn và mọi test nhìn thấy.
4. Nếu muốn, chạy thử một episode không cần model. Bước này dựng container Docker và Unity Editor của agent, chạy
   test nhìn thấy, áp lời giải mẫu bằng tool Edit, chạy lại test rồi chấm. Không dùng GPU, mất khoảng 3–4 phút:
   ```powershell
   .venv\Scripts\python.exe scripts\free_tasks.py smoke free-b-run-fast
   ```
5. Chạy agent bằng `run`. Lệnh `run` từ chối chạy một lệnh mức B chưa qua check của bản build hiện tại.

Nên viết lệnh bằng tiếng Anh, vì đoạn mô tả chung trong đề bài cũng bằng tiếng Anh. Lệnh luôn được gộp thành một đoạn
văn: harness lấy đoạn đầu tiên của đề bài làm phần "báo lỗi" của task.

## Các lệnh mẫu

| Lệnh | Mức | Ý |
|---|---|---|
| `free-a-mace-slow` | A | Cho chuỳ di chuyển chậm một nửa. Chỉ quan sát diff |
| `free-b-jump-high` | B, `spec` | Nhảy cao 6–7 đơn vị thay vì khoảng 4,8 |
| `free-b-end-fast` | B, `spec` | Màn hình kết thúc mở sau 1 s thay vì 1,5 s |
| `free-b-double-jump` | B, test mới + `relax` | Nhảy hai lần trên không |

## Những gì nên biết

- **Chỉ có nhánh A2.** Các cờ V5 được viết cho bug report: so với vật cùng loại, và nhắc "test qua rồi thì dừng". Với một lệnh cố ý đổi game, các cờ này sẽ đẩy agent quay về game gốc.
- **Tách riêng khỏi demo và các kỳ thi:**
  - cổng Unity 6500–6549; demo Live và các kỳ thi dùng 6410–6499;
  - workspace `uw/fs`, `uw/fe`, `uw/fc`;
  - kết quả trong `../phase0/runs/free/<ID>/<mã build>/`.
  Mỗi lần sửa lệnh sẽ có một mã build mới và một thư mục chạy mới, để episode cũ không bị tính vào lệnh mới.
- **An toàn:** C# do model viết được Editor biên dịch và chạy trên máy host, giống mọi task Leaf-Unity khác. Không đưa
  lệnh tự do lên bản demo công khai.
- Builder cùng các task mẫu nằm trong `tasks/free-requests/` (nguồn) và `tasks/free/` (bản build). Test:
  `tests/test_free_tasks.py`.
