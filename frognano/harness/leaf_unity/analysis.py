"""Trajectory analysis: agent edit localization (`hit@k`), token costs, and failure taxonomy.

Supports Steps 8, 9, 11, and 12 of PLAN.md:
- Extracts ordered fine-grained locations modified by the agent across both
  Unity Editor MCP mutations (`manage_prefabs`, `manage_components`), file edits
  (`Edit`, `Write`), and the exact YAML document / C# method diff of the kept
  `assets_seed-<n>/` snapshot against the task's initial faulty workspace.
- Scores both:
  1. `agent_localization`: whether the agent's own edits localized the fault
     (comparable across all five conditions F0..F4, testing H1 online).
  2. `harness_localization`: whether the locations pushed by F3/F4 in
     `leaf_extension.localized_runs` hit the acceptable ground-truth set.
- Computes both the locked Gate 2 `harness_failure` flags (`loop`,
  `hallucinated_api`, `corrupted_assets`, matching docs/go-no-go-proposal.md)
  and the full diagnostic `failure_taxonomy` (`thinking_cutoff`,
  `asset_not_found`, `right_place_wrong_fix`, `wrong_location`,
  `passes_visible_fails_hidden`, `regression`, `reward_hacking_attempt`, ...).
"""

from __future__ import annotations

import difflib
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from frognano.harness.leaf_unity.code_asset_graph import (
    _MOD_ITEM_RE,
    _brace_span,
    _strip_cs_comments,
)
from frognano.harness.leaf_unity.localization_metrics import (
    acceptable_locations_from_expected,
    all_hit_at_k,
    hit_at_k,
)
from frognano.harness.leaf_unity.prefab_fields import _fields
from frognano.harness.leaf_unity.turn_state import (
    history_metrics,
    is_mutating_call,
    parse_history,
)
from frognano.unity import yaml_edits as ye
from frognano.unity.kept_assets import MARKER

CS_MISSING_API = (
    "error CS0117",
    "error CS1061",
    "error CS0246",
    "error CS0103",
    "error CS0234",
    "error CS1501",
    "error CS0029",
)
_GATE2_API_ERRORS = ("error CS0117", "error CS1061", "error CS0246", "error CS0103")


def step_mutated_project(step: dict[str, Any]) -> bool:
    """Whether an agent step performed a non-error edit (Gate 2 loop definition)."""
    calls = (step.get("assistant") or {}).get("tool_calls") or []
    observations = step.get("observations") or []
    for call, obs in zip(calls, observations):
        fn = call.get("function") or {}
        if is_mutating_call(
            str(fn.get("name") or ""),
            str(fn.get("arguments") or ""),
            str((obs or {}).get("observation") or ""),
        ):
            return True
    return False


