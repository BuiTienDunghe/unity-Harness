"""Reference-free verdicts over a probe `Trace`: errors, generic invariants, injected outcomes, peer deviance and
metamorphic pairs. Every function returns `Finding(layer="runtime")` rows. Thresholds are module constants so
they can be tuned on saved traces without another Unity run."""

from __future__ import annotations

import math
import statistics
from collections import Counter, defaultdict

from scripts.game_audit.evidence import Anchor, Finding

from .trace import Trace, num, project_frame

# --- thresholds ----------------------------------------------------------------------------------
STUCK_FRAMES = 150            # 3 s of game time holding "right" while alive without moving
STUCK_DX = 0.5
OUT_OF_BOUNDS_Y = -10.0       # alive below this: the death-by-falling rule does not work
END_SCREEN_FRAMES = 300       # from death to the end screen (6 s of game time)
FREEZE_GRACE = 3              # frames after the end screen opens before time must be frozen
CAMERA_LOST_DX = 25.0
CAMERA_LOST_FRAMES = 30
TERRAIN_AHEAD_MIN = 20.0
GROWTH_FACTOR = 3.0
SAME_SEED_POS = 0.05
SAME_SEED_MIN_FRAMES = 20
RESTART_POS = 0.3
FPS_T = 0.3
FPS_X = 1.0
FPS_RISE = 0.5
SURFACE_TOL = 0.1
BLOCK_EXTENT_TOL = 1.5
MIN_PEERS = 3
MAJORITY = 0.6

RUN_SCENARIOS = ("run1", "run1b", "run2", "run3")
TRACE_SCENARIOS = ("fresh", "motion", "pause", "start_screen", "run1_restart") + RUN_SCENARIOS


def F(detector: str, severity: str, anchor: Anchor, text: str, **evidence) -> Finding:
    return Finding(detector=f"runtime.{detector}", layer="runtime", severity=severity, anchor=anchor,
                   message=text, evidence=evidence)


def _first_line(s: str) -> str:
    return (s or "").strip().splitlines()[0][:160] if (s or "").strip() else ""


# --- errors ----------------------------------------------------------------------------------------

def error_findings(t: Trace) -> list[Finding]:
    groups: dict[tuple, dict] = {}
    for e in t.errors:
        typ = e.get("type", "")
        if typ == "ProbeException":
            continue
        file, line, cls, method = project_frame(e.get("stack", ""))
        key = (typ, _first_line(e.get("msg", "")), file, line)
        g = groups.setdefault(key, {"n": 0, "first": e, "file": file, "line": line, "cls": cls, "method": method})
        g["n"] += 1
    out = []
    for (typ, msg, _f, _l), g in groups.items():
        e = g["first"]
        kind = "exception" if typ == "Exception" else "logged error" if typ == "Error" else typ.lower()
        where = f" in {g['cls']}.{g['method']}" if g["cls"] else ""
        standalone = str(e.get("sc", "")).startswith("standalone:")
        out.append(F("exception" if typ == "Exception" else "logged_error", "warning" if standalone else "error",
                     Anchor(file=g["file"], line=g["line"], script=g["cls"], method=g["method"]),
                     (f"The game raised a {kind}{where}: {msg}" + (f" (only in prefab {str(e.get('sc'))[11:]}, which no block uses)" if standalone else ""))[:240],
                     type=typ, message=e.get("msg", "")[:400], stack=e.get("stack", "")[:1200], count=g["n"],
                     scenario=e.get("sc"), frame=e.get("f")))
    for e in t.errors:
        if e.get("type") == "ProbeException":
            out.append(F("probe_exception", "info", Anchor(),
                         f"A runtime probe crashed in scenario {e.get('sc')}: {_first_line(e.get('msg', ''))}",
                         message=e.get("msg", "")[:400], stack=e.get("stack", "")[:800], scenario=e.get("sc")))
            break
    return out


def boot_findings(t: Trace) -> list[Finding]:
    out = []
    for b in t.boots:
        if not b.get("ok", True):
            out.append(F("boot_failed", "error", Anchor(file="Assets/Scenes/Play.unity"),
                         f"The game does not start: {b.get('reason')}.", **{k: v for k, v in b.items() if k != "k"}))
            break
    return out


def phase_findings(t: Trace, expected: tuple[str, ...] = ("scenarios", "timing", "injection", "terrain")) -> list[Finding]:
    out = []
    for name in expected:
        p = t.phases.get(name)
        if p is None or not p["end"]:
            why = "never started" if p is None else "did not finish (Editor hang or crash)"
            out.append(F("probe_incomplete", "warning", Anchor(),
                         f"The runtime probe group '{name}' {why}; the game may hang or crash there.", group=name))
    return out


