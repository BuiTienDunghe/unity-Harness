"""UI layer of game_audit: reference-free checks of a uGUI game, driven in one Unity batchmode run.

    python scripts/game_audit/ui/run.py --assets <Assets dir> --out <findings.jsonl> [--keep]

One Editor run (about 2 minutes) loads Assets/Scenes/Play.unity repeatedly, drives the game into its
screen states, inspects geometry at three resolutions, hit-tests and clicks every button, and compares
displayed values with the game's own numbers (see unity/AuditUITests.cs). This module builds the
throwaway project, reads the rows the probe wrote, turns them into `Finding(layer="ui")`, merges
duplicates across resolutions, resolves GameObject names to YAML file ids in the scene, and analyses
the recorded screen graph (dead ends).

Batchmode notes (-nographics, what the probe relies on and what it cannot do):
  * the native Screen is 640x480 and nothing is rendered; checks read RectTransform / hierarchy / EventSystem data;
  * a resolution is emulated: every root canvas is switched to World Space, its CanvasScaler is disabled and the
    scale factor of the scaler is applied by hand (ConstantPixelSize, ScaleWithScreenSize match/expand/shrink),
    size = WxH / scale, then Canvas.ForceUpdateCanvases and a layout rebuild; world corners are then screen pixels;
  * raycasts (EventSystem.RaycastAll at each button centre) run at the native resolution only;
  * screen Animators run on unscaled time, so the probe waits in real time until the layout stops moving;
  * text overflow uses TextGenerator preferred sizes (they work without a GPU); TMP is read by reflection;
  * not possible here: pixel checks (contrast, clipped sprites, wrong colours), real window resizing, safe areas.

Only the audited Assets folder is read. The carrier task supplies the Unity project shell
(ProjectSettings, Packages, library seed) exactly as the evaluator does.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

from scripts.game_audit.evidence import Anchor, Finding, write_jsonl  # noqa: E402

SCENE = "Assets/Scenes/Play.unity"
PROBE_DIR = Path(__file__).resolve().parent / "unity"
ASSEMBLY = "RedRunner.Tests.Audit.UI"
CARRIER = REPO / "tasks" / "redrunner" / "rr-dev-a2-chest-narrow"
WORKSPACE = Path.home() / "audit-ui"
SEVERITY_ORDER = {"info": 0, "warning": 1, "error": 2}
PLAYABLE = "IN_GAME"


# --- scene index: GameObject path -> YAML file id --------------------------------------------------

_DOC = re.compile(r"^--- !u!(\d+) &(\d+)", re.M)


def scene_index(scene_text: str) -> dict[str, str]:
    """Maps 'Root/Child/Leaf' (names joined by '/') to the GameObject's file id; ambiguous paths are
    dropped. Prefab instances (stripped documents) are not resolved."""
    docs = []
    starts = [(m.start(), m.group(1), m.group(2)) for m in _DOC.finditer(scene_text)]
    for i, (pos, cls, fid) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else len(scene_text)
        docs.append((cls, fid, scene_text[pos:end]))
    names: dict[str, str] = {}
    transform_of: dict[str, str] = {}   # go id -> transform id
    father: dict[str, str] = {}         # transform id -> father transform id
    go_of: dict[str, str] = {}          # transform id -> go id
    for cls, fid, body in docs:
        if cls == "1":
            m = re.search(r"^\s*m_Name: (.*)$", body, re.M)
            names[fid] = m.group(1).strip() if m else ""
        elif cls in ("4", "224"):
            g = re.search(r"m_GameObject: \{fileID: (\d+)\}", body)
            f = re.search(r"m_Father: \{fileID: (\d+)\}", body)
            if g:
                transform_of[g.group(1)] = fid
                go_of[fid] = g.group(1)
                father[fid] = f.group(1) if f else "0"
    paths: dict[str, list[str]] = {}
    for go, name in names.items():
        parts = [name]
        t = transform_of.get(go)
        guard = 0
        while t and father.get(t, "0") != "0" and guard < 64:
            t = father[t]
            parent_go = go_of.get(t)
            parts.append(names.get(parent_go, "?") if parent_go else "?")
            guard += 1
        paths.setdefault("/".join(reversed(parts)), []).append(go)
    return {p: ids[0] for p, ids in paths.items() if len(ids) == 1}


# --- rows -> findings -------------------------------------------------------------------------------

def to_findings(rows: list[dict], index: dict[str, str]) -> list[Finding]:
    merged: dict[tuple, dict] = {}
    for r in rows:
        key = (r["detector"], r.get("path") or r.get("file") or "", r.get("state", ""), r.get("component") or "")
        cur = merged.get(key)
        if cur is None:
            cur = merged[key] = {"row": r, "res": [], "extra": {}}
        elif SEVERITY_ORDER[r["severity"]] > SEVERITY_ORDER[cur["row"]["severity"]]:
            cur["row"] = r
        if r.get("res") and r["res"] not in cur["res"]:
            cur["res"].append(r["res"])
    out: list[Finding] = []
    for cur in merged.values():
        r = cur["row"]
        ev = dict(r.get("evidence") or {})
        ev["state"] = r.get("state")
        if r.get("path"):
            ev["path"] = r["path"]
        if cur["res"] and cur["res"] != ["native"]:
            ev["resolutions"] = cur["res"]
        if r.get("file"):   # a script frame from an exception
            f = r["file"]
            anchor = Anchor(file=f, script=Path(f).stem, line=r.get("line") or None)
        else:
            path = r.get("path")
            anchor = Anchor(file=SCENE, file_id=index.get(path) if path else None, object=r.get("object"),
                            component=r.get("component"), field=r.get("field"))
        out.append(Finding(detector=r["detector"], layer="ui", severity=r["severity"], anchor=anchor,
                           message=r["message"], evidence=ev))
    return out


# --- screen graph -----------------------------------------------------------------------------------

def graph_findings(graph: dict, index: dict[str, str]) -> list[Finding]:
    edges = [e for e in graph.get("edges", []) if not e.get("skipped")]
    explored = {e["from"] for e in graph.get("edges", [])}
    adj: dict[str, set[str]] = {}
    for e in edges:
        if e["to"] != e["from"]:
            adj.setdefault(e["from"], set()).add(e["to"])
    # the character's death leads from the playing state to the end state (driven by the probe)
    if "END" in explored and "END" not in adj.get(PLAYABLE, set()):
        adj.setdefault(PLAYABLE, set()).add("END")

    def reaches(src: str, dst: str) -> bool:
        seen, todo = {src}, [src]
        while todo:
            n = todo.pop()
            if n == dst:
                return True
            for m in adj.get(n, ()):
                if m not in seen:
                    seen.add(m)
                    todo.append(m)
        return False

    def anchor_for(state: str) -> Anchor:
        for e in graph.get("edges", []):
            if e["from"] == state:
                path = e["button"]
                parts = path.split("/")
                scr = next((p for p in reversed(parts[:-1]) if "screen" in p.lower()), parts[-1])
                spath = "/".join(parts[: parts.index(scr) + 1])
                return Anchor(file=SCENE, file_id=index.get(spath), object=scr)
        return Anchor(file=SCENE, object=state)

    out: list[Finding] = []
    nodes = {e["from"] for e in graph.get("edges", [])} | {e["to"] for e in graph.get("edges", [])}
    for n in sorted(nodes):
        if n in ("NONE",) or n == PLAYABLE:
            continue
        if n in explored and not reaches(n, PLAYABLE):
            out.append(Finding("ui.dead_end_state", "ui", "error", anchor_for(n),
                               f"From the {n} screen no button leads back to playing the game.",
                               {"state": n, "edges": [e for e in edges if e["from"] == n][:8]}))
    for e in edges:
        if e["to"] not in explored and e["to"] != e["from"] and e["to"] not in (PLAYABLE,):
            path = e["button"]
            out.append(Finding("ui.stuck_state", "ui", "error",
                               Anchor(file=SCENE, file_id=index.get(path), object=path.split("/")[-1], component="Button"),
                               f"After clicking {e['name']} the game shows only '{e['to']}' and no playable screen.",
                               {"from": e["from"], "to": e["to"], "button": path}))
    if "START" in explored and not reaches("START", PLAYABLE):
        out.append(Finding("ui.dead_end_state", "ui", "error", anchor_for("START"),
                           "No button on the start screen starts the game.", {"state": "START"}))
    for st in ("START", "IN_GAME", "PAUSE", "END"):
        if st not in explored and st not in nodes:
            out.append(Finding("ui.state_not_reached", "ui", "warning", Anchor(file=SCENE, object=st),
                               f"The audit could not drive the game into the {st} screen.", {"state": st}))
    return out


# --- unity run --------------------------------------------------------------------------------------

def run_unity(assets: Path, tag: str = "ui", timeout: int = 420, keep: bool = False) -> dict:
    """Builds a throwaway project from `assets`, runs the probe, returns rows/graph/status."""
    from frognano.datasets.workspace import library_seed_for
    from frognano.unity.evaluator import HiddenAssembly, UnityEvaluator, build_project, compile_errors
    from frognano.unity.session import remove_path

    seed_tpl = Path.home() / "frognano-unity-workspaces" / "eval" / "_library-seed-{project}"
    ev = UnityEvaluator(workspace_root=WORKSPACE, library_seed=seed_tpl, timeout_sec=timeout)
    seed = library_seed_for(ev.library_seed, CARRIER)
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    project = WORKSPACE / f"p-{tag}"
    xml, log = WORKSPACE / f"p-{tag}.xml", WORKSPACE / f"p-{tag}.log"
    started = time.monotonic()
    result: dict = {"status": "infra", "rows": [], "graph": {}}
    try:
        build_project(CARRIER, assets, project, seed)
        dest = project / "Assets" / "Tests" / "AuditUI"
        dest.mkdir(parents=True, exist_ok=True)
        for f in PROBE_DIR.iterdir():
            if f.is_file():
                shutil.copy2(f, dest / f.name)
        code, timed_out = ev._run_editor(project, HiddenAssembly(ASSEMBLY, "PlayMode"), xml, log)
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        errs = compile_errors(text, project)
        out = project / "audit-ui-out"
        if timed_out:
            result["status"] = "timeout"
        if errs:
            result.update(status="compile", compile_errors=errs[:5])
        elif (out / "findings.jsonl").exists():
            result["status"] = "ok" if not timed_out else "timeout"
            result["rows"] = [json.loads(l) for l in (out / "findings.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
            result["graph"] = json.loads((out / "graph.json").read_text(encoding="utf-8"))
        else:
            result["log_tail"] = text[-1500:]
        if keep and log.exists():
            shutil.copy2(log, WORKSPACE / f"keep-{tag}.log")
    finally:
        for p in (xml, log):
            if p.exists():
                remove_path(p, attempts=6)
        remove_path(project)
    result["seconds"] = round(time.monotonic() - started, 1)
    return result


def audit(assets: Path, tag: str = "ui", timeout: int = 420, keep: bool = False) -> tuple[list[Finding], dict]:
    res = run_unity(assets, tag, timeout, keep)
    scene = assets / "Scenes" / "Play.unity"
    index = scene_index(scene.read_text(encoding="utf-8", errors="replace")) if scene.exists() else {}
    findings = to_findings(res["rows"], index) + graph_findings(res["graph"], index)
    if res["status"] == "compile":
        findings.append(Finding("ui.not_run", "ui", "info", Anchor(file=SCENE),
                                "The project does not compile, so the UI audit could not run.",
                                {"compile_errors": res.get("compile_errors")}))
    elif res["status"] != "ok":
        findings.append(Finding("ui.not_run", "ui", "info", Anchor(file=SCENE),
                                f"The UI audit did not finish ({res['status']}).", {"log_tail": res.get("log_tail")}))
    findings.sort(key=lambda f: (-SEVERITY_ORDER[f.severity], f.detector, f.anchor.object or ""))
    return findings, res


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--assets", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--before", type=Path, default=None, help="accepted for the layer contract; unused by the UI layer")
    ap.add_argument("--tag", default="ui")
    ap.add_argument("--timeout", type=int, default=420)
    ap.add_argument("--keep", action="store_true", help="copy the Editor log to the current directory")
    a = ap.parse_args()
    findings, res = audit(a.assets.resolve(), a.tag, a.timeout, a.keep)
    n = write_jsonl(findings, a.out)
    a.out.with_suffix(".graph.json").write_text(json.dumps(res.get("graph", {}), indent=1), encoding="utf-8")
    by_sev = {s: sum(f.severity == s for f in findings) for s in ("error", "warning", "info")}
    print(json.dumps({"status": res["status"], "seconds": res["seconds"], "findings": n, **by_sev}))


if __name__ == "__main__":
    main()
