"""The Leaf environment and chat client of v8: four tools, tests in the background."""

from __future__ import annotations

import difflib
import logging
import re
from types import SimpleNamespace
from typing import Any

from frognano.harness.leaf_unity.environment import (
    TESTS_READ_ONLY,
    ExtendedChatClient,
    ExtendedLeafEnvironment,
    _read_text,
    under_tests,
)
from frognano.harness.leaf_unity.v8 import copied, edits, history, messages, place, saved_values, toolset
from frognano.harness.leaf_unity.v8.engine import Engine
from frognano.harness.leaf_unity.v8.ledger import digest
from frognano.harness.leaf_unity.v8.patches import diff
from frognano.harness.leaf_unity.v8.spacing import respaced

logger = logging.getLogger(__name__)
_DONE = ("Edited ", "Wrote ")
_FACT = re.compile(r"^  line (\d+): (.*?)\.?$", re.M)


class V8Environment(ExtendedLeafEnvironment):
    def __init__(self, runtime: Any, *, engine: Engine, **kwargs: Any) -> None:
        self.engine = engine
        self.system_prompt = messages.system(engine.revert) if engine.system_prompt else None
        self._calls_left = 0
        self._scripts_touched = self._refused = False
        self._turn_state = digest(engine.state())
        self.understood: dict[str, int] = {}
        self._read: dict[str, bytes | None] = {}  # files the model has read, as they were then
        self._saved_told: set[str] = set()
        self.state_note = ""  # for the request that comes next
        super().__init__(runtime, toolbox=engine.toolbox, **kwargs)

    # --- turns, called by the chat client ------------------------------------------------

    def turn_starts(self, chat: list[dict[str, Any]]) -> None:
        """The model is about to think. After a turn without an edit, a result that is there is
        told: it is added to the last tool result, before the model sees it."""
        self.engine.wait(whole=False)  # a combination may still be on disk
        self.engine.at_step(1 + sum(m.get("role") == "assistant" for m in chat))
        now = digest(self.engine.state())
        edited, self._turn_state = now != self._turn_state, now
        if not edited and chat and chat[-1].get("role") == "tool" and not self.engine.over:
            try:
                note = self.engine.report(asked=False)
            except Exception:  # noqa: BLE001 - the model goes on without it
                logger.warning("v8: report failed", exc_info=True)
                note = ""
            if note:
                chat[-1]["content"] = (
                    f"{str(chat[-1].get('content') or '').rstrip()}\n\n"
                    f"[harness] Test run after your last edit:\n{note}"
                )
                self._turn_state = digest(self.engine.state())
        try:
            last = str(chat[-1].get("content") or "") if chat else ""
            told = "visible tests pass" in last or "Compile errors (tests not run)" in last
            self.state_note = self.engine.state_note(self._read, just_told=told)
        except Exception:  # noqa: BLE001 - the model goes on without it
            logger.warning("v8: no state block", exc_info=True)
            self.state_note = ""
        self.engine.think_start()

    def turn_ends(self, calls: int) -> None:
        self.engine.think_end()
        self._calls_left = calls
        self._scripts_touched = self._refused = False

    # --- tools ---------------------------------------------------------------------------

    def _execute_unity(self, name: str, arguments: dict[str, Any]) -> str:
        self._calls_left -= 1
        meant = toolset.understand(name, arguments)
        if meant is None:
            return toolset.unknown(name)
        tool, args = meant
        if tool != name:
            self.understood[f"{name}->{tool}"] = self.understood.get(f"{name}->{tool}", 0) + 1
        if self.engine.over:
            return messages.GREEN
        if tool == toolset.RUN:
            return self.engine.report(asked=True)
        if tool in ("Edit", "Write"):
            observation = self._edit(tool, args)
        elif tool == "Bash":
            self.engine.wait(whole=True)  # a command may change files
            observation = self._bash(args)
        else:
            self.engine.wait(whole=False)
            observation = self._look(tool, args)
        if self._calls_left <= 0:
            touched, refused = self._scripts_touched, self._refused
            self._scripts_touched = self._refused = False
            news = self.engine.after_edits() if touched else self.engine.refused_edit() if refused else ""
            news = news or self.engine.compile_line()
            if news:
                observation = f"{observation.rstrip()}\n{news}"
        return observation

    def _look(self, tool: str, args: dict[str, Any]) -> str:
        if tool == toolset.SEARCH:
            try:
                return toolset.search(self.engine.toolbox.project_model(), args, self._repo_path())
            except Exception as exc:  # noqa: BLE001 - as the container's tools answer
                return f"{type(exc).__name__}: {exc}"
        if tool == "Changes":
            return self._changes()
        observation = messages.technical(super()._execute_unity(tool, args))
        return self._after_read(args, observation) if tool == toolset.READ else observation

    def _after_read(self, args: dict[str, Any], observation: str) -> str:
        """Remember which version was read; for a script, add the values saved for its fields."""
        host = self._host_file(args)
        if host is None:
            return observation
        try:
            rel = host.resolve().relative_to(self.engine.project.resolve()).as_posix()
            self._read[rel] = self.engine.state().get(rel)
            graph = self._graph() if self.engine.saved_values and rel.endswith(".cs") else None
            note = saved_values.note(graph, rel) if graph is not None else ""
        except Exception:  # noqa: BLE001 - the file is shown without it
            logger.warning("v8: no saved values", exc_info=True)
            return observation
        if not note or note in self._saved_told:
            return observation
        self._saved_told.add(note)
        self.engine.stats["saved_value_notes"] += 1
        return f"{observation.rstrip()}\n\n{note}"

    def _edit(self, tool: str, args: dict[str, Any]) -> str:
        path = str(args.get("file_path") or "")
        if under_tests(path, self._repo_path()):
            self.tests_write_blocked += 1
            return TESTS_READ_ONLY
        self.engine.wait_to_edit(path)
        if tool == "Edit" and not str(args.get("old_string") or "") and self._host_file(args) is None:
            tool, args = "Write", {"file_path": path, "content": args.get("new_string") or ""}
        elif tool == "Edit":
            old, new = str(args.get("old_string") or ""), str(args.get("new_string") or "")
            if old and old == new:
                self._refused = path.lower().endswith(".cs")
                return f"ERROR: {messages.NO_OP_EDIT}"
            try:
                args = self._one_place(args)
            except copied.NotThere as refused:
                self._refused = path.lower().endswith(".cs")
                return f"ERROR: nothing was changed in {path}. {refused}"
            old, new = str(args.get("old_string") or ""), str(args.get("new_string") or "")
            if old and old == new:
                self._refused = path.lower().endswith(".cs")
                return f"ERROR: {messages.NO_OP_EDIT}"
        before = _read_text(self._host_file(args))
        observation = messages.technical(super()._execute_unity(tool, args))
        script = path.lower().endswith(".cs")
        if observation.lstrip().startswith(_DONE):
            if script:
                self._scripts_touched = True
                self._remember(args, before or "")
        else:
            self._refused = self._refused or script
            if tool == "Edit" and "old_string matched" in observation and place.CHOOSE not in observation:
                observation = f"{observation.rstrip()}\n{place.CHOOSE}"
            if tool == "Edit" and before and "old_string was not found" in observation:
                try:
                    where = edits.first_difference(before, str(args.get("old_string") or ""))
                except Exception:  # noqa: BLE001 - the refusal is told without it
                    logger.warning("v8: refused edit not compared", exc_info=True)
                    where = ""
                observation = f"{observation.rstrip()}\n{where}" if where else observation
        return observation

    def _reindent(self, name: str, arguments: Any) -> tuple[str, str, tuple[int, int]] | None:
        found = super()._reindent(name, arguments)
        if found is not None or not self.edit_reindent or name != "Edit" or not isinstance(arguments, dict):
            return found
        host = self._host_file(arguments)
        text = _read_text(host)
        if host is None or text is None or host.suffix.lower() != ".cs":
            return None
        try:
            return respaced(text, str(arguments.get("old_string") or ""), str(arguments.get("new_string") or ""))
        except Exception:  # noqa: BLE001 - the Edit is refused as before
            logger.warning("v8: spacing not matched", exc_info=True)
            return None

    def _remember(self, args: dict[str, Any], before: str) -> None:
        host = self._host_file(args)
        after = _read_text(host)
        if host is None or after is None:
            return
        rel = host.resolve().relative_to(self.engine.project.resolve()).as_posix()
        self.engine.last_edit = edits.script_edit(rel, self.engine.step, before, after)

    def _guard_answer(self, name: str, arguments: Any) -> str | None:
        """For a refused replace_all, list every place (up to MAX_LISTED) with its line number and owner."""
        said = super()._guard_answer(name, arguments)
        if not said or not said.startswith("ERROR: not applied: replace_all "):
            return said
        try:
            target = self._guard_target(name, arguments)
            if target is None:
                return said
            rel, text = target
            clean = self._guard_arguments(arguments)
            found, _ = place.places(text, str(clean.get("old_string") or ""), str(clean.get("new_string") or ""))
            if not found:
                return said
            known = {int(number): fact for number, fact in _FACT.findall(said)}
            rows = place.listed(
                text, found, lambda number: toolset._owner(self.engine.toolbox.project_model(), rel, number), known
            )
            return "\n".join([said.split("\n", 1)[0], *rows, place.CHOOSE])
        except Exception:  # noqa: BLE001 - the refusal is told as before
            logger.warning("v8: replace_all places not listed", exc_info=True)
            return said

    def _one_place(self, args: dict[str, Any]) -> dict[str, Any]:
        """The call as it is meant: without copied additions, and for the place whose line it names."""
        host = self._host_file(args)
        text = _read_text(host)
        if host is None or text is None:
            return args
        line = args.pop("line", None)
        try:
            line = int(line) if line is not None else place.copied_line(text, str(args.get("old_string") or ""))
        except (TypeError, ValueError):
            line = None
        args = self._as_in_file(args)
        asset = host.suffix.lower() != ".cs"
        if str(args.get("replace_all")).lower() in ("true", "1") or (line is None and not asset):
            return args  # for a script the refusal of the tool itself gives the lines
        rel = host.resolve().relative_to(self.engine.project.resolve()).as_posix()

        def facts(first: place.Place) -> dict[int, str]:
            said = self._guard_answer("Edit", {**args, "old_string": first.old, "new_string": first.new}) or ""
            return {int(number): fact for number, fact in _FACT.findall(said)}

        try:
            meant = place.choose(
                text, str(args.get("old_string") or ""), str(args.get("new_string") or ""), line,
                lambda number: toolset._owner(self.engine.toolbox.project_model(), rel, number), facts,
            )
        except copied.NotThere:
            self.understood["several places"] = self.understood.get("several places", 0) + 1
            raise
        except Exception:  # noqa: BLE001 - the call is carried out as it is
            logger.warning("v8: place not chosen", exc_info=True)
            meant = None
        if meant is None:
            return args
        self.understood["place by line"] = self.understood.get("place by line", 0) + 1
        return {**args, "old_string": meant[0], "new_string": meant[1]}

    def _as_in_file(self, args: dict[str, Any]) -> dict[str, Any]:
        """The call without what Search and Read print around a line."""
        host = self._host_file(args)
        text = _read_text(host)
        if host is None or text is None:
            return args
        toolbox = self.engine.toolbox

        def owner_of(line: int) -> str:
            rel = host.resolve().relative_to(self.engine.project.resolve()).as_posix()
            return toolset._owner(toolbox.project_model(), rel, line)

        try:
            meant = copied.as_in_file(text, str(args.get("old_string") or ""), str(args.get("new_string") or ""), owner_of)
        except copied.NotThere:
            raise
        except Exception:  # noqa: BLE001 - the call is carried out as it is
            logger.warning("v8: copied text not cleaned", exc_info=True)
            meant = None
        if meant is None:
            return args
        self.understood["copied text"] = self.understood.get("copied text", 0) + 1
        return {**args, "old_string": meant[0], "new_string": meant[1]}

    def _bash(self, args: dict[str, Any]) -> str:
        before = self.engine._scripts(self.engine.state())
        observation = super()._execute_unity("Bash", args)
        if self.engine._scripts(self.engine.state()) != before:
            self._scripts_touched = True
        return observation

    def _changes(self) -> str:
        """What `git diff` would show: the project now against the project as given."""
        patch = diff(self.engine.ledger.origin, self.engine.state())
        rows: list[str] = []
        for rel, before, after in patch.files:
            old, new = ((b or b"").decode("utf-8", "replace").splitlines() for b in (before, after))
            if len(old) + len(new) > 20000:
                rows.append(f"{rel}: changed")
                continue
            rows += list(difflib.unified_diff(old, new, f"a/{rel}", f"b/{rel}", lineterm="", n=1))[:80]
        return "\n".join(rows) if rows else "No file has been changed."