# --- generic invariants over frame traces ------------------------------------------------------------

def _fin(v) -> bool:
    return math.isfinite(num(v))


def step_invariants(t: Trace) -> list[Finding]:
    out: list[Finding] = []
    for sc in TRACE_SCENARIOS:
        steps = t.steps.get(sc, [])
        if not steps:
            continue
        # NaN / Inf
        for s in steps:
            bad = [k for k in ("x", "y", "vx", "vy", "cx", "cy") if k in s and not _fin(s[k])]
            if bad:
                out.append(F("nan_position", "error", Anchor(script="RedCharacter"),
                             f"The character or camera has a non-finite {'/'.join(bad)} at frame {s['f']} of '{sc}'.",
                             scenario=sc, frame=s["f"], fields=bad))
                break
        # out of bounds while alive
        for s in steps:
            if not s["dead"] and _fin(s["y"]) and num(s["y"]) < OUT_OF_BOUNDS_Y and s.get("run"):
                out.append(F("out_of_bounds", "warning", Anchor(script="RedCharacter"),
                             f"The character is alive at y={num(s['y']):.1f}, far below the level, at frame {s['f']} of '{sc}'.",
                             scenario=sc, frame=s["f"], y=num(s["y"])))
                break
        # runaway speed
        for s in steps:
            if _fin(s["vx"]) and (abs(num(s["vx"])) > 100 or abs(num(s["vy"])) > 200):
                out.append(F("speed_runaway", "warning", Anchor(script="RedCharacter"),
                             f"The character reaches speed ({num(s['vx']):.0f}, {num(s['vy']):.0f}) at frame {s['f']} of '{sc}'.",
                             scenario=sc, frame=s["f"]))
                break
        # coins never decrease inside one scenario
        for a, b in zip(steps, steps[1:]):
            if b["coins"] < a["coins"] and a["coins"] >= 0:
                out.append(F("coin_decrease", "warning", Anchor(script="GameManager"),
                             f"The coin counter drops from {a['coins']} to {b['coins']} at frame {b['f']} of '{sc}'.",
                             scenario=sc, frame=b["f"]))
                break
        # score never decreases inside one scenario (restart resets it, so only run scenarios)
        if sc in RUN_SCENARIOS:
            for a, b in zip(steps, steps[1:]):
                if num(b["score"]) < num(a["score"]) - 1e-3:
                    out.append(F("score_decrease", "warning", Anchor(script="GameManager"),
                                 f"The score drops from {num(a['score']):.1f} to {num(b['score']):.1f} at frame {b['f']} of '{sc}'.",
                                 scenario=sc, frame=b["f"]))
                    break
    out += _animator_dead(t)
    out += _pause_and_start(t)
    out += _stuck(t)
    out += _death_flow(t)
    out += _camera(t)
    out += _score_follows(t)
    out += _growth(t)
    return out


def _animator_dead(t: Trace) -> list[Finding]:
    out = []
    for sc in RUN_SCENARIOS:
        steps = [s for s in t.steps.get(sc, []) if s.get("ad") is not None]
        dead_at = next((s["f"] for s in steps if s["dead"]), None)
        if dead_at is not None and any(s["f"] > dead_at + 3 and s["f"] <= dead_at + 60 and not s["ad"] for s in steps):
            out.append(F("animator_not_dead", "warning", Anchor(script="RedCharacter", method="LateUpdate"),
                         "The character is dead but its Animator is not told (death pose missing).", scenario=sc))
        elif any(s["f"] > 10 and not s["dead"] and s["ad"] for s in steps[: dead_at if dead_at else len(steps)]):
            out.append(F("animator_dead_while_alive", "warning", Anchor(script="RedCharacter", method="LateUpdate"),
                         "The Animator shows the death pose while the character is alive.", scenario=sc))
    return out


