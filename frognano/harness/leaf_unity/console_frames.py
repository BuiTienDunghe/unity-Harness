"""unity.console_frames (v7): where the game's own exceptions happened, and what is null there.

Unity logs an exception of the game (not of a test) to the console with a stack trace. Until v7
the harness showed only its first line ("NullReferenceException: Object reference not set ..."),
once per time it was logged, so ten slots could hold one message ten times and none said where.
With the flag on:

* read_console groups equal entries and adds the innermost frame in the project's code and the
  source line there;
* a failing run of a whole test mode is followed by the exceptions that the failing tests
  themselves report (their place is in a failure's message or stack). An exception that no
  failing test reports is left out: a game can log one on every start, faulty or not, and the
  first live runs (2026-12-23) showed a 4B model following such a line away from the fault;
* for a null-reference line, the expressions that can be null there are named, with the place
  each is set and, when that place cannot run or the reference is empty, the fact from the
  scenes and prefabs: the component is disabled, sits on an inactive object, or a serialized
  field is {fileID: 0};
* a class that keeps itself in a static field (`instance = this`) and whose component is
  disabled or on an inactive object is named under a failing run, exception or not.

Nothing here knows a game: it reads stack frames, source lines and Unity's YAML, and it states
only what those files say. Off by default.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from frognano.harness.leaf_unity.consistency import project_frame

MAX_SITES = 5
MAX_STATES = 4
MAX_INSTANCES = 3
_CHAIN = re.compile(r"[A-Za-z_]\w*(?:\s*\.\s*[A-Za-z_]\w*)+")
_NULL = "NullReferenceException"
_ASSET_SUFFIXES = (".unity", ".prefab")
_DOC = re.compile(r"^--- !u!(\d+) &(-?\d+)", re.M)
_METHOD = re.compile(
    r"^\s*(?:(?:public|private|protected|internal|static|virtual|override|sealed|async|new|abstract|extern|unsafe)\s+)*"
    r"[\w<>\[\],\.\s]+?\s+(\w+)\s*\([^;{}]*\)\s*\{?\s*$"
)
_NOT_METHODS = {"if", "for", "foreach", "while", "switch", "using", "lock", "catch", "return", "new", "else"}
_NOT_TYPES = {"return", "new", "else", "case", "throw", "yield", "await", "in", "is", "as", "var"}
LIFECYCLE = (
    "Nothing runs on an inactive object, not even Awake; on a disabled component Awake runs "
    "but Start, Update and OnEnable do not."
)
NOT_REPORTED = "[no failing test reports this one]"


def _first_line(text: str) -> str:
    return (str(text or "").strip().splitlines() or [""])[0].strip()


def sites(data: Any, noise: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """Console entries (read_console, format json, with stack traces) grouped by message and
    place, in first-seen order: {"message", "method", "path", "line", "count"}. Entries without
    a frame in the project's code keep path None."""
    grouped: dict[tuple[str, str | None, int | None], dict[str, Any]] = {}
    for entry in data or []:
        if isinstance(entry, dict):
            message = str(entry.get("message") or "")
            stack = str(entry.get("stackTrace") or "")
        else:
            message, stack = str(entry), ""
        if any(word in message for word in noise):
            continue
        frame = project_frame(stack) or project_frame(message)
        head = _first_line(message)[:200]
        key = (head, frame[1] if frame else None, frame[2] if frame else None)
        row = grouped.setdefault(
            key,
            {
                "message": head,
                "method": frame[0] if frame else None,
                "path": frame[1] if frame else None,
                "line": frame[2] if frame else None,
                "count": 0,
            },
        )
        row["count"] += 1
    return list(grouped.values())


def reported(row: dict[str, Any], failures: str) -> bool:
    """Whether a failing test's message or stack names the place of this console entry."""
    if not row.get("path") or not row.get("line"):
        return False
    return bool(re.search(rf"{re.escape(Path(row['path']).name)}\s*[:(]\s*(?:line\s+)?{row['line']}\b", failures or ""))


def source_line(workspace: Path, path: str | None, line: int | None) -> str:
    if not path or not line:
        return ""
    try:
        rows = (Path(workspace) / path).read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return ""
    return " ".join(rows[line - 1].split())[:160] if 0 < line <= len(rows) else ""


def render_entry(row: dict[str, Any], workspace: Path | None) -> str:
    text = row["message"]
    if row.get("path"):
        text += f" (at {row['method']}, {row['path']}:{row['line']})"
        code = source_line(workspace, row["path"], row["line"]) if workspace else ""
        if code:
            text += f"\n    {row['line']}: {code}"
    if row["count"] > 1:
        text += f"  [logged {row['count']} times]"
    return text


