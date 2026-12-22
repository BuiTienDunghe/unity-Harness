"""Compile gate: Roslyn (csc.dll from the .NET SDK) over every game assembly, with Unity's DLLs.

Assemblies follow the project's .asmdef files (files outside any .asmdef go to Assembly-CSharp or
Assembly-CSharp-Editor). Each runtime assembly is compiled with the editor defines (PlayMode tests
run in the Editor) and, when the code differs, with the player defines. Compile errors become
`static.compile_error`; compiler warnings from a short list become info rows; anything that is not
compiled (directive regions off under both define sets, excluded folders, unavailable references)
becomes `static.not_covered`.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from ..evidence import Anchor, Finding
from . import cs
from .project import Project

EXCLUDED_DIRS = ("Assets/Tests/",)
_DIAG = re.compile(r"^(?P<file>.+?)\((?P<l>\d+),(?P<c>\d+)(?:,\d+,\d+)?\): (?P<sev>error|warning) (?P<code>CS\d+): (?P<msg>.*?)(?: \[.*\])?$")
_DIAG_NOFILE = re.compile(r"^(?P<sev>error|warning) (?P<code>CS\d+): (?P<msg>.*)$")
# compiler warnings that point at real defects often enough to report (all as info)
WARN_CODES = {
    "CS0162": "unreachable code", "CS0219": "variable assigned but never used", "CS0168": "variable declared but never used",
    "CS0169": "field never used", "CS0649": "field never assigned", "CS1717": "assignment to the same variable",
    "CS0472": "comparison is always true or false", "CS0652": "comparison is always true or false",
    "CS0183": "'is' is always true", "CS0184": "'is' is always false", "CS0108": "member hides an inherited member",
    "CS0114": "member hides an inherited member (missing override)", "CS0252": "unintended reference comparison",
    "CS0253": "unintended reference comparison", "CS1030": "#warning", "CS0642": "possible mistaken empty statement",
    "CS0665": "assignment in conditional expression", "CS0675": "bitwise-or on sign-extended operand",
    "CS0078": "ambiguous literal suffix", "CS0414": "private field assigned but its value is never used", "CS0067": "event is never used", "CS0693": "type parameter hides outer one", "CS1573": "doc",
}
WARN_CODES.pop("CS1573")


@dataclass
class Assembly:
    name: str
    files: list[str]                    # rel paths
    refs: list[str]                     # assembly names
    editor_only: bool = False
    unsafe: bool = False
    asmdef: str | None = None
    precompiled: list[str] = field(default_factory=list)


def project_defines(project: Project) -> tuple[frozenset[str], frozenset[str]]:
    """(editor defines, player defines): Unity's standard set plus the Standalone scripting symbols."""
    extra: set[str] = set()
    if project.settings and (project.settings / "ProjectSettings.asset").is_file():
        text = (project.settings / "ProjectSettings.asset").read_text(encoding="utf-8-sig", errors="replace")
        m = re.search(r"scriptingDefineSymbols:\n((?:    .*\n)+)", text)
        if m:
            for ln in m.group(1).splitlines():
                k, _, v = ln.strip().partition(":")
                if k in ("Standalone", "Default"):
                    extra |= {x for x in v.strip().split(";") if x}
    return cs.DEFAULT_DEFINES | extra, cs.PLAYER_DEFINES | extra


def find_unity_data(root: Path) -> Path | None:
    env = os.environ.get("UNITY_EDITOR_DATA")
    if env and Path(env).is_dir():
        return Path(env)
    ver = ""
    pv = root / "ProjectSettings" / "ProjectVersion.txt"
    if pv.is_file():
        m = re.search(r"m_EditorVersion:\s*(\S+)", pv.read_text())
        ver = m.group(1) if m else ""
    cands = []
    for pat in (f"C:/Program Files/Unity {ver}/Editor/Data", f"C:/Program Files/Unity/Hub/Editor/{ver}/Editor/Data",
                "C:/Program Files/Unity*/Editor/Data", "C:/Program Files/Unity/Hub/Editor/*/Editor/Data",
                "/Applications/Unity/Hub/Editor/*/Unity.app/Contents", "/opt/unity/Editor/Data"):
        cands += sorted(glob.glob(pat), reverse=True)
    return Path(cands[0]) if cands else None


def find_csc() -> list[str] | None:
    env = os.environ.get("CSC_DLL")
    hits = [env] if env else []
    hits += sorted(glob.glob("C:/Program Files/dotnet/sdk/*/Roslyn/bincore/csc.dll"), reverse=True)
    hits += sorted(glob.glob("/usr/share/dotnet/sdk/*/Roslyn/bincore/csc.dll"), reverse=True)
    dotnet = shutil.which("dotnet") or ("C:/Program Files/dotnet/dotnet.exe" if Path("C:/Program Files/dotnet/dotnet.exe").exists() else None)
    for h in hits:
        if h and Path(h).is_file() and dotnet:
            return [dotnet, h]
    return None