def _pause_and_start(t: Trace) -> list[Finding]:
    out = []
    steps = t.steps.get("pause", [])
    paused = [s for s in steps if s.get("pause")]
    if steps and not t.meas.get("pause", {}).get("pause_button", True):
        out.append(F("pause_button_missing", "info", Anchor(script="InGameScreen"),
                     "The in-game screen has no button named Pause, so the pause flow could not be played.", scenario="pause"))
    elif steps and not paused:
        out.append(F("pause_not_opening", "warning", Anchor(script="UIManager", method="OpenScreen"),
                     "Opening the pause screen does not mark it open.", scenario="pause"))
    elif len(paused) > 6:
        settled = paused[4:]
        xs = [num(s["x"]) for s in settled]
        if any(num(s["ts"]) != 0.0 for s in settled) or (max(xs) - min(xs)) > 0.05:
            out.append(F("pause_not_freezing", "warning", Anchor(script="GameManager", method="StopGame"),
                         f"The world keeps moving while the pause screen is open (timeScale={num(settled[-1]['ts']):g}, x moved {max(xs) - min(xs):.2f}).",
                         scenario="pause", timescale=num(settled[-1]["ts"])))
        after = [s for s in steps if s["f"] > paused[-1]["f"] + 5]
        if after and (num(after[-1]["ts"]) == 0.0 or not after[-1].get("run") or after[-1].get("pause")):
            out.append(F("resume_not_running", "warning", Anchor(script="GameManager", method="ResumeGame"),
                         "After closing the pause screen the world does not run again.", scenario="pause",
                         timescale=num(after[-1]["ts"]), running=after[-1].get("run")))
    start = t.steps.get("start_screen", [])
    if start:
        xs = [num(s["x"]) for s in start[5:]] or [num(start[0]["x"])]
        if any(s["dead"] for s in start):
            out.append(F("dead_on_start_screen", "warning", Anchor(script="RedCharacter"),
                         "The character is already dead on the start screen.", scenario="start_screen"))
        elif max(xs) - min(xs) > 0.5 or start[-1].get("run"):
            out.append(F("running_on_start_screen", "warning", Anchor(script="GameManager"),
                         "The world already runs on the start screen, before the player pressed Play.", scenario="start_screen",
                         running=start[-1].get("run"), dx=max(xs) - min(xs)))
    return out


def _stuck(t: Trace) -> list[Finding]:
    out = []
    for sc in RUN_SCENARIOS:
        steps = t.steps.get(sc, [])
        window = []
        for s in steps:
            if s["dead"] or not s.get("run"):
                window = []
                continue
            window.append(s)
            if len(window) > STUCK_FRAMES:
                window.pop(0)
            if len(window) == STUCK_FRAMES:
                xs = [num(w["x"]) for w in window]
                if max(xs) - min(xs) < STUCK_DX and all(w["gr"] for w in window[-30:]):
                    out.append(F("stuck", "warning", Anchor(script="RedCharacter"),
                                 f"The character holds 'right' on the ground for {STUCK_FRAMES // 50} s of game time without moving "
                                 f"(x={xs[-1]:.1f}) in '{sc}'.", scenario=sc, frame=s["f"], x=xs[-1]))
                    break
    return out


def _death_flow(t: Trace) -> list[Finding]:
    out = []
    for sc in RUN_SCENARIOS:
        steps = t.steps.get(sc, [])
        dead_at = next((s["f"] for s in steps if s["dead"]), None)
        forced = t.meas.get(sc, {}).get("forced_death")
        if forced and dead_at is None:
            out.append(F("die_ignored", "error", Anchor(script="RedCharacter", method="Die"),
                         "Calling Die() on the character does not mark it dead.", scenario=sc))
            continue
        if dead_at is None:
            continue
        after = [s for s in steps if s["f"] >= dead_at]
        end_at = next((s["f"] for s in after if s["end"]), None)
        if end_at is None:
            if after and after[-1]["f"] - dead_at >= END_SCREEN_FRAMES - 100:
                out.append(F("death_no_end_screen", "error", Anchor(script="GameManager", method="DeathCrt"),
                             f"After the character dies the end screen never opens (waited {after[-1]['f'] - dead_at} frames) in '{sc}'.",
                             scenario=sc, dead_frame=dead_at))
            continue
        if end_at - dead_at > END_SCREEN_FRAMES:
            out.append(F("death_end_screen_late", "warning", Anchor(script="GameManager", method="DeathCrt"),
                         f"The end screen opens {end_at - dead_at} frames after death, much later than usual.",
                         scenario=sc, dead_frame=dead_at, end_frame=end_at))
        late = [s for s in after if s["end"] and s["f"] >= end_at + FREEZE_GRACE]
        if late and (num(late[0]["ts"]) != 0.0 or late[0].get("run")):
            out.append(F("end_screen_not_frozen", "warning", Anchor(script="GameManager", method="EndGame"),
                         f"The world keeps running behind the end screen (timeScale={num(late[0]['ts']):g}, running={late[0].get('run')}).",
                         scenario=sc, timescale=num(late[0]["ts"]), running=late[0].get("run")))
    return out