class Project:
    """The project's scripts, scenes and prefabs, each read once for one answer."""

    def __init__(self, workspace: Path) -> None:
        self.workspace = Path(workspace)
        self._scripts: dict[str, str] | None = None
        self._assets: dict[str, str] | None = None

    def scripts(self) -> dict[str, str]:
        if self._scripts is None:
            root = self.workspace / "Assets"
            self._scripts = {}
            for path in sorted(root.rglob("*.cs")):
                if "Tests" in path.relative_to(root).parts:
                    continue
                try:
                    self._scripts[path.relative_to(self.workspace).as_posix()] = path.read_text(
                        encoding="utf-8-sig", errors="replace"
                    )
                except OSError:
                    continue
        return self._scripts

    def assets(self) -> dict[str, str]:
        if self._assets is None:
            root = self.workspace / "Assets"
            self._assets = {}
            for path in sorted(p for p in root.rglob("*") if p.suffix in _ASSET_SUFFIXES):
                try:
                    self._assets[path.relative_to(self.workspace).as_posix()] = path.read_text(
                        encoding="utf-8", errors="replace"
                    )
                except OSError:
                    continue
        return self._assets

    def declaring(self, name: str) -> list[str]:
        """Scripts that declare class or struct `name`."""
        mark = re.compile(rf"\b(?:class|struct)\s+{re.escape(name)}\b")
        return [rel for rel, text in self.scripts().items() if mark.search(text)]

    def deriving(self, name: str) -> list[str]:
        """Scripts that declare a class with `name` among its base types."""
        mark = re.compile(rf"\bclass\s+\w+\s*:\s*[^{{]*\b{re.escape(name)}\b")
        return [rel for rel, text in self.scripts().items() if mark.search(text)]

    def guid(self, script: str) -> str | None:
        try:
            meta = (self.workspace / (script + ".meta")).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        found = re.search(r"^guid:\s*([0-9a-f]{32})", meta, re.M)
        return found.group(1) if found else None

    def components(self, script: str) -> list[dict[str, Any]] | None:
        """Every component with this script in the scenes and prefabs: {"asset", "object",
        "enabled", "active", "body"}; None when the script has no guid."""
        guid = self.guid(script)
        if guid is None:
            return None
        out: list[dict[str, Any]] = []
        for rel, text in self.assets().items():
            if guid not in text:
                continue
            marks = list(_DOC.finditer(text))
            docs = {
                m.group(2): (m.group(1), text[m.start() : marks[i + 1].start() if i + 1 < len(marks) else len(text)])
                for i, m in enumerate(marks)
            }
            for kind, body in docs.values():
                if kind != "114" or f"guid: {guid}" not in body:
                    continue
                owner = re.search(r"m_GameObject:\s*\{fileID:\s*(-?\d+)", body)
                holder = docs.get(owner.group(1)) if owner else None
                label, active = "?", True
                if holder:
                    named = re.search(r"^\s*m_Name:\s*(.*)$", holder[1], re.M)
                    label = (named.group(1).strip() if named else "?") or "?"
                    active = not re.search(r"^\s*m_IsActive:\s*0\s*$", holder[1], re.M)
                out.append(
                    {
                        "asset": rel,
                        "object": label,
                        "enabled": not re.search(r"^\s*m_Enabled:\s*0\s*$", body, re.M),
                        "active": active,
                        "body": body,
                    }
                )
        return out


def _method_of(rows: list[str], number: int) -> str | None:
    """Name of the method whose body holds line `number` (1-based); None for a line at class
    level, such as a field with an initial value."""
    depth = 0
    for index in range(number - 2, -1, -1):
        code = rows[index].split("//", 1)[0]
        depth += code.count("}") - code.count("{")
        if depth < 0:  # this line opens a block that is still open at `number`
            for back in (index, index - 1):
                if back < 0:
                    continue
                found = _METHOD.match(rows[back].split("//", 1)[0])
                if found and found.group(1) not in _NOT_METHODS:
                    return found.group(1)
            if re.search(r"\b(?:class|struct|namespace)\b", code) or (
                index and re.search(r"\b(?:class|struct|namespace)\b", rows[index - 1])
            ):
                return None
            depth = 0  # an inner block (if, for, get ...): keep going outwards
    return None


def _assignment(text: str, member: str) -> tuple[int, str | None] | None:
    """(line, method) of the first assignment to `member` inside a method; (line, None) when it
    only gets a value where it is declared; None when it is never assigned."""
    rows = text.splitlines()
    assigns = re.compile(rf"(?:(?<![\w.])|\bthis\s*\.\s*){re.escape(member)}\s*=(?![=>])")
    declared: tuple[int, str | None] | None = None
    for number, row in enumerate(rows, 1):
        code = row.split("//", 1)[0]
        if not assigns.search(code) or re.search(r"=\s*null\s*;", code):
            continue
        method = _method_of(rows, number)
        if method is not None:
            return number, method
        declared = declared or (number, None)
    return declared


