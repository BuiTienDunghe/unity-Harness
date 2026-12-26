import base64
import json
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano.config import DockerConfig, EvalConfig
from frognano.datasets import load_dataset
from frognano.datasets.local_harbor import PREFIX
from frognano.harness.leaf.agent import _is_context_overflow
from frognano.harness.leaf.ollama_client import (
    OllamaChatClient,
    _outgoing,
    is_ollama_context_overflow,
)
from frognano.runner import _create_runtime
from frognano.runtimes import KubernetesTaskRuntime
from frognano.runtimes.docker import _ARGV_DECODER, DockerTaskRuntime, _bytes, _cpus
from frognano.runtimes.errors import CommandTimeoutError, PodExecutionError

SMOKE = Path(__file__).resolve().parents[1] / "tasks" / "local-smoke"
QWEN_OVERFLOW = (
    "Error code: 400 - the prompt is longer than the context length currently "
    "available to the model"
)
SPARK_OVERFLOW = (
    "Error code: 400 - request (111914 tokens) exceeds the available context size "
    "(32768 tokens), try increasing it"
)


def _config(**extra):
    return EvalConfig.from_dict(
        {"dataset": "x", "model": {"name": "m", "base_url": "http://h/v1"}, **extra}
    )


def test_defaults_keep_upstream_behaviour():
    config = _config()
    assert config.runtime == "kubernetes"
    assert config.model.client == "openai"


def test_docker_and_ollama_are_selectable():
    config = _config(
        runtime="docker",
        docker={"memory_limit": "4G", "keep_containers": True},
        model={"name": "m", "base_url": "http://h/v1", "client": "ollama"},
    )
    assert config.runtime == "docker"
    assert config.docker == DockerConfig(memory_limit="4G", keep_containers=True)
    assert config.model.client == "ollama"


@pytest.mark.parametrize("field", ["runtime", "client"])
def test_unknown_choices_are_rejected(field):
    value = {"runtime": "podman"} if field == "runtime" else {}
    model = {"name": "m", "base_url": "http://h/v1"}
    if field == "client":
        model["client"] = "vllm"
    with pytest.raises(ValueError):
        EvalConfig.from_dict({"dataset": "x", "model": model, **value})


def test_create_runtime_dispatches(monkeypatch):
    made = []
    monkeypatch.setattr(
        "frognano.runtimes.docker.DockerTaskRuntime.__init__",
        lambda self, task, config, *, run_id: made.append(("docker", config)),
    )
    runtime = _create_runtime({}, _config(runtime="docker"), run_id="r")
    assert isinstance(runtime, DockerTaskRuntime)
    assert isinstance(runtime, KubernetesTaskRuntime)
    assert made == [("docker", DockerConfig())]


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
@pytest.mark.parametrize(
    "argument",
    [
        "plain",
        "",
        "two\nlines\n",
        "quotes ' \" `x` $HOME ${A}",
        "tail\n\n",
        "ünï\tcode",
    ],
)
def test_argv_decoder_round_trips_exactly(argument):
    encoded = [
        base64.b64encode(part.encode()).decode() for part in ["printf", "%s", argument]
    ]
    result = subprocess.run(
        ["bash", "-c", _ARGV_DECODER, "frognano-argv", *encoded],
        capture_output=True,
        check=True,
    )
    assert result.stdout.decode() == argument


def _runtime(monkeypatch, results):
    runtime = object.__new__(DockerTaskRuntime)
    runtime.config = DockerConfig()
    runtime.pod_name = "c1"
    runtime.task = {"repo_path": "/app"}
    calls = []

    def fake(self, *arguments, timeout, input_bytes=None):
        calls.append((arguments, input_bytes))
        result = results.pop(0)
        if isinstance(result, BaseException):
            raise result
        return SimpleNamespace(returncode=result[1], stdout=result[0].encode())

    monkeypatch.setattr(DockerTaskRuntime, "_docker", fake)
    return runtime, calls


