"""Writes a copy of an Assets folder with seeded UI faults, to check the geometry / hit-test / text
detectors that the manifest mutants never exercise.

    python scripts/game_audit/ui/seeded_faults.py --assets games/redrunner/Assets --out DIR/Assets
    python scripts/game_audit/ui/run.py --assets DIR/Assets --out seeded.jsonl

Faults (all in Assets/Scenes/Play.unity of the copy):
  zero_size       Start Screen/Play Button            sizeDelta 0x0
  offscreen       In-Game Screen/Pause Button         anchors moved far outside the canvas
  raycast_blocked Start Screen/Backdrop               moved to the last sibling (covers the buttons)
  text_overflow   In-Game Screen/High Score Text      box shrunk to 8x8 px, content fitter off
  missing_font    In-Game Screen/Score Text           font reference removed
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

from scripts.game_audit.ui.run import scene_index  # noqa: E402

_DOC = re.compile(r"^--- !u!(\d+) &(\d+)[^\n]*\n", re.M)


def docs(text: str) -> list[tuple[str, str, int, int]]:
    ms = list(_DOC.finditer(text))
    return [(m.group(1), m.group(2), m.start(), ms[i + 1].start() if i + 1 < len(ms) else len(text)) for i, m in enumerate(ms)]


def component_ids(text: str, go_id: str) -> dict[str, str]:
    """class id -> doc id of the components of a GameObject (first of each class)."""
    out: dict[str, str] = {}
    for cls, fid, a, b in docs(text):
        if re.search(rf"m_GameObject: \{{fileID: {go_id}\}}", text[a:b]) and cls not in out:
            out[cls] = fid
    return out


def edit_doc(text: str, doc_id: str, fn) -> str:
    for _cls, fid, a, b in docs(text):
        if fid == doc_id:
            return text[:a] + fn(text[a:b]) + text[b:]
    raise KeyError(doc_id)


def set_line(body: str, key: str, value: str) -> str:
    new, n = re.subn(rf"^(\s*{key}:).*$", rf"\g<1> {value}", body, count=1, flags=re.M)
    assert n == 1, key
    return new


def seed(scene: str) -> str:
    idx = scene_index(scene)
    rt = lambda path: component_ids(scene, idx[path])["224"]  # noqa: E731
    scene = edit_doc(scene, rt("Canvas/Start Screen/Play Button"), lambda b: set_line(b, "m_SizeDelta", "{x: 0, y: 0}"))
    scene = edit_doc(scene, rt("Canvas/In-Game Screen/Pause Button"),
                     lambda b: set_line(set_line(b, "m_AnchorMin", "{x: 6, y: 6}"), "m_AnchorMax", "{x: 6, y: 6}"))
    hs = "Canvas/In-Game Screen/High Score Text"
    scene = edit_doc(scene, rt(hs),
                     lambda b: set_line(set_line(set_line(b, "m_SizeDelta", "{x: 8, y: 8}"), "m_AnchorMin", "{x: 0.5, y: 0.5}"),
                                        "m_AnchorMax", "{x: 0.5, y: 0.5}"))
    for cls, fid, a_, b_ in docs(scene):   # the text box follows its content (ContentSizeFitter): switch that off
        if cls == "114" and f"m_GameObject: {{fileID: {idx[hs]}}}" in scene[a_:b_] and "m_HorizontalFit" in scene[a_:b_]:
            scene = edit_doc(scene, fid, lambda b: set_line(set_line(b, "m_HorizontalFit", "0"), "m_VerticalFit", "0"))
            break
    # Backdrop to the end of the Start Screen's children
    screen_rt = rt("Canvas/Start Screen")
    backdrop_rt = rt("Canvas/Start Screen/Backdrop")

    def reorder(body: str) -> str:
        line = f"  - {{fileID: {backdrop_rt}}}\n"
        assert line in body
        body = body.replace(line, "", 1)
        m = re.search(r"(m_Children:\n(?:  - \{fileID: \d+\}\n)+)", body)
        return body[: m.end()] + line + body[m.end():]

    scene = edit_doc(scene, screen_rt, reorder)
    text_id = component_ids(scene, idx["Canvas/In-Game Screen/Score Text"])
    uitext = next(v for k, v in text_id.items() if k == "114")
    scene = edit_doc(scene, uitext, lambda b: re.sub(r"m_Font: \{[^}]*\}", "m_Font: {fileID: 0}", b, count=1))
    return scene


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--assets", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    if a.out.exists():
        shutil.rmtree(a.out)
    shutil.copytree(a.assets, a.out)
    p = a.out / "Scenes" / "Play.unity"
    p.write_text(seed(p.read_text(encoding="utf-8")), encoding="utf-8", newline="")
    print("seeded", p)


if __name__ == "__main__":
    main()
