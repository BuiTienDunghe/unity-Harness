"""Fill the result tables of docs/reports/bench-v9-30-compare/README.md from the runs of scripts/compare_versions.py.

    python scripts/compare_table.py D:\\out                       # folders D:\\out\\<version>\\<task>
    python scripts/compare_table.py D:\\out --folder v8-clean=v8c  # when a version's folder has another name

Results are added to results.json next to the table, so runs of two PCs can be put together: one PC runs all three versions of a task.
"Passes" is the grade of the hidden tests. Whether the fault is really repaired is read by hand and goes into judgement.json:
{"v7 b9-s1-01": "R"}, R = really repaired, S = repaired with a needless change, P = only passes the tests.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import median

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

    def got(version: str, group: list[str]) -> dict[str, dict]:
        return {t: results[f"{version} {t}"] for t in group if f"{version} {t}" in results}

    def solved(version: str, task: str) -> bool:
        """Really repaired once the task has been read by hand, else whether the hidden tests pass."""
        mark = judged.get(f"{version} {task}")
        return mark in ("R", "S") if mark else bool(results[f"{version} {task}"]["passes"])

    head = lambda first: [f"| {first} | " + " | ".join(VERSIONS) + " |", "|---|" + "---|" * len(VERSIONS)]  # noqa: E731
    repair = groups[GROUPS[0]] + groups[GROUPS[1]]
    read_by_hand = sum(f"{v} {t}" in judged for v in VERSIONS for t in got(v, repair))
    lines = [START, "", "### 1. Tổng quan", "", *head("Nhóm")]
    for name, group in {f"**Số chính: {len(repair)} bài sửa lỗi**": repair, **{f"{n} ({len(g)} bài)": g for n, g in groups.items()}}.items():
        cells = []
        for version in VERSIONS:
            runs = got(version, group)
            hand = [t for t, r in runs.items() if f"{version} {t}" in judged or (not r["passes"] and any(f"{v} {x}" in judged for v in VERSIONS for x in group))]  # a failed task is not repaired
            real = f", sửa thật {sum(solved(version, t) for t in hand)}/{len(hand)}" if hand else ""
            cells.append(f"qua test {sum(bool(r['passes']) for r in runs.values())}/{len(runs)}{real}" if runs else "chưa chạy")
        lines.append(f"| {name} | " + " | ".join(cells) + " |")

    lines += ["", "### 2. Hơn thua từng cặp, trên 22 bài sửa lỗi", ""]
    lines += [f"Tính theo {'sửa thật (bài chưa đọc tay thì theo qua test)' if read_by_hand else 'qua test ẩn; sẽ đổi sang sửa thật sau khi đọc tay'}, chỉ trên bài cả hai bản đã chạy.", ""]
    lines += ["| Cặp | Bài chung | Chỉ bản đầu được | Chỉ bản sau được | p (kiểm định dấu) | Kết luận |", "|---|---|---|---|---|---|"]
    for one, two in (("v7", "v8-clean"), ("v7", "vf-hehe"), ("v8-clean", "vf-hehe")):
        both = [t for t in repair if t in got(one, repair) and t in got(two, repair)]
        first = sum(solved(one, t) and not solved(two, t) for t in both)
        second = sum(solved(two, t) and not solved(one, t) for t in both)
        n = first + second
        p = min(1.0, 2 * sum(math.comb(n, k) for k in range(max(first, second), n + 1)) / 2**n) if n else 1.0
        better = one if first > second else two
        word = "chưa chạy xong" if len(both) < len(repair) else f"{better} hơn" if abs(first - second) >= 6 and p < 0.05 else "ngang nhau"
        lines.append(f"| {one} và {two} | {len(both)}/{len(repair)} | {first} | {second} | {p:.2f} | {word} |")

    lines += ["", "### 3. Chi phí, trung vị trên các bài đã chạy đủ ba bản", "", *head("")]
    for part in (GROUPS[:3], GROUPS[3:]):  # the ten-fault tasks take far longer, so they stay apart
        every = [t for g in part for t in groups[g] if all(f"{v} {t}" in results for v in VERSIONS)]
        size = f"{len(every)} bài" + (", 10 lỗi một bài" if part == GROUPS[3:] else "")
        for key, word in (("minutes", "Phút model làm bài"), ("steps", "Số bước"), ("attempts", "Số lần thử")):
            cells = [f"{median(float(results[f'{v} {t}'][key]) for t in every):g}" if every else "" for v in VERSIONS]
            lines.append(f"| {word} ({size}) | " + " | ".join(cells) + " |")

    lines += ["", "### 4. Từng bài"]
    for name, group in groups.items():
        lines += ["", f"**{name}**", "", *head("Bài")]
        for task in group:
            cells = []
            for version in VERSIONS:
                r = results.get(f"{version} {task}")
                word = WORDS.get(judged.get(f"{version} {task}", ""), "qua test" if r and r["passes"] else "trượt")
                cells.append(f"{word} ({r['steps']} bước, {r['minutes']} phút)" if r else "")
            lines.append(f"| `{task}` | " + " | ".join(cells) + " |")
    page = HERE / "README.md"
    text = page.read_text("utf-8")
    page.write_text(text[: text.index(START)] + "\n".join([*lines, "", END]) + text[text.index(END) + len(END) :], "utf-8", newline="\n")
    print(f"{len(results)} results in {page}")


if __name__ == "__main__":
    main()