def test_exec_passes_stdin_and_returns_exit_code(monkeypatch):
    runtime, calls = _runtime(monkeypatch, [("out", 3)])
    assert runtime._exec(["cat"], timeout=5, operation="op", input_text="data") == (
        "out",
        3,
    )
    arguments, stdin = calls[0]
    assert arguments[:3] == ("exec", "-i", "c1")
    assert stdin == b"data"


def test_exec_timeout_is_command_timeout(monkeypatch):
    runtime, _ = _runtime(
        monkeypatch,
        [subprocess.TimeoutExpired(["docker"], 5, output=b"partial"), ("running", 0)],
    )
    with pytest.raises(CommandTimeoutError) as error:
        runtime._exec(["sleep", "9"], timeout=5, operation="op")
    assert error.value.output == "partial"


def test_daemon_failure_is_pod_execution_error(monkeypatch):
    runtime, _ = _runtime(
        monkeypatch,
        [
            ("Error response from daemon: container c1 is not running", 1),
            ("false", 0),
            ("status=exited", 0),
        ],
    )
    with pytest.raises(PodExecutionError):
        runtime._exec(["true"], timeout=5, operation="op")


def test_quantities_convert_to_docker_flags():
    assert _bytes("2G") == 2 * 1024**3
    assert _bytes("512Mi") == 512 * 1024**2
    assert _cpus("0.5") == "0.5"
    assert _cpus("500m") == "0.5"


@pytest.mark.parametrize("message", [QWEN_OVERFLOW, SPARK_OVERFLOW])
def test_ollama_overflow_wording_is_mapped(message):
    assert not _is_context_overflow(Exception(message))
    assert is_ollama_context_overflow(Exception(message))


def test_ollama_client_marks_overflow_for_leaf(monkeypatch):
    client = object.__new__(OllamaChatClient)

    def boom(self, messages, *, tools):
        raise RuntimeError(SPARK_OVERFLOW)

    monkeypatch.setattr("frognano.harness.leaf.agent.OpenAIChatClient.complete", boom)
    with pytest.raises(RuntimeError) as error:
        client.complete([], tools=[])
    assert _is_context_overflow(error.value)


def test_ollama_client_copies_reasoning(monkeypatch):
    client = object.__new__(OllamaChatClient)
    message = SimpleNamespace(content="", reasoning="think", tool_calls=None)
    sent = []

    def fake(self, messages, *, tools):
        sent.append(messages)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    monkeypatch.setattr("frognano.harness.leaf.agent.OpenAIChatClient.complete", fake)
    history = [{"role": "assistant", "content": "", "reasoning_content": "before"}]
    client.complete(history, tools=[])
    assert message.reasoning_content == "think"
    assert sent[0][0]["reasoning"] == "before"
    assert "reasoning" not in history[0]


def test_outgoing_leaves_other_roles_alone():
    messages = [{"role": "user", "content": "x", "reasoning_content": "y"}]
    assert _outgoing(messages) == messages


def test_local_harbor_loads_smoke_tasks():
    tasks = load_dataset(
        f"{PREFIX}{SMOKE}", cache_dir=Path("."), image_registry=None, task_ids=()
    )
    assert [task["instance_id"] for task in tasks] == ["calc-add", "health-clamp"]
    task = tasks[0]
    assert task["docker_image"] == "python:3.12-slim"
    assert task["repo_path"] == "/app"
    assert task["agent_network_mode"] == "no-network"
    assert task["require_git_patch"] is False
    assert "base64 -d" in task["setup_commands"][-1]
    assert Path(task["tests_dir"]).name == "tests"
    json.dumps(task)


def test_local_harbor_rejects_unknown_ids():
    with pytest.raises(ValueError):
        load_dataset(
            f"{PREFIX}{SMOKE}",
            cache_dir=Path("."),
            image_registry=None,
            task_ids=("nope",),
        )


