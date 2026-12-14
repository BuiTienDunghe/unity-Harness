> **Fork của nhóm: Unity-EvoHarness (Nhánh `LTD`).** Repo này là fork của `microsoft/FrogNano` (nhánh gốc `upstream-main`, commit `880dc67`) dùng cho bài tập lớn môn **NLP**: nghiên cứu **cơ chế kiểm soát vòng lặp suy luận/hành động (Looping Control)** và **quản lý ngữ cảnh đa lượt (Multi-Turn Context Management)** cho coding agent dưới 6B tham số trên môi trường kiểm thử tương tác dài hạn **Unity (`RedRunner`)**.
>
> Kế hoạch chi tiết gốc: [PLAN.md](PLAN.md) | Báo cáo nhánh `BTD`: [docs/reports/btd-progress-and-optimization-report.md](docs/reports/btd-progress-and-optimization-report.md)

## Tiến độ hiện tại (Cập nhật: 14/12/2026)

### 1. Tổng hợp trạng thái các hạng mục

| Hạng mục | Trạng thái | Ghi nhận định lượng / Hiện vật |
| :--- | :---: | :--- |
| **Nền tảng `Leaf-Local` & `Leaf-Unity`** | Hoàn thành | Docker runtime, Ollama SSE client, 7 công cụ Unity MCP cố định, Evaluator ngoài chạy Unity 2022.3 LTS batchmode (`assets_seed-*`), không sửa vòng lặp `agent.py` so với `main`. |
| **Bộ dữ liệu `RedRunner` (42 tasks)** | Hoàn thành | 12 task `dev` + 30 task `test` held-out; kiểm toán Verifier Gate 2: `fault` FAIL `42/42`, `gold` PASS `42/42`, `alt` PASS `33/33`, `near-miss` FAIL `41/41`; rà soát Reviewer-1 (`42/42` PASS không lộ đáp án) tại [docs/reports/reviewer1-audit.md](docs/reports/reviewer1-audit.md). |
| **Đồ thị Code–Asset & Thang `F0–F4`** | Hoàn thành cài đặt | Dựng đồ thị RedRunner trong ~`0.95s`; đo *in-sample* trên `12 dev tasks`: `F4 fine_hit@5 = 100.0%` (`6/6` lỗi asset) so với `F3 = 0.0%`, không suy giảm trên lỗi code (`66.7%`). Đã gắn tag `graph-freeze-v1` trước khi đo trên `30 test tasks`. |
| **Trụ cột NLP 1 — Kiểm soát Looping** | Hoàn thành cài đặt | Gồm `abort_thinking_loop` (SSE early-abort 3 bộ phát hiện, hiệu chuẩn trên `2,241` turns P5 tiết kiệm `62.1%` token Qwen và `33.8%` Spark) và `ToolLoopGuard` (`frognano/harness/leaf_unity/loop_guard.py`, bắt `exact_repeat` và `stuck_test`). |
| **Trụ cột NLP 2 — Context Management** | Hoàn thành cài đặt | `ContextManager` (`frognano/harness/leaf_unity/context_manager.py`): Sliding-Window Observation Masking, cắt `<think>` cũ, ghim `run_tests` mới nhất, chèn `[WORKING MEMORY]` ở cuối hội thoại để bảo toàn KV Prefix Cache. Đạt `9/9` unit tests tại `tests/test_context_and_loop.py`. |
| **Kiểm chứng Offline & Biểu đồ NLP** | Hoàn thành công cụ | Script `scripts/eval_nlp_offline.py` và `scripts/plot_nlp_report.py` (sinh 3 biểu đồ SVG tại `docs/reports/figures/`). Chưa chạy replay trên bộ `72` trajectories P5 gốc (dữ liệu P5 nằm ngoài repo). |
| **Micro-Pilot Online trên Colab Pro L4** | Hoàn thành (12 turns) | Chạy `Qwen/Qwen3.5-4B` (BF16, vLLM Prefix Caching) trên 4 task `dev` (8 episodes, tổng chi phí `0.83` Compute Units), dữ liệu tại [docs/reports/nlp-online-pilot-l4.json](docs/reports/nlp-online-pilot-l4.json). |
| **Thí nghiệm Ablation đầy đủ với Unity thật** | Chưa chạy | Cần PC đã bật Docker Desktop + Unity 2022.3 LTS kết nối GPU Colab Pro để chạy 4 cấu hình (`Base`, `+Loop`, `+Context`, `Full`) ở `50` turns và đo `Clean Pass Rate` (128k & 32k). |