def package_dll_dirs(root: Path, unity: Path | None) -> list[Path]:
    dirs = [Path(p) for p in os.environ.get("GAME_AUDIT_DLL_DIRS", "").split(os.pathsep) if p]
    dirs.append(root / "Library" / "ScriptAssemblies")
    dirs.append(Path.home() / "frognano-unity-workspaces" / "eval" / "_library-seed-redrunner" / "ScriptAssemblies")
    if unity:
        dirs += [Path(p) for p in sorted(glob.glob(str(unity / "Resources/PackageManager/ProjectTemplates/libcache/*/ScriptAssemblies")), reverse=True)]
    return [d for d in dirs if d.is_dir()]


def discover(project: Project) -> tuple[list[Assembly], list[str]]:
    """Assemblies from .asmdef files; returns (assemblies, excluded cs files)."""
    asmdefs: dict[str, dict] = {}   # dir rel -> {name, data}
    guid_to_name: dict[str, str] = {}
    for p in project.assets.rglob("*.asmdef"):
        rel = project.rel(p)
        if rel.startswith(EXCLUDED_DIRS) or not project.in_scope(rel):
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        asmdefs[Path(rel).parent.as_posix()] = {"data": data, "rel": rel}
        g = project.path_guid.get(rel)
        if g:
            guid_to_name[g] = data.get("name", Path(rel).stem)
    excluded: list[str] = []
    per: dict[str, list[str]] = {}
    for rel in project.cs_paths():
        if rel.startswith(EXCLUDED_DIRS):
            excluded.append(rel)
            continue
        d = Path(rel).parent.as_posix()
        owner = None
        while True:
            if d in asmdefs:
                owner = d
                break
            if d in ("Assets", "", "."):
                break
            d = Path(d).parent.as_posix()
        if owner is None:
            owner = "<csharp-editor>" if "/Editor/" in "/" + rel else "<csharp>"
        per.setdefault(owner, []).append(rel)
    out = []
    for owner, files in per.items():
        if owner.startswith("<"):
            ed = owner == "<csharp-editor>"
            out.append(Assembly("Assembly-CSharp-Editor" if ed else "Assembly-CSharp", files, [], editor_only=ed))
            continue
        data = asmdefs[owner]["data"]
        refs = []
        for r in data.get("references", []):
            refs.append(guid_to_name.get(r[5:].lower(), r) if r.startswith("GUID:") else r)
        inc = [s.lower() for s in data.get("includePlatforms", [])]
        out.append(Assembly(data.get("name", owner), files, refs, editor_only=inc == ["editor"],
                            unsafe=bool(data.get("allowUnsafeCode")), asmdef=asmdefs[owner]["rel"]))
    # Assembly-CSharp(-Editor) reference all other assemblies
    names = [a.name for a in out]
    for a in out:
        if a.asmdef is None:
            a.refs = [n for n in names if n != a.name and not (not a.editor_only and _is_editor(out, n))]
    return out, excluded


def _is_editor(asms: list[Assembly], name: str) -> bool:
    return any(a.name == name and a.editor_only for a in asms)


def _topo(asms: list[Assembly]) -> list[list[Assembly]]:
    by = {a.name: a for a in asms}
    level: dict[str, int] = {}

    def lv(n: str, stack=()) -> int:
        if n in level:
            return level[n]
        if n in stack or n not in by:
            return 0
        v = 1 + max([lv(r, stack + (n,)) for r in by[n].refs if r in by] or [-1])
        level[n] = v
        return v

    for a in asms:
        lv(a.name)
    out: dict[int, list[Assembly]] = {}
    for a in asms:
        out.setdefault(level.get(a.name, 0), []).append(a)
    return [out[k] for k in sorted(out)]


@dataclass
class Result:
    findings: list[Finding] = field(default_factory=list)
    compiled_files: set[str] = field(default_factory=set)


def _run_csc(csc: list[str], rsp: Path) -> list[str]:
    env = dict(os.environ, DOTNET_TieredPGO="0", DOTNET_TC_QuickJitForLoops="1", DOTNET_CLI_TELEMETRY_OPTOUT="1",
               DOTNET_NOLOGO="1", DOTNET_gcServer="0")
    p = subprocess.run([*csc, f"@{rsp}"], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=300)
    return (p.stdout + "\n" + p.stderr).splitlines()