def test_copy_destination_is_posix_on_every_host(tmp_path, monkeypatch):
    runtime = object.__new__(KubernetesTaskRuntime)
    sent = []

    def fake_exec(command, *, timeout, operation, input_text=None):
        sent.append(command[2])
        return "", 0

    runtime._exec = fake_exec
    source = tmp_path / "f.txt"
    source.write_text("x")
    runtime.copy_to_container(source, "/tmp/dir/f.txt")
    assert "/tmp/dir/f.txt" in sent[0] and "\\" not in sent[0].split("mv --")[1]


class _Copied(Exception):
    pass


def _capture_copy(runtime):
    copied = []

    def copy(source, destination):
        copied.append((Path(source).read_bytes(), destination))
        raise _Copied

    runtime.copy_to_container = copy
    return copied


def test_command_file_keeps_lf_on_every_host():
    # A Windows host used to write CRLF, which bash in the container reads as
    # a carriage return at the end of every line.
    runtime = object.__new__(KubernetesTaskRuntime)
    runtime.task = {"repo_path": "/app"}
    runtime._command_output_root = "/tmp/out"
    copied = _capture_copy(runtime)
    command = "cd /tmp\nif true; then\n  echo yes\nfi\ncat <<'EOF'\nkept\r\nEOF\n"
    with pytest.raises(_Copied):
        runtime.run(command, timeout=5)
    assert copied[0][0] == command.encode()


def test_patch_eval_patch_keeps_lf_on_every_host():
    runtime = object.__new__(KubernetesTaskRuntime)
    runtime.task = {"verifier_timeout_sec": 600}
    runtime.get_patch = lambda: "diff --git a/f b/f\n--- a/f\n+++ b/f\n"
    runtime.recreate = lambda *, verifier=False: None
    copied = _capture_copy(runtime)
    with pytest.raises(_Copied):
        runtime._compute_patch_eval_verified_reward()
    assert copied == [
        (b"diff --git a/f b/f\n--- a/f\n+++ b/f\n", "/workspace/fix.patch")
    ]


def test_harbor_rmtree_removes_read_only_files(tmp_path, monkeypatch):
    import os
    import shutil
    import stat

    from frognano.datasets import harbor

    packed = tmp_path / "stage" / ".git" / "objects" / "pack" / "pack-1.pack"
    packed.parent.mkdir(parents=True)
    packed.write_bytes(b"x")
    os.chmod(packed, stat.S_IREAD)
    real_rmtree = shutil.rmtree
    handled = []

    def windows_like_rmtree(path, *, onexc=None, **kwargs):
        # Windows refuses to unlink read-only files; emulate that once.
        assert onexc is not None
        handled.append(packed)
        onexc(os.unlink, str(packed), PermissionError())
        real_rmtree(path, **kwargs)

    monkeypatch.setattr(harbor.shutil, "rmtree", windows_like_rmtree)
    harbor._rmtree(tmp_path / "stage")
    assert handled and not (tmp_path / "stage").exists()


def _model(**extra):
    return _config(
        model={"name": "qwen3.5-4b-32k-fn", "base_url": "http://h/v1", **extra}
    ).model


def _stub_loaders(monkeypatch, *, hf=(), tiktoken=()):
    from frognano.harness.leaf import agent

    monkeypatch.setattr(
        agent,
        "_load_huggingface_tokenizer",
        lambda name: object() if name in hf else None,
    )
    monkeypatch.setattr(
        agent,
        "_load_tiktoken_encoding",
        lambda name: object() if name in tiktoken else None,
    )


def test_model_tokenizer_is_optional_config():
    assert _model().tokenizer is None
    assert _model(tokenizer="  ").tokenizer is None
    assert _model(tokenizer="Qwen/Qwen3.5-4B").tokenizer == "Qwen/Qwen3.5-4B"


def test_configured_tokenizer_is_exported_for_leaf(monkeypatch):
    from frognano.token_counter import configure_token_counter

    monkeypatch.delenv("FROGNANO_TOKENIZER", raising=False)
    _stub_loaders(monkeypatch, hf={"Qwen/Qwen3.5-4B"})
    label = configure_token_counter(_model(tokenizer="Qwen/Qwen3.5-4B"))
    assert label == "huggingface:Qwen/Qwen3.5-4B"
    assert os.environ["FROGNANO_TOKENIZER"] == "Qwen/Qwen3.5-4B"