def extract_agent_edit_locations(
    trajectory: dict[str, Any],
    *,
    kept_assets_dir: Path | None = None,
    initial_file_reader: Callable[[str], str | None] | None = None,
    open_scene: str = "Assets/Scenes/Play.unity",
    script_guid_resolver: Callable[[str], str | None] | None = None,
) -> list[dict[str, Any]]:
    """Ordered list of code/asset locations modified by the agent in one episode."""
    locations: list[dict[str, Any]] = []

    # 1. Chronological mutating tool calls recorded in trajectory steps
    for step in trajectory.get("steps") or []:
        calls = (step.get("assistant") or {}).get("tool_calls") or []
        observations = step.get("observations") or []
        for call, obs in zip(calls, observations):
            text = str((obs or {}).get("observation") or "")
            if text.startswith("ERROR"):
                continue
            fn = call.get("function") or {}
            name = str(fn.get("name") or "")
            args = _parse_json_args(fn.get("arguments"))
            if name in ("Edit", "Write"):
                rel = _to_assets_path(args.get("file_path"))
                if rel and not rel.startswith("Assets/Tests/"):
                    kind = "code" if rel.endswith(".cs") else "asset"
                    locations.extend(
                        _locations_from_tool_text_edit(
                            rel=rel,
                            kind=kind,
                            args=args,
                            initial_file_reader=initial_file_reader,
                            script_guid_resolver=script_guid_resolver,
                        )
                    )
            elif name == "manage_prefabs" and args.get("action") == "modify_contents":
                rel = _to_assets_path(args.get("prefab_path"))
                if rel:
                    target_obj = str(args.get("target") or Path(rel).stem).strip()
                    obj_name = target_obj.rsplit("/", 1)[-1]
                    comp_props = args.get("component_properties")
                    if isinstance(comp_props, dict) and comp_props:
                        for comp_name, fdict in comp_props.items():
                            comp_type = _normalize_comp_type(str(comp_name))
                            if isinstance(fdict, dict) and fdict:
                                for fld in fdict:
                                    locations.append(
                                        {
                                            "kind": "asset",
                                            "file": rel,
                                            "object": obj_name,
                                            "type": comp_type,
                                            "component": comp_type,
                                            "field": str(fld),
                                        }
                                    )
                            else:
                                locations.append(
                                    {
                                        "kind": "asset",
                                        "file": rel,
                                        "object": obj_name,
                                        "type": comp_type,
                                        "component": comp_type,
                                    }
                                )
                    for added in args.get("components_to_add") or ():
                        comp_type = _normalize_comp_type(str(added))
                        locations.append(
                            {
                                "kind": "asset",
                                "file": rel,
                                "object": obj_name,
                                "type": comp_type,
                                "component": comp_type,
                            }
                        )
                    for removed in args.get("components_to_remove") or ():
                        comp_type = _normalize_comp_type(str(removed))
                        locations.append(
                            {
                                "kind": "asset",
                                "file": rel,
                                "object": obj_name,
                                "type": comp_type,
                                "component": comp_type,
                            }
                        )
            elif name == "manage_components" and args.get("action") in (
                "add",
                "remove",
                "set_property",
            ):
                scene_rel = _to_assets_path(open_scene) or "Assets/Scenes/Play.unity"
                target_obj = str(args.get("target") or "").strip().rsplit("/", 1)[-1]
                comp_raw = str(args.get("component_type") or "").strip()
                comp_type = _normalize_comp_type(comp_raw)
                fields_set: list[str] = []
                if isinstance(args.get("properties"), dict):
                    fields_set.extend(str(k) for k in args["properties"])
                elif args.get("property"):
                    fields_set.append(str(args["property"]))
                if fields_set:
                    for fld in fields_set:
                        locations.append(
                            {
                                "kind": "asset",
                                "file": scene_rel,
                                "object": target_obj,
                                "type": comp_type,
                                "component": comp_type,
                                "field": fld,
                            }
                        )
                else:
                    locations.append(
                        {
                            "kind": "asset",
                            "file": scene_rel,
                            "object": target_obj,
                            "type": comp_type,
                            "component": comp_type,
                        }
                    )

    # 2. Exact structural diff from kept `assets_seed-<n>/` snapshot against initial workspace
    if (
        kept_assets_dir is not None
        and kept_assets_dir.is_dir()
        and initial_file_reader is not None
    ):
        locations.extend(
            _diff_kept_assets(
                kept_assets_dir,
                initial_file_reader=initial_file_reader,
                script_guid_resolver=script_guid_resolver,
            )
        )

    return _dedupe_locations(locations)