def where_member_set(project: Project, owner: str, member: str) -> dict[str, Any] | None:
    """Where `member` of class `owner` gets its value: {"path", "line", "method", "script"},
    looking in the class and then in the classes derived from it. For a property that returns a
    field, the field's assignment. None when owner is not a class of the project or nothing
    assigns the member; method None when it only gets a value where it is declared."""
    homes = project.declaring(owner)
    if not homes:
        return None
    backing = re.compile(rf"\b{re.escape(member)}\b[^;=(]*\{{[^}}]*\bget\b[^}}]*\breturn\s+(\w+)\s*;")
    for rel in [*homes, *project.deriving(owner)]:
        text = project.scripts()[rel]
        names = [member]
        found = backing.search(" ".join(text.splitlines()))
        if found:
            names.insert(0, found.group(1))
        for name in names:
            place = _assignment(text, name)
            if place is not None:
                return {"path": rel, "line": place[0], "method": place[1], "script": rel}
    return None


def where_set(workspace: Path, chain: str) -> tuple[str, int, str] | None:
    """For `Type.Member`: (path, line, path of the script) of the first assignment to Member;
    None when Type is not a class of the project."""
    owner, member = chain.split(".")[:2]
    place = where_member_set(Project(workspace), owner, member)
    return (place["path"], place["line"], place["script"]) if place else None


def _states(project: Project, script: str) -> list[str]:
    """One sentence per component of this script that is disabled or on an inactive object."""
    name = Path(script).stem
    out = []
    for item in project.components(script) or []:
        if not item["active"]:
            out.append(
                f"{item['asset']}: the {name} component is on GameObject '{item['object']}', which is inactive (m_IsActive: 0)"
            )
        elif not item["enabled"]:
            out.append(f"{item['asset']}: the {name} component on GameObject '{item['object']}' is disabled (m_Enabled: 0)")
    return out[:MAX_STATES]


def component_states(workspace: Path, script: str) -> list[str] | None:
    """How the script is used in the scenes and prefabs: one sentence per component that is
    disabled or sits on an inactive object, or one sentence when no scene or prefab has it;
    [] when every component found is enabled on an active object; None when it cannot be told."""
    project = Project(workspace)
    found = project.components(script)
    if found is None:
        return None
    if not found:
        return [f"no scene or prefab has a {Path(script).stem} component"]
    return _states(project, script)


def _field_type(text: str, name: str) -> str | None:
    """Declared type of field or property `name` in this script; None when it is not declared."""
    declares = re.compile(
        rf"(?m)^\s*(?:\[[^\]]*\]\s*)*(?:(?:public|private|protected|internal|static|readonly|virtual|override|new)\s+)*"
        rf"([A-Za-z_][\w.]*)(?:<[^;=(){{}}]*>)?(?:\[\])?\s+{re.escape(name)}\s*(?:;|=(?![=>])|\{{)"
    )
    for found in declares.finditer(text):
        if found.group(1) not in _NOT_TYPES:
            return found.group(1).split(".")[-1]
    return None


def _unassigned(project: Project, script: str, field: str) -> list[str]:
    """Components of this script whose serialized field is {fileID: 0}."""
    name = Path(script).stem
    out = []
    empty = re.compile(rf"^\s*{re.escape(field)}:\s*\{{fileID:\s*0\}}\s*$", re.M)
    for item in project.components(script) or []:
        if empty.search(item["body"]):
            out.append(
                f"{item['asset']}: the field {field} of the {name} component on GameObject '{item['object']}' is not assigned ({{fileID: 0}})"
            )
    return out[:MAX_STATES]


def null_candidates(project: Project, path: str, code: str) -> list[dict[str, Any]]:
    """The expressions on this source line that are dereferenced and can be resolved in the
    project: {"expr", "set" (where it gets its value, or None), "facts" (what the scenes and
    prefabs say against it)}. `path` is the script that holds the line."""
    text = project.scripts().get(path, "")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(expr: str, place: dict[str, Any] | None, facts: list[str]) -> None:
        if expr not in seen:
            seen.add(expr)
            out.append({"expr": expr, "set": place, "facts": facts})

    for match in _CHAIN.finditer(code or ""):
        parts = [part.strip() for part in match.group(0).split(".")]
        if parts[0] in ("this", "base"):
            parts = parts[1:]
        if len(parts) < 2:
            continue
        head = parts[0]
        if project.declaring(head):  # a static member of a class of the project
            owner = head
        else:
            owner = _field_type(text, head)
            if owner is None:
                continue
            facts = _unassigned(project, path, head)
            if facts or project.declaring(owner):
                add(head, None, facts)
            if not project.declaring(owner):
                continue
        if len(parts) < 3:  # `Owner.Member` with nothing read from the member
            continue
        place = where_member_set(project, owner, parts[1])
        if place is None or place["method"] is None:  # never assigned, or has its value from the start
            continue
        add(f"{head}.{parts[1]}", place, _states(project, place["script"]))
    return out