def test_ollama_tag_without_tokenizer_warns_estimate(monkeypatch, caplog):
    from frognano.token_counter import ESTIMATE, configure_token_counter

    monkeypatch.delenv("FROGNANO_TOKENIZER", raising=False)
    _stub_loaders(monkeypatch)
    with caplog.at_level("WARNING"):
        assert configure_token_counter(_model()) == ESTIMATE
    assert "bytes/4" in caplog.text and "qwen3.5-4b-32k-fn" in caplog.text


def test_env_tokenizer_still_works_without_config(monkeypatch):
    from frognano.token_counter import configure_token_counter

    monkeypatch.setenv("FROGNANO_TOKENIZER", "o200k_base")
    _stub_loaders(monkeypatch, tiktoken={"o200k_base"})
    assert configure_token_counter(_model()) == "tiktoken:o200k_base"


def test_configured_tokenizer_overrides_env_with_warning(monkeypatch, caplog):
    from frognano.token_counter import configure_token_counter

    monkeypatch.setenv("FROGNANO_TOKENIZER", "o200k_base")
    _stub_loaders(monkeypatch, hf={"Qwen/Qwen3.5-4B"}, tiktoken={"o200k_base"})
    with caplog.at_level("WARNING"):
        label = configure_token_counter(_model(tokenizer="Qwen/Qwen3.5-4B"))
    assert label == "huggingface:Qwen/Qwen3.5-4B"
    assert "overrides" in caplog.text


def test_summary_records_token_counter(tmp_path, monkeypatch):
    from frognano import runner

    config = _config(
        output_dir=str(tmp_path), model={"name": "m", "base_url": "http://h/v1"}
    )
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setattr(runner, "load_dataset", lambda *a, **k: [{"instance_id": "t"}])
    monkeypatch.setattr(
        runner, "configure_token_counter", lambda model: "huggingface:m"
    )
    monkeypatch.setattr(
        runner,
        "_run_job",
        lambda *a: {
            "instance_id": "t",
            "seed": 0,
            "status": "completed",
            "reward": 1.0,
        },
    )
    assert runner.run_evaluation(config)["token_counter"] == "huggingface:m"


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("qwen3.5-4b-32k-fn", "Qwen/Qwen3.5-4B"),
        ("qwen3.5:4b", "Qwen/Qwen3.5-4B"),
        ("spark-x2.6-4b-32k-fn", "XHToken/Spark-X2.6-4B"),
        ("SparkLLM/Spark-X2.6-4B", "XHToken/Spark-X2.6-4B"),
        ("qwen3.5-2b-128k-fn", "Qwen/Qwen3.5-4B"),
        ("qwen3.5:2b", "Qwen/Qwen3.5-4B"),
        ("qwen3.5-0.8b", None),
        ("frognano-4b-128k-fn", "Qwen/Qwen3.5-4B"),
        ("frognano-8b", None),
    ],
)
def test_known_ollama_tokenizers(tag, expected):
    from frognano.token_counter import known_ollama_tokenizer

    assert known_ollama_tokenizer(tag) == expected


def test_ollama_client_uses_verified_tokenizer_table(monkeypatch):
    from frognano.token_counter import configure_token_counter

    monkeypatch.delenv("FROGNANO_TOKENIZER", raising=False)
    _stub_loaders(monkeypatch, hf={"XHToken/Spark-X2.6-4B"})
    model = _config(
        model={
            "name": "spark-x2.6-4b-32k-fn",
            "base_url": "http://h/v1",
            "client": "ollama",
        }
    ).model
    assert configure_token_counter(model) == "huggingface:XHToken/Spark-X2.6-4B"
    assert os.environ["FROGNANO_TOKENIZER"] == "XHToken/Spark-X2.6-4B"