class V8ChatClient(ExtendedChatClient):
    """Shows the four tools, and tells the environment when the model thinks."""

    def __init__(self, inner: Any, *, environment: V8Environment, budget: Any = None, loop: Any = None) -> None:
        super().__init__(inner, budget=budget, loop=loop)
        self.environment = environment
        if hasattr(inner, "stop_when"):
            inner.stop_when = lambda: environment.engine.over

    def _sent(self, messages_: list[dict[str, Any]]) -> list[dict[str, Any]]:
        engine = self.environment.engine
        if engine.short_refusals:
            messages_, engine.stats["refusals_shortened"] = history.without_refused_edits(messages_)
        return history.with_state(messages_, self.environment.state_note)

    def complete(self, messages_: list[dict[str, Any]], *, tools: list[dict[str, Any]]) -> Any:
        from frognano.harness.leaf.ollama_client import StoppedByHarness

        engine = self.environment.engine
        if engine.over:
            return _finished()
        self.environment.turn_starts(messages_)
        calls = 0
        try:
            response = super().complete(messages_, tools=toolset.TOOLS)
            choices = getattr(response, "choices", None) or []
            calls = len(getattr(choices[0].message, "tool_calls", None) or []) if choices else 0
        except StoppedByHarness:
            response = _finished()
        finally:
            self.environment.turn_ends(calls)
        return _finished() if engine.over else response


def _finished() -> Any:
    """The answer that ends an attempt whose visible tests all pass."""
    message = SimpleNamespace(role="assistant", content=messages.GREEN, tool_calls=None, reasoning_content=None)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason="stop")],
        usage=SimpleNamespace(total_tokens=1, prompt_tokens=1, completion_tokens=0),
    )