def null_lines(project: Project, row: dict[str, Any], facts_only: bool = False) -> list[str]:
    """What can be null on the line of this null-reference entry, as sentences; [] when nothing
    on the line resolves in the project (or, with facts_only, when the files say nothing against
    any of it)."""
    if _NULL not in row.get("message", "") or not row.get("path"):
        return []
    code = source_line(project.workspace, row["path"], row["line"])
    found = null_candidates(project, row["path"], code) if code else []
    if not any(item["facts"] or item["set"] for item in found):
        return []
    if facts_only and not any(item["facts"] for item in found):
        return []
    out = ["On this line the null value can be " + " or ".join(f"`{item['expr']}`" for item in found) + "."]
    lifecycle = False
    for item in found:
        place = item["set"]
        if place is not None:
            owner = Path(place["script"]).stem
            out.append(f"`{item['expr']}` gets its value in {owner}.{place['method']} ({place['path']}:{place['line']}).")
        for fact in item["facts"]:
            out.append(f"In the project: {fact}.")
            lifecycle = lifecycle or "not assigned" not in fact
    if lifecycle:
        out.append(LIFECYCLE)
    return out


def static_instances(project: Project) -> list[str]:
    """Classes that keep themselves in a static field (`field = this`) and whose component is
    disabled or on an inactive object: one sentence each."""
    out: list[str] = []
    for rel, text in project.scripts().items():
        name = Path(rel).stem
        field = re.search(rf"\bstatic\s+{re.escape(name)}\s+(\w+)\s*[;=]", text)
        if not field:
            continue
        rows = text.splitlines()
        keeps = re.compile(rf"(?<![\w.]){re.escape(field.group(1))}\s*=\s*this\s*;")
        line = next((n for n, row in enumerate(rows, 1) if keeps.search(row.split("//", 1)[0])), None)
        if line is None:
            continue
        states = _states(project, rel)
        if states:
            out.append(
                f"{name} keeps itself in a static field for other scripts to use (`{field.group(1)} = this`, {rel}:{line}), "
                f"but {'; '.join(states)}."
            )
        if len(out) >= MAX_INSTANCES:
            break
    return out


def null_note(rows: list[dict[str, Any]], workspace: Path) -> str:
    """For read_console: what the scenes and prefabs say against the null-reference lines shown;
    "" when they say nothing."""
    project = Project(workspace)
    out: list[str] = []
    for row in rows:
        lines = null_lines(project, row, facts_only=True)
        if lines:
            out.append(f"{row['path']}:{row['line']}: " + " ".join(lines))
        if len(out) >= 2:
            break
    return "\n".join(out)


def run_section(
    data: Any, workspace: Path, noise: tuple[str, ...] = (), failures: str = ""
) -> tuple[str, dict[str, Any]]:
    """The section under a failing test run: the game's own exceptions that the failing tests
    report, what can be null on their lines, and the static instances that cannot run."""
    every = [row for row in sites(data, noise) if row.get("path")]
    rows = [row for row in every if reported(row, failures)]
    record: dict[str, Any] = {
        "sites": len(every),
        "reported": len(rows),
        "shared": False,
        "facts": False,
        "instances": 0,
    }
    project = Project(workspace)
    out: list[str] = []
    if rows:
        rows.sort(key=lambda row: -row["count"])
        out.append("Exceptions the game itself logged during the failing tests (innermost project line first):")
        for row in rows[:MAX_SITES]:
            out.append("- " + render_entry(row, workspace))
            try:
                lines = null_lines(project, row)
            except Exception:  # noqa: BLE001 - a hint must never break the episode
                lines = []
            if lines:
                record["shared"] = True
                record["facts"] = record["facts"] or any(line.startswith("In the project") for line in lines)
                out += ["    " + line for line in lines]
        if len(rows) > MAX_SITES:
            out.append(f"- ... and {len(rows) - MAX_SITES} more place(s)")
    try:
        instances = static_instances(project)
    except Exception:  # noqa: BLE001
        instances = []
    if instances:
        record["instances"] = len(instances)
        out.append("A component that other scripts reach through a static field cannot run as the project is saved:")
        out += ["- " + line for line in instances]
        out.append(LIFECYCLE)
    return "\n".join(out), record
