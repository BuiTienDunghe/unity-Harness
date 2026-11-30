"""End-to-end through HTTP: a fake OpenAI-compatible server plays a scripted model."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from conftest import REPO, has_dotnet
from harness.llm import OpenAIChat, parse_text_tool_calls


def serve(replies):
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(body)
            msg = replies.pop(0) if replies else {"role": "assistant", "content": "done"}
            data = json.dumps({"choices": [{"message": msg}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data.encode())

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, seen


def call(name, args):
    return {"role": "assistant", "content": None,
            "tool_calls": [{"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


def test_text_tool_call_fallback():
    calls = parse_text_tool_calls('ok <tool_call>{"name": "read", "arguments": {"path": "a.cs"}}</tool_call>')
    assert calls[0].name == "read" and calls[0].arguments == {"path": "a.cs"}


def test_openai_client_parses_tool_calls():
    srv, seen = serve([call("glob", {"pattern": "Assets/**/*.cs"})])
    try:
        r = OpenAIChat(f"http://127.0.0.1:{srv.server_port}/v1", "m").chat([{"role": "user", "content": "hi"}], [])
        assert r.tool_calls[0].name == "glob" and r.prompt_tokens == 10
        assert seen[0]["model"] == "m"
    finally:
        srv.shutdown()


@pytest.mark.skipif(not has_dotnet(), reason="needs dotnet for the headless backend")
def test_full_episode_over_http(tmp_path):
    from harness.backends.headless import HeadlessBackend
    from harness.runner import run_episode
    from harness.tasks import load_tasks
    task = load_tasks(REPO / "tasks/pilot", ["c4-health-negative"])[0]
    replies = [call("run_tests", {}),
               call("read", {"path": "Assets/Scripts/Core/HealthModel.cs"}),
               call("edit", {"path": "Assets/Scripts/Core/HealthModel.cs", "old": "Current = Current - amount;",
                             "new": "Current = Math.Max(0, Current - amount);"}),
               call("run_tests", {}),
               call("finish", {"summary": "clamped"})]
    srv, seen = serve(replies)
    try:
        llm = OpenAIChat(f"http://127.0.0.1:{srv.server_port}/v1", "fake")
        r = run_episode(task, llm, HeadlessBackend(), "F4", 0, tmp_path / "ep")
    finally:
        srv.shutdown()
    assert r["success"] and r["stop_reason"] == "finish" and r["turns"] == 5
    assert r["localization"]["hit@1_fine"] is True
    assert "turns left" in seen[1]["messages"][-1]["content"]
    assert (tmp_path / "ep/trajectory.jsonl").exists() and "Math.Max" in (tmp_path / "ep/final.diff").read_text()
