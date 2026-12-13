"""Zero-dependency SVG chart generator for NLP course report & slides.

Reads the JSON output of `scripts/eval_nlp_offline.py` and writes clean vector
SVG figures ready to embed in Markdown, Word, PowerPoint, or LaTeX:
  1. fig1_context_growth.svg    - Context chars across turns (Base vs Mask vs Mask+Prune)
  2. fig2_token_breakdown.svg   - Prompt composition (Reasoning / Action / Observation / System)
  3. fig3_window_tradeoff.svg   - Prompt Reduction (%) vs Edit-Read Coverage (%) across W=2,4,6

Usage:
    python scripts/plot_nlp_report.py --input docs/reports/nlp-offline-eval.json --out-dir docs/reports/figures
"""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
from typing import Any


def _svg_wrap(width: int, height: int, body: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" style="font-family:Segoe UI,Arial,sans-serif;background:#ffffff">\n'
        f"{body}\n</svg>\n"
    )


def render_context_growth(curves: dict[str, list[int]], title: str) -> str:
    W, H = 760, 400
    pad_l, pad_r, pad_t, pad_b = 75, 25, 55, 75
    plot_w = W - pad_l - pad_r
    plot_h = H - pad_t - pad_b

    selected = [
        ("Base (no management)", "#d62728"),
        ("Mask Only (W=4)", "#ff7f0e"),
        ("Mask + Prune (W=4)", "#1f77b4"),
    ]
    series = [(lbl, col, curves[lbl]) for lbl, col in selected if lbl in curves and curves[lbl]]
    max_x = max((len(vals) for _, _, vals in series), default=1)
    max_y = max((max(vals) for _, _, vals in series), default=1)
    max_y = max(max_y, 1)

    parts = [
        f'<text x="{W//2}" y="28" text-anchor="middle" font-size="16" font-weight="bold" fill="#111">'
        f"{html.escape(title)}</text>"
    ]

    # Grid + Y ticks
    for i in range(5):
        frac = i / 4
        y = pad_t + plot_h * (1 - frac)
        val = int(max_y * frac)
        parts.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{W-pad_r}" y2="{y:.1f}" stroke="#e5e7eb" stroke-width="1"/>')
        parts.append(f'<text x="{pad_l-8}" y="{y+4:.1f}" text-anchor="end" font-size="11" fill="#4b5563">{val:,}</text>')

    # Axes
    parts.append(f'<line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{H-pad_b}" stroke="#374151" stroke-width="1.5"/>')
    parts.append(f'<line x1="{pad_l}" y1="{H-pad_b}" x2="{W-pad_r}" y2="{H-pad_b}" stroke="#374151" stroke-width="1.5"/>')
    parts.append(f'<text x="{pad_l + plot_w//2}" y="{H-38}" text-anchor="middle" font-size="12" fill="#374151">Agent Turn (1 .. {max_x})</text>')
    parts.append(
        f'<text x="18" y="{pad_t + plot_h//2}" text-anchor="middle" font-size="12" fill="#374151" '
        f'transform="rotate(-90 18 {pad_t + plot_h//2})">Prompt Context Size (chars)</text>'
    )

    # Polylines
    for lbl, col, vals in series:
        pts = []
        for idx, v in enumerate(vals):
            x = pad_l + (idx / max(1, max_x - 1)) * plot_w
            y = pad_t + plot_h * (1 - v / max_y)
            pts.append(f"{x:.1f},{y:.1f}")
        parts.append(f'<polyline fill="none" stroke="{col}" stroke-width="2.5" points="{" ".join(pts)}"/>')

    # Legend
    lx = pad_l
    for lbl, col, _ in series:
        parts.append(f'<rect x="{lx}" y="{H-20}" width="14" height="10" fill="{col}" rx="2"/>')
        parts.append(f'<text x="{lx+20}" y="{H-11}" font-size="11" fill="#111">{html.escape(lbl)}</text>')
        lx += 210

    return _svg_wrap(W, H, "\n".join(parts))


