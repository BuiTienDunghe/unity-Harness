# Pilot headless — kết quả lần chạy đầu (2026-12-01)

Máy: PC-dungbt, RTX 5060 Ti 16GB, Ollama, model `qwen3.5-4b-32k` (qwen3.5:4b Q4_K_M, num_ctx 32768).
Backend: **headless** (dotnet + NUnit). Đây là số proxy: PlayMode test và lớp MonoBehaviour chưa được chấm; số chính cần Unity 2022.3 LTS.
60 episode = 10 task × {F2, F4} × 3 seed, max 30 lượt. Tổng thời gian khoảng 45 phút, không có crash harness, không có lời gọi tool phải parse từ text, không lần nào phải cắt context.

## Kết quả (sinh tự động từ runs/, chép nguyên văn)

| condition | success (95% CI theo task) | code | asset | feature | median s/episode | p90 s | median lượt | regression |
|---|---|---|---|---|---|---|---|---|
| F2 | 93% (83–100%) | 93% | 100% | 83% | 33 | 83 | 9 | 0% |
| F4 | 90% (77–100%) | 80% | 100% | 100% | 26 | 56 | 6 | 0% |

Khác biệt theo cặp F4 − F2 = −0.03 (−0.20 đến +0.10), n = 10 task.

Chi phí (median): prompt token F2 36 688 / F4 16 106; completion token 860 / 662; thời gian model 28 s / 20 s.

GO/NO-GO: điểm sàn trên task dễ 88%; median 31 s/episode; tỉ lệ thất bại do lặp vòng + bịa API 0%. Ngưỡng chưa chốt nên chưa có kết luận GO/NO-GO chính thức.

## 5 episode thất bại (đã đọc tay từng trajectory)

- c5-cooldown-not-reset, seed 1, cả F2 và F4: hết 30 lượt. Đây là task khó nhất; các seed khác cũng cần 11–22 lượt.
- f2-dead-cannot-attack, F2 seed 1: sửa sai chỗ (thêm kiểm tra ở GameSimulation.EnemiesAct thay vì CombatRules.CanAttack). Test nội bộ pass, hidden test fail.
- c2-damage-zero, F4 seed 0 và 2: sửa thành `attack - armor` hoặc `Math.Max(0, ...)`, bỏ sót luật "tối thiểu 1 damage". Test nhìn thấy không kiểm luật này, hidden test bắt được. Verifier hai tầng hoạt động đúng như thiết kế.

## Lỗi đo lường đã phát hiện và đã sửa trong code

Cột localization hit@5 cho lỗi code (22% / 26%) bị **thấp sai**. Nguyên nhân: harness lấy method bao quanh vị trí đầu chuỗi `old` của lệnh edit. Model nhỏ hay đưa cả dòng chữ ký method vào `old`, nên harness ghi nhận nhầm sang method phía trên. Đã sửa (lấy ký tự đầu tiên khác nhau giữa trước và sau khi sửa) và thêm `scripts/recompute_localization.py` để tính lại từ trajectory. Số success không bị ảnh hưởng. Taxonomy cũng có thêm nhãn `wrong_location` và `passes_visible_fails_hidden` thay cho "other".

## Đọc kết quả (nhận định, không phải fact)

1. **Không có vấn đề điểm sàn, mà có vấn đề trần.** Model 4B giải 90%+ nên bộ task pilot quá dễ để phân biệt F0–F4. CI của chênh lệch F4−F2 trùm qua 0, nên chưa nói được gì về H1/H2.
2. **Task asset đạt 100% ở cả F2 lẫn F4.** Suy luận: project quá nhỏ (3 prefab). Thêm vào đó, thông báo lỗi Unity đã nêu sẵn tên object/component, nên mapping chưa có gì để thêm. Muốn kiểm H1/H2 cần lỗi asset không có exception (sai giá trị) trong project có nhiều prefab/scene gây nhiễu.
3. **F4 có dấu hiệu rẻ hơn:** ít lượt hơn (6 so với 9) và khoảng một nửa số prompt token. Đây mới là median, chưa có CI, nên chỉ coi là tín hiệu để kiểm lại.
4. **Thời gian ~30 s/episode chỉ đúng với headless.** Unity batchmode mỗi lần chạy test là một lần khởi động Editor, nên thời gian thật chắc chắn dài hơn. Mức dài hơn bao nhiêu thì phải đo.

## Việc tiếp theo

- Cài Unity 2022.3 LTS (Unity Hub, cần đăng nhập license), rồi chạy `validate_verifier.py --backend unity` và pilot trên Unity.
- Nhóm chốt ngưỡng GO/NO-GO trong `configs/pilot.yaml`.
- Làm bộ task khó hơn cho tập dev: lỗi nhiều chỗ, lỗi asset không có exception, project có prefab/scene gây nhiễu, thêm điều kiện F0/F1 để có đối chứng.