def test_explicit_env_beats_tokenizer_table(monkeypatch):
    from frognano.token_counter import configure_token_counter

    monkeypatch.setenv("FROGNANO_TOKENIZER", "o200k_base")
    _stub_loaders(monkeypatch, hf={"Qwen/Qwen3.5-4B"}, tiktoken={"o200k_base"})
    model = _config(
        model={
            "name": "qwen3.5-4b-32k-fn",
            "base_url": "http://h/v1",
            "client": "ollama",
        }
    ).model
    assert configure_token_counter(model) == "tiktoken:o200k_base"


def test_ollama_client_counts_queue_wait_and_sends_a_seed(monkeypatch):
    import threading
    import time as time_module

    from frognano.harness.leaf.agent import LeafConfig, _queue_wait
    from frognano.harness.leaf.ollama_client import _shared_gate

    sent = []

    def fake(self, messages, *, tools):
        sent.append(self.config.extra_body)
        time_module.sleep(0.05)
        return SimpleNamespace(choices=[])

    monkeypatch.setattr("frognano.harness.leaf.agent.OpenAIChatClient.complete", fake)
    config = LeafConfig(
        model="m", base_url="http://h/v1", api_key="k", extra_body={"top_k": 20}
    )
    first = OllamaChatClient(config, max_concurrent_requests=1)
    second = OllamaChatClient(config, max_concurrent_requests=1)
    assert first._gate is second._gate is _shared_gate(1)
    first.set_sampling_seed(43)
    threads = [
        threading.Thread(target=client.complete, args=([],), kwargs={"tools": []})
        for client in (first, second)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert {"top_k": 20, "seed": 43} in sent and {"top_k": 20} in sent
    assert config.extra_body == {"top_k": 20}
    waited = first.queue_wait_sec + second.queue_wait_sec
    assert waited >= 0.03 and first.llm_sec >= 0.04
    assert _queue_wait(first) == first.queue_wait_sec
    assert _queue_wait(object()) == 0.0


def test_ollama_client_holds_requests_while_the_gpu_is_hot(monkeypatch):
    from frognano.harness.leaf import ollama_client
    from frognano.harness.leaf.agent import LeafConfig

    readings = iter([80, 75, 70, 61, 50])
    monkeypatch.setattr(ollama_client, "gpu_temperature", lambda: next(readings))
    monkeypatch.setattr(ollama_client, "_THERMAL_POLL_SEC", 0.01)
    monkeypatch.setattr(
        "frognano.harness.leaf.agent.OpenAIChatClient.complete",
        lambda self, messages, *, tools: SimpleNamespace(choices=[]),
    )
    config = LeafConfig(model="m", base_url="http://h/v1", api_key="k")
    client = OllamaChatClient(config, gpu_temp_pause_c=72, gpu_temp_resume_c=62)
    client.complete([], tools=[])
    assert next(readings) == 50  # 80 held, waited through 75 and 70, went at 61
    assert client.thermal_wait_sec > 0
    assert client.queue_wait_sec >= client.thermal_wait_sec
    cool = OllamaChatClient(config, gpu_temp_pause_c=72)
    assert cool.gpu_temp_resume_c == 62
    monkeypatch.setattr(ollama_client, "gpu_temperature", lambda: 60)
    cool.complete([], tools=[])
    assert cool.thermal_wait_sec == 0.0
    off = OllamaChatClient(config)
    monkeypatch.setattr(ollama_client, "gpu_temperature", lambda: 99)
    off.complete([], tools=[])
    assert off.thermal_wait_sec == 0.0


def test_ollama_client_takes_scheduled_rests(monkeypatch):
    from frognano.harness.leaf import ollama_client
    from frognano.harness.leaf.agent import LeafConfig

    clock = {"t": 1000.0}
    slept = []
    monkeypatch.setattr(ollama_client.time, "monotonic", lambda: clock["t"])

    def sleep(seconds):
        slept.append(seconds)
        clock["t"] += seconds

    monkeypatch.setattr(ollama_client.time, "sleep", sleep)
    monkeypatch.setitem(ollama_client._duty, "since", None)
    monkeypatch.setattr(
        "frognano.harness.leaf.agent.OpenAIChatClient.complete",
        lambda self, messages, *, tools: SimpleNamespace(choices=[]),
    )
    config = LeafConfig(model="m", base_url="http://h/v1", api_key="k")
    client = OllamaChatClient(config, rest_every_min=45, rest_min=15)
    client.complete([], tools=[])  # starts the working period
    clock["t"] += 44 * 60
    client.complete([], tools=[])
    assert slept == []
    clock["t"] += 2 * 60  # 46 minutes of work
    client.complete([], tools=[])
    assert slept == [15 * 60] and client.thermal_wait_sec == 15 * 60
    clock["t"] += 10 * 60
    client.complete([], tools=[])  # a new period began after the rest
    assert slept == [15 * 60]


def _turn(*, finish="stop", content="", reasoning="", tool_calls=None, completion=10):
    message = SimpleNamespace(
        content=content, reasoning=reasoning, tool_calls=tool_calls
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason=finish)],
        usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=completion),
    )