def render_token_breakdown(comp: dict[str, dict[str, int]]) -> str:
    W, H = 760, 260
    pad_l, pad_r, pad_t = 160, 30, 60
    bar_w = W - pad_l - pad_r
    rows = [("Base (Raw)", comp.get("base", {})), ("Managed (W=4 + Prune)", comp.get("managed_w4", {}))]
    cats = [
        ("observation", "Observation (Tool Output)", "#ef4444"),
        ("reasoning", "Reasoning (<think>)", "#f59e0b"),
        ("action_tool", "Action / Tool Calls", "#3b82f6"),
        ("system_user", "System + Prompt", "#10b981"),
    ]
    max_total = max((sum(d.values()) for _, d in rows), default=1) or 1

    parts = [
        f'<text x="{W//2}" y="28" text-anchor="middle" font-size="16" font-weight="bold" fill="#111">'
        "Prompt Character Composition: Base vs Context Management (Final Turn)</text>"
    ]
    for r_idx, (label, d) in enumerate(rows):
        y = pad_t + r_idx * 68
        total = sum(d.values())
        parts.append(f'<text x="{pad_l-10}" y="{y+24}" text-anchor="end" font-size="12" font-weight="bold" fill="#111">{html.escape(label)}</text>')
        cx = float(pad_l)
        for key, _, col in cats:
            val = d.get(key, 0)
            seg_w = (val / max_total) * bar_w
            if seg_w > 0.5:
                parts.append(f'<rect x="{cx:.1f}" y="{y}" width="{seg_w:.1f}" height="36" fill="{col}"/>')
                cx += seg_w
        parts.append(f'<text x="{cx+8:.1f}" y="{y+23}" font-size="11" fill="#374151">{total:,} chars</text>')

    lx = 40
    for _, cname, col in cats:
        parts.append(f'<rect x="{lx}" y="{H-30}" width="12" height="12" fill="{col}" rx="2"/>')
        parts.append(f'<text x="{lx+17}" y="{H-20}" font-size="11" fill="#111">{html.escape(cname)}</text>')
        lx += 180

    return _svg_wrap(W, H, "\n".join(parts))


def render_window_tradeoff(sweep: list[dict[str, Any]]) -> str:
    W, H = 700, 320
    pad_l, pad_r, pad_t, pad_b = 70, 30, 55, 70
    plot_w = W - pad_l - pad_r
    plot_h = H - pad_t - pad_b
    rows = [r for r in sweep if r.get("window") is not None and "Prune" in r.get("config", "")]
    if not rows:
        rows = sweep

    parts = [
        f'<text x="{W//2}" y="28" text-anchor="middle" font-size="16" font-weight="bold" fill="#111">'
        "Window Size Trade-off: Prompt Reduction (%) vs Edit-Read Coverage (%)</text>"
    ]
    for i in range(6):
        pct = i * 20
        y = pad_t + plot_h * (1 - pct / 100)
        parts.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{W-pad_r}" y2="{y:.1f}" stroke="#e5e7eb"/>')
        parts.append(f'<text x="{pad_l-8}" y="{y+4:.1f}" text-anchor="end" font-size="11" fill="#4b5563">{pct}%</text>')

    group_w = plot_w / max(1, len(rows))
    for i, r in enumerate(rows):
        gx = pad_l + i * group_w + group_w * 0.2
        bw = group_w * 0.25
        for j, (key, col) in enumerate([("reduction_pct", "#2563eb"), ("edit_read_coverage_pct", "#16a34a")]):
            val = float(r.get(key, 0.0))
            bh = (val / 100.0) * plot_h
            bx = gx + j * (bw + 8)
            by = pad_t + plot_h - bh
            parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="{col}" rx="3"/>')
            parts.append(f'<text x="{bx+bw/2:.1f}" y="{by-5:.1f}" text-anchor="middle" font-size="11" fill="#111">{val:.1f}%</text>')
        lbl = f"W={r['window']}" if r.get("window") else r["config"]
        parts.append(f'<text x="{gx+bw+4:.1f}" y="{H-pad_b+18}" text-anchor="middle" font-size="12" fill="#111">{html.escape(lbl)}</text>')

    parts.append(f'<rect x="{pad_l}" y="{H-24}" width="12" height="12" fill="#2563eb" rx="2"/>')
    parts.append(f'<text x="{pad_l+18}" y="{H-14}" font-size="11" fill="#111">Prompt Char Reduction (%)</text>')
    parts.append(f'<rect x="{pad_l+210}" y="{H-24}" width="12" height="12" fill="#16a34a" rx="2"/>')
    parts.append(f'<text x="{pad_l+228}" y="{H-14}" font-size="11" fill="#111">Edit-Read Dependency Coverage (%)</text>')
    return _svg_wrap(W, H, "\n".join(parts))


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate SVG NLP report figures")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=Path("docs/reports/figures"))
    args = parser.parse_args()

    data = json.loads(args.input.read_text(encoding="utf-8"))
    args.out_dir.mkdir(parents=True, exist_ok=True)

    f1 = args.out_dir / "fig1_context_growth.svg"
    f1.write_text(
        render_context_growth(
            data["context_growth_curves"],
            f"Multi-Turn Context Growth ({data.get('longest_episode', 'episode')})",
        ),
        encoding="utf-8",
    )
    f2 = args.out_dir / "fig2_token_breakdown.svg"
    f2.write_text(render_token_breakdown(data["composition_longest"]), encoding="utf-8")
    f3 = args.out_dir / "fig3_window_tradeoff.svg"
    f3.write_text(render_window_tradeoff(data["context_sweep"]), encoding="utf-8")

    print("Generated SVG figures:")
    for p in (f1, f2, f3):
        print(" -", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
