"""v6 (unity.audit_cards): up to four short cards from the static audit in the first prompt.

The static layer (scripts/game_audit/static) runs once on the episode's workspace Assets,
on the host, time-boxed; every failure is swallowed (the episode starts without cards).
Only error and warning findings are kept. There is no clean game at run time to subtract,
so findings that are known noise on shipped projects are dropped by a generic rule:
references from sprites / avatar masks / animation curves to guids the project does not
have, and missing scripts on an Animator controller's state-machine behaviours.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MAX_CARDS = 4
MAX_CHARS = 600
TIMEOUT_SEC = 90.0
_SEVERITY = {"error": 0, "warning": 1}
_REF_DETECTORS = ("static.missing_asset_ref", "static.unresolved_guid")
_NOISY_FIELDS = ("m_Sprite", "m_Mask", "m_PPtrCurves", "m_Avatar")


def is_noise(finding: Any) -> bool:
    """Findings that appear on shipped, working projects (see the module docstring)."""
    anchor = finding.anchor
    if finding.detector in _REF_DETECTORS:
        path = str((finding.evidence or {}).get("field_path") or "")
        field = f"{path} {getattr(anchor, 'field', '') or ''}"
        return any(name in field for name in _NOISY_FIELDS)
    if finding.detector == "static.missing_script":
        return str(getattr(anchor, "file", "") or "").endswith(".controller")
    return False


def select(findings: list[Any]) -> list[Any]:
    kept = [
        f
        for f in findings
        if f.severity in _SEVERITY and f.detector != "static.not_covered" and not is_noise(f)
    ]
    return sorted(kept, key=lambda f: (_SEVERITY[f.severity], f.detector))[:MAX_CARDS]


def render(findings: list[Any]) -> str:
    cards = []
    for f in select(findings):
        a = f.anchor
        where = (getattr(a, "file", "") or "").removeprefix("Assets/")
        obj = getattr(a, "object", None) or getattr(a, "script", None) or ""
        field = getattr(a, "field", None) or ""
        target = f"{obj}.{field}" if obj and field else (obj or field)
        message = " ".join(str(f.message).split())
        cards.append(f"[audit] {where} {target}: {message[:160]}".replace("  ", " "))
    text = "\n".join(cards)
    while len(text) > MAX_CHARS and "\n" in text:
        text = text.rsplit("\n", 1)[0]
    return text[:MAX_CHARS]


def run_audit(workspace: Path, timeout: float = TIMEOUT_SEC) -> list[Any]:
    """The audit's findings for the workspace, or [] on any failure or timeout."""
    result: list[Any] = []

    def work() -> None:
        try:
            import sys

            root = str(Path(__file__).resolve().parents[3])
            if root not in sys.path:
                sys.path.append(root)
            from scripts.game_audit.static.run import audit

            settings = workspace / "ProjectSettings"
            result.extend(
                audit(workspace / "Assets", settings if settings.is_dir() else None)
            )
        except BaseException:  # noqa: BLE001 - the episode must still start
            logger.warning("audit_cards: static audit failed", exc_info=True)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        logger.warning("audit_cards: static audit timed out after %.0f s", timeout)
        return []
    return list(result)


def with_audit_cards(instruction: str, workspace: Path) -> tuple[str, dict[str, Any]]:
    """The instruction with the cards under it, and a record for the run's report."""
    record: dict[str, Any] = {"shown": False, "cards": 0}
    try:
        text = render(run_audit(Path(workspace)))
    except Exception:  # noqa: BLE001
        logger.warning("audit_cards failed", exc_info=True)
        return instruction, record
    if not text:
        return instruction, record
    record.update(shown=True, cards=text.count("\n") + 1, chars=len(text))
    return f"{instruction.rstrip()}\n\n{text}\n", record