def _scripted_client(monkeypatch, answers, *, retry=True, cap=8192, context=65536):
    from frognano.harness.leaf.agent import LeafConfig

    sent = []
    answers = iter(answers)

    def fake(self, messages, *, tools):
        sent.append(
            {"extra_body": dict(self.config.extra_body or {}), "messages": messages}
        )
        return next(answers)

    monkeypatch.setattr("frognano.harness.leaf.agent.OpenAIChatClient.complete", fake)
    config = LeafConfig(
        model="m",
        base_url="http://h/v1",
        api_key="k",
        max_tokens_per_turn=cap,
        max_context_tokens=context,
        extra_body={"top_k": 20},
    )
    client = OllamaChatClient(config, retry_thinking_cutoff=retry)
    client.set_sampling_seed(7)
    return client, sent


CALL = [SimpleNamespace(id="c1", function=SimpleNamespace(name="Read", arguments="{}"))]


def test_a_turn_cut_while_thinking_is_asked_again_without_thinking(monkeypatch):
    cut = _turn(finish="length", reasoning="x" * 500, completion=8192)
    rescued = _turn(finish="tool_calls", tool_calls=CALL)
    later = _turn(finish="tool_calls", reasoning="ok", tool_calls=CALL)
    client, sent = _scripted_client(monkeypatch, [cut, rescued, later])
    history = [{"role": "user", "content": "task"}]
    assert client.complete(history, tools=[]) is rescued
    assert [s["extra_body"] for s in sent] == [
        {"top_k": 20, "seed": 7},
        {"top_k": 20, "seed": 7, "reasoning_effort": "none"},
    ]
    assert sent[0]["messages"] == sent[1]["messages"] == history
    assert client.thinking_cutoffs == [
        {
            "turn": 1,
            "completion_tokens": 8192,
            "reasoning_chars": 500,
            "reasoning": "x" * 500,
            "retry_tool_calls": 1,
            "retry_content_chars": 0,
            "retry_cut": False,
        }
    ]
    # The next turn thinks again: the override was for one request only.
    assert client.complete(history, tools=[]) is later
    assert sent[2]["extra_body"] == {"top_k": 20, "seed": 7}
    assert client.config.extra_body == {"top_k": 20, "seed": 7}
    assert len(client.thinking_cutoffs) == 1 and client.turns == 2


def test_a_turn_cut_twice_is_returned_after_one_retry(monkeypatch):
    first = _turn(finish="length", reasoning="x", completion=8192)
    second = _turn(finish="length", content="y" * 9, completion=8192)
    client, sent = _scripted_client(monkeypatch, [first, second])
    assert client.complete([], tools=[]) is second
    assert len(sent) == 2
    assert client.thinking_cutoffs[0]["retry_cut"] is True