def _camera(t: Trace) -> list[Finding]:
    out = []
    for sc in RUN_SCENARIOS:
        far = 0
        for s in t.steps.get(sc, []):
            if "cx" not in s or s["dead"] or not _fin(s["x"]) or not _fin(s["cx"]):
                far = 0
                continue
            far = far + 1 if abs(num(s["cx"]) - num(s["x"])) > CAMERA_LOST_DX else 0
            if far >= CAMERA_LOST_FRAMES:
                out.append(F("camera_lost", "warning", Anchor(script="CameraController"),
                             f"The camera is {abs(num(s['cx']) - num(s['x'])):.0f} units away from the living character at frame {s['f']} of '{sc}'.",
                             scenario=sc, frame=s["f"]))
                break
    return out


def _score_follows(t: Trace) -> list[Finding]:
    out = []
    for sc in RUN_SCENARIOS:
        steps = t.steps.get(sc, [])
        if not steps:
            continue
        x0 = num(steps[0]["x"])
        xmax = max((num(s["x"]) for s in steps if _fin(s["x"])), default=x0)
        smax = max((num(s["score"]) for s in steps if _fin(s["score"])), default=0.0)
        if xmax - x0 > 5.0 and smax <= 0.0:
            out.append(F("score_not_updating", "warning", Anchor(script="GameManager", method="Update"),
                         f"The character ran {xmax - x0:.0f} units in '{sc}' but the score stayed 0.", scenario=sc, xmax=xmax))
    return out


