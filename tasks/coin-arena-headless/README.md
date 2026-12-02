# coin-arena-headless

Mười task của pilot cũ (`legacy/unity-harness-pilot/tasks/pilot`) ở định dạng Harbor, để Leaf gốc chạy trên task game
qua `DockerTaskRuntime`. Thư mục này được sinh tự động, đừng sửa tay:

```bash
python scripts/coin_arena_harbor.py export        # cần dotnet 8 SDK trên máy sinh (để đo baseline hidden test)
python scripts/coin_arena_harbor.py build-image   # image leaf-unity-headless:2, cần trên máy chạy eval
```

Mỗi task: `workspace/` là project đã tiêm lỗi (không có hidden test); `tests/` có hidden test EditMode, bản gốc của
`Assets/Tests`, bản runner riêng của verifier, `grade.py` và `expected.json`; `solution/` là lời giải mẫu.

Chấm điểm giống `harness/evaluator.py` của pilot: reward 1 khi project compile được và mọi target hidden test chạy được
headless đều pass. Target PlayMode không chạy được headless nên bị bỏ qua (ghi trong `not_evaluated_headless`).
Regression, asset hỏng và lỗi compile được ghi trong `/logs/verifier/reward.json` nhưng không tính vào reward.

Giới hạn (giống backend headless của pilot): không chạy PlayMode test, không thấy thay đổi trong lớp MonoBehaviour hay
`AssetConfigLoader`. Ví dụ ở task a1, sửa bằng `[RequireComponent]` trong `PlayerController.cs` là hợp lệ trong Unity
nhưng headless không chấm được. Số liệu chính vẫn phải lấy từ Unity thật.