@pytest.mark.parametrize(
    "answer",
    [
        _turn(finish="tool_calls", reasoning="x", tool_calls=CALL),  # normal turn
        _turn(finish="stop", content="done"),  # final answer
        _turn(
            finish="length", content="Final Answer " * 9, completion=8192
        ),  # text loop
        _turn(finish="length", tool_calls=CALL, completion=8192),  # cut tool call
        _turn(finish="length", reasoning="x", completion=500),  # not the per-turn cap
        _turn(finish="length", reasoning="x", completion=8192 * 8),  # context full
    ],
)
def test_only_a_turn_spent_thinking_is_asked_again(monkeypatch, answer):
    client, sent = _scripted_client(monkeypatch, [answer], context=60000)
    assert client.complete([], tools=[]) is answer
    assert len(sent) == 1 and client.thinking_cutoffs == []


def test_thinking_cutoffs_are_left_alone_when_the_option_is_off(monkeypatch):
    cut = _turn(finish="length", reasoning="x", completion=8192)
    client, sent = _scripted_client(monkeypatch, [cut], retry=False)
    assert client.complete([], tools=[]) is cut
    assert len(sent) == 1 and client.thinking_cutoffs == []
    bare = object.__new__(OllamaChatClient)  # class defaults, as in older tests
    assert bare.thinking_cutoffs == () and bare.retry_thinking_cutoff is False


def test_retry_thinking_cutoff_is_read_from_the_config(monkeypatch):
    from frognano.config import ModelConfig

    base = {"name": "m", "base_url": "http://h/v1"}
    default_cfg = ModelConfig.from_dict(base)
    assert default_cfg.retry_thinking_cutoff is False
    assert default_cfg.max_thinking_cutoffs is None
    assert default_cfg.abort_thinking_loop is False
    assert default_cfg.thinking_budget_chars is None
    for text, value in (("true", True), ("false", False), ("", False), ("1", True)):
        config = ModelConfig.from_dict({**base, "retry_thinking_cutoff": text})
        assert config.retry_thinking_cutoff is value
    configured = ModelConfig.from_dict(
        {
            **base,
            "retry_thinking_cutoff": "true",
            "max_thinking_cutoffs": "3",
            "abort_thinking_loop": "1",
            "thinking_budget_chars": "22000",
        }
    )
    assert configured.max_thinking_cutoffs == 3
    assert configured.abort_thinking_loop is True
    assert configured.thinking_budget_chars == 22000
    assert (
        ModelConfig.from_dict(
            {**base, "thinking_budget_chars": ""}
        ).thinking_budget_chars
        is None
    )
    with pytest.raises(ValueError):
        ModelConfig.from_dict({**base, "retry_thinking_cutoff": "maybe"})
    with pytest.raises(ValueError):
        ModelConfig.from_dict({**base, "max_thinking_cutoffs": -1})


def test_max_thinking_cutoffs_caps_rescues_per_episode(monkeypatch):
    cut1 = _turn(finish="length", reasoning="a" * 400, completion=8192)
    rescued1 = _turn(finish="tool_calls", tool_calls=CALL)
    cut2 = _turn(finish="length", reasoning="b" * 400, completion=8192)
    client, sent = _scripted_client(monkeypatch, [cut1, rescued1, cut2])
    client.max_thinking_cutoffs = 1
    assert client.complete([], tools=[]) is rescued1
    assert len(client.thinking_cutoffs) == 1
    # Second cut exceeds max_thinking_cutoffs=1, so it is returned without retry.
    assert client.complete([], tools=[]) is cut2
    assert len(sent) == 3 and len(client.thinking_cutoffs) == 1


def test_detect_thinking_loop_variants():
    from frognano.harness.leaf.ollama_client import detect_thinking_loop

    assert detect_thinking_loop("short reasoning") is None
    dup_line = "Checking JumpStrength on RedCharacter prefab instance now.\n"
    assert detect_thinking_loop(dup_line * 140) == "duplicate_paragraph"
    repeated_ngram = ("0123456789abcdef" * 8) * 35 + ("z" * 2500)
    assert (
        detect_thinking_loop("a" * 3500 + ("0123456789abcdef" * 4) * 50) == "ngram_loop"
    )
    spiral = " ".join(
        f"Wait, step {idx} might use gravityScale {idx % 7} instead of {idx + 1}."
        for idx in range(320)
    )
    assert len(spiral) >= 16000
    assert detect_thinking_loop(spiral) == "backtrack_spiral"
    assert repeated_ngram  # keep variable referenced