### 2. Số liệu thực đo mới nhất — Micro-Pilot Online (`Qwen/Qwen3.5-4B` BF16, NVIDIA L4)

Thiết lập: `4` task `RedRunner` (`a2-jump-prefab`, `a3-run-override`, `c1-air-jump`, `c2-fall-threshold`), `max_steps = 12`, chạy trên file workspace thật (chưa chạy Unity Editor PlayMode nên chưa đo tỷ lệ pass ẩn).

| Chỉ số trung bình trên 4 task (12 turns/episode) | `Base` (tắt quản lý) | `Full` (`W=4` + Prune + LoopGuard) | Chênh lệch |
| :--- | :---: | :---: | :---: |
| **Total Prompt Tokens / Episode** | `85,709` | `57,209` | **`-33.3%`** |
| **Peak Context Tokens** | `13,075` | `7,644` | **`-41.5%`** |
| **Completion Tokens / Episode** | `1,277` | `1,343` | `+5.2%` |
| **Tỷ lệ đọc lại file (`Re-read Rate`)** | `44.7%` | `58.4%` | `+13.7%` |
| **Vòng lặp tool phát hiện thực tế (`ToolLoopGuard`)** | `0` (tắt) | `2` ca lặp `Glob` | Đã ghi nhận |
| **Thời gian trung bình / Episode** | `49.6s` | `56.2s` | `+6.6s` |

**Nhận xét dựa trên số liệu:**
- Cơ chế quản lý ngữ cảnh làm phẳng mức tăng `prompt_tokens` theo lượt (giảm `-33.3%` tổng prompt và `-41.5%` đỉnh context ngay trong 12 lượt).
- Ở cửa sổ `W = 4`, tỷ lệ đọc lại file tăng `+13.7%` (kéo theo tăng nhẹ completion tokens và thời gian ở 2/4 bài). Preset [configs/redrunner-nlp-ablation.yaml](configs/redrunner-nlp-ablation.yaml) đã được điều chỉnh mặc định sang `W = 6` (`FROGNANO_MASK_WINDOW`) để kiểm chứng cân bằng giữa mức giảm context và tần suất đọc lại trong các lượt chạy 50 bước.

### 3. Các việc cần thực hiện tiếp theo
1. **Đo offline trên dữ liệu P5 thật (`0` GPU):** Chạy `scripts/eval_nlp_offline.py --trajectories <dir_p5>` và `scripts/eval_localization.py --evidence <dir_evidence> --split test` (1 lần duy nhất sau `graph-freeze-v1`) trên máy có thư mục `phase0/`.
2. **Chạy Dev Pilot Ablation với Unity 2022.3 LTS thật (`50` turns):** Chạy 4 cấu hình (`Base`, `+Loop`, `+Context`, `Full`) và nhánh stress-test `32k` context bằng [configs/redrunner-nlp-ablation.yaml](configs/redrunner-nlp-ablation.yaml).
3. **Chạy tập Held-Out `test` & Tổng hợp báo cáo NLP:** Xuất bảng số liệu, kiểm định bootstrap CI và biểu đồ tăng trưởng context / phân rã token cho báo cáo cuối kỳ.

---

*(README gốc của `microsoft/FrogNano` được giữ nguyên bên dưới.)*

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
