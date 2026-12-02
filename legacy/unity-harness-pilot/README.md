# unity-harness (Leaf-Unity)

Base code cho đề tài "Harness cho coding agent dưới 6B sửa lỗi game Unity" (Nhóm 03).
Repo này hiện thực phần **pilot 2 tuần** trong kế hoạch: một game Unity nhỏ, 10 task có ground truth vị trí lỗi,
harness agent cho model nhỏ, năm điều kiện phản hồi F0–F4, Runtime-to-Asset Mapping, verifier hai tầng và báo cáo GO/NO-GO.

## Cấu trúc

```
games/coin-arena/            Project Unity 2022.3 LTS (trước Unity 6, để tương thích SWE-game-bench)
  Assets/Scripts/Core/       Luật chơi thuần C# (asmdef noEngineReferences) -> chạy được cả không có Unity
  Assets/Scripts/*.cs        Lớp MonoBehaviour mỏng + AssetConfigLoader (điểm duy nhất asset đi vào simulation)
  Assets/Prefabs, Scenes     Player/Coin/Enemy.prefab, Main.unity (YAML sinh bởi games/_tools/gen_coin_arena.py)
  Assets/Tests/Visible       Verifier nội bộ: keypoint test, agent được chạy
  Assets/Editor/Harness      Cầu nối Editor: thao tác asset qua SerializedObject, dump API Unity theo version
games/coin-arena-hidden/     Hidden test (EditMode + PlayMode). Không bao giờ nằm trong workspace của agent
tasks/pilot/*.yaml           10 task: 5 lỗi code, 3 lỗi asset, 2 tính năng
harness/
  agent.py                   Vòng lặp Leaf-Unity: 1 tool/lượt, chèn số lượt còn lại
  tools.py                   5 tool Leaf + run_tests, find_references, unity_api, asset_* ; cấm sửa YAML bằng text
  feedback.py                F0 PASS/FAIL · F1 log thô · F2 phản ví dụ 3 trường · F3 +khoanh vùng code · F4 +code&asset
  counterexample.py          Log test -> phản ví dụ (điều kiện vi phạm, mong đợi/thực tế, tick)
  localize.py                code_only (F3) và runtime_to_asset (F4, Runtime-to-Asset Mapping)
  unity_index.py, unity_yaml.py  Index GUID/script/component/field; đọc-sửa YAML có cấu trúc
  mutation.py                Toán tử mutation code + asset, chia họ (family) để tách dev/test
  evaluator.py               Evaluator ngoài: hidden test, regression, hit@k (file/fine, code/asset)
  taxonomy.py                Nhãn thất bại heuristic: looping, hallucinated_api, asset_not_found, ...
  backends/unity.py          Unity batchmode: Test Runner + executeMethod
  backends/headless.py       dotnet + NUnit cho phần không phụ thuộc Unity (proxy, có giới hạn, xem dưới)
  report.py                  Báo cáo pilot, bootstrap CI theo task, so sánh theo cặp, bảng GO/NO-GO
configs/pilot.yaml           Cấu hình pilot (model, điều kiện, seed, ngưỡng GO/NO-GO)
scripts/                     check_env.py, validate_verifier.py, run_pilot.py, report.py
```

## Chạy

```bash
pip install -r requirements.txt
python scripts/check_env.py --base-url http://localhost:11434/v1 --model qwen3.5:4b

# 1) Kiểm chứng verifier trước (không cần model)
python scripts/validate_verifier.py --backend unity      # hoặc --backend headless
# 2) Pilot
python scripts/run_pilot.py configs/pilot.yaml           # Unity + model local
python scripts/run_pilot.py configs/pilot-headless.yaml  # không có Unity
```

Kết quả từng episode nằm ở `runs/<name>/<model>/<condition>/<task>/s<seed>/` (`trajectory.jsonl`, `result.json`,
`final.diff`). Báo cáo tổng ở `reports/`.

Ollama mặc định nạp model với context 8192 và cắt đầu hội thoại khi vượt, không báo lỗi. Tạo một tag riêng có context lớn hơn:
`ollama show qwen3.5:4b --modelfile > Modelfile`, thêm dòng `PARAMETER num_ctx 32768`, rồi `ollama create qwen3.5-4b-32k -f Modelfile`.
Harness cũng tự rút gọn output tool cũ khi hội thoại vượt `context_tokens` trong config.

Model được gọi qua API dạng OpenAI (`/v1/chat/completions` có `tools`), nên Ollama, vLLM, llama.cpp server hay
LM Studio đều dùng được. Nếu model in lời gọi tool ra text (`<tool_call>{...}</tool_call>`) thay vì dùng field
`tool_calls`, harness vẫn bắt được và ghi lại `parsed_from_text` trong trajectory.

## Hai backend và giới hạn của backend headless

Backend `unity` là chuẩn: chạy Unity Test Runner thật (EditMode + PlayMode) và sửa asset qua Editor.
Mỗi lần gọi là một lần khởi động Editor (cold start); thư mục `Library` được cache để lần sau nhanh hơn.

Backend `headless` chỉ để phát triển harness trên máy không có Unity. Nó biên dịch `Assets/Scripts/Core` và
các test không dùng `UnityEngine` bằng dotnet, còn cấu hình từ asset thì được đọc từ YAML bằng một bản sao của
`AssetConfigLoader.Build` viết bằng Python. Vì vậy nó **không** thấy: PlayMode test, vòng đời MonoBehaviour,
và các sửa đổi agent làm trong lớp MonoBehaviour/AssetConfigLoader. Số liệu báo cáo chính phải lấy từ backend Unity.

## Những gì đã kiểm chứng (cloud, backend headless, 2026-11-30)

- 12 test của harness pass (`pytest tests`), gồm một episode đầy đủ qua HTTP với model giả lập.
- Verifier: 10/10 mutant bị verifier nội bộ bắt; 10/10 bản "không sửa gì" bị evaluator ngoài từ chối;
  10/10 bản sửa gốc được chấp nhận; 5/5 bản sửa đúng thay thế được chấp nhận (`reports/verifier_headless.md`).
- Chưa chạy: Unity Editor thật, model thật. Unity YAML của prefab/scene được viết tay bằng script sinh,
  Unity có thể serialize lại khi import lần đầu.

## Quy ước

- Không sửa file trong `Assets/Tests` hay `Assets/Editor/Harness` (tool từ chối, và bị ghi cờ).
- Ngưỡng GO/NO-GO trong `configs/pilot.yaml` phải được nhóm chốt trước khi chạy pilot.
- Không đưa số liệu giả định vào báo cáo: mọi bảng trong `reports/` sinh từ `runs/`.
