"""Mutation-style coverage of the RedRunner test suites (visible 14 tests, hidden 52 cases).

    python scripts/mutation_coverage.py prepare --out DIR [--code 180 --asset 150 --seed 20261219]
    python scripts/mutation_coverage.py run --out DIR [--ids ...] [--controls] [--baseline 5] [--workers 3]
    python scripts/mutation_coverage.py summary --out DIR

prepare  Lists every mutation site in the base project's own game code (Assets/Scripts) and in
         its gameplay assets (prefabs, Play.unity), then draws a stratified sample by game
         system with a fixed seed and writes manifest.json. The manifest is fixed before any
         run; run never changes it.
run      Grades mutants (and with --controls / --baseline the control runs) in fresh projects
         built like the evaluator's (frognano/unity/evaluator.py build_project, on a read-only
         carrier task), running the hidden and the visible assembly in one Editor. Rows are
         appended to results.jsonl; mutants already there are skipped (resumable).
summary  Score by system, operator and suite from results.jsonl.

Nothing here writes to games/, tasks/ or frognano/. Each mutant is one small text change in a
copy of games/redrunner/Assets.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import shutil
import sys
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from frognano.datasets.workspace import library_seed_for, task_workspace  # noqa: E402
from frognano.unity import yaml_edits as ye  # noqa: E402
from frognano.unity.evaluator import (  # noqa: E402
    HiddenAssembly,
    UnityEvaluator,
    build_project,
    compile_errors,
)
from frognano.unity.session import remove_path  # noqa: E402

BASE = REPO / "games" / "redrunner" / "Assets"
CARRIER = REPO / "tasks" / "redrunner" / "rr-dev-a2-chest-narrow"
ASSEMBLY = HiddenAssembly("RedRunner.Tests.Hidden.PlayMode;RedRunner.Tests.Visible", "PlayMode")
SEED_TEMPLATE = Path.home() / "frognano-unity-workspaces" / "eval" / "_library-seed-{project}"

# --- game systems ----------------------------------------------------------------------------

CODE_SYSTEM = [
    ("Characters/", "character"),
    ("Utilities/GroundCheck.cs", "character"),
    ("Collectables/Chest.cs", "chest"),
    ("Collectables/CoinRigidbody2D.cs", "chest"),
    ("Collectables/", "coins"),
    ("Enemies/Eye.cs", "eye"),
    ("Enemies/", "hazards"),
    ("Utilities/Path", "path-motion"),
    ("TerrainGeneration/Background", "background"),
    ("TerrainGeneration/", "terrain"),
    ("GameManager.cs", "game-manager"),
    ("UIManager.cs", "ui-screens"),
    ("UI/UIScreen/", "ui-screens"),
    ("UI/", "ui-widgets"),
    ("Skeleton/", "skeleton"),
    ("AudioManager.cs", "audio"),
    ("AudioControl/", "audio"),
    ("CameraControl.cs", "camera"),
    ("Utilities/CameraController.cs", "camera"),
    ("", "utils"),
]

CLASS_SYSTEM = {
    "RedCharacter": "character", "Character": "character", "GroundCheck": "character",
    "Chest": "chest", "CoinRigidbody2D": "chest", "Coin": "coins", "Collectable": "coins",
    "Eye": "eye", "Saw": "hazards", "Spike": "hazards", "Water": "hazards", "Mace": "hazards",
    "Enemy": "hazards", "PathFollower": "path-motion", "PathDefinition": "path-motion",
    "PathPoint": "path-motion", "BackgroundBlock": "background", "BackgroundLayer": "background",
    "TerrainGenerator": "terrain", "DefaultTerrainGenerator": "terrain", "Block": "terrain",
    "DefaultBlock": "terrain", "GameManager": "game-manager", "UIManager": "ui-screens",
    "Skeleton": "skeleton", "AudioManager": "audio", "CameraController": "camera",
    "CameraControl": "camera",
}


def code_system(rel: str) -> str:
    rel = rel.replace("\\", "/").split("Scripts/", 1)[-1]
    rel = rel.split("RedRunner/", 1)[-1]
    for prefix, system in CODE_SYSTEM:
        if rel.startswith(prefix):
            return system
    return "utils"


# --- code mutation sites ----------------------------------------------------------------------

_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
_METHOD = re.compile(
    r"^\s*(?:public|private|protected|internal|static|virtual|override|abstract|sealed|\s)*"
    r"[\w<>\[\],\.]+\s+(\w+)\s*\([^;]*$"
)
_STATEMENT = re.compile(
    r"^(\s*)((?:this\.|base\.)?[A-Za-z_][\w\.]*(?:\[[^\]]*\])?\s*"
    r"(?:\(.*\)|(?:[-+*/]?=)\s*.+|\+\+|--));\s*$"
)
_IF = re.compile(r"^(\s*(?:else\s+)?if\s*)\((.*)\)(\s*\{?\s*)$")
_NUMBER = re.compile(r"(?<![\w.])(\d+\.\d+f?|\d+f|\d+)(?![\w.])")
_KEYWORD_START = ("return", "yield", "var ", "throw", "new ", "case ", "break", "continue")

BINARY = [
    ("ror", " <= ", " < "), ("ror", " < ", " <= "), ("ror", " >= ", " > "),
    ("ror", " > ", " >= "), ("ror", " == ", " != "), ("ror", " != ", " == "),
    ("aor", " + ", " - "), ("aor", " - ", " + "), ("aor", " * ", " / "), ("aor", " / ", " * "),
    ("lor", " && ", " || "), ("lor", " || ", " && "),
    ("bool", "true", "false"), ("bool", "false", "true"),
]


def _masked(line: str) -> str:
    """The line with string literals blanked, so operators inside strings are not sites."""
    return _STRING.sub(lambda m: '"' + "_" * (len(m.group()) - 2) + '"', line)


def code_sites(path: Path, rel: str) -> list[dict]:
    lines = path.read_text(encoding="utf-8-sig").split("\n")
    sites = []
    method = ""
    in_block_comment = False
    for no, raw in enumerate(lines, 1):
        line = raw.rstrip("\r")
        s = line.strip()
        if in_block_comment:
            if "*/" in s:
                in_block_comment = False
            continue
        if s.startswith("/*"):
            in_block_comment = "*/" not in s
            continue
        if not s or s.startswith(("//", "using ", "namespace", "#", "[")):
            continue
        m = _METHOD.match(line)
        if m and not s.startswith(("if", "for", "while", "switch", "else", "return")):
            method = m.group(1)
        code = _masked(line.split("//", 1)[0])
        base = {"kind": "code", "file": rel, "line": no, "method": method,
                "system": code_system(rel), "original": line}

        def add(op: str, new_line: str, detail: str) -> None:
            if new_line != line:
                sites.append(base | {"op": op, "mutated": new_line, "detail": detail})

        for op, old, new in BINARY:
            if op == "bool":
                for mm in re.finditer(rf"\b{old}\b", code):
                    add(op, line[: mm.start()] + new + line[mm.end():], f"{old}->{new}")
                continue
            start = 0
            while (i := code.find(old, start)) != -1:
                start = i + len(old)
                if op == "ror" and old in (" < ", " > ") and re.search(r"<\s*\w+\s*>", code):
                    continue  # generic type argument, not a comparison
                add(op, line[:i] + new + line[i + len(old):], f"{old.strip()}->{new.strip()}")
        for mm in _NUMBER.finditer(code):
            lit = mm.group(1)
            value = float(lit.rstrip("f"))
            repl = ("1" if value == 0 else "0") + ("f" if lit.endswith("f") else "")
            if "." in lit and not lit.endswith("f"):
                repl = "1.0" if value == 0 else "0.0"
            add("const", line[: mm.start()] + repl + line[mm.end():], f"{lit}->{repl}")
        mi = _IF.match(line)
        if mi:
            add("negate", f"{mi.group(1)}(!({mi.group(2)})){mi.group(3)}", "negate condition")
        ms = _STATEMENT.match(code)
        if ms and not ms.group(2).lstrip().startswith(_KEYWORD_START):
            add("delete", f"{ms.group(1)}/* mutant: removed */", "remove statement")
    return sites


# --- asset mutation sites ---------------------------------------------------------------------

COLLIDERS = {"BoxCollider2D", "CircleCollider2D", "PolygonCollider2D", "EdgeCollider2D",
             "CapsuleCollider2D"}
UNITY_FIELDS = {"m_ObjectHideFlags", "m_Enabled", "m_EditorHideFlags", "m_GameObject",
                "m_Script", "m_Name", "m_EditorClassIdentifier", "m_CorrespondingSourceObject",
                "m_PrefabInstance", "m_PrefabAsset", "m_PrefabParentObject",
                "m_PrefabInternal"}
_FIELD = re.compile(r"(?m)^  (m_\w+|\w+): (-?\d+(?:\.\d+)?(?:e[-+]?\d+)?)\s*$")
_MOD = re.compile(
    r"- target: \{fileID: (-?\d+), guid: (\w+), type: \d\}\s*\n\s*propertyPath: ([\w\.\[\]]+)"
)


def script_classes() -> dict[str, str]:
    out = {}
    for meta in (BASE / "Scripts").rglob("*.cs.meta"):
        m = re.search(r"guid: (\w+)", meta.read_text(encoding="utf-8"))
        if m:
            out[m.group(1)] = meta.name[: -len(".cs.meta")]
    return out


def asset_guid(path: Path) -> str:
    m = re.search(r"guid: (\w+)", (path.parent / (path.name + ".meta")).read_text())
    return m.group(1) if m else ""


def overrides() -> set[tuple[str, str, str]]:
    found = set()
    for p in list((BASE / "Prefabs").rglob("*.prefab")) + [BASE / "Scenes" / "Play.unity"]:
        for m in _MOD.finditer(p.read_text(encoding="utf-8", errors="replace")):
            found.add((m.group(2), m.group(1), m.group(3).split(".")[0]))
    return found


def object_system(name: str, rel: str) -> str:
    low = name.lower()
    for key, system in (("saw", "hazards"), ("spike", "hazards"), ("water", "hazards"),
                        ("mace", "hazards"), ("coin", "coins"), ("chest", "chest"),
                        ("eye", "eye")):
        if key in low:
            return system
    if "RedRunner.prefab" in rel:
        return "character"
    if "Background" in rel:
        return "background"
    if "Scenes/" in rel:
        return "scene-other"
    return "level-geometry"


def asset_files() -> list[Path]:
    keep = []
    for p in sorted((BASE / "Prefabs").rglob("*.prefab")):
        rel = p.relative_to(BASE).as_posix()
        if "/Particles/" in rel or "/Audio" in rel:
            continue
        keep.append(p)
    return keep + [BASE / "Scenes" / "Play.unity"]


def asset_sites() -> list[dict]:
    classes = script_classes()
    over = overrides()
    sites = []
    for path in asset_files():
        rel = path.relative_to(BASE.parent).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        guid = asset_guid(path)
        docs = ye.documents(text)
        by_id = {d.file_id: d for d in docs}
        gameplay_go: dict[str, str] = {}
        for d in docs:
            go_ref = re.search(r"(?m)^  m_GameObject: \{fileID: (-?\d+)\}", d.text)
            if not go_ref or go_ref.group(1) == "0":
                continue
            cls = None
            if d.type == "MonoBehaviour":
                g = re.search(r"m_Script: \{fileID: 11500000, guid: (\w+),", d.text)
                cls = classes.get(g.group(1)) if g else None
                if cls is None:
                    continue  # Unity UI or third-party behaviour: not game code
            elif d.type not in COLLIDERS and d.type != "Rigidbody2D":
                continue
            go = by_id.get(go_ref.group(1))
            name = ""
            if go is not None:
                nm = re.search(r"(?m)^  m_Name: (.*)$", go.text)
                name = nm.group(1).strip() if nm else ""
            system = CLASS_SYSTEM.get(cls, "") if cls else object_system(name, rel)
            if cls and not system:
                system = "ui-widgets" if cls.startswith("UI") else "utils"
            gameplay_go.setdefault(go_ref.group(1), system)
            tname = f"MonoBehaviour:{cls}" if cls else d.type
            base = {"kind": "asset", "file": rel, "file_id": d.file_id, "type": tname,
                    "object": name, "system": system}

            def add(op: str, fld: str, value: str, old: str) -> None:
                sites.append(base | {"op": op, "field": fld, "value": value, "old": old,
                                     "overridden": (guid, d.file_id, fld) in over})

            en = re.search(r"(?m)^  m_Enabled: 1\s*$", d.text)
            if en:
                add("disable", "m_Enabled", "0", "1")
            if d.type in COLLIDERS:
                t = re.search(r"(?m)^  m_IsTrigger: ([01])\s*$", d.text)
                if t:
                    add("trigger", "m_IsTrigger", "1" if t.group(1) == "0" else "0", t.group(1))
                continue
            for fm in _FIELD.finditer(d.text):
                fld, val = fm.group(1), fm.group(2)
                if fld in UNITY_FIELDS:
                    continue
                if d.type == "Rigidbody2D" and fld not in (
                    "m_GravityScale", "m_Mass", "m_LinearDrag", "m_BodyType", "m_Simulated"
                ):
                    continue
                num = float(val)
                if val in ("0", "1"):
                    add("flip", fld, "1" if val == "0" else "0", val)
                elif num != 0:
                    add("scale", fld, f"{num * 2:g}", val)
                    add("scale", fld, f"{num * 0.5:g}", val)
                    add("negate", fld, f"{-num:g}", val)
                    add("zero", fld, "0", val)
                else:
                    add("set", fld, "1", val)
        for go_id, system in gameplay_go.items():
            go = by_id.get(go_id)
            if go is None:
                continue
            nm = re.search(r"(?m)^  m_Name: (.*)$", go.text)
            base = {"kind": "asset", "file": rel, "file_id": go_id, "type": "GameObject",
                    "object": nm.group(1).strip() if nm else "", "system": system}
            if re.search(r"(?m)^  m_IsActive: 1\s*$", go.text):
                sites.append(base | {"op": "deactivate", "field": "m_IsActive", "value": "0",
                                     "old": "1", "overridden": (guid, go_id, "m_IsActive") in over})
            tag = re.search(r"(?m)^  m_TagString: (.*)$", go.text)
            if tag and tag.group(1).strip() != "Untagged":
                sites.append(base | {"op": "untag", "field": "m_TagString", "value": "Untagged",
                                     "old": tag.group(1).strip(),
                                     "overridden": (guid, go_id, "m_TagString") in over})
            layer = re.search(r"(?m)^  m_Layer: (\d+)\s*$", go.text)
            if layer and layer.group(1) != "0":
                sites.append(base | {"op": "layer", "field": "m_Layer", "value": "0",
                                     "old": layer.group(1),
                                     "overridden": (guid, go_id, "m_Layer") in over})
    return sites


# --- sampling ---------------------------------------------------------------------------------

def stratified(sites: list[dict], n: int, rng: random.Random, floor: int) -> list[dict]:
    """`floor` per system (or all it has), the rest proportional to each system's site count.
    Within a system, one site per (file, line/doc, op) group is drawn before any second one."""
    by_sys: dict[str, list[dict]] = {}
    for s in sites:
        by_sys.setdefault(s["system"], []).append(s)
    for v in by_sys.values():
        rng.shuffle(v)
        v.sort(key=lambda s: 0)  # keep shuffled order
    quota = {k: min(len(v), floor) for k, v in by_sys.items()}
    rest = n - sum(quota.values())
    total = sum(len(v) - quota[k] for k, v in by_sys.items())
    if rest > 0 and total > 0:
        for k, v in by_sys.items():
            quota[k] += min(len(v) - quota[k], round(rest * (len(v) - quota[k]) / total))
    picked = []
    for k, v in sorted(by_sys.items()):
        seen: set = set()
        first, second = [], []
        for s in v:
            key = (s["file"], s.get("line") or s.get("file_id"), s.get("field"))
            (second if key in seen else first).append(s)
            seen.add(key)
        picked += (first + second)[: quota[k]]
    return picked


def site_key(s: dict) -> tuple:
    if s["kind"] == "code":
        return ("code", s["file"], s["line"], s["mutated"])
    return ("asset", s["file"], s["file_id"], s["field"], s["value"])


def prepare(args: argparse.Namespace) -> None:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if (out / "manifest.json").exists():
        raise SystemExit("manifest.json exists; the manifest is fixed once written")
    rng = random.Random(args.seed)
    code = []
    for p in sorted((BASE / "Scripts").rglob("*.cs")):
        code += code_sites(p, p.relative_to(BASE.parent).as_posix())
    assets = asset_sites()
    excluded = 0
    if args.exclude:
        old = json.loads(Path(args.exclude).read_text(encoding="utf-8"))["mutants"]
        seen = {site_key(m) for m in old}
        n0 = len(code) + len(assets)
        code = [s for s in code if site_key(s) not in seen]
        assets = [s for s in assets if site_key(s) not in seen]
        excluded = n0 - len(code) - len(assets)
    picked_code = stratified(code, args.code, rng, floor=6)
    picked_asset = stratified(assets, args.asset, rng, floor=6)
    mutants = []
    for i, s in enumerate(picked_code + picked_asset):
        mutants.append({"id": f"{'c' if s['kind'] == 'code' else 'a'}{i:03d}"} | s)
    frame = {}
    for kind, sites in (("code", code), ("asset", assets)):
        cnt: dict[str, int] = {}
        for s in sites:
            cnt[s["system"]] = cnt.get(s["system"], 0) + 1
        frame[kind] = {"sites": len(sites), "by_system": dict(sorted(cnt.items()))}
    manifest = {
        "written": time.strftime("%Y-%m-%d %H:%M:%S"),
        "seed": args.seed,
        "excluded_from": args.exclude or None,
        "excluded_sites": excluded,
        "base_assets_hash": tree_hash(BASE),
        "carrier": CARRIER.name,
        "hidden_suite_sha1": suite_hash(CARRIER / "tests" / "hidden"),
        "frame": frame,
        "operators": {
            "code": "ror (< <= > >= == !=), aor (+ - * /), lor (&& ||), bool literal, "
            "const (literal -> 0, or 1 if 0), negate if-condition, delete statement",
            "asset": "collider: disable, trigger toggle; game MonoBehaviour: disable, numeric "
            "field x2 / x0.5 / negate / zero (0/1 fields flipped, 0 set to 1); Rigidbody2D: "
            "gravity, mass, drag, body type, simulated; GameObject with a game component or "
            "collider: deactivate, untag, layer -> 0",
        },
        "outcomes": "killed_keypoint, killed_exception (exception/error/other failure), timeout, "
        "compile (excluded from the denominator), infra (rerun), survived",
        "mutants": mutants,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(json.dumps(frame, indent=1))
    print(f"{len(picked_code)} code + {len(picked_asset)} asset mutants")


# --- applying and grading ---------------------------------------------------------------------

def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(root).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:16]


def suite_hash(root: Path) -> str:
    return hashlib.sha1(
        "".join(sorted(hashlib.sha1(p.read_bytes()).hexdigest()
                       for p in root.rglob("*") if p.is_file())).encode()
    ).hexdigest()[:16]


def apply(m: dict, assets: Path) -> str:
    """Applies mutant `m` to the Assets copy; returns the mutated file's relative path."""
    rel = m["file"].split("/", 1)[1]  # drop "Assets/"
    path = assets / rel
    if m["kind"] == "code":
        raw = path.read_bytes().decode("utf-8-sig")
        bom = path.read_bytes().startswith(b"\xef\xbb\xbf")
        nl = "\r\n" if "\r\n" in raw else "\n"
        lines = raw.split(nl)
        if lines[m["line"] - 1].rstrip("\r") != m["original"]:
            raise RuntimeError(f"{m['id']}: line {m['line']} differs from the manifest")
        lines[m["line"] - 1] = m["mutated"]
        data = nl.join(lines).encode("utf-8")
        path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + data)
    else:
        text = path.read_text(encoding="utf-8")
        doc = ye.doc_by_id(text, m["file_id"])
        new, _ = ye.set_field(m["file"], text, doc, m["field"], m["value"])
        path.write_text(new, encoding="utf-8", newline="")
    return rel


