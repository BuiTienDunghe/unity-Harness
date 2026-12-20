> **Fork của nhóm: Unity-EvoHarness.** Repo này là fork của microsoft/FrogNano dùng cho đề tài harness
> coding agent dưới 6B sửa lỗi game Unity (`RedRunner`). Kế hoạch và trạng thái: [PLAN.md](PLAN.md),
> báo cáo kỳ thi ngoài mẫu: [docs/reports/exam-forensic-summary-2026-12-14.md](docs/reports/exam-forensic-summary-2026-12-14.md),
> báo cáo tiến độ tổng hợp: [docs/reports/Unity-EvoHarness-Progress-Report.pdf](docs/reports/Unity-EvoHarness-Progress-Report.pdf).
> Phần Leaf-Local (Docker thay Kubernetes, adapter Ollama) nằm trong `frognano/runtimes/docker.py`,
> `frognano/harness/leaf/ollama_client.py` và `frognano/datasets/local_harbor.py`; FrogNano gốc ở nhánh
> `upstream-main` (commit `880dc67`). README gốc của upstream giữ nguyên bên dưới.

## Unity-EvoHarness: Kết quả chính & Demo Studio thời gian thực

### Tóm tắt kết quả trên 30 task RedRunner (18 lỗi Asset + 12 lỗi Code C#)

| Model (4B cục bộ) | A0 (Leaf gốc) | A1 (Unity + F4) | A2 (Kỳ thi mù 30 bài) | v4 (*trong mẫu*) | v5 (*trong mẫu*) | **Kỳ thi mù V5 (15 bài mới)** |
|---|---:|---:|---:|---:|---:|---:|
| **Qwen3.5-4B** | 6/30 (20%) | 14/30 (47%) | **20/30 (67%)** | 26/30 (87%) | 27/30 (90%) | **14/15 (93,3%)** *(bước TB: 26,6→16,1)* |
| **FrogNano-4B** | — | 17/30 (57%) | **21/30 (70%)** | 28/30 (93%) | 29/30 (97%) | **13/15 (86,7%)** *(bước TB: 31,8→23,4)* |

- Riêng nhóm **18 lỗi dữ liệu Unity (`.prefab`, `.unity`, `.asset`, `.anim`)**: Leaf gốc giải **0/18**, còn `A2` ngoài mẫu đạt **11–12/18** (`p ≤ 0,001`).
- Trên **15 bài held-out mù hoàn toàn mới** ([v5-heldout-exam-results-2026-12-15.md](docs/reports/v5-heldout-exam-results-2026-12-15.md)), `V5` giữ vững **27/30 (90,0%) giải sạch** (không overfit, **100%** trên 5 bài scene override `A2/A3`) và **giảm 50%–52,5% số bước trung vị** so với `A2`.
- Giữ nguyên cố định **7 công cụ** (`Read`, `Write`, `Edit`, `Glob`, `Bash` + 2 công cụ Unity MCP / `run_tests`), không fine-tune lại trọng số model.

### Cập nhật cải tiến NLP/IR & Quản lý ngữ cảnh trên nhánh `LTD` (20/12/2026)

Nhánh `LTD` hợp nhất toàn bộ `BTD` (`v4`/`v5`, `V5-Heldout`, Demo Studio, `mutation_coverage`) và `BTD-nlp` (`unity.localize_text_fixes`), đồng thời bổ sung 3 cải tiến trọng tâm môn NLP: **Anchor-Text Graph Token Expansion** (`_expand_anchor_tokens`), **loại trừ mồi sai `duplicate BoxCollider2D`** khi script trên cùng object tham chiếu cả 2 collider, và **Context Management an toàn KV Prefix Cache (`ContextManager` + `ToolLoopGuard`)**.

1. **Đo offline trên toàn bộ 42 task `RedRunner` (`Old F4` vs `New F4`)** — [btd-nlp-42task-offline-check.json](docs/reports/btd-nlp-42task-offline-check.json):

