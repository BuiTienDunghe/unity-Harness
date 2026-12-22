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
import math
import re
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


# v61 (unity.audit_rank): findings ordered by word overlap with the pretest failure and the bug
# report, then by (severity, detector) as before.
_STOPWORDS = frozenset(
    """a an and are as at be but by can does for from has have in into is it its not of on or
    than that the then there this to was were which with without when where while who will would
    all any also been being both each had her his how may more most must no nor only other our out
    over same she should some such their them they these those too under until very what whose you
    your static project asset assets file files object objects component components field value
    values point points assets unity script scripts null""".split()
)
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*")
_CAMEL = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")


def tokens(text: str) -> set[str]:
    """Lower-case word stems of `text`: CamelCase, snake_case and `m_` prefixes split, stopwords,
    numbers and words under three letters dropped, a plural "s" removed."""
    out: set[str] = set()
    for word in _WORD.findall(str(text).replace("_", " ")):
        for part in _CAMEL.findall(word):
            part = part.lower()
            if part.isdigit() or len(part) < 3 or part in _STOPWORDS:
                continue
            if len(part) > 3 and part.endswith("s") and not part.endswith("ss"):
                part = part[:-1]
            out.add(part)
    return out


def finding_tokens(f: Any) -> set[str]:
    a = f.anchor
    parts = [getattr(a, name, "") or "" for name in ("object", "component", "script", "field")]
    stem = Path(str(getattr(a, "file", "") or "")).stem
    parts += [stem, str(f.message)]
    out: set[str] = set()
    for part in parts:
        out |= tokens(part)
    return out


def _scores(kept: list[Any], context: str) -> list[float]:
    """Sum of the IDF weights (over `kept`) of each finding's tokens that the context has."""
    wanted = tokens(context)
    sets = [finding_tokens(f) for f in kept]
    count = len(kept)
    document_frequency: dict[str, int] = {}
    for words in sets:
        for word in words:
            document_frequency[word] = document_frequency.get(word, 0) + 1
    return [
        sum(math.log(1 + count / document_frequency[w]) for w in words & wanted)
        for words in sets
    ]


def select(findings: list[Any], context: str = "", rank: bool = False) -> list[Any]:
    kept = [
        f
        for f in findings
        if f.severity in _SEVERITY and f.detector != "static.not_covered" and not is_noise(f)
    ]
    if rank and context.strip() and kept:
        scores = _scores(kept, context)
        order = sorted(
            range(len(kept)),
            key=lambda i: (-scores[i], _SEVERITY[kept[i].severity], kept[i].detector),
        )
        return [kept[i] for i in order][:MAX_CARDS]
    return sorted(kept, key=lambda f: (_SEVERITY[f.severity], f.detector))[:MAX_CARDS]


def cards(findings: list[Any], context: str = "", rank: bool = False) -> list[tuple[Any, str]]:
    """The (finding, card line) pairs shown: at most MAX_CARDS, within MAX_CHARS."""
    shown = []
    for f in select(findings, context, rank):
        a = f.anchor
        where = (getattr(a, "file", "") or "").removeprefix("Assets/")
        obj = getattr(a, "object", None) or getattr(a, "script", None) or ""
        field = getattr(a, "field", None) or ""
        target = f"{obj}.{field}" if obj and field else (obj or field)
        message = " ".join(str(f.message).split())
        shown.append((f, f"[audit] {where} {target}: {message[:160]}".replace("  ", " ")))
    while len("\n".join(line for _, line in shown)) > MAX_CHARS and len(shown) > 1:
        shown.pop()
    return shown


def render(findings: list[Any], context: str = "", rank: bool = False) -> str:
    return "\n".join(line for _, line in cards(findings, context, rank))[:MAX_CHARS]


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


def with_audit_cards(
    instruction: str, workspace: Path, context: str = "", rank: bool = False
) -> tuple[str, dict[str, Any]]:
    """The instruction with the cards under it, and a record for the run's report.

    `rank` (unity.audit_rank) orders the findings by overlap with `context`, the pretest failure
    text and the bug report."""
    record: dict[str, Any] = {"shown": False, "cards": 0}
    try:
        text = render(run_audit(Path(workspace)), context, rank)
    except Exception:  # noqa: BLE001
        logger.warning("audit_cards failed", exc_info=True)
        return instruction, record
    if not text:
        return instruction, record
    record.update(shown=True, cards=text.count("\n") + 1, chars=len(text))
    return f"{instruction.rstrip()}\n\n{text}\n", record
