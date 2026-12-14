"""Fault-localization evaluation metrics (`hit@k`) across code and Unity assets.

Follows docs/task-test-references.md (Section 6):
- Ground truth is a set of acceptable locations (`fault_locations` union
  `also_acceptable_locations`).
- Evaluated at two granularities:
  * `file`: exact relative file path (`Assets/...`).
  * `fine`: C# method (`Class.Method`) for code faults, and YAML document /
    GameObject + component + serialized field (or PrefabInstance override) for
    asset faults.
- `hit_at_k`: at least one acceptable location appears in top-k.
- `all_hit_at_k`: every distinct fault group in `fault_locations` appears in
  top-k (used for multi-fault `M` tasks, following LocAgent).
"""

from __future__ import annotations

from typing import Any


def location_matches(
    pred: dict[str, Any], gt: dict[str, Any], *, level: str = "fine"
) -> bool:
    """Whether one predicted location dict matches one ground-truth location dict."""
    if level not in ("file", "fine"):
        raise ValueError(f"level must be 'file' or 'fine', got {level!r}")
    pred_file = _norm_path(pred.get("file"))
    gt_file = _norm_path(gt.get("file"))
    if not pred_file or pred_file != gt_file:
        return False
    if level == "file":
        return True

    gt_kind = str(gt.get("kind") or "")
    pred_kind = str(pred.get("kind") or "")
    if gt_kind and pred_kind and gt_kind != pred_kind:
        return False

    if gt_kind == "code":
        gt_sym = str(gt.get("symbol") or "").strip()
        if not gt_sym:
            return True
        pred_sym = str(pred.get("symbol") or "").strip()
        if pred_sym == gt_sym:
            return True
        if "." not in gt_sym and pred_sym.startswith(gt_sym + "."):
            return True
        return False

    # Asset fine-level matching
    gt_type = str(gt.get("type") or "").strip()
    gt_field = str(gt.get("field") or "").strip()
    gt_fid = str(gt.get("file_id") or "").strip()
    gt_obj = str(gt.get("object") or "").strip()

    pred_type = str(pred.get("type") or "").strip()
    pred_comp = str(pred.get("component") or pred_type).strip()
    pred_field = str(pred.get("field") or "").strip()
    pred_fid = str(pred.get("file_id") or "").strip()
    pred_obj = str(pred.get("object") or "").strip()

    if gt_type == "PrefabInstance":
        if pred_type != "PrefabInstance" and pred.get("subkind") != "scene_override":
            return False
        if gt_fid and pred_fid and gt_fid != pred_fid:
            return False
        if gt_field and pred_field != gt_field:
            return False
        return True

    if gt_field and pred_field and gt_field != pred_field:
        return False
    if gt_field and not pred_field:
        return False

    if gt_fid and pred_fid and gt_fid == pred_fid:
        return True

    if gt_obj and pred_obj and gt_obj != pred_obj:
        return False
    if gt_type and pred_comp and gt_type not in (pred_comp, pred_type):
        return False
    return bool(gt_fid or gt_obj or gt_type or gt_field)


def hit_at_k(
    predictions: list[dict[str, Any]],
    acceptable_locations: list[dict[str, Any]],
    *,
    k: int,
    level: str = "fine",
) -> bool:
    """True if at least one acceptable location is matched in `predictions[:k]`."""
    if k <= 0 or not predictions or not acceptable_locations:
        return False
    top = predictions[:k]
    return any(
        location_matches(pred, gt, level=level)
        for pred in top
        for gt in acceptable_locations
    )


def all_hit_at_k(
    predictions: list[dict[str, Any]],
    fault_locations: list[dict[str, Any]],
    *,
    k: int,
    level: str = "fine",
) -> bool:
    """True if every location in `fault_locations` is matched in `predictions[:k]`."""
    if k <= 0 or not predictions or not fault_locations:
        return False
    top = predictions[:k]
    return all(
        any(location_matches(pred, gt, level=level) for pred in top)
        for gt in fault_locations
    )


def acceptable_locations_from_expected(
    expected: dict[str, Any],
) -> list[dict[str, Any]]:
    """Combine `fault_locations` and `also_acceptable_locations` from expected.json."""
    primary = list(expected.get("fault_locations") or [])
    extra = list(expected.get("also_acceptable_locations") or [])
    return [*primary, *extra]


def _norm_path(value: Any) -> str:
    text = str(value or "").strip().replace("\\", "/")
    idx = text.find("Assets/")
    return text[idx:] if idx >= 0 else text.lstrip("/")
