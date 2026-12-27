"""Fill the result table of docs/reports/bench-v9-30-compare/README.md from the runs of scripts/compare_versions.py.

    python scripts/compare_table.py D:\\out                       # folders D:\\out\\<version>\\<task>
    python scripts/compare_table.py D:\\out --folder v8-clean=v8c  # when a version's folder has another name

Results are added to results.json next to the table, so runs of two PCs can be put together: one PC runs all three versions of a task.
"Passes" is the grade of the hidden tests. Whether the fault is really repaired is read by hand and goes into judgement.json:
{"v7 b9-s1-01": "R"}, R = really repaired, S = repaired with a needless change, P = only passes the tests.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HERE = REPO / "docs" / "reports" / "bench-v9-30-compare"
BENCH = REPO / "tasks" / "bench-v9-30"
VERSIONS = ("v7", "v8-clean", "vf-hehe")
START, END = "<!-- table: written by scripts/compare_table.py -->", "<!-- end of table -->"
GROUPS = ("Một chỗ lỗi", "2-3 chỗ lỗi", "Thêm tính năng (báo riêng)", "10 lỗi trong một bài (báo riêng)")
WORDS = {"R": "sửa thật", "S": "sửa thật, thừa chỗ", "P": "chỉ qua test"}


def tasks() -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {name: [] for name in GROUPS}
    for file in sorted(BENCH.glob("*/*/tests/expected.json")):
        data = json.loads(file.read_text("utf-8"))
        place = {"single-1": 0, "multi-2-3": 1, "stress-10": 3}[data["suite"]]
        groups[GROUPS[2 if data["task_kind"] == "feature" else place]].append(data["task"])
    return groups


def read(folder: Path) -> dict[str, object] | None:
    for file in sorted(folder.rglob("trajectory_seed-0.json")):
        data = json.loads(file.read_text("utf-8"))
        if data.get("reward") is None:
            continue
        again = data.get("fresh_attempt") or {}
        given_up = (again.get("records") or [])[: int(again.get("second_attempts") or 0)]
        steps = sum(int(r.get("n_steps") or 0) for r in given_up) + int(data.get("n_steps") or 0)
        seconds = sum(float(r.get("elapsed_sec") or 0) for r in given_up) + float(data.get("elapsed_sec") or 0)
        return {"passes": data["reward"] == 1.0, "attempts": len(given_up) + 1, "steps": steps, "minutes": round(seconds / 60, 1)}
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("runs", type=Path, nargs="?")
    parser.add_argument("--folder", nargs="*", default=[], help="version=folder name")
    args = parser.parse_args()
    names = {name: name for name in VERSIONS} | dict(pair.split("=") for pair in args.folder)
    store = HERE / "results.json"
    results = json.loads(store.read_text("utf-8")) if store.is_file() else {}
    judged = json.loads((HERE / "judgement.json").read_text("utf-8"))
    groups = tasks()
    for task in [t for group in groups.values() for t in group] if args.runs else []:
        for version in VERSIONS:
            found = read(args.runs / names[version] / task)
            if found:
                results[f"{version} {task}"] = found
    store.write_text(json.dumps(results, indent=1, sort_keys=True) + "\n", "utf-8", newline="\n")

    lines = [START, "", "| Nhóm | Bài | " + " | ".join(VERSIONS) + " |", "|---|---|" + "---|" * len(VERSIONS)]
    for name, group in groups.items():
        for task in group:
            cells = []
            for version in VERSIONS:
                r = results.get(f"{version} {task}")
                word = WORDS.get(judged.get(f"{version} {task}", ""), "qua test" if r and r["passes"] else "trượt")
                cells.append(f"{word}, {r['steps']} bước, {r['minutes']} phút" if r else "")
            lines.append(f"| {name} | `{task}` | " + " | ".join(cells) + " |")
    lines += ["", "| Tổng | " + " | ".join(VERSIONS) + " |", "|---|" + "---|" * len(VERSIONS)]
    for name, group in groups.items():
        cells = []
        for version in VERSIONS:
            keys = [k for t in group if (k := f"{version} {t}") in results]
            real = f", sửa thật {sum(judged.get(k) in ('R', 'S') for k in keys)}" if any(k in judged for k in keys) else ""
            cells.append(f"qua {sum(bool(results[k]['passes']) for k in keys)}{real} / {len(keys)} đã chạy" if keys else "chưa chạy")
        lines.append(f"| {name}, {len(group)} bài | " + " | ".join(cells) + " |")
    page = HERE / "README.md"
    text = page.read_text("utf-8")
    page.write_text(text[: text.index(START)] + "\n".join([*lines, "", END]) + text[text.index(END) + len(END) :], "utf-8", newline="\n")
    print(f"{len(results)} results in {page}")


if __name__ == "__main__":
    main()