def parse(xml_path: Path) -> dict[str, dict]:
    out = {}
    for case in ET.parse(xml_path).getroot().iter("test-case"):
        full = case.get("fullname", case.get("name", ""))
        msg = case.find("./failure/message")
        text = msg.text if msg is not None and msg.text else ""
        result = case.get("result", "")
        if result == "Passed":
            why = ""
        elif "KEYPOINT_FAILED" in text:
            k = re.search(r'KEYPOINT_FAILED \{"keypoint":"([^"]+)"', text)
            why = "keypoint:" + (k.group(1) if k else "?")
        elif "Exception" in text or "[Error]" in text:
            why = "exception"
        else:
            why = "other:" + text.strip().split("\n")[0][:80]
        out[full] = {"result": result, "why": why}
    return out


class Runner:
    def __init__(self, out: Path, timeout: int) -> None:
        self.out = out
        self.root = Path.home() / "mut"
        self.ev = UnityEvaluator(workspace_root=self.root, library_seed=SEED_TEMPLATE,
                                 timeout_sec=timeout)
        self.seed = library_seed_for(self.ev.library_seed, CARRIER)
        self.lock = threading.Lock()
        self.results = out / "results.jsonl"
        self.baseline: dict[str, str] | None = None
        bl = out / "baseline.json"
        if bl.exists():
            self.baseline = json.loads(bl.read_text())

    def log(self, row: dict) -> None:
        with self.lock:
            with self.results.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
            print(json.dumps({k: row.get(k) for k in ("id", "outcome", "seconds", "killers")}),
                  flush=True)

    def grade(self, mid: str, assets_from: Path | None, mutant: dict | None,
              raw_edit=None) -> dict:
        tag = re.sub(r"[^a-z0-9]", "", mid.lower())[:10]
        scratch = self.root / f"s-{tag}"
        project = self.root / f"p-{tag}"
        for p in (scratch, project):
            if p.exists():
                remove_path(p)
        started = time.monotonic()
        row: dict = {"id": mid}
        try:
            shutil.copytree(assets_from or BASE, scratch / "Assets")
            rel = None
            if mutant is not None:
                rel = apply(mutant, scratch / "Assets")
            if raw_edit is not None:
                rel = raw_edit(scratch / "Assets")
            build_project(CARRIER, scratch / "Assets", project, self.seed)
            if rel is not None:
                a = (scratch / "Assets" / rel).read_bytes()
                b = (project / "Assets" / rel).read_bytes()
                row["mutation_in_project"] = a == b and a != (BASE / rel).read_bytes()
            xml = self.root / f"p-{tag}.xml"
            log = self.root / f"p-{tag}.log"
            code, timed_out = self.ev._run_editor(project, ASSEMBLY, xml, log)
            text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
            errs = compile_errors(text, project)
            row["returncode"] = code
            if timed_out:
                row["outcome"] = "timeout"
            elif errs:
                row["outcome"] = "compile"
                row["compile_errors"] = errs[:3]
            elif not xml.exists():
                row["outcome"] = "infra"
                row["log_tail"] = text[-1500:]
            else:
                cases = parse(xml)
                row["tests"] = len(cases)
                row["cases"] = {k: v["result"] for k, v in cases.items()}
                bad = {k: v["why"] for k, v in cases.items() if v["result"] != "Passed"}
                row["failed"] = bad
                if self.baseline is not None:
                    missing = sorted(set(self.baseline) - set(cases))
                    if missing:
                        row["outcome"] = "infra"
                        row["missing"] = missing[:5]
                    else:
                        killers = {k: v for k, v in bad.items() if self.baseline.get(k) == "Passed"}
                        row["killers"] = sorted(killers)
                        row["killed_hidden"] = any(".Hidden." in k for k in killers)
                        row["killed_visible"] = any(".Visible." in k for k in killers)
                        if not killers:
                            row["outcome"] = "survived"
                        elif any(v.startswith("keypoint:") for v in killers.values()):
                            row["outcome"] = "killed_keypoint"
                        else:
                            row["outcome"] = "killed_exception"
                        row["kill_reasons"] = sorted(set(killers.values()))
                else:
                    row["outcome"] = "graded"
            for p in (xml, log):
                if p.exists():
                    if row.get("outcome") in ("infra", "timeout", "compile", "graded") or (
                        mutant is None
                    ):
                        ev = self.out / "evidence"
                        ev.mkdir(exist_ok=True)
                        shutil.copy2(p, ev / f"{mid}{p.suffix}")
                    remove_path(p, attempts=6)
        except Exception as exc:  # noqa: BLE001
            row["outcome"] = "infra"
            row["error"] = repr(exc)[:500]
        finally:
            for p in (scratch, project):
                remove_path(p)
        row["seconds"] = round(time.monotonic() - started, 1)
        if mutant is not None:
            row |= {k: mutant[k] for k in ("kind", "system", "op", "file") if k in mutant}
        return row