def compile_all(project: Project) -> Result:
    res = Result()
    ED, PL = project_defines(project)
    unity = find_unity_data(project.root)
    csc = find_csc()
    if unity is None or csc is None:
        res.findings.append(Finding("static.not_covered", "static", "info", Anchor(file="Assets"),
                                    "Compile gate skipped: " + ("Unity DLLs" if unity is None else ".NET SDK csc.dll") + " not found.",
                                    {"reason": "toolchain missing"}))
        return res
    asms, excluded = discover(project)
    if excluded:
        res.findings.append(Finding("static.not_covered", "static", "info", Anchor(file="Assets/Tests"),
                                    f"{len(excluded)} C# test files under Assets/Tests are not compiled by the static gate.",
                                    {"reason": "excluded folder", "files": excluded[:50]}))
    managed = unity / "Managed"
    unity_dlls = sorted(glob.glob(str(managed / "UnityEngine" / "*.dll")))
    editor_dlls = [p for p in unity_dlls if os.path.basename(p).startswith("UnityEditor")]
    runtime_dlls = [p for p in unity_dlls if not os.path.basename(p).startswith("UnityEditor")]
    shims = unity / "NetStandard" / "compat" / "2.1.0" / "shims"
    ns = [str(unity / "NetStandard" / "ref" / "2.1.0" / "netstandard.dll")] + sorted(glob.glob(str(shims / "netstandard" / "*.dll"))) + sorted(glob.glob(str(shims / "netfx" / "*.dll")))
    pkg_dirs = package_dll_dirs(project.root, unity)
    plugins = [str(p) for p in project.assets.rglob("*.dll") if "/Editor/" not in p.as_posix() and project.in_scope(project.rel(p))]
    tmp = Path(tempfile.mkdtemp(prefix="game_audit_csc_"))
    produced: dict[tuple[str, bool], Path] = {}
    seen_diag: set[tuple] = set()
    try:
        by_name = {a.name: a for a in asms}
        missing_refs: set[str] = set()

        def pkg_dll(name: str) -> str | None:
            for d in pkg_dirs:
                f = d / f"{name}.dll"
                if f.is_file():
                    return str(f)
            return None

        skipped: dict[str, str] = {}

        def compile_one(a: Assembly, editor: bool) -> list[str]:
            # a dependency that failed to build has no DLL: compile its sources together with this assembly
            # so errors here are still found (their own errors are deduplicated later)
            extra_files: list[str] = []
            todo, seen_dep = list(a.refs), set()
            while todo:
                r = todo.pop()
                if r in seen_dep or r not in by_name:
                    continue
                seen_dep.add(r)
                if not (produced.get((r, editor)) or produced.get((r, True))):
                    extra_files += by_name[r].files
                    todo += by_name[r].refs
            dep_refs = {r for a2 in [a, *[by_name[x] for x in seen_dep]] for r in a2.refs}
            defines = ED if editor else PL
            rsp = tmp / f"{a.name}.{'ed' if editor else 'pl'}.rsp"
            out_dll = tmp / f"{a.name}.{'ed' if editor else 'pl'}.dll"
            lines = ["/nologo", "/target:library", "/nostdlib+", "/langversion:9", "/nullable:disable", "/warn:4", "/utf8output",
                     "/deterministic", "/debug-", "/optimize-", "/fullpaths", f"/out:{out_dll}"]
            if a.unsafe:
                lines.append("/unsafe")
            lines.append("/define:" + ";".join(sorted(defines)))
            for d in (runtime_dlls + (editor_dlls if editor else []) + ns + plugins):
                lines.append(f'/r:"{d}"')
            for r in sorted(dep_refs):
                if r in by_name:
                    dep = produced.get((r, editor)) or produced.get((r, True))
                    if dep:
                        lines.append(f'/r:"{dep}"')
                else:
                    f = pkg_dll(r)
                    if f:
                        lines.append(f'/r:"{f}"')
                    else:
                        missing_refs.add(r)
            if a.asmdef is None or True:
                for extra in ("UnityEngine.UI", "Unity.TextMeshPro"):
                    f = pkg_dll(extra)
                    if f and a.asmdef is None:
                        lines.append(f'/r:"{f}"')
            for rel in [*a.files, *extra_files]:
                lines.append(f'"{(project.root / rel).as_posix()}"')
            rsp.write_text("\n".join(lines), encoding="utf-8")
            try:
                out = _run_csc(csc, rsp)
            except (OSError, subprocess.SubprocessError) as exc:
                skipped[a.name] = f"csc could not run ({type(exc).__name__})"
                return []
            if out_dll.exists():
                produced[(a.name, editor)] = out_dll
            elif not any(_DIAG.match(x.strip()) or _DIAG_NOFILE.match(x.strip()) for x in out):
                skipped[a.name] = "csc produced neither a DLL nor diagnostics"
            return out

        def same_code(a: Assembly) -> bool:
            for rel in a.files:
                t = project.read(rel)
                if cs.active_lines(t, ED) != cs.active_lines(t, PL):
                    return False
            return True

        jobs_done: list[tuple[Assembly, bool, list[str]]] = []
        for level in _topo(asms):
            tasks = []
            for a in level:
                tasks.append((a, True))
                if not a.editor_only and not same_code(a):
                    tasks.append((a, False))
            with ThreadPoolExecutor(max_workers=4) as ex:
                futs = [(a, ed, ex.submit(compile_one, a, ed)) for a, ed in tasks]
                for a, ed, f in futs:
                    jobs_done.append((a, ed, f.result()))
            # player build reuses the editor dll when the code is identical
            for a in level:
                if (a.name, False) not in produced and (a.name, True) in produced:
                    produced[(a.name, False)] = produced[(a.name, True)]
        for a, ed, lines in jobs_done:
            for rel in a.files:
                res.compiled_files.add(rel)
            for ln in lines:
                m = _DIAG.match(ln.strip())
                if not m:
                    m2 = _DIAG_NOFILE.match(ln.strip())
                    if m2 and m2.group("sev") == "error":
                        key = ("", 0, m2.group("code"), m2.group("msg"))
                        if key not in seen_diag:
                            seen_diag.add(key)
                            res.findings.append(Finding("static.compile_error", "static", "error", Anchor(file=f"Assets"),
                                                        f"{m2.group('code')}: {m2.group('msg')}", {"assembly": a.name, "code": m2.group("code")}))
                    continue
                path = Path(m.group("file"))
                try:
                    rel = path.resolve().relative_to(project.root).as_posix()
                except ValueError:
                    rel = path.as_posix()
                code, msg, line = m.group("code"), m.group("msg"), int(m.group("l"))
                key = (rel, line, code, msg)
                if key in seen_diag:
                    continue
                seen_diag.add(key)
                if m.group("sev") == "error":
                    res.findings.append(Finding("static.compile_error", "static", "error",
                                                Anchor(file=rel, script=Path(rel).stem, line=line),
                                                f"{code} at line {line}: {msg}",
                                                {"assembly": a.name, "code": code, "column": int(m.group("c")),
                                                 "defines": "editor" if ed else "player"}))
                elif code in WARN_CODES:
                    if code == "CS0649" and _serialized_near(project, rel, line):
                        continue
                    res.findings.append(Finding("static.compiler_warning", "static", "info",
                                                Anchor(file=rel, script=Path(rel).stem, line=line),
                                                f"{code} at line {line}: {msg}", {"assembly": a.name, "code": code, "kind": WARN_CODES[code]}))
        for name, why in sorted(skipped.items()):
            res.compiled_files -= set(by_name[name].files)
            res.findings.append(Finding("static.not_covered", "static", "info", Anchor(file=by_name[name].asmdef or "Assets"),
                                        f"Assembly {name} was not compiled: {why}.",
                                        {"reason": "assembly not compiled", "assembly": name, "files": len(by_name[name].files)}))
        for r in sorted(missing_refs):
            res.findings.append(Finding("static.not_covered", "static", "info", Anchor(file="Assets"),
                                        f"Assembly reference {r} has no DLL available; types from it may show as false compile errors.",
                                        {"reason": "missing reference", "assembly": r}))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # #if regions compiled under neither define set
    for rel in sorted(res.compiled_files):
        text = project.read(rel)
        if "#if" not in text:
            continue
        a_act = cs.active_lines(text, ED)
        b_act = cs.active_lines(text, PL)
        lines = text.split("\n")
        start = None
        for i, (x, y, ln) in enumerate(zip(a_act, b_act, lines), 1):
            off = (not x) and (not y) and ln.strip() and not re.match(r"^\s*#", ln)
            if off and start is None:
                start = i
            if (not off) and start is not None and not (not x and not y):
                res.findings.append(_region(rel, start, i - 1, lines))
                start = None
        if start is not None:
            res.findings.append(_region(rel, start, len(lines), lines))
    return res


def _serialized_near(project: Project, rel: str, line: int) -> bool:
    """CS0649 on a field Unity assigns itself ([SerializeField], public) is noise."""
    try:
        lines = project.read(rel).split("\n")
    except OSError:
        return False
    seg = "\n".join(lines[max(0, line - 3):line])
    return "SerializeField" in seg or bool(re.search(r"\bpublic\b", lines[line - 1]))


def _region(rel: str, a: int, b: int, lines: list[str]) -> Finding:
    cond = ""
    for k in range(a - 2, max(a - 40, -1), -1):
        m = re.match(r"^\s*#\s*(if|elif|else)\b(.*)$", lines[k])
        if m:
            cond = (m.group(1) + m.group(2)).strip()
            break
    return Finding("static.not_covered", "static", "info", Anchor(file=rel, script=Path(rel).stem, line=a),
                   f"Lines {a}-{b} are inside '#{cond}' and are not compiled under the editor or player defines.",
                   {"reason": "directive region", "first_line": a, "last_line": b, "directive": cond})
