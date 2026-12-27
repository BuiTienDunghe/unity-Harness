"""The four tools of v8, and what a call by another name means.

Small models call tools they were trained with (`read_file`, `Bash("run_tests")`,
`grep -rn`). Such a call says clearly what it wants, so it is carried out instead of
answered with "unknown tool". The model is only ever shown the four.
"""

from __future__ import annotations

import bisect
import json
import re
from pathlib import Path
from typing import Any

from frognano.harness.leaf_unity.consistency import ProjectModel
from frognano.harness.leaf_unity.tools import _tool

READ, SEARCH, EDIT, RUN = "Read", "Search", "Edit", "run_tests"
MAX_HITS = 40
_ROOTS = ("Assets", "ProjectSettings")
_TEXT = frozenset(
    ".cs .prefab .unity .asset .anim .controller .overridecontroller .mat .json .txt .asmdef .physicsmaterial2d .shader".split()
)

TOOLS = [
    _tool(
        READ,
        "Read a text file. Returns numbered lines.",
        {
            "file_path": {"type": "string", "description": "Path to the file to read."},
            "offset": {"type": "integer", "description": "Optional 1-based starting line."},
            "limit": {"type": "integer", "description": "Optional maximum number of lines."},
        },
        ["file_path"],
    ),
    _tool(
        SEARCH,
        "Search the project, in any letter case. Finds the lines that contain a text or regular expression, with file and line number, and "
        "the files whose name contains it.",
        {
            "query": {"type": "string", "description": "Text, regular expression, or file name pattern such as *.prefab."},
            "path": {"type": "string", "description": "Optional file or folder to search in. Default: the whole project."},
        },
        ["query"],
    ),
    _tool(
        EDIT,
        "Replace an exact string in a text file. With an empty old_string, create a new file.",
        {
            "file_path": {"type": "string", "description": "Path to edit."},
            "old_string": {"type": "string", "description": "Exact text to replace."},
            "new_string": {"type": "string", "description": "Replacement text."},
            "replace_all": {"type": "boolean", "description": "Replace every occurrence instead of requiring one match."},
            "line": {"type": "integer", "description": "Optional line number of old_string, when the file has it several times."},
        },
        ["file_path", "old_string", "new_string"],
    ),
    _tool(RUN, "Run all visible tests on the project as it is now and get the result.", {}, []),
]

_NAMES = {
    READ: "read readfile openfile open view viewfile cat getfile",
    SEARCH: "search grep glob find findfile findfiles searchfiles searchcode listfiles listdir ls list",
    EDIT: "edit editfile strreplace replace replaceinfile strreplaceeditor applyedit update",
    "Write": "write writefile createfile create",
    RUN: "runtests runtest test tests runalltests",
    "Bash": "bash shell sh terminal execute exec run runcommand executecommand",
}
_BY_NAME = {alias: tool for tool, names in _NAMES.items() for alias in names.split()}
_KEYS = {
    "file_path": ("path", "file", "filename", "filepath", "filePath", "file_name", "absolute_path"),
    "old_string": ("old", "old_str", "oldString", "search", "find"),
    "new_string": ("new", "new_str", "newString", "replace", "replacement"),
    "content": ("text", "contents", "file_text"),
    "query": ("pattern", "regex", "search", "search_term", "text", "q", "name"),
    "path": ("directory", "dir", "folder", "file_path", "root"),
    "command": ("cmd", "script", "code"),
    "offset": ("start_line", "start", "line_start", "startLine"),
    "line": ("line_number", "lineNumber", "at_line", "start_line"),
}
_FIELDS = {
    READ: ("file_path", "offset"),
    SEARCH: ("query", "path"),
    EDIT: ("file_path", "old_string", "new_string", "line"),
    "Write": ("file_path", "content"),
    "Bash": ("command",),
    RUN: (),
}
_RUN_IN_SHELL = re.compile(r"(?:^|[;&|(]\s*|\s)run[_-](?:unity[_-])?tests?\b(?!\.)")
_GIT_CHANGES = re.compile(r"\bgit\s+(?:--\S+\s+)*(?:diff|status)\b")


def understand(name: str, arguments: Any) -> tuple[str, dict[str, Any]] | None:
    """The call that is meant: (tool, arguments), or None when it is not clear. Besides the four
    tools, "Write" and "Bash" run in the container, and "Changes" lists what was changed."""
    args = dict(arguments) if isinstance(arguments, dict) else {}
    tool = name if name in _FIELDS else _BY_NAME.get(re.sub(r"[^a-z]", "", str(name).lower()))
    if tool is None:
        return None
    for key in _FIELDS[tool]:
        if key not in args:
            other = next((k for k in _KEYS.get(key, ()) if k in args), None)
            if other is not None:
                args[key] = args.pop(other)
    if tool == "Bash":
        command = str(args.get("command") or "")
        if _RUN_IN_SHELL.search(command) and "grep" not in command:
            return RUN, {}
        if _GIT_CHANGES.search(command):
            return "Changes", {}
    if tool == READ and "limit" not in args and args.get("end_line") is not None:
        try:
            args["limit"] = max(1, int(args.pop("end_line")) - int(args.get("offset") or 1) + 1)
        except (TypeError, ValueError):
            pass
    if tool == RUN:
        return RUN, {}
    return tool, args