def mem_sampler(out: Path, stop: threading.Event) -> None:
    import psutil

    peak = {"unity_gb": 0.0, "min_free_gb": 1e9}
    while not stop.wait(5):
        unity = sum(p.info["memory_info"].rss for p in psutil.process_iter(["name", "memory_info"])
                    if p.info["name"] and p.info["name"].lower() == "unity.exe"
                    and p.info["memory_info"])
        peak["unity_gb"] = max(peak["unity_gb"], unity / 2**30)
        peak["min_free_gb"] = min(peak["min_free_gb"], psutil.virtual_memory().available / 2**30)
        (out / "memory.json").write_text(json.dumps({k: round(v, 2) for k, v in peak.items()}))


def run(args: argparse.Namespace) -> None:
    out = Path(args.out)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    if manifest["base_assets_hash"] != tree_hash(BASE):
        raise SystemExit("games/redrunner/Assets changed since the manifest was written")
    r = Runner(out, args.timeout)
    stop = threading.Event()
    threading.Thread(target=mem_sampler, args=(out, stop), daemon=True).start()
    try:
        if args.baseline:
            with ThreadPoolExecutor(args.workers) as pool:
                rows = list(pool.map(lambda i: r.grade(f"base{i}", None, None),
                                     range(args.baseline)))
            for row in rows:
                r.log(row)
            sets = [row.get("cases") for row in rows]
            ok = all(s and s == sets[0] and all(v == "Passed" for v in s.values()) for s in sets)
            if not ok:
                raise SystemExit("base project does not pass both suites the same way every time")
            (out / "baseline.json").write_text(json.dumps(sets[0], indent=1))
            r.baseline = sets[0]
            print(f"baseline ok: {len(sets[0])} tests", flush=True)
        if r.baseline is None:
            raise SystemExit("no baseline.json: run with --baseline 5 first")
        if args.controls:
            controls(r, args.workers)
        done = set()
        if r.results.exists():
            for line in r.results.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                if row.get("outcome") not in (None, "infra"):
                    done.add(row["id"])
        todo = [m for m in manifest["mutants"]
                if (not args.ids or m["id"] in args.ids) and m["id"] not in done]
        if args.limit:
            todo = todo[: args.limit]
        print(f"{len(todo)} mutants to grade", flush=True)

        def one(m: dict) -> None:
            row = r.grade(m["id"], None, m)
            if row["outcome"] == "infra":
                r.log(row | {"attempt": 0})
                row = r.grade(m["id"], None, m) | {"attempt": 1}
            r.log(row)

        with ThreadPoolExecutor(args.workers) as pool:
            list(pool.map(one, todo))
    finally:
        stop.set()
    print("RUN_DONE", flush=True)