def test_streaming_early_abort_and_normal_stream_assembly(monkeypatch):
    from frognano.harness.leaf.agent import LeafAgent, LeafConfig

    class FakeStream:
        def __init__(self, chunks):
            self._chunks = list(chunks)
            self.closed = False

        def __iter__(self):
            for item in self._chunks:
                if self.closed:
                    break
                yield item

        def close(self):
            self.closed = True

    def chunk(
        *, reasoning=None, content=None, tool_delta=None, finish=None, usage=None
    ):
        delta = SimpleNamespace(
            reasoning=reasoning,
            reasoning_content=None,
            content=content,
            tool_calls=tool_delta,
        )
        choices = (
            [SimpleNamespace(delta=delta, finish_reason=finish)]
            if (reasoning or content or tool_delta or finish)
            else []
        )
        return SimpleNamespace(choices=choices, usage=usage)

    # 1. Budget early-abort triggers stream.close() and non-thinking retry
    stream1 = FakeStream([chunk(reasoning="x" * 600) for _ in range(10)])
    streams = iter([stream1])
    monkeypatch.setattr(
        OllamaChatClient,
        "_create_stream",
        lambda self, messages, *, tools: next(streams),
    )
    rescued = _turn(finish="tool_calls", tool_calls=CALL)
    monkeypatch.setattr(
        "frognano.harness.leaf.agent.OpenAIChatClient.complete",
        lambda self, messages, *, tools: rescued,
    )
    cfg = LeafConfig(
        model="m",
        base_url="http://h/v1",
        api_key="k",
        max_tokens_per_turn=8192,
        max_context_tokens=65536,
    )
    client = OllamaChatClient(
        cfg,
        retry_thinking_cutoff=True,
        max_thinking_cutoffs=1,
        abort_thinking_loop=True,
        thinking_budget_chars=1500,
    )
    out = client.complete([{"role": "user", "content": "hi"}], tools=[])
    assert out is rescued
    assert stream1.closed is True
    assert client.thinking_cutoffs[0]["early_abort"] == "thinking_budget"
    assert client.thinking_cutoffs[0]["reasoning_chars"] == 1800

    # 2. Un-retried loop abort (cap reached) leaves usage=None so LeafAgent sees max_tokens_per_turn
    dup = "Repeating identical reasoning paragraph over and over again here.\n"
    stream2 = FakeStream([chunk(reasoning=dup * 20) for _ in range(8)])
    # Also test normal streamed tool-call assembly on a fresh client
    tc_delta = [
        SimpleNamespace(
            index=0,
            id="call_9",
            function=SimpleNamespace(name="Read", arguments='{"file_path":'),
        ),
        SimpleNamespace(
            index=0,
            id=None,
            function=SimpleNamespace(name=None, arguments='"/app/a.cs"}'),
        ),
    ]
    stream3 = FakeStream(
        [
            chunk(reasoning="brief thought"),
            chunk(content="reading", tool_delta=[tc_delta[0]]),
            chunk(tool_delta=[tc_delta[1]], finish="tool_calls"),
            chunk(usage=SimpleNamespace(prompt_tokens=50, completion_tokens=20)),
        ]
    )
    streams = iter([stream2, stream3])
    unretried = client.complete([], tools=[])
    assert stream2.closed is True
    assert LeafAgent(cfg)._length_exit_reason(unretried) == "max_tokens_per_turn"

    normal_client = OllamaChatClient(cfg, abort_thinking_loop=True)
    assembled = normal_client.complete([], tools=[])
    assert assembled.choices[0].finish_reason == "tool_calls"
    assert assembled.choices[0].message.content == "reading"
    assert assembled.choices[0].message.reasoning_content == "brief thought"
    assert assembled.choices[0].message.tool_calls[0].function.name == "Read"
    assert (
        assembled.choices[0].message.tool_calls[0].function.arguments
        == '{"file_path":"/app/a.cs"}'
    )
