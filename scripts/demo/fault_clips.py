"""One before/after video per fault for the RedRunner demo.

The old demo recorded frames inside the graded PlayMode tests: one clip per *test*, so two faults
checked by the same test shared one clip, and the tests teleport the runner and hold it still,
so most clips looked like a single picture. This module instead

1. finds the fault locations of a task: the real diff between the broken project and the fixed
   one (gold solution or the model's final assets), united with `tests/expected.json`
   `fault_locations` when the task has them, and with the KEYPOINT_FAILED lines of a pretest
   when there is nothing else;
2. turns every location into one *scene*: which scripted scenario shows it (runner touching the
   faulty hazard/coin/chest of the block, or a run-and-jump, fall, death, restart or terrain
   scenario for code and character faults), where the camera looks, and the caption;
3. installs a demo-only PlayMode test (`unity/DemoFaultClips.cs`, explicit, in its own assembly)
   into an ephemeral workspace, which records each scene for 7 s into `clip.mp4` (or `.webm`)
   with a fixed camera on the faulty object, so the before and the after clip show the same spot.

Captions are built from structured data only (diff + metadata + the TestKit keypoint), with a
small table of Vietnamese words for component types and fields; nothing is written per task.
The model's own summary (trajectory `final_message`) can be shown beside it, labelled as such.
"""

from __future__ import annotations

import difflib
import json
import re
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from frognano.unity.yaml_edits import documents, object_name

UNITY_SRC = Path(__file__).resolve().parent / "unity"
CLIP_TEST = "RedRunner.Tests.DemoClips.DemoFaultClips.RecordFaultClips"
SPEC_REL = Path("DemoSnapshots") / "fault_clips.json"
INSTALL_REL = Path("Assets") / "Tests" / "DemoClips"
MAX_SCENES = 6

# --- words -----------------------------------------------------------------------------------

_TYPE_WORDS = {
    "Water": "nước",
    "Saw": "lưỡi cưa",
    "Spike": "gai",
    "Mace": "chùy gai",
    "Coin": "đồng xu",
    "Chest": "rương",
}
_FIELD_WORDS = {
    "m_IsTrigger": "cờ Is Trigger của collider",
    "m_Enabled": "bật/tắt component",
    "m_IsActive": "bật/tắt GameObject",
    "m_UseOnTriggerEnter2D": "cờ nhận va chạm kiểu trigger",
    "m_CoinRigidbody2D": "tham chiếu prefab đồng xu",
    "m_MinimumCoins": "số xu tối thiểu",
    "m_MaximumCoins": "số xu tối đa",
    "m_JumpStrength": "lực nhảy",
    "m_RunSpeed": "tốc độ chạy",
    "m_MaxRunSpeed": "tốc độ chạy tối đa",
    "m_RunSmoothTime": "thời gian tăng tốc",
    "m_GravityScale": "hệ số trọng lực",
    "m_GroundCheck": "tham chiếu GroundCheck",
    "m_MiddleBlocks": "danh sách khối giữa",
    "m_GenerateRange": "tầm sinh địa hình",
    "m_TagString": "tag của GameObject",
    "m_Component": "danh sách component",
    "functionName": "tên hàm của Animation Event",
}
_KIND_RULES = {
    "hazard": "Luật: chạm vào {w} thì nhân vật phải CHẾT",
    "coin": "Luật: chạm vào đồng xu thì xu biến mất và bộ đếm xu +1",
    "chest": "Luật: chạm vào rương thì rương mở và rơi ra 4–5 đồng xu",
    "jump_rise": "Luật: bấm Nhảy khi đứng trên đất thì bật lên cao 4,2–5,4 đơn vị rồi đáp xuống",
    "no_air_jump": "Luật: chỉ nhảy được khi chạm đất, bấm Nhảy giữa không trung không có tác dụng",
    "run_speed": "Luật: giữ phím phải thì chạy từ 4,5 rồi tăng tốc dần, không vượt 9",
    "score": "Luật: điểm bằng quãng đường xa nhất đã chạy",
    "alive": "Luật: chạy và nhảy trên khối Start không được gây lỗi hay chết",
    "fall": "Luật: rơi xuống dưới mặt đất (y < 0) thì nhân vật phải CHẾT ngay (trong 1,6 s)",
    "death_end": "Luật: chết xong 1,5 s thì màn hình kết thúc mới mở",
    "restart": "Luật: bấm Chơi lại thì nhân vật sống lại ở đầu đường và chạy được",
    "terrain": "Luật: địa hình luôn được sinh trước mặt nhân vật (≥ 60 đơn vị), đủ các loại khối",
}
_VERDICTS = {
    "hazard": ("ĐÚNG: chạm {w} → nhân vật chết", "SAI: chạm {w} mà nhân vật vẫn sống"),
    "coin": ("ĐÚNG: chạm xu → bộ đếm xu tăng", "SAI: đi qua xu mà bộ đếm xu không tăng"),
    "chest": ("ĐÚNG: chạm rương → rương rơi xu", "SAI: chạm rương mà không đúng số xu rơi ra"),
    "jump_rise": ("ĐÚNG: nhảy lên đúng độ cao", "SAI: không nhảy được / nhảy sai độ cao"),
    "no_air_jump": ("ĐÚNG: không nhảy thêm được giữa không trung", "SAI: nhảy thêm được giữa không trung"),
    "run_speed": ("ĐÚNG: tốc độ chạy đúng thiết kế", "SAI: tốc độ chạy sai thiết kế"),
    "score": ("ĐÚNG: điểm theo đúng quãng đường", "SAI: điểm không theo quãng đường"),
    "alive": ("ĐÚNG: nhân vật chạy nhảy bình thường", "SAI: nhân vật gặp lỗi khi chạy nhảy"),
    "fall": ("ĐÚNG: rơi xuống vực → chết ngay", "SAI: rơi xuống vực mà không chết kịp (quá 1,6 s)"),
    "death_end": ("ĐÚNG: màn hình kết thúc mở sau 1,5 s", "SAI: màn hình kết thúc mở sai lúc"),
    "restart": ("ĐÚNG: chơi lại → sống và chạy được", "SAI: chơi lại mà nhân vật không chạy lại được"),
    "terrain": ("ĐÚNG: địa hình sinh đủ phía trước, đủ loại khối", "SAI: địa hình sinh thiếu / thiếu loại khối"),
}