def controls(r: Runner, workers: int) -> None:
    """Replays of gate-checked task faults, a comment-only mutant and a syntax error."""
    jobs = []
    for task in ("rr-test-c3-saw-kill", "rr-test-a4-coin-disabled", "rr-dev-c1-no-jump"):
        tdir = REPO / "tasks" / "redrunner" / task
        exp = json.loads((tdir / "tests" / "expected.json").read_text(encoding="utf-8"))
        jobs.append((f"ctl-{task[3:]}", task_workspace(tdir).path / "Assets", None, None,
                     exp["target_tests"]))

    def comment(assets: Path) -> str:
        p = assets / "Scripts" / "RedRunner" / "Collectables" / "Coin.cs"
        p.write_bytes(p.read_bytes() + b"\n// mutation control: comment only\n")
        return "Scripts/RedRunner/Collectables/Coin.cs"

    def syntax(assets: Path) -> str:
        p = assets / "Scripts" / "RedRunner" / "Collectables" / "Coin.cs"
        p.write_bytes(p.read_bytes() + b"\n@@@ mutation control: syntax error\n")
        return "Scripts/RedRunner/Collectables/Coin.cs"

    jobs.append(("ctl-comment", None, None, comment, ["<none>"]))
    jobs.append(("ctl-syntax", None, None, syntax, ["<compile>"]))
    with ThreadPoolExecutor(workers) as pool:
        rows = list(pool.map(lambda j: (r.grade(j[0], j[1], j[2], j[3]), j[4]), jobs))
    for row, expect in rows:
        row["control_expect"] = expect
        hidden_killers = sorted(k.rsplit(".", 1)[-1].split("(")[0] for k in row.get("killers", [])
                                if ".Hidden." in k)
        row["control_hidden_failed"] = sorted(set(hidden_killers))
        r.log(row)