def _growth(t: Trace) -> list[Finding]:
    out = []
    for sc in RUN_SCENARIOS:
        counts = [(s["f"], s["n"]) for s in t.steps.get(sc, []) if "n" in s]
        if len(counts) < 20:
            continue
        for key in ("coin", "enemy", "block", "tr"):
            vals = [n[key] for _, n in counts]
            early = statistics.median(vals[: max(3, len(vals) // 5)])
            if vals[-1] > max(early * GROWTH_FACTOR, early + 150):
                out.append(F("object_growth", "warning", Anchor(),
                             f"The number of {key} objects grows from {early:g} to {vals[-1]} during '{sc}'.",
                             scenario=sc, kind=key, early=early, last=vals[-1]))
    terr = [r for r in t.terrain if r["step"] >= 0]
    if len(terr) >= 10:
        blocks = [r["blocks"] for r in terr]
        med = statistics.median(blocks)
        if max(blocks) > max(GROWTH_FACTOR * med, med + 15):
            out.append(F("object_growth", "warning", Anchor(script="TerrainGenerator"),
                         f"The number of live terrain blocks reaches {max(blocks)} (median {med:g}); old blocks are not removed.",
                         kind="block", median=med, peak=max(blocks)))
        trs = [r["tr"] for r in terr]
        if trs[-1] > max(GROWTH_FACTOR * statistics.median(trs[: len(trs) // 3 + 1]), 2000):
            out.append(F("object_growth", "warning", Anchor(script="TerrainGenerator"),
                         f"The number of scene objects grows from {trs[0]} to {trs[-1]} during a long run.", kind="transform",
                         first=trs[0], last=trs[-1]))
    return out


def motion_findings(t: Trace) -> list[Finding]:
    m = t.meas.get("motion", {})
    out = []
    if not m:
        return out
    if m.get("settled_grounded") is False:
        out.append(F("not_grounded", "warning", Anchor(script="RedCharacter"),
                     "The character is not standing alive on the ground 40 frames after the run starts.", **m))
    dx = m.get("run_dx")
    if dx is not None and num(dx) < 0.5:
        out.append(F("input_ignored", "warning", Anchor(script="RedCharacter", method="Move"),
                     f"Holding right for 50 frames moves the character only {num(dx):.2f} units.", run_dx=num(dx)))
    if m.get("jump_left_ground") is False:
        out.append(F("jump_ineffective", "warning", Anchor(script="RedCharacter", method="Jump"),
                     "Pressing Jump on the ground does not lift the character.", **m))
    elif m.get("jump_left_ground") and num(m.get("jump_landed_frames", -1)) < 0:
        out.append(F("jump_never_lands", "warning", Anchor(script="RedCharacter"),
                     "After a jump the character does not land again within 150 frames.", **m))
    rise = m.get("jump_rise")
    if rise is not None and m.get("jump_left_ground") and num(rise) < 0.3:
        out.append(F("jump_ineffective", "warning", Anchor(script="RedCharacter", method="Jump"),
                     f"A jump rises only {num(rise):.2f} units.", jump_rise=num(rise)))
    return out


def terrain_findings(t: Trace) -> list[Finding]:
    out = []
    pre = [r for r in t.terrain if r["step"] >= 0]
    worst = min(pre, key=lambda r: num(r["ahead"]), default=None)
    if worst is not None and num(worst["ahead"]) < TERRAIN_AHEAD_MIN:
        out.append(F("terrain_gap", "warning", Anchor(script="TerrainGenerator"),
                     f"The terrain ends only {num(worst['ahead']):.0f} units ahead of the character at x={num(worst['x']):.0f}.",
                     ahead=num(worst["ahead"]), x=num(worst["x"])))
    for r in t.terrain:
        if r["step"] in (-1, -2) and r["blocks"] > 0 and r["first_x"] > 1.0:
            out.append(F("restart_terrain", "warning", Anchor(script="TerrainGenerator"),
                         f"After a restart the terrain starts at x={r['first_x']:.1f} instead of the beginning.", **r))
            break
    alive = t.meas.get("terrain", {}).get("alive_after_restarts")
    if alive is False:
        out.append(F("restart_dead", "warning", Anchor(script="GameManager", method="Reset"),
                     "The character is dead after restarting three times.", scenario="terrain"))
    return out


# --- injected outcomes: absolute rules and peer deviance ---------------------------------------------

def _anchor(r: dict) -> Anchor:
    return Anchor(file=r.get("file") or None, object=r.get("obj") or None, component=r.get("fam") or None)


def injection_findings(t: Trace) -> list[Finding]:
    out: list[Finding] = []
    fams: dict[str, list[dict]] = defaultdict(list)
    for r in t.inj:
        fams[r["fam"]].append(r)
    for fam, all_rows in fams.items():
        rows = [r for r in all_rows if not r["res"].get("inactive")]
        off = [r for r in all_rows if r["res"].get("inactive")]
        out += _inactive_rules(fam, rows, off)
        if not rows:
            continue
        if fam in ("Coin",):
            out += _coin_rules(rows)
        elif fam == "Chest":
            out += _chest_rules(rows)
        else:
            out += _hazard_rules(fam, rows)
    return out


ABOVE_FAMILIES = ("Spike",)   # kills only from above; for the others "dropped on it" depends on the surroundings


def _inactive_rules(fam: str, rows: list[dict], off: list[dict]) -> list[Finding]:
    out = []
    n = len(rows) + len(off)
    if off and n >= MIN_PEERS and len(off) / n <= 0.15:
        for r in off:
            out.append(F("peer_inactive", "warning", _anchor(r),
                         f"{fam} '{r['obj']}' in {r['block']} is switched off, while {len(rows)} of {n} {fam} objects are on.",
                         family=fam, block=r["block"], hier=r.get("hier")))
    return out


def _vector(r: dict, fam: str = "") -> tuple:
    res = r["res"]
    if fam in ABOVE_FAMILIES:
        return (bool(res.get("killed")),)
    return (bool(res.get("inside")),)


def _hazard_rules(fam: str, rows: list[dict]) -> list[Finding]:
    out = []
    n = len(rows)
    killers = [r for r in rows if r["res"].get("killed")]
    if n >= 2 and not killers:
        out.append(F("family_inert", "warning", Anchor(component=fam, script=fam),
                     f"None of the {n} {fam} objects kills the character when touched.", family=fam, n=n))
        return out
    for r in rows:
        if r["res"].get("collider") is False:
            out.append(F("hazard_no_collider", "warning", _anchor(r),
                         f"{fam} '{r['obj']}' in {r['block']} has no active collider, so it cannot hurt.", family=fam, block=r["block"],
                         hier=r.get("hier")))
    if n >= MIN_PEERS:
        counts = Counter(_vector(r, fam) for r in rows if r["res"].get("collider") is not False)
        if counts:
            vec, cnt = counts.most_common(1)[0]
            total = sum(counts.values())
            if cnt / total >= MAJORITY:
                for r in rows:
                    if r["res"].get("collider") is False or _vector(r, fam) == vec:
                        continue
                    how = "does not kill when touched" if vec[0] else "kills when touched, unlike its peers"
                    out.append(F("peer_outcome_deviance", "warning", _anchor(r),
                                 f"{fam} '{r['obj']}' in {r['block']} {how}, unlike {cnt} of {total} {fam} objects.",
                                 family=fam, block=r["block"], hier=r.get("hier"), src=r.get("src"), res=r["res"],
                                 majority={"kills": vec[0], "n": cnt, "of": total}))
    return out


def _coin_rules(rows: list[dict]) -> list[Finding]:
    out = []
    n = len(rows)
    for r in rows:
        d, tot = r["res"].get("delta"), r["res"].get("total")
        if d == 0:
            out.append(F("coin_not_counted", "warning", _anchor(r),
                         f"Touching coin '{r['obj']}' in {r['block']} does not raise the coin counter.", block=r["block"],
                         hier=r.get("hier"), res=r["res"], family_size=n))
        elif (d or 0) > 1 or (tot or 0) > 1:
            out.append(F("coin_double_count", "warning", _anchor(r),
                         f"Coin '{r['obj']}' in {r['block']} adds more than one to the counter.", block=r["block"],
                         hier=r.get("hier"), res=r["res"]))
    removed = [r for r in rows if r["res"].get("removed")]
    if n >= MIN_PEERS and len(removed) / n >= MAJORITY:
        for r in rows:
            if r["res"].get("delta") and not r["res"].get("removed"):
                out.append(F("coin_not_removed", "warning", _anchor(r),
                             f"Coin '{r['obj']}' in {r['block']} is never removed after it is collected, unlike {len(removed)} of {n} coins.",
                             block=r["block"], hier=r.get("hier"), res=r["res"]))
    hidden = [r for r in rows if r["res"].get("hidden_after")]
    if n >= MIN_PEERS and len(hidden) / n >= MAJORITY:
        for r in rows:
            if not r["res"].get("hidden_after") and r["res"].get("delta"):
                out.append(F("peer_outcome_deviance", "warning", _anchor(r),
                             f"Coin '{r['obj']}' in {r['block']} stays active after being collected, unlike {len(hidden)} of {n} coins.",
                             block=r["block"], hier=r.get("hier"), res=r["res"]))
    return out


def _chest_rules(rows: list[dict]) -> list[Finding]:
    out = []
    n = len(rows)
    opened = [r for r in rows if r["res"].get("opened")]
    if n >= 2 and not opened:
        out.append(F("family_inert", "warning", Anchor(component="Chest", script="Chest"),
                     f"None of the {n} chests drops coins when touched.", family="Chest", n=n))
        return out
    for r in rows:
        res = r["res"]
        if not res.get("opened") and n >= 2:
            out.append(F("chest_not_opening", "warning", _anchor(r),
                         f"Chest '{r['obj']}' in {r['block']} drops no coins when touched, but {len(opened)} of {n} chests do.",
                         block=r["block"], hier=r.get("hier"), res=res))
            continue
        if res.get("opened") and not (res["min"] <= res["n"] <= res["max"]):
            out.append(F("chest_count_out_of_range", "warning", _anchor(r),
                         f"Chest '{r['obj']}' in {r['block']} dropped {res['n']} coins, outside its own range {res['min']}..{res['max']}.",
                         block=r["block"], hier=r.get("hier"), res=res))
        if res.get("collect_tried", 0) > 0 and res.get("collect_gain", 0) < res["collect_tried"]:
            out.append(F("chest_coins_uncollectable", "warning", _anchor(r),
                         f"Coins dropped by chest '{r['obj']}' in {r['block']} do not raise the coin counter.",
                         block=r["block"], hier=r.get("hier"), res=res))
    if n >= MIN_PEERS:
        for key in ("min", "max"):
            c = Counter(r["res"].get(key) for r in rows)
            val, cnt = c.most_common(1)[0]
            if cnt / n >= MAJORITY:
                for r in rows:
                    if r["res"].get(key) != val:
                        out.append(F("peer_value_deviance", "info", _anchor(r),
                                     f"Chest '{r['obj']}' in {r['block']} has {key}={r['res'].get(key)} while {cnt} of {n} chests have {val}.",
                                     block=r["block"], hier=r.get("hier"), field=key))
    return out


def mover_findings(t: Trace) -> list[Finding]:
    """Weak signal only (info): in the clean game some maces and saws with a path do not move either."""
    out = []
    fams: dict[str, list[dict]] = defaultdict(list)
    for r in t.movers:
        if r.get("path", True):
            fams[r["fam"]].append(r)
    for fam, rows in fams.items():
        moving = [r for r in rows if num(r["dend"]) > 0.05]
        if len(rows) >= MIN_PEERS and len(moving) / len(rows) >= 0.8:
            for r in rows:
                if num(r["dend"]) <= 0.05:
                    out.append(F("mover_peer_deviance", "info", Anchor(file=r["file"], object=r["obj"], component=fam),
                                 f"{fam} '{r['obj']}' in {r['block']} does not move, but {len(moving)} of {len(rows)} {fam} objects do.",
                                 family=fam, block=r["block"], hier=r["hier"], dend=num(r["dend"])))
    return out


def _majority_layers(rows: list[dict]) -> set:
    c = Counter(r.get("layer") for r in rows)
    return {c.most_common(1)[0][0]} if c else set()


def drift_findings(t: Trace) -> list[Finding]:
    """An object that walks away (falls, slides) although its peers stand still."""
    out = []
    fams: dict[tuple, list[dict]] = defaultdict(list)
    for r in t.drift:
        fams[(r["fam"], r["path"])].append(r)
    for (fam, path), rows in fams.items():
        moving = [r for r in rows if num(r["d"]) > 0.5]
        if len(rows) >= MIN_PEERS and 0 < len(moving) <= max(1, int(0.15 * len(rows))):
            for r in moving:
                out.append(F("object_drifts", "warning", Anchor(file=r["file"], object=r["obj"], component=fam),
                             f"{fam} '{r['obj']}' in {r['block']} moves {num(r['d']):.1f} units by itself while {len(rows) - len(moving)} of {len(rows)} {fam} objects stay put.",
                             family=fam, block=r["block"], hier=r["hier"], moved=num(r["d"])))
    return out


def block_width_findings(t: Trace) -> list[Finding]:
    rows = t.binfo
    if len(rows) < MIN_PEERS:
        return []
    over = [num(r["right"]) - num(r["width"]) for r in rows]
    lefts = [num(r["left"]) for r in rows]
    mo, ml = statistics.median(over), statistics.median(lefts)
    out = []
    for r, o, l in zip(rows, over, lefts):
        if abs(o - mo) > BLOCK_EXTENT_TOL or abs(l - ml) > BLOCK_EXTENT_TOL:
            out.append(F("block_width_mismatch", "warning", Anchor(file=r["file"], object=r["block"], component="Block", field="m_Width"),
                         f"Block {r['block']} declares width {num(r['width']):g} but its sprites end {o:+.1f} units from it (usual {mo:+.1f}).",
                         width=num(r["width"]), left=l, right=num(r["right"]), median_overhang=mo))
    return out


def surface_findings(t: Trace) -> list[Finding]:
    rows = t.surf
    if len(rows) < MIN_PEERS:
        return []
    rests = [num(r["rest"]) for r in rows if r["grounded"] and _fin(r["rest"])]
    if not rests:
        return []
    med = statistics.median(rests)
    out = []
    grounded_share = sum(1 for r in rows if r["grounded"]) / len(rows)
    for r in rows:
        anchor = Anchor(file=r.get("file"), object=r.get("obj"), component="Collider2D")
        if r.get("dev"):
            bits = [n for n, bad in (("on another layer", r.get("layer") not in _majority_layers(rows)), ("a trigger", r.get("trig")),
                                     ("disabled", r.get("en") is False), ("switched off", r.get("act") is False)) if bad]
            how = "cannot be stood on" if not r["grounded"] else f"holds the character {num(r['rest']) - med:+.2f} units off the usual height"
            out.append(F("ground_tile_deviant", "warning", anchor,
                         f"Ground tile '{r['obj']}' of {r['block']} is {' and '.join(bits) or 'unlike its group'} and {how}; its group's other tiles are solid.",
                         block=r["block"], hier=r.get("hier"), rest=num(r["rest"]), median=med, layer=r.get("layer"), trig=r.get("trig"),
                         en=r.get("en"), act=r.get("act")))
            continue
        if not r["grounded"] and grounded_share >= MAJORITY:
            why = ""
            if r.get("dev"):
                bits = [n for n, bad in (("on another layer", r.get("layer") not in _majority_layers(rows)), ("a trigger", r.get("trig")),
                                         ("disabled", r.get("en") is False), ("switched off", r.get("act") is False)) if bad]
                why = f" (it is {', '.join(bits)})" if bits else ""
            out.append(F("ground_tile_not_solid", "warning", anchor,
                         f"The character cannot stand on ground tile '{r['obj']}' of {r['block']}{why}, but it can on most tiles.",
                         block=r["block"], hier=r.get("hier"), rest=r["rest"], waited=r["waited"], dead=r["dead"]))
        elif r["grounded"] and abs(num(r["rest"]) - med) > SURFACE_TOL:
            out.append(F("ground_tile_height", "warning", anchor,
                         f"The character rests {num(r['rest']) - med:+.2f} units off the usual height on tile '{r['obj']}' of {r['block']}.",
                         block=r["block"], hier=r.get("hier"), rest=num(r["rest"]), median=med))
    return out


# --- metamorphic pairs --------------------------------------------------------------------------------

def same_seed_findings(t: Trace) -> list[Finding]:
    a, b = t.steps.get("run1", []), t.steps.get("run1b", [])
    if not a or not b:
        return []
    n = min(len(a), len(b))
    for i in range(n):
        sa, sb = a[i], b[i]
        diffs = []
        for k in ("x", "y"):
            if _fin(sa[k]) and _fin(sb[k]) and abs(num(sa[k]) - num(sb[k])) > SAME_SEED_POS:
                diffs.append(f"{k} {num(sa[k]):.2f} vs {num(sb[k]):.2f}")
        for k in ("dead", "coins"):
            if sa[k] != sb[k]:
                diffs.append(f"{k} {sa[k]} vs {sb[k]}")
        if diffs:
            if i < SAME_SEED_MIN_FRAMES and sa["f"] != sb["f"]:
                continue
            return [F("nondeterministic", "warning", Anchor(),
                      f"The same seed and inputs give different runs: at frame {sa['f']} {', '.join(diffs)}.",
                      frame=sa["f"], diffs=diffs)]
    if abs(len(a) - len(b)) > 5:
        return [F("nondeterministic", "warning", Anchor(),
                  f"The same seed and inputs give runs of {len(a)} and {len(b)} frames.", frames=[len(a), len(b)])]
    return []


def restart_findings(t: Trace) -> list[Finding]:
    fresh, restart = t.steps.get("fresh", []), t.steps.get("run1_restart", [])
    if not fresh or not restart:
        return []
    a, b = fresh[-1], restart[-1]
    out = []

    def diff(field: str, what: str, tol: float | None = None):
        va, vb = a.get(field), b.get(field)
        if tol is not None:
            bad = _fin(va) and _fin(vb) and abs(num(va) - num(vb)) > tol
        else:
            bad = va != vb
        if bad:
            out.append(F("restart_differs", "warning", Anchor(script="GameManager", method="Reset"),
                         f"After a restart {what} is {vb} but a fresh start has {va}.", field=field, fresh=va, restart=vb))

    diff("x", "the character x", RESTART_POS)
    diff("y", "the character y", RESTART_POS)
    diff("dead", "the dead flag")
    diff("score", "the score", 0.01)
    diff("ts", "the time scale", 1e-3)
    diff("run", "the running flag")
    diff("scr", "the set of open screens")
    return out


def fps_findings(t: Trace) -> list[Finding]:
    out = []
    by_sc: dict[str, list[dict]] = defaultdict(list)
    for r in t.fps:
        by_sc[r["sc"]].append(r)
    for sc, rows in by_sc.items():
        if len(rows) < 2:
            continue
        def spread(key, f=lambda v: num(v)):
            vals = [f(r[key]) for r in rows if _fin(r.get(key))]
            return (max(vals) - min(vals)) if vals else 0.0
        checks = []
        if sc == "run_off_start":
            deaths = [num(r["t_death"]) for r in rows]
            if (min(deaths) < 0) != (max(deaths) < 0):
                checks.append("some frame rates die and others survive")
            elif spread("t_death") > FPS_T:
                checks.append(f"death time differs by {spread('t_death'):.2f} s")
            ends = [num(r["t_end"]) for r in rows]
            if (min(ends) < 0) != (max(ends) < 0):
                checks.append("the end screen opens at some frame rates only")
            elif min(ends) > 0 and spread("t_end") > FPS_T:
                checks.append(f"end screen time differs by {spread('t_end'):.2f} s")
            if spread("x2") > FPS_X:
                checks.append(f"x after 2 s differs by {spread('x2'):.2f}")
        else:
            if spread("rise") > FPS_RISE:
                checks.append(f"jump height differs by {spread('rise'):.2f}")
        if checks:
            out.append(F("fps_dependent", "warning", Anchor(script="RedCharacter"),
                         f"Scenario '{sc}' behaves differently at {sorted(r['fps'] for r in rows)} FPS: {'; '.join(checks)}.",
                         scenario=sc, rows=[{k: v for k, v in r.items() if k != 'k'} for r in rows]))
    return out


def dedupe(findings: list[Finding]) -> list[Finding]:
    """One finding per (detector, object, message); `evidence["count"]` says how many probes produced it."""
    seen: dict[tuple, Finding] = {}
    for f in findings:
        key = (f.detector, f.anchor.file, f.anchor.object, f.anchor.line, f.message)
        if key in seen:
            seen[key].evidence["count"] = seen[key].evidence.get("count", 1) + (f.evidence.get("count", 1) if "count" in f.evidence else 1)
        else:
            seen[key] = f
    return list(seen.values())


def all_findings(t: Trace) -> list[Finding]:
    out: list[Finding] = []
    for fn in (boot_findings, error_findings, phase_findings, step_invariants, motion_findings, terrain_findings,
               injection_findings, mover_findings, drift_findings, block_width_findings, surface_findings, same_seed_findings, restart_findings, fps_findings):
        out += fn(t)
    return dedupe(out)