_NAME_TYPE = re.compile(r"^(Water|Saw|Spike|Mace|Coin|Chest)\b")
_TEST_ARG = re.compile(r'\w+\("([^"]+)"\)')
_KEY = re.compile(r"^  (\w+):")
_PROP = re.compile(r"propertyPath: (\S+)")
_KEYPOINT_LINE = re.compile(r"KEYPOINT_FAILED[^\n]*?keypoint[=: ]+\"?(\w+)", re.I)
_PRETEST_OBJ = re.compile(r"(Water|Saw|Spike|Mace|Coin|Chest) '([^']+)'[^\n]*? of (Start|Middle(?:_\d+)?)\b")


@dataclass
class Location:
    """One place where the broken and the fixed project differ (or the task says a fault is)."""

    file: str
    kind: str  # asset | code
    object: str = ""
    type: str = ""
    fields: list[str] = field(default_factory=list)
    before: str = ""
    after: str = ""
    symbol: str = ""
    file_id: str = ""
    from_metadata: bool = False
    in_diff: bool = False

    def key(self) -> tuple[str, str]:
        return (self.file, self.object or self.symbol or self.file_id)


# --- diff -> locations ---------------------------------------------------------------------------


def _guid_classes(project: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    scripts = project / "Assets" / "Scripts"
    if not scripts.is_dir():
        return out
    for meta in scripts.rglob("*.cs.meta"):
        m = re.search(r"(?m)^guid: (\w+)", meta.read_text(encoding="utf-8", errors="replace"))
        if m:
            out[m.group(1)] = meta.name[: -len(".cs.meta")]
    return out


def _doc_type(doc: Any, guids: dict[str, str]) -> str:
    t = doc.type
    if t == "MonoBehaviour":
        m = re.search(r"m_Script: \{fileID: 11500000, guid: (\w+)", doc.text)
        if m and m.group(1) in guids:
            return f"MonoBehaviour:{guids[m.group(1)]}"
    return t


def _short_value(v: str) -> str:
    v = v.strip()
    if v.startswith("{fileID: 0}"):
        return "trống"
    if v.startswith("{fileID:"):
        return "có tham chiếu"
    return v if len(v) <= 40 else v[:37] + "…"


def _changed_fields(a: str, b: str) -> tuple[list[str], str, str]:
    al, bl = a.splitlines(), b.splitlines()
    fields: list[str] = []
    first_before = first_after = ""
    sm = difflib.SequenceMatcher(a=al, b=bl, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        lines, idx, src = (bl, j1, "b") if j2 > j1 else (al, i1, "a")
        name = ""
        for k in range(idx, max(-1, idx - 40), -1):
            line = lines[k] if k < len(lines) else ""
            pm = _PROP.search(line)
            if pm and k >= idx - 3:
                name = pm.group(1)
                break
            km = _KEY.match(line)
            if km:
                name = km.group(1)
                break
        if name and name not in fields:
            fields.append(name)
        if not first_before and i2 > i1 and j2 > j1:
            ba = al[i1].split(":", 1)[-1] if ":" in al[i1] else al[i1]
            bb = bl[j1].split(":", 1)[-1] if ":" in bl[j1] else bl[j1]
            first_before, first_after = _short_value(ba), _short_value(bb)
    return fields, first_before, first_after


def asset_locations(rel: str, broken: str, fixed: str, guids: dict[str, str]) -> list[Location]:
    da = {d.file_id: d for d in documents(broken)}
    db = {d.file_id: d for d in documents(fixed)}
    by_obj: dict[str, Location] = {}

    def name_of(text: str, doc: Any) -> str:
        try:
            return object_name(text, doc)
        except Exception:  # noqa: BLE001 - stripped or odd documents have no name
            return ""

    def add(obj: str, typ: str, fid: str, fields: list[str], before: str = "", after: str = "") -> None:
        loc = by_obj.get(obj or fid)
        if loc is None:
            loc = by_obj[obj or fid] = Location(rel, "asset", obj, typ, [], before, after, file_id=fid, in_diff=True)
        for f in fields:
            if f not in loc.fields:
                loc.fields.append(f)
        if not loc.type or (loc.type == "GameObject" and typ != "GameObject"):
            loc.type = typ
            loc.file_id = fid
        if before and not loc.before:
            loc.before, loc.after = before, after

    for fid in sorted(set(da) | set(db)):
        a, b = da.get(fid), db.get(fid)
        if a is not None and b is not None and a.text == b.text:
            continue
        if a is not None and b is not None:
            fields, before, after = _changed_fields(a.text, b.text)
            add(name_of(fixed, b), _doc_type(b, guids), fid, fields, before, after)
        elif b is not None:
            typ = _doc_type(b, guids)
            add(name_of(fixed, b), typ, fid, [f"+{typ}"], "không có", "có")
        else:
            typ = _doc_type(a, guids)
            add(name_of(broken, a), typ, fid, [f"-{typ}"], "có", "không có")
    return list(by_obj.values())


_SIG = re.compile(
    r"^\s*(?:(?:public|private|protected|internal|static|virtual|override|abstract|sealed|async)\s+)*"
    r"(?:[\w<>\[\],.]+\s+)?(\w+)\s*\([^;]*$"
)
_CLASS = re.compile(r"\b(?:class|struct)\s+(\w+)")


def code_locations(rel: str, broken: str, fixed: str) -> list[Location]:
    al, bl = broken.splitlines(), fixed.splitlines()
    sm = difflib.SequenceMatcher(a=al, b=bl, autojunk=False)
    out: dict[str, Location] = {}
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        cls = method = ""
        for k in range(min(j1, len(bl) - 1), -1, -1):
            line = bl[k]
            if not method:
                m = _SIG.match(line)
                if m and m.group(1) not in ("if", "for", "foreach", "while", "switch", "catch", "using", "return", "new"):
                    method = m.group(1)
            c = _CLASS.search(line)
            if c:
                cls = c.group(1)
                break
        symbol = f"{cls}.{method}" if cls and method else (cls or method or Path(rel).stem)
        loc = out.get(symbol)
        if loc is None:
            before = " ".join(x.strip() for x in al[i1:i2])[:60]
            after = " ".join(x.strip() for x in bl[j1:j2])[:60]
            out[symbol] = Location(rel, "code", symbol=symbol, before=before or "(không có)", after=after or "(xóa)", in_diff=True)
    return list(out.values())


def diff_locations(broken_root: Path, fixed_files: dict[str, Path], guids: dict[str, str]) -> list[Location]:
    """Locations of every changed file: `fixed_files` maps 'Assets/...' paths to fixed copies."""
    out: list[Location] = []
    for rel, fixed_path in sorted(fixed_files.items()):
        broken_path = broken_root / rel
        b_text = broken_path.read_text(encoding="utf-8", errors="replace") if broken_path.is_file() else ""
        f_text = fixed_path.read_text(encoding="utf-8", errors="replace") if fixed_path.is_file() else ""
        if b_text == f_text:
            continue
        if rel.endswith(".cs"):
            out.extend(code_locations(rel, b_text, f_text))
        elif rel.endswith((".prefab", ".unity", ".asset", ".anim", ".controller")):
            out.extend(asset_locations(rel, b_text, f_text, guids))
    return out


def fixed_files_from(root: Path, *, assets_relative: bool) -> dict[str, Path]:
    """Files of a fixed state: gold `solution/files/` (paths with Assets/) or model `assets_seed-*`."""
    out: dict[str, Path] = {}
    if not root.is_dir():
        return out
    for p in root.rglob("*"):
        if not p.is_file() or p.name.startswith(".frognano") or p.suffix == ".meta":
            continue
        rel = p.relative_to(root).as_posix()
        out[("Assets/" + rel) if assets_relative else rel] = p
    return out


def metadata_locations(expected: dict[str, Any] | None) -> list[Location]:
    out = []
    for f in (expected or {}).get("fault_locations") or []:
        out.append(
            Location(
                file=str(f.get("file") or ""),
                kind=str(f.get("kind") or "asset"),
                object=str(f.get("object") or ""),
                type=str(f.get("type") or ""),
                fields=[str(f["field"])] if f.get("field") else [],
                symbol=str(f.get("symbol") or ""),
                file_id=str(f.get("file_id") or ""),
                from_metadata=True,
            )
        )
    return out


def pretest_locations(pretest_text: str) -> list[Location]:
    """Fallback for tasks without metadata or diff: objects named in KEYPOINT_FAILED lines."""
    out, seen = [], set()
    for m in _PRETEST_OBJ.finditer(pretest_text or ""):
        typ, obj, block = m.groups()
        if (block, obj) in seen:
            continue
        seen.add((block, obj))
        out.append(Location(f"Assets/Prefabs/Blocks/{block}.prefab", "asset", obj, typ))
    return out


def merge_locations(meta: list[Location], diff: list[Location]) -> list[Location]:
    """Metadata faults first (each marked whether the fix touched it), then extra edits."""
    out: list[Location] = []
    used: set[int] = set()
    for m in meta:
        for i, d in enumerate(diff):
            if i in used or d.file != m.file:
                continue
            if m.kind == "code" or (m.object and d.object == m.object) or (m.file_id and d.file_id == m.file_id) or (
                not m.object and not m.file_id
            ):
                used.add(i)
                m.in_diff = True
                m.before, m.after = d.before, d.after
                if not m.fields:
                    m.fields = d.fields
                if m.kind == "code" and d.symbol and not m.symbol:
                    m.symbol = d.symbol
        out.append(m)
    for i, d in enumerate(diff):
        if i not in used:
            out.append(d)
    return out


# --- location -> scene ---------------------------------------------------------------------------


def _type_hint(loc: Location) -> str:
    m = _NAME_TYPE.match(loc.object or "")
    if m:
        return m.group(1)
    for t in _TYPE_WORDS:
        if loc.type.endswith(":" + t) or Path(loc.file).stem == t:
            return t
    return ""


def _block_args(expected: dict[str, Any] | None, hint: str) -> list[tuple[str, str]]:
    out = []
    for t in (expected or {}).get("target_tests") or []:
        m = _TEST_ARG.search(str(t))
        if not m:
            continue
        arg = m.group(1)
        typ, _, block = arg.partition("@") if "@" in arg else ("", "", arg)
        if block.startswith(("Start", "Middle")):
            out.append((block, typ))
    if hint:
        out.sort(key=lambda bt: 0 if bt[1] in ("", hint) else 1)
    return out


def _keypoint_scenario(keypoints: list[str], loc: Location) -> tuple[str, str]:
    kp = " ".join(keypoints)
    stem = Path(loc.file).stem
    if "fall" in kp or ".Update" in loc.symbol and "RedCharacter" in loc.symbol and "fall" in kp:
        return "fall", "fall"
    if "end_screen" in kp:
        return "death_end", "death_end"
    if "restart" in kp or stem == "TerrainGenerator" and "Reset" in loc.symbol:
        return "restart", "restart"
    if "terrain" in kp or stem in ("TerrainGenerator", "Generation Settings") or "GenerateRange" in " ".join(loc.fields):
        return "terrain", "variety" if "variety" in kp else "terrain"
    if "no_air_jump" in kp:
        return "run_jump", "no_air_jump"
    if "run_" in kp:
        return "run_jump", "run_speed"
    if "score" in kp:
        return "run_jump", "score"
    if "jump" in kp or "setup" in kp:
        return "run_jump", "jump_rise"
    return "run_jump", "alive" if "exception" in kp or "error" in kp else "jump_rise"


def scene_for(loc: Location, expected: dict[str, Any] | None, keypoints: list[str]) -> dict[str, Any]:
    hint = _type_hint(loc)
    m = re.match(r"Assets/Prefabs/Blocks/(\w+)\.prefab$", loc.file)
    scene: dict[str, Any] = {"scenario": "object", "block": "", "obj": "", "type_hint": hint, "check": ""}
    if m and hint:
        scene["block"], scene["obj"] = m.group(1), loc.object
    elif hint and (loc.kind == "code" or loc.file.endswith((".anim", ".controller"))):
        args = _block_args(expected, hint)
        default = {"Chest": "Middle_6", "Coin": "Start", "Water": "Start", "Saw": "Middle_4", "Spike": "Middle", "Mace": "Middle_1"}
        scene["block"] = args[0][0] if args else default.get(hint, "Start")
    elif loc.file.endswith(".anim") or "chest" in " ".join(keypoints):
        scene.update(block="Middle_6", type_hint="Chest")
    else:
        scenario, check = _keypoint_scenario(keypoints, loc)
        scene.update(scenario=scenario, check=check)
    if scene["scenario"] == "object" and scene["type_hint"] == "Chest":
        kp = " ".join(keypoints)
        scene["check"] = "chest_count" if ("count" in kp or "spread" in kp) else ""
    return scene


def _rule_key(scene: dict[str, Any]) -> str:
    if scene["scenario"] == "object":
        t = scene.get("type_hint")
        return "coin" if t == "Coin" else ("chest" if t == "Chest" else "hazard")
    if scene["scenario"] == "run_jump":
        return scene.get("check") or "jump_rise"
    return scene["scenario"]


def describe_where(loc: Location, *, short: bool = False) -> str:
    place = Path(loc.file).name
    if loc.file.startswith("Assets/Prefabs/Blocks/"):
        place = Path(loc.file).stem
    what = loc.object or loc.symbol or ""
    head = f"{place} › {what}" if what else place
    comp = loc.type.replace("MonoBehaviour:", "") if loc.type else ""
    flds = [f for f in loc.fields if not f.startswith(("+", "-"))]
    if loc.kind == "code":
        if loc.in_diff and loc.before:
            a, b = _changed_part(loc.before, loc.after)
            return f"{head} — code: {a} → {b}"
        return f"{head} — code"
    added = [f[1:] for f in loc.fields if f.startswith("+")]
    removed = [f[1:] for f in loc.fields if f.startswith("-")]
    if added:
        detail = f"thêm lại {added[0]}"
    elif removed:
        detail = f"bỏ {removed[0]} thừa"
    else:
        fname = flds[0] if flds else ""
        detail = f"{comp}.{fname}" if comp and fname else (comp or fname)
        word = _FIELD_WORDS.get(fname, "")
        if word and not short:
            detail += f" ({word})"
        if loc.in_diff and loc.before:
            detail += f": {loc.before} → {loc.after}"
    text = f"{head} — {detail}"
    return _clip(text, 82) if short else text


def _changed_part(a: str, b: str, ctx: int = 8) -> tuple[str, str]:
    """The differing middle of two code snippets, with a little context."""
    a, b = re.sub(r"\s+", " ", a or "").strip(), re.sub(r"\s+", " ", b or "").strip()
    if a in ("(không có)",) or b in ("(xóa)",):
        return _clip(a, 40), _clip(b, 40)
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    j = 0
    while j < min(len(a), len(b)) - i and a[len(a) - 1 - j] == b[len(b) - 1 - j]:
        j += 1
    start = max(0, i - ctx)
    pa, pb = a[start : len(a) - j + min(j, ctx)], b[start : len(b) - j + min(j, ctx)]
    pre = "…" if start > 0 else ""
    post = "…" if j > ctx else ""
    return _clip(pre + pa + post, 40), _clip(pre + pb + post, 40)


def _clip(s: str, n: int = 34) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def build_scenes(
    locations: list[Location],
    expected: dict[str, Any] | None,
    *,
    keypoints: list[str] | None = None,
) -> list[dict[str, Any]]:
    kps = list(keypoints or (expected or {}).get("target_keypoints") or [])
    scenes: list[dict[str, Any]] = []
    meta_faults = [loc for loc in locations if loc.from_metadata]
    n_faults = len(meta_faults) or len(locations)
    seen: set[tuple] = set()
    for i, loc in enumerate(locations[:MAX_SCENES]):
        scene = scene_for(loc, expected, kps)
        key = (scene["scenario"], scene["block"], scene["obj"], scene["check"])
        if key in seen:
            continue
        seen.add(key)
        rk = _rule_key(scene)
        word = _TYPE_WORDS.get(scene.get("type_hint") or "", "vật lỗi")
        ok, bad = _VERDICTS[rk]
        if loc.from_metadata:
            label = f"Lỗi {meta_faults.index(loc) + 1}/{n_faults}"
        elif meta_faults:
            label = "Chỗ sửa thêm của model"
        else:
            label = f"Lỗi {i + 1}/{n_faults}"
        scenes.append(
            {
                "id": f"f{len(scenes) + 1}",
                "label": label,
                **scene,
                "where": describe_where(loc, short=True),
                "where_long": describe_where(loc),
                "rule": _KIND_RULES[rk].format(w=word),
                "verdict_ok": ok.format(w=word),
                "verdict_bad": bad.format(w=word),
                "seed": 1,
                "location": asdict(loc),
            }
        )
    return scenes


def unity_spec(scenes: list[dict[str, Any]], phase: str, out_dir: Path, *, frames: int = 350) -> dict[str, Any]:
    title = "TRƯỚC KHI SỬA" if phase == "before" else "SAU KHI SỬA"
    return {
        "out_dir": str(out_dir.resolve()),
        "phase": phase,
        "width": 960,
        "height": 540,
        "frames": frames,
        "every": 2,
        "scenes": [
            {
                k: (f"{title} · {s['label']}" if k == "title" else s.get(k, ""))
                for k in (
                    "id", "scenario", "block", "obj", "type_hint", "check", "title", "where", "rule",
                    "verdict_ok", "verdict_bad", "seed",
                )
            }
            for s in scenes
        ],
    }


# --- workspace -----------------------------------------------------------------------------------


def install_recorder(workspace: Path) -> None:
    """Copy the demo-only clip test (own assembly, [Explicit]) into an ephemeral workspace."""
    dest = workspace / INSTALL_REL
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("DemoFaultClips.cs", "RedRunner.Tests.DemoClips.asmdef"):
        shutil.copy2(UNITY_SRC / name, dest / name)


def write_spec(workspace: Path, spec: dict[str, Any]) -> Path:
    path = workspace / SPEC_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def read_manifests(out_dir: Path, scenes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out = {}
    for s in scenes:
        p = out_dir / s["id"] / "manifest.json"
        if p.is_file():
            try:
                out[s["id"]] = json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                pass
    return out


def model_claim(trajectory: dict[str, Any] | None) -> str:
    """The model's own final summary (unverified), trimmed."""
    msg = str((trajectory or {}).get("final_message") or "").strip()
    return msg[:900]


def symptom(expected: dict[str, Any] | None) -> str:
    return str((expected or {}).get("report") or "")


# --- inside a demo Unity session (Replay / Live modes) -------------------------------------------

_PUBLIC_KEYS = ("id", "label", "scenario", "block", "obj", "type_hint", "where", "where_long", "rule")


def public(scene: dict[str, Any]) -> dict[str, Any]:
    return {k: scene.get(k, "") for k in _PUBLIC_KEYS}


def predict_fixed_files(
    workspace: Path,
    steps: list[dict[str, Any]],
    *,
    succeeded: Any,
    apply_edit: Any,
    apply_write: Any,
) -> dict[str, Path]:
    """Apply a trajectory's successful Edit/Write calls to copies of the touched files only.

    Gives the fixed text of each edited file before the real workspace is touched, so the fault
    scenes (and their captions) are known before the BEFORE clip is recorded.
    """
    import tempfile

    tmp = Path(tempfile.mkdtemp(prefix="demo-fix-"))
    touched: dict[str, Path] = {}
    for step in steps or []:
        for tc in step.get("tool_calls") or []:
            fn = tc.get("name")
            args = tc.get("arguments") if isinstance(tc.get("arguments"), dict) else {}
            if fn not in ("Edit", "Write") or not succeeded(fn, tc.get("observation") or ""):
                continue
            rel = str(args.get("file_path") or "").lstrip("/")
            if rel.startswith("app/"):
                rel = rel[4:]
            if not rel or ".." in Path(rel).parts:
                continue
            src, dst = workspace / rel, tmp / rel
            if rel not in touched and src.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
            ok, _ = (apply_edit if fn == "Edit" else apply_write)(tmp, args)
            if ok:
                touched[rel] = dst
    return touched


def scenes_for_session(
    workspace: Path,
    expected: dict[str, Any] | None,
    *,
    fixed_files: dict[str, Path] | None = None,
    pretest_text: str = "",
) -> list[dict[str, Any]]:
    diff = diff_locations(workspace, fixed_files or {}, _guid_classes(workspace)) if fixed_files else []
    meta = metadata_locations(expected)
    locations = merge_locations(meta, diff) if (meta or diff) else pretest_locations(pretest_text)
    return build_scenes(locations, expected)


def install_in_session(session: Any) -> None:
    """Copy the clip test into the session workspace and let the Editor compile it."""
    install_recorder(Path(session.workspace))
    session.call(
        "refresh_unity",
        {"mode": "force", "scope": "scripts", "compile": "request", "wait_for_ready": True},
        timeout=180.0,
    )


def record_phase(
    session: Any,
    toolbox: Any,
    scenes: list[dict[str, Any]],
    phase: str,
    clip_id: str,
    emit: Any,
    *,
    snapshot_dir: Path,
) -> dict[str, dict[str, Any]]:
    """Record every scene for one phase in the open Editor and emit one fault_clip per scene."""
    out = snapshot_dir / clip_id / phase
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    write_spec(Path(session.workspace), unity_spec(scenes, phase, out))
    obs = toolbox.execute("run_tests", {"mode": "PlayMode", "test_names": [CLIP_TEST]})
    manifests = read_manifests(out, scenes)
    for s in scenes:
        m = manifests.get(s["id"])
        if m is not None:
            m.pop("log", None)
        else:
            m = {"error": "không quay được video: " + str(obs)[:200]}
        emit(
            {
                "type": "fault_clip",
                "phase": phase,
                "fault_id": s["id"],
                "fault": public(s),
                "base_url": f"/api/clip/{clip_id}/{phase}/{s['id']}",
                "manifest": m,
            }
        )
    return manifests


def fault_info_event(
    task_id: str,
    scenes: list[dict[str, Any]],
    expected: dict[str, Any] | None,
    *,
    after_source: str,
    claim: str = "",
) -> dict[str, Any]:
    return {
        "type": "fault_info",
        "task_id": task_id,
        "symptom": symptom(expected),
        "after_source": after_source,
        "model_claim": claim,
        "faults": [public(s) for s in scenes],
    }


def library_events(task_id: str) -> list[dict[str, Any]]:
    """fault_info + fault_clip events from clips recorded offline (make_fault_clips), if any."""
    from scripts.demo.clip_files import library_index

    data = library_index(task_id)
    if not data or not data.get("faults"):
        return []
    events: list[dict[str, Any]] = [
        {
            "type": "fault_info",
            "task_id": task_id,
            "symptom": data.get("symptom", ""),
            "after_source": (data.get("after_source") or "") + " — video quay sẵn (make_fault_clips)",
            "model_claim": data.get("model_claim", ""),
            "faults": [public(f) for f in data["faults"]],
        }
    ]
    for f in data["faults"]:
        for phase in ("before", "after"):
            m = f.get(phase)
            if m:
                events.append(
                    {
                        "type": "fault_clip",
                        "phase": phase,
                        "fault_id": f["id"],
                        "fault": public(f),
                        "base_url": m["base_url"],
                        "manifest": m,
                    }
                )
    return events
