"""Light C# reader: comment/string blanking, #if evaluation, classes, methods, fields.

Not a full parser. It is enough for Unity-shaped code: it finds classes and their members at
brace depth 1, with line numbers, on text where comments (and optionally strings) are blanked
out so positions and lines stay aligned with the source.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field

DEFAULT_DEFINES = frozenset({
    "UNITY_2022_3_OR_NEWER", "UNITY_2022_3", "UNITY_2022", "UNITY_2021_OR_NEWER", "UNITY_2020_OR_NEWER",
    "UNITY_2019_OR_NEWER", "UNITY_2018_OR_NEWER", "UNITY_5_3_OR_NEWER", "UNITY_5_OR_NEWER",
    "UNITY_STANDALONE", "UNITY_STANDALONE_WIN", "UNITY_EDITOR", "UNITY_EDITOR_WIN", "ENABLE_MONO",
    "NET_STANDARD_2_1", "NET_STANDARD",
})
PLAYER_DEFINES = DEFAULT_DEFINES - {"UNITY_EDITOR", "UNITY_EDITOR_WIN"}


def blank(src: str, keep_strings: bool = False) -> str:
    """Replace comments (and string/char literal contents unless keep_strings) by spaces."""
    out = list(src)
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        nx = src[i + 1] if i + 1 < n else ""
        if c == "/" and nx == "/":
            j = src.find("\n", i)
            j = n if j < 0 else j
            for k in range(i, j):
                out[k] = " "
            i = j
        elif c == "/" and nx == "*":
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                if src[k] != "\n":
                    out[k] = " "
            i = j
        elif c == '"' or (c in "@$" and nx in '"@$' and src[i:i + 3].replace("@", "").replace("$", "").startswith('"')):
            # string literal: find the opening quote, verbatim if @ present
            j = i
            verbatim = False
            while src[j] != '"':
                if src[j] == "@":
                    verbatim = True
                j += 1
            k = j + 1
            while k < n:
                if verbatim:
                    if src[k] == '"':
                        if k + 1 < n and src[k + 1] == '"':
                            k += 2
                            continue
                        break
                else:
                    if src[k] == "\\":
                        k += 2
                        continue
                    if src[k] == '"' or src[k] == "\n":
                        break
                k += 1
            if not keep_strings:
                for m in range(j + 1, min(k, n)):
                    if src[m] != "\n":
                        out[m] = " "
            i = k + 1
        elif c == "'":
            k = i + 1
            while k < n and src[k] != "'" and src[k] != "\n":
                k += 2 if src[k] == "\\" else 1
            if not keep_strings:
                for m in range(i + 1, min(k, n)):
                    out[m] = " "
            i = k + 1
        else:
            i += 1
    return "".join(out)


_TOK = re.compile(r"!|&&|\|\||\(|\)|[A-Za-z_]\w*")


def _eval_cond(expr: str, defines: frozenset[str]) -> bool:
    toks = _TOK.findall(expr)
    pos = 0

    def parse_or() -> bool:
        nonlocal pos
        v = parse_and()
        while pos < len(toks) and toks[pos] == "||":
            pos += 1
            r = parse_and()
            v = v or r
        return v

    def parse_and() -> bool:
        nonlocal pos
        v = parse_not()
        while pos < len(toks) and toks[pos] == "&&":
            pos += 1
            r = parse_not()
            v = v and r
        return v

    def parse_not() -> bool:
        nonlocal pos
        if pos < len(toks) and toks[pos] == "!":
            pos += 1
            return not parse_not()
        if pos < len(toks) and toks[pos] == "(":
            pos += 1
            v = parse_or()
            pos += 1
            return v
        t = toks[pos] if pos < len(toks) else "false"
        pos += 1
        return True if t == "true" else False if t == "false" else t in defines

    try:
        return parse_or()
    except IndexError:
        return False


_DIRECTIVE = re.compile(r"^[ \t]*#[ \t]*(if|elif|else|endif|define|undef|region|endregion|pragma|nullable|warning|error|line)\b(.*)$")


def active_lines(src: str, defines: frozenset[str]) -> list[bool]:
    """For each line, whether it is compiled under `defines` (directive lines count as inactive)."""
    lines = src.split("\n")
    state: list[tuple[bool, bool, bool]] = []   # (parent_active, branch_taken, current_active)
    active = []
    for ln in lines:
        m = _DIRECTIVE.match(ln)
        cur = state[-1][2] if state else True
        if m:
            kind, rest = m.group(1), m.group(2).split("//")[0]
            if kind == "if":
                v = _eval_cond(rest, defines)
                state.append((cur, v, cur and v))
            elif kind == "elif" and state:
                par, taken, _ = state[-1]
                v = (not taken) and _eval_cond(rest, defines)
                state[-1] = (par, taken or v, par and v)
            elif kind == "else" and state:
                par, taken, _ = state[-1]
                state[-1] = (par, True, par and not taken)
            elif kind == "endif" and state:
                state.pop()
            active.append(False)
        else:
            active.append(cur)
    return active


def inactive_regions(src: str, defines: frozenset[str]) -> list[tuple[int, int]]:
    """1-based inclusive (first, last) line ranges of non-directive lines that are not compiled."""
    act = active_lines(src, defines)
    lines = src.split("\n")
    out, start = [], None
    for i, (a, ln) in enumerate(zip(act, lines), 1):
        is_dir = bool(_DIRECTIVE.match(ln))
        if not a and not is_dir and ln.strip():
            if start is None:
                start = i
            last = i
        elif a and start is not None:
            out.append((start, last))
            start = None
        elif is_dir and start is not None and not _DIRECTIVE.match(ln) is None:
            # a directive ends the region only when it re-activates; keep scanning
            pass
    if start is not None:
        out.append((start, last))
    return out


def apply_defines(src: str, defines: frozenset[str]) -> str:
    """Blank the lines that are not compiled under `defines`."""
    act = active_lines(src, defines)
    lines = src.split("\n")
    return "\n".join(ln if a else re.sub(r"[^\s]", " ", ln) for ln, a in zip(lines, act))


# --- structure --------------------------------------------------------------------------------


@dataclass
class Method:
    name: str
    ret: str
    params: list[tuple[str, str]]       # (type, name)
    line: int
    mods: str
    body: tuple[int, int] | None        # char span (start of '{', end after '}') in file text
    cls: str = ""


@dataclass
class Field_:
    name: str
    type: str
    line: int
    mods: str
    attrs: str
    serialized: bool


@dataclass
class ClassInfo:
    name: str
    bases: list[str]
    file: str
    line: int
    span: tuple[int, int]
    methods: list[Method] = field(default_factory=list)
    fields: list[Field_] = field(default_factory=list)
    kind: str = "class"
    props: set[str] = field(default_factory=set)


_CLASS = re.compile(r"\b(class|struct|interface)\s+(\w+)(?:\s*<[^>{]*>)?\s*(?::\s*([^{;]+?))?\s*(?:where\s[^{;]*)?\{")
_METHOD = re.compile(
    r"^(?P<attrs>(?:\[[^\]]*\]\s*)*)(?P<mods>(?:(?:public|private|protected|internal|static|virtual|override|abstract|sealed|new|extern|async|unsafe|partial)\s+)*)"
    r"(?P<ret>[\w\.<>\[\],\?\s\(\)]+?)\s+(?P<name>\w+)\s*(?:<[^>]*>)?\s*\((?P<params>.*)\)\s*(?:where\s.*)?$", re.S)
_CTOR = re.compile(r"^(?:\[[^\]]*\]\s*)*(?:(?:public|private|protected|internal|static)\s+)*(\w+)\s*\(")
_FIELD = re.compile(
    r"^(?P<attrs>(?:\[[^\]]*\]\s*)*)(?P<mods>(?:(?:public|private|protected|internal|static|readonly|const|volatile|new)\s+)*)"
    r"(?P<type>[\w\.<>\[\],\?\s]+?)\s+(?P<names>\w+(?:\s*,\s*\w+)*)\s*$", re.S)
_NOT_TYPES = {"return", "new", "else", "using", "namespace", "delegate", "event", "get", "set", "yield", "throw"}


class Source:
    """One C# file under one set of defines."""

    def __init__(self, rel: str, text: str, defines: frozenset[str] = DEFAULT_DEFINES) -> None:
        self.rel = rel
        self.raw = text
        self.defines = defines
        pre = apply_defines(text, defines)
        self.code = blank(pre)                 # comments and strings blanked
        self.code_s = blank(pre, keep_strings=True)   # comments blanked, strings kept
        self._nl = [m.start() for m in re.finditer("\n", text)]
        self.classes: list[ClassInfo] = self._classes()

    def line_of(self, pos: int) -> int:
        return bisect.bisect_right(self._nl, pos - 1) + 1 if pos > 0 else 1

    def match_brace(self, open_pos: int) -> int:
        depth, i, code = 0, open_pos, self.code
        n = len(code)
        while i < n:
            c = code[i]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return i + 1
            i += 1
        return n

    def _classes(self) -> list[ClassInfo]:
        out = []
        for m in _CLASS.finditer(self.code):
            if re.search(r"\benum\s*$", self.code[max(0, m.start() - 8):m.start()]):
                continue
            end = self.match_brace(m.end() - 1)
            bases = [b.strip().split("<")[0].split(".")[-1] for b in (m.group(3) or "").split(",") if b.strip()]
            ci = ClassInfo(m.group(2), bases, self.rel, self.line_of(m.start(2)), (m.end() - 1, end), kind=m.group(1))
            self._members(ci)
            out.append(ci)
        return out

    def _members(self, ci: ClassInfo) -> None:
        code = self.code
        i, end = ci.span[0] + 1, ci.span[1] - 1
        hdr_start = i
        depth_skip = False
        while i < end:
            c = code[i]
            if c in "{;":
                header = code[hdr_start:i].strip()
                if c == "{":
                    close = self.match_brace(i)
                    if re.search(r"\b(class|struct|interface|enum)\s+\w+", header) and "(" not in header.split("class")[0]:
                        i = close
                        hdr_start = i
                        continue
                    if "=" in header and not re.search(r"\)\s*$", header) and "=>" not in header:
                        # object/collection initializer of a field: continue to the ';'
                        i = close
                        continue
                    self._header(ci, header, hdr_start, (i, close))
                    i = close
                    hdr_start = i
                    continue
                self._header(ci, header, hdr_start, None)
                i += 1
                hdr_start = i
                continue
            i += 1

    def _header(self, ci: ClassInfo, header: str, start: int, body: tuple[int, int] | None) -> None:
        if not header:
            return
        h = re.sub(r"\s+", " ", header)
        pos = start + (len(header) - len(header.lstrip()))
        # drop initializer for fields
        eq = re.search(r"(?<![=!<>])=(?![=>])", h)
        head_for_field = h[:eq.start()].strip() if eq else h
        if "=>" in h and "(" in h.split("=>")[0]:
            head_method = h.split("=>")[0].strip()
        else:
            head_method = h
        if "(" in head_method and not eq or ("(" in head_method and "=>" in h):
            m = _METHOD.match(head_method)
            if m and m.group("ret").strip() not in _NOT_TYPES:
                params = []
                depth, cur, ps = 0, "", m.group("params")
                for ch in ps + ",":
                    if ch in "<([":
                        depth += 1
                    elif ch in ">)]":
                        depth -= 1
                    if ch == "," and depth == 0:
                        p = re.sub(r"\[[^\]]*\]\s*", "", cur).strip()
                        p = re.sub(r"^(?:this|ref|out|in|params)\s+", "", p)
                        p = re.sub(r"\s*=\s*.*$", "", p)
                        if p:
                            parts = p.rsplit(" ", 1)
                            params.append((parts[0].strip(), parts[1]) if len(parts) == 2 else (p, ""))
                        cur = ""
                    else:
                        cur += ch
                ci.methods.append(Method(m.group("name"), re.sub(r"\s+", " ", m.group("ret")).strip(), params,
                                          self.line_of(pos + h.find(m.group("name") + "(") if (m.group("name") + "(") in h else pos),
                                          m.group("mods").strip(), body, ci.name))
            return
        if body is not None and "(" not in h:
            mp = re.search(r"(\w+)\s*$", re.sub(r"\[[^\]]*\]", "", h))
            if mp:
                ci.props.add(mp.group(1))
            return
        if "(" in head_for_field:
            return
        m = _FIELD.match(head_for_field)
        if m and m.group("type").strip() not in _NOT_TYPES:
            attrs, mods = m.group("attrs"), m.group("mods")
            ser = "SerializeField" in attrs or ("public" in mods and "static" not in mods and "const" not in mods and "readonly" not in mods)
            if "NonSerialized" in attrs:
                ser = False
            if "static" in mods or "const" in mods:
                ser = False
            for nm in m.group("names").split(","):
                ci.fields.append(Field_(nm.strip(), m.group("type").strip(), self.line_of(pos), mods, attrs, ser))


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]
