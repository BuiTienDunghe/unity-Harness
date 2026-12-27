# Giao diện Unity Harness

App React để giao lỗi cho model, xem model làm trực tiếp, dừng run và nhắn tiếp. App cũng đọc mọi log đã có của harness.

## Chạy

Chạy mọi lệnh từ thư mục gốc của repo.

```bash
npm --prefix ui install
```

```bash
npm --prefix ui run build
```

```bash
uv run --no-project --with pyyaml python scripts/ui/server.py
```

Mở http://127.0.0.1:8770. Thêm `--open` để tự mở trình duyệt, nếu máy hỗ trợ.

- Server mặc định đọc `docs/reports/*/runs` và `uw/runs` của người dùng Windows, nơi harness ghi log. Run bắt đầu từ terminal tự hiện trong app. Thêm `--runs <thư mục>` để chỉ đọc nơi khác; khi đó app không giao lỗi được.
- Run đang chạy hiện chữ của model khoảng nửa giây một lần. Harness ghi chữ đó vào `trajectory_seed-<n>.live.json`. Đặt `FROGNANO_LIVE_TEXT=0` để tắt.
- Khi sửa giao diện: chạy server, rồi chạy `npm --prefix ui run dev`.

## Giao lỗi

Máy cần có Docker Desktop đang mở, Unity không mở ở chỗ khác, và ít nhất một server model:

| Model | Địa chỉ |
|---|---|
| LFM3 | `http://127.0.0.1:11555/v1` |
| Nanbeige | `http://127.0.0.1:11556/v1` |

Danh sách này nằm ở `SERVERS` trong `scripts/ui/jobs.py`. App không tự mở model, Docker hay Colab. Mỗi lúc chỉ chạy một run.

- **Lỗi có sẵn:** chạy đúng bài trong `tasks/`, có test để chấm.
- **Lỗi tự gõ:** app tìm lỗi có sẵn giống nhất và hỏi lại. Nếu không phải, model nhận bản game không có lỗi cài sẵn và lời của bạn. Run này không có điểm chấm.
- **Nhắn tiếp:** một run mới, chat mới, bắt đầu từ các file mà run trước để lại. Chỉ dùng được khi run trước còn thư mục `assets_seed-<n>`. Nếu run trước là lỗi có sẵn, điểm vẫn chấm lỗi gốc, không chấm lời nhắn mới. App chưa cho nhắn vào giữa lúc model đang chạy.
- **Bản được nộp:** khi mọi test đã pass từ đầu, hoặc yêu cầu do bạn tự gõ, harness giữ nguyên file model để lại, kể cả khi test cũ fail.
- **Dừng:** harness ngắt model rồi tự đóng Unity. Sau 40 giây, nút đổi thành "Tắt hẳn" để tắt ngay tiến trình; khi đó container Docker có thể còn sót lại.

Mỗi run nằm trong `uw/runs/ui-<ngày giờ>/`. Khi run lỗi, đọc `launch.log` trong thư mục đó. API nhận thêm `minutes` (1 tới 30) để giới hạn thời gian của model.

## Kiểm tra

```bash
uv run --no-project --python 3.12 --with pytest --with pytest-cov --with pyyaml python -m pytest tests/test_ui_runs.py --no-cov -q
```

`tests/test_ui_jobs.py` và `tests/test_live_text.py` cần các gói của harness:

```bash
bash ops/gemini/test.sh
```

## Cấu trúc

| Nơi | Nội dung |
|---|---|
| `src/types.ts` | Định dạng dữ liệu chung với `scripts/ui/runs.py` |
| `src/words.ts` | Mọi câu chữ: tên lỗi, test, model và tính năng harness |
| `src/match.ts` | Nhận ra lỗi có sẵn từ lời người dùng gõ |
| `../scripts/ui/jobs.py` | Bắt đầu, dừng và theo dõi run của app |
| `../scripts/ui/launch.py` | Chạy một run bằng Python của harness trên Windows |
| `src/components/Backdrop.tsx` | Nền hạt dither vẽ bằng màu của game |
| `src/replay.ts` | Phát lại một lần chạy đã lưu |
| `src/styles.css` | Màu và bố cục |
| `src/components/ui/` | Component miễn phí của affectUI, giữ nguyên bản gốc |
| `public/clips/` | Video trước và sau khi sửa |

## Nguồn ngoài

- [affectUI](https://www.affectui.com/), các mục miễn phí, MIT.
- [@pierre/diffs](https://diffs.com/docs), Apache-2.0.
- [Lucide](https://lucide.dev/), ISC.
- Geist Sans, Geist Serif và Geist Mono, OFL 1.1 (`public/Geist-LICENSE.txt`). Serif cho tiêu đề và lời model, Sans cho giao diện và harness, Mono cho code và số.
