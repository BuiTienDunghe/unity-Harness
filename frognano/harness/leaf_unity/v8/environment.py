"""The Leaf environment and chat client of v8: four tools, tests in the background."""

from __future__ import annotations

import difflib
import logging
from types import SimpleNamespace
from typing import Any

from frognano.harness.leaf_unity.environment import (
    TESTS_READ_ONLY,
    ExtendedChatClient,
    ExtendedLeafEnvironment,
    _read_text,
    under_tests,
)
from frognano.harness.leaf_unity.v8 import copied, edits, messages, toolset
from frognano.harness.leaf_unity.v8.engine import Engine
from frognano.harness.leaf_unity.v8.ledger import digest
from frognano.harness.leaf_unity.v8.patches import diff

logger = logging.getLogger(__name__)
_DONE = ("Edited ", "Wrote ")


class V8Environment(ExtendedLeafEnvironment):
    def __init__(self, runtime: Any, *, engine: Engine, **kwargs: Any) -> None:
        self.engine = engine
        self.system_prompt = messages.SYSTEM if engine.system_prompt else None
        self._calls_left = 0
        self._scripts_touched = self._refused = False
        self._turn_state = digest(engine.state())
        self.understood: dict[str, int] = {}
        super().__init__(runtime, toolbox=engine.toolbox, **kwargs)

    # --- turns, called by the chat client ------------------------------------------------

    def turn_starts(self, history: list[dict[str, Any]]) -> None:
        """The model is about to think. After a turn without an edit, a result that is there is
        told: it is added to the last tool result, before the model sees it."""
        self.engine.wait(whole=False)  # a combination may still be on disk
        self.engine.at_step(1 + sum(m.get("role") == "assistant" for m in history))
        now = digest(self.engine.state())
        edited, self._turn_state = now != self._turn_state, now
        if not edited and history and history[-1].get("role") == "tool" and not self.engine.over:
            try:
                note = self.engine.report(asked=False)
            except Exception:  # noqa: BLE001 - the model goes on without it
                logger.warning("v8: report failed", exc_info=True)
                note = ""
            if note:
                history[-1]["content"] = (
                    f"{str(history[-1].get('content') or '').rstrip()}\n\n"
                    f"[harness] Test run after your last edit:\n{note}"
                )
                self._turn_state = digest(self.engine.state())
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
        return messages.technical(super()._execute_unity(tool, args))

    def _edit(self, tool: str, args: dict[str, Any]) -> str:
        path = str(args.get("file_path") or "")
        if under_tests(path, self._repo_path()):
            self.tests_write_blocked += 1
            return TESTS_READ_ONLY
        self.engine.wait_to_edit(path)
        if tool == "Edit" and not str(args.get("old_string") or "") and self._host_file(args) is None:
            tool, args = "Write", {"file_path": path, "content": args.get("new_string") or ""}
        elif tool == "Edit":
            try:
                args = self._as_in_file(args)
            except copied.NotThere as refused:
                self._refused = path.lower().endswith(".cs")
                return f"ERROR: nothing was changed in {path}. {refused}"
        before = _read_text(self._host_file(args))
        observation = messages.technical(super()._execute_unity(tool, args))
        script = path.lower().endswith(".cs")
        if observation.lstrip().startswith(_DONE):
            if script:
                self._scripts_touched = True
                self._remember(args, before or "")
        else:
            self._refused = self._refused or script
            if tool == "Edit" and before and "old_string was not found" in observation:
                try:
                    where = edits.first_difference(before, str(args.get("old_string") or ""))
                except Exception:  # noqa: BLE001 - the refusal is told without it
                    logger.warning("v8: refused edit not compared", exc_info=True)
                    where = ""
                observation = f"{observation.rstrip()}\n{where}" if where else observation
        return observation

    def _remember(self, args: dict[str, Any], before: str) -> None:
        host = self._host_file(args)
        after = _read_text(host)
        if host is None or after is None:
            return
        rel = host.resolve().relative_to(self.engine.project.resolve()).as_posix()
        self.engine.last_edit = edits.script_edit(rel, self.engine.step, before, after)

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
