"""Reading and structured editing of Unity's text-serialized assets (.prefab, .unity, .asset).

Unity YAML is a stream of documents headed by ``--- !u!<classID> &<fileID>``. We keep the
original text of every document and only rewrite the lines an operation touches, so a file
round-trips byte-for-byte when nothing changes. Agents never edit this text directly: the
harness exposes these operations as tools (the plan's rule "asset edits go through Editor
tools, not raw YAML").
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

DOC_HEADER = re.compile(r"^--- !u!(\d+) &(-?\d+)( stripped)?\s*$")
REF = re.compile(r"\{fileID: (-?\d+)(?:, guid: ([0-9a-f]{32}), type: (\d+))?\}")

CLASS_NAMES = {1: "GameObject", 4: "Transform", 114: "MonoBehaviour", 1001: "PrefabInstance"}


class UnityYamlError(ValueError):
    pass


@dataclass
class Document:
    class_id: int
    file_id: int
    lines: list[str]  # body lines (without the --- header)
    stripped: bool = False

    @property
    def type_name(self) -> str:
        return self.lines[0].rstrip(":") if self.lines else CLASS_NAMES.get(self.class_id, str(self.class_id))

    def header(self) -> str:
        return f"--- !u!{self.class_id} &{self.file_id}{' stripped' if self.stripped else ''}"

    # --- top-level field access (two-space indented keys) -------------------------------
    def field_line(self, name: str) -> int | None:
        prefix = f"  {name}:"
        for i, line in enumerate(self.lines):
            if line.startswith(prefix) and (len(line) == len(prefix) or line[len(prefix)] in " \n"):
                return i
        return None

    def get(self, name: str) -> str | None:
        i = self.field_line(name)
        if i is None:
            return None
        return self.lines[i].split(":", 1)[1].strip()

    def get_block(self, name: str) -> list[str]:
        """Return the list items under a block field (e.g. m_Component, coinPositions)."""
        i = self.field_line(name)
        if i is None:
            return []
        out = []
        for line in self.lines[i + 1:]:
            if line.startswith("  - ") or line.startswith("    "):
                out.append(line.strip())
            elif line.startswith("  ") and not line.startswith("  -"):
                break
            else:
                break
        return out

    def set(self, name: str, value: str) -> str:
        i = self.field_line(name)
        if i is None:
            raise UnityYamlError(f"field '{name}' not found in {self.type_name} &{self.file_id}")
        old = self.lines[i].split(":", 1)[1].strip()
        self.lines[i] = f"  {name}: {value}"
        return old

    def fields(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for line in self.lines[1:]:
            if line.startswith("  ") and not line.startswith("   ") and not line.startswith("  -") and ":" in line:
                k, v = line[2:].split(":", 1)
                out[k] = v.strip()
        return out

    def refs(self) -> list[tuple[str, int, str | None]]:
        """(field, fileID, guid) for every object reference in top-level fields."""
        out = []
        for line in self.lines[1:]:
            if line.startswith("  ") and not line.startswith("   ") and ":" in line and not line.startswith("  -"):
                k, v = line[2:].split(":", 1)
                m = REF.search(v)
                if m:
                    out.append((k, int(m.group(1)), m.group(2)))
        return out


@dataclass
class UnityFile:
    path: Path
    preamble: list[str]
    docs: list[Document] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path | str) -> "UnityFile":
        path = Path(path)
        text = path.read_text(encoding="utf-8")
        return cls.parse(text, path)

    @classmethod
    def parse(cls, text: str, path: Path | str = "<memory>") -> "UnityFile":
        lines = text.splitlines()
        if not lines or not lines[0].startswith("%YAML"):
            raise UnityYamlError(f"{path}: not a Unity YAML file (missing %YAML header)")
        pre: list[str] = []
        docs: list[Document] = []
        cur: Document | None = None
        for line in lines:
            m = DOC_HEADER.match(line)
            if m:
                cur = Document(int(m.group(1)), int(m.group(2)), [], bool(m.group(3)))
                docs.append(cur)
            elif cur is None:
                pre.append(line)
            else:
                cur.lines.append(line)
        if not docs:
            raise UnityYamlError(f"{path}: no documents")
        uf = cls(Path(path), pre, docs)
        uf.validate()
        return uf

    def dump(self) -> str:
        out = list(self.preamble)
        for d in self.docs:
            out.append(d.header())
            out.extend(d.lines)
        return "\n".join(out) + "\n"

    def save(self) -> None:
        self.validate()
        self.path.write_text(self.dump(), encoding="utf-8", newline="\n")

    # --- queries ------------------------------------------------------------------------
    def by_id(self, file_id: int) -> Document | None:
        for d in self.docs:
            if d.file_id == file_id:
                return d
        return None

    def game_objects(self) -> list[Document]:
        return [d for d in self.docs if d.class_id == 1]

    def find_object(self, name: str) -> Document | None:
        for go in self.game_objects():
            if go.get("m_Name") == name:
                return go
        return None

    def components_of(self, go: Document) -> list[Document]:
        out = []
        for item in go.get_block("m_Component"):
            m = REF.search(item)
            if m:
                d = self.by_id(int(m.group(1)))
                if d is not None:
                    out.append(d)
        return out

    def script_guid(self, comp: Document) -> str | None:
        v = comp.get("m_Script")
        if not v:
            return None
        m = REF.search(v)
        return m.group(2) if m else None

    def owner_name(self, comp: Document) -> str | None:
        v = comp.get("m_GameObject")
        if not v:
            return None
        m = REF.search(v)
        go = self.by_id(int(m.group(1))) if m else None
        return go.get("m_Name") if go else None

    def validate(self) -> None:
        ids = [d.file_id for d in self.docs]
        if len(ids) != len(set(ids)):
            raise UnityYamlError(f"{self.path}: duplicate fileIDs")
        for go in self.game_objects():
            for item in go.get_block("m_Component"):
                m = REF.search(item)
                if not m or self.by_id(int(m.group(1))) is None:
                    raise UnityYamlError(f"{self.path}: GameObject '{go.get('m_Name')}' lists a missing component {item}")
        for d in self.docs:
            if d.class_id == 114 and d.get("m_GameObject") is None:
                raise UnityYamlError(f"{self.path}: MonoBehaviour &{d.file_id} has no m_GameObject")

    # --- structured edits (what the asset tools call) -----------------------------------
    def new_file_id(self) -> int:
        return max(d.file_id for d in self.docs) + 1

    def add_component(self, go_name: str, script_guid: str, fields: dict[str, str]) -> int:
        go = self.find_object(go_name)
        if go is None:
            raise UnityYamlError(f"no GameObject named '{go_name}' in {self.path.name}")
        go_id = go.file_id
        fid = self.new_file_id()
        body = ["MonoBehaviour:", "  m_ObjectHideFlags: 0", "  m_CorrespondingSourceObject: {fileID: 0}",
                "  m_PrefabInstance: {fileID: 0}", "  m_PrefabAsset: {fileID: 0}",
                f"  m_GameObject: {{fileID: {go_id}}}", "  m_Enabled: 1", "  m_EditorHideFlags: 0",
                f"  m_Script: {{fileID: 11500000, guid: {script_guid}, type: 3}}", "  m_Name: ",
                "  m_EditorClassIdentifier: "]
        body += [f"  {k}: {v}" for k, v in fields.items()]
        self.docs.append(Document(114, fid, body))
        # append to m_Component list
        i = go.field_line("m_Component")
        j = i + 1
        while j < len(go.lines) and go.lines[j].startswith("  - "):
            j += 1
        go.lines.insert(j, f"  - component: {{fileID: {fid}}}")
        return fid

    def remove_component(self, go_name: str, script_guid: str) -> int:
        go = self.find_object(go_name)
        if go is None:
            raise UnityYamlError(f"no GameObject named '{go_name}'")
        for comp in self.components_of(go):
            if self.script_guid(comp) == script_guid:
                self.docs.remove(comp)
                go.lines = [l for l in go.lines if f"{{fileID: {comp.file_id}}}" not in l]
                return comp.file_id
        raise UnityYamlError(f"'{go_name}' has no component with script guid {script_guid}")

    def component(self, go_name: str, script_guid: str) -> Document:
        go = self.find_object(go_name)
        if go is None:
            raise UnityYamlError(f"no GameObject named '{go_name}' in {self.path.name}")
        for comp in self.components_of(go):
            if self.script_guid(comp) == script_guid:
                return comp
        raise UnityYamlError(f"GameObject '{go_name}' has no such component")
