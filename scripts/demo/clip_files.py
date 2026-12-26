"""Serving fault videos to the demo page: byte ranges (needed to seek and loop <video>) and the
library of clips recorded offline by `make_fault_clips` (<repo>/../demo-fault-clips/<task>/)."""

from __future__ import annotations

import json
import os
import re
from http import HTTPStatus
from pathlib import Path
from typing import Any

LIBRARY_DIR = Path(
    os.environ.get("DEMO_FAULT_CLIPS") or Path(__file__).resolve().parents[3] / "demo-fault-clips"
)
_TYPES = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".json": "application/json; charset=utf-8",
}
_RANGE = re.compile(r"bytes=(\d*)-(\d*)$")
_SAFE = re.compile(r"^[A-Za-z0-9._() -]+$")


def safe_join(root: Path, parts: list[str]) -> Path | None:
    if not parts or any(not _SAFE.match(p) or p in (".", "..") for p in parts):
        return None
    path = root.joinpath(*parts).resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError:
        return None
    return path if path.is_file() else None


def send_file(handler: Any, path: Path, *, cache: str = "public, max-age=3600") -> None:
    """Send a file, honouring a single `Range: bytes=a-b` request."""
    size = path.stat().st_size
    ctype = _TYPES.get(path.suffix.lower(), "application/octet-stream")
    start, end = 0, size - 1
    status = HTTPStatus.OK
    m = _RANGE.match((handler.headers.get("Range") or "").strip())
    if m and (m.group(1) or m.group(2)):
        if m.group(1):
            start = int(m.group(1))
            end = int(m.group(2)) if m.group(2) else size - 1
        else:
            start = max(0, size - int(m.group(2)))
        end = min(end, size - 1)
        if start > end:
            handler.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
            handler.send_header("Content-Range", f"bytes */{size}")
            handler.send_header("Content-Length", "0")
            handler.end_headers()
            return
        status = HTTPStatus.PARTIAL_CONTENT
    length = end - start + 1
    handler.send_response(status)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Accept-Ranges", "bytes")
    handler.send_header("Content-Length", str(length))
    if status == HTTPStatus.PARTIAL_CONTENT:
        handler.send_header("Content-Range", f"bytes {start}-{end}/{size}")
    handler.send_header("Cache-Control", cache)
    handler.end_headers()
    with path.open("rb") as f:
        f.seek(start)
        left = length
        while left > 0:
            chunk = f.read(min(256 * 1024, left))
            if not chunk:
                break
            try:
                handler.wfile.write(chunk)
            except ConnectionError:
                # a <video> element drops a range request as soon as it seeks elsewhere
                handler.close_connection = True
                return
            left -= len(chunk)


def library_index(task_id: str, root: Path = LIBRARY_DIR) -> dict[str, Any] | None:
    """faults.json of a task recorded offline, with URLs for the page, or None."""
    if not _SAFE.match(task_id or ""):
        return None
    path = root / task_id / "faults.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    for fault in data.get("faults") or []:
        for phase in ("before", "after"):
            m = fault.get(phase)
            if m:
                m["base_url"] = f"/api/faultlib/{task_id}/{fault['id']}/{phase}"
    return data