| Chỉ số (42 tasks: 12 `dev` + 30 `test`) | `Old F4` (`text_fixes=False`) | `New F4` (`text_fixes=True` + `44b5d34`) | Chênh lệch |
|---|---:|---:|---:|
| **`file_hit@1`** | `17/42` (`40,5%`) | **`23/42` (`54,8%`)** | **`+6` tasks (`+14,3%`)** |
| **`file_hit@5`** | `30/42` (`71,4%`) | **`32/42` (`76,2%`)** | **`+2` tasks (`+4,8%`)** |
| **`fine_hit@5`** | `20/42` (`47,6%`) | **`23/42` (`54,8%`)** | **`+3` tasks (`+7,2%`)** |
| **Mồi sai `duplicate BoxCollider2D` (`Coin Rigidbody2D.prefab`)** | `1` node anomaly | **`0`** | Loại bỏ hoàn toàn |

2. **Đo online trên Colab Pro (không gắn Unity Editor PlayMode; kiểm chứng động lực token & hành vi model):**
   - **Pilot Context Management trên NVIDIA L4** (`Qwen/Qwen3.5-4B` BF16, 4 task `dev` × 12 lượt, chi phí `0,83 CU`, [nlp-online-pilot-l4.json](docs/reports/nlp-online-pilot-l4.json)): `ContextManager` + `ToolLoopGuard` giảm **`-33,3%` tổng prompt tokens** (`85.709 → 57.209`), giảm **`-41,5%` đỉnh context** (`13.075 → 7.644`), bắt trúng `2` ca lặp `Glob` thực tế; ghi nhận tăng `re-read rate` từ `44,7% → 58,4%` ở `W=4` (preset [configs/redrunner-nlp-ablation.yaml](configs/redrunner-nlp-ablation.yaml) đã nâng mặc định lên `W=6`).
   - **Kiểm chứng live `Old F4` vs `New F4` trên Tesla T4** (`Ollama qwen3.5:4b`, 5 task trọng điểm × 8 lượt, chi phí `0,69 CU`, [btd-nlp-live-verify-t4.json](docs/reports/btd-nlp-live-verify-t4.json)): tổng prompt tokens giảm **`-14,8%`** (`85.241 → 72.638`), thời gian chạy trung bình giảm từ **`91,9s → 28,7s/episode`** (`3,2×`), `0/5` ca sửa nhầm `Chest`/`Coin Rigidbody2D` và `0/5` báo giả `ToolLoopGuard`.

### Khởi chạy Real-Time Demo Studio (3 chế độ + Video TRƯỚC ↔ SAU)

```powershell
.\.venv\Scripts\python.exe scripts\demo\server.py --port 8765 --open
```

- **Chế độ 1 — Preview nhanh (`replay-dry`):** Xem lại toàn bộ Pipeline 7 chặng, Thinking nguyên văn, Code/Asset Diff 2 cột và bảng 14 PlayMode Tests trong ~5 giây (không cần mở Unity).
- **Chế độ 1 — Mở Unity Editor GUI thật (`replay-gui`):** Áp dụng bản vá thật lên Unity Editor có cửa sổ, chạy PlayMode thật (Hồi 1 ĐỎ → Hồi 2 Sửa & Refresh → Hồi 3 XANH), tự quay **Video đa cảnh TRƯỚC ↔ SAU** trực tiếp từ `Camera.main` (RenderTexture trong GPU Unity, không chụp màn hình Windows) kèm nút **⬇ Tải video `.webm`**.
- **Chế độ 2 — Chạy LIVE Model 4B + Unity GUI (`live-gui`):** Chạy trực tiếp **`Qwen3.5-4B`** hoặc **`FrogNano-4B`** trên Ollama cục bộ (giữ ngưỡng an toàn GPU ≤ 75 °C), lưu trajectory tại `ex/live/` và tự quay video TRƯỚC ↔ SAU.
- **Chế độ 3 — Tab So sánh (`A0 / A1 / A2 / v4 / v5`):** Biểu đồ cột SVG, bảng tổng hợp 30 task và so sánh trajectory song song hai nhánh trên cùng 1 task.

