"""Before/after comparison: the same probes ran on the Assets before an edit and after it; every measurement that
changed becomes an `info` finding anchored to the object (the pre-edit game is the reference)."""

from __future__ import annotations

from scripts.game_audit.evidence import Anchor, Finding

from .invariants import RUN_SCENARIOS
from .trace import Trace, num, project_frame

SKIP_FIELDS = {"frames", "first_drop", "src", "rep", "waited", "mx", "my", "wx", "collect_gain", "collect_tried", "inside", "above"}
TOL_ABS = 0.05
TOL_REL = 0.02


def measurements(t: Trace) -> dict[tuple, object]:
    m: dict[tuple, object] = {}
    for r in t.inj:
        rep = r["res"].get("rep", 0)
        for k, v in r["res"].items():
            if k in SKIP_FIELDS or (r["fam"] == "Chest" and rep == 0 and k in ("n", "collect_gain")):
                continue
            m[("inj", r["fam"], r["block"], r["hier"], rep, k)] = v
    for r in t.surf:
        m[("surf", r["block"], r["hier"], "rest")] = r["rest"]
        m[("surf", r["block"], r["hier"], "grounded")] = r["grounded"]
    for r in t.movers:
        m[("mover", r["fam"], r["block"], r["hier"], "dend")] = r["dend"]
    for r in t.drift:
        m[("drift", r["fam"], r["block"], r["hier"], "d")] = r["d"]
    for r in t.binfo:
        m[("binfo", r["block"], "width")] = r["width"]
        m[("binfo", r["block"], "right")] = r["right"]
    for sc, d in t.meas.items():
        for k, v in d.items():
            m[("meas", sc, k)] = v
    for r in t.fps:
        for k in ("t_death", "t_end", "x2", "rise"):
            m[("fps", r["sc"], r["fps"], k)] = r[k]
    for sc in RUN_SCENARIOS:
        steps = t.steps.get(sc, [])
        if steps:
            xs = [num(s["x"]) for s in steps]
            m[("run", sc, "max_x")] = max(xs)
            m[("run", sc, "coins")] = steps[-1]["coins"]
            m[("run", sc, "score_max")] = max(num(s["score"]) for s in steps)
            m[("run", sc, "frames")] = len(steps)
    terr = [r for r in t.terrain if r["step"] >= 0]
    if terr:
        m[("terrain", "min_ahead")] = min(num(r["ahead"]) for r in terr)
        m[("terrain", "max_blocks")] = max(r["blocks"] for r in terr)
    return m


def _differs(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool) or isinstance(a, str) or isinstance(b, str):
        return a != b
    if a is None or b is None:
        return a != b
    fa, fb = num(a), num(b)
    return abs(fa - fb) > max(TOL_ABS, TOL_REL * max(abs(fa), abs(fb)))


def _anchor(key: tuple, t: Trace) -> Anchor:
    if key[0] == "inj":
        _, fam, block, hier, _rep, _k = key
        row = next((r for r in t.inj if r["fam"] == fam and r["block"] == block and r["hier"] == hier), None)
        return Anchor(file=row["file"] if row else None, object=row["obj"] if row else hier.split("/")[-1], component=fam)
    if key[0] == "drift":
        row = next((r for r in t.drift if r["block"] == key[2] and r["hier"] == key[3]), None)
        return Anchor(file=row["file"] if row else None, object=row["obj"] if row else key[3].split("/")[-1], component=key[1])
    if key[0] == "binfo":
        row = next((r for r in t.binfo if r["block"] == key[1]), None)
        return Anchor(file=row["file"] if row else None, object=key[1], component="Block")
    if key[0] == "mover":
        row = next((r for r in t.movers if r["block"] == key[2] and r["hier"] == key[3]), None)
        return Anchor(file=row["file"] if row else None, object=row["obj"] if row else key[3].split("/")[-1], component=key[1])
    if key[0] == "surf":
        row = next((r for r in t.surf if r["block"] == key[1] and r["hier"] == key[2]), None)
        return Anchor(file=row["file"] if row else None, object=row["obj"] if row else key[2].split("/")[-1], component="Collider2D")
    return Anchor()


def _describe(key: tuple) -> str:
    if key[0] == "inj":
        return f"{key[1]} '{key[3].split('/')[-1]}' in {key[2]}: {key[5]}"
    if key[0] == "drift":
        return f"{key[1]} '{key[3].split('/')[-1]}' in {key[2]}: distance moved by itself"
    if key[0] == "binfo":
        return f"block {key[1]}: {key[2]}"
    if key[0] == "mover":
        return f"{key[1]} '{key[3].split('/')[-1]}' in {key[2]}: moved distance"
    if key[0] == "surf":
        return f"ground tile '{key[2].split('/')[-1]}' of {key[1]}: {key[3]}"
    return " / ".join(str(k) for k in key)


def error_signatures(t: Trace) -> set[tuple]:
    out = set()
    for e in t.errors:
        if e.get("type") == "ProbeException":
            continue
        f, l, _c, _m = project_frame(e.get("stack", ""))
        out.add((e.get("type"), (e.get("msg") or "").strip().splitlines()[0][:120] if e.get("msg") else "", f, l))
    return out


def compare(before: Trace, after: Trace) -> list[Finding]:
    mb, ma = measurements(before), measurements(after)
    out: list[Finding] = []
    one_sided: dict[tuple, list[tuple]] = {}
    for key in sorted(set(mb) | set(ma), key=str):
        if key in mb and key in ma:
            if _differs(mb[key], ma[key]):
                out.append(Finding("runtime.changed_vs_before", "runtime", "info", _anchor(key, after),
                                   f"{_describe(key)} changed from {_fmt(mb[key])} to {_fmt(ma[key])} compared with the game before the edit.",
                                   {"key": list(map(str, key)), "before": mb[key], "after": ma[key]}))
        elif key[0] in ("inj", "surf", "mover", "drift"):
            one_sided.setdefault(key[:-1], []).append(key)
    for base, keys in one_sided.items():
        key = keys[0]
        gone = key in mb
        out.append(Finding("runtime.changed_vs_before", "runtime", "info", _anchor(key, before if gone else after),
                           f"{_describe(key).split(':')[0]} {'disappeared' if gone else 'is new'} compared with the game before the edit.",
                           {"key": list(map(str, base)), "before": mb.get(key), "after": ma.get(key)}))
    for sig in sorted(error_signatures(after) - error_signatures(before), key=str):
        out.append(Finding("runtime.new_error_vs_before", "runtime", "error", Anchor(file=sig[2], line=sig[3]),
                           f"The edit introduced a new runtime error: {sig[1]}"[:240], {"signature": list(map(str, sig))}))
    return out


def _fmt(v) -> str:
    if isinstance(v, float):
        return f"{v:.3g}"
    return str(v)