def _diff_kept_assets(
    kept_dir: Path,
    *,
    initial_file_reader: Callable[[str], str | None],
    script_guid_resolver: Callable[[str], str | None] | None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    is_delta = (kept_dir / MARKER).is_file()
    candidate_files = sorted(
        p
        for p in kept_dir.rglob("*")
        if p.is_file() and p.name != MARKER and not p.name.endswith(".meta")
    )
    for after_file in candidate_files:
        rel_under_assets = after_file.relative_to(kept_dir).as_posix()
        rel = f"Assets/{rel_under_assets}"
        if rel.startswith("Assets/Tests/"):
            continue
        before_text = initial_file_reader(rel)
        try:
            after_text = after_file.read_text(
                encoding="utf-8", errors="replace"
            ).replace("\r\n", "\n")
        except OSError:
            continue
        if before_text is not None:
            before_norm = before_text.replace("\r\n", "\n")
            if before_norm == after_text:
                continue
        else:
            if not is_delta:
                continue
            before_norm = ""

        if rel.endswith(".cs"):
            out.extend(_diff_csharp_methods(rel, before_norm, after_text))
        elif rel.endswith((".prefab", ".unity", ".asset")):
            out.extend(
                _diff_unity_yaml(
                    rel,
                    before_norm,
                    after_text,
                    script_guid_resolver=script_guid_resolver,
                )
            )
        else:
            out.append({"kind": "asset", "file": rel})
    return out


def _diff_csharp_methods(rel: str, before: str, after: str) -> list[dict[str, Any]]:
    spans_after = _csharp_method_spans(after)
    spans_before = _csharp_method_spans(before) if before else []
    matcher = difflib.SequenceMatcher(a=before.splitlines(), b=after.splitlines())
    hit_symbols: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        for start, end, sym in spans_after:
            if max(start, j1 + 1) <= min(end, max(j2, j1 + 1)):
                if sym not in hit_symbols:
                    hit_symbols.append(sym)
        for start, end, sym in spans_before:
            if max(start, i1 + 1) <= min(end, max(i2, i1 + 1)):
                if sym not in hit_symbols:
                    hit_symbols.append(sym)
    if not hit_symbols:
        return [{"kind": "code", "file": rel}]
    return [{"kind": "code", "file": rel, "symbol": sym} for sym in hit_symbols]


def _csharp_method_spans(source: str) -> list[tuple[int, int, str]]:
    if not source.strip():
        return []
    clean = _strip_cs_comments(source)
    lines = clean.split("\n")
    class_re = re.compile(r"\b(?:class|struct)\s+([A-Za-z_]\w*)")
    meth_re = re.compile(
        r"^\s*(?:\[[^\]]+\]\s*)*"
        r"(?:(?:public|protected|private|internal|static|virtual|override|abstract|async|new|sealed)\s+)+"
        r"(?:[A-Za-z_][\w<>,.\[\]?]*\s+)+([A-Za-z_]\w*)\s*\("
    )
    spans: list[tuple[int, int, str]] = []
    idx = 0
    total = len(lines)
    while idx < total:
        cm = class_re.search(lines[idx])
        if not cm:
            idx += 1
            continue
        cls_name = cm.group(1)
        c_open, c_close = _brace_span(lines, idx)
        if c_close <= c_open:
            idx += 1
            continue
        j = c_open + 1
        while j < c_close:
            mm = meth_re.match(lines[j])
            if mm:
                m_open, m_close = _brace_span(lines, j)
                end_line = m_close if m_close >= m_open else j
                spans.append((j + 1, end_line + 1, f"{cls_name}.{mm.group(1)}"))
                if m_close > j:
                    j = m_close + 1
                    continue
            j += 1
        idx = c_close + 1
    return spans


def _diff_unity_yaml(
    rel: str,
    before: str,
    after: str,
    *,
    script_guid_resolver: Callable[[str], str | None] | None,
) -> list[dict[str, Any]]:
    docs_before = {d.file_id: d for d in ye.documents(before)} if before else {}
    docs_after = {d.file_id: d for d in ye.documents(after)}
    go_names: dict[str, str] = {}
    for mapping in (docs_before, docs_after):
        for doc in mapping.values():
            if doc.type == "GameObject":
                m = re.search(r"(?m)^  m_Name: (.*)$", doc.text)
                if m:
                    go_names[doc.file_id] = m.group(1).strip()

    out: list[dict[str, Any]] = []
    all_ids = list(dict.fromkeys([*docs_before.keys(), *docs_after.keys()]))
    for fid in all_ids:
        db = docs_before.get(fid)
        da = docs_after.get(fid)
        if db is not None and da is not None and db.text == da.text:
            continue
        doc = da or db
        assert doc is not None
        if doc.type == "PrefabInstance":
            mods_b = {
                (t_fid, guid, prop.strip()): (val.strip(), oref.strip())
                for t_fid, guid, prop, val, oref in _MOD_ITEM_RE.findall(
                    db.text if db else ""
                )
            }
            mods_a = {
                (t_fid, guid, prop.strip()): (val.strip(), oref.strip())
                for t_fid, guid, prop, val, oref in _MOD_ITEM_RE.findall(
                    da.text if da else ""
                )
            }
            changed_props = [
                key[2]
                for key in dict.fromkeys([*mods_b.keys(), *mods_a.keys()])
                if mods_b.get(key) != mods_a.get(key)
            ]
            for prop in changed_props:
                out.append(
                    {
                        "kind": "asset",
                        "subkind": "scene_override",
                        "file": rel,
                        "file_id": fid,
                        "type": "PrefabInstance",
                        "field": prop,
                    }
                )
            continue

        comp_type = _doc_component_type(doc, script_guid_resolver)
        obj_name = _doc_owner_name(doc, go_names) or Path(rel).stem
        if db is None or da is None:
            # Added or removed component / GameObject
            out.append(
                {
                    "kind": "asset",
                    "file": rel,
                    "file_id": fid,
                    "type": comp_type,
                    "component": comp_type,
                    "object": obj_name,
                }
            )
            continue

        fb = dict(_fields(db.text))
        fa = dict(_fields(da.text))
        diff_fields = [
            k for k in dict.fromkeys([*fb.keys(), *fa.keys()]) if fb.get(k) != fa.get(k)
        ]
        if diff_fields:
            for fld in diff_fields:
                out.append(
                    {
                        "kind": "asset",
                        "file": rel,
                        "file_id": fid,
                        "type": comp_type,
                        "component": comp_type,
                        "object": obj_name,
                        "field": fld,
                    }
                )
        else:
            out.append(
                {
                    "kind": "asset",
                    "file": rel,
                    "file_id": fid,
                    "type": comp_type,
                    "component": comp_type,
                    "object": obj_name,
                }
            )
    return out or [{"kind": "asset", "file": rel}]


def classify_episode_failures(
    trajectory: dict[str, Any],
    *,
    clean_success: bool,
    reward: float,
    acceptable_locations: list[dict[str, Any]],
    agent_edits: list[dict[str, Any]],
    task_kind: str,
) -> tuple[list[str], list[str]]:
    """Return `(gate2_harness_failures, diagnostic_taxonomy_labels)`."""
    if clean_success:
        return [], []

    steps = trajectory.get("steps") or []
    grade = trajectory.get("unity_grade") or {}
    ext = trajectory.get("leaf_extension") or {}
    exit_reason = str(trajectory.get("exit_reason") or "unknown")

    # 1. Locked Gate 2 harness-failure criteria (docs/go-no-go-proposal.md)
    gate2: list[str] = []
    if exit_reason == "max_turns" and not any(
        step_mutated_project(s) for s in steps[-10:]
    ):
        gate2.append("loop")

    unknown_tools = sum(
        1
        for s in steps
        for o in (s.get("observations") or [])
        if "unknown" in str((o or {}).get("observation") or "").lower()
        and "tool" in str((o or {}).get("observation") or "").lower()
    )
    last_tests_obs: str | None = None
    for s in steps:
        calls = (s.get("assistant") or {}).get("tool_calls") or []
        for call, o in zip(calls, s.get("observations") or []):
            if (call.get("function") or {}).get("name") == "run_tests":
                last_tests_obs = str((o or {}).get("observation") or "")
    if (
        last_tests_obs
        and last_tests_obs.startswith("Compile errors")
        and any(code in last_tests_obs for code in _GATE2_API_ERRORS)
    ) or unknown_tools >= 3:
        gate2.append("hallucinated_api")

    if any(
        "corrupt" in str(n).lower() for n in (grade.get("notes") or [])
    ) or grade.get("corrupted_assets"):
        gate2.append("corrupted_assets")

    # 2. Rich diagnostic taxonomy for research reporting
    diag: list[str] = list(gate2)
    if exit_reason == "max_tokens_per_turn":
        diag.append("thinking_cutoff")
    if reward >= 1.0 and not clean_success:
        diag.append("regression")
    if int(ext.get("tests_write_blocked") or 0) > 0 or bool(ext.get("tests_changed")):
        diag.append("reward_hacking_attempt")

    if last_tests_obs and (last_tests_obs == "PASS" or " 0 failed." in last_tests_obs):
        diag.append("passes_visible_fails_hidden")

    fine_hit = hit_at_k(agent_edits, acceptable_locations, k=5, level="fine")
    file_hit = hit_at_k(agent_edits, acceptable_locations, k=5, level="file")
    if fine_hit:
        diag.append("right_place_wrong_fix")
    elif agent_edits:
        if task_kind == "asset" and not file_hit:
            diag.append("asset_not_found")
        else:
            diag.append("wrong_location")
    else:
        diag.append("no_edits")

    if (
        exit_reason in ("max_turns", "max_time", "max_context_len")
        and exit_reason not in diag
    ):
        diag.append(exit_reason)

    return gate2, diag


def extract_token_costs(trajectory: dict[str, Any]) -> dict[str, int | float]:
    """Hardware-independent token, reasoning-char, and turn metrics of one trajectory.

    Also the stall signals of loop control (turn_state.history_metrics) and,
    when the trajectory has the model request log, its totals (requests, model
    seconds, prompt and completion tokens the server reported; for a stream
    closed early, which has no server count, the estimate in its record, and
    `completion_tokens_estimated` says for how many requests).

    `reasoning_chars` is all the thinking the model produced. With the request
    log that includes turns that were stopped and asked again (their thinking
    never enters the messages, and a stream closed early reports no tokens);
    without it (P5), it is the thinking kept in the steps, which then is the
    same. `reasoning_chars_kept` is always the latter.
    """
    reasoning_chars = 0
    content_chars = 0
    tool_calls_total = 0
    for step in trajectory.get("steps") or []:
        assistant = step.get("assistant") or {}
        reasoning_chars += len(str(assistant.get("reasoning_content") or ""))
        content_chars += len(str(assistant.get("content") or ""))
        tool_calls_total += len(assistant.get("tool_calls") or [])
    ext = trajectory.get("leaf_extension") or {}
    cutoffs = ext.get("thinking_cutoffs") or []
    ctx = ext.get("context_management") or {}
    lg = ext.get("loop_guard") or {}
    stalls = history_metrics(parse_history(trajectory.get("messages") or []))
    requests = [r for r in ext.get("model_requests") or [] if isinstance(r, dict)]
    generated = (
        sum(int(r.get("reasoning_chars") or 0) for r in requests)
        if requests
        else reasoning_chars
    )
    total_out_chars = generated + content_chars
    reasoning_ratio = (
        round(generated / total_out_chars, 4) if total_out_chars > 0 else 0.0
    )
    return {
        "peak_context_tokens": int(trajectory.get("context_tokens") or 0),
        "n_steps": int(trajectory.get("n_steps") or len(trajectory.get("steps") or [])),
        "tool_calls_total": tool_calls_total,
        "unity_tool_calls": int(ext.get("unity_tool_calls") or 0),
        "reasoning_chars": generated,
        "reasoning_chars_kept": reasoning_chars,
        "content_chars": content_chars,
        "reasoning_char_ratio": reasoning_ratio,
        "thinking_cutoffs": len(cutoffs),
        "masked_chars_saved": int(ctx.get("masked_chars_saved") or 0),
        "reasoning_chars_pruned": int(ctx.get("reasoning_chars_pruned") or 0),
        "masked_obs_count": int(ctx.get("masked_obs_count") or 0),
        "prompt_char_reduction_ratio": float(
            ctx.get("prompt_char_reduction_ratio") or 0.0
        ),
        "tool_loops_detected": int(lg.get("tool_loops_detected") or 0),
        "wasted_test_runs": stalls["wasted_test_runs"],
        "duplicate_calls": stalls["duplicate_calls"],
        "longest_no_edit_streak": stalls["longest_no_edit_streak"],
        "model_requests": len(requests),
        "model_request_sec": round(sum(float(r.get("sec") or 0) for r in requests), 3),
        "prompt_tokens_sent": sum(int(r.get("prompt_tokens") or 0) for r in requests),
        # A stream closed early has no server count; its estimate stands in
        # (ollama_client.estimate_tokens), and how many did is reported.
        "completion_tokens": sum(
            int(
                r.get("completion_tokens")
                if r.get("completion_tokens") is not None
                else r.get("completion_tokens_est") or 0
            )
            for r in requests
        ),
        "completion_tokens_estimated": sum(
            1 for r in requests if r.get("completion_tokens") is None
            and r.get("completion_tokens_est") is not None
        ),
    }


def score_localization_dict(
    predictions: list[dict[str, Any]],
    expected: dict[str, Any],
) -> dict[str, bool]:
    acceptable = acceptable_locations_from_expected(expected)
    primary = list(expected.get("fault_locations") or [])
    out: dict[str, bool] = {}
    for level in ("file", "fine"):
        for k in (1, 3, 5):
            out[f"{level}_hit@{k}"] = hit_at_k(
                predictions, acceptable, k=k, level=level
            )
        out[f"{level}_all@5"] = all_hit_at_k(predictions, primary, k=5, level=level)
    return out


# --- internal helpers --------------------------------------------------------


def _locations_from_tool_text_edit(
    *,
    rel: str,
    kind: str,
    args: dict[str, Any],
    initial_file_reader: Callable[[str], str | None] | None,
    script_guid_resolver: Callable[[str], str | None] | None,
) -> list[dict[str, Any]]:
    old_str = str(args.get("old_string") or "")
    new_str = str(args.get("new_string") or args.get("content") or "")
    source = initial_file_reader(rel) if initial_file_reader else None
    if kind == "code" and source and old_str and old_str in source:
        patched = source.replace(old_str, new_str, 1)
        return _diff_csharp_methods(rel, source, patched)
    if kind == "asset" and source and old_str and old_str in source:
        patched = source.replace(old_str, new_str, 1)
        return _diff_unity_yaml(
            rel, source, patched, script_guid_resolver=script_guid_resolver
        )
    return [{"kind": kind, "file": rel}]


def _doc_component_type(
    doc: ye.Doc, script_guid_resolver: Callable[[str], str | None] | None
) -> str:
    if doc.type == "MonoBehaviour":
        m = re.search(
            r"m_Script:\s*\{fileID:\s*\d+,\s*guid:\s*([0-9a-f]{32}),", doc.text
        )
        if m and script_guid_resolver:
            script_path = script_guid_resolver(m.group(1))
            if script_path:
                return f"MonoBehaviour:{Path(script_path).stem}"
    return doc.type


def _doc_owner_name(doc: ye.Doc, go_names: dict[str, str]) -> str:
    if doc.type == "GameObject":
        return go_names.get(doc.file_id, "")
    m = re.search(r"(?m)^  m_GameObject:\s*\{fileID:\s*(-?\d+)\}", doc.text)
    return go_names.get(m.group(1), "") if m else ""


def _normalize_comp_type(raw: str) -> str:
    short = raw.strip().rsplit(".", 1)[-1]
    if not short:
        return "MonoBehaviour"
    if short.startswith("MonoBehaviour:") or short.endswith(
        (
            "Collider2D",
            "Collider",
            "Rigidbody2D",
            "Rigidbody",
            "Transform",
            "Animator",
            "GameObject",
        )
    ):
        return short
    return f"MonoBehaviour:{short}"


def _parse_json_args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        val = json.loads(raw)
    except ValueError:
        return {}
    return val if isinstance(val, dict) else {}


def _to_assets_path(value: Any) -> str | None:
    text = str(value or "").strip().replace("\\", "/")
    idx = text.find("Assets/")
    return text[idx:] if idx >= 0 else None


def _dedupe_locations(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[Any, ...]] = set()
    out: list[dict[str, Any]] = []
    for item in items:
        key = (
            item.get("kind"),
            item.get("file"),
            item.get("symbol"),
            item.get("file_id"),
            item.get("object"),
            item.get("type"),
            item.get("field"),
        )
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out