---

# FrogNano

FrogNano is a compact 4B coding agent built on Qwen3.5-4B for repository-level
software engineering. It uses the lightweight Leaf harness to navigate
codebases, debug issues, edit files, and run tests.
Its agent-specific post-training uses only reinforcement learning on around
1,500 synthetic software-engineering task environments. TaskPilot generates and
calibrates tasks to the evolving model's capabilities, targeting the frontier
of what it can learn. This training uses no solution trajectories distilled
from larger models.

This repository provides the Leaf harness and evaluation tooling for running
coding agents in isolated Kubernetes sandboxes. It supports OpenAI-compatible
model endpoints and five tools: `Read`, `Write`, `Edit`, `Glob`, and `Bash`.

**[Technical report](https://arxiv.org/abs/2609.07925)** | **[Model weights on Hugging Face](https://huggingface.co/microsoft/FrogNano-4B-2609)**

## Requirements

- Python 3.12 or newer and Git.
- A Kubernetes cluster, an existing namespace, and permission to manage pods,
  execute commands in them, and manage network policies.
- Pull access to the benchmark container images.
- An OpenAI-compatible endpoint with reasoning and tool-call parsers configured
  for the model. For Qwen3.5 with SGLang, use `--reasoning-parser qwen3` and
  `--tool-call-parser qwen3_coder`.

Task images need Bash, GNU coreutils, and Python 3.6 or newer. Public-network
images can bootstrap missing coreutils and Python through `apt-get` or `apk`
when package installation is permitted. Network-isolated images must include
these dependencies.

## Install

From a checkout of this repository, using uv:

```bash
uv venv --python 3.12
source .venv/bin/activate
uv pip install -e .
```

Alternatively, using venv and pip:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

## Run evaluations

Select the served checkpoint, endpoint, and an accessible Kubernetes context
and namespace. Replace the placeholder values below:

```bash
export FROGNANO_MODEL_NAME="your-served-checkpoint"
export FROGNANO_MODEL_BASE_URL="https://your-model-endpoint.example/v1"
export OPENAI_API_KEY="your-endpoint-key"
export KUBE_CONTEXT="your-cluster-context"
export K8S_NAMESPACE="your-existing-namespace"
export FROGNANO_OUTPUT_ROOT="$HOME/frognano-eval-results/$(date -u +%Y%m%dT%H%M%SZ)"
```

For an unauthenticated endpoint, use any non-empty `OPENAI_API_KEY` placeholder.
Use a fresh output root for each independent experiment; keep the same root
when resuming one.

Each command below runs a full benchmark using its YAML configuration:

```bash
frognano-eval run --config frognano/configs/eval/swebench-verified.yaml
frognano-eval run --config frognano/configs/eval/swebench-pro.yaml
frognano-eval run --config frognano/configs/eval/terminal-bench-2-verified.yaml
frognano-eval run --config frognano/configs/eval/patch-eval-verified.yaml
```

| Benchmark | Tasks | Completion tokens per turn |
|---|---:|---:|
| SWE-bench Verified | 500 | 8,192 |
| SWE-bench Pro | 731 | 32,000 |
| Terminal-Bench 2.0 Verified | 89 | 32,000 |
| PatchEval Verified | 230 | 8,192 |

All presets use **three seeds and 150 shared workers**, 150 agent steps,
a 131,072-token context limit, and a 10,800-second agent budget that overrides
task-native time limits. Sampling uses temperature 0.6, `top_p=0.95`,
`top_k=20`, `min_p=0`, presence penalty 0, repetition penalty 1, thinking
enabled, and multiple tool calls per response. Task order uses shuffle seed 42.

Dataset revisions are pinned. Terminal uses the ZAI Verified catalog.
SWE-bench Verified also includes an image-digest lock; the other presets
do not pin image digests. Matching scores requires matching checkpoint,
tokenizer, serving configuration, task images, and evaluation protocol.

### Optional environment settings

| Variable | Purpose |
|---|---|
| `FROGNANO_MAX_WORKERS` | Override the shared worker count. |
| `FROGNANO_TOKENIZER` | Matching Hugging Face tokenizer ID/path or tiktoken encoding for context accounting. |
| `FROGNANO_CACHE_DIR` | Benchmark definition cache directory. |
| `KUBE_CONFIG_PATH` | Kubeconfig file; otherwise use the standard Kubernetes configuration. |
| `K8S_IMAGE_REGISTRY` | Image mirror prefix, replacing the registry while retaining repository paths, tags, and digests. |
| `K8S_PULL_SECRET` | Existing image-pull secret in the task namespace. |
| `K8S_SERVICE_ACCOUNT` | Service account for task pods. |

A mirror must contain every referenced image and digest; FrogNano does not
copy images or fall back to the original registry. Registry credentials belong
in the Kubernetes pull secret, not in configuration files.

### Custom configurations

Copy a preset, edit its settings, and run the copied file:

```bash
cp frognano/configs/eval/swebench-verified.yaml eval.yaml
# Edit eval.yaml before running.
frognano-eval run --config eval.yaml
```

For a one-task smoke run, set `num_tasks: 1`, `seeds_per_task: 1`, and
`max_workers: 1` in the copy. Use `task_ids` to select specific tasks.
Set `max_workers_per_seed` for separate per-seed pools; their combined capacity
must not exceed `max_workers`. An `image_digest_lock` JSON file can pin task
images using an `images` list of `task_id`/`digest` pairs.

## Results and recovery

Each benchmark writes its own subdirectory under `FROGNANO_OUTPUT_ROOT`:

```text
<benchmark>/
  config.json
  results.jsonl
  summary.json
  trajectories/<instance_id>/
    trajectory_seed-0.json
    generated_seed-0.patch
```

`results.jsonl` records status, reward, and exit reason per task and seed.
`summary.json` reports resolved outcomes over all scheduled task-seed pairs,
not pass@3. FrogNano grades the final workspace even when an agent reaches
its context, step, or time limit.

With `resume: true`, completed outcomes, including valid unresolved outcomes,
are preserved; failed and unstarted pairs are eligible to run. Each pair allows
two full attempts for execution errors. Set `resume_retry_error_contains` in
a custom config to restrict retries of recorded failures to a matching error.

Commands and tool requests use file transfers with checksummed output.
Lost execution acknowledgements trigger output retrieval, not command resubmission.
Pod recovery replays completed mutating actions, which can repeat external
side effects. Controller restarts begin unfinished rollouts from scratch,
not from saved partial conversations. The CLI runs in the foreground; use
an external process supervisor for unattended evaluations.

## Optional W&B tracking

Install the extra and provide credentials through the environment:

```bash
uv pip install -e '.[wandb]'
export WANDB_API_KEY="your-wandb-key"
```

For pip, use `python -m pip install -e '.[wandb]'` instead.

Add this block to a copied configuration such as `eval.yaml`:

```yaml
wandb:
  entity: your-team
  project: coding-agent-evaluations
```

Then run `frognano-eval run --config eval.yaml`. W&B tracks overall and per-seed
metrics and uploads configuration, results, and summary artifacts. The saved
run ID lets resumed evaluations continue the same W&B run.

With exactly three seeds, `overall/pass_at_3_percent` counts selected tasks
with at least one completed seed whose reward is at least 1. Each task counts
once; all selected tasks remain in the denominator. W&B also logs
`overall/pass_at_3_resolved_tasks` and `overall/pass_at_3_total_tasks`.
These values are restored on resume and remain provisional while work is pending.