def unknown(name: str) -> str:
    return f"There is no tool {name!r}. The tools are Read, Search, Edit and run_tests."


def search(model: ProjectModel, arguments: dict[str, Any], repo_path: str) -> str:
    """Matching lines (with the object they belong to, in prefabs and scenes) and file names."""
    query = str(arguments.get("query") or "").strip()
    if not query:
        return "ValueError: query is required"
    base = str(arguments.get("path") or "").strip().replace("\\", "/")
    for lead in (repo_path.rstrip("/"), "."):
        if base == lead or base.startswith(f"{lead}/"):
            base = base[len(lead) :]
    base = base.strip("/")
    project = model.project
    start = (project / base).resolve() if base else project.resolve()
    if start != project.resolve() and project.resolve() not in start.parents:
        return f"FileNotFoundError: {base} is outside the project"
    if not start.exists():
        return f"FileNotFoundError: there is no {base} in the project"
    files = [start] if start.is_file() else _files(project, start)
    names = _name_matches(query, files, project)
    if re.search(r"^[\w*?./ -]*\*\.?\w*$", query) or "**" in query:
        return "\n".join(names[:200]) + (f"\n... {len(names) - 200} more files" if len(names) > 200 else "") if names else "No files matched."
    pattern = _pattern(query)
    exact = _pattern(query, 0)
    found: list[tuple[bool, str, int, str]] = []
    for file in files:
        if file.suffix.lower() not in _TEXT:
            continue
        rel = file.relative_to(project.resolve()).as_posix()
        text = model.text(rel)
        if not text:
            continue
        for number, line in _lines(text, pattern):
            found.append((not exact.search(line), rel, number, line))
    total = len(found)
    hits = []
    for _, rel, number, line in sorted(found, key=lambda f: f[0])[:MAX_HITS]:  # the query's own case first
        owner = _owner(model, rel, number)
        hits.append(f"{rel}:{number}: {line.strip()[:200]}" + (f"   ({owner})" if owner else ""))
    rows = []
    if names:
        shown = [n for n in names if not n.endswith(".meta")][:10]
        rows += ["Files with that name:", *shown] if shown else []
    if hits:
        rows += [f"Lines ({total}):" if rows else f"{total} matching line{'s' if total != 1 else ''}:", *hits]
        if total > len(hits):
            rows.append(f"... {total - len(hits)} more lines; search in one file or folder with `path`.")
    return "\n".join(rows) if rows else f"Nothing in {base or 'the project'} matches {query!r}."


def _files(project: Path, start: Path) -> list[Path]:
    roots = [project.resolve() / name for name in _ROOTS] if start == project.resolve() else [start]
    return sorted(p for root in roots if root.is_dir() for p in root.rglob("*") if p.is_file() and p.suffix != ".meta")


def _name_matches(query: str, files: list[Path], project: Path) -> list[str]:
    last = query.rstrip("/").rsplit("/", 1)[-1]
    if "*" in last or "?" in last:
        wanted = re.compile(re.escape(last).replace(r"\*", ".*").replace(r"\?", ".") + r"\Z", re.I)
        found = [f for f in files if wanted.match(f.name)]
    else:
        found = [f for f in files if len(last) > 2 and last.lower() in f.name.lower()]
    return [f.relative_to(project.resolve()).as_posix() for f in found]


def _pattern(query: str, flags: int = re.I) -> re.Pattern[str]:
    """Any case: a script says AttackCooldown where its prefab says attackCooldown."""
    query = query.replace(r"\|", "|")  # as grep writes it
    try:
        return re.compile(query, flags)
    except re.error:
        return re.compile(re.escape(query), flags)


def _lines(text: str, pattern: re.Pattern[str]) -> list[tuple[int, str]]:
    return [(number, line) for number, line in enumerate(text.split("\n"), 1) if pattern.search(line)]


def _owner(model: ProjectModel, rel: str, number: int) -> str:
    """'Spike Up', PolygonCollider2D: whose component a line of a prefab or scene is in."""
    if not rel.endswith((".prefab", ".unity")):
        return ""
    parsed = model._parsed(rel)
    if parsed is None:
        return ""
    starts = getattr(parsed, "_starts", None)
    if starts is None:
        starts = sorted(
            [(o.line, f"'{o.name}'") for o in parsed.objects]
            + [(c.line, f"'{o.name}', {c.type}") for o in parsed.objects for c in o.comps]
        )
        parsed._starts = starts  # type: ignore[attr-defined]
    at = bisect.bisect_right(starts, (number, "\uffff")) - 1
    return starts[at][1] if at >= 0 else ""


def cited(arguments: Any) -> str:
    return json.dumps(arguments, sort_keys=True, default=str)