# --- summary ----------------------------------------------------------------------------------

def summary(args: argparse.Namespace) -> None:
    out = Path(args.out)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    ids = {m["id"]: m for m in manifest["mutants"]}
    last: dict[str, dict] = {}
    for line in (out / "results.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["id"] in ids:
            last[row["id"]] = row
    table: dict[tuple, dict[str, int]] = {}

    def bump(key: tuple, outcome: str) -> None:
        table.setdefault(key, {}).setdefault(outcome, 0)
        table[key][outcome] += 1

    for mid, row in last.items():
        m = ids[mid]
        o = row["outcome"]
        for key in (("all", m["kind"]), ("system", m["kind"], m["system"]),
                    ("op", m["kind"], m["op"])):
            bump(key, o)
            if o.startswith("killed") or o == "timeout":
                bump(key, "by_hidden" if row.get("killed_hidden") else "not_hidden")
                bump(key, "by_visible" if row.get("killed_visible") else "not_visible")
    lines = ["| Group | n graded | killed | survived | compile | timeout | score | visible kills | hidden kills |",
             "|---|---|---|---|---|---|---|---|---|"]
    for key in sorted(table):
        c = table[key]
        killed = c.get("killed_keypoint", 0) + c.get("killed_exception", 0)
        surv = c.get("survived", 0)
        to = c.get("timeout", 0)
        denom = killed + surv + to
        score = f"{(killed + to) / denom:.0%}" if denom else "-"
        lines.append(f"| {' / '.join(key)} | {denom} | {killed} | {surv} | {c.get('compile', 0)} | "
                     f"{to} | {score} | {c.get('by_visible', 0)} | {c.get('by_hidden', 0)} |")
    text = "\n".join(lines)
    (out / "summary.md").write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"{len(last)}/{len(ids)} mutants have a result")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--out", required=True)
    p.add_argument("--code", type=int, default=180)
    p.add_argument("--asset", type=int, default=150)
    p.add_argument("--seed", type=int, default=20261219)
    p.add_argument("--exclude", help="manifest.json of an earlier sample whose sites are left out")
    r = sub.add_parser("run")
    r.add_argument("--out", required=True)
    r.add_argument("--ids", nargs="*")
    r.add_argument("--limit", type=int, default=0)
    r.add_argument("--controls", action="store_true")
    r.add_argument("--baseline", type=int, default=0)
    r.add_argument("--workers", type=int, default=3)
    r.add_argument("--timeout", type=int, default=200)
    s = sub.add_parser("summary")
    s.add_argument("--out", required=True)
    args = ap.parse_args()
    {"prepare": prepare, "run": run, "summary": summary}[args.cmd](args)


if __name__ == "__main__":
    main()
