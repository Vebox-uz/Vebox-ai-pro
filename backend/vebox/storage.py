"""Persistent storage on the Hugging Face Storage Bucket mount (``/data``).

HF Spaces ship with an ephemeral filesystem: everything written outside the
bucket mount is lost on restart / sleep / rebuild. Attaching a Storage Bucket
(``vebox-ai-demo-storage`` in the screenshot) mounts it at ``/data`` with
Read & Write access, and files there survive restarts.

This module is the *commonly usable* layer on top of that mount — it works
identically on HF Spaces and on a local machine:

* :func:`resolve_data_dir` — priority: explicit ``DATA_DIR``/``STORAGE_DIR``
  env > ``/data`` when it exists (HF bucket mount) > ``./data`` (local dev).
* :func:`atomic_write_json` — crash-safe writes (tmp file + fsync + rename),
  so a mid-write restart never leaves a half-written snapshot behind.
* :func:`storage_info` — what ``/health`` and ``/ready`` report.

Security note: the bucket in the screenshot is set to **Public**. A public
bucket's files are downloadable by anyone who knows the URL, so this layer
only ever stores *application data* (users / conversations / messages) —
never provider keys, ``JWT_SECRET`` or any other secret. For real user data
the bucket should be switched to **Private** (see docs/SETUP.md §2b).
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

log = logging.getLogger("vebox.storage")

#: HF Storage Bucket mount path (Space settings → Storage Bucket → Mount path).
HF_BUCKET_MOUNT = "/data"

#: Default snapshot file name inside the data dir.
DEFAULT_FILENAME = "vebox-data.json"


def resolve_data_dir(explicit: str | None = None) -> Path:
    """Resolve the persistent data directory, creating it when possible.

    Priority (first hit wins):

    1. ``explicit`` argument (from ``Settings.data_dir`` / ``DATA_DIR`` env).
    2. ``DATA_DIR`` / ``STORAGE_DIR`` environment variables.
    3. ``/data`` — the HF Storage Bucket mount, when it exists.
    4. ``./data`` relative to the current working directory (local dev/demo).
    """
    raw = explicit or os.environ.get("DATA_DIR") or os.environ.get("STORAGE_DIR")
    if raw:
        path = Path(raw).expanduser()
    elif Path(HF_BUCKET_MOUNT).exists():
        path = Path(HF_BUCKET_MOUNT)
    else:
        path = Path("data")
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:  # read-only mount etc. — caller falls back to RAM
        log.warning("data dir %s not writable: %s", path, exc)
    return path


def is_writable(path: Path) -> bool:
    """True when ``path`` exists and accepts a probe file."""
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".vebox-write-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def atomic_write_json(path: Path, data: Any) -> None:
    """Write ``data`` as JSON atomically: tmp file → fsync → os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=path.name + ".", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def read_json(path: Path) -> Any | None:
    """Read a JSON file, returning ``None`` when missing/corrupt."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("ignoring unreadable data file %s: %s", path, exc)
        return None


def storage_info(data_dir: Path | str | None, filename: str = DEFAULT_FILENAME) -> dict[str, Any]:
    """Snapshot of the storage backend for ``/health`` / ``/ready`` / logs."""
    path = Path(data_dir) if data_dir else Path(HF_BUCKET_MOUNT)
    file_path = path / filename
    exists = path.exists()
    size = file_path.stat().st_size if file_path.exists() else 0
    return {
        "data_dir": str(path),
        "hf_bucket_mount": exists and str(path) == HF_BUCKET_MOUNT,
        "exists": exists,
        "writable": is_writable(path) if exists else False,
        "file": str(file_path),
        "file_bytes": size,
        "persistent": exists and is_writable(path),
    }
