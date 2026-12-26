"""Tests for the opt-in Unity GUI flag and the 3-mode demo studio."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from frognano.config import UnityConfig
from frognano.unity.session import UnityEditor
from scripts.demo.live_runner import _clean_local_env
from scripts.demo.replay_runner import (
    GuidedReplayRunner,
    _apply_edit_to_workspace,
    _recorded_after_summary,
    _target_test_names,
    extract_step_changes,
    succeeded_in_run,
)
from scripts.demo.server import DemoState, make_handler
from scripts.demo.snapshot import (
    extract_focus_from_pretest,
    format_game_caption,
    install_game_capture_hook,
    set_clip_target,
)
from scripts.demo.trajectory_loader import (
    ALL_VISIBLE_TESTS,
    DEFAULT_EX_ROOT,
    detect_badges,
    load_benchmark_summary,
    load_compare_pair,
    load_episode,
    load_task_cross_arm_summary,
    parse_visible_test_states,
)


def test_unity_config_gui_default_off_and_opt_in():
    cfg_default = UnityConfig.from_dict({"enabled": True})
    assert cfg_default.gui is False

    cfg_gui = UnityConfig.from_dict({"enabled": True, "gui": True})
    assert cfg_gui.gui is True


def test_unity_editor_env_and_command_respect_gui_flag(tmp_path: Path, monkeypatch):
    fake_editor = tmp_path / "Unity.exe"
    fake_editor.write_text("", encoding="utf-8")
    ws = tmp_path / "proj"
    ws.mkdir()

    captured: list[list[str]] = []

    class DummyProc:
        pid = 12345

        def poll(self):
            return None

    def fake_popen(cmd, **kwargs):
        captured.append(list(cmd))
        return DummyProc()

    monkeypatch.setattr("frognano.unity.session.subprocess.Popen", fake_popen)
    monkeypatch.setattr(
        "frognano.unity.session.UnityEditor._ready_status",
        lambda self: {"unity_port": self.port},
    )

    # Headless default
    ed_headless = UnityEditor(ws, UnityConfig(enabled=True, editor_path=str(fake_editor), gui=False))
    assert ed_headless.env.get("UNITY_MCP_DISABLE_FOCUS_NUDGE") == "1"
    ed_headless.start()
    assert "-batchmode" in captured[-1]
    assert "-nographics" in captured[-1]

    # GUI opt-in
    ed_gui = UnityEditor(ws, UnityConfig(enabled=True, editor_path=str(fake_editor), gui=True))
    assert "UNITY_MCP_DISABLE_FOCUS_NUDGE" not in ed_gui.env
    ed_gui.start()
    assert "-batchmode" not in captured[-1]
    assert "-nographics" not in captured[-1]
    assert "-projectPath" in captured[-1]


def test_apply_edit_to_workspace_and_path_safety(tmp_path: Path):
    target = tmp_path / "Assets" / "Prefabs" / "Test.prefab"
    target.parent.mkdir(parents=True)
    target.write_text("  m_IsTrigger: 0\n  m_Other: 1\n", encoding="utf-8")

    ok, msg = _apply_edit_to_workspace(
        tmp_path,
        {
            "file_path": "/app/Assets/Prefabs/Test.prefab",
            "old_string": "  m_IsTrigger: 0",
            "new_string": "  m_IsTrigger: 1",
        },
    )
    assert ok is True
    assert "Applied real Edit" in msg
    assert "m_IsTrigger: 1" in target.read_text(encoding="utf-8")

    ok_escape, _ = _apply_edit_to_workspace(
        tmp_path,
        {"file_path": "../../outside.txt", "old_string": "a", "new_string": "b"},
    )
    assert ok_escape is False

    # Whitespace-tolerant + inline `// [harness]` note stripping (as in rr-test-cc-ground-layer)
    cs = tmp_path / "Assets" / "Scripts" / "GroundCheck.cs"
    cs.parent.mkdir(parents=True)
    cs.write_text('\t\tpublic const string GROUND_LAYER_NAME = "Grounds";\n', encoding="utf-8")
    ok_note, _ = _apply_edit_to_workspace(
        tmp_path,
        {
            "file_path": "Assets/Scripts/GroundCheck.cs",
            "old_string": '\tpublic const string GROUND_LAYER_NAME = "Grounds";  // [harness] no layer named "Grounds"',
            "new_string": '\tpublic const string GROUND_LAYER_NAME = "Ground";',
        },
    )
    assert ok_note is True
    assert '\t\tpublic const string GROUND_LAYER_NAME = "Ground";' in cs.read_text(encoding="utf-8")


def test_target_test_names_strips_parameters():
    assert _target_test_names({"target_tests": ['BlockHazards_KillOnContact("Middle_9")']}) == [
        "BlockHazards_KillOnContact"
    ]
    assert _target_test_names({"target_tests": ["*"]}) == []


@pytest.mark.skipif(
    not (DEFAULT_EX_ROOT / "q-v5").is_dir(),
    reason="Real ex/q-v5 trajectories not present on this host",
)
def test_real_trajectory_loader_and_dry_run_replay():
    ep = load_episode("q-v5", "rr-test-a4-water-trigger")
    assert ep is not None
    assert ep["n_steps"] == 3
    assert ep["reward"] == 1.0
    assert ep["clean"] is True
    assert ep["has_pretest"] is True
    assert any(tc["name"] == "Edit" and tc["diff"] for s in ep["steps"] for tc in s["tool_calls"])

    cmp = load_compare_pair("rr-test-a4-water-trigger", "q-a2", "q-v5")
    assert cmp["left"] is not None and cmp["left"]["reward"] == 0.0
    assert cmp["right"] is not None and cmp["right"]["reward"] == 1.0

    bench = load_benchmark_summary()
    assert bench["available"] is True
    assert len(bench["rows"]) >= 5

    events: list[dict] = []
    runner = GuidedReplayRunner(
        task_id="rr-test-a4-water-trigger",
        arm_key="q-v5",
        dry_run=True,
        step_delay=0.1,
        emit=events.append,
    )
    runner.run()
    types = [e["type"] for e in events]
    assert types[0] == "session_start"
    assert "REPLAY OF VERIFIED RUN" in events[0]["badge"]
    assert isinstance(events[0].get("cross_arm"), list) and len(events[0]["cross_arm"]) >= 5
    assert types.count("act") == 3
    assert types.count("step") == 3
    assert "pipeline" in types
    assert "code_change" in types
    assert "test_matrix" in types
    assert "before_after" in types
    assert types[-1] == "session_end"
    assert events[-1]["clean"] is True

    cross = load_task_cross_arm_summary("rr-test-a4-water-trigger")
    assert len(cross) >= 5
    assert any(r["arm_key"] == "q-v5" and r["clean"] is True for r in cross)


def test_parse_visible_test_states_extracts_fail_and_pass():
    before_txt = (
        "PlayMode tests: 13/14 passed, 1 failed.\n"
        "- Hazards_KillOnContact:\n"
        "  Violated: touching a hazard does not kill the character\n"
        "  Expected: dead after touching Water (18)\n"
        "  Actual:   alive\n"
    )
    before = parse_visible_test_states(before_txt)
    assert before["counts"] == {"passed": 13, "total": 14}
    assert len(before["items"]) == len(ALL_VISIBLE_TESTS) == 14
    by_name = {t["name"]: t for t in before["items"]}
    assert by_name["Hazards_KillOnContact"]["status"] == "FAIL"
    assert "touching a hazard" in by_name["Hazards_KillOnContact"]["detail"]
    assert by_name["Chests_DropCoins"]["status"] == "PASS"

    after = parse_visible_test_states("PlayMode tests: 14/14 passed, 0 failed.")
    assert after["counts"] == {"passed": 14, "total": 14}
    assert all(t["status"] == "PASS" for t in after["items"])


def test_install_game_capture_hook_and_caption(tmp_path: Path):
    vis = tmp_path / "Assets" / "Tests" / "Visible" / "VisibleKeypointTests.cs"
    vis.parent.mkdir(parents=True)
    vis.write_text(
        "namespace RedRunner.Tests.Visible {\n"
        "    public class VisibleKeypointTests {\n"
        "        public void Dummy() {}\n"
        "    }\n"
        "}\n",
        encoding="utf-8",
    )
    assert install_game_capture_hook(tmp_path) is True
    content = vis.read_text(encoding="utf-8")
    assert "DemoVideoHookStart" in content
    assert (tmp_path / "Assets" / "Tests" / "Visible" / "DemoVideoRecorder.cs").is_file()
    # Idempotent
    assert install_game_capture_hook(tmp_path) is True
    assert vis.read_text(encoding="utf-8") == content

    fb, fo = extract_focus_from_pretest(
        "Expected: dead after touching Water 'Water (18)' at (38.43, 13.42) in the block of Middle_9"
    )
    assert fb == "Middle_9" and fo == "Water (18)"

    clip_dir = tmp_path / "clips" / "c1"
    set_clip_target(tmp_path, clip_dir, fb, fo)
    lines = (tmp_path / "DemoSnapshots" / "clip_target.txt").read_text(encoding="utf-8").splitlines()
    assert lines[0] == str(clip_dir.resolve()) and lines[1] == "Middle_9" and lines[2] == "Water (18)"

    cap = format_game_caption(
        "before",
        {
            "test": "Hazards_KillOnContact",
            "outcome": "Failed",
            "dead": False,
            "focus_block": "Middle_9",
            "focus_object": "Water (18)",
            "used_focus": True,
            "frames": [{"file": "f000.jpg"}, {"file": "f001.jpg"}],
        },
    )
    assert "TRƯỚC sửa" in cap and "Middle_9 / Water (18)" in cap and "2 frames" in cap


def test_clean_local_env_bypasses_proxy_for_ollama():
    env = _clean_local_env(
        {"HTTP_PROXY": "http://127.0.0.1:9999", "HTTPS_PROXY": "http://127.0.0.1:9999", "PATH": "x"},
        75,
    )
    assert env["HTTP_PROXY"] == "http://127.0.0.1:9999"
    assert "localhost" in env["NO_PROXY"] and "127.0.0.1" in env["NO_PROXY"]
    assert env["FROGNANO_GPU_TEMP_PAUSE_C"] == "75"


def test_demo_http_server_endpoints():
    state = DemoState()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/") as r:
            assert r.status == 200
            assert b"Unity-EvoHarness Studio" in r.read()
        with opener.open(f"http://127.0.0.1:{port}/api/meta") as r:
            assert r.status == 200
            meta = json.loads(r.read().decode("utf-8"))
            assert "featured" in meta and "benchmark" in meta
            latest = meta["latest"]
            unseen = latest["unseen"]
            for key in ("n", "new", "a2", "only_new", "only_a2"):
                assert unseen["total"][key] == sum(r[key] for r in unseen["rows"])
            for r in unseen["rows"]:  # the two counts differ exactly by the discordant pairs
                assert r["new"] - r["a2"] == r["only_new"] - r["only_a2"]
            exam = latest["exam"]
            assert sum(g["n"] for g in exam["groups"]) == exam["n"]
            exam_rows = {r["name"]: r for r in exam["rows"]}
            for r in exam["rows"]:
                assert r["clean"] == sum(r[g["key"]] for g in exam["groups"])
                assert all(r[g["key"]] <= g["n"] for g in exam["groups"]) and r["real"] <= r["clean"]
            for p in exam["pairs"]:
                lead = exam_rows["v7"]["clean"] - exam_rows[p["other"]]["clean"]
                assert lead == p["only_v7"] - p["only_other"]
            assert all(0 <= r["clean"] <= r["n"] for r in latest["versions"]["rows"])
            assert all(r["one"] <= r["two"] <= r["n"] for r in latest["second_attempt"]["rows"])
        with opener.open(
            f"http://127.0.0.1:{port}/api/compare?task=rr-test-a4-water-trigger&left=q-a2&right=q-v5"
        ) as r:
            assert r.status == 200
            cmp = json.loads(r.read().decode("utf-8"))
            assert cmp["task_id"] == "rr-test-a4-water-trigger"
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            opener.open(f"http://127.0.0.1:{port}/api/snapshot/nonexistent.png")
        assert exc_info.value.code == 404
    finally:
        srv.shutdown()
        srv.server_close()


def test_badges_follow_the_exact_harness_texts():
    ep = load_episode("q-v5", "rr-test-a4-water-trigger")
    # The ready Fix in the pretest is the whole v5 story of this task.
    assert "Ready Fix (v5)" in ep["pretest_badges"]
    assert "Consistency (v4)" in ep["pretest_badges"]
    by_turn = {s["turn"]: s for s in ep["steps"]}
    assert "Pass Note (v5)" in by_turn[2]["badges"]
    assert detect_badges("[harness] The last 3 test runs failed, and 4 of your 5 changes") == [
        "Fixation Note (M3)"
    ]
    # Words that merely occur in project text are not a mechanism.
    assert detect_badges("value serialized override repair same file Fix: x") == []


def test_replay_reapplies_only_calls_that_worked_in_the_run():
    assert succeeded_in_run("Edit", "Edited Assets/Prefabs/Blocks/Middle_9.prefab (1 replacement).")
    assert not succeeded_in_run("Edit", "ValueError: old_string was not found in the file")
    assert not succeeded_in_run("Edit", "ERROR: old_string matched 3 places in X; nothing was changed.")
    assert not succeeded_in_run("manage_prefabs", "ERROR: Failed to set component properties")
    assert not succeeded_in_run("manage_prefabs", "1 validation error for call[manage_prefabs]")
    assert succeeded_in_run("manage_prefabs", "Prefab 'Assets/Prefabs/Blocks/Start.prefab' modified and saved")
    step = {
        "turn": 4,
        "tool_calls": [
            {"name": "Edit", "arguments": {"file_path": "a", "old_string": "x", "new_string": "y"},
             "observation": "ValueError: old_string was not found", "diff": ""},
        ],
    }
    assert extract_step_changes(step)[0]["succeeded"] is False


def test_dry_run_after_summary_comes_from_the_log():
    ep = load_episode("q-v5", "rr-test-a4-water-trigger")
    text = _recorded_after_summary(ep)
    assert "14/14" in text and "GIẢI SẠCH" in text
    failed = load_episode("q-a2", "rr-test-a4-water-trigger")
    text = _recorded_after_summary(failed)
    assert "TRƯỢT" in text and "14/14" not in text


def test_demo_server_rejects_unknown_tasks_and_cross_origin_posts():
    state = DemoState()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def post(body: dict, origin: str | None = None) -> int:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/start",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", **({"Origin": origin} if origin else {})},
            method="POST",
        )
        try:
            with opener.open(req) as r:
                return r.status
        except urllib.error.HTTPError as exc:
            return exc.code

    try:
        assert post({"mode": "replay", "task_id": "../../etc"}) == 400
        assert post({"mode": "replay", "arm_key": "x-y"}) == 400
        assert post({"mode": "live", "model_name": "qwen; rm -rf"}) == 400
        assert post({"mode": "replay"}, origin="https://evil.example") == 403
    finally:
        state.stop_current()
        srv.shutdown()
        srv.server_close()
