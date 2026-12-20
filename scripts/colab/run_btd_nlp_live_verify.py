"""Live Qwen/Qwen3.5-4B verification of Old F4 vs New F4 (BTD-nlp + 44b5d34 + ToolLoopGuard).

Tests the exact 5 critical tasks on real RedRunner workspaces using the REAL
CodeAssetGraph (text_fixes=False vs text_fixes=True) feeding live top-5
Likely locations to Qwen/Qwen3.5-4B:
  1. rr-test-c3-coin-collider  (does Old F4 trick model into editing Coin Rigidbody2D?)
  2. rr-test-a5-ground-tag     (does ToolLoopGuard catch repeated reads?)
  3. rr-dev-a2-jump-prefab     (does Old F4 chest hint trick model into editing Chest?)
  4. rr-dev-c1-air-jump        (does Old F4 chest hint trick model into editing Chest?)
  5. rr-test-a4-water-trigger  (control asset trigger task)
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import time
import types
import urllib.request
from pathlib import Path
from typing import Any

REPO = Path("/content/unity-Harness")
for pkg in ["frognano", "frognano.unity", "frognano.harness", "frognano.harness.leaf_unity"]:
    m = types.ModuleType(pkg)
    m.__path__ = []
    sys.modules[pkg] = m

for name, rel in [
    ("frognano.unity.yaml_edits", "frognano/unity/yaml_edits.py"),
    ("frognano.harness.leaf_unity.prefab_fields", "frognano/harness/leaf_unity/prefab_fields.py"),
    ("frognano.harness.leaf_unity.code_asset_graph", "frognano/harness/leaf_unity/code_asset_graph.py"),
    ("frognano.harness.leaf_unity.context_manager", "frognano/harness/leaf_unity/context_manager.py"),
    ("frognano.harness.leaf_unity.loop_guard", "frognano/harness/leaf_unity/loop_guard.py"),
]:
    spec = importlib.util.spec_from_file_location(name, REPO / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)

cag = sys.modules["frognano.harness.leaf_unity.code_asset_graph"]
cm = sys.modules["frognano.harness.leaf_unity.context_manager"]
lg = sys.modules["frognano.harness.leaf_unity.loop_guard"]

BASE_URL = os.environ.get("VERIFY_BASE_URL", "http://127.0.0.1:11434/v1")
API_KEY = os.environ.get("VERIFY_API_KEY", "ollama")
MODEL = os.environ.get("VERIFY_MODEL", "qwen3.5:4b")

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "Read",
            "description": "Read a file under Assets/ (offset/limit lines).",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string"},
                    "offset": {"type": "integer"},
                    "limit": {"type": "integer"},
                },
                "required": ["file_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "Edit",
            "description": "Replace old_string with new_string in a file under Assets/.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string"},
                    "old_string": {"type": "string"},
                    "new_string": {"type": "string"},
                },
                "required": ["file_path", "old_string", "new_string"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "Grep",
            "description": "Search regex pattern in Assets/ files.",
            "parameters": {
                "type": "object",
                "properties": {"pattern": {"type": "string"}, "path": {"type": "string"}},
                "required": ["pattern"],
            },
        },
    },
]


def call_llm(messages: list[dict[str, Any]], max_tokens: int = 1024) -> dict[str, Any]:
    payload = json.dumps({
        "model": MODEL,
        "messages": messages,
        "tools": TOOLS,
        "tool_choice": "auto",
        "temperature": 0.6,
        "top_p": 0.95,
        "max_completion_tokens": max_tokens,
        "seed": 42,
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}/chat/completions",
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {API_KEY}"},
    )
    with urllib.request.urlopen(req, timeout=300) as resp:
        return json.loads(resp.read().decode("utf-8"))


def format_f4_hints(locs: list[dict[str, Any]]) -> str:
    lines = ["Likely locations (F4 code-asset graph):"]
    for i, l in enumerate(locs, 1):
        target = l.get("file", "")
        detail = l.get("field") or l.get("symbol") or l.get("component") or ""
        reason = l.get("reason") or ""
        lines.append(f"  {i}. {target} :: {detail} ({reason})")
    return "\n".join(lines)


def run_live_task(task_id: str, new_mode: bool, max_steps: int = 8) -> dict[str, Any]:
    tdir = REPO / "tasks" / "redrunner" / task_id
    exp = json.loads((tdir / "tests" / "expected.json").read_text(encoding="utf-8"))
    inst = (tdir / "instruction-unity.md").read_text(encoding="utf-8")
    first_para = inst.strip().split("\n\n", 1)[0]
    targets = exp.get("target_tests") or exp.get("targets") or []
    ce = cag.CounterexampleInput(test_name=str(targets[0] if targets else task_id), violated=first_para)

    tmp = Path(tempfile.mkdtemp(prefix="live_v_"))
    ws = tmp / "ws"
    shutil.copytree(REPO / "games" / "redrunner" / "Assets", ws / "Assets")
    overlay = tdir / "workspace" / "Assets"
    if overlay.is_dir():
        for f in overlay.rglob("*"):
            if f.is_file():
                dest = ws / "Assets" / f.relative_to(overlay)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest)

    try:
        g = cag.CodeAssetGraph(ws, open_scene="Assets/Scenes/Play.unity", text_fixes=new_mode)
        locs = [loc.to_dict() for loc in g.localize([ce], scope="all", k=5)]
        g.close()
        hints_text = format_f4_hints(locs)

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": "You are a Unity C# & asset debugging agent. Inspect and fix the root cause using Read, Grep, and Edit."},
            {"role": "user", "content": f"{first_para}\n\nPretest failed:\n{hints_text}"},
        ]
        ctx_mgr = cm.ContextManager(cm.ContextManagerConfig(enabled=new_mode, mask_window_turns=6, prune_old_reasoning=True))
        loop_guard = lg.ToolLoopGuard(lg.LoopGuardConfig(enabled=new_mode, repeat_threshold=2, stuck_test_threshold=3))

        edited_files: list[str] = []
        edited_chest_force = False
        edited_coin_collider = False
        total_prompt_tok = 0
        peak_prompt_tok = 0
        t0 = time.perf_counter()

        for step in range(1, max_steps + 1):
            outgoing = ctx_mgr.transform(messages)
            resp = call_llm(outgoing)
            usage = resp.get("usage") or {}
            pt = int(usage.get("prompt_tokens") or 0)
            total_prompt_tok += pt
            peak_prompt_tok = max(peak_prompt_tok, pt)
            msg = (resp.get("choices") or [{}])[0].get("message") or {}
            rc = str(msg.get("reasoning_content") or msg.get("reasoning") or "")
            tcalls = msg.get("tool_calls") or []
            amsg: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or ""}
            if rc:
                amsg["reasoning_content"] = rc
            if tcalls:
                amsg["tool_calls"] = tcalls
            messages.append(amsg)
            if not tcalls:
                break

            for tc in tcalls:
                fn = tc.get("function") or {}
                tname = str(fn.get("name") or "")
                try:
                    targs = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    targs = {}
                if tname == "Read":
                    rel = str(targs.get("file_path") or "").replace("\\", "/").lstrip("/")
                    if rel.startswith("app/"):
                        rel = rel[4:]
                    if not rel.startswith("Assets"):
                        rel = "Assets/" + rel
                    fp = ws / rel
                    if fp.is_file():
                        lines = fp.read_text(encoding="utf-8", errors="ignore").splitlines()
                        off = max(1, int(targs.get("offset") or 1))
                        lim = min(160, int(targs.get("limit") or 120))
                        obs = f"# {rel}\n" + "\n".join(f"{off+i}: {ln}" for i, ln in enumerate(lines[off-1:off-1+lim]))
                    else:
                        obs = f"ERROR: not found {rel}"
                elif tname == "Grep":
                    pat = str(targs.get("pattern") or "")
                    hits = []
                    for fp in sorted((ws / "Assets").rglob("*")):
                        if fp.is_file() and fp.suffix in (".cs", ".prefab", ".unity"):
                            for i, ln in enumerate(fp.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                                if re.search(pat, ln, re.I):
                                    hits.append(f"{fp.relative_to(ws).as_posix()}:{i}: {ln.strip()[:100]}")
                                    if len(hits) >= 25:
                                        break
                        if len(hits) >= 25:
                            break
                    obs = "\n".join(hits) if hits else "(no matches)"
                elif tname == "Edit":
                    rel = str(targs.get("file_path") or "").replace("\\", "/").lstrip("/")
                    if rel.startswith("app/"):
                        rel = rel[4:]
                    if not rel.startswith("Assets"):
                        rel = "Assets/" + rel
                    fp = ws / rel
                    old_s = str(targs.get("old_string") or "")
                    new_s = str(targs.get("new_string") or "")
                    if fp.is_file() and old_s and old_s in fp.read_text(encoding="utf-8", errors="ignore"):
                        txt = fp.read_text(encoding="utf-8", errors="ignore")
                        fp.write_text(txt.replace(old_s, new_s, 1), encoding="utf-8")
                        edited_files.append(rel)
                        if "m_RandomForceYMinimum" in old_s or "m_RandomForceYMaximum" in old_s or "Chest" in rel:
                            edited_chest_force = True
                        if "Coin Rigidbody2D" in rel:
                            edited_coin_collider = True
                        obs = f"OK: edited {rel}"
                    else:
                        obs = f"ERROR: edit failed on {rel}"
                else:
                    obs = f"ERROR: unknown tool {tname}"
                obs = loop_guard.inspect(tname, targs, obs)
                messages.append({"role": "tool", "tool_call_id": tc.get("id") or f"c_{step}", "content": obs})

        fault_files = {str(loc.get("file") or "") for loc in exp.get("fault_locations") or []}
        localized_edit = bool(set(edited_files) & fault_files)
        return {
            "task": task_id,
            "arm": "new_f4" if new_mode else "old_f4",
            "elapsed_sec": round(time.perf_counter() - t0, 1),
            "total_prompt_tokens": total_prompt_tok,
            "peak_prompt_tokens": peak_prompt_tok,
            "edited_files": edited_files,
            "localized_edit": localized_edit,
            "misled_chest_edit": edited_chest_force,
            "misled_coin_collider_edit": edited_coin_collider,
            "tool_loops_detected": loop_guard.summary()["tool_loops_detected"],
            "hints_had_chest_false": "inverted/empty range" in hints_text and "m_RandomForceYMaximum" in hints_text,
            "hints_had_coin_dup_false": "Coin Rigidbody2D" in hints_text and "duplicate" in hints_text,
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    # Ensure vLLM is ready before starting live episodes
    for sec in range(1, 180):
        try:
            req = urllib.request.Request(f"{BASE_URL}/models", headers={"Authorization": f"Bearer {API_KEY}"})
            with urllib.request.urlopen(req, timeout=2) as r:
                if r.status == 200:
                    print(f"vLLM confirmed READY (wait={sec}s)", flush=True)
                    break
        except Exception:
            if sec % 15 == 0:
                print(f"Waiting for vLLM... ({sec}s)", flush=True)
            time.sleep(1)
    else:
        raise RuntimeError("vLLM did not become ready in time")

    tasks = [
        "rr-test-c3-coin-collider",
        "rr-test-a5-ground-tag",
        "rr-dev-a2-jump-prefab",
        "rr-dev-c1-air-jump",
        "rr-test-a4-water-trigger",
    ]
    rows = []
    for new_mode in (False, True):
        arm = "NEW_F4" if new_mode else "OLD_F4"
        print(f"\n=== LIVE VERIFICATION ({arm}) | {MODEL} ===", flush=True)
        for tid in tasks:
            r = run_live_task(tid, new_mode=new_mode, max_steps=8)
            rows.append(r)
            print(
                f"  [{r['arm']}] {tid:<25} | loc_edit={str(r['localized_edit']):<5} | "
                f"chest_misled={str(r['misled_chest_edit']):<5} | coin_misled={str(r['misled_coin_collider_edit']):<5} | "
                f"loops={r['tool_loops_detected']} | prompt={r['total_prompt_tokens']:>6,} | {r['elapsed_sec']}s",
                flush=True,
            )
    out = Path("/content/btd_nlp_live_verify_t4.json")
    out.write_text(json.dumps({"model": MODEL, "results": rows}, indent=2), encoding="utf-8")
    print("Saved", out, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
