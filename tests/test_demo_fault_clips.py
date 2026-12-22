"""Per-fault before/after videos of the demo: scenes, captions, and serving the files."""

from __future__ import annotations

import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from frognano.datasets.workspace import task_workspace
from scripts.demo import fault_clips as fc
from scripts.demo.clip_files import safe_join, send_file
from scripts.demo.replay_runner import _apply_edit_to_workspace, _apply_write_to_workspace, succeeded_in_run

REPO = Path(__file__).resolve().parents[1]
TASKS = REPO / "tasks" / "redrunner"


def _gold_scenes(task: str) -> list[dict]:
    task_dir = TASKS / task
    expected = json.loads((task_dir / "tests" / "expected.json").read_text(encoding="utf-8"))
    broken = task_workspace(task_dir).path
    fixed = fc.fixed_files_from(task_dir / "solution" / "files", assets_relative=False)
    locations = fc.merge_locations(
        fc.metadata_locations(expected), fc.diff_locations(broken, fixed, fc._guid_classes(broken))
    )
    return fc.build_scenes(locations, expected)


def test_two_faults_in_one_block_get_two_scenes_with_their_own_captions():
    scenes = _gold_scenes("rr-test-m-chest-water")
    assert [(s["block"], s["obj"], s["type_hint"]) for s in scenes] == [
        ("Middle_14", "Chest Big (2)", "Chest"),
        ("Middle_14", "Water (28)", "Water"),
    ]
    assert [s["label"] for s in scenes] == ["Lỗi 1/2", "Lỗi 2/2"]
    assert "m_IsTrigger" in scenes[1]["where"] and "0 → 1" in scenes[1]["where"]
    assert "rương" in scenes[0]["rule"] and "nước" in scenes[1]["rule"]


def test_code_fault_gets_a_character_scenario_and_the_changed_part_of_the_line():
    (scene,) = _gold_scenes("rr-test-cc-ground-layer")
    assert scene["scenario"] == "run_jump" and scene["check"] == "jump_rise"
    assert '"Grounds"' in scene["where"] and '"Ground"' in scene["where"]


def test_unity_spec_carries_phase_title_and_scene_fields(tmp_path: Path):
    scenes = _gold_scenes("rr-test-a4-water-trigger")
    spec = fc.unity_spec(scenes, "after", tmp_path)
    (s,) = spec["scenes"]
    assert s["title"].startswith("SAU KHI SỬA") and s["obj"] == "Water (18)" and s["block"] == "Middle_9"
    assert spec["frames"] * 0.02 >= 5.0 and spec["frames"] * 0.02 <= 10.0


def test_predict_fixed_files_never_touches_the_workspace(tmp_path: Path):
    ws = tmp_path / "ws"
    target = ws / "Assets" / "A.prefab"
    target.parent.mkdir(parents=True)
    target.write_text("  m_IsTrigger: 0\n", encoding="utf-8")
    steps = [
        {
            "tool_calls": [
                {
                    "name": "Edit",
                    "arguments": {
                        "file_path": "/app/Assets/A.prefab",
                        "old_string": "m_IsTrigger: 0",
                        "new_string": "m_IsTrigger: 1",
                    },
                    "observation": "Edited /app/Assets/A.prefab",
                }
            ]
        }
    ]
    fixed = fc.predict_fixed_files(
        ws, steps, succeeded=succeeded_in_run, apply_edit=_apply_edit_to_workspace, apply_write=_apply_write_to_workspace
    )
    assert target.read_text(encoding="utf-8") == "  m_IsTrigger: 0\n"
    assert fixed["Assets/A.prefab"].read_text(encoding="utf-8") == "  m_IsTrigger: 1\n"


def test_pretest_fallback_names_block_and_object():
    text = "KEYPOINT_FAILED hazard_kills: dead after touching Water 'Water (18)' at (1, 2) in the block of Middle_9"
    (loc,) = fc.pretest_locations(text)
    assert loc.file == "Assets/Prefabs/Blocks/Middle_9.prefab" and loc.object == "Water (18)"


def test_send_file_answers_byte_ranges(tmp_path: Path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(bytes(range(100)))

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):  # noqa: D401
            pass

        def do_GET(self):  # noqa: N802
            send_file(self, safe_join(tmp_path, ["clip.mp4"]))

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}/", headers={"Range": "bytes=10-19"})
        with urllib.request.urlopen(req) as r:
            assert r.status == 206
            assert r.headers["Content-Range"] == "bytes 10-19/100"
            assert r.headers["Content-Type"] == "video/mp4"
            assert r.read() == bytes(range(10, 20))
    finally:
        srv.shutdown()
    assert safe_join(tmp_path, ["..", "x"]) is None


def test_send_file_stops_quietly_when_the_browser_drops_the_request(tmp_path: Path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(bytes(100))

    class Gone:
        def write(self, chunk):
            raise ConnectionAbortedError(10053, "aborted")

    class Handler:
        headers: dict[str, str] = {}
        wfile = Gone()
        close_connection = False

        def send_response(self, status):
            self.status = status

        def send_header(self, *a):
            pass

        def end_headers(self):
            pass

    h = Handler()
    send_file(h, clip)  # must not raise
    assert h.close_connection is True
