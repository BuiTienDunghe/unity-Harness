"""What it takes to repair a C# compile error: the source line, and the call that is right.

Everything here is looked up (the compiler's message, the project's scripts, the C# types in
the running Editor); nothing is guessed. A lookup that finds nothing adds nothing.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable, Mapping
from typing import Any

# reflect(action, class_name, member_name) -> the `data` of MCP for Unity's unity_reflect.
Reflect = Callable[..., Mapping[str, Any]]

ERROR = re.compile(r"^(?P<file>Assets/[^(]+)\((?P<line>\d+),(?P<col>\d+)\): error (?P<code>CS\d+): (?P<text>.*)$")
MAX_ERRORS = 3
# Names that both System and UnityEngine define: written with their namespace.
_AMBIGUOUS = frozenset({"Object", "Random", "Debug"})


def explain(errors: list[str], scripts: Mapping[str, str], reflect: Reflect) -> str:
    """The errors (at most MAX_ERRORS), each with its line and what was looked up."""
    rows = []
    for error in errors[:MAX_ERRORS]:
        rows.append(f"- {error}")
        match = ERROR.match(error)
        if match is None:
            continue
        source = scripts.get(match["file"], "").split("\n")
        number = int(match["line"])
        if 0 < number <= len(source):
            rows.append(f"    line {number}: {source[number - 1].strip()[:200]}")
        try:
            help_text = _help(match["code"], match["text"], scripts, reflect, "\n".join(source))
        except Exception:  # noqa: BLE001 - a hint must never break the episode
            help_text = ""
        if help_text:
            rows.append(f"    {help_text}")
    if len(errors) > MAX_ERRORS:
        rows.append(f"... {len(errors) - MAX_ERRORS} more errors")
    return "\n".join(rows)


def _help(code: str, text: str, scripts: Mapping[str, str], reflect: Reflect, source: str) -> str:
    quoted = re.findall(r"'([^']+)'", text)
    if code == "CS0176" and quoted:
        owner, _, member = _split(quoted[0])
        name = f"UnityEngine.{owner}" if owner in _AMBIGUOUS else owner
        return f"`{member.split('(')[0]}` is a static member: `{name}.{member}`."
    if code == "CS0120" and quoted:
        owner, _, member = _split(quoted[0])
        return f"`{member}` is an instance member of `{owner}`, not a static one."
    if code == "CS0103" and quoted:
        return _declared(quoted[0], scripts)
    if code in ("CS1061", "CS0117") and len(quoted) > 1:
        return _members(quoted[0], quoted[1], reflect)
    if code in ("CS1501", "CS7036", "CS1503", "CS1502", "CS0411") and quoted:
        return _signatures(quoted[0], text, reflect)
    if code in ("CS1513", "CS1514", "CS1022"):
        opened, closed = _braces(source)
        if opened != closed:
            return f"The file has {opened} `{{` and {closed} `}}`."
    if code in ("CS0029", "CS0030", "CS0266") and len(quoted) > 1:
        if quoted[0].endswith(("Transform", "GameObject")) or quoted[1].endswith("GameObject"):
            return "`Component.gameObject` is of type GameObject; `GetComponent<T>()` returns a T."
    return ""


def _split(name: str) -> tuple[str, str, str]:
    head = re.match(r"[\w.]+?(?=\.\w+(?:<|\(|$))", name)
    owner = head.group(0) if head else ""
    return owner.rsplit(".", 1)[-1], ".", name[len(owner) + 1 :] if owner else name


def _declared(name: str, scripts: Mapping[str, str]) -> str:
    pattern = re.compile(rf"^\s*(?:\[[^\]]*\]\s*)*((?:\w+\s+)*?)([\w<>\[\].]+)\s+{re.escape(name)}\s*(?:[;={{(]|$)")
    found = []
    for rel, text in scripts.items():
        for number, line in enumerate(text.split("\n"), 1):
            match = pattern.match(line)
            if match and match.group(2) not in ("return", "new", "else", "case", "using"):
                access = next((w for w in ("public", "protected", "private") if w in match.group(1).split()), "private")
                found.append(f"{rel}:{number} ({access})")
                break
    if not found:
        return f"No script of the project declares `{name}`."
    return f"`{name}` is declared in {', '.join(found[:3])}, not in this class."


def _class_names(owner: str) -> list[str]:
    owner = re.sub(r"<.*>", "", owner)
    return [owner, f"UnityEngine.{owner}"] if "." not in owner else [owner]


def _members(owner: str, wanted: str, reflect: Reflect) -> str:
    for name in _class_names(owner):
        data = reflect(action="get_type", class_name=name)
        members = data.get("members") if data.get("found") else None
        if not isinstance(members, Mapping):
            continue
        names = {re.split(r"[ (<:]", str(m), maxsplit=1)[0] if isinstance(m, str) else str(m.get("name")) for group in members.values() for m in group or []}
        close = difflib.get_close_matches(wanted, sorted(n for n in names if n), n=5, cutoff=0.5)
        if close:
            return f"`{owner}` has no `{wanted}`. Its members with a similar name: {', '.join(close)}."
        return f"`{owner}` has no `{wanted}`, and no member with a similar name."
    return ""


def _signatures(name: str, text: str, reflect: Reflect) -> str:
    owner, _, member = _split(name)
    member = re.split(r"[<(]", member, maxsplit=1)[0]
    if not owner or not member:
        return ""
    for cls in _class_names(owner):
        data = reflect(action="get_member", class_name=cls, member_name=member)
        rows = data.get("overloads") if data.get("found") else None
        if rows:
            return f"`{owner}.{member}` can be called as: " + "; ".join(_overload(member, r) for r in rows[:4]) + "."
    return ""


def _overload(member: str, row: Any) -> str:
    if isinstance(row, str):
        return row
    signature = row.get("signature")
    if signature:
        return str(signature)
    parameters = ", ".join(
        p if isinstance(p, str) else f"{p.get('type', '?')} {p.get('name', '')}".strip() for p in row.get("parameters") or []
    )
    return f"{member}({parameters})"


def _braces(source: str) -> tuple[int, int]:
    from frognano.harness.leaf_unity.consistency import strip_comments

    plain = re.sub(r'"(?:[^"\\\n]|\\.)*"', '""', strip_comments(source))
    plain = re.sub(r"'(?:[^'\\\n]|\\.)'", "' '", plain)
    return plain.count("{"), plain.count("}")
